"""Map and reverify all source-derived full-load iCE40 candidates."""
import argparse,sys,tempfile,subprocess
from pathlib import Path
from .assembly_frontend import parse_compilation_model
from .compiler import GlyphError
from .verified_rtl_load_fabric import run,verify,OBJECTIVES

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path)
    p.add_argument('--yosys',required=True);p.add_argument('--cells',type=Path,required=True)
    g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out-dir',type=Path);g.add_argument('--verify',type=Path)
    p.add_argument('--function');p.add_argument('--objective',choices=OBJECTIVES,default='lut')
    a=p.parse_args(argv)
    try:
        if a.source.stat().st_size>4*1024**2:raise ValueError('source size budget')
        m=parse_compilation_model(a.source.read_text(),str(a.source))
        if a.verify:
            if a.function:raise ValueError('verify derives function from manifest')
            z=verify(m,a.yosys,a.cells,a.verify)
        else:
            if not a.function or a.out_dir.exists():raise ValueError('new output and function required')
            # Stage all files, publish only on full proof success.
            with tempfile.TemporaryDirectory(prefix='.glyph-load-staging-',dir=a.out_dir.parent) as d:
                stage=Path(d)/'bundle';stage.mkdir()
                z=run(m,a.function,a.yosys,a.cells,a.objective,stage)
                if a.out_dir.exists():raise ValueError('output exists')
                stage.rename(a.out_dir)
        print(f"Actual full-load iCE40 source/primitive proofs and resource ranking PASS: {z['selected']}")
        return 0
    except (ValueError,GlyphError,OSError,subprocess.SubprocessError) as e:
        print('error: '+str(e),file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
