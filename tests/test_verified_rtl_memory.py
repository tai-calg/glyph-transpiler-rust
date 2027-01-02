import copy,json,os,shutil,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_region import Unsupported
from glyph.verified_rtl_memory import detect_memory
from glyph.verified_rtl_reset import _components,render_reset,sat_reset,synth_reset,verify_reset
from glyph.verified_rtl_encoding import prepare_dense

ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
ABC=os.environ.get('GLYPH_ABC') or shutil.which('yosys-abc')

def source(name):
    m=parse_compilation_model((ROOT/f'examples/{name}.glyph').read_text())
    s=json.loads((ROOT/f'examples/{name}_scenarios.json').read_text())['components']
    return m,s

def candidate(name,strategy='structural'):
    m,s=source(name);g,dom,base,ref,b=_components(m,'step',s,strategy)
    rtl,ref,c=render_reset(base,ref,b,dom,dom.subsets[0],transition='project-sync',datapath='memory-array')
    c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy=strategy)
    return m,rtl,ref,c

def detect(c):
    b=c['base_certificate']
    others=tuple(i for i,p in enumerate(b['state_leaves']) if p[0]!=c['root'])
    ip=tuple(i for i,p in enumerate(b['input_leaves']) if p[0]==c['root_input_field'])
    return detect_memory(c['datapath_witness'],b['state_width'],b['input_width'],others,ip,c['root_compact_width']+len(ip))

class MemoryTests(unittest.TestCase):
    def test_nonpower_two_lane_interleaving_and_source_certificate(self):
        m,rtl,ref,c=candidate('verified_circular_store')
        p=detect(c)
        self.assertEqual((p.depth,p.width),(3,4))
        self.assertEqual(set(p.words),{(0,3,6,9),(1,4,7,10),(2,5,8,11)})
        self.assertEqual(p.read_output,(12,13,14,15))
        self.assertEqual(p.payload,(0,1,2,3))
        self.assertIn('mem_words [0:2]',rtl)
        self.assertIn('output logic [18:0] state',rtl)
        self.assertNotIn('other_state',rtl[rtl.index('// Reset-only compressed'):])
        self.assertEqual(verify_reset(m,json.loads(json.dumps(c)),rtl,ref),c)
        bad=copy.deepcopy(c);bad['memory_witness']['words'].reverse()
        with self.assertRaises(Unsupported):verify_reset(m,bad,rtl,ref)
        # Dense code route preserves the same source-visible layout.
        _,rd,rf,cd=prepare_dense(m,'step',c['observation_contract'],encoding='lex-gray',
             initial_data='equal-data',datapath='memory-array',transition='request-mux')[0]
        self.assertEqual((detect(cd).depth,detect(cd).width),(3,4))
        self.assertEqual(verify_reset(m,cd,rd,rf),cd)

    def test_reject_unqualified_and_malformed_residuals(self):
        m,rtl,ref,c=candidate('verified_circular_store')
        p=detect(c);bad=copy.deepcopy(c)
        bad['datapath_witness']['outputs'][0]['groups'].append(bad['datapath_witness']['outputs'][0]['groups'][0])
        with self.assertRaises(Unsupported):detect(bad)
        bad=copy.deepcopy(c);bad['datapath_witness']['outputs'].pop()
        with self.assertRaises(Unsupported):detect(bad)
        bad=copy.deepcopy(c);bad['datapath_witness']['outputs'][0]['source_bit']=next(j for w in p.words for j in w if j!=bad['datapath_witness']['outputs'][0]['source_bit'])
        with self.assertRaises(Unsupported):detect(bad)
        bad=copy.deepcopy(c)
        for out in bad['datapath_witness']['outputs']:
            if out['source_bit']==p.read_output[0]:
                for i,(mask,poly) in enumerate(out['groups']):
                    if poly==[1<<p.words[0][0]]:
                        out['groups'][i]=(mask,[1<<p.words[0][1]]);break
        with self.assertRaises(Unsupported):detect(bad)
        # A non-memory serial shift must not be silently accepted.
        m,s=source('verified_serial_receiver')
        with self.assertRaises(Unsupported):
            prepare_dense(m,'step',s,encoding='bfs-binary',initial_data='arbitrary',datapath='memory-array')

    @unittest.skipUnless(YOSYS and ABC,'Yosys/ABC required')
    def test_actual_array_sat_and_read_before_write_collision(self):
        m,rtl,ref,c=candidate('verified_circular_store')
        self.assertTrue(sat_reset(YOSYS,rtl,ref,'equal-data')['proved'])
        _,r=synth_reset(YOSYS,ABC,rtl,ref,'equal-data');self.assertTrue(r['netlist_proof']['proved'])
        bad=rtl.replace('mem_read<=mem_words[mem_read_port_address]',
               'mem_read<=(mem_write_enable && mem_write_address == mem_read_port_address) ? mem_payload : mem_words[mem_read_port_address]')
        self.assertNotEqual(bad,rtl)
        with self.assertRaisesRegex(Unsupported,'reset_induction'):
            sat_reset(YOSYS,bad,ref,'equal-data')
        with self.assertRaises(Unsupported):sat_reset(YOSYS,rtl,ref,'arbitrary')
        # Independent generic full-state reference includes every memory bit.
        m,rtl,ref,c=candidate('verified_fifo','shared-support')
        self.assertEqual((detect(c).depth,detect(c).width),(4,8))
        self.assertTrue(sat_reset(YOSYS,rtl,ref,'equal-data')['proved'])
        _,r=synth_reset(YOSYS,ABC,rtl,ref,'equal-data')
        self.assertTrue(r['netlist_proof']['proved'])
