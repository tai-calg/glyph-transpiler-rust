import shutil,subprocess,tempfile,unittest,random
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.verified_region import prepare,observe
from glyph.verified_region_native import render,encode,decode,encode_batch,decode_batch
from test_verified_region import design
@unittest.skipUnless(shutil.which('g++'),'g++ unavailable')
class NativeTests(unittest.TestCase):
    def test_native_four_engines(self):
        p=prepare(CompilationPipeline().compile_text(design(223,5,3,'u8')).model,'step');rng=random.Random(413)
        def iv():return {k:bool(rng.getrandbits(1)) for k in ('reset','start','enable')}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'a.cpp';exe=root/'a';inp=root/'in';src.write_text(render(p))
            r=subprocess.run(['g++','-std=c++20','-O3',str(src),'-o',str(exe)],capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)
            for i in range(30):
                mode=rng.choice(p.modes);x={'total':rng.randrange(256),'phase':rng.randrange(256)};v=iv();ticks=rng.randrange(400)
                ev=[(t,iv()) for t in sorted(rng.sample(range(ticks),rng.randrange(min(ticks,10)+1)))]
                expected=observe(p,mode,x,v,ticks,ev,engine='tick');inp.write_bytes(encode(p,mode,x,v,ticks,ev));raw=[]
                for m in ('tick','region','cycle','drift','auto'):
                    out=root/f'{i}-{m}';r=subprocess.run([str(exe),str(inp),str(out),m],check=True,capture_output=True)
                    raw.append(out.read_bytes());self.assertEqual(decode(p,raw[-1],ticks),expected)
                self.assertTrue(all(b==raw[0] for b in raw))
            checked=root/'checked';subprocess.run(['g++','-std=c++20','-O3','-DGLYPH_RUNTIME_CHECKS','-fsanitize=undefined','-fno-sanitize-recover=all',str(src),'-o',str(checked)],check=True,capture_output=True)
            check_out=root/'check_out';subprocess.run([str(checked),str(inp),str(check_out),'auto'],check=True,capture_output=True)
            self.assertEqual(check_out.read_bytes(),raw[-1])
            # Actual nonzero drift with no reset. Use 1M boundary horizon; target
            # only 223 here, so fast terminal identity is also exercised.
            inp.write_bytes(encode(p,'Idle',{'total':0,'phase':0},{'reset':False,'start':True,'enable':True},1000,[]))
            out=root/'drift';r=subprocess.run([str(exe),str(inp),str(out),'drift'],check=True,capture_output=True,text=True)
            self.assertGreater(int(r.stderr.split('drift_skipped=')[1].split()[0]),100)
            one=inp.read_bytes();two=encode(p,'Done',{'total':223,'phase':0},{'reset':False,'start':True,'enable':True},113,[])
            inp.write_bytes(encode_batch(p,[one,two]));batch_out=root/'batch'
            subprocess.run([str(exe),str(inp),str(batch_out),'batch-auto'],check=True,capture_output=True)
            results=decode_batch(p,batch_out.read_bytes(),[1000,113])
            self.assertEqual(results[0],decode(p,out.read_bytes(),1000))
            self.assertEqual(results[1]['counts']['Done'],114)
            inp.write_bytes(inp.read_bytes()+b'x');bad=root/'bad'
            self.assertNotEqual(subprocess.run([str(exe),str(inp),str(bad),'batch-auto'],capture_output=True).returncode,0);self.assertFalse(bad.exists())
