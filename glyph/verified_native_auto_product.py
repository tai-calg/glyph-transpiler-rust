"""Source-shaped automatic independent numeric product portfolio.

Observation semantics are explicit; backend labels are not. Resolution is
structural and deterministic, never a proof or a fallback to different
observations. Native admission and independent original-source proofs are
still required by the resolved region/mixed product route.
"""
import hashlib,json
from .compilation import CompilationPipeline
from .compiler import FunctionDecl,ProductDecl,SumDecl
from .verified_hybrid import discover_hybrid_structure
from .verified_native_region_product import FORMAT,RECONSTRUCTIBLE_FORMAT,canon,verify as verify_region
from .verified_native_mixed_product import MIXED_FORMAT,MIXED_RECONSTRUCTIBLE_FORMAT,verify as verify_mixed
from .verified_cli_json import strict_json

AUTO_FORMAT='glyph.verified-auto-product.scenarios.v1'
def demand(ok,msg):
    if not ok:raise ValueError(msg)
def pin(b):return hashlib.sha256(b).hexdigest()
def exact(x,keys):demand(type(x)is dict and set(x)==set(keys),'auto product contract fields')
def as_bytes(x,limit):
    if type(x)is str:x=x.encode('ascii')
    demand(type(x)is bytes and len(x)<=limit,'auto product input budget')
    return x
def _parse_requested(requested):
    cfg=strict_json(requested.decode('ascii'))
    exact(cfg,('format','transport','observations','scenarios'))
    demand(cfg['format']==AUTO_FORMAT and cfg['transport'] in ('full','reconstructible'),'auto product format/transport')
    demand(type(cfg['scenarios'])is list and 1<=len(cfg['scenarios'])<=256,'auto product scenarios')
    return cfg
def _resolve_contract(source,function,obs,transport):
    demand(type(function)is str and 0<len(function)<=512,'auto product function')
    demand(transport in ('full','reconstructible'),'auto product transport')
    demand(type(obs)is dict and bool(obs),'auto product observations')
    for q in obs.values():
        exact(q,('queries',));demand(type(q['queries'])is list and all(type(z)is dict for z in q['queries']),'auto product query shape')
    model=CompilationPipeline().compile_text(source.decode('ascii')).model
    # The placeholder labels are used only to validate exact own-old-state
    # routing. No placeholder is retained in the resolved observation contract.
    shape=discover_hybrid_structure(model,function,{k:dict(backend='region',queries=v['queries'])for k,v in obs.items()})
    ds=model.program.declarations
    fs={d.name:d for d in ds if isinstance(d,FunctionDecl)}
    ps={d.name:d for d in ds if isinstance(d,ProductDecl)}
    sums={d.name:d for d in ds if isinstance(d,SumDecl)}
    resolved={}
    for c in shape.components:
        fn=fs[c.function];s=ps.get(fn.return_type.name);i=ps.get(fn.params[1].ty.name)
        demand(s is not None and i is not None and bool(s.fields) and bool(i.fields),'auto product child product')
        queries=obs[c.field]['queries']
        families={('region' if set(q)=={'name','mode','terms'} else 'finite' if set(q)=={'name','terms'} else 'affine' if set(q)=={'name','fields','value'} else 'unsupported')for q in queries}
        demand('unsupported' not in families and len(families)<=1,'auto product observation family')
        numeric=(len(s.fields)>=2 and s.fields[0].ty.name in sums and
                 not any(z.ty.args for z in s.fields) and all(z.ty.name in ('u8','u16','u32','u64') for z in s.fields[1:]))
        affine=(1<=len(s.fields)<=63 and 1<=len(i.fields)<=6 and
                all(z.ty.name in ('B','bool') and not z.ty.args for z in (*s.fields,*i.fields)))
        if numeric:backend='region'
        elif families=={'affine'}:
            demand(affine,'parity observation requires Boolean source type');backend='affine'
        elif families=={'finite'}:backend='finite'
        elif affine and len(s.fields)>8:backend='affine'
        else:backend='finite'
        demand(not families or families=={backend},'source and observation backend mismatch')
        resolved[c.field]=dict(backend=backend,queries=queries)
    kinds={v['backend']for v in resolved.values()};compact=transport=='reconstructible'
    if kinds=={'region'}:fmt=RECONSTRUCTIBLE_FORMAT if compact else FORMAT
    elif 'region' in kinds and 'affine' in kinds:fmt=MIXED_RECONSTRUCTIBLE_FORMAT if compact else MIXED_FORMAT
    else:raise ValueError('independent numeric product required; pure finite/affine uses existing native auto route, finite-only mixture not admitted')
    return fmt,resolved
class PreparedAutoProduct:
    """Reuse structural source/observation selection, not the native proof.

    An application may generate scenarios directly. Serialize the scenario
    array once and bind both canonical requested and resolved contracts to
    the exact same bytes. Native proof/validation still executes each time.
    """
    def __init__(self,source,function,observations,transport='reconstructible'):
        self.source=as_bytes(source,512*1024);self.function=function
        self.observations=canon(observations).encode('ascii')
        obs=strict_json(self.observations.decode('ascii'))
        fmt,components=_resolve_contract(self.source,function,obs,transport)
        self.transport=transport;self.components=canon(components).encode('ascii');self.format=fmt
        self._req_prefix=b'{"format":'+canon(AUTO_FORMAT).encode('ascii')+b',"observations":'+self.observations+b',"scenarios":'
        self._req_suffix=b',"transport":'+canon(transport).encode('ascii')+b'}'
        self._res_prefix=b'{"components":'+self.components+b',"format":'+canon(fmt).encode('ascii')+b',"scenarios":'
    def scenario_specs(self,scenarios):
        demand(type(scenarios)is list and 1<=len(scenarios)<=256,'auto product scenarios')
        sb=canon(scenarios).encode('ascii')
        requested=self._req_prefix+sb+self._req_suffix
        resolved=self._res_prefix+sb+b'}'
        demand(len(requested)<=64*1024*1024 and len(resolved)<=64*1024*1024,'auto product spec budget')
        return requested,resolved
    def resolve_requested(self,requested):
        requested=as_bytes(requested,64*1024*1024);cfg=_parse_requested(requested)
        demand(cfg['transport']==self.transport and canon(cfg['observations']).encode('ascii')==self.observations,'prepared auto observation/transport changed')
        return self.scenario_specs(cfg['scenarios'])[1]
    def run_scenarios(self,library,scenarios):
        requested,resolved=self.scenario_specs(scenarios)
        ok,art=library.run(self.source,resolved,self.function)
        demand(set(art)=={'plan','packet','result','certificate','report'},'auto resolved native artifacts')
        contract=dict(format=self.format,components=strict_json(self.components.decode('ascii')))
        return requested,ok,dict(art,selection=_receipt(self.source,requested,self.function,resolved,art,contract))
def resolve_auto_product(source,requested,function):
    source=as_bytes(source,512*1024);requested=as_bytes(requested,64*1024*1024)
    cfg=_parse_requested(requested)
    selector=PreparedAutoProduct(source,function,cfg['observations'],cfg['transport'])
    return selector.scenario_specs(cfg['scenarios'])[1]
def _receipt(source,requested,fn,resolved,artifacts,contract=None):
    cfg=strict_json(resolved.decode('ascii')) if contract is None else contract
    return (canon(dict(format='glyph.auto-product.selection.v1',source_sha256=pin(source),requested_spec_sha256=pin(requested),
      function=fn,resolved_spec_sha256=pin(resolved),resolved_format=cfg['format'],components=cfg['components'],
      artifact_sha256={k:pin(v)for k,v in artifacts.items()},scope='structural automatic selection; exact original source proofs and semantic verification delegated to the resolved product'))+'\n').encode('ascii')
def run_auto_product(library,source,requested,function):
    source=as_bytes(source,512*1024);requested=as_bytes(requested,64*1024*1024)
    resolved=resolve_auto_product(source,requested,function)
    ok,art=library.run(source,resolved,function)
    demand(set(art)=={'plan','packet','result','certificate','report'},'auto resolved native artifacts')
    return ok,dict(art,selection=_receipt(source,requested,function,resolved,art))
def verify_auto_product(source,requested,function,artifacts):
    source=as_bytes(source,512*1024);requested=as_bytes(requested,64*1024*1024)
    demand(set(artifacts)=={'plan','packet','result','certificate','report','selection'},'auto product artifacts')
    resolved=resolve_auto_product(source,requested,function)
    ordinary={k:v for k,v in artifacts.items()if k!='selection'}
    demand(artifacts['selection']==_receipt(source,requested,function,resolved,ordinary),'auto product receipt differs')
    fmt=strict_json(resolved.decode('ascii'))['format']
    result=(verify_region if fmt in (FORMAT,RECONSTRUCTIBLE_FORMAT)else verify_mixed)(source,resolved,function,ordinary)
    demand(result['verified'],'auto resolved product proof')
    return dict(result,auto_product_verified=True,resolved_format=fmt,requested_spec_sha256=pin(requested))
