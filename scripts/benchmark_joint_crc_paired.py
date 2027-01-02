"""Same-run parity and performance: prior auto and current auto, hand and tick."""
import argparse,json,os,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from scripts.benchmark_joint_crc_stream import CODE
from glyph.verified_bit_trace_composed_cli import main as compile_trace

def run(old,out):
    src=Path(__file__).resolve().parents[1]/'examples/verified_gated_crc32_byte.glyph'
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);cold={}
        for name,checkout in [('old',old),('new',Path.cwd())]:
            d=root/name;t=time.perf_counter();args=[str(src),'--function','step','--pulse','p','--project-field','b0','--auto-stream','--output',str(d)]
            if name=='old':subprocess.run([sys.executable,'-m','glyph.verified_bit_trace_composed_cli',*args],cwd=checkout,env={**os.environ,'PYTHONPATH':str(checkout)},check=True)
            else:assert compile_trace(args)==0
            cold[name]=(time.perf_counter()-t)*1000
        (root/'bench.cpp').write_text(CODE.replace('(decltype(run[j]))','(decltype(&glyph_wide_trace_runs))').replace('(decltype(raw[j]))','(decltype(&glyph_wide_trace_samples))'))
        subprocess.run(['c++','-std=c++17','-O3','-I',str(root/'new'),str(root/'bench.cpp'),'-o',str(root/'bench'),'-ldl'],check=True)
        raw=subprocess.run([str(root/'bench'),str(root/'old/trace.so'),str(root/'new/trace.so')],check=True,text=True,capture_output=True,timeout=180).stdout;print(raw,flush=True)
        modes=['tick_table_crc_cpp','hand_byte_table_gf2_cpp','old_auto','new_auto'];names=['packed_long','packed_changing','raw_sparse','raw_dense','raw_mixed'];rows={};build=None
        for l in raw.splitlines():
            a=l.split()
            if a[0]=='table_build':build=float(a[1]);continue
            name=names[int(a[1])]
            if a[0]=='workload':rows[name]=dict(cases=int(a[3]),ticks=int(a[5]),runs=int(a[7]),events=int(a[9]),samples={m:[] for m in modes})
            else:rows[name]['samples'][modes[int(a[2])]].append(float(a[3]))
        for row in rows.values():row['median_ms']={m:statistics.median(v) for m,v in row['samples'].items()}
        out.write_text(json.dumps(dict(cold_build_ms=cold,hand_build_ms=build,exact=True,workloads=rows,cold_note='old uses separate Python process; new in-process; cold numbers not paired-equivalent'),indent=2)+'\n')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--old',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();run(a.old.resolve(),a.output)
