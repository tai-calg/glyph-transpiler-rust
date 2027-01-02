import copy,json,os,shutil,unittest
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_source_gates import inline_cost,lower,INLINE_EXPANSION_BUDGET
from glyph.verified_rtl_opt import candidates,verify_optimized
from glyph.verified_region import Unsupported
from scripts.generate_verified_wide_alu import source
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=os.environ.get('GLYPH_ICE40_CELLS')
class StructuralGateSource(unittest.TestCase):
    def test_estimate_and_source_policy(self):
        narrow=parse_compilation_model(source(16));wide=parse_compilation_model(source(30))
        self.assertLess(inline_cost(narrow,'step'),INLINE_EXPANSION_BUDGET)
        self.assertGreater(inline_cost(wide,'step'),INLINE_EXPANSION_BUDGET)
        rtl,z=lower(wide,'step')
        self.assertNotIn('function automatic',rtl);self.assertGreater(z['source_gate_reachable_nodes'],500)
        opts,reject=candidates(wide,'step');self.assertIn('source-inline-budget',reject)
        self.assertEqual(set(opts),{'bdd-dag-structural','bdd-dag-alu','bdd-dag-alu-shared','bdd-dag-alu-shared-dc'})
        rtl,ref,c=opts['bdd-dag-alu-shared']
        self.assertEqual(verify_optimized(wide,json.loads(json.dumps(c)),rtl,ref),c)
        bad=copy.deepcopy(c);bad['source_gate_graph_sha256']='0'*64
        with self.assertRaises(Unsupported):verify_optimized(wide,bad,rtl,ref)
    @unittest.skipUnless(YOSYS and CELLS,'requires actual tools')
    def test_wide_actual_sharing_and_negative(self):
        from glyph.verified_rtl_bdd_equiv import prove
        from glyph.verified_rtl_load_fabric import synth
        m=parse_compilation_model(source(30));a,b,c=candidates(m,'step')[0]['bdd-dag-alu-shared']
        _,p=synth(YOSYS,CELLS,a,b,c)
        self.assertTrue(p['netlist_proof']['equivalent'])
        self.assertTrue(p['netlist_proof']['gate_basis_proof']['equivalent'])
        bad=a.replace("+ 30'(alu_subtract_0)",'')
        self.assertNotEqual(bad,a)
        with self.assertRaises(Unsupported):prove(YOSYS,bad,c)
