import ctypes as C,json,os,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,digest
from glyph.verified_resident_trace_cli import runtime_main
from scripts.benchmark_resident_modular_dense import CPP
root=Path(__file__).resolve().parents[1];src=root/'examples/verified_wide_variable_pulse32.glyph'
rng=random.Random(116);cases=[];batches=[]
for i in range(16):
    u=(rng.getrandbits(32)|1)|(rng.randrange(2)<<32)|(1<<34);s=rng.getrandbits(33)
    r=[[100_000_000,u]];cases.append(dict(mode='runs',state=s,event_capacity=5000,values=r));batches.append(Batch.runs(64,r))
with tempfile.TemporaryDirectory() as tmp:
    d=Path(tmp);rt=d/'rt';assert runtime_main(['--output',str(rt)])==0;assert runtime_main(['--output',str(rt),'--verify'])==0
    pin=digest((rt/'resident.so').read_bytes())
    (d/'ref.cpp').write_text(CPP);subprocess.run(['c++','-O3','-std=c++17','-shared','-fPIC',str(d/'ref.cpp'),'-o',str(d/'ref.so')],check=True)
    ref=C.CDLL(str(d/'ref.so'));ref.cpp_runs.argtypes=[C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t),C.c_int];ref.cpp_runs.restype=C.c_int
    bufs=[EventBuffer(5000) for _ in cases]
    def cpp(fast):
        t=time.perf_counter_ns();results=[]
        for c,b,buf in zip(cases,batches,bufs):
            f=C.c_uint64();w=C.c_size_t();assert ref.cpp_runs(c['state'],C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w),fast)==0;buf._written=w.value;results.append((f.value,buf.events()))
        return (time.perf_counter_ns()-t)/1e6,results
    t0,gold=cpp(0);ms,strong=cpp(1);assert strong==gold
    rows=dict(canonical=[],direct=[],cross_checked=[]);scopes={}
    with Runtime.from_pinned(rt,pin) as r:
        for i in range(7):
            for mode in list(rows)[i%3:]+list(rows)[:i%3]:
                t=time.perf_counter_ns()
                p=Program(r,src,'step','pulse',['word.p0.q0']) if mode=='canonical' else Program.from_dag_modular(r,src,'step','pulse',['word.p0.q0'],cross_check=mode=='cross_checked')
                with p: 
                    init=(time.perf_counter_ns()-t)/1e6
                    results=[]
                    for c,b,buf in zip(cases,batches,bufs):
                        z=p.execute_into(c['state'],b,buf);results.append((z.final_state,buf.events()))
                    assert results==gold
                    rows[mode].append(dict(prepare_ms=init,prepare_and_result_ms=(time.perf_counter_ns()-t)/1e6))
                    scopes[mode]=p.source_proof_mode
    mf=d/'cases.json';mf.write_text(json.dumps(dict(cases=cases)))
    cmd=[sys.executable,'-m','glyph.verified_trace_session_cli',str(src),'--function','step','--pulse','pulse','--project-field','word.p0.q0','--batch',str(mf),'--runtime',str(rt),'--runtime-sha256',pin]
    wall={k:[] for k in rows}
    for i in range(3):
        for mode in list(rows)[i:]+list(rows)[:i]:
            args=cmd+([] if mode=='canonical' else ['--dag-modular','cross-check' if mode=='cross_checked' else 'direct-only'])
            t=time.perf_counter_ns();r=subprocess.run(args,env=dict(os.environ,PYTHONPATH=str(root)),cwd=d,text=True,capture_output=True,check=True,timeout=120);data=json.loads(r.stdout)
            actual=[(c['final_state'],tuple(tuple(e) for e in c['events'])) for c in data['cases']];assert actual==gold
            wall[mode].append((time.perf_counter_ns()-t)/1e6)
    print(json.dumps(dict(exact=True,ticks=1_600_000_000,events=sum(len(e) for _,e in gold),cpp_tick_one_ms=t0,cpp_strong_one_ms=ms,scopes=scopes,prepared_samples=rows,prepared_medians={k:{f:statistics.median(r[f] for r in v) for f in v[0]} for k,v in rows.items()},cli_samples_ms=wall,cli_medians_ms={k:statistics.median(v) for k,v in wall.items()},scope='explicit direct typed DAG proof vs canonical BDD and crosschecked; full output of 16 independent cases, actual CLI includes startup and JSON; runtime preinstalled'),indent=2))
