import json,os,shutil,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_region import Unsupported
from glyph.verified_rtl_load_fabric import run,verify,synth,verify_mapped,rank
from glyph.verified_rtl_opt import prepare_optimized
from scripts.generate_verified_modular_add import source
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=os.environ.get('GLYPH_ICE40_CELLS')
@unittest.skipUnless(YOSYS and CELLS,'iCE40 tools required')
class LoadFabric(unittest.TestCase):
    def test_actual_mapping_and_clock_mutation(self):
        m=parse_compilation_model(source(4,True));rtl,ref,c=prepare_optimized(m,'step','modular-add')
        net,z=synth(YOSYS,CELLS,rtl,ref,c)
        self.assertGreater(z['carry'],0)
        self.assertTrue(z['netlist_proof']['equivalent'])
        # Actual primitive clock connection must remain original source clock.
        bad=net.replace('.C(clk)',".C(load)",1)
        self.assertNotEqual(bad,net)
        with self.assertRaises(Unsupported):verify_mapped(YOSYS,CELLS,bad,ref,c)
    def test_complete_source_portfolio_and_rank_audit(self):
        m=parse_compilation_model(source(3,True))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);z=run(m,'step',YOSYS,CELLS,'lut',p)
            self.assertIn('modular-add',[r['strategy'] for r in z['accepted']])
            self.assertEqual(z['selected'],min(z['accepted'],key=lambda x:rank(x,'lut'))['strategy'])
            self.assertEqual(verify(m,YOSYS,CELLS,p),z)
            z['accepted'][0]['lut4']+=1
            (p/'portfolio.json').write_text(json.dumps(z))
            with self.assertRaises(Unsupported):verify(m,YOSYS,CELLS,p)
