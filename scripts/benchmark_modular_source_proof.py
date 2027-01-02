"""Paired version-specific source plan build/verify, exact byte hashes."""
import contextlib,io,json,statistics,tempfile,time,hashlib
from pathlib import Path
from glyph.verified_resident_trace_cli import main
def run():
 root=Path(__file__).resolve().parents[1];src=root/'examples/verified_wide_variable_pulse32.glyph';result={}
 with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
  d=Path(tmp);args=[str(src),'--function','step','--pulse','pulse','--project-field','word.p0.q0']
  for mode in ('prepare','verify'):
   ms=[];sha=[]
   for i in range(11):
    out=d/str(i);t=time.perf_counter_ns();assert main(args+['--output',str(out)]+(['--verify'] if mode=='verify' else []))==0;ms.append((time.perf_counter_ns()-t)/1e6)
    sha.append(hashlib.sha256((out/'plan.bin').read_bytes()).hexdigest())
   assert len(set(sha))==1;result[mode]={'samples_ms':ms,'median_ms':statistics.median(ms),'plan_sha256':sha[0]}
 print(json.dumps(result,indent=2))
if __name__=='__main__':run()
