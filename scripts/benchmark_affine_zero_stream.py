"""Independent tick C++, strong hand byte-table matrix jumps, direct BDD, auto GF2."""
import argparse,json,statistics,subprocess,tempfile,time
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
using U=uint64_t;using Run=glyph_wide_run;using Event=glyph_wide_event;using Sample=glyph_wide_sample;
constexpr uint32_t TARGET=0x1234abcd;
struct Sc{U init;std::vector<Run> runs;std::vector<Sample> raw;};
struct Result{U final=0;size_t n=0;std::vector<Event> ev;};
static bool equal(const Result&a,const Result&b){if(a.final!=b.final||a.n!=b.n)return false;for(size_t i=0;i<a.n;i++)if(a.ev[i].tick!=b.ev[i].tick||a.ev[i].state!=b.ev[i].state)return false;return true;}
static inline uint32_t step(uint32_t x){return (x<<1)|((x>>31^x>>21^x>>1^x)&1);}
static uint32_t D[27][4][256];
static uint32_t apply(unsigned k,uint32_t x){return D[k][0][x&255]^D[k][1][x>>8&255]^D[k][2][x>>16&255]^D[k][3][x>>24];}
static void prepare(){for(unsigned j=0;j<4;j++)for(unsigned x=0;x<256;x++)D[0][j][x]=step(x<<(8*j));for(unsigned k=1;k<27;k++)for(unsigned j=0;j<4;j++)for(unsigned x=0;x<256;x++)D[k][j][x]=apply(k-1,D[k-1][j][x]);}
struct Replay{uint32_t x,p,t=0;Result &r;Replay(U init,Result &a):x(init),p(init>>32),r(a){r.n=0;}
 inline void tick(Sample u){p=u&&(x==TARGET);x=step(x);if(p){if(r.n==r.ev.size())std::abort();r.ev[r.n++]={t,U(x)|(UINT64_C(1)<<32)};}++t;}
 inline void span(Sample u,uint32_t n){if(u||n<32){while(n--)tick(u);return;}t+=n;p=0;for(unsigned k=0;n;n>>=1,k++)if(n&1)x=apply(k,x);}
 void done(){r.final=U(x)|(U(p)<<32);}
};
static size_t end_run(const std::vector<Sample>&a,size_t i){auto u=a[i++];uint64_t pat=UINT64_MAX/255*u;while(a.size()-i>=8){uint64_t v;std::memcpy(&v,a.data()+i,8);if(v!=pat)break;i+=8;}while(i<a.size()&&a[i]==u)++i;return i;}
static void cpp(const Sc&s,Result&r,bool raw,bool fast){Replay h(s.init,r);if(raw){if(!fast){for(auto u:s.raw)h.tick(u);}else{size_t i=0,n=s.raw.size();while(i<n){size_t m=std::min<size_t>(64,n-i),ch=0;for(size_t j=1;j<m;j++)ch+=s.raw[i+j]!=s.raw[i+j-1];if(m<=16||ch*8>=m){size_t end=std::min(n,i+1024);for(;i<end;i++)h.tick(s.raw[i]);}else{size_t end=end_run(s.raw,i);h.span(s.raw[i],end-i);i=end;}}}}else for(auto a:s.runs){if(fast)h.span(a.input,a.ticks);else for(unsigned n=0;n<a.ticks;n++)h.tick(a.input);}h.done();}
int main(int argc,char **argv){if(argc!=3)return 1;using Clock=std::chrono::steady_clock;auto start=Clock::now();prepare();printf("table_build %.9f\n",std::chrono::duration<double,std::milli>(Clock::now()-start).count());
 decltype(&glyph_wide_trace_runs) run[2];decltype(&glyph_wide_trace_samples) raw[2];for(int j=0;j<2;j++){auto l=dlopen(argv[j+1],RTLD_NOW|RTLD_LOCAL);if(!l)return 2;run[j]=(decltype(run[j]))dlsym(l,"glyph_wide_trace_runs");raw[j]=(decltype(raw[j]))dlsym(l,"glyph_wide_trace_samples");if(!run[j]||!raw[j])return 3;}
 std::mt19937_64 g(8301);volatile U sink=0;
 for(int w=0;w<5;w++){bool israw=w>=2;unsigned horizon=w==0?100000000:w==1?100000:w==2?2000000:1000000;unsigned cases=israw?8:16;std::vector<Sc> v(cases);size_t run_count=0,event_count=0;
  for(auto &s:v){s.init=TARGET|(g()&1)<<32;uint32_t left=horizon;s.runs.push_back({1,1});--left;unsigned k=0;
   while(left){uint32_t n;unsigned u;
    if(w==0){u=k%2;n=u?unsigned(1+g()%200):unsigned(1000000+g()%4000000);}
    else if(w==1){u=g()%2;n=1+g()%127;}
    else if(w==2){u=k%2;n=u?unsigned(1+g()%20):unsigned(50000+g()%100000);}
    else if(w==3){u=g()%2;n=1;}
    else{u=g()%2;n=k%8==0&&!u?unsigned(5000+g()%10000):unsigned(1+g()%13);}
    n=std::min(left,n);s.runs.push_back({n,u});left-=n;k++;}
   run_count+=s.runs.size();if(israw){s.raw.reserve(horizon);for(auto a:s.runs)s.raw.insert(s.raw.end(),a.ticks,a.input);}
  }
  std::vector<Result> gold(cases),result(cases);for(unsigned j=0;j<cases;j++){gold[j].ev.resize(10000);result[j].ev.resize(10000);cpp(v[j],gold[j],israw,false);event_count+=gold[j].n;}
  printf("workload %d cases %u ticks %llu runs %zu events %zu\n",w,cases,(unsigned long long)cases*horizon,run_count,event_count);fflush(stdout);
  for(int rep=0;rep<(w==0?3:9);rep++)for(int k=0;k<4;k++){int mode=(rep+k)%4;auto t=Clock::now();for(unsigned j=0;j<cases;j++){auto&s=v[j];auto&r=result[j];if(mode<2)cpp(s,r,israw,mode==1);else{int a=mode-2;int rc=israw?raw[a](s.init,s.raw.data(),s.raw.size(),r.ev.data(),r.ev.size(),&r.final,&r.n):run[a](s.init,s.runs.data(),s.runs.size(),r.ev.data(),r.ev.size(),&r.final,&r.n);if(rc)return 4;}sink^=r.final;}
   double ms=std::chrono::duration<double,std::milli>(Clock::now()-t).count();for(unsigned j=0;j<cases;j++)if(!equal(gold[j],result[j]))return 5;printf("time %d %d %.9f\n",w,mode,ms);fflush(stdout);}
 }return sink==UINT64_MAX?6:0;
}
'''
def run(out):
    src=Path(__file__).resolve().parents[1]/'examples/verified_gated_lfsr32.glyph'
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp);cold={}
        for name,flag in [('direct','--direct-stream'),('auto','--auto-stream')]:
            d=root/name;t=time.perf_counter();assert compile_trace([str(src),'--function','step','--pulse','p','--project-field','b0',flag,'--output',str(d)])==0;cold[name]=(time.perf_counter()-t)*1000
        (root/'bench.cpp').write_text(CODE.replace('(decltype(run[j]))','(decltype(&glyph_wide_trace_runs))').replace('(decltype(raw[j]))','(decltype(&glyph_wide_trace_samples))'))
        subprocess.run(['c++','-std=c++17','-O3','-I',str(root/'auto'),str(root/'bench.cpp'),'-o',str(root/'bench'),'-ldl'],check=True)
        raw=subprocess.run([str(root/'bench'),str(root/'direct/trace.so'),str(root/'auto/trace.so')],check=True,text=True,capture_output=True,timeout=240).stdout;print(raw,flush=True)
        modes=['tick_cpp','hand_byte_table_cpp','direct_bdd','auto_affine'];names=['packed_long','packed_changing','raw_sparse','raw_dense','raw_mixed'];rows={};build=None
        for l in raw.splitlines():
            a=l.split()
            if a[0]=='table_build':build=float(a[1]);continue
            name=names[int(a[1])]
            if a[0]=='workload':rows[name]=dict(cases=int(a[3]),ticks=int(a[5]),runs=int(a[7]),events=int(a[9]),samples={m:[] for m in modes})
            else:rows[name]['samples'][modes[int(a[2])]].append(float(a[3]))
        for row in rows.values():row['median_ms']={m:statistics.median(v) for m,v in row['samples'].items()}
        out.write_text(json.dumps(dict(cold_build_ms=cold,hand_build_ms=build,exact=True,workloads=rows),indent=2)+'\n')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);run(p.parse_args().output)
