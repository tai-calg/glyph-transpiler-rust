"""Strong optimized C++ vs fused stream, same exact outputs, raw scan included."""
import argparse,json,subprocess,tempfile,time,statistics
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main as compile_trace,build
from glyph.verified_bit_trace_stream import render
from glyph.verified_bit_portfolio import prepare
from glyph.assembly_frontend import parse_compilation_model
CODE=r'''
#include "glyph_trace_stream.h"
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <random>
#include <vector>
using U=uint64_t;using Run=glyph_source_run;using Event=glyph_trace_event;using Sample=glyph_source_sample;
constexpr int K=@K@;
constexpr unsigned SO=K==2?33:32,IO=K==2?35:3;
constexpr U IM=(UINT64_C(1)<<(K==2?37:5))-1,SM=(UINT64_C(1)<<(K==2?40:39))-1;
struct Scenario{U init;std::vector<Run> runs;std::vector<Sample> raw;uint32_t ticks;};
struct Result{U final;size_t n;std::vector<Event> events;};
static bool equal(const Result&a,const Result&b){if(a.final!=b.final||a.n!=b.n)return false;for(size_t i=0;i<a.n;i++)if(a.events[i].tick!=b.events[i].tick||a.events[i].state!=b.events[i].state)return false;return true;}
struct Hand {
 uint32_t word,s,k,p,flag,t=0;Result &r;
 Hand(U z,Result&out):word(z),s(z>>SO&1),k(z>>(SO+1)&31),p(z>>(SO+6)&1),flag(z>>32&1),r(out){r.n=0;}
 inline void push(uint32_t tick){if(r.n==r.events.size())std::abort();r.events[r.n++]={tick,s|64};}
 inline void calc(U u,uint32_t n){
  if constexpr(K==2){uint32_t a=u;flag=u>>34&1;if(!(u>>33&1))word+=(u>>32&1)?-(n*a):n*a;}
  else{unsigned a=u&7;if(a&4)word=0;else if(a&1){
   if constexpr(K==0){word+=(a&2)?-n:n;}
   else if(a&2)word=word<n?0:word-n;else word=UINT32_MAX-word<n?UINT32_MAX:word+n;
  }}
 }
 inline void span(U u,uint32_t n){
  calc(u,n);unsigned b=u>>IO&3;p=0;
  if(b&2)s=k=0;else if(b==s)k=0;else if(n>=32-k){unsigned dt=32-k;s=b;k=0;p=dt==n;push(t+dt-1);}else k+=n;t+=n;
 }
 inline void tick(U u){
  calc(u,1);unsigned b=u>>IO&3;p=0;
  if(b&2)s=k=0;else if(b==s)k=0;else if(++k==32){s=b;k=0;p=1;push(t);}t++;
 }
 void done(){r.final=word|(K==2?U(flag)<<32:0)|(U(s)<<SO)|(U(k)<<(SO+1))|(U(p)<<(SO+6));}
};
static inline size_t end_run(const std::vector<Sample>&a,size_t i){
 Sample u=a[i++];constexpr size_t lanes=8/sizeof(Sample);
 if constexpr(sizeof(Sample)<8){uint64_t pat=(UINT64_MAX/((UINT64_C(1)<<(8*sizeof(Sample)))-1))*u;
  while(a.size()-i>=lanes){uint64_t v;std::memcpy(&v,a.data()+i,8);if(v!=pat)break;i+=lanes;}}
 while(i<a.size()&&a[i]==u)i++;return i;
}
static void tick(const Scenario&c,Result&r,bool raw){
 Hand h(c.init,r);
 if(raw)for(auto u:c.raw)h.tick(u);else for(auto a:c.runs)for(uint32_t i=0;i<a.ticks;i++)h.tick(a.input);
 h.done();
}
static void span(const Scenario&c,Result&r,bool raw,bool adaptive=false){
 Hand h(c.init,r);
 if(raw){
  size_t i=0,n=c.raw.size();
  while(i<n){
   if(adaptive){size_t m=std::min<size_t>(64,n-i),ch=0;for(size_t j=1;j<m;j++)ch+=c.raw[i+j]!=c.raw[i+j-1];
    if(m<=16||ch*8>=m){size_t end=std::min(n,i+1024);for(;i<end;i++)h.tick(c.raw[i]);continue;}}
   size_t end=end_run(c.raw,i);h.span(c.raw[i],end-i);i=end;
  }
 }else for(auto a:c.runs)h.span(a.input,a.ticks);
 h.done();
}
int main(int argc,char **argv){
 if(argc!=3)return 1;
 auto lib=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);if(!lib)return 2;
 auto rawfn=(decltype(&glyph_trace_stream_samples))dlsym(lib,"glyph_trace_stream_samples");
 auto runfn=(decltype(&glyph_trace_stream_runs))dlsym(lib,"glyph_trace_stream_runs");if(!rawfn||!runfn)return 3;
 auto old=dlopen(argv[2],RTLD_NOW|RTLD_LOCAL);if(!old)return 4;auto oldraw=(decltype(&glyph_trace_stream_samples))dlsym(old,"glyph_trace_stream_samples");auto oldrun=(decltype(&glyph_trace_stream_runs))dlsym(old,"glyph_trace_stream_runs");if(!oldraw||!oldrun)return 5;
 std::mt19937_64 g(750219+K);using Clock=std::chrono::steady_clock;
 for(int workload=0;workload<5;workload++){
  bool raw=workload>=2;uint32_t horizon=workload==0?100000000:workload==1?1000000:workload==2?4000000:1000000;
  if(K==2&&raw)horizon/=2;
  size_t num=raw?8:16;std::vector<Scenario> data(num);size_t runs=0,events=0,maxruns=0;
  for(auto&c:data){
   c.init=g()&SM;c.ticks=horizon;
   uint32_t left=horizon;
   while(left){
    uint32_t n=1;
    if(workload==0)n=1+g()%2000000;
    if(workload==1)n=1+g()%300;
    if(workload==2)n=1+g()%50000;
    if(workload==3)n=1+g()%4;
    if(workload==4)n=((horizon-left)/16384%2)?1+g()%3:1+g()%16384;
    n=std::min(n,left);U u=g()&IM;
    if(!c.runs.empty()&&c.runs.back().input==u)c.runs.back().ticks+=n;else c.runs.push_back({n,u});
    left-=n;
   }
   runs+=c.runs.size();maxruns=std::max(maxruns,c.runs.size());
   if(raw){c.raw.reserve(horizon);for(auto a:c.runs)c.raw.insert(c.raw.end(),a.ticks,(Sample)a.input);}
  }
  std::vector<Result> r0(num),r1(num),r2(num),r3(num),r4(num);
  auto native=[&](const Scenario&c,Result&r,bool legacy=false){
   int rc=raw?(legacy?oldraw:rawfn)(c.init,c.raw.data(),c.raw.size(),r.events.data(),r.events.size(),&r.final,&r.n):(legacy?oldrun:runfn)(c.init,c.runs.data(),c.runs.size(),r.events.data(),r.events.size(),&r.final,&r.n);
   if(rc){std::fprintf(stderr,"stream rejected %d\n",rc);std::abort();}
  };
  for(size_t i=0;i<num;i++){
   for(auto*r:{&r0[i],&r1[i],&r2[i],&r3[i],&r4[i]})r->events.resize(std::min<size_t>(maxruns+1,1+horizon/32)+1);
   tick(data[i],r0[i],raw);span(data[i],r1[i],raw);span(data[i],r2[i],raw,true);native(data[i],r3[i]);native(data[i],r4[i],true);
   if(!equal(r0[i],r1[i])||!equal(r0[i],r2[i])||!equal(r0[i],r3[i])||!equal(r0[i],r4[i]))std::abort();events+=r0[i].n;
  }
  std::printf("workload %d cases %zu ticks %llu runs %zu events %zu samplebytes %zu\n",workload,num,(unsigned long long)num*horizon,runs,events,sizeof(Sample));
  for(unsigned rep=0;rep<5;rep++)for(unsigned k=0;k<5;k++){
   unsigned mode=(rep+k)%5;auto start=Clock::now();
   for(size_t i=0;i<num;i++){
    if(mode==0)tick(data[i],r0[i],raw);
    else if(mode==1)span(data[i],r1[i],raw);
    else if(mode==2)span(data[i],r2[i],raw,true);
    else if(mode==3)native(data[i],r3[i]);else native(data[i],r4[i],true);
   }
   double ms=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
   for(size_t i=0;i<num;i++)if(!equal(r0[i],r1[i])||!equal(r0[i],r2[i])||!equal(r0[i],r3[i])||!equal(r0[i],r4[i]))std::abort();
   std::printf("sample %d %d %.9f\n",workload,mode,ms);std::fflush(stdout);
  }
 }
}
'''
def run(output):
    results={}
    for k,kind in enumerate(('timer','saturating','variable')):
        src=Path('examples/verified_debounce_'+kind+'_composite.glyph')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);out=root/'stream';t=time.perf_counter()
            assert compile_trace([str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--stream','--output',str(out)])==0
            cold=(time.perf_counter()-t)*1000
            old=root/'legacy';old.mkdir();t=time.perf_counter()
            files,_=render(prepare(parse_compilation_model(src.read_text()),'step'),'deb.pulse',['deb.stable'],optimized=False)
            build('cc',old,files);old_cold=(time.perf_counter()-t)*1000
            (root/'bench.cpp').write_text(CODE.replace('@K@',str(k)))
            subprocess.run(['c++','-O3','-std=c++17','-I',str(out),str(root/'bench.cpp'),'-ldl','-o',str(root/'bench')],check=True)
            p=subprocess.run([str(root/'bench'),str(out/'trace.so'),str(old/'trace.so')],check=True,text=True,capture_output=True,timeout=180)
            print(kind,p.stdout,flush=True);rows={};names=['packed_long','packed_changing','raw_sparse','raw_dense','raw_mixed'];modes=['tick_cpp','run_cpp','adaptive_cpp','glyph_stream','glyph_legacy']
            for line in p.stdout.splitlines():
                a=line.split();w=names[int(a[1])]
                if a[0]=='workload':rows[w]=dict(cases=int(a[3]),ticks=int(a[5]),runs=int(a[7]),events=int(a[9]),sample_bytes=int(a[11]),samples={m:[] for m in modes})
                else:rows[w]['samples'][modes[int(a[2])]].append(float(a[3]))
            for row in rows.values():row['median_ms']={m:statistics.median(v) for m,v in row['samples'].items()}
            results[kind]=dict(source_build_ms=cold,legacy_build_ms=old_cold,exact=True,workloads=rows)
            output.write_text(json.dumps(results,indent=2)+'\n')
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path,required=True);run(a.parse_args().output)
