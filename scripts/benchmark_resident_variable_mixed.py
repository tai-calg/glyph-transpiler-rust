"""47-bit ALU + two queues: independent exact C++ scalar and strong jump/span."""
import ctypes as C,json,random,statistics,subprocess,tempfile,time
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,digest
from glyph.verified_resident_trace_cli import runtime_main
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare
CPP=r'''
#include <cstdint>
#include <cstddef>
#include <algorithm>
struct Run{uint32_t ticks;uint64_t input;};struct Event{uint32_t tick;uint64_t state;};
static unsigned step(unsigned s,unsigned u){
 if(u&4)return 0;unsigned lo=s&1,hi=s>>1&1,busy=s>>2&1,phase=s>>6&1,req=u&1,service=u>>1&1;
 unsigned deq=!busy&&service&&(lo||hi),inc=req&&(!(lo&&hi)||deq),only_inc=inc&&!deq,only_dec=deq&&!inc,ack=busy&&service;
 return (lo^(inc!=deq))|((hi^((only_inc&&lo)||(only_dec&&!lo)))<<1)|(((busy&&!service)||deq)<<2)|(ack<<3)|((req&&!inc)<<4)|(inc<<5)|((phase!=ack)<<6);
}
static uint8_t jump[8][27][128],distance[8][128];
extern "C" void init(){
 for(unsigned u=0;u<8;u++)for(unsigned s=0;s<128;s++){
  jump[u][0][s]=step(s,u);unsigned x=s;for(unsigned n=1;n<=128;n++){x=step(x,u);if(x&8){distance[u][s]=n;break;}}
 }
 for(unsigned u=0;u<8;u++)for(unsigned i=1;i<27;i++)for(unsigned s=0;s<128;s++)jump[u][i][s]=jump[u][i-1][jump[u][i-1][s]];
}
static inline unsigned advance(unsigned s,unsigned u,uint32_t n){unsigned j=0;while(n){if(n&1)s=jump[u][j][s];n>>=1;j++;}return s;}
static inline uint64_t full(uint32_t w,unsigned flag,unsigned a,unsigned b){return w|(uint64_t(flag)<<32)|(uint64_t(a)<<33)|(uint64_t(b)<<40);}
extern "C" int execute(uint64_t initial,const Run*r,size_t n,Event*e,size_t cap,uint64_t*f,size_t*w,int fast){
 uint32_t a=initial,t=0;unsigned flag=initial>>32&1,q0=initial>>33&127,q1=initial>>40&127;size_t got=0;
 for(size_t i=0;i<n;i++){uint64_t u=r[i].input;uint32_t len=r[i].ticks,v=u,d=(u>>33&1)?0:(u>>32&1)?-v:v;unsigned x=u>>35&7,y=u>>38&7;flag=u>>34&1;
  if(!fast){for(uint32_t j=0;j<len;j++){a+=d;q0=step(q0,x);q1=step(q1,y);if(q0&8){if(got==cap)return 2;e[got++]={t+j,full(a,flag,q0,q1)};}}}
  else {uint32_t used=0;while(used<len){unsigned next=distance[x][q0];bool fire=next&&next<=len-used;uint32_t span=fire?next:len-used;a+=d*span;q0=advance(q0,x,span);q1=advance(q1,y,span);used+=span;if(fire){if(got==cap)return 2;e[got++]={t+used-1,full(a,flag,q0,q1)};}}}
  t+=len;
 }*f=full(a,flag,q0,q1);*w=got;return 0;
}
'''
def run():
 root=Path(__file__).resolve().parents[1];src=root/'examples/verified_mixed_alu_queue.glyph';m=parse_compilation_model(src.read_text(),str(src));p=prepare(m,'step');fields=['.'.join(v) for v in p.cert['state_leaves']]
 rng=random.Random(120120)
 with tempfile.TemporaryDirectory() as tmp:
  d=Path(tmp);rt=d/'runtime';t=time.perf_counter_ns();assert runtime_main(['--output',str(rt)])==0;build=(time.perf_counter_ns()-t)/1e6;assert runtime_main(['--output',str(rt),'--verify'])==0;pin=digest((rt/'resident.so').read_bytes())
  (d/'ref.cpp').write_text(CPP);subprocess.run(['c++','-O3','-std=c++17','-shared','-fPIC',str(d/'ref.cpp'),'-o',str(d/'ref.so')],check=True);lib=C.CDLL(str(d/'ref.so'));lib.init();lib.execute.argtypes=[C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t),C.c_int];lib.execute.restype=C.c_int
  prep={k:[] for k in ('resident',)};out={}
  with Runtime.from_pinned(rt,pin) as r:
   for rep in range(5):
    for mode in ('resident',):
     t=time.perf_counter_ns()
     with Program(r,src,'step','q0.ack',fields,mode) as p:prep[mode].append((time.perf_counter_ns()-t)/1e6)
   with Program(r,src,'step','q0.ack',fields,'resident') as p:
    assert p.preferred=='resident' and p._plan_bytes[:8]==b'GLYRES03'
    for name,horizon,count in [('sparse',100_000_000,8),('fragmented',100_000,8)]:
     rows=[];cases=[]
     for j in range(count):
      st=rng.getrandbits(47);left=horizon;runs=[]
      while left:
       span=min(left,rng.randrange(1,2_000_001) if name=='sparse' else rng.randrange(1,301))
       u=rng.getrandbits(41)
       if name=='sparse':u=(u&~(7<<35))|(rng.choice((0,1,2,4))<<35) # never sustained simultaneous req/service
       runs.append([span,u]);left-=span
      rows.append((st,Batch.runs(64,runs)));cases.append(runs)
     buffers=[EventBuffer(100_000 if name=='fragmented' else 8192) for _ in rows]
     def cpp(fast):
      t=time.perf_counter_ns();results=[]
      for (s,b),buf in zip(rows,buffers):
       f=C.c_uint64();w=C.c_size_t();assert lib.execute(s,C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w),fast)==0;buf._written=w.value;results.append((f.value,buf.events()))
      return (time.perf_counter_ns()-t)/1e6,results
     def glyph(mode):
      t=time.perf_counter_ns();results=[]
      for (s,b),buf in zip(rows,buffers):
       v=p.execute_into(s,b,buf,mode);results.append((v.final_state,buf.events()))
      return (time.perf_counter_ns()-t)/1e6,results
     ordinary,gold=cpp(0);times={'tick_cpp':[ordinary],'strong_cpp':[],'resident':[],}
     for i in range(7):
      modes=['strong_cpp','resident']
      for mode in modes[i%3:]+modes[:i%3]:
       ms,z=cpp(1) if mode=='strong_cpp' else glyph(mode);assert z==gold,(name,mode);times[mode].append(ms)
     out[name]=dict(ticks=horizon*count,runs=sum(b.n for _,b in rows),events=sum(len(z[1]) for z in gold),median_ms={k:statistics.median(v) for k,v in times.items()},samples=times)
     print(name,out[name]['median_ms'],flush=True)
  print(json.dumps(dict(exact=True,scope='same full 47-bit events and final state, preinstalled ABI13; ordinary tick one sample and strong same algorithm repeated; runtime build separate; full-field compiled comparison deferred after lengthy preparation attempt',runtime_build_ms=build,prepare_medians_ms={k:statistics.median(v) for k,v in prep.items()},prepare_samples_ms=prep,workloads=out),indent=2))
if __name__=='__main__':run()
