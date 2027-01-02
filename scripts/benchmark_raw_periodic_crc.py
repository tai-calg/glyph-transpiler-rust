"""Same raw buffers, identical outputs: tick vs tuned period detector vs v90/v91."""
import argparse,json,os,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main as compile_trace
from scripts.benchmark_periodic_crc_stream import CODE as PREFIX
CODE=PREFIX[:PREFIX.index('int main(')]+r'''
#include <cstring>
static U tickraw(U init,const std::vector<Sample>&a){uint32_t x=init;for(auto b:a)x=step(x,b);return x;}
static U fast_raw(U init,const std::vector<Sample>&a){size_t n=a.size();if(n>=4096){uint16_t pi[512]={0};for(unsigned i=1;i<512;i++){unsigned j=pi[i-1];while(j&&a[i]!=a[j])j=pi[j-1];if(a[i]==a[j])++j;pi[i]=j;}size_t len=512-pi[511];
 if(len>=2&&len<=256&&n/len>=32&&std::memcmp(a.data()+len,a.data(),(n-len)*sizeof(Sample))==0){uint32_t x=init,c=0,stride=len;for(unsigned j=0;j<len;j++)c=step(c,a[j]);for(unsigned q=n/len;q;q>>=1){if(q&1)x=jump(x,stride)^c;if(q>1){c=jump(c,stride)^c;stride*=2;}}for(unsigned j=0;j<n%len;j++)x=step(x,a[j]);return x;}}
 return tickraw(init,a);}
int main(int argc,char**argv){using Clock=std::chrono::steady_clock;if(argc!=3)return 1;prepare();decltype(&glyph_wide_trace_samples) fn[2];for(int j=1;j<3;j++){auto l=dlopen(argv[j],RTLD_NOW|RTLD_LOCAL);if(!l)return 2;fn[j-1]=(decltype(&glyph_wide_trace_samples))dlsym(l,"glyph_wide_trace_samples");if(!fn[j-1])return 3;}
 std::mt19937_64 g(9102);volatile U sink=0;
 for(unsigned w=0;w<5;w++){unsigned len=w==0?7:w==1?64:w==2?256:64;size_t horizon=4000000;std::vector<std::vector<Sample>> data(8);std::vector<U> init(8),gold(8);for(unsigned j=0;j<8;j++){auto&a=data[j];a.resize(horizon);init[j]=g()&0x1ffffffffULL;for(unsigned i=0;i<len;i++)a[i]=g()&255;a[0]=0;a[1]=127;for(size_t i=len;i<horizon;i++)a[i]=w==4?g()&255:a[i-len];if(w==3)a.back()^=128;gold[j]=tickraw(init[j],a);}
  printf("workload %u cases 8 ticks %llu bytes %llu events 0\n",w,(unsigned long long)8*horizon,(unsigned long long)8*horizon*sizeof(Sample));fflush(stdout);
  for(unsigned r=0;r<7;r++)for(unsigned l=0;l<4;l++){unsigned mode=(l+r)%4;auto t=Clock::now();for(unsigned j=0;j<8;j++){U value;size_t count=0;auto&a=data[j];if(mode==0)value=tickraw(init[j],a);else if(mode==1)value=fast_raw(init[j],a);else{int rc=fn[mode-2](init[j],a.data(),a.size(),NULL,0,&value,&count);if(rc||count)return 4;}if(value!=gold[j])return 5;sink^=value;}
   printf("time %u %u %.9f\n",w,mode,std::chrono::duration<double,std::milli>(Clock::now()-t).count());fflush(stdout);}
 }return sink==UINT64_MAX?6:0;}
'''
def run(old,out):
    src=Path(__file__).resolve().parents[1]/'examples/verified_gated_crc32_byte.glyph'
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);cold={}
        for name,checkout in (('old',old),('new',Path.cwd())):
            d=root/name;t=time.perf_counter();a=[str(src),'--function','step','--pulse','p','--project-field','b0','--auto-stream','--output',str(d)]
            if name=='old':subprocess.run([sys.executable,'-m','glyph.verified_bit_trace_composed_cli',*a],cwd=checkout,env={**os.environ,'PYTHONPATH':str(checkout)},check=True)
            else:assert compile_trace(a)==0
            cold[name]=(time.perf_counter()-t)*1000
        (root/'bench.cpp').write_text(CODE);subprocess.run(['c++','-std=c++17','-O3','-I',str(root/'new'),str(root/'bench.cpp'),'-o',str(root/'bench'),'-ldl'],check=True)
        raw=subprocess.run([str(root/'bench'),str(root/'old/trace.so'),str(root/'new/trace.so')],check=True,text=True,capture_output=True,timeout=180).stdout;print(raw,flush=True)
        modes=['tick_cpp','hand_raw_detector_cpp','old_raw','new_raw'];names=['period7','period64','period256','near_period_last_changed','random_dense'];rows={}
        for l in raw.splitlines():
            a=l.split();name=names[int(a[1])]
            if a[0]=='workload':rows[name]=dict(cases=int(a[3]),ticks=int(a[5]),input_bytes=int(a[7]),events=int(a[9]),samples={m:[] for m in modes})
            else:rows[name]['samples'][modes[int(a[2])]].append(float(a[3]))
        for row in rows.values():row['median_ms']={m:statistics.median(v) for m,v in row['samples'].items()}
        out.write_text(json.dumps(dict(cold_build_ms=cold,exact=True,workloads=rows,cold_note='paired build process boundaries differ; raw inputs fully inspected on detected period'),indent=2)+'\n')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--old',required=True,type=Path);p.add_argument('--output',required=True,type=Path);a=p.parse_args();run(a.old.resolve(),a.output)
