"""A/B exact generic matrix columns vs verified shift-mask kernels."""
import hashlib,json,os,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_affine import prepare_affine,observe_affine
from glyph.verified_affine_native import render,encode,decode,separated_powers,shift_terms
from benchmark_verified_affine_wide import source,query_spec
def main():
    p=prepare_affine(CompilationPipeline().compile_text(source()).model,'step',query_spec());mat,a,s,off,kinds=separated_powers(p);n=len(p.state.fields)
    result={'cpu_affinity':sorted(os.sched_getaffinity(0)),'builds':{},'workloads':{},
            'mode_shift_groups':[{'one_step':len(x) if x is not None else None,'input_offset':len(y) if y is not None else None} for i in range(len(a)) for x,y in [(shift_terms(mat[a[i][0]],n),shift_terms(off[i][:-1],n))]]}
    rng=random.Random(20270101);seed=rng.getrandbits(31);state={f'{a}{i}':bool(seed>>i&1) for a in ('a','b') for i in range(31)};state['flag']=False
    iv={'reset':False,'enable':True,**{f'd{i}':bool(rng.getrandbits(1)) for i in range(61)}}
    with tempfile.TemporaryDirectory() as d:
        r=Path(d);cfg=[]
        for name,bitwise in [('generic',False),('shift-mask',True)]:
            exe=r/name;src=r/(name+'.cpp');t=time.perf_counter();src.write_text(render(p,layout='separated',bitwise=bitwise));emit=(time.perf_counter()-t)*1000
            t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(src),'-o',str(exe)],check=True,capture_output=True)
            result['builds'][name]={'ms':(time.perf_counter()-t)*1000,'emit_ms':emit,'binary_bytes':exe.stat().st_size,'source_bytes':src.stat().st_size};cfg.append((name,exe))
        for ticks,n,label in ((100_000_000,0,'constant100M'),(100_000_000,1000,'sparse100M'),(1_000_000,100_000,'dense1M')):
            ev=[]
            for j in range(n):
                bits=rng.getrandbits(61);v={'reset':rng.randrange(101)==0,'enable':rng.randrange(4)!=0,**{f'd{i}':bool(bits>>i&1) for i in range(61)}}
                ev.append((j*ticks//n,v))
            exp=observe_affine(p,state,iv,ticks,ev);ip=r/'in';ip.write_bytes(encode(p,state,iv,ticks,ev));ref=None;raw={}
            for rep in range(9):
                for name,exe in cfg[rep%2:]+cfg[:rep%2]:
                    out=r/'out';t=time.perf_counter();subprocess.run([str(exe),str(ip),str(out),'jump'],capture_output=True,check=True,timeout=180);raw.setdefault(name,[]).append((time.perf_counter()-t)*1000)
                    b=out.read_bytes();out.unlink()
                    if ref is None:ref=b
                    elif ref!=b:raise AssertionError(f'mismatch {label} {name}')
            assert decode(p,ref,ticks)==exp
            result['workloads'][label]={'ticks':ticks,'events':n,'output_sha256':hashlib.sha256(ref).hexdigest(),'observed':exp['queries'],'median_ms':{k:statistics.median(v) for k,v in raw.items()},'raw_ms':raw}
            print(label,'done',file=sys.stderr,flush=True)
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
