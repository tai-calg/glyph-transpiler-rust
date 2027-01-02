import json,os,re,shutil,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_region import Unsupported
from glyph.verified_rtl_reset import _components,render_reset
from glyph.verified_rtl_bram import block_rtl,synth_bram,derive_relation,prove_bram
from glyph.verified_rtl_fabric_auto import eligible,synth_auto
from scripts.generate_verified_masked_store_offset import generate
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys');CELLS=Path(os.environ.get('GLYPH_ICE40_CELLS') or '/absent')

def candidate(offset):
    m=parse_compilation_model(generate(offset));spec={'control':{'backend':'finite','queries':[]},'data':{'backend':'rtl','queries':[]}};g,d,b,r,c0=_components(m,'step',spec,'structural');rtl,ref,c=render_reset(b,r,c0,d,d.subsets[0],transition='request-mux',datapath='memory-masked');c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural');return c,rtl,ref,{'fields':[['data',f'q{i}'] for i in range(8)]}

class MaskedBRAMTests(unittest.TestCase):
    def test_source_admission(self):
        c,r,f,o=candidate(0)
        for layout in ('masked-packed','masked-row'):
            with self.assertRaisesRegex(Unsupported,'same-word collision'):block_rtl(c,r,o,layout=layout)
        self.assertEqual(eligible(c,1)[0],['ice40'])
        c,r,f,o=candidate(1);self.assertEqual(eligible(c,1)[0],['ice40','ice40-bram-masked-packed','ice40-bram-masked-row'])
        with self.assertRaises(Unsupported):block_rtl(c,r,o,layout='versioned-row')
    @unittest.skipUnless(YOSYS and CELLS.is_file(),'Yosys/iCE40 required')
    def test_actual_modes_partial_mask_and_row_proof(self):
        c,r,f,o=candidate(1);_,net,_,p=synth_bram(YOSYS,CELLS,c,r,f,o,layout='masked-packed');q=p['netlist_proof'];self.assertTrue(q['proved'] and q['physical_bit_collision_free']);self.assertFalse(q['physical_row_collision_free']);self.assertEqual(q['relation']['write_mode'],0);self.assertEqual(q['relation']['read_mode'],1)
        _,net,_,p=synth_bram(YOSYS,CELLS,c,r,f,o,layout='masked-row');q=p['netlist_proof'];self.assertTrue(q['proved'] and q['physical_row_collision_free']);self.assertEqual(len(set(x[0] for x in q['relation']['locations'])),4)
        bad,n=re.subn(r'\.MASK\([^)]*\)',".MASK(16'h0000)",net,count=1);self.assertEqual(n,1);self.assertNotEqual(bad,net)
        # Reconstruct actual read-derived relation for the corrupt netlist;
        # failure must come from actual model checking rather than hashes.
        derive_relation(YOSYS,CELLS,bad,c,o,layout='masked-row')
        with self.assertRaisesRegex(Unsupported,'block proof (base|induction)'):prove_bram(YOSYS,CELLS,bad,c,f,o,layout='masked-row')
