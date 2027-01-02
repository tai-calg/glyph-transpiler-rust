import json,unittest
from pathlib import Path
from unittest.mock import patch
from glyph.assembly_frontend import parse_compilation_model
from glyph.compilation import CompilationPipeline
from glyph.verified_multi_control import prepare_multi
from glyph.verified_affine import prepare_affine
from glyph.verified_region import Unsupported
from test_verified_multi_control import source,specs
class MultiLaneProofTests(unittest.TestCase):
    def test_same_certificate_and_diagnostics(self):
        for n in (3,7,13,63):
            src=source(n);a=CompilationPipeline().compile_text(src).model;b=parse_compilation_model(src)
            p=prepare_multi(a,'step',specs(n));q=prepare_multi(b,'step',specs(n),diagnostics='lanes')
            self.assertEqual(p.certificate(),q.certificate())
    def test_bad_lane_results_fail_not_fallback(self):
        src=source(7);m=parse_compilation_model(src)
        from glyph.verified_boolean_diagnostics import ConcreteLanes
        fn=ConcreteLanes.results
        def bad(self,*a,**kw):
            x=list(fn(self,*a,**kw));x[0]^=1;return tuple(x)
        with patch.object(ConcreteLanes,'results',bad):
            with self.assertRaisesRegex(Unsupported,'reference mismatch'):prepare_multi(m,'step',specs(7),diagnostics='lanes')
        with patch.object(ConcreteLanes,'results',side_effect=Unsupported('not admitted')):
            self.assertEqual(prepare_multi(m,'step',specs(7),diagnostics='lanes').certificate(),prepare_multi(m,'step',specs(7)).certificate())
    def test_installed_runtime_auto_cli_and_explicit_budget_fallback(self):
        import shutil,subprocess,sys,tempfile,hashlib
        if not shutil.which('g++'):self.skipTest('g++ required')
        from glyph.verified_multi_resident import build
        from glyph.verified_multi_control import MultiAutoSession
        from test_verified_multi_native import clocks_source
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as d:
            path=Path(d);lib=build(path/'r.so');src=root/'examples/verified_multi_control.glyph';cfg=root/'examples/verified_multi_control_scenarios.json'
            out=path/'out.json'
            subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(cfg),'--function','step','--output',str(out),'--multi-executor','auto','--multi-resident-runtime',str(lib),'--multi-resident-runtime-sha256',hashlib.sha256(lib.read_bytes()).hexdigest()],check=True,capture_output=True)
            got=json.loads(out.read_text());self.assertEqual(got['selected_executor'],'resident-cycle');self.assertTrue(got['all_pass'])
            self.assertEqual(got['native_process_count'],0)
            m=parse_compilation_model(clocks_source(17,19,identity=False));p=prepare_multi(m,'step',specs(3),diagnostics='lanes')
            st={'a':{'phase':'AP0','gate':True},'b':{'phase':'BPhaseP0','gate':True},'data':{'a0':True,'a1':False,'a2':False}}
            u={'control':{'reset':False,'hold':False},'ext':{'inject':False,'mix':False}}
            case={'format':'glyph.verified-multi-control.scenarios.v1','components':specs(3),'scenarios':[{'name':'long','ticks':10000,'initial_state':st,'initial_input':u,'events':[],'assertions':{k:[] for k in st}}]}
            with MultiAutoSession(p,executor='auto',resident_binary=lib) as s:
                r=s.run(case);self.assertEqual(r['selected_executor'],'native-tick');self.assertIn('resident_rejected',r['cost_estimate'])
            with MultiAutoSession(p,executor='resident',resident_binary=lib) as s:
                with self.assertRaisesRegex(Unsupported,'joint resident table budget'):s.run(case)
