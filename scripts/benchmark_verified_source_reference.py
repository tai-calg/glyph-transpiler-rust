"""A/B exact raw-AST memoized ordinary diagnostics vs the unmodified interpreter."""
import hashlib,json,statistics,sys,time,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite
from benchmark_verified_shared_clock import source,query_spec
from benchmark_verified_joint_queries import source as independent,query_spec as independent_queries
def main():
    result={'cpu_affinity':sorted(os.sched_getaffinity(0)),'workloads':{}}
    for name,src,qs in [('shared_clock',source(),query_spec()),('independent_clock',independent(),independent_queries())]:
        model=CompilationPipeline().compile_text(src).model;raw={'full':[],'memo':[]};reference=None
        for i in range(5):
            for mode in ('full','memo') if i%2==0 else ('memo','full'):
                t=time.perf_counter();p=prepare_finite(model,'step',qs,memo_reference=mode=='memo');raw[mode].append((time.perf_counter()-t)*1000)
                b=json.dumps(p.certificate(),sort_keys=True,separators=(',',':')).encode()
                if reference is None:reference=b
                elif reference!=b:raise AssertionError('certificate mismatch')
        result['workloads'][name]={'median_ms':{k:statistics.median(v) for k,v in raw.items()},'raw_ms':raw,'certificate_sha256':hashlib.sha256(reference).hexdigest()}
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
