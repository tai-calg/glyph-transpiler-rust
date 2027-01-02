"""A/B finite observation masks versus previous per-trajectory observer.

No change to query semantics, transition graph or inputs.  Each binary
implements the same verified plan; only the exact observer reduction differs.
"""
import hashlib,json,random,statistics,subprocess,sys,tempfile,time,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite,observe_finite
from glyph.verified_finite_native import render,encode,decode
from benchmark_verified_joint_queries import PERIODS,source,query_spec
def main():
    p=prepare_finite(CompilationPipeline().compile_text(source()).model,'step',query_spec())
    result={'cpu_affinity':sorted(os.sched_getaffinity(0)),'workloads':{},'sizes':{}}
    rng=random.Random(9242);state={k:False for k,_ in p.state.fields};iv={k:k.startswith('en') for k,_ in p.input.fields}
    with tempfile.TemporaryDirectory() as d:
        r=Path(d);binaries={}
        for name,mask in [('old',False),('bitmask',True)]:
            src=r/(name+'.cpp');exe=r/name;t=time.perf_counter();src.write_text(render(p,mask_summaries=mask));emit=(time.perf_counter()-t)*1000
            t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(src),'-o',str(exe)],check=True,capture_output=True)
            result['sizes'][name]={'source_bytes':src.stat().st_size,'binary_bytes':exe.stat().st_size,'emit_ms':emit,'build_ms':(time.perf_counter()-t)*1000};binaries[name]=exe
        for ticks,n,label in ((100_000_000,0,'constant100M'),(100_000_000,1000,'sparse100M'),(1_000_000,100_000,'dense1M'),(1_000_000,10_000,'mid_dense1M')):
            ev=[];v=iv.copy()
            for j in range(n):
                ch=rng.randrange(len(PERIODS));v[f'en{ch}']=not v[f'en{ch}'];v[f'rst{ch}']=rng.randrange(13)==0
                ev.append((j*ticks//n,v.copy()))
            exp=observe_finite(p,state,iv,ticks,ev);ip=r/'in';ip.write_bytes(encode(p,state,iv,ticks,ev))
            raw={};ref=None
            for rep in range(9):
                order=['old','bitmask'] if rep%2==0 else ['bitmask','old']
                for name in order:
                    out=r/'out';t=time.perf_counter();subprocess.run([str(binaries[name]),str(ip),str(out),'routed'],capture_output=True,check=True,timeout=120);raw.setdefault(name,[]).append((time.perf_counter()-t)*1000)
                    b=out.read_bytes();out.unlink()
                    if ref is None:ref=b
                    elif ref!=b:raise AssertionError(f'mismatch {label} {name}')
            assert decode(p,ref,ticks)==exp
            result['workloads'][label]={'ticks':ticks,'events':n,'output_sha256':hashlib.sha256(ref).hexdigest(),'median_ms':{k:statistics.median(v) for k,v in raw.items()},'raw_ms':raw}
            print(label,'done',file=sys.stderr,flush=True)
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
