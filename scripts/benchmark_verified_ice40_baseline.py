#!/usr/bin/env python3
"""Search actual same-interface iCE40 full-state source renderer baselines."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import prepare_reset_baseline,sat_reset
from glyph.verified_rtl_ice40 import synth_ice40,sat_ice40
from glyph.verified_rtl import prepare_rtl
from glyph.verified_rtl_opt import orders
def main():
 p=argparse.ArgumentParser();p.add_argument('--yosys',required=True);p.add_argument('--cells',type=Path,required=True)
 p.add_argument('--source',type=Path,required=True);p.add_argument('--contracts',type=Path,required=True)
 p.add_argument('--initial-data',choices=('equal-data','arbitrary'),required=True);p.add_argument('--out-dir',type=Path,required=True);a=p.parse_args()
 m=parse_compilation_model(a.source.read_text());spec=json.loads(a.contracts.read_text())['components']
 _,_,c=prepare_rtl(m,'step');rows=[];art=[]
 for strategy in ('structural',*orders(c)):
  rtl,ref=prepare_reset_baseline(m,'step',spec,strategy,a.initial_data)
  net,z=synth_ice40(a.yosys,a.cells,rtl,ref,a.initial_data,verify=False)
  z.update(strategy=strategy);rows.append(z);art.append((rtl,ref,net))
  print(strategy,z['lut4'],z['flip_flops'],z['carry'],file=sys.stderr,flush=True)
 idx=min(range(len(rows)),key=lambda j:(rows[j]['lut4'],rows[j]['flip_flops'],rows[j]['carry']))
 rtl,ref,net=art[idx];rows[idx]['rtl_proof']=sat_reset(a.yosys,rtl,ref,a.initial_data)
 rows[idx]['netlist_proof']=sat_ice40(a.yosys,a.cells,net,ref,a.initial_data)
 result={'candidates':rows,'winner':rows[idx],'scope':'functional iCE40 mapping, same full-state reset interface; winner qualified'}
 a.out_dir.mkdir(parents=True,exist_ok=False)
 for name,v in [('impl.sv',rtl),('ref.sv',ref),('netlist.v',net)]: (a.out_dir/name).write_text(v)
 (a.out_dir/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
