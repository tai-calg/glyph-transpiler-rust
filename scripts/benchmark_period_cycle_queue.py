"""Pair old/new generic period runs, exact queue final & every timestamp."""
import argparse,ctypes as C,json,os,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
class Event(C.Structure):_fields_=[('tick',C.c_uint32),('state',C.c_uint64)]
def run(old,out):
 src=Path(__file__).resolve().parents[1]/'examples/verified_debounce_queue_composite.glyph'
 with tempfile.TemporaryDirectory() as tmp:
  root=Path(tmp);fns=[];cold={};libs=[]
  for name in ('old','new'):
   d=root/name;a=[str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--auto-stream','--output',str(d)];t=time.perf_counter()
   if name=='old':subprocess.run([sys.executable,'-m','glyph.verified_bit_trace_composed_cli',*a],cwd=old,env={**os.environ,'PYTHONPATH':str(old)},check=True)
   else:assert main(a)==0
   cold[name]=(time.perf_counter()-t)*1000;lib=C.CDLL(str(d/'trace.so'));libs.append(lib);fn=lib.glyph_wide_trace_periodic;fn.argtypes=[C.c_uint64,C.POINTER(C.c_uint8),C.c_size_t,C.c_uint32,C.c_uint32,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)];fns.append(fn)
  rows={}
  for name,pat,reps,tail,event_count,final in [('no_event',[1,0,4],33333333,1,0,33),('eventful',[9]*40+[1]*40,100000,0,200000,19)]:
   arr=(C.c_uint8*len(pat))(*pat);ev=(Event*event_count)();end=C.c_uint64();n=C.c_size_t();times={'old':[],'new':[]}
   for j in range(5):
    for k in (j%2,1-j%2):
     t=time.perf_counter();rc=fns[k](0,arr,len(arr),reps,tail,ev,event_count,C.byref(end),C.byref(n));elapsed=(time.perf_counter()-t)*1000
     assert rc==0 and (end.value,n.value)==(final,event_count)
     for i,z in enumerate(ev):assert (z.tick,z.state)==((i//2)*80+(71 if i%2 else 31),64 if i%2 else 65)
     times[('old','new')[k]].append(elapsed)
   rows[name]=dict(ticks=len(pat)*reps+tail,events=event_count,ms=times,median_ms={k:statistics.median(v) for k,v in times.items()})
   print(name,rows[name]['median_ms'],flush=True)
  out.write_text(json.dumps(dict(cold_build_ms=cold,exact=True,workloads=rows,scope='old/new prepared generic periodic C ABI; not C++ comparison; Python call timing includes ctypes overhead'),indent=2)+'\n')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--old',required=True,type=Path);p.add_argument('--output',required=True,type=Path);a=p.parse_args();run(a.old.resolve(),a.output)
