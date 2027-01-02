import importlib.util,time,statistics,sys,json
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components
from glyph.verified_rtl_compact import pack,decoder_expr
import glyph.verified_rtl_datapath as D
spec=importlib.util.spec_from_file_location('glyph.old_compact','../../restore-verify-v26/repo/glyph/verified_rtl_compact.py');old=importlib.util.module_from_spec(spec);sys.modules[spec.name]=old;spec.loader.exec_module(old)
res={}
for name in ['verified_serial_receiver','verified_fifo','verified_large_row_store']:
 m=parse_compilation_model(Path(f'examples/{name}.glyph').read_text());s=json.loads(Path(f'examples/{name}_scenarios.json').read_text())['components']; _,dom,_,_,c=_components(m,'step',s,'structural'); bits=dom.subsets[0];enc={r:pack(tuple(r[i] for i in bits)) for r in dom.reachable};w=len(bits)
 def measure(fn):
  D.decoder_expr=fn;ts=[];v=None
  for _ in range(3):t=time.perf_counter();v=D.specialize_data(c,dom,enc,w);ts.append((time.perf_counter()-t)*1e3)
  return v,statistics.median(ts)
 a,ta=measure(old.decoder_expr);b,tb=measure(decoder_expr);assert a==b;res[name]={'old_ms':ta,'new_ms':tb,'same_rtl_witness':True,'width':w+len(dom.input_fields)}; print(name,res[name],flush=True)
Path('../../glyph-v28-selector-real.json').write_text(json.dumps(res,indent=2)+'\n')
