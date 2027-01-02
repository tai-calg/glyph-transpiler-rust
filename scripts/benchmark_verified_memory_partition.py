"""Measure memory lowering with and without discarded per-bit selector trees."""
from pathlib import Path
import json,time,statistics,argparse
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components,render_reset,verify_reset

def main():
 p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--repeat',type=int,default=3);a=p.parse_args();res={}
 for n,strategy in [('verified_fifo','memory-array'),('verified_large_row_store','memory-array'),('verified_multi_bank','memory-banks')]:
  root=Path('examples');m=parse_compilation_model((root/f'{n}.glyph').read_text());sp=json.loads((root/f'{n}_scenarios.json').read_text())['components'];g,d,b,r,c0=_components(m,'step',sp,'structural');results=[];times=[]
  for legacy in (True,False):
   ms=[]
   for _ in range(a.repeat):
    t=time.perf_counter();rtl,ref,c=render_reset(b,r,c0,d,d.subsets[0],transition='request-mux',datapath=strategy,legacy_memory_tree=legacy);ms.append((time.perf_counter()-t)*1000)
   c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural');assert verify_reset(m,c,rtl,ref)==c;results.append((rtl,ref,c));times.append(ms)
  old,new=results;assert old[:2]==new[:2] and old[2]['memory_witness']==new[2]['memory_witness'];assert new[2]['datapath_witness']['outputs']==[{k:v for k,v in o.items() if k!='tree'} for o in old[2]['datapath_witness']['outputs']]
  res[n]={'old_ms':times[0],'new_ms':times[1],'old_median_ms':statistics.median(times[0]),'new_median_ms':statistics.median(times[1]),'old_certificate_bytes':len(json.dumps(old[2])),'new_certificate_bytes':len(json.dumps(new[2])),'rtl_and_memory_witness_identical':True};print(n,res[n],flush=True)
 a.out.write_text(json.dumps(res,indent=2)+'\n')
if __name__=='__main__':main()
