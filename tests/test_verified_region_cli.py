import json,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(shutil.which('g++'),'g++ required')
class WorkflowTest(unittest.TestCase):
    def test_drift_batch(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'result.json'
            cmd=[sys.executable,str(ROOT/'scripts/glyph_sim_recovered.py'),str(ROOT/'examples/verified_drift_work_pause.glyph'),
                 str(ROOT/'examples/verified_drift_scenarios.json'),'--function','step','--output',str(out)]
            r=subprocess.run(cmd,capture_output=True,text=True);self.assertEqual(r.returncode,0,r.stderr)
            x=json.loads(out.read_text());self.assertTrue(x['all_pass'])
            self.assertEqual(x['scenarios'][0]['first_tick']['Done'],99999997)
            self.assertGreater(x['scenarios'][0]['diagnostic']['drift_skipped'],99000000)
            self.assertEqual(x['scenarios'][1]['counts']['Done'],0)
            old=out.read_bytes();self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,2);self.assertEqual(old,out.read_bytes())

    def test_finite_workflow(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'out.json'
            cmd=[sys.executable,str(ROOT/'scripts/glyph_sim_recovered.py'),str(ROOT/'examples/recovered_finite_two_channels.glyph'),
                 str(ROOT/'examples/recovered_finite_scenarios.json'),'--function','step','--backend','finite','--output',str(out)]
            r=subprocess.run(cmd,capture_output=True,text=True);self.assertEqual(r.returncode,0,r.stderr)
            result=json.loads(out.read_text());self.assertTrue(result['all_pass'])
            self.assertEqual(result['scenarios'][0]['assertions'][0]['first_tick'],1)
            self.assertEqual(result['scenarios'][0]['assertions'][1]['count'],0)
