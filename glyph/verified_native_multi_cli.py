"""Build the opt-in generic native standalone multi source proof compiler.

The resulting binary accepts source + typed scenarios + pinned native
template, emits a proof-derived executable and verifies output/assertions.
No source-specific compiler build or proof cache. See native grammar limits.
"""
import argparse,hashlib,json,os,shutil,subprocess,sys,tempfile,time
from pathlib import Path
from .verified_crypto_link import crypto_link_flags

def build(output:Path):
    cc=shutil.which('g++')
    if not cc:raise ValueError('g++ required for native proof compiler')
    if output.exists():raise ValueError('output exists')
    src=Path(__file__).with_name('resources')/'glyph_native_multi_frontend.cpp'
    t=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=output.parent) as d:
        crypto,linkage=crypto_link_flags(cc,d)
        f=Path(d)/'compiler'
        subprocess.run([cc,'-std=c++20','-O3','-Wno-deprecated-declarations',str(src),'-o',str(f),*crypto],check=True,capture_output=True,timeout=180)
        os.link(f,output)
    return dict(format='glyph.native-standalone-compiler.v1',crypto=linkage,sha256=hashlib.sha256(output.read_bytes()).hexdigest(),build_ms=(time.perf_counter()-t)*1000,bytes=output.stat().st_size)

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--output',type=Path,required=True);x=a.parse_args(argv)
    try:print(json.dumps(build(x.output)));return 0
    except (ValueError,OSError,subprocess.SubprocessError) as e:
        print(f'glyph-native-multi-build: {e}',file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
