"""Exact mixed timer+GPIO event replay benchmark; user-supplied trace only."""
import argparse,json,subprocess,tempfile,time,statistics
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main as compile_trace
CODE=r'''
#include "glyph_trace_composed.h"
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <random>
#include <vector>
using U=uint64_t;using Run=glyph_source_run;using Event=glyph_trace_event;
struct Scenario{U initial;std::vector<Run> runs;std::vector<uint8_t> raw;uint32_t ticks;};
struct Result{U final;size_t n;std::vector<Event> events;};
static bool equal(const Result&a,const Result&b){if(a.final!=b.final||a.n!=b.n)return false;for(size_t i=0;i<a.n;i++)if(a.events[i].tick!=b.events[i].tick||a.events[i].state!=b.events[i].state)return false;return true;}
static void push(Result&r,uint32_t tick,uint32_t s){if(r.n==r.events.size())std::abort();r.events[r.n++]={tick,s|64};}
static void raw_runs(const std::vector<uint8_t>&samples,std::vector<Run>&buffer){
 buffer.clear();size_t i=0;
 while(i<samples.size()){
  size_t j=i+1;uint8_t u=samples[i];uint64_t pat=UINT64_C(0x0101010101010101)*u;
  while(samples.size()-j>=8){uint64_t v;std::memcpy(&v,samples.data()+j,8);if(v!=pat)break;j+=8;}
  while(j<samples.size()&&samples[j]==u)j++;
  buffer.push_back({(uint32_t)(j-i),u});i=j;
 }
}
static void tick(const Scenario&c,Result&r,bool raw){
 uint32_t timer=c.initial,s=(c.initial>>32)&1,k=(c.initial>>33)&31,p=(c.initial>>38)&1,t=0;r.n=0;
 auto step=[&](U u){
  unsigned a=u&7,b=(u>>3)&3;if(a&4)timer=0;else if(a&1)timer+=a&2?uint32_t(-1):1;
  p=0;if(b&2)s=k=0;else if(b==s)k=0;else if(++k==32){s=b;k=0;p=1;push(r,t,s);}t++;
 };
 if(raw)for(auto u:c.raw)step(u);else for(auto a:c.runs)for(uint32_t i=0;i<a.ticks;i++)step(a.input);
 r.final=(U(p)<<38)|(U(k)<<33)|(U(s)<<32)|timer;
}
static void hand(const Scenario&c,Result&r,const std::vector<Run>&runs){
 uint32_t timer=c.initial,s=(c.initial>>32)&1,k=(c.initial>>33)&31,p=(c.initial>>38)&1,t=0;r.n=0;
 for(auto a:runs){
  unsigned u=a.input&7,b=(a.input>>3)&3;if(u&4)timer=0;else if(u&1)timer+=u&2?-a.ticks:a.ticks;
  p=0;if(b&2)s=k=0;else if(b==s)k=0;else if(a.ticks>=32-k){unsigned dt=32-k;s=b;k=0;p=dt==a.ticks;push(r,t+dt-1,s);}else k+=a.ticks;t+=a.ticks;
 }
 r.final=(U(p)<<38)|(U(k)<<33)|(U(s)<<32)|timer;
}
int main(int argc,char **argv){
 if(argc!=3)return 1;void *h1=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL),*h2=dlopen(argv[2],RTLD_NOW|RTLD_LOCAL);if(!h1||!h2)return 2;
 auto fastfn=(decltype(&glyph_trace_composed))dlsym(h1,"glyph_trace_composed");auto fullfn=(decltype(&glyph_trace_composed))dlsym(h2,"glyph_trace_composed");if(!fastfn||!fullfn)return 3;
 std::mt19937 g(7302);using Clock=std::chrono::steady_clock;
 for(int w=0;w<3;w++){
  bool raw=w==2;uint32_t horizon=w==0?100000000:w==1?1000000:4000000;
  std::vector<Scenario> data(16);size_t total_runs=0,total_events=0,maxruns=0;
  for(auto&c:data){c.initial=(U(g()&127)<<32)|g();c.ticks=horizon;
   uint32_t left=horizon;
   while(left){uint32_t n=std::min<uint32_t>(left,1u+(g()%(w==0?2000000u:w==1?300u:50000u)));U u=g()%32;
    if(!c.runs.empty()&&c.runs.back().input==u)c.runs.back().ticks+=n;else c.runs.push_back({n,u});left-=n;}
   total_runs+=c.runs.size();maxruns=std::max(maxruns,c.runs.size());
   if(raw){c.raw.reserve(horizon);for(auto a:c.runs)c.raw.insert(c.raw.end(),a.ticks,a.input);}
  }
  std::vector<Result> r0(data.size()),r1(data.size()),r2(data.size()),r3(data.size());std::vector<Run> tmp;tmp.reserve(maxruns);
  std::vector<U> words(4+2*maxruns);std::vector<glyph_trace_run> projected(maxruns);
  auto native=[&](const Scenario&c,Result&r,const std::vector<Run>&rs,bool full=false){
   int rc=(full?fullfn:fastfn)(c.initial,rs.data(),rs.size(),words.data(),words.size(),projected.data(),projected.size(),r.events.data(),r.events.size(),&r.final,&r.n);
   if(rc){std::fprintf(stderr,"composed rejected %d\n",rc);std::abort();}
  };
  for(size_t i=0;i<data.size();i++){
   for(auto*r:{&r0[i],&r1[i],&r2[i],&r3[i]})r->events.resize(maxruns+1);
   tick(data[i],r0[i],raw);hand(data[i],r1[i],data[i].runs);native(data[i],r2[i],data[i].runs);native(data[i],r3[i],data[i].runs,true);if(!equal(r0[i],r1[i])||!equal(r0[i],r2[i])||!equal(r0[i],r3[i]))std::abort();total_events+=r0[i].n;
  }
  std::printf("workload %d cases %zu ticks %llu runs %zu events %zu\n",w,data.size(),(unsigned long long)data.size()*horizon,total_runs,total_events);
  for(unsigned rep=0;rep<5;rep++)for(unsigned k=0;k<4;k++){
   unsigned mode=(rep+k)%4;auto t=Clock::now();
   for(size_t i=0;i<data.size();i++){
    auto &c=data[i];if(mode==0){tick(c,r0[i],raw);continue;}
    if(raw)raw_runs(c.raw,tmp);
    if(mode==1)hand(c,r1[i],raw?tmp:c.runs);else if(mode==2)native(c,r2[i],raw?tmp:c.runs);else native(c,r3[i],raw?tmp:c.runs,true);
   }
   double ms=std::chrono::duration<double,std::milli>(Clock::now()-t).count();
   for(size_t i=0;i<data.size();i++)if(!equal(r0[i],r1[i])||!equal(r0[i],r2[i])||!equal(r0[i],r3[i]))std::abort();
   std::printf("sample %d %d %.9f\n",w,mode,ms);std::fflush(stdout);
  }
 }
}
'''
def run(output):
    src=Path('examples/verified_debounce_timer_composite.glyph')
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);out=root/'composed';t=time.perf_counter()
        assert compile_trace([str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--output',str(out)])==0
        cold=(time.perf_counter()-t)*1000;full=root/'full';t=time.perf_counter()
        assert compile_trace([str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--force-full-block','--output',str(full)])==0
        full_cold=(time.perf_counter()-t)*1000
        (root/'bench.cpp').write_text(CODE)
        subprocess.run(['c++','-O3','-std=c++17','-I',str(out),str(root/'bench.cpp'),'-ldl','-o',str(root/'bench')],check=True)
        p=subprocess.run([str(root/'bench'),str(out/'trace.so'),str(full/'trace.so')],check=True,text=True,capture_output=True,timeout=180)
        print(p.stdout,flush=True);rows={};names=['packed_long','packed_changing','raw_sparse'];modes=['tick_cpp','run_cpp','glyph_composed','glyph_full_block']
        for line in p.stdout.splitlines():
            a=line.split();w=names[int(a[1])]
            if a[0]=='workload':rows[w]=dict(cases=int(a[3]),ticks=int(a[5]),runs=int(a[7]),events=int(a[9]),samples={k:[] for k in modes})
            else:rows[w]['samples'][modes[int(a[2])]].append(float(a[3]))
        for row in rows.values():row['median_ms']={k:statistics.median(v) for k,v in row['samples'].items()}
        output.write_text(json.dumps(dict(exact=True,source_build_ms=cold,full_block_build_ms=full_cold,trace_state_width=7,source_state_width=39,workloads=rows),indent=2)+'\n')
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path,required=True);run(a.parse_args().output)
