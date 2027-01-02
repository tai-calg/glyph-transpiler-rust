#!/usr/bin/env python3
"""Unchanged original multi-control source / 200M ticks and exact observations;
held-out dense patterns; compare C++ ordinary + existing independently
written period-jump for the original workload. No universal speed claim.
"""
import json,statistics,subprocess,tempfile
from pathlib import Path
from benchmark_verified_multi_control import CPP,decode,SOURCE,CONFIG
from benchmark_verified_multi_dense import CPP as DENSE_CPP,config
from benchmark_verified_joint_feedback import timed
from glyph.compilation import CompilationPipeline
from glyph.verified_multi_control import prepare_multi,MultiAutoSession
from glyph.verified_multi_resident import MultiResidentSession,build

def main():
    cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text()
    prep,p=timed(lambda:prepare_multi(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
    with tempfile.TemporaryDirectory() as d:
        q=Path(d);so=q/'native.so';build_ms,_=timed(lambda:build(so))
        refs={}
        for key,code in [('original',CPP),('held-out',DENSE_CPP)]:
            f=q/(key+'.cpp');f.write_text(code);exe=q/key
            cb,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(f),'-o',str(exe)],check=True,capture_output=True));refs[key]=(exe,cb)
        load,jump=timed(lambda:MultiResidentSession(p,so));tick=MultiResidentSession(p,so,jump=False)
        def val(rows):return [(r['last_state'],r['observations']) for r in rows]
        results=[]
        with MultiAutoSession(p,executor='reference') as periodic:
            cases=[('original',cfg,[]),*[('held-out',config(n,i),[str(n),str(i)]) for n,i in ((120000,8),(200000,500),(1000000,10000),(10000000,100000),(40000000,400000),(240000,6))]]
            for name,c,args in cases:
                sc=c['scenarios'];h=[s['ticks'] for s in sc];packet=jump.encoder.encode(sc)
                raw={k:[] for k in ('cpp','hand','resident','packed','tick_packed','periodic')}
                for rep in range(3):
                    v,r=timed(lambda:subprocess.run([str(refs[name][0]),*args],check=True,capture_output=True,text=True));want=list(map(decode,r.stdout.splitlines()));raw['cpp'].append(v)
                    if name=='original':
                        v,r=timed(lambda:subprocess.run([str(refs[name][0]),'hand'],check=True,capture_output=True,text=True));assert list(map(decode,r.stdout.splitlines()))==want;raw['hand'].append(v)
                    v,r=timed(lambda:jump.run_scenarios(sc));assert val(r[0])==want;raw['resident'].append(v)
                    v,r=timed(lambda:jump.run_encoded(packet,h));assert val(r[0])==want;raw['packed'].append(v)
                    if sum(h)<=10000000:
                        v,r=timed(lambda:tick.run_encoded(packet,h));assert val(r[0])==want;raw['tick_packed'].append(v)
                    if sum(len(s['events']) for s in sc)<=100:
                        v,r=timed(lambda:periodic.run(c));assert val(r['scenarios'])==want;raw['periodic'].append(v)
                result=dict(workload=name,ticks=sum(h),events=sum(len(s['events']) for s in sc),packet_bytes=len(packet),median_ms={k:statistics.median(v) for k,v in raw.items() if v},raw_ms=raw)
                results.append(result);print(json.dumps(result),flush=True)
        print(json.dumps(dict(exact=True,source_proof_ms=prep,generic_build_ms=build_ms,plan_load_ms=load,cpp_compile_ms={k:v[1] for k,v in refs.items()},results=results),indent=2))
if __name__=='__main__':main()
