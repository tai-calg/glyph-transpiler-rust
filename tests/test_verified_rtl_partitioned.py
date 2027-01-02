import copy,json,os,shutil,unittest
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl import prepare_rtl,truth,sat_verify
from glyph.verified_rtl_opt import candidates,prepare_optimized,verify_optimized
from glyph.verified_region import Unsupported
from glyph.verified_rtl_partitioned import source_partition
from scripts.generate_verified_modular_alu import source
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=os.environ.get('GLYPH_ICE40_CELLS')
class Partitioned(unittest.TestCase):
    def test_8bit_overflow_source_partition_not_limit_raise(self):
        m=parse_compilation_model(source(8))
        with self.assertRaises(Unsupported):prepare_rtl(m,'step')
        opts,reject=candidates(m,'step')
        self.assertEqual(set(opts),{'partitioned-structural','partitioned-alu','partitioned-alu-shared'})
        self.assertIn('ANF term budget',reject['unpartitioned-source'])
        rtl,ref,c=opts['partitioned-alu-shared']
        self.assertEqual(c['alu_plans'][0]['operations'],('add','sub','hold','hold'))
        self.assertEqual(c['controls'],(17,18));self.assertLessEqual(max(len(r) for tab in c['partition_anf'] for r in tab),4096)
        self.assertEqual(verify_optimized(m,json.loads(json.dumps(c)),rtl,ref),c)
        bad=copy.deepcopy(c);bad['partition_anf']=bad['partition_anf'][:-1]
        with self.assertRaises(Unsupported):verify_optimized(m,bad,rtl,ref)
        for a in (0,1,63,127,128,255,511):
            for b in (0,1,255,256,511,512,768,1023,2047):
                k=(b>>8)&3;z=a|(b<<9);out=c['partition_anf'][k]
                expected=(a&255) if k>=2 else ((a-b)&255 if k==1 else (a+b)&255)
                expected|=(b>>10&1)<<8
                self.assertEqual(sum(int(truth(r,z))<<i for i,r in enumerate(out)),expected)
                vals=[False,True]
                for v,lo,hi in c['reference_dag_nodes']:vals.append(vals[hi if z>>v&1 else lo])
                self.assertEqual(sum(int(vals[r])<<i for i,r in enumerate(c['reference_dag_roots'][k*9:(k+1)*9])),expected)
        bad=copy.deepcopy(c);bad['reference_dag_roots']=bad['reference_dag_roots'][:-1]
        with self.assertRaises(Unsupported):verify_optimized(m,bad,rtl,ref)
    def test_fixed_state_controls_precluded(self):
        m=parse_compilation_model(source(4).replace('  x.keep >>','  s.flag >>'))
        with self.assertRaises(Unsupported):source_partition(m,'step')
    def test_unknown_operation_not_admitted(self):
        m=parse_compilation_model(source(4,True))
        with self.assertRaises(Unsupported):prepare_optimized(m,'step','partitioned-alu-shared')
    @unittest.skipUnless(YOSYS and CELLS,'iCE40 tools required')
    def test_actual_8bit_shared_and_wrong_mutation(self):
        from glyph.verified_rtl_load_fabric import synth
        rtl,ref,c=prepare_optimized(parse_compilation_model(source(8)),'step','partitioned-alu-shared')
        _,z=synth(YOSYS,CELLS,rtl,ref,c)
        self.assertTrue(z['netlist_proof']['equivalent'])
        bad=rtl.replace("+ 8'(alu_subtract_0)",'')
        self.assertNotEqual(bad,rtl)
        with self.assertRaises(Unsupported):sat_verify(YOSYS,bad,ref,sequential=False)
