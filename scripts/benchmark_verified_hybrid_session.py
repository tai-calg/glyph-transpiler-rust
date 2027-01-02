#!/usr/bin/env python3
"""Measure isolated warm-session full run, and private cold build wall time."""
import json,subprocess,sys,tempfile,time,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.verified_hybrid_native import HybridSession
from benchmark_verified_hybrid import CPP,SOURCE,CONFIG,expected
def timed(f):
    t=time.perf_counter();ans=f();return (time.perf_counter()-t)*1000,ans
def main():
    cfg=json.loads(CONFIG.read_text());source=SOURCE.read_text()
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);cpp=p/'tick.cpp';exe=p/'tick';cpp.write_text(CPP)
        b,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],capture_output=True,check=True))
        baseline=[];raw=[]
        for i in range(5):
            ms,r=timed(lambda:subprocess.run([str(exe)],capture_output=True,text=True,check=True))
            baseline.append(ms);raw.append(list(map(expected,r.stdout.splitlines())))
        assert all(x==raw[0] for x in raw)
        sessions=[]
        for executor,jobs in (('native',1),('native',3),('reference',1)):
            setup,session=timed(lambda:HybridSession(source,'step',cfg['components'],jobs=jobs,executor=executor))
            with session:
                timings=[];native=[];reference=[]
                for i in range(7):
                    ms,r=timed(lambda:session.run(cfg['scenarios']))
                    assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==raw[0]
                    timings.append(ms);native.append(r['native_execution_ms']);reference.append(r['reference_execution_ms'])
                sessions.append({'executor':executor,'jobs':jobs,'setup_wall_ms':setup,'prepare_ms':session.prepare_ms,'build_ms':session.build_ms,
                                 'run_wall_ms':timings,'native_ms':native,'reference_ms':reference,'median_speedup_vs_cpp_process':statistics.median(baseline)/statistics.median(timings),
                                 'cold_speedup_including_cpp_compile':(b+baseline[0])/(setup+timings[0]),
                                 'break_even_repeated_runs':next((n for n in range(1,1000) if setup+n*statistics.median(timings)<b+n*statistics.median(baseline)),None)})
        cli=[]
        for i in range(5):
            out=p/f'reference-cli-{i}.json';ms,_=timed(lambda:subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--hybrid-executor','reference','--output',str(out)],cwd=ROOT,capture_output=True,check=True))
            r=json.loads(out.read_text());assert [(s['last_state'],s['observations']) for s in r['scenarios']]==raw[0] and r['all_pass'] and r['native_process_count']==0
            cli.append(ms)
        print(json.dumps({'reference_full_cli_ms':cli,'reference_cli_median_speedup':statistics.median(baseline)/statistics.median(cli),'exact':True,'comparison':'independent packed C++ -O3 tick; 2 x 100M per run; exact full state/14 observations','cpp_compile_ms':b,'cpp_process_ms':baseline,'sessions':sessions},indent=2))
if __name__=='__main__':main()
