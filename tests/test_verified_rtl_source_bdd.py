import json,copy,os,shutil,unittest
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_region import Unsupported
from glyph.verified_rtl_source_bdd import Manager,prepare
from glyph.verified_rtl_opt import candidates,verify_optimized
from glyph.verified_rtl import sat_verify
from scripts.generate_verified_wide_alu import source
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=os.environ.get('GLYPH_ICE40_CELLS')

class SourceBDD(unittest.TestCase):
    def test_manager_exact_all_three_bit_functions(self):
        # Exhaustively construct truth-table functions via Shannon, and
        # compare canonical apply against independent truth-table bit ops.
        m=Manager((2,0,1));nodes=[]
        def tree(mask,level=0,access=0):
            if level==3:return (mask>>access)&1
            v=m.order[level]
            return m.mk(v,tree(mask,level+1,access),tree(mask,level+1,access|(1<<v)))
        for mask in range(256):
            n=tree(mask);nodes.append(n)
            self.assertEqual(sum(m.evaluate(n,z)<<z for z in range(8)),mask)
        self.assertEqual(len(set(nodes)),256)
        for a in range(256):
            for b in range(256):
                self.assertEqual(m.xor(nodes[a],nodes[b]),nodes[a^b])
                self.assertEqual(m.mul(nodes[a],nodes[b]),nodes[a&b])
        for mask,n in enumerate(nodes):
            for bit in range(3):
                for value in (False,True):
                    c=m.cofactor(n,{bit:value},{})
                    self.assertEqual(sum(m.evaluate(c,z)<<z for z in range(8)),sum(((mask>>((z&~(1<<bit))|(int(value)<<bit)))&1)<<z for z in range(8)))
    def test_wide_source_and_mutation(self):
        for w in (16,30):
            model=parse_compilation_model(source(w))
            opts,reject=candidates(model,'step')
            self.assertEqual(set(opts),{'bdd-structural','bdd-alu','bdd-alu-shared'} if w==16 else {'bdd-dag-structural','bdd-dag-alu','bdd-dag-alu-shared','bdd-dag-alu-shared-dc'})
            self.assertIn('ANF term budget',reject['partitioned-source'])
            rtl,ref,c=opts['bdd-alu-shared' if w==16 else 'bdd-dag-alu-shared']
            self.assertEqual(c['alu_plans'][0]['operations'],('add','sub','hold','hold'))
            self.assertEqual(c['alu_plans'][0]['width'],w)
            self.assertEqual(verify_optimized(model,json.loads(json.dumps(c)),rtl,ref),c)
            bad=copy.deepcopy(c);bad['reference_bdd_roots']=bad['reference_bdd_roots'][:-1]
            with self.assertRaises(Unsupported):verify_optimized(model,bad,rtl,ref)
        broken=parse_compilation_model(source(16,True))
        with self.assertRaises(Unsupported):prepare(broken,'step','bdd-alu-shared')
    def test_state_dependent_guard_rejected(self):
        with self.assertRaises(Unsupported):prepare(parse_compilation_model(source(8).replace('  x.keep >>','  s.flag >>')),'step','bdd-structural')
    @unittest.skipUnless(YOSYS and CELLS,'iCE40 tools required')
    def test_actual_16bit_and_wrong_shared_carry(self):
        from glyph.verified_rtl_load_fabric import synth
        rtl,ref,c=prepare(parse_compilation_model(source(16)),'step','bdd-alu-shared')
        _,z=synth(YOSYS,CELLS,rtl,ref,c)
        self.assertTrue(z['netlist_proof']['equivalent'])
        bad=rtl.replace("+ 16'(alu_subtract_0)",'')
        self.assertNotEqual(bad,rtl)
        from glyph.verified_rtl_bdd_equiv import prove
        with self.assertRaises(Unsupported):prove(YOSYS,bad,c)
