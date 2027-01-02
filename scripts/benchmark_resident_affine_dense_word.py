"""Same source-proof blob, resident ABI5 vs ABI6 vs independent C++ references."""
import argparse,json,statistics,subprocess,tempfile,time
from pathlib import Path
from glyph.verified_resident_trace_cli import main as prep,runtime_main
from scripts.benchmark_resident_affine import transform,LFSR,CRC

def transform_pair(base):
 s=transform(base);st=s.index(' auto specialized=dlopen(');end=s.index(' std::mt19937_64',st)
 s=s[:st]+''' void *lib[2];glyph_resident_ctx *ctx[2];decltype(&glyph_resident_runs) rr[2];decltype(&glyph_resident_samples) rs[2];
 std::ifstream file(argv[3],std::ios::binary);std::vector<uint8_t> plan((std::istreambuf_iterator<char>(file)),{});
 for(unsigned j=0;j<2;j++){lib[j]=dlopen(argv[j+1],RTLD_NOW|RTLD_LOCAL);if(!lib[j])return 2;rr[j]=(decltype(&glyph_resident_runs))dlsym(lib[j],"glyph_resident_runs");rs[j]=(decltype(&glyph_resident_samples))dlsym(lib[j],"glyph_resident_samples");auto init=(decltype(&glyph_resident_init))dlsym(lib[j],"glyph_resident_init");auto size=(decltype(&glyph_resident_context_size))dlsym(lib[j],"glyph_resident_context_size");if(!rr[j]||!rs[j]||!init||!size)return 3;ctx[j]=(glyph_resident_ctx*)malloc(size());if(!ctx[j]||init(ctx[j],plan.data(),plan.size()))return 7;}
'''+s[end:]
 old='int rc=mode==2?(israw?rs(&ctx,s.init,s.raw.data(),s.raw.size(),r.re.data(),r.re.size(),&r.final,&r.n):rr(&ctx,s.init,s.rr.data(),s.rr.size(),r.re.data(),r.re.size(),&r.final,&r.n)):(israw?raw(s.init,s.raw.data(),s.raw.size(),r.ev.data(),r.ev.size(),&r.final,&r.n):run(s.init,s.runs.data(),s.runs.size(),r.ev.data(),r.ev.size(),&r.final,&r.n));'
 new='unsigned a=mode-2;int rc=israw?rs[a](ctx[a],s.init,s.raw.data(),s.raw.size(),r.re.data(),r.re.size(),&r.final,&r.n):rr[a](ctx[a],s.init,s.rr.data(),s.rr.size(),r.re.data(),r.re.size(),&r.final,&r.n);'
 assert old in s;s=s.replace(old,new).replace('equal(gold[j],result[j],mode==2)','equal(gold[j],result[j],mode>=2)');return s

def run(out,kind):
 src=Path(__file__).resolve().parents[1]/'examples'/('verified_gated_crc32_byte.glyph' if kind=='crc' else 'verified_gated_lfsr32.glyph');base=CRC if kind=='crc' else LFSR
 with tempfile.TemporaryDirectory() as tmp:
  root=Path(tmp);a=[str(src),'--function','step','--pulse','p','--project-field','b0'];assert prep(a+['--output',str(root/'plan')])==0
  for ver in (5,6):assert runtime_main(['--version',str(ver),'--output',str(root/f'rt{ver}')])==0
  # Header contains the sample/run/event declarations only. Reuse generated
  # source ABI header without building its source-specific native artifact.
  bits=16 if kind=='crc' else 8
  (root/'glyph_wide_trace_stream.h').write_text(f'#include <stdint.h>\n#include <stddef.h>\ntypedef uint{bits}_t glyph_wide_sample;typedef struct {{uint32_t ticks;uint64_t input;}} glyph_wide_run;typedef struct {{uint32_t tick;uint64_t state;}} glyph_wide_event;\n')
  (root/'bench.cpp').write_text(transform_pair(base));subprocess.run(['c++','-std=c++17','-O3','-I',str(root/'rt6'),'-I',str(root),str(root/'bench.cpp'),'-o',str(root/'bench'),'-ldl'],check=True)
  raw=subprocess.run([str(root/'bench'),str(root/'rt5/resident.so'),str(root/'rt6/resident.so'),str(root/'plan/plan.bin')],check=True,text=True,capture_output=True,timeout=240).stdout;print(raw,flush=True)
  modes=['tick_cpp','strong_hand_cpp','resident_v5','resident_v6'];names=['packed_long','packed_changing','raw_sparse','raw_dense','raw_mixed'];rows={};build=None
  for l in raw.splitlines():
   z=l.split()
   if z[0]=='table_build':build=float(z[1]);continue
   name=names[int(z[1])]
   if z[0]=='workload':rows[name]=dict(cases=int(z[3]),ticks=int(z[5]),runs=int(z[7]),events=int(z[9]),samples={m:[] for m in modes})
   else:rows[name]['samples'][modes[int(z[2])]].append(float(z[3]))
  for row in rows.values():row['median_ms']={m:statistics.median(v) for m,v in row['samples'].items()}
  out.write_text(json.dumps(dict(hand_build_ms=build,exact=True,workloads=rows),indent=2)+'\n')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--kind',choices=('crc','lfsr'),required=True);p.add_argument('--output',required=True,type=Path);a=p.parse_args();run(a.output,a.kind)
