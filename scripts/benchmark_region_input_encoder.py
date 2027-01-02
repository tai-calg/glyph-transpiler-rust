#!/usr/bin/env python3
import json,random,statistics,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_region import prepare
from glyph.verified_region_native import encode
from glyph.verified_region_packet import RegionInputEncoder
from benchmark_verified_joint_feedback import timed
def main():
    root=Path(__file__).resolve().parents[1];p=prepare(parse_compilation_model((root/'examples/verified_drift_work_pause.glyph').read_text()),'step')
    e=RegionInputEncoder(p);rng=random.Random(150);initial={'reset':False,'start':True,'enable':True};x={'total':0,'phase':0};n=1_000_000;out=[]
    for count in (1000,100000):
        patches=[];full=[];current=initial.copy()
        for j in range(count):
            k=rng.choice(tuple(initial));v=bool(rng.getrandbits(1));patch={k:v} if j%2 else {k:bool(rng.getrandbits(1)) for k in initial}
            current={**current,**patch};t=j*n//count;patches.append({'tick':t,'set':patch});full.append((t,current))
        gold=encode(p,'Idle',x,initial,n,full)
        times={k:[] for k in ('old_full','new_full','old_patch_materialize','new_patch')}
        def old_patch():
            c=initial.copy();events=[]
            for row in patches:c={**c,**row['set']};events.append((row['tick'],c))
            return encode(p,'Idle',x,initial,n,events)
        for i in range(9):
            methods=[('old_full',lambda:encode(p,'Idle',x,initial,n,full)),('new_full',lambda:e.encode_full('Idle',x,initial,n,full)),('old_patch_materialize',old_patch),('new_patch',lambda:e.encode_patches('Idle',x,initial,n,patches))]
            for key,call in methods[i%4:]+methods[:i%4]:
                ms,packet=timed(call);assert packet==gold;times[key].append(ms)
        med={k:statistics.median(v) for k,v in times.items()}
        out.append(dict(events=count,packet_bytes=len(gold),median_ms=med,raw_ms=times,full_speedup=med['old_full']/med['new_full'],patch_speedup=med['old_patch_materialize']/med['new_patch']))
    print(json.dumps(dict(exact_byte_equality=True,results=out),indent=2))
if __name__=='__main__':main()
