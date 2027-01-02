"""Composition of independently certified pure next-state functions.

The top-level function must be a product constructor of calls whose state
arguments are exactly their own output field and whose input arguments are
top-level input fields. Shared held inputs are allowed, cross-state reads are not.
Observation contracts remain per child; no cross-component temporal predicate
or unproved coupling is silently reduced to independent simulations.
"""
from dataclasses import dataclass
import json
from .compiler import FunctionDecl,ProductDecl,SumDecl,CallExpr,NameExpr,FieldExpr
from .verified_region import Unsupported,prepare
from .verified_finite import prepare_finite
from .verified_affine import prepare_affine

BACKENDS={'region':prepare,'finite':prepare_finite,'affine':prepare_affine}
MAX_COMPONENTS=16

@dataclass(frozen=True)
class Component:
    field:str
    input_field:str
    function:str
    backend:str
    plan:object
    queries:tuple

@dataclass(frozen=True)
class Plan:
    function:str
    state_type:str
    input_type:str
    input_fields:tuple
    components:tuple
    def certificate(self):
        return {'mode':'verified_hybrid_product_v1','function':self.function,
                'source_sha256':self.components[0].plan.sha,
                'state_type':self.state_type,'input_type':self.input_type,
                'input_fields':self.input_fields,
                'components':[{'field':c.field,'input_field':c.input_field,
                               'function':c.function,'backend':c.backend,
                               'queries':c.queries,'certificate':c.plan.certificate()}
                              for c in self.components]}

@dataclass(frozen=True)
class StructureComponent:
    field:str
    input_field:str
    function:str
    backend:str
    queries:tuple

@dataclass(frozen=True)
class HybridStructure:
    """Pure typed routing metadata only, deliberately not a proof or Plan."""
    function:str
    state_type:str
    input_type:str
    input_fields:tuple
    components:tuple

def discover_hybrid_structure(model,function,specs):
    ds=model.program.declarations
    if (model.specs or model.systems or model.inline_effects or model.opaques or
        model.blocks or model.lambdas or any(not isinstance(d,(FunctionDecl,ProductDecl,SumDecl)) for d in ds)):
        raise Unsupported('hybrid requires pure standalone source')
    fs={d.name:d for d in ds if isinstance(d,FunctionDecl)}
    ps={d.name:d for d in ds if isinstance(d,ProductDecl)}
    f=fs.get(function)
    if f is None or len(f.params)!=2:raise Unsupported('hybrid two-argument function')
    sp,ip=f.params;st=ps.get(sp.ty.name);it=ps.get(ip.ty.name)
    reserved={d.name for d in ds}|{v.name for d in ds if isinstance(d,SumDecl) for v in d.variants}
    if (st is None or it is None or sp.ty.args or ip.ty.args or f.return_type!=sp.ty or
        sp.name==ip.name or {sp.name,ip.name}&reserved):
        raise Unsupported('hybrid distinct product parameters and result')
    if not 1<=len(st.fields)<=MAX_COMPONENTS or not 1<=len(it.fields)<=MAX_COMPONENTS:
        raise Unsupported('hybrid component budget')
    if f.expression is not None and not f.guards:e=f.expression
    elif f.expression is None and len(f.guards)==1 and f.guards[0].condition is None:e=f.guards[0].value
    else:raise Unsupported('hybrid top-level unconditional product construction')
    if not isinstance(e,CallExpr) or e.callee!=NameExpr(st.name) or len(e.args)!=len(st.fields):
        raise Unsupported('hybrid top-level constructor')
    if type(specs) is not dict or set(specs)!={z.name for z in st.fields}:
        raise Unsupported('one observation contract per component')
    inputs={z.name:z.ty for z in it.fields};used=set();components=[]
    for field,call in zip(st.fields,e.args):
        if (not isinstance(call,CallExpr) or not isinstance(call.callee,NameExpr) or
            len(call.args)!=2 or call.args[0]!=FieldExpr(NameExpr(sp.name),field.name)):
            raise Unsupported('hybrid state projection not closed')
        fn=fs.get(call.callee.name);arg=call.args[1]
        if (fn is None or fn==f or len(fn.params)!=2 or not isinstance(arg,FieldExpr) or
            arg.base!=NameExpr(ip.name) or arg.field not in inputs or
            fn.params[0].ty!=field.ty or fn.params[1].ty!=inputs[arg.field] or fn.return_type!=field.ty):
            raise Unsupported('hybrid input projection or child signature')
        spec=specs[field.name]
        if type(spec) is not dict or set(spec)!={'backend','queries'} or type(spec['backend']) is not str or spec['backend'] not in BACKENDS or type(spec['queries']) not in (list,tuple):
            raise Unsupported('hybrid observation backend and queries are explicit')
        backend=spec['backend'];queries=tuple(spec['queries'])
        components.append(StructureComponent(field.name,arg.field,fn.name,backend,queries))
        used.add(arg.field)
    if used!=set(inputs):raise Unsupported('unobserved top-level input field')
    return HybridStructure(function,st.name,it.name,tuple(inputs),tuple(components))

def prepare_hybrid(model,function,specs):
    shape=discover_hybrid_structure(model,function,specs)
    # Each backend still checks the original source AST independently.
    components=tuple(Component(c.field,c.input_field,c.function,c.backend,
                              BACKENDS[c.backend](model,c.function,c.queries),c.queries)
                     for c in shape.components)
    return Plan(function,shape.state_type,shape.input_type,shape.input_fields,components)

def verify_hybrid(model,cert):
    if type(cert) is not dict or type(cert.get('function')) is not str or type(cert.get('components')) is not list:
        raise Unsupported('hybrid certificate shape')
    specs={}
    for c in cert['components']:
        if type(c) is not dict or type(c.get('field')) is not str or c['field'] in specs:
            raise Unsupported('hybrid certificate component identity')
        specs[c['field']]={'backend':c.get('backend'),'queries':c.get('queries')}
    fresh=prepare_hybrid(model,cert['function'],specs)
    # Canonical JSON comparison also distinguishes bool and int.
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canonical(fresh.certificate())!=canonical(cert):raise Unsupported('hybrid certificate mismatch')
    return fresh
