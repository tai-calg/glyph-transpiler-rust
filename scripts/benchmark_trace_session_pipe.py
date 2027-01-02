"""Same 16 packed CRC trajectories: C++ baseline, pinned CLI vs fresh build.
All outputs verified, runtime build/verification and trusted pin acquisition
reported separately. CLI wall time includes process launch+JSON+proof+run.
C++ execution comparison uses pre-packed buffers in the calling process.
"""
import argparse,ctypes as C,json,os,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.verified_trace_session import Batch,EventBuffer,digest,Runtime,Program
from glyph.verified_resident_trace_cli import runtime_main
from scripts.benchmark_trace_session import CPP

def run(out):
 rng=random.Random(10404);root=Path(__file__).resolve().parents[1];src=root/'examples/verified_gated_crc32_byte.glyph'
 with tempfile.TemporaryDirectory() as tmp:
  d=Path(tmp);rt=d/'runtime';t=time.perf_counter_ns();assert runtime_main(['--output',str(rt)])==0;build=(time.perf_counter_ns()-t)/1e6
  t=time.perf_counter_ns();assert runtime_main(['--output',str(rt),'--verify'])==0;verify=(time.perf_counter_ns()-t)/1e6
  pin=digest((rt/'resident.so').read_bytes())
  with Runtime.from_pinned(rt,pin) as r,Program(r,src,'step','p',['b0']) as p:
   t=time.perf_counter_ns();ppin=p.export_pinned_plan(d/'plan');plan_export=(time.perf_counter_ns()-t)/1e6
  cases=[];batches=[]
  for i in range(16):
   left=99_999_999;runs=[[1,256]];j=0
   while left:
    u=rng.randrange(256)|(256 if j%2 else 0);n=min(left,rng.randrange(1,201) if j%2 else rng.randrange(1_000_000,4_000_001));runs.append([n,u]);left-=n;j+=1
   state=0x1234abcd|(rng.randrange(2)<<32);cases.append(dict(mode='runs',state=state,event_capacity=64,values=runs));batches.append(Batch.runs(16,runs))
  mf=d/'cases.json';mf.write_text(json.dumps(dict(cases=cases)))
  (d/'ref.cpp').write_text(CPP);t=time.perf_counter_ns();subprocess.run(['c++','-O3','-std=c++17','-shared','-fPIC',str(d/'ref.cpp'),'-o',str(d/'ref.so')],check=True);ref_build=(time.perf_counter_ns()-t)/1e6
  ref=C.CDLL(str(d/'ref.so'));t=time.perf_counter_ns();ref.prepare();table=(time.perf_counter_ns()-t)/1e6
  ref.cpp_runs.argtypes=[C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t),C.c_int];ref.cpp_runs.restype=C.c_int
  bufs=[EventBuffer(64) for _ in batches]
  def cpp(fast):
   finals=[];t=time.perf_counter_ns()
   for c,b,buf in zip(cases,batches,bufs):
    f=C.c_uint64();w=C.c_size_t();assert ref.cpp_runs(c['state'],C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w),fast)==0;buf._written=w.value;finals.append(f.value)
   ms=(time.perf_counter_ns()-t)/1e6
   return ms,[(v,b.events()) for v,b in zip(finals,bufs)]
  samples={'tick_cpp':[],'strong_cpp':[],'pinned_both_cli':[],'stream_roundtrip':[]};cli={}
  gold=cpp(0)[1]
  cmd=[sys.executable,'-m','glyph.verified_trace_session_cli',str(src),'--function','step','--pulse','p','--project-field','b0']
  pins=['--runtime',str(rt),'--runtime-sha256',pin,'--plan',str(d/'plan'),'--plan-sha256',ppin]
  env=dict(os.environ,PYTHONPATH=str(root))
  wire=json.dumps(dict(cases=cases),separators=(',',':'))+'\n'
  t=time.perf_counter_ns()
  with subprocess.Popen(cmd+pins+['--stream-dir',str(d)],env=env,cwd=d,text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
   ready=json.loads(proc.stdout.readline());startup=(time.perf_counter_ns()-t)/1e6;assert ready['format']=='glyph.trace-stream-ready.v1'
   for rep in range(5):
    for j in range(len(samples)):
     name=list(samples)[(rep+j)%len(samples)]
     if name.endswith('cpp'):ms,actual=cpp(int(name=='strong_cpp'))
     else:
      t=time.perf_counter_ns()
      if name=='stream_roundtrip':
       proc.stdin.write(wire);proc.stdin.flush();data=json.loads(proc.stdout.readline())
      else:
       r=subprocess.run(cmd+pins+['--batch',str(mf)],env=env,cwd=d,text=True,capture_output=True,check=True,timeout=120);data=json.loads(r.stdout)
      ms=(time.perf_counter_ns()-t)/1e6
      actual=[(c['final_state'],tuple(tuple(e) for e in c['events'])) for c in data['cases']]
      cli.setdefault(name,[]).append({k:v for k,v in data.items() if k.endswith('_ms')}|{'execution_sum_ms':sum(c['execute_ms'] for c in data['cases'])})
     assert actual==gold,name;samples[name].append(ms)
   proc.stdin.close();assert proc.wait(timeout=30)==0
  med={n:statistics.median(v) for n,v in samples.items()}
  print(med,flush=True);out.write_text(json.dumps(dict(exact=True,stream_startup_ms=startup,stream_metadata=ready,wire_bytes=len(wire.encode()),cases=16,ticks=1_600_000_000,events=sum(len(e) for _,e in gold),runtime_install_build_ms=build,runtime_install_verify_ms=verify,plan_export_ms=plan_export,reference_build_ms=ref_build,reference_table_ms=table,median_ms=med,samples_ms=samples,cli_details=cli,scope='Pinned CLI includes launch/JSON/auth/init/execution; stream startup separately recorded, request includes pipe transport, JSON parse, all output encode/decode; C++ prepared packed buffers only; initial runtime install and C++ compile separate'),indent=2)+'\n')
if __name__=='__main__':
 a=argparse.ArgumentParser();a.add_argument('--output',type=Path,required=True);run(a.parse_args().output)
