import os,shutil,unittest,json
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_opt import candidates,verify_optimized
from glyph.verified_rtl_source_bdd import groups,prepare
from glyph.verified_region import Unsupported
from scripts.generate_verified_nested_alu import source
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=os.environ.get('GLYPH_ICE40_CELLS')
class NestedALU(unittest.TestCase):
    def test_nested_group_maximal_partition_and_cross_carry(self):
        model=parse_compilation_model(source(32));opts,_=candidates(model,'step')
        rtl,ref,c=opts['bdd-dag-alu-shared-dc']
        self.assertEqual(len(c['alu_plans']),1)
        self.assertEqual(c['alu_plans'][0]['width'],32)
        self.assertIn((0,32),groups(c['state_leaves']))
        self.assertEqual(verify_optimized(model,json.loads(json.dumps(c)),rtl,ref),c)
        bad=parse_compilation_model(source(32,16,True))
        r,b,p=prepare(bad,'step','bdd-dag-alu-shared-dc')
        self.assertNotIn(32,[z['width'] for z in p['alu_plans']])
        self.assertIn(16,[z['width'] for z in p['alu_plans']])
    @unittest.skipUnless(YOSYS and CELLS,'actual tools required')
    def test_nested32_actual_and_wrong_cross_word_mutation(self):
        from glyph.verified_rtl_load_fabric import synth
        from glyph.verified_rtl_bdd_equiv import prove
        a,b,c=prepare(parse_compilation_model(source(32)),'step','bdd-dag-alu-shared-dc')
        _,z=synth(YOSYS,CELLS,a,b,c);self.assertTrue(z['netlist_proof']['equivalent'])
        bad=a.replace("+ 32'(alu_subtract_0)",'')
        with self.assertRaises(Unsupported):prove(YOSYS,bad,c)
