"""One real source with independent modulo timer and GPIO debouncer.
Compare complete event/final output through unified session and pipe.
No physical hardware or board timing is involved.
"""
import base64,ctypes as C,json,os,random,statistics,struct,subprocess,sys,tempfile,time,zlib
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,digest
from glyph.verified_resident_trace_cli import runtime_main
ROOT=Path(__file__).resolve().parents[1]
CPP=r'''
#include <cstdint>
#include <cstddef>
struct Run{uint32_t ticks;uint64_t input;};struct Event{uint32_t tick;uint64_t state;};
extern "C" int execute(uint64_t initial,const Run*r,size_t n,Event*ev,size_t cap,uint64_t*f,size_t*w,int fast){
 uint32_t timer=initial,s=initial>>32&1,k=initial>>33&31,p=initial>>38&1,t=0;size_t got=0;
 for(size_t i=0;i<n;i++){unsigned a=r[i].input&7,b=r[i].input>>3&3;uint32_t count=r[i].ticks;
  if(!fast)for(uint32_t j=0;j<count;j++){if(a&4)timer=0;else if(a&1)timer+=a&2?uint32_t(-1):1;p=0;if(b&2)s=k=0;else if(b==s)k=0;else if(++k==32){s=b;k=0;p=1;if(got==cap)return 2;ev[got++]={t,s|64};}t++;}
  else{if(a&4)timer=0;else if(a&1)timer+=a&2?-count:count;p=0;if(b&2)s=k=0;else if(b==s)k=0;else if(count>=32-k){unsigned dt=32-k;s=b;k=0;p=dt==count;if(got==cap)return 2;ev[got++]={t+dt-1,s|64};}else k+=count;t+=count;}
 }
 *f=(uint64_t(p)<<38)|(uint64_t(k)<<33)|(uint64_t(s)<<32)|timer;*w=got;return 0;
}
'''
def run():
 rng=random.Random(11818);src=ROOT/'examples/verified_debounce_timer_composite.glyph';rows=[];cases=[]
 for i in range(16):
  left=100_000_000 if i<8 else 1_000_000;initial=rng.getrandbits(39);runs=[]
  while left:
   n=min(left,rng.randrange(1,2_000_001) if i<8 else rng.randrange(1,301));u=rng.randrange(32);runs.append([n,u]);left-=n
  rows.append((initial,Batch.runs(8,runs)));cases.append(dict(mode='runs',state=initial,values=runs,event_capacity=len(runs)+1))
 with tempfile.TemporaryDirectory() as tmp:
  d=Path(tmp);(d/'ref.cpp').write_text(CPP);subprocess.run(['c++','-O3','-std=c++17','-shared','-fPIC',str(d/'ref.cpp'),'-o',str(d/'ref.so')],check=True)
  ref=C.CDLL(str(d/'ref.so'));ref.execute.argtypes=[C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t),C.c_int];ref.execute.restype=C.c_int
  bufs=[EventBuffer(q['event_capacity']) for q in cases]
  def cpp(fast):
   t=time.perf_counter_ns();out=[]
   for (s,b),buf in zip(rows,bufs):
    f=C.c_uint64();w=C.c_size_t();assert ref.execute(s,C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w),fast)==0;buf._written=w.value;out.append((f.value,buf.events()))
   return (time.perf_counter_ns()-t)/1e6,out
  ms,gold=cpp(0);strong,check=cpp(1);assert check==gold
  rt=d/'runtime';t=time.perf_counter_ns();assert runtime_main(['--output',str(rt)])==0;runtime_build=(time.perf_counter_ns()-t)/1e6
  assert runtime_main(['--output',str(rt),'--verify'])==0;pin=digest((rt/'resident.so').read_bytes())
  modes={'auto':[],'compiled':[]};exec_modes={'auto':[],'compiled':[]};engines={}
  with Runtime.from_pinned(rt,pin) as runtime:
   for rep in range(5):
    for mode in ('auto','compiled') if rep%2==0 else ('compiled','auto'):
     t=time.perf_counter_ns()
     with Program(runtime,src,'step','deb.pulse',['deb.stable'],mode) as p:
      prep=(time.perf_counter_ns()-t)/1e6;modes[mode].append(prep);engines[mode]=p.preferred
      t=time.perf_counter_ns();actual=[]
      for (s,b),buf in zip(rows,bufs):
       z=p.execute_into(s,b,buf);actual.append((z.final_state,buf.events()))
      assert actual==gold;exec_modes[mode].append((time.perf_counter_ns()-t)/1e6)
  engine=engines['auto'];reason=None;samples=exec_modes['auto'];prep=statistics.median(modes['auto'])
  wires={};encode_ms={}
  for mode in ('runs','packed-runs-base64','packed-runs-zlib-base64'):
   t=time.perf_counter_ns()
   if mode=='runs':payload=cases
   else:
    payload=[]
    for c in cases:
     data=b''.join(struct.pack('<IQ',*v) for v in c['values'])
     if mode=='packed-runs-zlib-base64':data=zlib.compress(data,level=3)
     payload.append(dict(mode=mode,state=c['state'],event_capacity=c['event_capacity'],data=base64.b64encode(data).decode()))
   wires[mode]=json.dumps(dict(cases=payload),separators=(',',':'))+'\n';encode_ms[mode]=(time.perf_counter_ns()-t)/1e6
  cmd=[sys.executable,'-m','glyph.verified_trace_session_cli',str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--stream-dir',str(d),'--event-format','packed-base64','--runtime',str(rt),'--runtime-sha256',pin]
  env=dict(os.environ,PYTHONPATH=str(ROOT));t=time.perf_counter_ns();wire_samples={k:[] for k in wires}
  with subprocess.Popen(cmd,env=env,cwd=d,text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as p:
   ready=json.loads(p.stdout.readline());assert ready['format']=='glyph.trace-stream-ready.v1';startup=(time.perf_counter_ns()-t)/1e6
   for i in range(9):
    for mode in wires if i%2==0 else reversed(wires):
     t=time.perf_counter_ns();p.stdin.write(wires[mode]);p.stdin.flush();r=json.loads(p.stdout.readline())
     actual=[(c['final_state'],tuple(struct.iter_unpack('<IQ',base64.b64decode(c['events_base64'],validate=True)))) for c in r['cases']];assert actual==gold
     wire_samples[mode].append((time.perf_counter_ns()-t)/1e6)
   p.stdin.close();assert p.wait(timeout=30)==0
  print(json.dumps(dict(exact=True,ticks=sum(b.ticks for _,b in rows),runs=sum(b.n for _,b in rows),events=sum(len(e) for _,e in gold),input_bytes={k:len(v.encode()) for k,v in wires.items()},client_encode_ms=encode_ms,engine=engine,resident_rejection=reason,cpp_tick_one_ms=ms,cpp_strong_one_ms=strong,source_session_prepare_ms=prep,runtime_install_build_ms=runtime_build,engines=engines,prepare_samples_ms=modes,prepare_medians_ms={k:statistics.median(v) for k,v in modes.items()},execution_medians_ms={k:statistics.median(v) for k,v in exec_modes.items()},warm_session_median_ms=statistics.median(samples),warm_session_samples_ms=samples,stream_ready_ms=startup,stream_warm_median_ms={k:statistics.median(v) for k,v in wire_samples.items()},stream_samples_ms=wire_samples),indent=2))
if __name__=='__main__':run()
