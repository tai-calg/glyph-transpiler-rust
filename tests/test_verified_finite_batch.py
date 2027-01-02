import json,random,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite,observe_finite
from glyph.verified_finite_native import render,encode,decode,encode_batch,decode_batch
from test_verified_finite_overlap import source,qs
ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(shutil.which('g++'),'g++ required')
class FiniteBatch(unittest.TestCase):
    def test_batch_single_tick_routed(self):
        p=prepare_finite(CompilationPipeline().compile_text(source(8)).model,'step',qs(8));rng=random.Random(18)
        def vals(fields):return {k:bool(rng.getrandbits(1)) for k,_ in fields}
        items=[];expected=[];ns=[]
        for i in range(32):
            n=rng.randrange(300);s=vals(p.state.fields);v=vals(p.input.fields);ev=[(t,vals(p.input.fields)) for t in sorted(rng.sample(range(n),rng.randrange(min(n,5)+1)))]
            items.append(encode(p,s,v,n,ev,sparse=i%2==0));expected.append(observe_finite(p,s,v,n,ev));ns.append(n)
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);cpp=r/'a.cpp';exe=r/'a';cpp.write_text(render(p,mask_summaries=True))
            subprocess.run(['g++','-std=c++20','-O3','-fsanitize=undefined','-fno-sanitize-recover=all',str(cpp),'-o',str(exe)],capture_output=True,check=True)
            ip=r/'in';ip.write_bytes(encode_batch(p,items));raw=[]
            for mode in ('batch-tick','batch-routed'):
                out=r/mode;subprocess.run([str(exe),str(ip),str(out),mode],capture_output=True,check=True);raw.append(out.read_bytes());self.assertEqual(decode_batch(p,raw[-1],ns),expected)
            self.assertEqual(raw[0],raw[1])
            for i,item in enumerate(items):
                ip.write_bytes(item);out=r/f'single-{i}';subprocess.run([str(exe),str(ip),str(out),'routed'],capture_output=True,check=True);self.assertEqual(decode(p,out.read_bytes(),ns[i]),expected[i])
            ip.write_bytes(encode_batch(p,items)+b'x');out=r/'invalid'
            self.assertNotEqual(subprocess.run([str(exe),str(ip),str(out),'batch-routed'],capture_output=True).returncode,0);self.assertFalse(out.exists())
    def test_cli_single_process(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);out=r/'out.json';conf=r/'sc.json';s=json.loads((ROOT/'examples/recovered_finite_scenarios.json').read_text())
            row=s['scenarios'][0];s['scenarios']=[{**row,'name':f'sc{i}'} for i in range(12)];conf.write_text(json.dumps(s))
            cmd=[sys.executable,'-m','glyph.verified_sim_cli',str(ROOT/'examples/recovered_finite_two_channels.glyph'),str(conf),'--function','step','--output',str(out)]
            o=subprocess.run(cmd,capture_output=True,text=True);self.assertEqual(o.returncode,0,o.stderr);result=json.loads(out.read_text())
            self.assertTrue(result['all_pass']);self.assertEqual(result['native_process_count'],1);self.assertEqual(len(result['scenarios']),12)
