"""Experimental, explicit pure-island extraction for whole Glyph systems.

The original AST is never rewritten, and no effect is executed or skipped.
Only a closed Boolean/nullary-enum pure function subgraph is reconstructed,
reparsed and checked for exact AST equality (ignoring source line metadata).
This is an opt-in proof of a pure *function*; it is NOT a proof of external
system behavior, temporal contracts, I/O effects, or full-system speedup.
"""
import dataclasses,hashlib,json
from dataclasses import dataclass
from .assembly_frontend import parse_compilation_model
from .compiler import (GlyphError,ProductDecl,SumDecl,FunctionDecl,NameExpr,FieldExpr,BoolExpr,NumberExpr,UnaryExpr,BinaryExpr,CallExpr)
from .verified_region import Unsupported
from .capabilities import CapabilityModel

def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def canonical(x):
    if dataclasses.is_dataclass(x):
        return [type(x).__name__,[[f.name,canonical(getattr(x,f.name))] for f in dataclasses.fields(x) if f.name!='line']]
    if type(x) in (tuple,list):return [canonical(y) for y in x]
    if type(x) in (str,int,bool) or x is None:return x
    raise Unsupported('pure island unsupported AST value')
def canon_text(x):return json.dumps(canonical(x),ensure_ascii=False,separators=(',',':'))

@dataclass(frozen=True)
class Island:
    model:object
    original_model:object
    source:str
    certificate:dict

def extract(raw,function,source_name='<pure-island>',*,numeric=False):
    m=parse_compilation_model(raw,source_name)
    if m.capabilities!=CapabilityModel.empty() or m.blocks or m.lambdas or m.opaques:
        raise Unsupported('pure island capability/opaque/lowered dynamic source not yet admitted')
    ds=m.program.declarations;decls={d.name:d for d in ds}
    if len(decls)!=len(ds):raise Unsupported('pure island duplicate declaration')
    # Inline effect bodies are never treated as pure even if they have an
    # implementation. An opaque/extern call cannot enter the closure.
    effects={d.name for d in m.inline_effects}
    products={d.name:d for d in ds if isinstance(d,ProductDecl)}
    sums={d.name:d for d in ds if isinstance(d,SumDecl)}
    funcs={d.name:d for d in ds if isinstance(d,FunctionDecl) and d.name not in effects}
    variants={}
    for s in sums.values():
        for v in s.variants:
            if v.name in variants:raise Unsupported('pure island duplicate enum variant')
            variants[v.name]=s
    global_names=set(decls)|set(variants)|effects
    used_types=set();used_funcs=set();active_types=set();active_funcs=set()
    def typ(t):
        if t.args:raise Unsupported('pure island generic type')
        n=t.name
        if n in (('B','bool','u8','u16','u32','u64') if numeric else ('B','bool')) and n not in decls:return
        if n in active_types:raise Unsupported('pure island recursive type')
        if n in used_types:return
        active_types.add(n)
        if n in products:
            for f in products[n].fields:typ(f.ty)
        elif n in sums:
            if any(v.fields or v.tuple_types for v in sums[n].variants):raise Unsupported('pure island payload enum')
        else:raise Unsupported('pure island type outside Boolean/nullary enum subset')
        active_types.remove(n);used_types.add(n)
    def expr(e,params):
        if isinstance(e,BoolExpr):return
        if numeric and isinstance(e,NumberExpr) and e.value.isascii() and e.value.isdecimal():return
        if isinstance(e,NameExpr):
            if e.name in params:return
            if e.name in variants:
                from .compiler import TypeRef
                typ(TypeRef(variants[e.name].name));return
            raise Unsupported('pure island unbound name')
        if isinstance(e,FieldExpr):expr(e.base,params);return
        if isinstance(e,UnaryExpr) and e.op=='!':expr(e.expr,params);return
        if isinstance(e,BinaryExpr) and e.op in (('&','|','==','=','!=','+','-','<','<=','>','>=') if numeric else ('&','|','==','=','!=')):
            expr(e.left,params);expr(e.right,params);return
        if isinstance(e,CallExpr) and isinstance(e.callee,NameExpr):
            n=e.callee.name
            if n in params:raise Unsupported('pure island dynamic/shadowed call')
            if n in funcs:visit(n)
            elif n in products:
                from .compiler import TypeRef
                typ(TypeRef(n))
            else:raise Unsupported('pure island reaches external/unknown effect or builtin')
            for a in e.args:expr(a,params)
            return
        raise Unsupported('pure island unsupported expression')
    def visit(n):
        if n in active_funcs:raise Unsupported('pure island recursive call')
        if n in used_funcs:return
        if n not in funcs:raise Unsupported('pure island entry not pure')
        f=funcs[n];active_funcs.add(n)
        params={a.name for a in f.params}
        if len(params)!=len(f.params) or params&global_names:raise Unsupported('pure island shadowed parameter')
        for a in f.params:typ(a.ty)
        typ(f.return_type)
        if f.expression is not None and not f.guards:expr(f.expression,params)
        elif f.expression is None and f.guards and f.guards[-1].condition is None and all(g.condition is not None for g in f.guards[:-1]):
            for g in f.guards:
                if g.condition is not None:expr(g.condition,params)
                expr(g.value,params)
        else:raise Unsupported('pure island invalid ordered guards')
        active_funcs.remove(n);used_funcs.add(n)
    visit(function)
    selected=tuple(d for d in ds if d.name in used_types|used_funcs)
    # Full parentheses preserve AST associativity. Reparse and compare,
    # so even a renderer bug cannot produce a proof on different logic.
    def render(e):
        if isinstance(e,BoolExpr):return 'true' if e.value else 'false'
        if numeric and isinstance(e,NumberExpr):return e.value
        if isinstance(e,NameExpr):return e.name
        if isinstance(e,FieldExpr):return render(e.base)+'.'+e.field
        if isinstance(e,UnaryExpr):return '('+e.op+render(e.expr)+')'
        if isinstance(e,BinaryExpr):return '('+render(e.left)+e.op+render(e.right)+')'
        if isinstance(e,CallExpr):return render(e.callee)+'('+','.join(render(x) for x in e.args)+')'
        raise Unsupported('pure island rendering unsupported')
    text=[]
    for d in selected:
        if isinstance(d,ProductDecl):text.append('*'+d.name+'('+','.join(f.name+':'+f.ty.name for f in d.fields)+')')
        elif isinstance(d,SumDecl):text.append('+'+d.name+'='+'|'.join(v.name for v in d.variants))
        else:
            prefix='>'+d.name+'('+','.join(p.name+':'+p.ty.name for p in d.params)+'):'+d.return_type.name
            if d.expression is not None:text.append(prefix+'='+render(d.expression))
            else:
                text.append(prefix)
                for g in d.guards:text.append('  '+('_' if g.condition is None else render(g.condition))+' >> '+render(g.value))
    source='\n'.join(text)+'\n';standalone=parse_compilation_model(source,'<verified-pure-island>')
    if canonical(selected)!=canonical(standalone.program.declarations):raise Unsupported('pure island exact AST roundtrip mismatch')
    if standalone.specs or standalone.systems or standalone.inline_effects or standalone.opaques:raise Unsupported('pure island not standalone')
    cert={'mode':'verified-pure-island-unsigned-v1' if numeric else 'verified-pure-island-v1','original_raw_sha256':digest(raw),'original_expanded_sha256':digest(m.preprocess.source),
          'function':function,'selected_declarations':[d.name for d in selected],'selected_ast_sha256':digest(canon_text(selected)),
          'island_source_sha256':digest(source),'excluded_effects_and_temporal_contracts':True,
          'scope':('closed pure explicit unsigned/Boolean/nullary-enum function AST equality only; arithmetic safety delegated to independent region proof; not external system or machine-code proof' if numeric else 'closed pure Boolean/nullary-enum function AST equality only; not external system or machine-code proof')}
    return Island(standalone,m,source,cert)

def prepare_multi_island(raw,function,specs):
    from .verified_multi_control import prepare_multi
    i=extract(raw,function)
    p=prepare_multi(i.model,function,specs,diagnostics='lanes')
    return i,p,{'island':i.certificate,'multi':p.certificate()}

def verify_multi_island(raw,function,specs,certificate):
    i,p,fresh=prepare_multi_island(raw,function,specs)
    def encoded(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if encoded(fresh)!=encoded(certificate):raise Unsupported('pure island certificate mismatch')
    return i,p

def prepare_region_island(raw,function,queries=()):
    from .verified_region import prepare
    i=extract(raw,function,numeric=True)
    p=prepare(i.model,function,queries)
    return i,p,{'island':i.certificate,'region':p.certificate()}

def verify_region_island(raw,function,queries,certificate):
    i,p,fresh=prepare_region_island(raw,function,queries)
    def encoded(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if encoded(fresh)!=encoded(certificate):raise Unsupported('pure island region certificate mismatch')
    return i,p

def main(argv=None):
    import argparse,sys
    from pathlib import Path
    from .verified_cli_json import strict_json
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('source',type=Path);a.add_argument('--function',required=True);a.add_argument('--components',type=Path);a.add_argument('--queries',type=Path);a.add_argument('--backend',choices=('multi-control','region'),default='multi-control')
    group=a.add_mutually_exclusive_group(required=True);group.add_argument('--certificate',type=Path);group.add_argument('--verify',type=Path)
    a.add_argument('--island-source',type=Path);x=a.parse_args(argv)
    try:
        if x.verify and x.island_source:raise ValueError('verification does not write files')
        if x.certificate and x.certificate.exists() or x.island_source and x.island_source.exists():raise ValueError('new output files required')
        if x.certificate and x.island_source and x.certificate.resolve()==x.island_source.resolve():raise ValueError('distinct output files required')
        if x.backend=='multi-control' and (x.components is None or x.queries is not None) or x.backend=='region' and x.components is not None:raise ValueError('multi-control components/region queries mismatch')
        for path in (x.source,x.components,x.queries,x.verify):
            if path is not None and path.stat().st_size>16*1024**2:raise ValueError('pure island input limit')
        raw=x.source.read_bytes().decode('utf-8')
        if x.backend=='multi-control':
            sp=strict_json(x.components.read_text())
            if type(sp) is not dict:raise ValueError('component specification')
            if 'components' in sp:sp=sp['components']
            prepare_fn,verify_fn=prepare_multi_island,verify_multi_island
        else:
            sp=strict_json(x.queries.read_text()) if x.queries else []
            if type(sp) is not list:raise ValueError('region query list')
            prepare_fn,verify_fn=prepare_region_island,verify_region_island
        if x.verify:
            i,p=verify_fn(raw,x.function,sp,strict_json(x.verify.read_text()))
            print(json.dumps({'verified':True,'original_raw_sha256':i.certificate['original_raw_sha256'],'island_source_sha256':i.certificate['island_source_sha256']}))
        else:
            i,p,cert=prepare_fn(raw,x.function,sp)
            if x.island_source:
                with x.island_source.open('x',encoding='utf-8') as f:f.write(i.source)
            with x.certificate.open('x',encoding='utf-8') as f:json.dump(cert,f,ensure_ascii=False,indent=2);f.write('\n')
            print(json.dumps({'verified':True,'scope':i.certificate['scope'],'certificate':str(x.certificate)}))
        return 0
    except (OSError,ValueError,Unsupported,GlyphError) as e:
        print(f'glyph-island-prove: {e}',file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
