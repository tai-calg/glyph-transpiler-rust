import sys,importlib.util,json,time,statistics
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components
from glyph.verified_rtl_datapath import specialize_data,residual_partitions
from glyph.verified_rtl_compact import pack
from collections import defaultdict
spec=importlib.util.spec_from_file_location('glyph.old_datapath','../restore-verify-v26/repo/glyph/verified_rtl_datapath.py'); old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
result={}
for name in ['verified_serial_receiver','verified_fifo','verified_large_row_store']:
 m=parse_compilation_model(Path(f'examples/{name}.glyph').read_text()); s=json.loads(Path(f'examples/{name}_scenarios.json').read_text())['components']; _,dom,_,_,c=_components(m,'step',s,'structural'); bits=dom.subsets[0]; enc={r:pack(tuple(r[i] for i in bits)) for r in dom.reachable};w=len(bits)
 sw=c['state_width'];pos=tuple(c['state_leaves'].index((dom.root,f)) for f in dom.fields);ip=tuple(c['input_leaves'].index((dom.input_field,f)) for f in dom.input_fields);msk=sum(1<<p for p in pos)+sum(1<<(sw+p) for p in ip)
 def raw(s,u):return sum(int(x)<<p for x,p in zip(s,pos))+sum(int(x)<<(sw+p) for x,p in zip(u,ip))
 rows={enc[s]|(pack(u)<<w):raw(s,u) for s,u,_ in dom.transitions}
 for u,_ in dom.sync_inputs:
  for code in set(range(1<<w))-set(enc.values()):rows[code|(pack(u)<<w)]=raw(dom.reachable[0],u)
 polys=[c['source_anf'][j] for j in range(sw) if j not in pos]
 def reference():
  all=[]
  for source in polys:
   factors=[(m&msk,m&~msk) for m in source];groups=defaultdict(set)
   for key,ctrl in rows.items():
    residual=set()
    for a,b in factors:
     if ctrl&a==a:residual.symmetric_difference_update({b})
    groups[tuple(sorted(residual))].add(key)
   all.append({k:frozenset(v) for k,v in groups.items()})
  return all
 def measure(fn,n):
  times=[];v=None
  for i in range(n):t=time.perf_counter();v=fn();times.append((time.perf_counter()-t)*1e3)
  return v,statistics.median(times)
 a,ta=measure(reference,5);b,tb=measure(lambda:list(residual_partitions(polys,rows,msk)),5);assert a==b
 oldv,told=measure(lambda:old.specialize_data(c,dom,enc,w),2);newv,tnew=measure(lambda:specialize_data(c,dom,enc,w),2);assert oldv==newv
 result[name]={'rows':len(rows),'outputs':len(polys),'old_partition_ms':ta,'new_partition_ms':tb,'old_whole_ms':told,'new_whole_ms':tnew,'byte_identical':True};print(name,result[name],flush=True)
Path('../glyph-v27-residual-result.json').write_text(json.dumps(result,indent=2)+'\n')
