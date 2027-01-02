import itertools,os,shutil,unittest
from glyph.verified_rtl_control_expr import minimize,expressions
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_opt import prepare_optimized
from glyph.verified_region import Unsupported
from scripts.generate_verified_wide_alu import source
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=os.environ.get('GLYPH_ICE40_CELLS')
class ControlMinimization(unittest.TestCase):
    def test_every_disjoint_care_mask(self):
        for k in (1,2):
            n=1<<k;best=expressions(k,'s')
            for vals in itertools.product((0,1,None),repeat=n):
                ones=sum(1<<i for i,v in enumerate(vals) if v==1)
                zeros=sum(1<<i for i,v in enumerate(vals) if v==0)
                expr,table,cost=minimize(k,'s',ones,zeros)
                self.assertEqual(table&ones,ones);self.assertFalse(table&zeros)
                self.assertEqual(cost,min(v[0] for t,v in best.items() if t&ones==ones and not t&zeros))
    @unittest.skipUnless(YOSYS and CELLS,'actual technology tools required')
    def test_exact_shared_control_and_mixed_logic(self):
        from glyph.verified_rtl_bdd_equiv import prove
        from glyph.verified_rtl_load_fabric import synth
        s=source(16)
        for mixed in (False,True):
            if mixed:
                vals='Vector('+','.join(f'(s.word.q{i}!=x.arg.q{i})' for i in range(16))+')'
                text=s.replace('  x.keep >> State(s.word,x.marker)',f'  x.keep & x.sel >> State({vals},x.marker)\n  x.keep >> State(s.word,x.marker)')
            else:text=s
            m=parse_compilation_model(text);a,b,c=prepare_optimized(m,'step','bdd-dag-alu-shared-dc')
            self.assertEqual(c['alu_plans'][0]['operations'],('add','sub','hold','xor' if mixed else 'hold'))
            self.assertIn('wire alu_subtract_0 = alu_select_0[0];',a)
            _,z=synth(YOSYS,CELLS,a,b,c);self.assertTrue(z['netlist_proof']['equivalent'])
            bad=a.replace('wire alu_subtract_0 = alu_select_0[0];','wire alu_subtract_0 = alu_select_0[1];')
            with self.assertRaises(Unsupported):prove(YOSYS,bad,c)
