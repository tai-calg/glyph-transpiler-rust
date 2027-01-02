"""Paired kernel timing with full chronological trace parity, not MCU timing."""
import argparse,json,subprocess,tempfile,time,statistics,os
from pathlib import Path
from glyph.verified_bit_trace_cli import main as compile_trace
C=r'''
#include "glyph_trace.h"
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <random>
#include <vector>
using Run=glyph_trace_run;using Event=glyph_trace_event;using U=uint32_t;
constexpr U D=32,P=1u<<GLYPH_TRACE_PULSE_BIT;
struct Scenario{U initial;std::vector<Run> runs;std::vector<uint8_t> samples;U ticks=0;};
struct Result{std::vector<Event> events;size_t got=0;U final=0;};
static bool same(const Result&a,const Result&b){if(a.final!=b.final||a.got!=b.got)return false;for(size_t i=0;i<a.got;i++)if(a.events[i].tick!=b.events[i].tick||a.events[i].state!=b.events[i].state)return false;return true;}
static void tick(Result &r,const Scenario& c,bool raw){
 r.got=0;U s=c.initial&1,k=(c.initial&(P-1))>>1,t=0,pulse=c.initial&P;
 auto step=[&](U x){pulse=0;if(x&2)s=k=0;else if(x==s)k=0;else if(++k==D){s=x;k=0;pulse=P;if(r.got==r.events.size())std::abort();r.events[r.got++]={t,s|P};}t++;};
 if(raw)for(U x:c.samples)step(x);else for(auto a:c.runs)for(U i=0;i<a.ticks;i++)step(a.input);
 r.final=s|(k<<1)|pulse;
}
static void hand(Result&r,const Scenario&c,bool raw,bool wordscan=false){
 r.got=0;U s=c.initial&1,k=(c.initial&(P-1))>>1,t=0,pulse=c.initial&P;
 auto span=[&](U n,U x){pulse=0;if(x&2)s=k=0;else if(x==s)k=0;else if(n>=D-k){U dt=D-k;if(r.got==r.events.size())std::abort();r.events[r.got++]={t+dt-1,x|P};s=x;k=0;pulse=dt==n?P:0;}else k+=n;t+=n;};
 if(raw){size_t i=0;while(i<c.samples.size()){size_t j=i+1;auto x=c.samples[i];if(wordscan){uint64_t pat=UINT64_C(0x0101010101010101)*x;while(c.samples.size()-j>=8){uint64_t v;std::memcpy(&v,c.samples.data()+j,8);if(v!=pat)break;j+=8;}}while(j<c.samples.size()&&c.samples[j]==x)j++;span(j-i,x);i=j;}}
 else for(auto a:c.runs)span(a.ticks,a.input);
 r.final=s|(k<<1)|pulse;
}
static void native(Result&r,const Scenario&c,bool raw,size_t cap,bool scratch=false){
 size_t n=0;int rc=scratch?(raw?glyph_trace_samples_scratch(c.initial,c.samples.data(),c.samples.size(),r.events.data(),cap,&r.final,&n):glyph_trace_runs_scratch(c.initial,c.runs.data(),c.runs.size(),r.events.data(),cap,&r.final,&n)):raw?glyph_trace_samples(c.initial,c.samples.data(),c.samples.size(),r.events.data(),cap,&r.final,&n):glyph_trace_runs(c.initial,c.runs.data(),c.runs.size(),r.events.data(),cap,&r.final,&n);
 if(rc)std::abort();r.got=n;
}
int main(){
 std::mt19937 gen(7201);using Clock=std::chrono::steady_clock;
 for(int workload=0;workload<4;workload++){
  bool raw=workload!=0;U horizon=workload==0?100000000:workload==1?4000000:workload==2?1000000:128;
  size_t times=workload==0?8:workload==3?4096:8;std::vector<Scenario> data(times);
  size_t totalruns=0,events=0;
  for(auto&c:data){c.initial=(gen()%2)|((gen()%D)<<1);U left=horizon;
   while(left){U n=workload==0?1+gen()%4000000:workload==1?1+gen()%100000:workload==2?1+gen()%4:1+gen()%20;n=std::min(n,left);
    uint8_t u=gen()%16==0?2:gen()%2;
    if(!c.runs.empty()&&c.runs.back().input==u)c.runs.back().ticks+=n;else c.runs.push_back({n,u});left-=n;
   }
   c.ticks=horizon;totalruns+=c.runs.size();
   if(raw){c.samples.reserve(horizon);for(auto a:c.runs)c.samples.insert(c.samples.end(),a.ticks,a.input);}
  }
  std::vector<Result> reference(times),fast(times),strong(times),local(times),scratch(times);
  size_t cap=workload==3?128:workload==2?glyph_trace_capacity(horizon):16384;for(size_t i=0;i<times;i++){reference[i].events.resize(cap);fast[i].events.resize(cap);strong[i].events.resize(cap);local[i].events.resize(cap);scratch[i].events.resize(cap);tick(reference[i],data[i],raw);hand(fast[i],data[i],raw);hand(strong[i],data[i],raw,true);native(local[i],data[i],raw,cap);native(scratch[i],data[i],raw,cap,true);if(!same(reference[i],fast[i])||!same(reference[i],strong[i])||!same(reference[i],local[i])||!same(reference[i],scratch[i]))std::abort();events+=reference[i].got;}
  std::printf("workload %d cases %zu ticks %llu runs %zu events %zu\n",workload,times,(unsigned long long)times*horizon,totalruns,events);
  for(int rep=0;rep<7;rep++)for(int r=0;r<5;r++){
   int mode=(rep+r)%5;auto start=Clock::now();
   for(size_t i=0;i<times;i++)if(mode==0)tick(reference[i],data[i],raw);else if(mode==1)hand(fast[i],data[i],raw);else if(mode==2)hand(strong[i],data[i],raw,true);else if(mode==3)native(local[i],data[i],raw,cap);else native(scratch[i],data[i],raw,cap,true);
   auto ms=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
   for(size_t i=0;i<times;i++)if(!same(reference[i],fast[i])||!same(reference[i],strong[i])||!same(reference[i],local[i])||!same(reference[i],scratch[i]))std::abort();
   std::printf("sample %d %d %.9f\n",workload,mode,ms);std::fflush(stdout);
  }
 }
}
'''
def run(output):
    source=Path('examples/verified_gpio_debounce32.glyph')
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);out=root/'engine';t=time.perf_counter()
        assert compile_trace([str(source),'--function','step','--pulse','pulse','--output',str(out)])==0
        cold=(time.perf_counter()-t)*1000
        (root/'bench.cpp').write_text(C);subprocess.run(['cc','-O3','-c',str(out/'trace.c'),'-o',str(root/'trace.o')],check=True)
        subprocess.run(['c++','-std=c++17','-O3','-I',str(out),str(root/'bench.cpp'),str(root/'trace.o'),'-o',str(root/'bench')],check=True)
        p=subprocess.run([str(root/'bench')],check=True,capture_output=True,text=True,timeout=120)
        print(p.stdout,flush=True);rows={};names=['packed_sparse','raw_sparse','raw_dense','raw_short'];modes=['tick_cpp','run_cpp','wordscan_cpp','glyph','glyph_scratch']
        for line in p.stdout.splitlines():
            a=line.split();w=names[int(a[1])]
            if a[0]=='workload':rows[w]=dict(cases=int(a[3]),ticks=int(a[5]),runs=int(a[7]),events=int(a[9]),samples={k:[] for k in modes})
            else:rows[w]['samples'][modes[int(a[2])]].append(float(a[3]))
        for row in rows.values():row['median_ms']={k:statistics.median(v) for k,v in row['samples'].items()}
        output.write_text(json.dumps(dict(exact=True,source_build_ms=cold,workloads=rows,generated_table_and_library_bytes=(out/'trace.c').stat().st_size+(out/'trace.so').stat().st_size),indent=2)+'\n')
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path,required=True);run(a.parse_args().output)
