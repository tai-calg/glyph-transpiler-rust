import ctypes as C,json,random,statistics,tempfile,time,subprocess
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
from benchmark_sharded_runs import timers_source
ROOT=Path(__file__).resolve().parents[1]/'examples'
CPP=r'''
#include <cstdint>
#include <cstddef>
struct Event{uint32_t tick;uint64_t state;};
static inline uint32_t crc(uint32_t x,uint32_t u){return(x>>1)^(((x^u)&1)?0xa001:0);}
static uint32_t lut[256];
extern "C" void init(){for(unsigned i=0;i<256;i++){unsigned v=i;for(unsigned j=0;j<8;j++)v=crc(v,0);lut[i]=v;}}
static inline uint32_t timer(uint32_t x,unsigned a){return(a&4)?0:(a&1)?x+((a&2)?-1:1):x;}
static inline uint64_t pulse_state(unsigned s,unsigned k,unsigned p){return (uint64_t(s)<<48)|(uint64_t(k)<<49)|(uint64_t(p)<<54);}
extern "C" int run_crc(uint64_t initial,const uint8_t*u,size_t n,Event*e,size_t cap,uint64_t*f,size_t*w,int fast){
 uint32_t x=initial&65535,t=initial>>16,s=initial>>48&1,k=initial>>49&31,p=initial>>54&1;size_t got=0;
 if(!fast){for(size_t i=0;i<n;i++){unsigned v=u[i],b=v>>4&3;x=crc(x,v&1);t=timer(t,v>>1&7);p=0;if(b&2)s=k=0;else if(b==s)k=0;else if(++k==32){s=b;k=0;p=1;if(got==cap)return 2;e[got++]={(uint32_t)i,pulse_state(s,k,p)|x|(uint64_t(t)<<16)};}}}
 else {
  for(size_t i=0;i<n;i++){unsigned b=u[i]>>4&3;p=0;if(b&2)s=k=0;else if(b==s)k=0;else if(++k==32){s=b;k=0;p=1;if(got==cap)return 2;e[got++]={(uint32_t)i,pulse_state(s,k,p)};}}
  size_t start=0;
  for(size_t j=0;j<=got;j++){
   size_t end=j<got?(size_t)e[j].tick+1:n;
   // Explicit hand-tuned CRC byte slicing. Each input bit is read exactly once.
   size_t i=start;uint32_t y=x;
   while(end-i>=8){unsigned b=0;for(unsigned h=0;h<8;h++)b|=(u[i+h]&1)<<h;y=(y>>8)^lut[(y^b)&255];i+=8;}
   for(;i<end;i++)y=crc(y,u[i]&1);x=y;
   for(i=start;i<end;i++)t=timer(t,u[i]>>1&7);
   if(j<got)e[j].state|=x|(uint64_t(t)<<16);start=end;
  }
 }
 *f=pulse_state(s,k,p)|x|(uint64_t(t)<<16);*w=got;return 0;
}
static inline uint32_t counter(uint32_t s,unsigned u){return(u&4)?0:((u&1)?(s+((u&2)?-1:1))&4095:s);}
static inline uint64_t full(const uint32_t*q,unsigned s,unsigned k,unsigned p){return q[0]|(uint64_t(q[1])<<12)|(uint64_t(q[2])<<24)|(uint64_t(q[3])<<36)|pulse_state(s,k,p);}
extern "C" int run_timers(uint64_t initial,const uint16_t*u,size_t n,Event*e,size_t cap,uint64_t*f,size_t*w,int fast){
 uint32_t q[4];for(unsigned j=0;j<4;j++)q[j]=(initial>>(12*j))&4095;
 unsigned s=initial>>48&1,k=initial>>49&31,p=initial>>54&1;size_t got=0;
 if(!fast){for(size_t i=0;i<n;i++){unsigned b=u[i]>>12&3;for(unsigned g=0;g<4;g++)q[g]=counter(q[g],u[i]>>(3*g)&7);p=0;if(b&2)s=k=0;else if(b==s)k=0;else if(++k==32){s=b;k=0;p=1;if(got==cap)return 2;e[got++]={(uint32_t)i,full(q,s,k,p)};}}}
 else {
  for(size_t i=0;i<n;i++){unsigned b=u[i]>>12&3;p=0;if(b&2)s=k=0;else if(b==s)k=0;else if(++k==32){s=b;k=0;p=1;if(got==cap)return 2;e[got++]={(uint32_t)i,pulse_state(s,k,p)};}}
  for(unsigned g=0;g<4;g++){size_t start=0;unsigned d=q[g];
   for(size_t j=0;j<=got;j++){size_t end=j<got?(size_t)e[j].tick+1:n;
    for(size_t i=start;i<end;i++){unsigned a=u[i]>>(3*g)&7;d=(a&4)?0:(a&1)?d+((a&2)?-1:1):d;}
    if(j<got)e[j].state|=uint64_t(d&4095)<<(12*g);start=end;
   }q[g]=d&4095;
  }
 }
 *f=full(q,s,k,p);*w=got;return 0;
}
'''
def run():
    rng=random.Random(136);out={}
    with tempfile.TemporaryDirectory() as tmp,Runtime() as rt:
        folder=Path(tmp);timerfile=folder/'timers.glyph';timerfile.write_text(timers_source())
        (folder/'ref.cpp').write_text(CPP);subprocess.run(['c++','-O3','-shared','-fPIC',str(folder/'ref.cpp'),'-o',str(folder/'ref.so')],check=True)
        ref=C.CDLL(str(folder/'ref.so'));ref.init()
        for key,src,pulse,fields,refname,shift in [('crc',ROOT/'verified_mixed_crc_timer_debounce.glyph','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],'run_crc',4),('timers',timerfile,'deb.pulse',[*(f'{v}.b11'for v in 'abcd'),'deb.stable'],'run_timers',12)]:
            fref=getattr(ref,refname);fref.argtypes=[C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t),C.c_int];fref.restype=C.c_int
            with Program(rt,src,'step',pulse,fields,'resident') as p:
                for name in ('random','eventful','no_pulse','held_sparse'):
                    rows=[];bufs=[]
                    for j in range(4):
                        state=rng.getrandbits(p.state_bits);n=2_000_000
                        if name=='random':xs=[rng.getrandbits(p.input_bits)for _ in range(n)]
                        elif name=='eventful':xs=[rng.getrandbits(shift)|(((i//64)&1)<<shift) for i in range(n)]
                        elif name=='no_pulse':xs=[rng.getrandbits(shift)|(2<<shift) for _ in range(n)]
                        else:xs=[v for _ in range((n+8191)//8192) for v in [rng.getrandbits(shift)|(2<<shift)]*8192][:n]
                        rows.append((state,Batch.samples(p.sample_bits,xs)));bufs.append(EventBuffer(n//16+2))
                    def measured(mode):
                        r=[];t=time.perf_counter_ns();cpu=time.thread_time_ns()
                        for (s,b),buf in zip(rows,bufs):
                            if mode.startswith('cpp'):
                                f=C.c_uint64();w=C.c_size_t();assert fref(s,C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w),int(mode=='cpp_hand'))==0
                                buf._written=w.value;z=f.value
                            else:z=p.execute_into(s,b,buf,'resident-block' if mode=='block' else 'resident-raw-sequential' if mode=='original' else 'resident').final_state
                            r.append((z,buf.events()))
                        return dict(wall_ms=(time.perf_counter_ns()-t)/1e6,cpu_ms=(time.thread_time_ns()-cpu)/1e6),r
                    a,gold=measured('cpp_tick');times={'cpp_tick':[a],'cpp_hand':[],'original':[],'block':[],'auto':[]}
                    for i in range(7):
                        order=list(times)[1:];rng.shuffle(order)
                        for mode in order:
                            ms,z=measured(mode);assert z==gold,(key,name,mode);times[mode].append(ms)
                    strategies=[p.sample_strategy(s,b)for s,b in rows];out[key+'/'+name]=dict(strategies=strategies,ticks=8000000,events=sum(len(r[1])for r in gold),input_bytes=sum(len(b.data)for _,b in rows),median={k:{f:statistics.median(v[f]for v in vals) for f in vals[0]}for k,vals in times.items()},samples=times,exact=True)
                    print(key,name,strategies,out[key+'/'+name]['median'],flush=True)
    print(json.dumps(out,indent=2))
if __name__=='__main__':run()
