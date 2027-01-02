"""Generic periodic queue: same full output, direct C++ tick, tailored hand, old/new engine."""
import argparse,json,os,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
CODE=r'''
#include "glyph_periodic_trace.h"
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <dlfcn.h>
#include <vector>
#include <cstdlib>
using U=uint64_t;using Event=glyph_wide_event;using Sample=glyph_wide_sample;
static unsigned qstep(unsigned s,unsigned u){if(u&4)return 0;unsigned lo=s&1,hi=s>>1&1,busy=s>>2&1,phase=s>>6&1,req=u&1,service=u>>1&1;
 unsigned deq=(!busy)&service&(lo|hi),inc=req&((!(lo&hi))|deq),oi=inc&!deq,od=deq&!inc,ack=busy&service;
 return (lo^(inc!=deq))|((hi^((oi&lo)|(od&!lo)))<<1)|(((busy&!service)|deq)<<2)|(ack<<3)|((req&!inc)<<4)|(inc<<5)|((phase!=ack)<<6);}
struct Result{U state;size_t n;std::vector<Event> e;};
static void tick(const std::vector<Sample>&p,uint32_t q,uint32_t tail,Result&r){unsigned word=0,s=0,k=0,flag=0;uint32_t t=0;r.n=0;
 auto step=[&](Sample u){word=qstep(word,u&7);unsigned b=u>>3&3;flag=0;if(b&2)s=k=0;else if(b==s)k=0;else if(++k==32){s=b;k=0;flag=1;r.e[r.n++]={t,s|64};}t++;};
 for(uint32_t i=0;i<q;i++)for(auto u:p)step(u);for(uint32_t i=0;i<tail;i++)step(p[i]);r.state=word|(U(s)<<7)|(U(k)<<8)|(U(flag)<<13);}
// Deliberately strongest workload-tailored hand code: algebraically exact
// for these two fixed initial-0 patterns, not a generic accelerator.
static void hand(unsigned which,uint32_t q,uint32_t tail,Result&r){if(!which){r.state=tail==1?33:0;r.n=0;return;}r.state=19;r.n=q*2;
 for(uint32_t i=0;i<q;i++){r.e[2*i]={i*80+31,65};r.e[2*i+1]={i*80+71,64};}}
static bool eq(const Result&a,const Result&b){if(a.state!=b.state||a.n!=b.n)return false;for(size_t i=0;i<a.n;i++)if(a.e[i].tick!=b.e[i].tick||a.e[i].state!=b.e[i].state)return false;return true;}
int main(int argc,char**argv){if(argc!=3)return 1;using Clock=std::chrono::steady_clock;decltype(&glyph_wide_trace_periodic) f[2];for(int i=0;i<2;i++){auto l=dlopen(argv[i+1],RTLD_NOW|RTLD_LOCAL);if(!l)return 2;f[i]=(decltype(&glyph_wide_trace_periodic))dlsym(l,"glyph_wide_trace_periodic");if(!f[i])return 3;}
 volatile U sink=0;for(unsigned w=0;w<2;w++){std::vector<Sample> p=w?std::vector<Sample>(80,9):std::vector<Sample>{1,0,4};if(w)for(unsigned i=40;i<80;i++)p[i]=1;uint32_t q=w?100000:33333333,tail=w?0:1;Result gold{0,0,std::vector<Event>(w?200000:0)},result{0,0,std::vector<Event>(w?200000:0)};tick(p,q,tail,gold);hand(w,q,tail,result);if(!eq(gold,result))return 4;
 printf("workload %u ticks %llu events %zu\n",w,(unsigned long long)p.size()*q+tail,gold.n);fflush(stdout);
 for(unsigned rep=0;rep<7;rep++)for(unsigned j=0;j<4;j++){unsigned mode=(j+rep)%4;auto t=Clock::now();if(mode==0)tick(p,q,tail,result);else if(mode==1)hand(w,q,tail,result);else{int rc=f[mode-2](0,p.data(),p.size(),q,tail,result.e.data(),result.e.size(),&result.state,&result.n);if(rc)return 5;}double ms=std::chrono::duration<double,std::milli>(Clock::now()-t).count();sink^=result.state;if(!eq(gold,result))return 6;printf("time %u %u %.12f\n",w,mode,ms);fflush(stdout);}
 }return sink==UINT64_MAX?7:0;}
'''
def run(old,out):
 src=Path(__file__).resolve().parents[1]/'examples/verified_debounce_queue_composite.glyph'
 with tempfile.TemporaryDirectory() as tmp:
  root=Path(tmp);cold={}
  for name,checkout in [('old',old),('new',Path.cwd())]:
   d=root/name;t=time.perf_counter();a=[str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--auto-stream','--output',str(d)]
   if name=='old':subprocess.run([sys.executable,'-m','glyph.verified_bit_trace_composed_cli',*a],cwd=checkout,env={**os.environ,'PYTHONPATH':str(checkout)},check=True)
   else:assert main(a)==0
   cold[name]=(time.perf_counter()-t)*1000
  (root/'bench.cpp').write_text(CODE);subprocess.run(['c++','-std=c++17','-O3','-I',str(root/'new'),str(root/'bench.cpp'),'-o',str(root/'bench'),'-ldl'],check=True)
  raw=subprocess.run([str(root/'bench'),str(root/'old/trace.so'),str(root/'new/trace.so')],check=True,text=True,capture_output=True,timeout=180).stdout;print(raw,flush=True)
  modes=['tick_cpp','tailored_hand_cpp','old_periodic','new_periodic'];names=['no_event','eventful'];rows={}
  for l in raw.splitlines():
   a=l.split();name=names[int(a[1])]
   if a[0]=='workload':rows[name]=dict(ticks=int(a[3]),events=int(a[5]),samples={m:[] for m in modes})
   else:rows[name]['samples'][modes[int(a[2])]].append(float(a[3]))
  for row in rows.values():row['median_ms']={m:statistics.median(v) for m,v in row['samples'].items()}
  out.write_text(json.dumps(dict(cold_build_ms=cold,exact=True,workloads=rows,cold_note='old and new different Python process boundaries; new cold separate, hand closed formula specific to fixed benchmark'),indent=2)+'\n')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--old',required=True,type=Path);p.add_argument('--output',required=True,type=Path);a=p.parse_args();run(a.old.resolve(),a.output)
