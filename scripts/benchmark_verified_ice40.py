#!/usr/bin/env python3
"""Technology-specific mapping comparisons with source-level qualification."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import verify_reset,sat_reset
from glyph.verified_rtl_ice40 import synth_ice40,sat_ice40

def main():
 p=argparse.ArgumentParser();p.add_argument('--yosys',required=True);p.add_argument('--cells',type=Path,required=True)
 p.add_argument('--source',type=Path,required=True);p.add_argument('--candidate',type=Path,required=True)
 p.add_argument('--comparison',type=Path,required=True);p.add_argument('--fabric',type=Path);p.add_argument('--out-dir',type=Path,required=True);a=p.parse_args()
 m=parse_compilation_model(a.source.read_text());d=a.candidate
 cert=json.loads((d/'certificate.json').read_text());rtl=(d/'impl.sv').read_text();ref=(d/'ref.sv').read_text()
 verify_reset(m,cert,rtl,ref);mode=cert['initial_data']
 base=a.comparison
 variants={'generic_winner':(rtl,ref),'hand':((base/'hand.sv').read_text(),ref),'best_full':((base/'best-full.sv').read_text(),(base/'best-full-ref.sv').read_text())}
 results={};a.out_dir.mkdir(parents=True,exist_ok=False)
 for n,(r,f) in variants.items():
  proof=sat_reset(a.yosys,r,f,mode)
  net,z=synth_ice40(a.yosys,a.cells,r,f,mode);z['rtl_proof']=proof;results[n]=z
  (a.out_dir/(n+'-netlist.v')).write_text(net)
  print(n,z['lut4'],z['flip_flops'],z['carry'],file=sys.stderr,flush=True)
 if a.fabric:
  d=a.fabric;c=json.loads((d/'certificate.json').read_text());r=(d/'impl.sv').read_text();f=(d/'ref.sv').read_text();net=(d/'netlist.v').read_text()
  verify_reset(m,c,r,f);out=json.loads((d/'result.json').read_text())['winner'].copy()
  out['rtl_proof']=sat_reset(a.yosys,r,f,c['initial_data'])
  out['netlist_proof']=sat_ice40(a.yosys,a.cells,net,f,c['initial_data'])
  # Recount actual validated instances, not receipt-only stats.
  types=out['netlist_proof']['checked_mapped_cell_types']
  assert out['lut4']==types.get('SB_LUT4',0) and out['flip_flops']==sum(v for n,v in types.items() if n.startswith('SB_DFF'))
  results['fabric_winner']=out
  print('fabric_winner',out['lut4'],out['flip_flops'],out['carry'],file=sys.stderr,flush=True)
 result={'variants':results,'scope':'iCE40 functional mapped LUT4, synchronous FF, carry; no placement/timing/bitstream'}
 (a.out_dir/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
