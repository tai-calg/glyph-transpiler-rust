"""Measure one exact multi-bank design against same port generic baseline."""
from pathlib import Path
import json,sys,time,argparse
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components,render_reset,verify_reset,sat_reset,synth_reset,prepare_reset_baseline
from glyph.verified_rtl_observed import synth_projected
from glyph.verified_rtl_observed_cli import manifest

def main():
 p=argparse.ArgumentParser();p.add_argument('--yosys',required=True);p.add_argument('--abc',required=True);p.add_argument('--cells',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
 root=Path(__file__).resolve().parents[1];src=root/'examples/verified_multi_bank.glyph';m=parse_compilation_model(src.read_text());spec=json.loads(src.with_name(src.stem+'_scenarios.json').read_text())['components'];obs=json.loads(src.with_name(src.stem+'_observation.json').read_text())
 a.out.mkdir(parents=True,exist_ok=False);res={};t=time.perf_counter()
 g,dom,base,ref,b=_components(m,'step',spec,'structural');r,f,c=render_reset(base,ref,b,dom,dom.subsets[0],transition='request-mux',datapath='memory-banks');c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural');verify_reset(m,c,r,f)
 res['prepare_ms']=(time.perf_counter()-t)*1000;res['banks']=[(i['depth'],i['width'],len(i['read_ports'])) for i in c['memory_witness']['banks']];print(res,flush=True)
 for label,rtl,rf in [('full_source',*prepare_reset_baseline(m,'step',spec,'structural','equal-data')),('compact_source',*render_reset(base,ref,b,dom,dom.subsets[0],transition='request-mux',datapath='source')[:2]),('memory_banks',r,f)]:
  p0=sat_reset(a.yosys,rtl,rf,'equal-data');net,s=synth_reset(a.yosys,a.abc,rtl,rf,'equal-data');res[label]={'rtl_proof':p0,**s};print(label,s['logic_cells'],s['logic_depth_proxy'],flush=True)
  (a.out/(label+'.sv')).write_text(rtl);(a.out/(label+'-ref.sv')).write_text(rf);(a.out/(label+'-netlist.v')).write_text(net)
 for fabric in ['generic','ice40']:
  rtl,net,rf,s=synth_projected(a.yosys,a.abc,a.cells,c,r,f,obs,fabric);res[fabric]=s;print(fabric,s['logic_cells'],s.get('lut4'),s.get('flip_flops'),flush=True)
  d=a.out/fabric;d.mkdir();stamp=manifest(c,r,f,obs,rtl,rf,net,fabric,a.cells)
  for n,z in [('full.sv',r),('full-ref.sv',f),('impl.sv',rtl),('ref.sv',rf),('netlist.v',net)]: (d/n).write_text(z)
  for n,z in [('source-certificate.json',c),('certificate.json',stamp),('observation.json',obs),('result.json',s)]: (d/n).write_text(json.dumps(z,indent=2)+'\n')
 (a.out/'result.json').write_text(json.dumps(res,indent=2)+'\n')
if __name__=='__main__':main()
