"""Exact same periodic timer/debounce input against independent C++ references."""
import ctypes as C,json,statistics,subprocess,tempfile,time
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,digest
from glyph.verified_resident_trace_cli import runtime_main
CPP=r'''
#include <cstdint>
#include <cstddef>
struct Event{uint32_t tick;uint64_t state;};
static inline unsigned deb(unsigned s,unsigned u){unsigned sample=u&1,reset=u&2,stable=s&1,k=s>>1&31;if(reset)return 0;if(sample==stable)return stable;if(++k==32)return sample|64;return stable|(k<<1);}
static inline uint32_t timer(uint32_t s,unsigned u){if(u&4)return 0;if(u&1)return s+(u&2?-1u:1u);return s;}
extern "C" int replay(uint64_t initial,const uint8_t*pat,size_t len,uint32_t reps,uint32_t tail,Event*e,size_t cap,uint64_t*f,size_t*w,int fast){
 uint32_t q=initial,t=0;unsigned s=initial>>32&127;size_t got=0;
 uint32_t offset=0;bool set=false;for(size_t j=0;j<len;j++){unsigned u=pat[j];set|=!!(u&4);offset=timer(offset,u);}
 uint32_t seen[128]={};size_t counts[128]={};bool have[128]={};
 auto step=[&](unsigned u){q=timer(q,u&7);s=deb(s,u>>3);if(s&64){if(got==cap)return false;e[got++]={t,q|(uint64_t(s)<<32)};}++t;return true;};
 for(uint32_t i=0;i<reps;){
  if(fast&&have[s]&&counts[s]==got){uint32_t cycle=i-seen[s],skip=((reps-i)/cycle)*cycle;if(skip){q=set?offset:q+offset*skip;t+=uint32_t(len)*skip;i+=skip;continue;}}
  have[s]=true;seen[s]=i;counts[s]=got;
  for(size_t j=0;j<len;j++)if(!step(pat[j]))return 2;i++;
 }
 for(size_t j=0;j<tail;j++)if(!step(pat[j]))return 2;
 *f=q|(uint64_t(s)<<32);*w=got;return 0;
}
'''
def run():
 root=Path(__file__).resolve().parents[1];src=root/'examples/verified_debounce_timer_composite.glyph';out={}
 with tempfile.TemporaryDirectory() as tmp:
  d=Path(tmp);rt=d/'rt';t=time.perf_counter_ns();assert runtime_main(['--output',str(rt)])==0;build=(time.perf_counter_ns()-t)/1e6;assert runtime_main(['--output',str(rt),'--verify'])==0;pin=digest((rt/'resident.so').read_bytes())
  (d/'ref.cpp').write_text(CPP);subprocess.run(['c++','-O3','-std=c++17','-shared','-fPIC',str(d/'ref.cpp'),'-o',str(d/'ref.so')],check=True)
  lib=C.CDLL(str(d/'ref.so'));f=lib.replay;f.argtypes=[C.c_uint64,C.c_void_p,C.c_size_t,C.c_uint32,C.c_uint32,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t),C.c_int];f.restype=C.c_int
  with Runtime.from_pinned(rt,pin) as r:
   t=time.perf_counter_ns()
   with Program(r,src,'step','deb.pulse',['deb.stable','timer.b31']) as p:
    prep=(time.perf_counter_ns()-t)/1e6
    for name,raw,n,tail in [('no_pulse',bytes([1,9,9,9]),25000000,0),('transient',bytes([9]),100000000,0),('tail',bytes([1,9,9,9]),24999999,3)]:
     b=Batch.periodic(8,raw,n,tail);buf=EventBuffer(100);samples={k:[] for k in ('tick_cpp','strong_cpp','resident')}
     def cpp(fast):
      v=C.c_uint64();w=C.c_size_t();t=time.perf_counter_ns();assert f(123,C.c_char_p(raw),len(raw),n,tail,buf._data,buf.capacity,C.byref(v),C.byref(w),fast)==0;buf._written=w.value;return (time.perf_counter_ns()-t)/1e6,(v.value,buf.events())
     ms,gold=cpp(0);samples['tick_cpp'].append(ms)
     for i in range(11):
      for mode in ('resident','strong_cpp') if i%2==0 else ('strong_cpp','resident'):
       if mode=='resident':
        t=time.perf_counter_ns();v=p.execute_into(123,b,buf);actual=(v.final_state,buf.events());ms=(time.perf_counter_ns()-t)/1e6
       else:ms,actual=cpp(1)
       assert actual==gold;samples[mode].append(ms)
     out[name]=dict(ticks=b.ticks,events=len(gold[1]),median_ms={k:statistics.median(v) for k,v in samples.items()},samples_ms=samples)
     print(name,out[name]['median_ms'],flush=True)
 print(json.dumps(dict(exact=True,runtime_install_ms=build,source_prep_with_preinstalled_ms=prep,scope='ordinary C++ scalar one sample vs strong independent period cycle+constant modular composition hand implementation and resident ABI14 eleven warmed repeats, full state+events equal; source prep and initial install separate',workloads=out),indent=2))
if __name__=='__main__':run()
