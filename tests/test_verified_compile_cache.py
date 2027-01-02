import json,shutil,subprocess,tempfile,unittest,sys,os
from pathlib import Path
from glyph.verified_compile_cache import compile_native
ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(shutil.which('g++'),'g++ required')
class Cache(unittest.TestCase):
    def test_content_identity_tampering_and_private_permissions(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);src=r/'a.cpp';exe=r/'standalone';cache=r/'cache'
            src.write_text('int main(){return 0;}')
            a,hit=compile_native(src,exe,cache);self.assertFalse(hit);self.assertTrue(a.is_file())
            b,hit=compile_native(src,exe,cache);self.assertTrue(hit);self.assertEqual(a,b)
            self.assertEqual(subprocess.run([str(b)],capture_output=True).returncode,0)
            src.write_text('int main(){return 7;}')
            c,hit=compile_native(src,exe,cache);self.assertFalse(hit);self.assertNotEqual(c,a)
            self.assertEqual(subprocess.run([str(c)],capture_output=True).returncode,7)
            with c.open('ab') as f:f.write(b'tamper')
            with self.assertRaisesRegex(ValueError,'integrity mismatch'):compile_native(src,exe,cache)
            os.chmod(cache,0o755)
            with self.assertRaisesRegex(ValueError,'private'):compile_native(src,exe,cache)
    def test_sim_cli_cache_exact_and_validation(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);cache=r/'cache';src=ROOT/'examples/recovered_finite_two_channels.glyph';sc=ROOT/'examples/recovered_finite_scenarios.json'
            cmd=[sys.executable,'-m','glyph.verified_sim_cli',str(src),str(sc),'--function','step','--cache-dir',str(cache)]
            data=[]
            for i in range(2):
                out=r/f'{i}.json';p=subprocess.run([*cmd,'--output',str(out)],check=True,capture_output=True,text=True)
                x=json.loads(out.read_text());self.assertTrue(x['all_pass']);self.assertEqual(x['native_cache_hit'],bool(i));data.append(x['scenarios'])
            self.assertEqual(data[0],data[1])
            # Engine mismatch is rejected before entering compile workflow.
            out=r/'bad.json';p=subprocess.run([*cmd,'--engine','drift','--output',str(out)],capture_output=True)
            self.assertEqual(p.returncode,2);self.assertFalse(out.exists())
