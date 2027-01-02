import copy,json,os,shutil,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_region import Unsupported
from glyph.verified_rtl_memory_banks import detect_banks
from glyph.verified_rtl_reset import _components,render_reset,sat_reset,synth_reset,verify_reset
from glyph.verified_rtl_encoding import prepare_dense
from glyph.verified_rtl_observed import synth_projected,prove_projected
from glyph.verified_rtl_bram import block_rtl
ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
ABC=os.environ.get('GLYPH_ABC') or shutil.which('yosys-abc')
CELLS=Path(os.environ.get('GLYPH_ICE40_CELLS') or '/absent')

def candidate(name='verified_multi_bank',strategy='memory-banks'):
    m=parse_compilation_model((ROOT/f'examples/{name}.glyph').read_text());spec=json.loads((ROOT/f'examples/{name}_scenarios.json').read_text())['components']
    g,dom,base,ref,b=_components(m,'step',spec,'structural')
    rtl,ref,c=render_reset(base,ref,b,dom,dom.subsets[0],transition='request-mux',datapath=strategy)
    c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural')
    obs=json.loads((ROOT/f'examples/{name}_observation.json').read_text())
    return m,rtl,ref,c,obs

def detect(c):
    b=c['base_certificate'];others=tuple(i for i,p in enumerate(b['state_leaves']) if p[0]!=c['root']);ip=tuple(i for i,p in enumerate(b['input_leaves']) if p[0]==c['root_input_field'])
    return detect_banks(c['datapath_witness'],b['state_width'],b['input_width'],others,ip,c['root_compact_width']+len(ip))

class MemoryBanksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.m,cls.rtl,cls.ref,cls.c,cls.obs=candidate()
    def test_two_banks_and_three_ports(self):
        m,rtl,ref,c=self.m,self.rtl,self.ref,self.c
        p=detect(c);self.assertEqual(sorted((len(b.words),len(b.payload),len(b.reads)) for b in p.banks),[(3,3,1),(4,4,2)])
        # Concurrent writes in separate banks are admitted; no cross-bank alias.
        a,b=p.banks;self.assertTrue(any(x&y for x in a.writes for y in b.writes))
        self.assertEqual(verify_reset(m,json.loads(json.dumps(c)),rtl,ref),c)
        bad=copy.deepcopy(c);bad['memory_witness']['banks'][0]['read_ports'].pop()
        with self.assertRaises(Unsupported):verify_reset(m,bad,rtl,ref)
        with self.assertRaisesRegex(Unsupported,'one 8-bit bank'):block_rtl(c,rtl,self.obs)
    def test_reject_partial_overlapping_lane(self):
        c=copy.deepcopy(self.c);p=detect(c);a,b=p.banks
        target=a.read_outputs[0][0];old=a.words[0][0];new=b.words[0][0]
        for o in c['datapath_witness']['outputs']:
            if o['source_bit']==target:
                o['groups']=[(mask,[1<<new] if poly==[1<<old] else poly) for mask,poly in o['groups']]
        with self.assertRaises(Unsupported):detect(c)
        c=copy.deepcopy(self.c);c['datapath_witness']['outputs'].pop()
        with self.assertRaises(Unsupported):detect(c)
    @unittest.skipUnless(YOSYS and ABC,'Yosys/ABC required')
    def test_actual_source_and_generic_netlist(self):
        self.assertTrue(sat_reset(YOSYS,self.rtl,self.ref,'equal-data')['proved'])
        _,r=synth_reset(YOSYS,ABC,self.rtl,self.ref,'equal-data');self.assertTrue(r['netlist_proof']['proved'])
        # Actual wrong read during simultaneous write is rejected, not just stamp mismatch.
        bad=self.rtl.replace('bank_0_read_1<=bank_0_words[bank_0_read_1_port_address]',
              'bank_0_read_1<=(bank_0_write_enable && bank_0_write_address == bank_0_read_1_port_address) ? bank_0_payload : bank_0_words[bank_0_read_1_port_address]')
        self.assertNotEqual(bad,self.rtl)
        with self.assertRaisesRegex(Unsupported,'reset_induction'):sat_reset(YOSYS,bad,self.ref,'equal-data')
    @unittest.skipUnless(YOSYS and CELLS.is_file(),'Yosys iCE40 required')
    def test_actual_projected_multi_bank_and_clock(self):
        rtl,net,ref,p=synth_projected(YOSYS,ABC,CELLS,self.c,self.rtl,self.ref,self.obs,'ice40')
        self.assertTrue(p['netlist_proof']['proved']);self.assertEqual(p['observed_width'],11)
        relation=p['netlist_proof']['relation'];self.assertTrue(relation['all_witness_bits_driven'])
        self.assertIn('u.bank_0_read_1',relation['witness_wires'])
        bad=net.replace('.C(clk)', '.C(inputs[0])',1);self.assertNotEqual(bad,net)
        with self.assertRaisesRegex(Unsupported,'clock mismatch'):
            prove_projected(YOSYS,bad,self.c,self.ref,self.obs,'ice40',CELLS)
