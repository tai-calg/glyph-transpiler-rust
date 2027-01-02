"""Independently reconstruct the selected pure function from full Glyph AST.

The native projection accepts a deliberately strict source syntax; this
verifier uses the existing full compiler to reconstruct the closed typed AST,
verifies the exact native proof, and checks its combined original-source /
projected-source / native-plan fingerprint. No external behavior is executed.
"""
import argparse,hashlib,json,struct,sys,time
from pathlib import Path
from .verified_aot_wire import REGION_HEADER,REGION_MAGIC,MULTI_MAGIC,MULTI_MAX_BYTES,bounded
from .verified_cli_json import strict_json

def verify(raw,fn,cfg,projected,plan):
    from .verified_pure_island import extract,canonical
    from .assembly_frontend import parse_compilation_model
    from .verified_native_multi_verify import split_artifact,verify as multi_verify
    from .verified_native_region_cli import verify as region_verify
    original=hashlib.sha256(raw.encode()).digest();source=hashlib.sha256(projected.encode()).digest()
    numeric=cfg['format'] in ('glyph.verified-region.scenarios.v1','glyph.verified-region.periodic.v1')
    if not numeric and cfg['format']!='glyph.verified-multi-control.scenarios.v1':raise ValueError('island contract')
    independently=extract(raw,fn,numeric=numeric)
    current=parse_compilation_model(projected,'<native-island>')
    if (current.systems or current.specs or current.inline_effects or current.blocks or current.lambdas or current.opaques or
            canonical(current.program.declarations)!=canonical(independently.model.program.declarations)):
        raise ValueError('native island differs from full AST closure')
    u=lambda n:struct.pack('<Q',n)
    f=fn.encode('ascii')
    if numeric:
        if len(plan)<REGION_HEADER.size:raise ValueError('region island header')
        magic,fp,sp,orig,n=REGION_HEADER.unpack_from(plan)
        if magic!=REGION_MAGIC or len(plan)!=REGION_HEADER.size+8*n:raise ValueError('region island shape')
        q=json.dumps(cfg.get('queries',[]),sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
        base=hashlib.sha256(b'glyph.native-standalone-region.v1'+source+u(len(f))+f+u(len(q))+q+u(n)+plan[REGION_HEADER.size:]).digest()
    else:
        fp,sp,orig,w,d=split_artifact(plan)
        q=json.dumps(cfg['components'],sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode('ascii')
        base=hashlib.sha256(b'glyph.native-standalone-multi.v1'+source+u(len(f))+f+u(len(q))+q+u(len(w))+u(len(d))+struct.pack('<'+'Q'*(len(w)+len(d)),*w,*d)).digest()
    if sp!=source or orig!=original or fp!=hashlib.sha256(b'glyph.native-island.v1'+original+source+base).digest():
        raise ValueError('native island original/projection/plan binding')
    standalone=plan[:8]+base+source+source+plan[104:]
    if numeric:_,result=region_verify(projected,fn,cfg.get('queries',[]),standalone)
    else:result=multi_verify(projected,fn,cfg['components'],standalone)
    return {'format':'glyph.native-island-independent.v1','verified':True,'original_raw_sha256':original.hex(),
            'island_source_sha256':source.hex(),'native_bound_plan_sha256':hashlib.sha256(plan).hexdigest(),
            'selected_declarations':independently.certificate['selected_declarations'],
            'full_ast_sha256':independently.certificate['selected_ast_sha256'],
            'independent_native_proof':result,
            'scope':'original full AST closed pure function and complete native plan; not system effects, temporal behavior or machine code'}

def main(argv=None):
    from .compiler import GlyphError
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--source',type=Path,required=True);a.add_argument('--function',required=True)
    a.add_argument('--spec',type=Path,required=True);a.add_argument('--island-source',type=Path,required=True);a.add_argument('--plan',type=Path,required=True)
    x=a.parse_args(argv)
    try:
        start=time.perf_counter();raw=bounded(x.source,512*1024).decode('ascii');cfg=strict_json(bounded(x.spec,64*1024*1024).decode('ascii'))
        projected=bounded(x.island_source,512*1024).decode('ascii');plan=bounded(x.plan,MULTI_MAX_BYTES)
        r=verify(raw,x.function,cfg,projected,plan);r['independent_verification_ms']=(time.perf_counter()-start)*1000;print(json.dumps(r));return 0
    except (OSError,ValueError,KeyError,TypeError,RecursionError,GlyphError) as e:
        print(f'glyph-native-island-verify: {e}',file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
