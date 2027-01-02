"""Proof composition over closed, possibly heterogeneous dependency components.

Each projected wrapper is generated from the original typed AST, re-parsed,
and checked for exact AST equality. Child function definitions are unchanged.
Closed weak components ensure each next-state projection depends only on its
own old state plus held external input. Induction then proves composition
for every finite horizon, including per-component temporal observations.

No unsupported connected block is silently approximated.
"""
from dataclasses import dataclass
import json
import time
from .compiler import (FunctionDecl, ProductDecl, SumDecl, NameExpr,
                       FieldExpr, CallExpr, BinaryExpr, UnaryExpr, BoolExpr,
                       NumberExpr, Param, TypeRef)
from .compilation import CompilationPipeline
from .verified_region import Unsupported, MAX_TICKS, MAX_EVENTS


def canonical(v):
    return json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False)


def expression(e):
    # Only syntax admitted by conservative graph discovery. The reparse
    # check below is authoritative, not this printer.
    if isinstance(e,NameExpr):return e.name
    if isinstance(e,FieldExpr):return expression(e.base)+'.'+e.field
    if isinstance(e,CallExpr):return expression(e.callee)+'('+','.join(map(expression,e.args))+')'
    if isinstance(e,BinaryExpr):return '('+expression(e.left)+e.op+expression(e.right)+')'
    if isinstance(e,UnaryExpr):return '('+e.op+expression(e.expr)+')'
    if isinstance(e,BoolExpr):return 'true' if e.value else 'false'
    if isinstance(e,NumberExpr):return e.value
    raise Unsupported('projection expression unsupported')


def product(name,fields):
    if any(f.ty.args for f in fields):raise Unsupported('projection generic field')
    return '*'+name+'('+','.join(f.name+':'+f.ty.name for f in fields)+')'


@dataclass(frozen=True)
class Part:
    nodes:tuple
    inputs:tuple
    wrapper:str
    dispatch:object
    def certificate(self):
        return {'nodes':self.nodes,'inputs':self.inputs,'wrapper':self.wrapper,
                'dispatch':self.dispatch.certificate()}


@dataclass(frozen=True)
class MixedPlan:
    function:str
    graph:object
    input_fields:tuple
    parts:tuple
    specs_json:str
    def certificate(self):
        return {'mode':'verified_mixed_partition_v1','graph':self.graph.certificate(),
                'observation_contract':json.loads(self.specs_json),
                'input_fields':self.input_fields,'parts':[p.certificate() for p in self.parts]}


def prepare_mixed(model,function,specs):
    from .verified_dependency_graph import discover,prepare_graph
    from .verified_joint_affine import weak_components
    g=discover(model,function);parts=weak_components(g.nodes,g.edges)
    if len(parts)<2:raise Unsupported('mixed partition requires closed groups')
    if type(specs) is not dict or set(specs)!=set(g.nodes):raise Unsupported('mixed observation contracts')
    ds=model.program.declarations
    ps={d.name:d for d in ds if isinstance(d,ProductDecl)}
    f=next(d for d in ds if isinstance(d,FunctionDecl) and d.name==function)
    sp,ip=f.params;st,it=ps[sp.ty.name],ps[ip.ty.name]
    root=f.expression if f.expression is not None else f.guards[0].value
    call_for=dict(zip(g.nodes,root.args));reads={n:(s,i) for n,s,i in g.reads}
    reserved={d.name for d in ds}|{v.name for d in ds if isinstance(d,SumDecl) for v in d.variants}
    # Avoid collision with even unused original identifiers/parameters.
    reserved|={p.name for d in ds if isinstance(d,FunctionDecl) for p in d.params}
    all_inputs=tuple(x.name for x in it.fields)
    chosen=[];covered=set()
    for i,nodes in enumerate(parts):
        names=set(nodes)
        if any(path[0] not in names for n in nodes for path in reads[n][0]):
            raise Unsupported('mixed open group')
        used={path[0] for n in nodes for path in reads[n][1]}
        if not used:raise Unsupported('mixed constant-only group not yet supported')
        projected_inputs=tuple(x for x in it.fields if x.name in used)
        projected_state=tuple(x for x in st.fields if x.name in names)
        # Names deterministic for certificate reconstruction. All original
        # definitions retained unchanged, even if unused by this projection.
        j=i
        while True:
            sn,in_,fn=f'GlyphPartState{j}',f'GlyphPartInput{j}',f'glyph_part_step{j}'
            if not {sn,in_,fn}&reserved:break
            j+=len(parts)
        reserved.update((sn,in_,fn))
        expr=CallExpr(NameExpr(sn),tuple(call_for[n] for n in nodes))
        suffix='\n'+product(sn,projected_state)+'\n'+product(in_,projected_inputs)+'\n'
        suffix+=f'>{fn}({sp.name}:{sn},{ip.name}:{in_}):{sn}\n  _ >> {expression(expr)}\n'
        from .assembly_frontend import parse_compilation_model
        projected=parse_compilation_model(model.preprocess.source+suffix)
        pds=projected.program.declarations
        # Verify the transformation itself, not just the backend's proof of
        # an unrelated generated program.
        if tuple(pds[:-3])!=tuple(ds):raise Unsupported('projection changed original AST')
        a,b,c=pds[-3:]
        if not isinstance(a,ProductDecl) or a.name!=sn or a.fields!=projected_state or not isinstance(b,ProductDecl) or b.name!=in_ or b.fields!=projected_inputs:
            raise Unsupported('projection product mismatch')
        if (not isinstance(c,FunctionDecl) or c.name!=fn or c.params!=(Param(sp.name,TypeRef(sn)),Param(ip.name,TypeRef(in_))) or c.return_type!=TypeRef(sn)
                or c.expression is not None or len(c.guards)!=1 or c.guards[0].condition is not None or c.guards[0].value!=expr):
            raise Unsupported('projection AST mismatch')
        dispatch=prepare_graph(projected,fn,{n:specs[n] for n in nodes},_allow_mixed=False)
        chosen.append(Part(nodes,tuple(x.name for x in projected_inputs),fn,dispatch));covered|=used
    if covered!=set(all_inputs):raise Unsupported('mixed unused external input')
    return MixedPlan(function,g,all_inputs,tuple(chosen),canonical(specs))


def verify_mixed(model,cert):
    if type(cert) is not dict or type(cert.get('graph')) is not dict or type(cert['graph'].get('function')) is not str:raise Unsupported('mixed certificate shape')
    fresh=prepare_mixed(model,cert['graph']['function'],cert.get('observation_contract'))
    if canonical(fresh.certificate())!=canonical(cert):raise Unsupported('mixed certificate mismatch')
    return fresh


def run_mixed(p,config,*,_runners=None,multi_executor="reference",cache_dir=None):
    from .verified_observation_assertions import fields
    from .verified_dependency_graph import run_graph
    fields(config,['format','components','scenarios'])
    if config['format']!='glyph.verified-mixed-partition.scenarios.v1' or canonical(config['components'])!=p.specs_json or type(config['scenarios']) is not list or not 1<=len(config['scenarios'])<=256:
        raise ValueError('mixed scenario format/contract')
    names=set();total=0
    for s in config['scenarios']:
        fields(s,['name','ticks','initial_state','initial_input','events','assertions'])
        if type(s['name']) is not str or not s['name'] or s['name'] in names:raise ValueError('mixed scenario identity')
        names.add(s['name'])
        fields(s['initial_state'],p.graph.nodes);fields(s['initial_input'],p.input_fields);fields(s['assertions'],p.graph.nodes)
        if any(type(v) is not dict for v in s['initial_input'].values()):raise ValueError('mixed nested input')
        if type(s['ticks']) is not int or not 0<=s['ticks']<=MAX_TICKS or type(s['events']) is not list or len(s['events'])>MAX_EVENTS:raise ValueError('mixed horizon/events')
        total+=len(s['events'])
        if total>200000:raise ValueError('mixed batch event budget')
        last=-1
        for e in s['events']:
            fields(e,['tick','set']);t=e['tick'];patch=e['set']
            if type(t) is not int or not last<t<s['ticks'] or type(patch) is not dict or not patch or not set(patch)<=set(p.input_fields):raise ValueError('mixed event order/patch')
            last=t
            for k,ch in patch.items():
                if type(ch) is not dict or not ch or not set(ch)<=s['initial_input'][k].keys():raise ValueError('mixed nested patch')
    out=[{'name':s['name'],'ticks':s['ticks'],'last_state':{},'observations':{},'assertions':{}} for s in config['scenarios']]
    passed=True;details=[];start=time.perf_counter();native_ms=build_ms=0.;native_processes=0
    for i,part in enumerate(p.parts):
        cs=[]
        for s in config['scenarios']:
            row={k:s[k] for k in ('name','ticks')}
            for k in ('initial_state','assertions'):row[k]={n:s[k][n] for n in part.nodes}
            row['initial_input']={n:s['initial_input'][n] for n in part.inputs}
            row['events']=[]
            for e in s['events']:
                patch={n:v for n,v in e['set'].items() if n in part.inputs}
                if patch:row['events'].append({'tick':e['tick'],'set':patch})
            cs.append(row)
        child={'format':'glyph.verified-graph.scenarios.v1','components':{n:config['components'][n] for n in part.nodes},'scenarios':cs}
        ans=run_graph(part.dispatch,child,multi_executor=multi_executor,cache_dir=cache_dir) if _runners is None else _runners[i](child)
        passed &= ans['all_pass']
        if len(ans['scenarios'])!=len(out):raise AssertionError('mixed result cardinality')
        for a,b in zip(out,ans['scenarios']):
            if a['name']!=b['name'] or a['ticks']!=b['ticks']:raise AssertionError('mixed result identity')
            for k in ('last_state','observations','assertions'):
                fields(b[k],part.nodes)
                if a[k].keys()&b[k].keys():raise AssertionError('mixed duplicate result')
                a[k].update(b[k])
        native_ms+=ans.get('native_execution_ms',0.);build_ms+=ans.get('build_ms',0.);native_processes+=ans.get('native_process_count',0)
        details.append({'nodes':part.nodes,'backend':part.dispatch.backend,'reference_execution_ms':ans.get('reference_execution_ms',0.),
                        'native_execution_ms':ans.get('native_execution_ms',0.),'build_ms':ans.get('build_ms',0.),
                        'selected_executor':ans.get('selected_executor','reference'),'executor_reason':ans.get('executor_reason')})
    for a in out:
        for k in ('last_state','observations','assertions'):fields(a[k],p.graph.nodes)
    return {'format':'glyph.verified-mixed-partition.results.v1','source_sha256':p.graph.source_sha256,
            'function':p.function,'all_pass':passed,'scenarios':out,'parts':details,
            'build_ms':build_ms,'native_process_count':native_processes,'native_execution_ms':native_ms,'reference_execution_ms':sum(x['reference_execution_ms'] for x in details),'wall_execution_ms':(time.perf_counter()-start)*1000}


class MixedSession:
    """Persistent exact child plans/powers, with immutable source contracts.
    No final-result cache; every batch and event sequence is revalidated.
    """
    def __init__(self,plan,*,multi_executor="reference",cache_dir=None):
        from contextlib import ExitStack
        from .verified_dependency_graph import run_graph
        from .verified_joint_affine import JointSession,PartitionedSession
        from .verified_multi_control import MultiControlSession,MultiAutoSession
        if multi_executor not in ("reference","native-tick","auto") or cache_dir is not None and multi_executor=="reference":raise ValueError("mixed multi executor")
        if not isinstance(plan,MixedPlan):raise ValueError('mixed session plan')
        self.plan=plan;self._stack=ExitStack();self._runners=[]
        try:
            for part in plan.parts:
                d=part.dispatch
                S={'multi-control':MultiControlSession,'joint-affine':JointSession,
                   'joint-partitioned':PartitionedSession,'semantic-affine':PartitionedSession}.get(d.backend)
                if S is None:
                    self._runners.append(lambda c,d=d:run_graph(d,c))
                    continue
                session=self._stack.enter_context(MultiAutoSession(d.plan,executor=multi_executor,cache_dir=cache_dir) if d.backend=='multi-control' and multi_executor!='reference' else S(d.plan))
                def runner(c,d=d,session=session):
                    return session.run({**c,'format':f'glyph.verified-{d.backend}.scenarios.v1'})
                self._runners.append(runner)
        except BaseException:self.close();raise
    def run(self,config):
        if self._stack is None:raise ValueError('mixed session closed')
        r=run_mixed(self.plan,config,_runners=self._runners);r['reused_prepared_session']=True;return r
    def close(self):
        if self._stack is not None:self._stack.close();self._stack=None;self._runners.clear()
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()
