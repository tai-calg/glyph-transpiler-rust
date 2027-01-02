"""Emit or recheck an exact restricted x86-64 affine linear kernel."""
import argparse,json,subprocess,sys
from pathlib import Path
from .compilation import CompilationPipeline
from .compiler import GlyphError
from .verified_affine import prepare_affine
from .verified_x86 import machine_artifact,verify_artifact,assembly
from .verified_sim_cli import strict_json

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('--function',required=True)
    p.add_argument('--mode',type=int);p.add_argument('--kernel',choices=('state','input-offset'));p.add_argument('--symbol')
    p.add_argument('--assembly',type=Path);p.add_argument('--certificate',type=Path);p.add_argument('--verify',type=Path);p.add_argument('--linked',type=Path)
    a=p.parse_args(argv)
    try:
        plan=prepare_affine(CompilationPipeline().compile_text(a.source.read_text(),str(a.source)).model,a.function)
        if a.verify:
            if any(v is not None for v in (a.mode,a.kernel,a.symbol,a.assembly,a.certificate)):raise ValueError('verify is standalone')
            if a.verify.stat().st_size>1024*1024:raise ValueError('machine certificate size')
            verify_artifact(plan,strict_json(a.verify.read_text()),a.linked);print('machine certificate OK'+(' (linked bytes checked)' if a.linked else ''));return 0
        if a.linked or a.mode is None or not a.kernel or not a.assembly or not a.certificate:raise ValueError('mode, kernel, assembly and certificate required')
        paths=[a.source,a.assembly,a.certificate]
        if a.assembly.exists() or a.certificate.exists() or len({x.resolve() for x in paths})!=3:raise ValueError('output exists')
        cert=machine_artifact(plan,a.mode,a.kernel,a.symbol or 'glyph_x86_kernel')
        code=bytes.fromhex(cert['proof']['code_hex'])
        with a.assembly.open('x') as f:f.write(assembly(cert['symbol'],code))
        with a.certificate.open('x') as f:json.dump(cert,f,indent=2);f.write('\n')
        print(f"machine kernel {len(code)} bytes; exact all-input equivalence")
        return 0
    except (ValueError,OSError,GlyphError,subprocess.SubprocessError) as e:print(f'error: {e}',file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
