"""Paired fast vs full C ABI comparison for added algebra; Python call overhead included.
Strong handwritten C++ comparison remains separate and is not claimed here."""
import argparse,ctypes as C,json,random,statistics,tempfile,time
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from scripts.debounce_fixture import runs_ref
class SourceRun(C.Structure):_fields_=[('ticks',C.c_uint32),('input',C.c_uint64)]
class Run(C.Structure):_fields_=[('ticks',C.c_uint32),('input',C.c_uint8)]
class Event(C.Structure):_fields_=[('tick',C.c_uint32),('state',C.c_uint32)]
def reference(initial,runs,kind):
    off=32 if kind=='saturating' else 33;io=3 if kind=='saturating' else 35
    m=2**32-1;word=initial&m;flag=initial>>32&1
    for n,u in runs:
        if kind=='saturating':
            a=u&7
            if a&4:word=0
            elif a&1:word=max(0,min(m,word+(-n if a&2 else n)))
        else:
            a=u&m;flag=u>>34&1
            if not (u>>33&1):word=(word+(-n*a if u>>32&1 else n*a))&m
    s,k,events=runs_ref(32,[(n,(u>>io)&3) for n,u in runs],initial>>off&1,initial>>(off+1)&31)
    pulse=bool(events and events[-1][0]==sum(n for n,u in runs)-1) if runs else initial>>(off+6)&1
    return word|((flag<<32) if kind=='variable' else 0)|(s<<off)|(k<<(off+1))|(pulse<<(off+6)),[(t,v|64) for t,v in events]
def run(output):
    rng=random.Random(7408);results={}
    for kind,sw,iw in [('saturating',39,5),('variable',40,37)]:
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);libs={};build={}
            src=Path('examples/verified_debounce_'+kind+'_composite.glyph')
            for mode in ('fast','full'):
                out=root/mode;args=[str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--output',str(out)]
                if mode=='full':args+=['--force-full-block']
                start=time.perf_counter();assert main(args)==0;build[mode]=(time.perf_counter()-start)*1000
                lib=C.CDLL(str(out/'trace.so'));fn=lib.glyph_trace_composed
                fn.argtypes=[C.c_uint64,C.POINTER(SourceRun),C.c_size_t,C.POINTER(C.c_uint64),C.c_size_t,C.POINTER(Run),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)];fn.restype=C.c_int;libs[mode]=(lib,fn)
            words=(C.c_uint64*4096)();proj=(Run*2048)();buf=(Event*2048)();f=C.c_uint64();w=C.c_size_t()
            for name,n,runs,count in [('long',2000000,50,32),('changing',125,1024,32)]:
                cases=[]
                for i in range(count):
                    src_runs=[(n,rng.getrandbits(iw)) for _ in range(runs)];s=rng.getrandbits(sw);a=(SourceRun*runs)(*(SourceRun(n,u) for n,u in src_runs));cases.append((s,a,reference(s,src_runs,kind)))
                samples={mode:[] for mode in libs}
                def bench(mode):
                    fn=libs[mode][1];t=time.perf_counter()
                    for s,a,_ in cases:
                        if fn(s,a,len(a),words,len(words),proj,len(proj),buf,len(buf),C.byref(f),C.byref(w)):raise RuntimeError('compose rejected')
                    return (time.perf_counter()-t)*1000
                for mode,(_,fn) in libs.items():
                    for s,a,(expected,events) in cases:
                        assert not fn(s,a,len(a),words,len(words),proj,len(proj),buf,len(buf),C.byref(f),C.byref(w))
                        assert f.value==expected and [(e.tick,e.state) for e in buf[:w.value]]==events
                for i in range(11):
                    for mode in ('fast','full') if i%2==0 else ('full','fast'):samples[mode].append(bench(mode))
                results[kind+'_'+name]=dict(exact=True,cases=count,ticks=count*n*runs,runs=count*runs,build_ms=build,samples_ms=samples,median_ms={k:statistics.median(v) for k,v in samples.items()})
                print(kind,name,results[kind+'_'+name]['median_ms'],flush=True)
    output.write_text(json.dumps(results,indent=2)+'\n')
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path,required=True);run(a.parse_args().output)
