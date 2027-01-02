import copy,json,os,shutil,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import (
    verify_reset,sat_reset,synth_reset,_components,render_reset,Unsupported,
)
from glyph.verified_rtl_encoding import prepare_dense
from glyph.verified_rtl_reset_cli import ranking,pareto

ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
ABC=os.environ.get('GLYPH_ABC') or shutil.which('yosys-abc')

def source(name):
    model=parse_compilation_model((ROOT/f'examples/{name}.glyph').read_text())
    specs=json.loads((ROOT/f'examples/{name}_scenarios.json').read_text())['components']
    return model,specs

class SpecializationTests(unittest.TestCase):
    def test_masked_residual_partitions_differential(self):
        import random
        from glyph.verified_rtl_datapath import residual_partitions
        rng=random.Random(493)
        for _ in range(200):
            root=rng.randrange(1,256)
            rows={k:rng.randrange(256)&root for k in rng.sample(range(1024),rng.randrange(1,31))}
            polys=[[rng.randrange(256) for _ in range(rng.randrange(70))] for _ in range(7)]
            expected=[]
            for poly in polys:
                groups={}
                for key,ctrl in rows.items():
                    terms=set()
                    for m in poly:
                        if ctrl&(m&root)==(m&root):
                            terms.symmetric_difference_update({m&~root})
                    groups.setdefault(tuple(sorted(terms)),set()).add(key)
                expected.append({k:frozenset(v) for k,v in groups.items()})
            actual=list(residual_partitions(polys,rows,root))
            self.assertEqual(actual,expected)
            self.assertEqual([list(g) for g in actual],[list(g) for g in expected])

    def test_serial_semantic_request_and_symbolic_datapath(self):
        m,s=source('verified_serial_receiver');cache={}
        _,rtl,ref,c=prepare_dense(m,'step',s,encoding='bfs-binary',initial_data='arbitrary',
                                  datapath='residual-mux',transition='request-mux',datapath_cache=cache)[0]
        self.assertEqual(len(cache),1)
        kinds={x['kind'] for x in c['control_witness']['rows']}
        self.assertEqual(kinds,{'constant','identity','add'})
        self.assertEqual(c['total_register_bits'],12)
        self.assertEqual(len(c['datapath_witness']['outputs']),9)
        self.assertIn("code + 3'h1",rtl)
        self.assertIn('specialized_data',rtl)
        self.assertEqual(verify_reset(m,json.loads(json.dumps(c)),rtl,ref),c)
        # The same code assignment + source is reused across renderers,
        # not an end-result cache or a different source.
        _,_,_,c2=prepare_dense(m,'step',s,strategy='structural',encoding='bfs-binary',
                                initial_data='arbitrary',datapath='residual-mux',transition='minimized',datapath_cache=cache)[0]
        self.assertEqual(len(cache),1)
        self.assertEqual(c2['datapath_witness'],c['datapath_witness'])
        bad=copy.deepcopy(c);bad['control_witness']['rows']=[]
        with self.assertRaises(Unsupported):verify_reset(m,bad,rtl,ref)
        bad=copy.deepcopy(c);bad['datapath_witness']['outputs']=[]
        with self.assertRaises(Unsupported):verify_reset(m,bad,rtl,ref)

    @unittest.skipUnless(YOSYS and ABC,'Yosys/ABC required')
    def test_serial_semantic_actual_proof_and_counterexamples(self):
        m,s=source('verified_serial_receiver')
        _,rtl,ref,c=prepare_dense(m,'step',s,encoding='bfs-binary',initial_data='arbitrary',
                                  datapath='residual-mux',transition='request-mux')[0]
        self.assertTrue(sat_reset(YOSYS,rtl,ref,'arbitrary')['proved'])
        _,r=synth_reset(YOSYS,ABC,rtl,ref,'arbitrary');self.assertTrue(r['netlist_proof']['proved'])
        bad=rtl.replace("code + 3'h1","code + 3'h2")
        self.assertNotEqual(bad,rtl)
        with self.assertRaisesRegex(Unsupported,'reset_induction'):sat_reset(YOSYS,bad,ref,'arbitrary')
        import re
        bad=re.sub(r'assign specialized_data\[8\]=[^;]+;', "assign specialized_data[8]=1'b0;",rtl)
        self.assertNotEqual(bad,rtl)
        with self.assertRaisesRegex(Unsupported,'reset_induction'):sat_reset(YOSYS,bad,ref,'arbitrary')

    @unittest.skipUnless(YOSYS and ABC,'Yosys/ABC required')
    def test_fifo_symbolic_residual_mux_actual_rtl_netlist(self):
        m,s=source('verified_fifo')
        g,dom,base,ref,b=_components(m,'step',s,'shared-support')
        bits=(0,1,2,3,5)
        rtl,ref,c=render_reset(base,ref,b,dom,bits,transition='project-sync',datapath='residual-mux')
        c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),
                 function='step',strategy='shared-support')
        self.assertEqual(len(c['datapath_witness']['outputs']),40)
        self.assertEqual(verify_reset(m,c,rtl,ref),c)
        self.assertTrue(sat_reset(YOSYS,rtl,ref)['proved'])
        _,r=synth_reset(YOSYS,ABC,rtl,ref);self.assertTrue(r['netlist_proof']['proved'])

    def test_measured_pareto_and_objectives(self):
        rows=[dict(cells=8,depth_proxy=4,register_bits=3),dict(cells=9,depth_proxy=3,register_bits=2),
              dict(cells=9,depth_proxy=4,register_bits=3)]
        self.assertEqual(pareto(rows),rows[:2])
        self.assertEqual(min(rows,key=lambda r:ranking(r,'area')),rows[0])
        self.assertEqual(min(rows,key=lambda r:ranking(r,'registers')),rows[1])
        self.assertEqual(min(rows,key=lambda r:ranking(r,'depth')),rows[1])
