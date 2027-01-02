"""Same-run cold resident plan vs source-specific native, exact queue workloads."""
import argparse,json,statistics,subprocess,tempfile,time
from pathlib import Path
from glyph.verified_resident_trace_cli import main as prepare,runtime_main
from glyph.verified_bit_trace_composed_cli import main as specialized
CODE=r'''
#include "glyph_resident_trace.h"
#include "glyph_periodic_trace.h"
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <random>
#include <vector>
#include <dlfcn.h>
using U=uint64_t;using Sample=uint8_t;using Event=glyph_wide_event;
static unsigned qstep(unsigned s,unsigned u){if(u&4)return 0;unsigned lo=s&1,hi=s>>1&1,busy=s>>2&1,phase=s>>6&1,req=u&1,service=u>>1&1;
 unsigned deq=(!busy)&service&(lo|hi),inc=req&((!(lo&hi))|deq),oi=inc&!deq,od=deq&!inc,ack=busy&service;
 return (lo^(inc!=deq))|((hi^((oi&lo)|(od&!lo)))<<1)|(((busy&!service))|deq)<<2|(ack<<3)|((req&!inc)<<4)|(inc<<5)|((phase!=ack)<<6);}
struct Sc{U init;std::vector<Sample> pat;uint32_t reps,tail;};struct R{U state=0;size_t n=0;std::vector<Event> ev;std::vector<glyph_resident_event> re;};
static uint64_t step(U state,uint8_t u){unsigned word=qstep(state&127,u&7),s=state>>7&1,k=state>>8&31,b=u>>3&3,flag=0;if(b&2)s=k=0;else if(b==s)k=0;else if(++k==32){s=b;k=0;flag=1;}return word|(U(s)<<7)|(U(k)<<8)|(U(flag)<<13);}
static void tick(const Sc&a,R&r){U state=a.init;r.n=0;uint32_t t=0;auto one=[&](uint8_t u){state=step(state,u);if(state>>13&1)r.ev[r.n++]={t,64|(state>>7&1)};t++;};for(unsigned q=0;q<a.reps;q++)for(auto u:a.pat)one(u);for(unsigned j=0;j<a.tail;j++)one(a.pat[j]);r.state=state;}
// Hand exploits guaranteed period-start reset; all source states after a
// complete period identical. Preserve each observed event and the tail.
static void hand(const Sc&a,R&r){U s=a.init;r.n=0;uint32_t t=0;for(auto u:a.pat){s=step(s,u);if(s>>13&1)r.ev[r.n++]={t,64|(s>>7&1)};++t;}size_t e=r.n;for(unsigned q=1;q<a.reps&&e;q++)for(size_t j=0;j<e;j++){auto v=r.ev[j];v.tick+=q*a.pat.size();r.ev[r.n++]=v;}t=a.reps*a.pat.size();for(unsigned j=0;j<a.tail;j++){s=step(s,a.pat[j]);if(s>>13&1)r.ev[r.n++]={t+j,64|(s>>7&1)};}r.state=s;}
static bool eq(const R&a,const R&b,bool resident){if(a.state!=b.state||a.n!=b.n)return false;for(size_t j=0;j<a.n;j++){U tick=resident?b.re[j].tick:b.ev[j].tick,state=resident?b.re[j].state:b.ev[j].state;if(a.ev[j].tick!=tick||a.ev[j].state!=state)return false;}return true;}
int main(int argc,char**argv){if(argc!=4)return 1;using Clock=std::chrono::steady_clock;auto lib=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);auto rt=dlopen(argv[2],RTLD_NOW|RTLD_LOCAL);if(!lib||!rt)return 2;
 auto init=(decltype(&glyph_resident_init))dlsym(rt,"glyph_resident_init");auto resident=(decltype(&glyph_resident_periodic))dlsym(rt,"glyph_resident_periodic");auto compiled=(decltype(&glyph_wide_trace_periodic))dlsym(lib,"glyph_wide_trace_periodic");auto rr=(decltype(&glyph_resident_samples))dlsym(rt,"glyph_resident_samples");auto cr=(decltype(&glyph_wide_trace_samples))dlsym(lib,"glyph_wide_trace_samples");if(!init||!resident||!compiled||!rr||!cr)return 3;
 std::ifstream file(argv[3],std::ios::binary);std::vector<uint8_t> blob((std::istreambuf_iterator<char>(file)),{});glyph_resident_ctx ctx;std::mt19937 g(9303);volatile U sink=0;
 for(unsigned j=0;j<9;j++){auto t=Clock::now();if(init(&ctx,blob.data(),blob.size()))return 4;printf("init %.12f\n",std::chrono::duration<double,std::milli>(Clock::now()-t).count());}
 for(unsigned w=0;w<3;w++){std::vector<Sc> data(8);std::vector<R> gold(8),r(8);uint64_t total=0,events=0;
  for(unsigned j=0;j<8;j++){auto&a=data[j];a.init=g()&16383;unsigned horizon=w==0?100000000:w==1?8000000:1000000;
   if(w==2){a.pat.resize(horizon);for(auto&v:a.pat)v=g()&31;a.reps=1;a.tail=0;}
   else{a.pat.push_back(20);if(w==0){for(unsigned k=0;k<2+j;k++)a.pat.push_back(g()&7);}else{for(unsigned k=0;k<36+j;k++)a.pat.push_back(8|(g()&7));for(unsigned k=0;k<37+j;k++)a.pat.push_back(g()&7);}a.tail=j%a.pat.size();a.reps=(horizon-a.tail)/a.pat.size();}
   total+=(uint64_t)a.reps*a.pat.size()+a.tail;size_t cap=w==1?250000:1000;gold[j].ev.resize(cap);r[j].ev.resize(cap);r[j].re.resize(cap);tick(a,gold[j]);events+=gold[j].n;}
  printf("workload %u ticks %llu events %llu\n",w,(unsigned long long)total,(unsigned long long)events);fflush(stdout);
  unsigned modes=w==2?3:4;for(unsigned rep=0;rep<(w==0?3:7);rep++)for(unsigned k=0;k<modes;k++){unsigned mode=(rep+k)%modes;auto t=Clock::now();for(unsigned j=0;j<8;j++){auto&a=data[j];auto&o=r[j];int rc=0;
   if(mode==0)tick(a,o);else if(w!=2&&mode==1)hand(a,o);else if(mode==modes-2){rc=w==2?cr(a.init,a.pat.data(),a.pat.size(),o.ev.data(),o.ev.size(),&o.state,&o.n):compiled(a.init,a.pat.data(),a.pat.size(),a.reps,a.tail,o.ev.data(),o.ev.size(),&o.state,&o.n);}else{rc=w==2?rr(&ctx,a.init,a.pat.data(),a.pat.size(),o.re.data(),o.re.size(),&o.state,&o.n):resident(&ctx,a.init,a.pat.data(),a.pat.size(),a.reps,a.tail,o.re.data(),o.re.size(),&o.state,&o.n);}if(rc)return 5;sink^=o.state;}
   double ms=std::chrono::duration<double,std::milli>(Clock::now()-t).count();for(unsigned j=0;j<8;j++)if(!eq(gold[j],r[j],mode==modes-1))return 6;printf("time %u %u %.12f\n",w,mode,ms);fflush(stdout);}}
 return sink==UINT64_MAX?7:0;}
'''
def run(out):
 src=Path(__file__).resolve().parents[1]/'examples/verified_debounce_queue_composite.glyph'
 with tempfile.TemporaryDirectory() as tmp:
  root=Path(tmp);args=[str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable'];cold={'runtime_build':[],'plan_prepare':[],'plan_verify':[],'compiled_build':[]}
  t=time.perf_counter();assert runtime_main(['--output',str(root/'rt')])==0;cold['runtime_build'].append((time.perf_counter()-t)*1000)
  for j in range(5):
   d=root/f'plan{j}';a=args+['--output',str(d)];t=time.perf_counter();assert prepare(a)==0;cold['plan_prepare'].append((time.perf_counter()-t)*1000);t=time.perf_counter();assert prepare(a+['--verify'])==0;cold['plan_verify'].append((time.perf_counter()-t)*1000)
   t=time.perf_counter();assert specialized(args+['--auto-stream','--output',str(root/f'compiled{j}')])==0;cold['compiled_build'].append((time.perf_counter()-t)*1000)
  (root/'bench.cpp').write_text(CODE);subprocess.run(['c++','-std=c++17','-O3','-I',str(root/'rt'),'-I',str(root/'compiled0'),str(root/'bench.cpp'),'-o',str(root/'bench'),'-ldl'],check=True)
  raw=subprocess.run([str(root/'bench'),str(root/'compiled0/trace.so'),str(root/'rt/resident.so'),str(root/'plan0/plan.bin')],check=True,text=True,capture_output=True,timeout=240).stdout;print(raw,flush=True)
  modes=['tick_cpp','hand_cpp','source_compiled','resident'];names=['periodic_no_events','periodic_events','dense_raw'];rows={};init=[]
  for l in raw.splitlines():
   a=l.split()
   if a[0]=='init':init.append(float(a[1]));continue
   name=names[int(a[1])];ms=modes if name!='dense_raw' else ['tick_cpp','source_compiled','resident']
   if a[0]=='workload':rows[name]=dict(ticks=int(a[3]),events=int(a[5]),samples={m:[] for m in ms})
   else:rows[name]['samples'][ms[int(a[2])]].append(float(a[3]))
  for row in rows.values():row['median_ms']={m:statistics.median(v) for m,v in row['samples'].items()}
  cold['native_init']=init;out.write_text(json.dumps(dict(cold_ms=cold,cold_median_ms={k:statistics.median(v) for k,v in cold.items()},exact=True,workloads=rows,plan_bytes=(root/'plan0/plan.bin').stat().st_size,runtime_bytes=(root/'rt/resident.so').stat().st_size),indent=2)+'\n')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path);run(p.parse_args().output)
