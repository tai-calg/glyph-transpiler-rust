"""Repeated non-constant data pattern: ordinary table CRC, best specialized hand, auto periodic."""
import argparse,json,statistics,subprocess,tempfile,time
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main as compile_trace
CODE=r'''
#include "glyph_periodic_trace.h"
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <dlfcn.h>
#include <random>
#include <vector>
using U=uint64_t;using Sample=glyph_wide_sample;using Event=glyph_wide_event;
static uint32_t CRC[256],D[27][4][256];
static inline uint32_t step(uint32_t x,uint8_t b){return (x>>8)^CRC[(x^b)&255];}
static uint32_t apply(unsigned k,uint32_t x){return D[k][0][x&255]^D[k][1][x>>8&255]^D[k][2][x>>16&255]^D[k][3][x>>24];}
static uint32_t jump(uint32_t x,uint32_t n){for(unsigned k=0;n;n>>=1,k++)if(n&1)x=apply(k,x);return x;}
static void prepare(){for(unsigned b=0;b<256;b++){uint32_t x=b;for(int i=0;i<8;i++)x=(x>>1)^(-(x&1)&0xedb88320u);CRC[b]=x;}
 for(unsigned j=0;j<4;j++)for(unsigned x=0;x<256;x++)D[0][j][x]=step(x<<(8*j),0);
 for(unsigned k=1;k<27;k++)for(unsigned j=0;j<4;j++)for(unsigned x=0;x<256;x++)D[k][j][x]=apply(k-1,D[k-1][j][x]);}
struct Sc{U init;std::vector<Sample> pat;uint32_t reps,tail;};
static U tick(const Sc&s){uint32_t x=s.init;for(unsigned i=0;i<s.reps;i++)for(auto v:s.pat){x=step(x,v);}for(unsigned j=0;j<s.tail;j++)x=step(x,s.pat[j]);return x;}
static U hand(const Sc&s){uint32_t x=s.init,c=0,stride=s.pat.size();for(auto b:s.pat)c=step(c,b);
 for(unsigned q=s.reps;q;q>>=1){if(q&1)x=jump(x,stride)^c;if(q>1){c=jump(c,stride)^c;stride*=2;}}
 for(unsigned j=0;j<s.tail;j++)x=step(x,s.pat[j]);return x;}
int main(int argc,char**argv){using Clock=std::chrono::steady_clock;auto start=Clock::now();prepare();printf("table_build %.9f\n",std::chrono::duration<double,std::milli>(Clock::now()-start).count());if(argc<2||argc>3)return 1;
 decltype(&glyph_wide_trace_periodic) fn[2];for(int j=1;j<argc;j++){auto lib=dlopen(argv[j],RTLD_NOW|RTLD_LOCAL);if(!lib)return 2;fn[j-1]=(decltype(&glyph_wide_trace_periodic))dlsym(lib,"glyph_wide_trace_periodic");if(!fn[j-1])return 3;}
 unsigned modes=argc+1;std::mt19937_64 g(8901);volatile U sink=0;
 for(unsigned len:{7u,64u,256u}){std::vector<Sc> data(8);std::vector<U> gold(8);unsigned j=0;uint64_t ticks=0;
  for(auto&s:data){s.init=g()&0x1ffffffffULL;s.tail=g()%len;s.reps=(100000000-s.tail)/len;ticks+=(uint64_t)s.reps*len+s.tail;for(unsigned k=0;k<len;k++)s.pat.push_back(g()&255);gold[j++]=tick(s);}
  printf("workload %u cases 8 ticks %llu pattern_samples %u events 0\n",len,(unsigned long long)ticks,len*8);fflush(stdout);
  for(unsigned r=0;r<5;r++)for(unsigned l=0;l<modes;l++){unsigned mode=(l+r)%modes;auto t=Clock::now();for(unsigned i=0;i<8;i++){auto&s=data[i];U value;size_t count=0;
    if(mode==0)value=tick(s);else if(mode==1)value=hand(s);else{int rc=fn[mode-2](s.init,s.pat.data(),s.pat.size(),s.reps,s.tail,NULL,0,&value,&count);if(rc||count)return 4;}
    if(value!=gold[i])return 5;sink^=value;}
   printf("time %u %u %.9f\n",len,mode,std::chrono::duration<double,std::milli>(Clock::now()-t).count());fflush(stdout);}
 }return sink==UINT64_MAX?6:0;}
'''
def run(out,old=None):
    src=Path(__file__).resolve().parents[1]/'examples/verified_gated_crc32_byte.glyph'
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp);cold={};dirs=[]
        if old:
            import os,sys
            d=root/'old';t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_bit_trace_composed_cli',str(src),'--function','step','--pulse','p','--project-field','b0','--auto-stream','--output',str(d)],cwd=old,env={**os.environ,'PYTHONPATH':str(old)},check=True);cold['old']=(time.perf_counter()-t)*1000;dirs.append(d)
        d=root/'auto';t=time.perf_counter();assert compile_trace([str(src),'--function','step','--pulse','p','--project-field','b0','--auto-stream','--output',str(d)])==0;cold['auto']=(time.perf_counter()-t)*1000;dirs.append(d)
        (root/'bench.cpp').write_text(CODE);subprocess.run(['c++','-std=c++17','-O3','-I',str(d),str(root/'bench.cpp'),'-o',str(root/'bench'),'-ldl'],check=True)
        raw=subprocess.run([str(root/'bench'),*(str(d/'trace.so') for d in dirs)],check=True,text=True,capture_output=True,timeout=240).stdout;print(raw,flush=True)
        modes=['tick_table_crc_cpp','hand_crc_period_affine_cpp']+(['old_periodic'] if old else [])+['auto_periodic'];rows={};build=None
        for l in raw.splitlines():
            a=l.split()
            if a[0]=='table_build':build=float(a[1]);continue
            name=a[1]
            if a[0]=='workload':rows[name]=dict(cases=int(a[3]),ticks=int(a[5]),pattern_samples=int(a[7]),events=int(a[9]),samples={m:[] for m in modes})
            else:rows[name]['samples'][modes[int(a[2])]].append(float(a[3]))
        for row in rows.values():row['median_ms']={m:statistics.median(v) for m,v in row['samples'].items()}
        out.write_text(json.dumps(dict(cold_build_ms=cold,hand_build_ms=build,exact=True,workloads=rows,cold_note='old process boundary differs if paired'),indent=2)+'\n')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--old',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args();run(a.output,a.old.resolve() if a.old else None)
