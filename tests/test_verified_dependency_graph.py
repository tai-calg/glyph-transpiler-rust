import copy,json,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.verified_dependency_graph import discover,prepare_graph,verify_graph,run_graph,Unsupported,strongly_connected
from test_verified_coupled import source,specs
ROOT=Path(__file__).resolve().parents[1]
class GraphTests(unittest.TestCase):
    def test_actual_source_dispatch_and_certificate(self):
        for suffix,scenario,expected in (('hybrid_system','hybrid','hybrid'),('coupled_periodic','coupled_periodic','coupled'),('coupled_bank','coupled_bank','coupled-bank')):
            src=ROOT/f'examples/verified_{suffix}.glyph';cfg=json.loads((ROOT/f'examples/verified_{scenario}_scenarios.json').read_text())
            m=CompilationPipeline().compile_text(src.read_text()).model;p=prepare_graph(m,'step',cfg['components'])
            self.assertEqual(p.backend,expected)
            cert=json.loads(json.dumps(p.certificate()));self.assertEqual(verify_graph(m,cert).certificate(),p.certificate())
            bad=copy.deepcopy(cert);bad['graph']['edges']=[];self.assertRaises(Unsupported,verify_graph,m,bad)
            bad=copy.deepcopy(cert);bad['backend']='unknown';self.assertRaises(Unsupported,verify_graph,m,bad)
            cfg['format']='glyph.verified-graph.scenarios.v1';self.assertTrue(run_graph(p,cfg)['all_pass'])
            cfg['components']=copy.deepcopy(cfg['components']);k=next(iter(cfg['components']));cfg['components'][k]['queries'].append({'invalid':True})
            with self.assertRaises(ValueError):run_graph(p,cfg)
    def test_feedback_never_treated_as_independent(self):
        src=source(5);m=CompilationPipeline().compile_text(src).model
        self.assertIn(('control','data'),discover(m,'step').edges)
        feedback=src.replace('ctrl_step(s.control,x.control)','ctrl_step(s.control,CInput(s.data.flag,x.control.hold))')
        m=CompilationPipeline().compile_text(feedback).model;g=discover(m,'step')
        self.assertIn(('data','control'),g.edges);self.assertIn(('control','data'),g.sccs)
        self.assertRaises(Unsupported,prepare_graph,m,'step',specs(5))
        # Combinational inversion is now proved by the separate Boolean
        # wire backend; legacy coupled proof remains unchanged.
        inv=src.replace('s.control.gate','!s.control.gate');m=CompilationPipeline().compile_text(inv).model
        self.assertIn(('control','data'),discover(m,'step').edges)
        p=prepare_graph(m,'step',specs(5));self.assertEqual(p.backend,'multi-control')
        self.assertTrue(any(w[1]=='logic' for w in p.plan.data[0].wires))
        # A data-state feedback operand remains unsupported.
        bad=src.replace('s.control.gate','s.control.gate&s.data.flag');m=CompilationPipeline().compile_text(bad).model
        self.assertRaises(Unsupported,prepare_graph,m,'step',specs(5))
        self.assertEqual(strongly_connected(('a','b','c'),(('a','b'),('b','a'),('b','c'))),(('a','b'),('c',)))
    def test_cli_graph(self):
        src=ROOT/'examples/verified_coupled_periodic.glyph';config=json.loads((ROOT/'examples/verified_coupled_periodic_scenarios.json').read_text());config['format']='glyph.verified-graph.scenarios.v1'
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);sc=r/'sc';sc.write_text(json.dumps(config));out=r/'out';subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(sc),'--function','step','--output',str(out)],check=True,capture_output=True)
            result=json.loads(out.read_text());self.assertTrue(result['all_pass']);self.assertEqual(result['selected_backend'],'coupled')
            q=r/'q';q.write_text(json.dumps(config['components']));cert=r/'cert';cmd=[sys.executable,'-m','glyph.verified_build_cli',str(src),'--backend','graph']
            subprocess.run([*cmd,'--function','step','--queries',str(q),'--certificate',str(cert)],check=True,capture_output=True)
            subprocess.run([*cmd,'--verify',str(cert)],check=True,capture_output=True)
