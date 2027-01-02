"""Equal native output, process-per-scenario vs batch process reuse."""
import json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_region import prepare,observe
from glyph.verified_region_native import render,encode,encode_batch,decode,decode_batch
def main():
    t=time.perf_counter();p=prepare(CompilationPipeline().compile_text((ROOT/'examples/verified_drift_work_pause.glyph').read_text()).model,'step');prep=(time.perf_counter()-t)*1000
    rng=random.Random(188);items=[];expected=[];ticks=100000000
    for i in range(32):
        m='Idle';x={'total':0,'phase':0};iv={'reset':False,'start':True,'enable':True}
        ev=[(j*5000000,{'reset':rng.randrange(20)==0,'start':True,'enable':bool(rng.getrandbits(1))}) for j in range(20)]
        items.append(encode(p,m,x,iv,ticks,ev));expected.append(observe(p,m,x,iv,ticks,ev))
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);src=root/'sim.cpp';exe=root/'sim';src.write_text(render(p))
        t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(src),'-o',str(exe)],check=True,capture_output=True);build=(time.perf_counter()-t)*1000
        batchbytes=encode_batch(p,items);batch=root/'batch';batch.write_bytes(batchbytes)
        inputs=[]
        for i,x in enumerate(items):
            q=root/f'in{i}';q.write_bytes(x);inputs.append(q)
        raw={'single':[],'batch':[]}
        for rep in range(7):
            for mode in ('single','batch') if rep%2==0 else ('batch','single'):
                t=time.perf_counter()
                if mode=='single':
                    outs=[]
                    for i,q in enumerate(inputs):
                        out=root/f'out{i}';subprocess.run([str(exe),str(q),str(out),'auto'],check=True,capture_output=True);outs.append(out)
                    dt=(time.perf_counter()-t)*1000
                    got=[decode(p,out.read_bytes(),ticks) for out in outs]
                    for out in outs:out.unlink()
                else:
                    out=root/'batch-out';subprocess.run([str(exe),str(batch),str(out),'batch-auto'],check=True,capture_output=True);dt=(time.perf_counter()-t)*1000
                    got=decode_batch(p,out.read_bytes(),[ticks]*len(items));out.unlink()
                assert got==expected
                raw[mode].append(dt)
        result={'scenarios':len(items),'logical_ticks':ticks*len(items),'input_bytes_single':sum(map(len,items)),
                'input_bytes_batch':len(batchbytes),'prepare_ms':prep,'build_ms':build,'median_ms':{k:statistics.median(v) for k,v in raw.items()},'raw_ms':raw,
                'same_observations':True,'binary_bytes':exe.stat().st_size}
        print(json.dumps(result,indent=2))
if __name__=='__main__':main()
