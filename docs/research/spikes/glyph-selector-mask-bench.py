import importlib.util,random,time,statistics,sys,json
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from glyph.verified_rtl_compact import cube_cover,_cube_truth
spec=importlib.util.spec_from_file_location('glyph.old_compact','../../restore-verify-v26/repo/glyph/verified_rtl_compact.py');old=importlib.util.module_from_spec(spec);sys.modules[spec.name]=old;spec.loader.exec_module(old)
rng=random.Random(391);out={}
for w in range(1,9):
 cases=[]
 for _ in range(20):
  on=set();off=set()
  for x in range(1<<w):
   v=rng.randrange(3)
   if v==1:on.add(x)
   elif v==2:off.add(x)
  cases.append((on,off))
 t=time.perf_counter();a=[old.cube_cover(on,off,w) for on,off in cases];ms1=(time.perf_counter()-t)*1000
 t=time.perf_counter();b=[cube_cover(on,off,w) for on,off in cases];ms2=(time.perf_counter()-t)*1000
 assert a==b,(w,a,b)
 out[w]={'old_ms':ms1,'new_ms':ms2,'exact':20};print(w,out[w],flush=True)
Path('../../glyph-v28-selector-bench.json').write_text(json.dumps(out,indent=2)+'\n')
