"""Same-plan paired resident ABI1/2 raw performance and independent tick."""
import argparse,json,statistics,subprocess,tempfile,time
from pathlib import Path
from glyph.verified_resident_trace_cli import main,runtime_main
from glyph.verified_bit_trace_composed_cli import main as specialized
from scripts.benchmark_resident_queue import CODE as BASE
CODE=BASE[:BASE.index('int main(')]+r'''
#include <cstdlib>
int main(int argc,char**argv){if(argc!=5)return 1;using Clock=std::chrono::steady_clock;void *lib[3];for(int i=0;i<3;i++){lib[i]=dlopen(argv[i+1],RTLD_NOW|RTLD_LOCAL);if(!lib[i])return 2;}
 auto compiled=(decltype(&glyph_wide_trace_samples))dlsym(lib[2],"glyph_wide_trace_samples");if(!compiled)return 3;
 std::ifstream file(argv[4],std::ios::binary);std::vector<uint8_t> blob((std::istreambuf_iterator<char>(file)),{});glyph_resident_ctx *ctx[2];decltype(&glyph_resident_samples) rr[2];
 for(int i=0;i<2;i++){auto size=(decltype(&glyph_resident_context_size))dlsym(lib[i],"glyph_resident_context_size");auto init=(decltype(&glyph_resident_init))dlsym(lib[i],"glyph_resident_init");rr[i]=(decltype(&glyph_resident_samples))dlsym(lib[i],"glyph_resident_samples");if(!size||!init||!rr[i])return 4;ctx[i]=(glyph_resident_ctx*)malloc(size());if(!ctx[i]||init(ctx[i],blob.data(),blob.size()))return 5;}
 std::mt19937 g(9403);volatile U sink=0;
 for(unsigned w=0;w<3;w++){std::vector<Sc> data(8);std::vector<R> gold(8),r(8);uint64_t total=0,events=0;
  for(unsigned j=0;j<8;j++){auto&a=data[j];a.init=g()&16383;unsigned horizon=2000000;a.pat.resize(horizon);a.reps=1;a.tail=0;
   if(w==0)for(auto&v:a.pat)v=g()&31;else{size_t i=0;while(i<horizon){size_t n=w==1?1000+g()%10000:(g()%4==0?1000+g()%10000:1+g()%7);Sample v=g()&31;for(size_t k=0;k<n&&i<horizon;k++)a.pat[i++]=v;}}
   total+=horizon;size_t cap=100000;gold[j].ev.resize(cap);r[j].ev.resize(cap);r[j].re.resize(cap);tick(a,gold[j]);events+=gold[j].n;}
  printf("workload %u ticks %llu events %llu\n",w,(unsigned long long)total,(unsigned long long)events);fflush(stdout);
  for(unsigned rep=0;rep<7;rep++)for(unsigned k=0;k<4;k++){unsigned mode=(rep+k)%4;auto t=Clock::now();for(unsigned j=0;j<8;j++){auto&a=data[j];auto&o=r[j];int rc=0;
   if(mode==0)tick(a,o);else if(mode==1)rc=compiled(a.init,a.pat.data(),a.pat.size(),o.ev.data(),o.ev.size(),&o.state,&o.n);else rc=rr[mode-2](ctx[mode-2],a.init,a.pat.data(),a.pat.size(),o.re.data(),o.re.size(),&o.state,&o.n);if(rc)return 6;sink^=o.state;}
   double ms=std::chrono::duration<double,std::milli>(Clock::now()-t).count();for(unsigned j=0;j<8;j++)if(!eq(gold[j],r[j],mode>=2))return 7;printf("time %u %u %.12f\n",w,mode,ms);fflush(stdout);}}
 for(auto p:ctx)free(p);return sink==UINT64_MAX?8:0;}
'''
def run(out):
 src=Path(__file__).resolve().parents[1]/'examples/verified_debounce_queue_composite.glyph'
 with tempfile.TemporaryDirectory() as tmp:
  root=Path(tmp);a=[str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable'];assert main(a+['--output',str(root/'plan')])==0;assert specialized(a+['--auto-stream','--output',str(root/'compiled')])==0
  for ver in (1,2):assert runtime_main(['--version',str(ver),'--output',str(root/f'rt{ver}')])==0
  (root/'bench.cpp').write_text(CODE);subprocess.run(['c++','-std=c++17','-O3','-I',str(root/'rt2'),'-I',str(root/'compiled'),str(root/'bench.cpp'),'-o',str(root/'bench'),'-ldl'],check=True)
  raw=subprocess.run([str(root/'bench'),str(root/'rt1/resident.so'),str(root/'rt2/resident.so'),str(root/'compiled/trace.so'),str(root/'plan/plan.bin')],check=True,text=True,capture_output=True,timeout=180).stdout;print(raw,flush=True)
  names=['dense','sparse','mixed'];modes=['tick_cpp','source_compiled','resident_v1','resident_v2'];rows={}
  for l in raw.splitlines():
   a=l.split();name=names[int(a[1])]
   if a[0]=='workload':rows[name]=dict(ticks=int(a[3]),events=int(a[5]),samples={m:[] for m in modes})
   else:rows[name]['samples'][modes[int(a[2])]].append(float(a[3]))
  for row in rows.values():row['median_ms']={m:statistics.median(v) for m,v in row['samples'].items()}
  out.write_text(json.dumps(dict(exact=True,workloads=rows),indent=2)+'\n')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path);run(p.parse_args().output)
