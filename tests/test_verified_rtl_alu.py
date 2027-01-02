import json,os,shutil,unittest
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_region import Unsupported
from glyph.verified_rtl_opt import prepare_optimized,candidates,verify_optimized
from glyph.verified_rtl import truth,sat_verify
from scripts.generate_verified_modular_alu import source
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=os.environ.get('GLYPH_ICE40_CELLS')
class ALU(unittest.TestCase):
    def test_exact_control_family_and_certificate(self):
        m=parse_compilation_model(source(4))
        for label in ('modular-alu','modular-alu-shared'):
            rtl,ref,c=prepare_optimized(m,'step',label)
            self.assertEqual(c['alu_plans'][0]['operations'],('add','sub','hold','hold'))
            self.assertEqual(verify_optimized(m,json.loads(json.dumps(c)),rtl,ref),c)
            for a in range(32):
                for b in range(128):
                    z=(a&15) if b&32 else ((a-b)&15 if b&16 else (a+b)&15)
                    z|=(b>>6&1)<<4
                    self.assertEqual(sum(int(truth(row,a|(b<<5)))<<i for i,row in enumerate(c['source_anf'])),z)
        with self.assertRaises(Unsupported):prepare_optimized(parse_compilation_model(source(4,True)),'step','modular-alu')
    @unittest.skipUnless(YOSYS and CELLS,'iCE40 tools required')
    def test_actual_two_implementations_and_bad_carry(self):
        from glyph.verified_rtl_load_fabric import synth
        m=parse_compilation_model(source(6))
        for label in ('modular-alu','modular-alu-shared'):
            rtl,ref,c=prepare_optimized(m,'step',label)
            _,z=synth(YOSYS,CELLS,rtl,ref,c)
            self.assertTrue(z['netlist_proof']['equivalent'])
            if label.endswith('shared'):
                bad=rtl.replace("+ 6'(alu_subtract_0)",'')
                self.assertNotEqual(bad,rtl)
                with self.assertRaises(Unsupported):sat_verify(YOSYS,bad,ref,sequential=False)
