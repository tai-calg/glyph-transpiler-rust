import copy,json,os,shutil,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_domain import prepare_rtl_domain
from glyph.verified_rtl_reset import _components,render_reset,verify_reset,Unsupported
from glyph.verified_rtl_bram import block_rtl,synth_bram,prove_bram
ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=Path(os.environ.get('GLYPH_ICE40_CELLS') or
           (str(Path(YOSYS).resolve().parent.parent/'share/yosys/ice40/cells_sim.v') if YOSYS else '/absent'))
def candidate(name):
    m=parse_compilation_model((ROOT/f'examples/{name}.glyph').read_text())
    s=json.loads((ROOT/f'examples/{name}_scenarios.json').read_text())['components']
    g,dom,base,ref,b=_components(m,'step',s,'structural')
    bits=tuple(range(len(dom.fields)-1))
    if bits not in dom.subsets:bits=dom.subsets[0]
    r,f,c=render_reset(base,ref,b,dom,bits,transition='request-mux',datapath='memory-array')
    c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural')
    return m,s,b,r,f,c

class BlockTests(unittest.TestCase):
    def test_explicit_rtl_domain_matches_whole_source_anf(self):
        m,s,b,r,f,c=candidate('verified_block_store')
        self.assertEqual(c['graph_certificate']['mode'],'source_closed_rtl_domain_v1')
        self.assertEqual(c['graph_certificate']['whole_source_anf_transition_rows'],128)
        self.assertEqual(verify_reset(m,c,r,f),c)
        bad=copy.deepcopy(s);bad['data']['queries']=[{'name':'unproved'}]
        with self.assertRaises(Unsupported):prepare_rtl_domain(m,'step',bad,b)
        bad=json.loads(json.dumps(b));bad['source_anf'][0]=[1<<(b['state_width']+b['input_width']-1)]
        with self.assertRaisesRegex(Unsupported,'depends on noncontroller'):
            prepare_rtl_domain(m,'step',s,bad)
        bad=json.loads(json.dumps(b));bad['source_anf'][0]=[]
        with self.assertRaisesRegex(Unsupported,'truth mismatch'):
            prepare_rtl_domain(m,'step',s,bad)

    def test_no_rw_check_not_admitted_for_fifo_collision(self):
        m,s,b,r,f,c=candidate('verified_fifo')
        obs=json.loads((ROOT/'examples/verified_fifo_observation.json').read_text())
        with self.assertRaisesRegex(Unsupported,'same-word collision'):block_rtl(c,r,obs)

    @unittest.skipUnless(YOSYS and CELLS.is_file(),'Yosys and bundled iCE40 models required')
    def test_real_block_memory_trace_row_collision_free_and_clock_negative(self):
        m,s,b,r,f,c=candidate('verified_block_store')
        obs=json.loads((ROOT/'examples/verified_block_store_observation.json').read_text())
        src,net,reference,res=synth_bram(YOSYS,CELLS,c,r,f,obs)
        self.assertIn('no_rw_check',src);self.assertEqual(res['bram'],1)
        p=res['netlist_proof']
        self.assertTrue(p['proved']);self.assertTrue(p['logical_same_word_collision_free'])
        self.assertTrue(p['physical_row_collision_free'])
        self.assertEqual(len(set(map(tuple,p['relation']['locations']))),32)
        bad=net.replace('.WCLK(clk)', '.WCLK(inputs[0])',1)
        self.assertNotEqual(bad,net)
        with self.assertRaisesRegex(Unsupported,'source positive-edge clock'):
            prove_bram(YOSYS,CELLS,bad,c,f,obs)
