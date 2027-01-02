"""One source proof, resident vs source-compiled and independently handwritten
modular arithmetic. Full final state and all chronological events checked."""
import argparse,ctypes as C,json,random,statistics,subprocess,tempfile,time
from array import array
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
from glyph.verified_resident_trace_cli import runtime_main
CPP=r'''
#include <cstdint>
#include <cstddef>
#include <algorithm>
struct Run{uint32_t ticks;uint64_t input;};struct Event{uint32_t tick;uint64_t state;};
struct Hand{
 uint32_t q,t=0,p;Event*e;size_t cap,n=0;bool ok=true;
 Hand(uint64_t s,Event*x,size_t c):q(s),p(s>>32),e(x),cap(c){}
 void push(uint32_t ti,uint32_t x){if(n==cap)ok=false;else e[n++]={ti,(x&65535u)|65536u};}
 inline void tick(uint64_t u){p=(u>>34&1)&&((q&65535u)==65535u);uint32_t a=u;if(!(u>>33&1))q+=(u>>32&1)?-a:a;if(p)push(t,q);++t;}
 inline void span(uint64_t u,uint32_t n){
  bool marker=u>>34&1;uint32_t a=u,delta=(u>>33&1)?0:(u>>32&1)?-a:a;
  if(marker){uint32_t d=delta&65535u,diff=(65535u-q)&65535u;
   if(!d){if(!diff)for(uint32_t j=0;j<n;j++)push(t+j,q);}
   else{unsigned sh=__builtin_ctz(d);uint32_t period=1u<<(16-sh);if(!(diff&((1u<<sh)-1))){uint32_t x=1,odd=d>>sh;for(unsigned k=0;k<4;k++)x*=2-odd*x;uint32_t first=((diff>>sh)*x)&(period-1);for(uint32_t j=first;j<n;j+=period)push(t+j,q+(j+1)*delta);}}}
  p=marker&&((q+(n-1)*delta)&65535u)==65535u;q+=n*delta;t+=n;
 }
 int done(uint64_t*f,size_t*w){if(!ok)return 2;*f=q|(uint64_t(p)<<32);*w=n;return 0;}
};
extern "C" int cpp_runs(uint64_t s,const Run*x,size_t n,Event*e,size_t cap,uint64_t*f,size_t*w,int fast){
 Hand h(s,e,cap);for(size_t j=0;j<n;j++){if(fast)h.span(x[j].input,x[j].ticks);else for(uint32_t k=0;k<x[j].ticks;k++)h.tick(x[j].input);}return h.done(f,w);
}
extern "C" int cpp_samples(uint64_t s,const uint64_t*x,size_t n,Event*e,size_t cap,uint64_t*f,size_t*w,int fast){
 Hand h(s,e,cap);if(!fast){for(size_t i=0;i<n;i++)h.tick(x[i]);}
 else for(size_t i=0;i<n;){size_t m=std::min<size_t>(64,n-i),ch=0;for(size_t j=1;j<m;j++)ch+=x[i+j]!=x[i+j-1];
  if(m<=16||ch*8>=m){size_t end=std::min(n,i+1024);for(;i<end;i++)h.tick(x[i]);}
  else{size_t j=i+1;while(j<n&&x[j]==x[i])++j;h.span(x[i],j-i);i=j;}}
 return h.done(f,w);
}
'''
def run(output):
 rng=random.Random(10606);root=Path(__file__).resolve().parents[1];src=root/'examples/verified_wide_variable_pulse32.glyph'
 with Runtime() as rt,tempfile.TemporaryDirectory() as tmp:
  d=Path(tmp);(d/'ref.cpp').write_text(CPP);subprocess.run(['c++','-O3','-std=c++17','-shared','-fPIC',str(d/'ref.cpp'),'-o',str(d/'ref.so')],check=True)
  ref=C.CDLL(str(d/'ref.so'))
  for mode in ('runs','samples'):
   f=getattr(ref,'cpp_'+mode);f.argtypes=[C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t),C.c_int];f.restype=C.c_int
  rt.load();t=time.perf_counter_ns();p=Program(rt,src,'step','pulse',['word.p0.q0']);fresh=(time.perf_counter_ns()-t)/1e6
  assert p.preferred=='resident';p.prepare_compiled();results={}
  assert runtime_main(['--version','9','--output',str(d/'old')])==0
  old=C.CDLL(str(d/'old/resident.so'));old.glyph_resident_context_size.restype=C.c_size_t;old.glyph_resident_init.argtypes=[C.c_void_p,C.c_void_p,C.c_size_t];blob=C.create_string_buffer(p._plan_bytes);ctx=(C.c_uint64*((old.glyph_resident_context_size()+7)//8))();assert old.glyph_resident_init(ctx,blob,len(p._plan_bytes))==0
  for mode in ('runs','samples'):
   f=getattr(old,'glyph_resident_'+mode);f.argtypes=[C.c_void_p,C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)];f.restype=C.c_int
  with p:
   for name,n,cases in [('raw_sparse',2_000_000,8),('raw_dense',500_000,8),('packed_long',100_000_000,8)]:
    rows=[]
    for j in range(cases):
     initial=rng.getrandbits(33);left=n;runs=[]
     while left:
      span=left if name=='packed_long' else rng.randrange(1,2_000_001) if name=='packed_changing' else rng.randrange(1,50001) if name=='raw_sparse' else rng.randrange(1,5)
      span=min(left,span);u=(rng.getrandbits(32)|1)|(1<<34)|(rng.randrange(2)<<32)
      if name=='raw_dense' and rng.randrange(4)==0:u|=1<<33
      runs.append((span,u));left-=span
     if name.startswith('packed'):b=Batch.runs(64,runs)
     else:
      raw=array('Q')
      for k,u in runs:raw.extend(array('Q',[u])*k)
      b=Batch.raw(64,raw.tobytes())
     rows.append((initial,b))
    bufs=[EventBuffer(10000) for _ in rows]
    def measure(mode):
     final=[];t=time.perf_counter_ns()
     for (s,b),buf in zip(rows,bufs):
      if mode.endswith('_cpp'):
       f=C.c_uint64();w=C.c_size_t();assert getattr(ref,'cpp_'+b.mode)(s,C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w),int(mode=='strong_cpp'))==0;buf._written=w.value;final.append(f.value)
      elif mode=='abi9':
       f=C.c_uint64();w=C.c_size_t();assert getattr(old,'glyph_resident_'+b.mode)(ctx,s,C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w))==0;buf._written=w.value;final.append(f.value)
      else:final.append(p.execute_into(s,b,buf,mode).final_state)
     ms=(time.perf_counter_ns()-t)/1e6;return ms,[(f,b.events()) for f,b in zip(final,bufs)]
    gold=measure('tick_cpp')[1];modes=['tick_cpp','strong_cpp','abi9','resident','compiled'];samples={m:[] for m in modes}
    for rep in range(3 if name.startswith('packed') else 7):
     for j in range(len(modes)):
      m=modes[(rep+j)%len(modes)];ms,z=measure(m);assert z==gold,(name,m);samples[m].append(ms)
    med={m:statistics.median(v) for m,v in samples.items()}
    results[name]=dict(ticks=sum(b.ticks for _,b in rows),events=sum(len(e) for _,e in gold),samples_ms=samples,median_ms=med);print(name,med,flush=True)
   output.write_text(json.dumps(dict(exact=True,runtime_build_ms=rt.build_ms,fresh_source_session_ms=fresh,proof_ms=p.proof_ms,init_ms=p.init_ms,compiled_prepare_ms=p.compiled_ms,workloads=results),indent=2)+'\n')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path);run(p.parse_args().output)
