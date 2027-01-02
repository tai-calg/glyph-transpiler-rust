#!/usr/bin/env python3
"""Direct resident byte reader vs previous stream-based reader, exact paired."""
import json,statistics,tempfile,subprocess,time
from pathlib import Path
from benchmark_region_resident import cases,wire
from benchmark_verified_joint_feedback import timed
from glyph.verified_region import prepare
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_region_resident import RegionResidentSession,build
def main():
    root=Path(__file__).resolve().parents[1];p=prepare(parse_compilation_model((root/'examples/verified_drift_work_pause.glyph').read_text()),'step')
    oldsrc=root.parent/'glyph-region-resident-v148/glyph/resources/glyph_region_resident_v1.cpp'
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);old=d/'old.so';new=d/'new.so'
        ob,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3','-shared','-fPIC',str(oldsrc),'-o',str(old)],check=True,capture_output=True))
        nb,_=timed(lambda:build(new));results=[]
        with RegionResidentSession(p,old) as a,RegionResidentSession(p,new) as b:
            for label,n,ticks,events in [('sparse',16,100_000_000,12),('medium',4,100_000_000,1000),('dense',1,1_000_000,100_000)]:
                rows=cases(n,ticks,events,149+events);packet=wire(p,rows)
                times={k:[] for k in ('stream_reader','direct_reader')};gold=a.run_bytes(packet)[0];st=a.last_stats
                for j in range(11):
                    for k,s in ([('stream_reader',a),('direct_reader',b)] if j%2==0 else [('direct_reader',b),('stream_reader',a)]):
                        ms,r=timed(lambda:s.run_bytes(packet));assert r[0]==gold and s.last_stats==st;times[k].append(ms)
                med={k:statistics.median(v) for k,v in times.items()}
                results.append(dict(label=label,scenarios=n,ticks=n*ticks,events=n*events,packet_bytes=len(packet),stats=st,median_ms=med,raw_ms=times,speedup=med['stream_reader']/med['direct_reader']))
        print(json.dumps(dict(exact=True,previous_initial_build_ms=ob,direct_initial_build_ms=nb,results=results),indent=2))
if __name__=='__main__':main()
