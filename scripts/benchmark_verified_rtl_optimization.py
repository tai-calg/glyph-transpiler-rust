#!/usr/bin/env python3
"""Reproducible proof-gated RTL candidate search and generic gate statistics.
No target timing/physical design claims. All synthesis candidates are
independently SAT-checked after synthesis. Winner's emitted RTL is also
SAT-checked separately.
"""
import argparse,json,re,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl import sat_verify,synthesize_rtl
from glyph.verified_rtl_opt import candidates
from benchmark_verified_fifo import SV

def main():
 p=argparse.ArgumentParser();p.add_argument('--yosys',required=True);p.add_argument('--abc',required=True)
 p.add_argument('--source',type=Path,default=ROOT/'examples/verified_fifo.glyph');p.add_argument('--function',default='step')
 p.add_argument('--out-dir',type=Path);a=p.parse_args()
 y=str(Path(a.yosys).resolve());abc=str(Path(a.abc).resolve());model=parse_compilation_model(a.source.read_text(),str(a.source))
 t=time.perf_counter();plans,reject=candidates(model,a.function);prepare_ms=(time.perf_counter()-t)*1000
 rows={};artifacts={}
 for label,(rtl,ref,cert) in plans.items():
  t=time.perf_counter();net,report=synthesize_rtl(y,rtl,ref,abc=abc);wall=(time.perf_counter()-t)*1000
  stat=report['stats']['design'];rows[label]={'equivalent_netlist':report['netlist_proof']['equivalent'],'num_cells':stat['num_cells'],'cells_by_type':stat['num_cells_by_type'],
    'generic_logic_depth_proxy':report['logic_depth_proxy'],'decision_nodes':len(cert.get('decision_nodes',())),'decision_depth':cert.get('decision_depth'),
    'rtl_bytes':len(rtl.encode()),'synthesis_ms':report['synthesis_ms'],'netlist_sat_ms':report['netlist_proof']['elapsed_ms'],'total_candidate_ms':wall,'netlist_sha256':report['netlist_sha256']}
  artifacts[label]=(rtl,ref,cert,net,report)
  print(label,rows[label]['num_cells'],rows[label]['generic_logic_depth_proxy'],file=sys.stderr,flush=True)
 winner=min(rows,key=lambda k:(rows[k]['num_cells'],rows[k]['generic_logic_depth_proxy'] or 10**9,k))
 rtl,ref,cert,net,report=artifacts[winner];proof=sat_verify(y,rtl,ref)
 # Independent hand-coded RTL uses different valid occupancy encoding,
 # so compare only generic gate stats, not claim all-state equivalence.
 with tempfile.TemporaryDirectory() as d:
  q=Path(d);(q/'hand.sv').write_text(SV)
  if not re.fullmatch(r'[A-Za-z0-9_./+\-]+',abc):raise ValueError('ABC path')
  t=time.perf_counter();subprocess.run([y,'-Q','-T','-p',f'read_verilog -sv hand.sv; synth -top Fifo -flatten -noabc; abc -exe {abc} -g simple; clean; tee -o stat.json stat -json; ltp -noff'],cwd=d,capture_output=True,text=True,check=True,timeout=120)
  hand=json.loads((q/'stat.json').read_text())['design'];hand_ms=(time.perf_counter()-t)*1000
 result={'source':a.source.name,'function':a.function,'proof_build_ms':prepare_ms,'candidates':rows,'reject':reject,'winner':winner,
         'winner_rtl_sat_ms':proof['elapsed_ms'],'winner_rtl_sat':proof['equivalent'],'hand_fifo_cells':hand['num_cells'],'hand_fifo_cells_by_type':hand['num_cells_by_type'],'hand_synth_ms':hand_ms,
         'caveat':'generic simple-gate counts/depth proxies; different hand FIFO state encoding and load interface; not silicon area or timing'}
 if a.out_dir is not None:
  a.out_dir.mkdir(parents=True,exist_ok=False)
  for f,v in [('impl.sv',rtl),('ref.sv',ref),('netlist.v',net)]: (a.out_dir/f).write_text(v)
  for f,v in [('certificate.json',cert),('sat.json',proof),('netlist-report.json',report),('summary.json',result)]: (a.out_dir/f).write_text(json.dumps(v,indent=2)+'\n')
 print(json.dumps(result,indent=2))
if __name__=='__main__':main()
