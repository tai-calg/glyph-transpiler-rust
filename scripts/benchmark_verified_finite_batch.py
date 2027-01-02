"""One native finite process per scenario vs one bounded 32-scenario batch."""
import hashlib,json,random,statistics,subprocess,sys,tempfile,time,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite,observe_finite
from glyph.verified_finite_native import render,encode,decode,encode_batch,decode_batch
from benchmark_verified_shared_clock import source,query_spec,PERIODS
def main():
    t=time.perf_counter();p=prepare_finite(CompilationPipeline().compile_text(source()).model,'step',query_spec());prep=(time.perf_counter()-t)*1000
    rng=random.Random(661);items=[];expected=[];ns=[]
    for i in range(32):
        n=100_000_000;s={k:bool(rng.getrandbits(1)) for k,_ in p.state.fields};v={k:k=='clock' or k.startswith('en') for k,_ in p.input.fields}
        ev=[];cur=v.copy()
        for j in range(i%8):
            ch=rng.randrange(len(PERIODS));cur[f'en{ch}']=not cur[f'en{ch}'];ev.append(((j+1)*n//9,cur.copy()))
        items.append(encode(p,s,v,n,ev));expected.append(observe_finite(p,s,v,n,ev));ns.append(n)
    result={'scenarios':len(items),'logical_ticks':sum(ns),'prepare_ms':prep,'cpu_affinity':sorted(os.sched_getaffinity(0))}
    with tempfile.TemporaryDirectory() as d:
        r=Path(d);src=r/'sim.cpp';exe=r/'sim';src.write_text(render(p));t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(src),'-o',str(exe)],capture_output=True,check=True);result['build_ms']=(time.perf_counter()-t)*1000
        batch=r/'batch';batch.write_bytes(encode_batch(p,items));paths=[]
        for i,x in enumerate(items):f=r/f'in-{i}';f.write_bytes(x);paths.append(f)
        result['individual_input_bytes']=sum(map(len,items));result['batch_input_bytes']=batch.stat().st_size
        raw={'single':[],'batch':[]};digests=[]
        for rep in range(9):
            for mode in ('single','batch') if rep%2==0 else ('batch','single'):
                outs=[]
                t=time.perf_counter()
                if mode=='single':
                    for i,f in enumerate(paths):
                        out=r/f'out-{i}';subprocess.run([str(exe),str(f),str(out),'routed'],capture_output=True,check=True);outs.append(out.read_bytes());out.unlink()
                    obs=[decode(p,b,n) for b,n in zip(outs,ns)]
                else:
                    out=r/'out-b';subprocess.run([str(exe),str(batch),str(out),'batch-routed'],capture_output=True,check=True);obs=decode_batch(p,out.read_bytes(),ns);out.unlink()
                raw[mode].append((time.perf_counter()-t)*1000)
                assert obs==expected
        result['raw_ms']=raw;result['median_ms']={k:statistics.median(v) for k,v in raw.items()}
        result['exact_observation_sha256']=hashlib.sha256(json.dumps(expected,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
