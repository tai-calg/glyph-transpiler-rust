#!/usr/bin/env python3
"""Explicit u32 guarded-work/pause pure island in a host system."""
import json,random,statistics,subprocess,tempfile,time
from pathlib import Path
from benchmark_verified_region import CPP
from glyph.verified_pure_island import prepare_region_island
from glyph.verified_region import observe
from glyph.verified_region_native import render,encode,decode,fingerprint
from benchmark_verified_joint_feedback import timed
def main():
    src=Path('examples/verified_drift_work_pause.glyph').read_text()
    raw='system CounterService\n  entry cycle\n  sink actuate\n\n'+src+'''
*Receipt(state:State)
!actuate(s:State):Receipt
>cycle(s:State,x:Input):Receipt=actuate(step(s,x))
*Monitor(ready:B)
?ready(*Monitor)=@A ready
'''
    prep,(i,p,cert)=timed(lambda:prepare_region_island(raw,'step'))
    rng=random.Random(147);results=[]
    with tempfile.TemporaryDirectory() as d:
        q=Path(d);gsrc=q/'g.cpp';gsrc.write_text(render(p));g=q/'g';cf=q/'c.cpp';cf.write_text(CPP.replace('@FP@',','.join(map(str,fingerprint(p)))));c=q/'c'
        gb,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(gsrc),'-o',str(g)],check=True,capture_output=True))
        cb,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cf),'-o',str(c)],check=True,capture_output=True))
        for ticks,n in ((100_000_000,0),(100_000_000,1000),(1_000_000,100_000)):
            st={'total':0,'phase':0};u={'reset':False,'start':True,'enable':True}
            ev=[(j*ticks//n,{'reset':rng.randrange(50)==0,'start':bool(rng.getrandbits(1)),'enable':bool(rng.getrandbits(1))}) for j in range(n)]
            ip=q/'in';ip.write_bytes(encode(p,'Idle',st,u,ticks,ev));times={k:[] for k in ('cpp_tick','cpp_hand','glyph_native','glyph_python')};expected=None
            for rep in range(3):
                for k,exe,mode in [('cpp_tick',c,'tick'),('cpp_hand',c,'drift'),('glyph_native',g,'drift')]:
                    out=q/'out';ms,_=timed(lambda:subprocess.run([str(exe),str(ip),str(out),mode],check=True,capture_output=True));got=out.read_bytes();out.unlink()
                    if expected is None:expected=got
                    else:assert got==expected
                    times[k].append(ms)
                ms,value=timed(lambda:observe(p,'Idle',st,u,ticks,ev));assert decode(p,expected,ticks)==value;times['glyph_python'].append(ms)
            results.append(dict(ticks=ticks,events=n,packet_bytes=ip.stat().st_size,median_ms={k:statistics.median(v) for k,v in times.items()},raw_ms=times))
            print(json.dumps(results[-1]),flush=True)
    print(json.dumps(dict(exact=True,scope='pure numeric step only, original external effects not accelerated',source_and_island_proof_ms=prep,glyph_initial_native_build_ms=gb,cpp_build_ms=cb,results=results),indent=2))
if __name__=='__main__':main()
