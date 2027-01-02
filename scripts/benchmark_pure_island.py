#!/usr/bin/env python3
"""Original host system + temporal spec and effect; only pure step simulated.
Compare selected pure function to independent ordinary/strong C++ and Rust.
The host's actuator calls are intentionally NOT included or accelerated.
"""
import json,statistics,subprocess,tempfile,time
from pathlib import Path
from benchmark_multi_resident_batch import CP,RS,cases
from benchmark_verified_multi_control import decode,SOURCE
from benchmark_verified_joint_feedback import timed
from glyph.verified_pure_island import prepare_multi_island
from glyph.verified_multi_resident import build
from glyph.verified_multi_control import MultiAutoSession
def main():
    raw='system ControllerService\n  entry cycle\n  sink actuate\n\n'+SOURCE.read_text()+'''
*Receipt(state:Top)
!actuate(s:Top):Receipt
>cycle(s:Top,x:Input):Receipt=actuate(step(s,x))
*Monitor(ready:B)
?ready(*Monitor)=@A ready
'''
    cfg=cases(16);data=json.dumps(cfg,separators=(',',':'))
    with tempfile.TemporaryDirectory() as d:
        q=Path(d);cf=q/'ref.cpp';cf.write_text(CP);rf=q/'ref.rs';rf.write_text(RS);ce=q/'cpp';re=q/'rust';so=q/'runtime.so'
        cb,_=timed(lambda:subprocess.run(['g++','-O3','-std=c++20',str(cf),'-o',str(ce)],check=True,capture_output=True))
        rb,_=timed(lambda:subprocess.run(['rustc','-O',str(rf),'-o',str(re)],check=True,capture_output=True))
        bb,_=timed(lambda:build(so));raw_times={k:[] for k in ('cpp','rust','hand_cpp','island_full','island_proof','island_warm')};expected=None
        for _ in range(3):
            for k,args in [('cpp',[str(ce),'16']),('rust',[str(re),'16']),('hand_cpp',[str(ce),'16','hand'])]:
                ms,r=timed(lambda:subprocess.run(args,check=True,capture_output=True,text=True));got=list(map(decode,r.stdout.splitlines()))
                if expected is None:expected=got
                else:assert got==expected
                raw_times[k].append(ms);print(k,ms,flush=True)
            start=time.perf_counter();c=json.loads(data);i,p,cert=prepare_multi_island(raw,'step',c['components']);raw_times['island_proof'].append((time.perf_counter()-start)*1000)
            with MultiAutoSession(p,executor='auto',resident_binary=so) as s:
                r=s.run(c);assert r['selected_executor']=='resident-cycle' and r['all_pass']
                assert [(x['last_state'],x['observations']) for x in r['scenarios']]==expected
                output=json.dumps({'original_source_certificate':cert['island'],'pure_function_result':r},separators=(',',':'));raw_times['island_full'].append((time.perf_counter()-start)*1000)
                ms,w=timed(lambda:s.run(c));raw_times['island_warm'].append(ms);assert [(x['last_state'],x['observations']) for x in w['scenarios']]==expected
        med={k:statistics.median(v) for k,v in raw_times.items()}
        print(json.dumps(dict(exact=True,scope='selected pure step only; actuator/system/temporal execution not benchmarked',original_source_bytes=len(raw.encode()),island_source_bytes=len(i.source.encode()),certificate=cert['island'],source_systems=len(i.original_model.systems),source_specs=len(i.original_model.specs),logical_ticks=1600000000,work=r['resident_work'],result_bytes=len(output.encode()),native_initial_build_ms=bb,cpp_build_ms=cb,rust_build_ms=rb,raw=raw_times,median_ms=med,full_vs_cpp=med['cpp']/med['island_full'],full_vs_rust=med['rust']/med['island_full']),indent=2))
if __name__=='__main__':main()
