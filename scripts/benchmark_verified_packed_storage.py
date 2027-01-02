"""A/B packed immutable native tables vs previous vector-initialized C++.

Reference renderer is the exact preceding local research commit, not an
external dependency. It remains available in the durable git patch history.
"""
import hashlib,json,random,statistics,subprocess,sys,tempfile,time,types,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite,observe_finite
from glyph.verified_finite_native import render,encode,decode
from benchmark_verified_shared_clock import source,query_spec,PERIODS
REFERENCE='9aaedde19750088c37342572f8e4d07bdfb84027'
EXPECTED='db62b4084b5516ad29793f71ae59c0bc8132c139398654e2760d0bcbb44b6e45'
def previous():
    # A checkpoint git-am replay preserves file bytes but may change commit
    # identities. Resolve by recorded subject and exact content digest.
    rest=subprocess.check_output(['git','log','--format=%H','--grep=^Admit shared-state feed-forward systems using exact overlapping ancestor projections$'],cwd=ROOT,text=True).splitlines()
    raw=None
    for rev in [REFERENCE,*rest]:
        proc=subprocess.run(['git','show',f'{rev}:glyph/verified_finite_native.py'],cwd=ROOT,capture_output=True)
        if proc.returncode==0 and hashlib.sha256(proc.stdout).hexdigest()==EXPECTED:raw=proc.stdout;break
    if raw is None:raise RuntimeError('precise vector reference renderer not found in recovered history')
    module=types.ModuleType('glyph._research_vector_baseline');module.__package__='glyph'
    exec(compile(raw,f'{REFERENCE}:glyph/verified_finite_native.py','exec'),module.__dict__)
    return module.render,hashlib.sha256(raw).hexdigest()
def main():
    old,digest=previous();p=prepare_finite(CompilationPipeline().compile_text(source()).model,'step',query_spec())
    result={'reference_commit':REFERENCE,'reference_renderer_sha256':digest,'cpu_affinity':sorted(os.sched_getaffinity(0)),'workloads':{},'builds':{}}
    rng=random.Random(386);state={k:False for k,_ in p.state.fields};iv={k:k=='clock' or k.startswith('en') for k,_ in p.input.fields}
    with tempfile.TemporaryDirectory() as d:
        r=Path(d);exes={};raw_build={}
        for name,renderer in [('vector',old),('packed',render)]:
            src=r/(name+'.cpp');exe=r/name;t=time.perf_counter();src.write_text(renderer(p));emit=(time.perf_counter()-t)*1000
            result['builds'][name]={'source_bytes':src.stat().st_size,'emit_ms':emit};exes[name]=(src,exe)
        for j in range(3):
            order=['vector','packed'] if j%2==0 else ['packed','vector']
            for name in order:
                src,exe=exes[name];t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(src),'-o',str(exe)],check=True,capture_output=True,timeout=120)
                raw_build.setdefault(name,[]).append((time.perf_counter()-t)*1000)
                result['builds'][name]['binary_bytes']=exe.stat().st_size
        for k,v in raw_build.items():result['builds'][k]['median_build_ms']=statistics.median(v);result['builds'][k]['raw_ms']=v
        for ticks,n,label in ((100_000_000,0,'constant100M'),(100_000_000,1000,'sparse100M'),(1_000_000,100_000,'dense1M')):
            ev=[];v=iv.copy()
            for j in range(n):
                ch=rng.randrange(len(PERIODS));v[f'en{ch}']=not v[f'en{ch}'];v[f'rst{ch}']=rng.randrange(13)==0
                if j%97==0:v['clock']=not v['clock']
                ev.append((j*ticks//n,v.copy()))
            exp=observe_finite(p,state,iv,ticks,ev);ip=r/'in';ip.write_bytes(encode(p,state,iv,ticks,ev))
            raw={};ref=None
            for j in range(9):
                for name in (['vector','packed'] if j%2==0 else ['packed','vector']):
                    out=r/'out';t=time.perf_counter();subprocess.run([str(exes[name][1]),str(ip),str(out),'routed'],capture_output=True,check=True,timeout=120);raw.setdefault(name,[]).append((time.perf_counter()-t)*1000)
                    b=out.read_bytes();out.unlink()
                    if ref is None:ref=b
                    elif ref!=b:raise AssertionError(f'mismatch {label} {name}')
            assert decode(p,ref,ticks)==exp
            result['workloads'][label]={'ticks':ticks,'events':n,'output_sha256':hashlib.sha256(ref).hexdigest(),'median_ms':{k:statistics.median(v) for k,v in raw.items()},'raw_ms':raw}
            print(label,'done',file=sys.stderr,flush=True)
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
