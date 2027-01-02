"""Exact independent span scans versus original run loop and strong C++."""
import ctypes as C,random,tempfile,time,json,statistics,subprocess,struct
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
from benchmark_resident_affine_key_native import CPP
ROOT=Path(__file__).resolve().parents[1]/'examples'
def timers_source():
    w=12;fields=','.join(f'b{i}:B' for i in range(w))
    args_up=['!s.b0']+[f'(s.b{i}!=('+ '&'.join(f's.b{k}'for k in range(i))+'))' for i in range(1,w)]
    args_dn=['!s.b0']+[f'(s.b{i}!=('+ '&'.join(f'(!s.b{k})'for k in range(i))+'))' for i in range(1,w)]
    deb=(ROOT/'verified_debounce_timer_composite.glyph').read_text().split('*DebState',1)[1].split('*Combined',1)[0]
    return '\n'.join([f'*Reg({fields})','*TimerInput(enable:B,down:B,reset:B)','>timer_step(s:Reg,x:TimerInput):Reg',
      '  x.reset >> Reg('+','.join(['false']*w)+')','  (!x.enable) >> s','  x.down >> Reg('+','.join(args_dn)+')','  _ >> Reg('+','.join(args_up)+')',
      '*DebState'+deb.rstrip(),' *S(a:Reg,b:Reg,c:Reg,d:Reg,deb:DebState)'.lstrip(),'*I(a:TimerInput,b:TimerInput,c:TimerInput,d:TimerInput,deb:DebInput)',
      '>step(s:S,x:I):S','  _ >> S('+','.join(f'timer_step(s.{v},x.{v})'for v in 'abcd')+',deb_step(s.deb,x.deb))'])+'\n'
TIMERS_CPP=r'''
#include <cstdint>
#include <cstddef>
struct Run{uint32_t ticks;uint64_t input;};struct Event{uint32_t tick;uint64_t state;};
static inline uint32_t step(uint32_t s,unsigned u,uint32_t n){return (u&4)?0:((u&1)?(s+((u&2)?-n:n))&4095:s);}
static inline uint64_t full(const uint32_t*q,unsigned s,unsigned k,unsigned p){return q[0]|(uint64_t(q[1])<<12)|(uint64_t(q[2])<<24)|(uint64_t(q[3])<<36)|(uint64_t(s)<<48)|(uint64_t(k)<<49)|(uint64_t(p)<<54);}
extern "C" void init(){}
extern "C" int execute(uint64_t initial,const Run*r,size_t n,Event*ev,size_t cap,uint64_t*f,size_t*w,int fast){
 uint32_t q[4];for(unsigned j=0;j<4;j++)q[j]=(initial>>(12*j))&4095;
 unsigned s=initial>>48&1,k=initial>>49&31,p=initial>>54&1,t=0;size_t got=0;
 for(size_t i=0;i<n;i++){uint64_t u=r[i].input;unsigned b=u>>12&3;uint32_t count=r[i].ticks;
  if(!fast)for(uint32_t j=0;j<count;j++){for(unsigned g=0;g<4;g++)q[g]=step(q[g],u>>(3*g)&7,1);
   p=0;if(b&2)s=k=0;else if(b==s)k=0;else if(++k==32){s=b;k=0;p=1;if(got==cap)return 2;ev[got++]={t,full(q,s,k,p)};}t++;}
  else{unsigned event=0;p=0;if(b&2)s=k=0;else if(b==s)k=0;else if(count>=32-k){event=32-k;s=b;k=0;p=event==count;}else k+=count;
   if(event){uint32_t a[4];for(unsigned g=0;g<4;g++)a[g]=step(q[g],u>>(3*g)&7,event);if(got==cap)return 2;ev[got++]={t+event-1,full(a,s,0,1)};}
   for(unsigned g=0;g<4;g++)q[g]=step(q[g],u>>(3*g)&7,count);t+=count;}
 }
 *f=full(q,s,k,p);*w=got;return 0;
}
'''
def run():
    rng=random.Random(133);out={}
    with tempfile.TemporaryDirectory() as tmp,Runtime() as rt:
        d=Path(tmp);timerfile=d/'timers.glyph';timerfile.write_text(timers_source())
        definitions=[('crc_mixed',ROOT/'verified_mixed_crc_timer_debounce.glyph','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],CPP),
                     ('four_timers',timerfile,'deb.pulse',[*(f'{v}.b11'for v in 'abcd'),'deb.stable'],TIMERS_CPP)]
        for source_name,src,pulse,fields,cpp in definitions:
            (d/(source_name+'.cpp')).write_text(cpp);refpath=d/(source_name+'.so')
            subprocess.run(['c++','-O3','-shared','-fPIC',str(d/(source_name+'.cpp')),'-o',str(refpath)],check=True)
            ref=C.CDLL(str(refpath));ref.init();ref.execute.argtypes=[C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t),C.c_int];ref.execute.restype=C.c_int
            with Program(rt,src,'step',pulse,fields,'resident') as p:
                for name in ('random','local_no_pulse','local_eventful'):
                    rows=[];bufs=[];wires=[]
                    for i in range(8):
                        st=rng.getrandbits(p.state_bits);left=1000000;runs=[];u=0
                        while left:
                            length=min(left,rng.randrange(1,301))
                            if name=='random':u=rng.getrandbits(p.input_bits)
                            else:
                                if source_name=='four_timers':
                                    g=rng.randrange(4);u=(u&~(7<<(3*g)))|(rng.randrange(8)<<(3*g))
                                    if name=='local_no_pulse':u=(u&4095)|(2<<12)
                                    elif len(runs)%5==0:u=(u&4095)|(rng.randrange(2)<<12)
                                else:
                                    g=rng.randrange(2)
                                    if g==0:u=(u&~1)|rng.randrange(2)
                                    else:u=(u&~14)|(rng.randrange(8)<<1)
                                    if name=='local_no_pulse':u=(u&15)|(2<<4)
                                    elif len(runs)%5==0:u=(u&15)|(rng.randrange(2)<<4)
                            runs.append((length,u));left-=length
                        rows.append((st,Batch.runs(p.sample_bits,runs)))
                        wires.append(Batch.packed_wire_runs(p.sample_bits,b''.join(struct.pack('<IQ',*r)for r in runs)))
                        bufs.append(EventBuffer(len(runs)+1))
                    def measured(mode):
                        result=[];t=time.perf_counter_ns();cpu=time.thread_time_ns()
                        for j,((s,b),buf) in enumerate(zip(rows,bufs)):
                            if mode.startswith('cpp'):
                                f=C.c_uint64();w=C.c_size_t();assert ref.execute(s,C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w),int(mode=='cpp_hand'))==0
                                buf._written=w.value;value=f.value
                            else:value=p.execute_into(s,wires[j] if mode.startswith('wire') else b,buf,'resident-sharded' if mode.endswith('sharded') else 'resident' if mode.endswith('auto') else 'resident-sequential').final_state
                            result.append((value,buf.events()))
                        return dict(wall_ms=(time.perf_counter_ns()-t)/1e6,cpu_ms=(time.thread_time_ns()-cpu)/1e6),result
                    ordinary,gold=measured('cpp_tick');times={'cpp_tick':[ordinary],'cpp_hand':[],'native_original':[],'native_sharded':[],'wire_original':[],'wire_sharded':[],'native_auto':[],'wire_auto':[]}
                    for k in range(15):
                        order=list(times)[1:];rng.shuffle(order)
                        for mode in order:
                            t,z=measured(mode);assert z==gold,(source_name,name,mode);times[mode].append(t)
                    strategies=[p.run_strategy(st,b) for st,b in rows];assert strategies==[p.run_strategy(st,b)for (st,_),b in zip(rows,wires)]
                    key=source_name+'/'+name;out[key]=dict(strategies=strategies,ticks=8000000,spans=sum(b.n for _,b in rows),events=sum(len(z[1])for z in gold),median={k:{f:statistics.median(z[f]for z in v)for f in v[0]}for k,v in times.items()},samples=times,exact=True)
                    print(key,strategies,out[key]['median'],flush=True)
    print(json.dumps(out,indent=2))
if __name__=='__main__':run()
