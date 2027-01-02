"""Build or independently verify the opt-in native region source compiler.

The native proof is intentionally a strict subset, independent from Python
source proof. Verification reconstructs exact partition and action words from
original source with the existing full compiler. It is not machine-code proof.
"""
import argparse,hashlib,json,os,shutil,struct,subprocess,sys,tempfile,time
from pathlib import Path
from .verified_aot_wire import REGION_HEADER,REGION_MAGIC,REGION_MAX_WORDS,bounded
from .verified_cli_json import strict_json

def build(output):
    cc=shutil.which('g++')
    if not cc: raise ValueError('g++ required')
    if output.exists():raise ValueError('output exists')
    src=Path(__file__).with_name('resources')/'glyph_native_region_frontend.cpp'
    t=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=output.parent) as d:
        f=Path(d)/'compiler'
        subprocess.run([cc,'-std=c++20','-O3','-Wno-deprecated-declarations',str(src),'-o',str(f),'-lcrypto'],check=True,capture_output=True,timeout=180)
        os.link(f,output)
    return dict(format='glyph.native-region-compiler.v1',sha256=hashlib.sha256(output.read_bytes()).hexdigest(),build_ms=(time.perf_counter()-t)*1000)

def _native_identity(raw,function,queries,plan):
    """Validate a native plan identity, without claiming source equivalence."""
    if len(plan)<REGION_HEADER.size:raise ValueError('plan header')
    magic,fp,source,original,n=REGION_HEADER.unpack_from(plan)
    src=hashlib.sha256(raw.encode()).digest()
    if magic!=REGION_MAGIC or source!=src or original!=src or n>REGION_MAX_WORDS or len(plan)!=REGION_HEADER.size+8*n:raise ValueError('plan/source identity')
    words=plan[REGION_HEADER.size:]
    q=json.dumps(queries,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
    fn=function.encode()
    key=b'glyph.native-standalone-region.v1'+src+struct.pack('<Q',len(fn))+fn+struct.pack('<Q',len(q))+q+struct.pack('<Q',n)+words
    if hashlib.sha256(key).digest()!=fp:raise ValueError('native source/proof fingerprint')
    return src,n,words

def _check_native_words(words,reference):
    if reference[REGION_HEADER.size:]!=words:raise ValueError('independent source proof words differ')

def verify(raw,function,queries,plan):
    from .verified_region_plan_cli import compile_plan
    t=time.perf_counter()
    src,n,words=_native_identity(raw,function,queries,plan)
    p,reference,_=compile_plan(raw,function,queries)
    _check_native_words(words,reference)
    return p,dict(format='glyph.native-region-independent-verification.v1',verified=True,source_sha256=src.hex(),plan_sha256=hashlib.sha256(plan).hexdigest(),reference_plan_sha256=hashlib.sha256(reference).hexdigest(),words=n,reference_cases=p.reference_cases,scope='all region cuts, feasibility/order relations, action bounds, all actions and observation terms; not machine-code equivalence',independent_ms=(time.perf_counter()-t)*1000)

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);sub=a.add_subparsers(dest='cmd',required=True)
    b=sub.add_parser('build');b.add_argument('--output',type=Path,required=True)
    v=sub.add_parser('verify');v.add_argument('--source',type=Path,required=True);v.add_argument('--function',required=True);v.add_argument('--queries',type=Path,required=True);v.add_argument('--plan',type=Path,required=True)
    x=a.parse_args(argv)
    try:
        if x.cmd=='build':print(json.dumps(build(x.output)));return 0
        raw=bounded(x.source,512*1024).decode('ascii');qs=strict_json(bounded(x.queries,64*1024).decode('ascii'));plan=bounded(x.plan,REGION_HEADER.size+REGION_MAX_WORDS*8);_,result=verify(raw,x.function,qs,plan);print(json.dumps(result));return 0
    except (ValueError,OSError,RuntimeError,subprocess.SubprocessError) as e:
        print(f'glyph-native-region: {e}',file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
