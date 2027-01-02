#!/usr/bin/env python3
"""Versioned row BRAM and LUT-only same observed interface comparison."""
import argparse,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components,render_reset,verify_reset,sat_reset
from glyph.verified_rtl_observed import synth_projected
from glyph.verified_rtl_bram import synth_bram
from glyph.verified_rtl_observed_cli import manifest

def main():
 p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--contracts',type=Path,required=True);p.add_argument('--observe',type=Path,required=True)
 p.add_argument('--yosys',required=True);p.add_argument('--cells',type=Path,required=True);p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--layout',choices=('versioned-row','versioned-packed'),default='versioned-row')
 a=p.parse_args();m=parse_compilation_model(a.source.read_text());s=json.loads(a.contracts.read_text())['components'];obs=json.loads(a.observe.read_text())
 t=time.perf_counter();g,dom,base,ref,b=_components(m,'step',s,'structural')
 chosen=tuple(range(len(dom.fields)-1))
 if chosen not in dom.subsets:raise ValueError('source fixture expected minimal low-bit projection')
 rtl,ref,c=render_reset(base,ref,b,dom,chosen,transition='request-mux',datapath='memory-array')
 c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural')
 verify_reset(m,c,rtl,ref)
 prep=(time.perf_counter()-t)*1000
 print('source candidate',c['memory_witness']['depth'],c['memory_witness']['width'],'prepare ms',prep,file=sys.stderr,flush=True)
 proof=sat_reset(a.yosys,rtl,ref,'equal-data')
 a.out_dir.mkdir(parents=True,exist_ok=False);reports={}
 for tech in ('ice40-bram-'+a.layout,'ice40'):
  if tech!='ice40':source,net,rf,r=synth_bram(a.yosys,a.cells,c,rtl,ref,obs,layout=a.layout)
  else:source,net,rf,r=synth_projected(a.yosys,None,a.cells,c,rtl,ref,obs,tech)
  q=a.out_dir/tech;q.mkdir()
  for n,v in [('full.sv',rtl),('full-ref.sv',ref),('impl.sv',source),('ref.sv',rf),('netlist.v',net)]: (q/n).write_text(v)
  stamp=manifest(c,rtl,ref,obs,source,rf,net,tech,a.cells)
  for n,v in [('source-certificate.json',c),('certificate.json',stamp),('observation.json',obs),('result.json',r)]:
   (q/n).write_text(json.dumps(v,indent=2)+'\n')
  reports[tech]=r
  print(tech,r['lut4'],r['flip_flops'],r['carry'],r.get('bram',0),
        'physical-row-free',r['netlist_proof'].get('physical_row_collision_free'),file=sys.stderr,flush=True)
 result={'source_prepare_ms':prep,'source_full_rtl_proof':proof,'variants':reports,
         'scope':'same observed interface, actual functional technology cell model; no placement/routing/clock or silicon claim'}
 (a.out_dir/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
