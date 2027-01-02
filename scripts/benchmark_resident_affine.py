"""Pair reusable affine resident vs generated native and strong handwritten code."""
import argparse,json,statistics,subprocess,tempfile,time
from pathlib import Path
from glyph.verified_resident_trace_cli import main as prep,runtime_main
from glyph.verified_bit_trace_composed_cli import main as specialized
from scripts.benchmark_affine_zero_stream import CODE as LFSR
from scripts.benchmark_joint_crc_stream import CODE as CRC

def transform(s):
 s=s.replace('#include "glyph_wide_trace_stream.h"', '#include "glyph_wide_trace_stream.h"\n#include "glyph_resident_trace.h"\n#include <fstream>\n#include <iterator>')
 s=s.replace('std::vector<Run> runs;', 'std::vector<Run> runs;std::vector<glyph_resident_run> rr;').replace('std::vector<Event> ev;', 'std::vector<Event> ev;std::vector<glyph_resident_event> re;')
 s=s.replace('static bool equal(const Result&a,const Result&b)', 'static bool equal(const Result&a,const Result&b,bool resident=false)').replace('a.ev[i].tick!=b.ev[i].tick||a.ev[i].state!=b.ev[i].state','a.ev[i].tick!=(resident?b.re[i].tick:b.ev[i].tick)||a.ev[i].state!=(resident?b.re[i].state:b.ev[i].state)')
 s=s.replace('if(argc!=3)return 1;', 'if(argc!=4)return 1;',1)
 st=s.index(' decltype(&glyph_wide_trace_runs) run[2];');end=s.index(' std::mt19937_64',st)
 s=s[:st]+''' auto specialized=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL),resident=dlopen(argv[2],RTLD_NOW|RTLD_LOCAL);if(!specialized||!resident)return 2;
 auto run=(decltype(&glyph_wide_trace_runs))dlsym(specialized,"glyph_wide_trace_runs");auto raw=(decltype(&glyph_wide_trace_samples))dlsym(specialized,"glyph_wide_trace_samples");auto rr=(decltype(&glyph_resident_runs))dlsym(resident,"glyph_resident_runs");auto rs=(decltype(&glyph_resident_samples))dlsym(resident,"glyph_resident_samples");auto init=(decltype(&glyph_resident_init))dlsym(resident,"glyph_resident_init");if(!run||!raw||!rr||!rs||!init)return 3;
 std::ifstream file(argv[3],std::ios::binary);std::vector<uint8_t> plan((std::istreambuf_iterator<char>(file)),{});glyph_resident_ctx ctx;for(unsigned j=0;j<7;j++){auto t=Clock::now();if(init(&ctx,plan.data(),plan.size()))return 7;printf("init %.9f\\n",std::chrono::duration<double,std::milli>(Clock::now()-t).count());}
'''+s[end:]
 s=s.replace('run_count+=s.runs.size();','for(auto a:s.runs)s.rr.push_back({a.ticks,a.input});run_count+=s.runs.size();')
 s=s.replace('result[j].ev.resize(10000);','result[j].ev.resize(10000);result[j].re.resize(10000);')
 s=s.replace('int a=mode-2;int rc=israw?raw[a](s.init,s.raw.data(),s.raw.size(),r.ev.data(),r.ev.size(),&r.final,&r.n):run[a](s.init,s.runs.data(),s.runs.size(),r.ev.data(),r.ev.size(),&r.final,&r.n);', 'int rc=mode==2?(israw?rs(&ctx,s.init,s.raw.data(),s.raw.size(),r.re.data(),r.re.size(),&r.final,&r.n):rr(&ctx,s.init,s.rr.data(),s.rr.size(),r.re.data(),r.re.size(),&r.final,&r.n)):(israw?raw(s.init,s.raw.data(),s.raw.size(),r.ev.data(),r.ev.size(),&r.final,&r.n):run(s.init,s.runs.data(),s.runs.size(),r.ev.data(),r.ev.size(),&r.final,&r.n));')
 s=s.replace('equal(gold[j],result[j])','equal(gold[j],result[j],mode==2)');return s

def run(out,kind,cross_check=False):
 src=Path(__file__).resolve().parents[1]/'examples'/('verified_gated_crc32_byte.glyph' if kind=='crc' else 'verified_gated_lfsr32.glyph');base=CRC if kind=='crc' else LFSR
 with tempfile.TemporaryDirectory() as tmp:
  root=Path(tmp);a=[str(src),'--function','step','--pulse','p','--project-field','b0'];cold={k:[] for k in ('runtime_build','plan_prepare','plan_verify','compiled_build')};t=time.perf_counter();assert runtime_main(['--output',str(root/'rt')])==0;cold['runtime_build'].append((time.perf_counter()-t)*1000)
  for j in range(5):
   b=a+['--output',str(root/f'plan{j}')]+(['--cross-check'] if cross_check else []);t=time.perf_counter();assert prep(b)==0;cold['plan_prepare'].append((time.perf_counter()-t)*1000);t=time.perf_counter();assert prep(b+['--verify'])==0;cold['plan_verify'].append((time.perf_counter()-t)*1000);t=time.perf_counter();assert specialized(a+['--auto-stream','--output',str(root/f'compiled{j}')])==0;cold['compiled_build'].append((time.perf_counter()-t)*1000)
  (root/'bench.cpp').write_text(transform(base));subprocess.run(['c++','-std=c++17','-O3','-I',str(root/'rt'),'-I',str(root/'compiled0'),str(root/'bench.cpp'),'-o',str(root/'bench'),'-ldl'],check=True)
  raw=subprocess.run([str(root/'bench'),str(root/'compiled0/trace.so'),str(root/'rt/resident.so'),str(root/'plan0/plan.bin')],check=True,text=True,capture_output=True,timeout=240).stdout;print(raw,flush=True)
  modes=['tick_cpp','strong_hand_cpp','resident','source_compiled'];names=['packed_long','packed_changing','raw_sparse','raw_dense','raw_mixed'];rows={};build=None;init=[]
  for l in raw.splitlines():
   z=l.split()
   if z[0]=='table_build':build=float(z[1]);continue
   if z[0]=='init':init.append(float(z[1]));continue
   name=names[int(z[1])]
   if z[0]=='workload':rows[name]=dict(cases=int(z[3]),ticks=int(z[5]),runs=int(z[7]),events=int(z[9]),samples={m:[] for m in modes})
   else:rows[name]['samples'][modes[int(z[2])]].append(float(z[3]))
  for row in rows.values():row['median_ms']={m:statistics.median(v) for m,v in row['samples'].items()}
  cold['native_init']=init;out.write_text(json.dumps(dict(cold_ms=cold,cold_median_ms={k:statistics.median(v) for k,v in cold.items()},hand_build_ms=build,exact=True,workloads=rows,plan_bytes=(root/'plan0/plan.bin').stat().st_size,runtime_bytes=(root/'rt/resident.so').stat().st_size),indent=2)+'\n')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--kind',choices=('crc','lfsr'),required=True);p.add_argument('--output',required=True,type=Path);p.add_argument('--cross-check',action='store_true');a=p.parse_args();run(a.output,a.kind,a.cross_check)
