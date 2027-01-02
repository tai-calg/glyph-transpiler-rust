import unittest
from unittest.mock import patch
from types import SimpleNamespace
from glyph.verified_resident_dispatch import plan_bdd
from glyph.verified_region import Unsupported

class ResidentDispatch(unittest.TestCase):
    def test_structural_hint_and_unsupported_only_fallback(self):
        p=SimpleNamespace(cert={'state_width':33},semantic_vectors=[{'width':32,'operations':['hold','add','sub']}])
        calls=[]
        def lower(name,result=None,error=None):
            def run(*args,**kwargs):
                calls.append(name+("-mixed" if kwargs.get("mixed") else ""))
                if error:raise error
                return result
            return run
        prefix='glyph.verified_resident_dispatch.'
        with patch(prefix+'finite_plan',lower('finite',error=Unsupported('finite'))),patch(prefix+'affine_plan',lower('affine',1)),patch(prefix+'modular_plan',lower('modular',2)):
            self.assertEqual(plan_bdd(p,'pulse',None),2)
            self.assertEqual(calls,['finite','modular'])
            calls.clear();p.semantic_vectors=[]
            self.assertEqual(plan_bdd(p,'pulse',None),1)
            self.assertEqual(calls,['finite','finite-mixed','finite-mixed','affine'])
        p.semantic_vectors=[{'width':32,'operations':['add']}];calls.clear()
        with patch(prefix+'finite_plan',lower('finite',error=Unsupported('finite'))),patch(prefix+'affine_plan',lower('affine',1)),patch(prefix+'modular_plan',lower('modular',error=Unsupported('pulse'))):
            self.assertEqual(plan_bdd(p,'pulse',None),1)
            self.assertEqual(calls,['finite','modular','affine'])
        with patch(prefix+'finite_plan',lower('finite',error=Unsupported('finite'))),patch(prefix+'affine_plan',lower('affine',1)),patch(prefix+'modular_plan',lower('modular',error=AssertionError('proof failure'))):
            with self.assertRaises(AssertionError):plan_bdd(p,'pulse',None)
