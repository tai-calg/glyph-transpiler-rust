#!/usr/bin/env python3
"""Reachability-aware optional register compression for real virtual FIFO.
Every encoding has exact finite synchronizing-input, closure and decoder
witnesses. Explore synthesized cell counts, then prove and qualify the
selected candidate's actual RTL AND netlist. Other synthesis stats are
explicitly not netlist SAT claims.
"""
import argparse,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_compact import prepare_compact,verify_compact,sat_compact,synth_compact
def main():
 p=argparse.ArgumentParser();p.add_argument('--yosys',required=True);p.add_argument('--abc',required=True);p.add_argument('--out-dir',type=Path);p.add_argument('--strategy',default='shared-support');p.add_argument('--transition',choices=('project','minimized'),default='project');a=p.parse_args()
 source=ROOT/'examples/verified_fifo.glyph';cfg=json.loads((ROOT/'examples/verified_fifo_scenarios.json').read_text())
 m=parse_compilation_model(source.read_text());t=time.perf_counter();opts=prepare_compact(m,'step',cfg['components'],a.strategy,a.transition);prep=(time.perf_counter()-t)*1000
 rows=[];artifacts=[]
 for bits,rtl,ref,cert in opts:
  net,r=synth_compact(a.yosys,a.abc,rtl,ref,verify=False);stats=r['stats']
  row={'bits':bits,'decoder_cost_proxy':cert['decoder_cost_proxy'],'transition_cost_proxy':cert['transition_cost_proxy'],'cells':stats['num_cells'],'cells_by_type':stats['num_cells_by_type'],'depth_proxy':r['logic_depth_proxy'],'synthesis_ms':r['synthesis_ms'],'netlist_sat_not_run':True}
  rows.append(row);artifacts.append((rtl,ref,cert,net));print(bits,row['cells'],row['depth_proxy'],file=sys.stderr,flush=True)
 idx=min(range(len(rows)),key=lambda i:(rows[i]['cells'],rows[i]['depth_proxy'] or 10**9,rows[i]['bits']))
 rtl,ref,cert,net=artifacts[idx];verify_compact(m,cert,rtl,ref)
 r=sat_compact(a.yosys,rtl,ref);n=sat_compact(a.yosys,net,ref);rows[idx]['netlist_sat_not_run']=False;rows[idx]['netlist_equivalent_qualified']=n['proved']
 result={'qualified':True,'transition_strategy':a.transition,'controller_original_bits':cert['root_original_width'],'controller_compact_bits':cert['root_compact_width'],'reachable_controller_states':len(cert['reachable_states']),
         'total_register_bits':cert['total_register_bits'],'synchronizing_inputs':len(cert['synchronizing_inputs']),'preparation_ms':prep,'candidates':rows,'winner':rows[idx],
         'rtl_proof':r,'netlist_proof':n,'domain':cert['domain'],'warning':'qualified valid-load domain only; generic cells/depth not technology area/timing'}
 if a.out_dir:
  a.out_dir.mkdir(parents=True,exist_ok=False)
  for name,v in [('impl.sv',rtl),('ref.sv',ref),('netlist.v',net)]: (a.out_dir/name).write_text(v)
  for name,v in [('certificate.json',cert),('result.json',result)]: (a.out_dir/name).write_text(json.dumps(v,indent=2)+'\n')
 print(json.dumps(result,indent=2))
if __name__=='__main__':main()
