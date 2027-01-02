"""Wide congruence pulse stream benchmark. Complete events + full final parity."""
import argparse,json,subprocess,tempfile,time,statistics
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main as compile_trace
CODE=r'''
#include "glyph_wide_trace_stream.h"
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <random>
#include <vector>
using U=uint64_t;using Run=glyph_wide_run;using Event=glyph_wide_event;
struct Scenario{U init;std::vector<Run> runs;std::vector<uint8_t> raw;uint32_t ticks;};
struct Result{U final;size_t n;std::vector<Event> events;};
static bool equal(const Result&a,const Result&b){if(a.final!=b.final||a.n!=b.n)return false;for(size_t i=0;i<a.n;i++)if(a.events[i].tick!=b.events[i].tick||a.events[i].state!=b.events[i].state)return false;return true;}
struct Hand {
 uint32_t q,t=0;bool p;Result&r;
 Hand(U z,Result& r):q(z),p(z>>32&1),r(r){r.n=0;}
 inline void push(uint32_t tick,uint32_t x){if(r.n==r.events.size())std::abort();r.events[r.n++]={tick,U(x)|(UINT64_C(1)<<32)};}
 inline void tick(unsigned u){
  p=(u&16)&&((q&65535u)==65534u);
  if(u&4)q=0;else if(u&1){if(u&2){if(q)q--;}else if(q!=UINT32_MAX)q++;}
  if(p)push(t,q);t++;
 }
 inline void span(unsigned u,uint32_t n){
  bool test=(u&16)!=0;
  if(u&4){bool first=test&&((q&65535u)==65534u);if(first)push(t,0);q=0;p=n==1&&first;}
  else if(u&1){
   bool down=u&2;uint32_t linear=std::min(n,down?q:UINT32_MAX-q);
   uint32_t first=down?(q-65534u)&65535u:(65534u-q)&65535u;
   if(test)for(uint32_t j=first;j<linear;j+=65536u)push(t+j,down?q-j-1:q+j+1);
   uint32_t pre=down?q-std::min(n-1,q):q+std::min(n-1,UINT32_MAX-q);
   p=test&&((pre&65535u)==65534u);q=down?q-linear:q+linear;
  }else{
   p=test&&((q&65535u)==65534u);if(p)for(uint32_t j=0;j<n;j++)push(t+j,q);
  }
  t+=n;
 }
 void done(){r.final=q|(U(p)<<32);}
};
static size_t end_run(const std::vector<uint8_t>&a,size_t i){
 uint8_t u=a[i++];uint64_t pat=UINT64_C(0x0101010101010101)*u;
 while(a.size()-i>=8){uint64_t v;std::memcpy(&v,a.data()+i,8);if(v!=pat)break;i+=8;}
 while(i<a.size()&&a[i]==u)i++;return i;
}
static void tick(const Scenario&c,Result&r,bool raw){Hand h(c.init,r);if(raw)for(auto u:c.raw)h.tick(u);else for(auto a:c.runs)for(uint32_t i=0;i<a.ticks;i++)h.tick(a.input);h.done();}
static void span(const Scenario&c,Result&r,bool raw,bool adaptive=false){
 Hand h(c.init,r);
 if(raw){size_t i=0,n=c.raw.size();while(i<n){
  if(adaptive){size_t m=std::min<size_t>(64,n-i),ch=0;for(size_t j=1;j<m;j++)ch+=c.raw[i+j]!=c.raw[i+j-1];if(m<=16||ch*8>=m){size_t end=std::min(n,i+1024);for(;i<end;i++)h.tick(c.raw[i]);continue;}}
  size_t end=end_run(c.raw,i);h.span(c.raw[i],end-i);i=end;
 }}else for(auto a:c.runs)h.span(a.input,a.ticks);
 h.done();
}
int main(int argc,char**argv){
 if(argc!=2)return 1;void*lib=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);if(!lib)return 2;
 auto rawfn=(decltype(&glyph_wide_trace_samples))dlsym(lib,"glyph_wide_trace_samples");
 auto runfn=(decltype(&glyph_wide_trace_runs))dlsym(lib,"glyph_wide_trace_runs");if(!rawfn||!runfn)return 3;
 std::mt19937 g(7704);using Clock=std::chrono::steady_clock;
 for(int workload=0;workload<5;workload++){
  bool raw=workload>=2;uint32_t horizon=workload<2?100000000:workload==2?4000000:1000000;
  size_t num=raw?8:32;std::vector<Scenario> data(num);size_t runs=0,events=0,maxruns=0;
  for(auto&c:data){c.init=(U(g()&1)<<32)|g();c.ticks=horizon;uint32_t left=horizon;
   while(left){uint32_t n=1;if(workload==0)n=left;else if(workload==1)n=1+g()%2000000;else if(workload==2)n=1+g()%50000;else if(workload==3)n=1+g()%4;else n=((horizon-left)/16384%2)?1+g()%3:1+g()%16384;n=std::min(n,left);
    unsigned u=workload==0?17:g()%100<3?20:g()%2?17:19;
    if(!c.runs.empty()&&c.runs.back().input==u)c.runs.back().ticks+=n;else c.runs.push_back({n,u});left-=n;}
   runs+=c.runs.size();maxruns=std::max(maxruns,c.runs.size());if(raw){c.raw.reserve(horizon);for(auto a:c.runs)c.raw.insert(c.raw.end(),a.ticks,(uint8_t)a.input);}
  }
  auto native=[&](const Scenario&c,Result&r){int rc=raw?rawfn(c.init,c.raw.data(),c.raw.size(),r.events.data(),r.events.size(),&r.final,&r.n):runfn(c.init,c.runs.data(),c.runs.size(),r.events.data(),r.events.size(),&r.final,&r.n);if(rc){std::fprintf(stderr,"rejected %d\n",rc);std::abort();}};
  std::vector<Result> r0(num),r1(num),r2(num),r3(num);
  for(size_t i=0;i<num;i++){
   // A reset can start a new epoch; generous capacity derived from number
   // of possible epochs plus one pulse per 65536 ticks.
   size_t cap=1+horizon/65536+data[i].runs.size();for(auto*r:{&r0[i],&r1[i],&r2[i],&r3[i]})r->events.resize(cap);
   tick(data[i],r0[i],raw);span(data[i],r1[i],raw);span(data[i],r2[i],raw,true);native(data[i],r3[i]);
   if(!equal(r0[i],r1[i])||!equal(r0[i],r2[i])||!equal(r0[i],r3[i])){
    std::fprintf(stderr,"mismatch workload=%d case=%zu init=%llu tick=%llu/%zu hand=%llu/%zu adaptive=%llu/%zu glyph=%llu/%zu\n",workload,i,(unsigned long long)data[i].init,(unsigned long long)r0[i].final,r0[i].n,(unsigned long long)r1[i].final,r1[i].n,(unsigned long long)r2[i].final,r2[i].n,(unsigned long long)r3[i].final,r3[i].n);
    for(size_t j=0;j<std::min<size_t>(r0[i].n,10);j++)std::fprintf(stderr,"event %zu tick:%u,%llu hand:%u,%llu glyph:%u,%llu\n",j,r0[i].events[j].tick,(unsigned long long)r0[i].events[j].state,r1[i].events[j].tick,(unsigned long long)r1[i].events[j].state,r3[i].events[j].tick,(unsigned long long)r3[i].events[j].state);
    std::abort();
   }events+=r0[i].n;
  }
  std::printf("workload %d cases %zu ticks %llu runs %zu events %zu\n",workload,num,(unsigned long long)num*horizon,runs,events);
  for(unsigned rep=0;rep<5;rep++)for(unsigned k=0;k<4;k++){unsigned mode=(rep+k)%4;auto start=Clock::now();
   for(size_t i=0;i<num;i++){if(mode==0)tick(data[i],r0[i],raw);else if(mode==1)span(data[i],r1[i],raw);else if(mode==2)span(data[i],r2[i],raw,true);else native(data[i],r3[i]);}
   double ms=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
   for(size_t i=0;i<num;i++)if(!equal(r0[i],r1[i])||!equal(r0[i],r2[i])||!equal(r0[i],r3[i]))std::abort();
   std::printf("sample %d %d %.9f\n",workload,mode,ms);std::fflush(stdout);
  }
 }
}
'''
def run(output):
    src=Path('examples/verified_wide_saturating_periodic_pulse32.glyph')
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);out=root/'stream';t=time.perf_counter()
        assert compile_trace([str(src),'--function','step','--pulse','pulse','--project-field','b0','--wide-pulse','--output',str(out)])==0
        cold=(time.perf_counter()-t)*1000
        (root/'bench.cpp').write_text(CODE);subprocess.run(['c++','-O3','-std=c++17','-I',str(out),str(root/'bench.cpp'),'-ldl','-o',str(root/'bench')],check=True)
        p=subprocess.run([str(root/'bench'),str(out/'trace.so')],check=False,text=True,capture_output=True,timeout=240);print(p.stdout,p.stderr,flush=True);p.check_returncode()
        rows={};names=['packed_long','packed_changing','raw_sparse','raw_dense','raw_mixed'];modes=['tick_cpp','run_cpp','adaptive_cpp','glyph_wide']
        for line in p.stdout.splitlines():
            a=line.split();w=names[int(a[1])]
            if a[0]=='workload':rows[w]=dict(cases=int(a[3]),ticks=int(a[5]),runs=int(a[7]),events=int(a[9]),samples={m:[] for m in modes})
            else:rows[w]['samples'][modes[int(a[2])]].append(float(a[3]))
        for row in rows.values():row['median_ms']={m:statistics.median(v) for m,v in row['samples'].items()}
        output.write_text(json.dumps(dict(source_build_ms=cold,exact=True,workloads=rows),indent=2)+'\n')
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path,required=True);run(a.parse_args().output)
