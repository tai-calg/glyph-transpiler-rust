#!/usr/bin/env python3
"""Same unchanged multi-control Glyph source and held input patterns.
Separate native-build, typed proof/layout, validated JSON encoding, and
pre-encoded resident calls; never label pre-encoded time end-to-end.
"""
import json,statistics,subprocess,tempfile
from pathlib import Path
from benchmark_verified_multi_dense import CPP,config,values,decode,SOURCE,CONFIG
from benchmark_verified_joint_feedback import timed
from glyph.compilation import CompilationPipeline
from glyph.verified_multi_control import prepare_multi,MultiAutoSession
from glyph.verified_multi_native import encode_scenarios
from glyph.verified_multi_resident import MultiResidentSession,build

def main():
    cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text()
    prep,p=timed(lambda:prepare_multi(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
    with tempfile.TemporaryDirectory() as d:
        q=Path(d);cpp=q/'ref.cpp';cpp.write_text(CPP);exe=q/'ref';so=q/'generic.so'
        cb,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],check=True,capture_output=True))
        build_ms,_=timed(lambda:build(so));load,s=timed(lambda:MultiResidentSession(p,so));rows=[]
        with MultiAutoSession(p,executor='native-tick') as native:
            for n,period in ((120000,8),(150000,7500),(200000,500),(1000000,10000),(240000,6),(10000000,100000),(1000000,10)):
                c=config(n,period);h=[n];sc=c['scenarios'];times={k:[] for k in ('cpp','generated','resident','encode','fast_encode','packed')};builds=[]
                for _ in range(5):
                    v,r=timed(lambda:subprocess.run([str(exe),str(n),str(period)],check=True,capture_output=True,text=True));want=decode(r.stdout);times['cpp'].append(v)
                    v,r=timed(lambda:native.run(c));assert values(r)==want;times['generated'].append(v-r['build_ms']);builds.append(r['build_ms'])
                    v,r=timed(lambda:s.run_scenarios(sc));assert (r[0][0]['last_state'],r[0][0]['observations'])==want;times['resident'].append(v)
                    v,packet=timed(lambda:encode_scenarios(s.layout,sc));times['encode'].append(v)
                    v,fast=timed(lambda:s.encoder.encode(sc));assert fast==packet;times['fast_encode'].append(v)
                    v,r=timed(lambda:s.run_encoded(packet,h));assert (r[0][0]['last_state'],r[0][0]['observations'])==want;times['packed'].append(v)
                rows.append(dict(ticks=n,events=len(sc[0]['events']),packet_bytes=len(packet),json_bytes=len(json.dumps(c).encode()),medians={k:statistics.median(v) for k,v in times.items()},raw=times,generated_build=builds))
                print(f'completed {n}/{period}',flush=True)
        print(json.dumps(dict(exact=True,source_proof_ms=prep,generic_build_ms=build_ms,resident_plan_load_ms=load,cpp_compile_ms=cb,results=rows),indent=2))
if __name__=='__main__':main()
