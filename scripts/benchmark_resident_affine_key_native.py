"""Mixed CRC16/timer/GPIO replay, same complete trace vs independent C++."""
import ctypes as C,json,random,statistics,subprocess,tempfile,time
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,digest
from glyph.verified_resident_trace_cli import runtime_main
CPP=r'''
#include <cstdint>
#include <cstddef>
struct Run{uint32_t ticks;uint64_t input;};struct Event{uint32_t tick;uint64_t state;};
static inline uint32_t crc(uint32_t x,unsigned u){return(x>>1)^(((x^u)&1)?0xA001u:0);}
static uint32_t cols[2][27][17];
static inline uint32_t apply(const uint32_t*c,uint32_t x){uint32_t y=0;while(x){unsigned j=__builtin_ctz(x);x&=x-1;y^=c[j];}return y;}
extern "C" void init(){
 for(unsigned u=0;u<2;u++){
  auto*a=cols[u][0];for(unsigned j=0;j<16;j++)a[j]=crc(1u<<j,0);a[16]=65536|crc(0,u);
  for(unsigned k=1;k<27;k++)for(unsigned j=0;j<17;j++)cols[u][k][j]=apply(cols[u][k-1],cols[u][k-1][j]);
 }
}
static inline uint32_t span_crc(uint32_t x,unsigned u,uint32_t n){x|=65536;unsigned k=0;while(n){if(n&1)x=apply(cols[u][k],x);n>>=1;k++;}return x&65535;}
static inline uint64_t full(uint32_t crc,uint32_t timer,unsigned s,unsigned k,unsigned pulse){return crc|(uint64_t(timer)<<16)|(uint64_t(s)<<48)|(uint64_t(k)<<49)|(uint64_t(pulse)<<54);}
extern "C" int execute(uint64_t initial,const Run*r,size_t n,Event*ev,size_t cap,uint64_t*f,size_t*w,int fast){
 uint32_t c=initial&65535,timer=initial>>16,s=initial>>48&1,k=initial>>49&31,p=initial>>54&1,t=0;size_t got=0;
 for(size_t i=0;i<n;i++){unsigned u=r[i].input,a=u>>1&7,b=u>>4&3;uint32_t count=r[i].ticks;
  if(!fast)for(uint32_t j=0;j<count;j++){c=crc(c,u&1);if(a&4)timer=0;else if(a&1)timer+=a&2?uint32_t(-1):1;p=0;if(b&2)s=k=0;else if(b==s)k=0;else if(++k==32){s=b;k=0;p=1;if(got==cap)return 2;ev[got++]={t,full(c,timer,s,k,p)};}t++;}
  else {unsigned event=0;p=0;if(b&2)s=k=0;else if(b==s)k=0;else if(count>=32-k){event=32-k;s=b;k=0;p=event==count;}else k+=count;
   if(event){uint32_t c1=span_crc(c,u&1,event),t1=(a&4)?0:(a&1)?timer+(a&2?-event:event):timer;if(got==cap)return 2;ev[got++]={t+event-1,full(c1,t1,s,0,1)};}
   c=span_crc(c,u&1,count);if(a&4)timer=0;else if(a&1)timer+=a&2?-count:count;t+=count;}
 }
 *f=full(c,timer,s,k,p);*w=got;return 0;
}
'''
def run():
 root=Path(__file__).resolve().parents[1];src=root/'examples/verified_mixed_crc_timer_debounce.glyph'
 fields=['crc.b15','control.timer.b31','control.deb.stable'];rng=random.Random(122122);out={}
 with tempfile.TemporaryDirectory() as tmp:
  d=Path(tmp);rt=d/'runtime';t=time.perf_counter_ns();assert runtime_main(['--output',str(rt)])==0;build=(time.perf_counter_ns()-t)/1e6;assert runtime_main(['--output',str(rt),'--verify'])==0;pin=digest((rt/'resident.so').read_bytes())
  (d/'ref.cpp').write_text(CPP);subprocess.run(['c++','-O3','-std=c++17','-shared','-fPIC',str(d/'ref.cpp'),'-o',str(d/'ref.so')],check=True);ref=C.CDLL(str(d/'ref.so'));ref.init();ref.execute.argtypes=[C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t),C.c_int];ref.execute.restype=C.c_int
  with Runtime.from_pinned(rt,pin) as r:
   t=time.perf_counter_ns()
   with Program(r,src,'step','control.deb.pulse',fields,'resident') as p:
    prep=(time.perf_counter_ns()-t)/1e6;assert p._plan_bytes[:8]==b'GLYRES04'
    old=d/'old';assert runtime_main(['--output',str(old),'--version','17'])==0
    lib=C.CDLL(str(old/'resident.so'));lib.glyph_resident_context_size.restype=C.c_size_t;lib.glyph_resident_init.argtypes=[C.c_void_p,C.c_void_p,C.c_size_t]
    data=p._plan_bytes;blob=C.create_string_buffer(data);ctx=(C.c_uint64*((lib.glyph_resident_context_size()+7)//8))();assert lib.glyph_resident_init(ctx,blob,len(data))==0
    oldfn=lib.glyph_resident_runs;oldfn.argtypes=[C.c_void_p,C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)];oldfn.restype=C.c_int
    newlib,newctx,_=p._engines['resident'];newfn=newlib.glyph_resident_runs;newfn.argtypes=oldfn.argtypes;newfn.restype=C.c_int
    for name,horizon,count in [('sparse',100_000_000,8),('fragmented',1000000,8)]:
     rows=[];bufs=[]
     for j in range(count):
      st=rng.getrandbits(55);left=horizon;runs=[]
      while left:
       span=min(left,rng.randrange(1,2000001) if name=='sparse' else rng.randrange(1,301));u=rng.randrange(64);runs.append([span,u]);left-=span
      rows.append((st,Batch.runs(8,runs)));bufs.append(EventBuffer(len(runs)+1))
     def measured(call):
      values=[];t=time.perf_counter_ns()
      for (s,b),buf in zip(rows,bufs):
       f=C.c_uint64();w=C.c_size_t();assert call(s,b,buf,f,w)==0
       buf._written=w.value;values.append(f.value)
      elapsed=(time.perf_counter_ns()-t)/1e6
      return elapsed,[(v,buf.events()) for v,buf in zip(values,bufs)]
     def cpp(fast):return measured(lambda s,b,buf,f,w:ref.execute(s,C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w),fast))
     def glyph():return measured(lambda s,b,buf,f,w:newfn(newctx,s,C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w)))
     def oldrun():return measured(lambda s,b,buf,f,w:oldfn(ctx,s,C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w)))
     ordinary,gold=cpp(0);times={'tick_cpp':[ordinary],'strong_cpp':[],'abi17':[],'resident':[]}
     for i in range(21):
      for mode in ['strong_cpp','abi17','resident'][i%3:]+['strong_cpp','abi17','resident'][:i%3]:
       ms,z=cpp(1) if mode=='strong_cpp' else oldrun() if mode=='abi17' else glyph();assert z==gold,(name,mode);times[mode].append(ms)
     out[name]=dict(ticks=horizon*count,runs=sum(b.n for _,b in rows),events=sum(len(z[1]) for z in gold),median_ms={k:statistics.median(v) for k,v in times.items()},samples=times)
     print(name,out[name]['median_ms'],flush=True)
 print(json.dumps(dict(exact=True,source_prepare_ms=prep,runtime_build_ms=build,scope='single source with three independent domains, source preinstalled ABI18 and ABI17, all complete events and final state match independent C++ tick and GF2/span hand; ordinary tick one sample; event unpacking excluded from measured native calls, exact output checked after each sample',workloads=out),indent=2))
if __name__=='__main__':run()
