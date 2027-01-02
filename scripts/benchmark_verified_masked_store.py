"""Source, split-bank and shared-address masked-array comparisons."""
import argparse,json,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components,render_reset,verify_reset,sat_reset,synth_reset,prepare_reset_baseline
from glyph.verified_rtl_observed import synth_projected
from glyph.verified_rtl_observed_cli import manifest

def main():
 p=argparse.ArgumentParser();p.add_argument('--yosys',required=True);p.add_argument('--abc',required=True);p.add_argument('--cells',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args();root=Path(__file__).resolve().parents[1]/'examples';p=root/'verified_masked_store.glyph';m=parse_compilation_model(p.read_text());s=json.loads((root/'verified_masked_store_scenarios.json').read_text())['components'];o=json.loads((root/'verified_masked_store_observation.json').read_text());g,d,b,r,c0=_components(m,'step',s,'structural');a.out.mkdir();result={}
 for label in ['source','memory-banks','memory-masked']:
  t=time.perf_counter()
  if label=='source':rtl,ref=prepare_reset_baseline(m,'step',s,'structural','equal-data');c=None
  else:
   rtl,ref,c=render_reset(b,r,c0,d,d.subsets[0],transition='request-mux',datapath=label);c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural');verify_reset(m,c,rtl,ref)
  print(label,'prepare',time.perf_counter()-t,flush=True);p0=sat_reset(a.yosys,rtl,ref,'equal-data');net,p1=synth_reset(a.yosys,a.abc,rtl,ref,'equal-data');result[label]={'rtl_proof':p0,**p1};print(label,p1['logic_cells'],p1['logic_depth_proxy'],flush=True)
  if c:
   ir,nn,rf,rp=synth_projected(a.yosys,a.abc,a.cells,c,rtl,ref,o,'ice40');result[label+'-ice40']=rp;print(label,'ice40',rp['lut4'],rp['flip_flops'],flush=True);q=a.out/label;q.mkdir();stamp=manifest(c,rtl,ref,o,ir,rf,nn,'ice40',a.cells)
   for n,z in [('full.sv',rtl),('full-ref.sv',ref),('impl.sv',ir),('ref.sv',rf),('netlist.v',nn)]: (q/n).write_text(z)
   for n,z in [('source-certificate.json',c),('certificate.json',stamp),('observation.json',o),('result.json',rp)]: (q/n).write_text(json.dumps(z,indent=2)+'\n')
 (a.out/'result.json').write_text(json.dumps(result,indent=2)+'\n')
if __name__=='__main__':main()
