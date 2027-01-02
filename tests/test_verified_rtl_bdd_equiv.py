import copy,os,shutil,unittest
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_source_bdd import prepare
from glyph.verified_rtl_bdd_equiv import audit_gate_models,normalize,prove_gates,prove
from glyph.verified_region import Unsupported
from scripts.generate_verified_wide_alu import source
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=os.environ.get('GLYPH_ICE40_CELLS')
@unittest.skipUnless(YOSYS and CELLS,'requires actual tools')
class ExactCompositional(unittest.TestCase):
    def test_bundled_basis_and_negative_normalized_maps(self):
        self.assertTrue(audit_gate_models(YOSYS)['equivalent'])
        rtl,ref,c=prepare(parse_compilation_model(source(6)),'step','bdd-alu-shared')
        module,_=normalize(YOSYS,rtl)
        self.assertTrue(prove_gates(module,c)['equivalent'])
        # Explicit unknown at a registered D input must never be chosen as
        # a convenient value. It is an independent universally quantified bit.
        for kind in ('x','0'):
            bad=copy.deepcopy(module)
            cell=next(v for v in bad['cells'].values() if v['type']=='$_DFF_P_')
            cell['connections']['D']=[kind]
            with self.assertRaises(Unsupported):prove_gates(bad,c)
        bad=copy.deepcopy(module);cell=next(v for v in bad['cells'].values() if v['type'].startswith('$_DFF'))
        cell['connections']['C']=bad['ports']['load']['bits']
        with self.assertRaises(Unsupported):prove_gates(bad,c)
        bad=copy.deepcopy(module);bad['ports']['state']['bits'][0]=bad['ports']['state']['bits'][1]
        with self.assertRaises(Unsupported):prove_gates(bad,c)
    def test_disjoint_cone_fallback_and_nonvacuity(self):
        from unittest.mock import patch
        from glyph.verified_rtl_ice40 import proof_library
        from glyph.verified_rtl_load_fabric import synth
        rtl,ref,c=prepare(parse_compilation_model(source(8)),'step','bdd-alu-shared')
        net,_=synth(YOSYS,CELLS,rtl,ref,c)
        lib,_=proof_library(CELLS)
        m,_=normalize(YOSYS,lib+'\n'+net)
        # Force the existing cap down in a controlled test, not up.
        with patch('glyph.verified_rtl_source_bdd.MAX_NODES',1600):
            p=prove_gates(m,c)
            self.assertEqual(p['proof_method'],'canonical-compositional-BDD-disjoint-output-cones')
            self.assertEqual(tuple(p['proved_state_indices']),tuple(range(9)))
            self.assertTrue(all(z['canonical_bdd_nodes']<1600 for z in p['proof_cones']))
            bad=copy.deepcopy(m)
            ff=next(z for z in bad['cells'].values() if z['type']=='$_DFF_P_')
            ff['connections']['D']=['0']
            with self.assertRaises(Unsupported):prove_gates(bad,c)
    def test_actual_mapped_primitive_mutation(self):
        from glyph.verified_rtl_load_fabric import synth,verify_mapped
        import re
        rtl,ref,c=prepare(parse_compilation_model(source(6)),'step','bdd-alu-shared')
        net,z=synth(YOSYS,CELLS,rtl,ref,c)
        self.assertTrue(z['netlist_proof']['gate_basis_proof']['equivalent'])
        # Clock mutation rejects before local proof. Flip a registered
        # marker FF data wire to a constant to force an observable mismatch.
        bad=re.sub(r'(SB_DFF\s+[^;]+?\.D\()[^)]*(\))',r"\g<1>1'b0\2",net,count=1,flags=re.S)
        self.assertNotEqual(bad,net)
        with self.assertRaises(Unsupported):verify_mapped(YOSYS,CELLS,bad,ref,c)
