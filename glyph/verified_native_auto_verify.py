"""Independently resolve the backend portfolio on full compiler AST.

The user's observation semantics are explicit; backend labels are absent.
Resolve source shape/wiring, then independently verify the exact ordinary
native plan or full-source island binding. Unsupported shapes fail closed.
"""
import argparse,hashlib,json,sys,time
from pathlib import Path
from .verified_aot_wire import MULTI_MAX_BYTES,bounded
from .verified_cli_json import strict_json

def resolve(raw,fn,spec,*,island=False):
    from .compiler import ProductDecl,SumDecl,FunctionDecl,CallExpr,FieldExpr,NameExpr
    from .assembly_frontend import parse_compilation_model
    from .verified_pure_island import extract
    def fields(obj,names):
        if type(obj)is not dict or set(obj)!=set(names):raise ValueError('auto contract fields')
    fields(spec,('format','observations','scenarios'))
    if spec['format']!='glyph.verified-auto.scenarios.v1' or type(spec['scenarios'])is not list or not 1<=len(spec['scenarios'])<=256:raise ValueError('auto contract')
    m=extract(raw,fn,numeric=True).model if island else parse_compilation_model(raw,'<auto independent>')
    ds={d.name:d for d in m.program.declarations};f=ds.get(fn)
    if not isinstance(f,FunctionDecl) or len(f.params)!=2 or f.params[0].ty!=f.return_type:raise ValueError('auto source signature')
    state=ds.get(f.return_type.name)
    if not isinstance(state,ProductDecl) or not state.fields:raise ValueError('auto state product')
    st=state.fields;obs=spec['observations']
    numeric=isinstance(ds.get(st[0].ty.name),SumDecl) and all(z.ty.name in ('u8','u16','u32','u64') and not z.ty.args for z in st[1:])
    if numeric:
        fields(obs,('queries',))
        if any(type(s)is not dict for s in spec['scenarios']):raise ValueError('auto scenario object')
        periodic='spans' in spec['scenarios'][0]
        if any(('spans' in s)!=periodic for s in spec['scenarios']):raise ValueError('mixed periodic/event scenarios')
        contract={'format':'glyph.verified-region.periodic.v1' if periodic else 'glyph.verified-region.scenarios.v1','queries':obs['queries']}
    else:
        if not all(isinstance(ds.get(z.ty.name),ProductDecl) for z in st):raise ValueError('no eligible source-shaped backend')
        fields(obs,('components',));fields(obs['components'],[z.name for z in st])
        if f.expression is not None and not f.guards:e=f.expression
        elif f.expression is None and len(f.guards)==1 and f.guards[0].condition is None:e=f.guards[0].value
        else:raise ValueError('auto direct composition')
        if not isinstance(e,CallExpr) or e.callee!=NameExpr(f.return_type.name) or len(e.args)!=len(st):raise ValueError('auto top exact construction')
        components={}
        for z,child in zip(st,e.args):
            if not isinstance(child,CallExpr) or not isinstance(child.callee,NameExpr) or len(child.args)!=2:raise ValueError('auto direct child')
            cf=ds.get(child.callee.name)
            if not isinstance(cf,FunctionDecl) or len(cf.params)!=2 or cf.return_type!=z.ty or cf.params[0].ty!=z.ty or child.args[0]!=FieldExpr(NameExpr(f.params[0].name),z.name):raise ValueError('auto child old state')
            arg=child.args[1]
            held=isinstance(arg,FieldExpr) and arg.base==NameExpr(f.params[1].name)
            wires=isinstance(arg,CallExpr) and arg.callee==NameExpr(cf.params[1].ty.name) and isinstance(ds.get(cf.params[1].ty.name),ProductDecl)
            if held==wires:raise ValueError('undetermined component dependency')
            c=obs['components'][z.name];fields(c,('queries',))
            affine=wires
            if held:
                cs,ci=ds.get(cf.return_type.name),ds.get(cf.params[1].ty.name)
                flat=(isinstance(cs,ProductDecl) and isinstance(ci,ProductDecl) and
                      1<=len(cs.fields)<=63 and 1<=len(ci.fields)<=6 and
                      all(x.ty.name in ('B','bool') and not x.ty.args for x in (*cs.fields,*ci.fields)))
                if type(c['queries']) is not list or any(type(q)is not dict for q in c['queries']):raise ValueError('auto query shape')
                parity=any('fields' in q for q in c['queries']);pair=any('terms' in q for q in c['queries'])
                if parity and pair:raise ValueError('mixed observation families for held child')
                affine=flat and not pair and (parity or len(cs.fields)>8)
            components[z.name]={'backend':'affine' if affine else 'finite','queries':c['queries']}
        contract={'format':'glyph.verified-multi-control.scenarios.v1','components':components}
    return {**contract,'scenarios':spec['scenarios']},contract

def verify(raw,fn,requested,contract,plan,*,projected=None):
    from .verified_native_island_verify import verify as iv
    from .verified_native_region_cli import verify as rv
    from .verified_native_multi_verify import verify as mv
    resolved,independent=resolve(raw,fn,requested,island=projected is not None)
    if contract!=independent:raise ValueError('resolved contract differs from independent source classification')
    if projected is not None:proof=iv(raw,fn,resolved,projected,plan)
    elif 'components' in resolved:proof=mv(raw,fn,resolved['components'],plan)
    else:_,proof=rv(raw,fn,resolved['queries'],plan)
    return {'format':'glyph.native-auto-independent.v1','verified':True,'source_sha256':hashlib.sha256(raw.encode()).hexdigest(),
            'resolved_contract':contract,'independent_native_proof':proof,'scope':'source shape, explicit observation contract, complete selected native proof; not universal optimization or machine code'}
def main(argv=None):
    from .compiler import GlyphError
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--source',type=Path,required=True);a.add_argument('--spec',type=Path,required=True);a.add_argument('--function',required=True);a.add_argument('--resolved-contract',type=Path,required=True);a.add_argument('--plan',type=Path,required=True);a.add_argument('--island-source',type=Path)
    x=a.parse_args(argv)
    try:
        start=time.perf_counter();raw=bounded(x.source,512*1024).decode('ascii');requested=strict_json(bounded(x.spec,64*1024*1024).decode('ascii'));contract=strict_json(bounded(x.resolved_contract,64*1024*1024).decode('ascii'));plan=bounded(x.plan,MULTI_MAX_BYTES)
        projected=bounded(x.island_source,512*1024).decode('ascii') if x.island_source else None
        result=verify(raw,x.function,requested,contract,plan,projected=projected);result['independent_ms']=(time.perf_counter()-start)*1000;print(json.dumps(result));return 0
    except (OSError,ValueError,KeyError,TypeError,RecursionError,GlyphError) as e:
        print(f'glyph-native-auto-verify: {e}',file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
