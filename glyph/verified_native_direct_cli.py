"""Experimental generic linked native source-to-result compiler (no emitted executable).
Build both resident kernels in isolated C++ namespaces; retain C ABI symbols.
Only pure standalone region and finite/GF(2) contracts. No source cache,
no runtime plugin loading or machine-code proof claim.
"""
import argparse,hashlib,json,os,shutil,subprocess,sys,tempfile,time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from .verified_crypto_link import crypto_link_flags
_OBJECTS=('glyph_multi_resident_v1','glyph_multi_resident_shared_v1','glyph_region_resident_v1','glyph_native_direct')

def compile_objects(cc, root, directory, flags, jobs):
    if type(jobs) is not int or not 1<=jobs<=len(_OBJECTS):raise ValueError('compile jobs must be 1..4')
    def one(name):
        obj=directory/(name+'.o')
        subprocess.run([cc,'-std=c++20','-O3','-Wno-deprecated-declarations','-DGLYPH_NATIVE_LINK_ISOLATE',*flags,'-c',str(root/(name+'.cpp')),'-o',str(obj)],check=True,capture_output=True,timeout=180)
        return obj
    if jobs==1:return [one(name) for name in _OBJECTS]
    # Independent translation units; keep the exact original link order.
    # map propagates a compiler failure; the context joins running workers
    # before the temporary directory is removed. Never publish partial output.
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(one,_OBJECTS))

def build(output, *, shared=False, jobs=1):
    if type(jobs) is not int or not 1<=jobs<=len(_OBJECTS):raise ValueError('compile jobs must be 1..4')
    cc=shutil.which('g++')
    if not cc:raise ValueError('g++ required')
    if output.exists():raise ValueError('output exists')
    root=Path(__file__).with_name('resources');t=time.perf_counter()
    flags=['-fPIC','-fvisibility=hidden','-DGLYPH_NATIVE_DIRECT_LIBRARY_ONLY'] if shared else []
    with tempfile.TemporaryDirectory(dir=output.parent) as d:
        d=Path(d)
        crypto,linkage=crypto_link_flags(cc,d,shared=shared)
        objects=compile_objects(cc,root,d,flags,jobs)
        f=d/'compiler'
        subprocess.run([cc,*(['-shared','-Wl,--no-undefined','-Wl,-Bsymbolic-functions','-Wl,--version-script='+str(root/'glyph_native_direct_exports.map')] if shared else []),*map(str,objects),'-o',str(f),*crypto],check=True,capture_output=True,timeout=180);os.link(f,output)
    return dict(format='glyph.native-direct-library.v1' if shared else 'glyph.native-direct-compiler.v1',crypto=linkage,sha256=hashlib.sha256(output.read_bytes()).hexdigest(),build_ms=(time.perf_counter()-t)*1000)
def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--output',type=Path,required=True);a.add_argument('--shared',action='store_true',help='build the in-process C ABI library');a.add_argument('--jobs',type=int,choices=range(1,5),default=1,help='independent native compiler jobs (default: 1)');x=a.parse_args(argv)
    try:print(json.dumps(build(x.output,shared=x.shared,jobs=x.jobs)));return 0
    except (ValueError,OSError,subprocess.SubprocessError) as e:print(f'glyph-native-direct-build: {e}',file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
