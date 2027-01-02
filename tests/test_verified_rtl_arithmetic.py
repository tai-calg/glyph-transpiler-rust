import copy,json,os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl import prepare_rtl,sat_verify,synthesize_rtl,truth
from glyph.verified_region import Unsupported
from glyph.verified_rtl_opt import candidates,prepare_optimized,verify_optimized
from scripts.generate_verified_modular_add import source
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
ABC=os.environ.get('GLYPH_ABC') or shutil.which('yosys-abc')

class Arithmetic(unittest.TestCase):
    def test_all_inputs_modular_add_and_enable(self):
        for enable,low in ((False,False),(True,False),(True,True)):
            m=parse_compilation_model(source(4,enable,low));rtl,ref,c=prepare_optimized(m,'step','modular-add')
            p=c['arithmetic_plans'];self.assertEqual(p,({'state_offset':0,'input_offset':0,'width':4,'enable':(4,not low) if enable else None},))
            self.assertIn('current_state[3:0] + inputs[3:0]',rtl)
            self.assertIn('assign next_state[4] = arithmetic_original[4]',rtl)
            self.assertEqual(verify_optimized(m,json.loads(json.dumps(c)),rtl,ref),c)
            # Exhaustive check of source canonical algebra including unrelated bit.
            for a in range(32):
                for b in range(64):
                    e=((a+b)&15) if not enable or bool(b&16)!=low else a&15
                    expected=e|((b>>5&1)<<4)
                    self.assertEqual(sum(int(truth(row,a|(b<<5)))<<j for j,row in enumerate(c['source_anf'])),expected)
            bad=copy.deepcopy(c);bad['arithmetic_plans'][0]['width']=3
            with self.assertRaises(Unsupported):verify_optimized(m,bad,rtl,ref)
    def test_wrong_carry_is_not_arithmetic(self):
        m=parse_compilation_model(source(4,True,False,True))
        with self.assertRaises(Unsupported):prepare_optimized(m,'step','modular-add')
        self.assertNotIn('modular-add',candidates(m,'step')[0])
    @unittest.skipUnless(YOSYS,'requires Yosys')
    def test_actual_sat_source_and_mapped(self):
        m=parse_compilation_model(source(8,True));rtl,ref,c=prepare_optimized(m,'step','modular-add')
        self.assertTrue(sat_verify(YOSYS,rtl,ref)['equivalent'])
        with self.assertRaises(Unsupported):
            sat_verify(YOSYS,rtl.replace(' + inputs[7:0]',' - inputs[7:0]'),ref,sequential=False)
        net,r=synthesize_rtl(YOSYS,rtl,ref,abc=ABC)
        self.assertTrue(r['netlist_proof']['equivalent'])
    @unittest.skipUnless(YOSYS,'requires Yosys')
    def test_cli_reverify_artifact(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=p/'source.glyph';s.write_text(source(4,True,True))
            cmd=[sys.executable,'-m','glyph.verified_rtl_cli',str(s),'--output',str(p/'rtl.sv'),'--reference',str(p/'ref.sv'),'--yosys',YOSYS]
            subprocess.run(cmd+['--function','step','--certificate',str(p/'cert.json'),'--strategy','modular-add'],check=True,capture_output=True)
            subprocess.run(cmd+['--verify',str(p/'cert.json')],check=True,capture_output=True)
