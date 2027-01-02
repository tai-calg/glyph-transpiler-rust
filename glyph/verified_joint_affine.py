"""Symbolic composition primitive for a jointly affine source graph.

This core only renumbers/substitutes direct Boolean wires in canonical
algebraic normal form. It does not by itself certify a top-level source
graph or admit feedback. A later source verifier must bind each mapping
to the old-state/external leaf paths and validate the resulting ANF.
"""
from .verified_affine import set_bits
from .verified_region import Unsupported
MAX_GLOBAL_WIDTH=4096
MAX_LOCAL_WIDTH=256
MAX_TERMS=32768
def substitute_anf(rows,mapping,width):
    """Substitute variable i by global variable mapping[i].

    Boolean monomials are bit masks; multiplication is mask union because
    x*x=x, and addition is symmetric difference because x+x=0 over GF(2).
    Aliased input wires therefore simplify exactly, including constants
    and cancellation of nonlinear terms. Never assume independent wires.
    """
    if type(width) is not int or not 1<=width<=MAX_GLOBAL_WIDTH or type(mapping) not in (tuple,list) or not 1<=len(mapping)<=MAX_LOCAL_WIDTH or any(type(i) is not int or not 0<=i<width for i in mapping):
        raise Unsupported('joint affine substitution dimensions')
    if type(rows) not in (tuple,list) or len(rows)>128:raise Unsupported('joint affine row budget')
    result=[];terms=0
    for row in rows:
        if type(row) not in (tuple,list,frozenset,set) or len(row)>MAX_TERMS:raise Unsupported('joint affine row')
        if any(type(x) is not int for x in row) or len(set(row))!=len(row):raise Unsupported('noncanonical monomial')
        out=set()
        for monomial in row:
            if type(monomial) is not int or not 0<=monomial<1<<len(mapping):raise Unsupported('joint affine monomial')
            wire=0
            for i in set_bits(monomial):wire|=1<<mapping[i]
            if wire in out:out.remove(wire)
            else:out.add(wire)
        terms+=len(out)
        if terms>MAX_TERMS:raise Unsupported('joint affine term budget')
        result.append(frozenset(out))
    return tuple(result)
def evaluate_anf(rows,values):
    return tuple(bool(sum((m&values)==m for m in row)%2) for row in rows)

from dataclasses import dataclass
import json
from .compiler import FunctionDecl,ProductDecl,CallExpr,NameExpr,FieldExpr
from .verified_finite import Type,B,IR
from .verified_affine import normalize_boolean,build_affine_from_anf,parse_queries,observe_affine,MAX_STATE_BITS,MAX_INPUT_BITS
from .pure_runtime import PureGlyphProgram

@dataclass(frozen=True)
class JointPlan:
    function:str
    graph:object
    state_groups:tuple
    input_groups:tuple
    locals:tuple
    affine:object
    specs_json:str
    def certificate(self):
        return {'mode':'verified_joint_affine_graph_v1','function':self.function,'graph':self.graph.certificate(),
                'state_groups':self.state_groups,'input_groups':self.input_groups,
                'locals':self.locals,'observation_contract':json.loads(self.specs_json),'joint':self.affine.certificate()}

def _flatten(groups,value):
    if type(value) is not dict or set(value)!={k for k,_ in groups}:raise ValueError('joint nested product')
    result={}
    for top,leaves in groups:
        child=value[top]
        if type(child) is not dict or set(child)!=set(leaves) or any(type(x) is not bool for x in child.values()):
            raise ValueError('joint Boolean fields')
        result.update({f'{top}.{k}':child[k] for k in leaves})
    return result

def _unflatten(groups,value):
    if set(value)!={f'{top}.{k}' for top,leaves in groups for k in leaves}:raise ValueError('joint flat fields')
    return {top:{k:value[f'{top}.{k}'] for k in leaves} for top,leaves in groups}

def _prepare_joint_group(model,function,specs,g,nodes,*,raw=False,normal_cache=None):
    # Graph discovery is conservative. The exact local function ANFs and
    # direct leaf substitutions below, not graph reachability alone, prove
    # the global transition. Both acyclic and cyclic all-affine graphs can
    # be admitted; all remaining state nonlinearity is rejected.
    ds=model.program.declarations;ps={d.name:d for d in ds if isinstance(d,ProductDecl)}
    fs={d.name:d for d in ds if isinstance(d,FunctionDecl)};f=fs[function];sp,ip=f.params
    st,it=ps[sp.ty.name],ps[ip.ty.name];e=f.expression if f.expression is not None else f.guards[0].value
    if type(specs) is not dict or set(specs)!=set(nodes):raise Unsupported('joint observation contracts')
    if any(a not in nodes and b in nodes for a,b in g.edges):raise Unsupported('joint group is not closed')
    ir=IR(model)
    def groups(product):
        out=[]
        for field in product.fields:
            t=ir.ty(field.ty)
            if t.kind!='product' or any(x!=B for _,x in t.fields):raise Unsupported('joint flat Boolean child products')
            out.append((field.name,tuple(k for k,_ in t.fields)))
        return tuple(out)
    all_sg,all_ig=groups(st),groups(it);sg=tuple((k,v) for k,v in all_sg if k in nodes)
    # A complete external product read consumes all its leaves. Direct
    # leaf reads consume only that leaf. Selection follows original order.
    read=set()
    for dest,_,paths in g.reads:
        if dest not in nodes:continue
        for path in paths:
            if len(path)==1:read.update((path[0],x) for x in dict(all_ig)[path[0]])
            elif len(path)==2:read.add(path)
            else:raise Unsupported('joint external leaf path')
    ig=tuple((k,tuple(x for x in leaves if (k,x) in read)) for k,leaves in all_ig)
    ig=tuple((k,v) for k,v in ig if v)
    sn=tuple(f'{k}.{leaf}' for k,leaves in sg for leaf in leaves);inn=tuple(f'{k}.{leaf}' for k,leaves in ig for leaf in leaves)
    if raw:
        if not 1<=len(sn) or len(sn)+len(inn)>MAX_GLOBAL_WIDTH:raise Unsupported('global Boolean source graph variable budget')
    elif not 1<=len(sn)<=MAX_STATE_BITS or not 0<=len(inn)<=MAX_INPUT_BITS:raise Unsupported('joint SCC state/input width budget')
    sm={k:i for i,k in enumerate(sn)};im={k:len(sn)+i for i,k in enumerate(inn)}
    ns=Type('JointState','product',fields=tuple((k,B) for k in sn));ni=Type('JointInput','product',fields=tuple((k,B) for k in inn))
    used=set();rows=[];locals_=[];queries=[];memo={} if normal_cache is None else normal_cache
    for field,call in zip(st.fields,e.args):
        if field.name not in nodes:continue
        spec=specs[field.name]
        if type(spec) is not dict or set(spec)!={'backend','queries'} or spec['backend']!='affine' or type(spec['queries']) not in (list,tuple):
            raise Unsupported('joint all-affine observation contracts')
        fn=fs[call.callee.name]
        if fn.name not in memo:memo[fn.name]=normalize_boolean(model,fn.name,wide=raw)
        _,ls,li,polys=memo[fn.name]
        if ls.name!=field.ty.name or tuple(k for k,_ in ls.fields)!=dict(sg)[field.name]:raise Unsupported('joint child state type')
        mapping=[sm[f'{field.name}.{k}'] for k,_ in ls.fields];wires=[]
        arg=call.args[1]
        if isinstance(arg,FieldExpr) and arg.base==NameExpr(ip.name) and arg.field in dict(all_ig):
            # Direct whole external product is type-equivalent in ordinary
            # source and its field order matches the child formal input.
            if dict(all_ig)[arg.field]!=tuple(k for k,_ in li.fields) or next(x.ty for x in it.fields if x.name==arg.field)!=fn.params[1].ty:
                raise Unsupported('joint direct input type')
            args=tuple(FieldExpr(arg,k) for k,_ in li.fields)
        elif isinstance(arg,CallExpr) and arg.callee==NameExpr(li.name) and len(arg.args)==len(li.fields):args=arg.args
        else:raise Unsupported('joint direct leaf input constructor')
        for (name,_),wire in zip(li.fields,args):
            if not isinstance(wire,FieldExpr) or not isinstance(wire.base,FieldExpr):raise Unsupported('joint input must be direct old-state/external Boolean leaf')
            key=f'{wire.base.field}.{wire.field}'
            if wire.base.base==NameExpr(sp.name) and key in sm:idx=sm[key];origin='state'
            elif wire.base.base==NameExpr(ip.name) and key in im:idx=im[key];origin='external';used.add(key)
            else:raise Unsupported('joint unproved wire')
            mapping.append(idx);wires.append((name,origin,key))
        out=substitute_anf(polys,mapping,len(sn)+len(inn));rows.extend(out)
        locals_.append({'field':field.name,'function':fn.name,'state_fields':[k for k,_ in ls.fields],
                        'input_fields':[k for k,_ in li.fields],'anf_rows':[sorted(x) for x in polys],
                        'wires':wires,'global_indices':mapping})
        for q in parse_queries(ls,spec['queries']):
            queries.append({'name':f'{field.name}.{q.name}','fields':[f'{field.name}.{k}' for i,(k,_) in enumerate(ls.fields) if q.mask>>i&1],'value':q.value})
    if used!=set(inn):raise Unsupported('joint external leaf coverage')
    if sum(map(len,rows))>MAX_TERMS:raise Unsupported('global composed ANF term budget')
    if raw:return RawJoint(function,g,sg,ig,tuple(locals_),tuple(rows),tuple(queries),json.dumps(specs,sort_keys=True,separators=(',',':'),allow_nan=False))
    # Independent original complete source invocation, not generated
    # surrogate input or child-level samples. The source ANFs and direct
    # substitution above establish exact symbolic equivalence for all inputs.
    ref=PureGlyphProgram(model)
    def reference(x,u):
        state={k:{leaf:False for leaf in leaves} for k,leaves in all_sg};external={k:{leaf:False for leaf in leaves} for k,leaves in all_ig}
        for k,v in _unflatten(sg,dict(zip(sn,x))).items():state[k].update(v)
        for k,v in _unflatten(ig,dict(zip(inn,u))).items():external[k].update(v)
        actual=ref.invoke(function,{sp.name:state,ip.name:external})
        return tuple(actual[top][leaf] for top,leaves in sg for leaf in leaves)
    p=build_affine_from_anf(model,function,ns,ni,tuple(rows),queries,reference)
    return JointPlan(function,g,sg,ig,tuple(locals_),p,json.dumps(specs,sort_keys=True,separators=(',',':'),allow_nan=False))

@dataclass(frozen=True)
class RawJoint:
    function:str
    graph:object
    state_groups:tuple
    input_groups:tuple
    locals:tuple
    rows:tuple
    queries:tuple
    specs_json:str

def extract_global_anf(model,function,specs):
    from .verified_dependency_graph import discover
    g=discover(model,function)
    raw=_prepare_joint_group(model,function,specs,g,g.nodes,raw=True)
    expected={(f.name,k) for f in next(d for d in model.program.declarations if isinstance(d,ProductDecl) and d.name==next(d for d in model.program.declarations if isinstance(d,FunctionDecl) and d.name==function).params[1].ty.name).fields
              for k,_ in IR(model).ty(f.ty).fields}
    if expected!={(k,v) for k,leaves in raw.input_groups for v in leaves}:raise Unsupported('global raw input coverage')
    return raw

def prepare_joint(model,function,specs):
    from .verified_dependency_graph import discover
    g=discover(model,function)
    p=_prepare_joint_group(model,function,specs,g,g.nodes)
    _check_external_coverage(model,function,[p])
    return p

def _check_external_coverage(model,function,plans):
    fn=next(d for d in model.program.declarations if isinstance(d,FunctionDecl) and d.name==function)
    ps={d.name:d for d in model.program.declarations if isinstance(d,ProductDecl)};ir=IR(model)
    expected={(f.name,k) for f in ps[fn.params[1].ty.name].fields for k,_ in ir.ty(f.ty).fields}
    used={(k,v) for p in plans for k,leaves in p.input_groups for v in leaves}
    if used!=expected:raise Unsupported('joint full external leaf coverage')

def verify_joint(model,cert):
    if type(cert) is not dict or type(cert.get('function')) is not str:raise Unsupported('joint certificate structure')
    p=prepare_joint(model,cert['function'],cert.get('observation_contract'))
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canonical(p.certificate())!=canonical(cert):raise Unsupported('joint source certificate mismatch')
    return p

def observe_joint(p,state,input_,ticks,events,*,engine='jump'):
    flat=observe_affine(p.affine,_flatten(p.state_groups,state),_flatten(p.input_groups,input_),ticks,
                        [(t,_flatten(p.input_groups,v)) for t,v in events],engine=engine)
    return _result(p,flat)
def _result(p,flat):
    observations={k:{'queries':{}} for k,_ in p.state_groups}
    for name,values in flat['queries'].items():
        top,q=name.split('.',1);observations[top]['queries'][q]=values
    return {'last_state':_unflatten(p.state_groups,flat['last_state']),'observations':observations}

def prepare_joint_batch_config(p,config):
    from .verified_observation_assertions import fields
    fields(config,['format','components','scenarios'])
    if config['format']!='glyph.verified-joint-affine.scenarios.v1' or type(config['scenarios']) is not list or not 1<=len(config['scenarios'])<=256:
        raise ValueError('joint scenario format/budget')
    if json.dumps(config['components'],sort_keys=True,separators=(',',':'),allow_nan=False)!=p.specs_json:
        raise ValueError('joint observation contract changed')
    ig=dict(p.input_groups);sg=dict(p.state_groups);sc=[]
    for s in config['scenarios']:
        fields(s,['name','ticks','initial_state','initial_input','events','assertions']);fields(s['assertions'],sg)
        if type(s['events']) is not list:raise ValueError('joint events')
        ev=[]
        for e in s['events']:
            fields(e,['tick','set']);patch=e['set']
            if type(patch) is not dict or not patch or not set(patch)<=ig.keys():raise ValueError('joint patch')
            flat={}
            for top,change in patch.items():
                if type(change) is not dict or not change or not set(change)<=set(ig[top]) or any(type(v) is not bool for v in change.values()):raise ValueError('joint nested patch')
                flat.update({f'{top}.{k}':v for k,v in change.items()})
            ev.append({'tick':e['tick'],'set':flat})
        assertions=[]
        for top,group in s['assertions'].items():
            if type(group) is not list:raise ValueError('joint assertion list')
            for a in group:
                if type(a) is not dict or type(a.get('name')) is not str or not a['name']:raise ValueError('joint assertion name')
                row={**a,'name':f'{top}.{a["name"]}'}
                for key in ('query','field'):
                    if key in row:
                        if type(row[key]) is not str:raise ValueError('joint assertion target')
                        row[key]=f'{top}.{row[key]}'
                assertions.append(row)
        sc.append({'name':s['name'],'ticks':s['ticks'],'initial_state':_flatten(p.state_groups,s['initial_state']),
                   'initial_input':_flatten(p.input_groups,s['initial_input']),'events':ev,'assertions':assertions})
    return {'format':'glyph.verified-affine.scenarios.v1','scenarios':sc}

def finish_joint_result(p,result,executor,build=0.,hit=False):
    sg=dict(p.state_groups);scenarios=[]
    for s in result['scenarios']:
        checks={top:[] for top in sg}
        for a in s['assertions']:
            top,name=a['name'].split('.',1);row={**a,'name':name}
            for key in ('query','field'):
                if key in row:row[key]=row[key].split('.',1)[1]
            checks[top].append(row)
        scenarios.append({'name':s['name'],'ticks':s['ticks'],**_result(p,s),'assertions':checks,'input_bytes':s['input_bytes']})
    result.update(format='glyph.verified-joint-affine.results.v1',scenarios=scenarios,build_ms=build,native_cache_hit=hit,executor=executor,
                  state_bits=len(p.affine.state.fields),input_bits=len(p.affine.input.fields),control_fields=[p.affine.input.fields[i][0] for i in p.affine.controls])
    return result

def run_joint(p,config,*,executor='reference',engine='auto',cache_dir=None,_power_cache=None,_native_session=None):
    import tempfile,time
    from pathlib import Path
    from .verified_sim_cli import affine_batch
    from .verified_affine_native import render
    from .verified_compile_cache import compile_native
    if executor not in ('reference','native') or engine not in ('auto','jump','tick') or executor=='reference' and cache_dir is not None:
        raise ValueError('joint executor/engine')
    child=prepare_joint_batch_config(p,config)
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);exe=None;build=0.;hit=False
        if executor=='native':
            if _native_session is not None:
                if _native_session.plan is not p or _native_session.exe is None:raise ValueError('joint session source mismatch')
                exe=_native_session.exe;hit=True
            else:
                src=root/'sim.cpp';src.write_text(render(p.affine));t=time.perf_counter();exe,hit=compile_native(src,root/'sim',cache_dir);build=(time.perf_counter()-t)*1000
        result=affine_batch(p.affine,child,exe,root,engine,reference=executor=='reference',power_cache=_power_cache)
    return finish_joint_result(p,result,executor,build,hit)

class JointSession:
    """Reuse the verified source plan, matrix powers and optional native
    binary across independently validated scenario batches."""
    def __init__(self,plan,*,executor='reference',cache_dir=None):
        import tempfile,shutil,time
        from pathlib import Path
        from .verified_affine_native import render
        from .verified_compile_cache import compile_native
        if not isinstance(plan,JointPlan) or executor not in ('reference','native') or executor=='reference' and cache_dir is not None:
            raise ValueError('joint session plan/executor')
        self.plan=plan;self.executor=executor;self._root=tempfile.TemporaryDirectory(prefix='glyph-joint-session-');self.exe=None;self._powers={};self.build_ms=0.
        try:
            if executor=='native':
                root=Path(self._root.name);src=root/'sim.cpp';self.exe=root/'sim';t=time.perf_counter();src.write_text(render(plan.affine))
                binary,_=compile_native(src,self.exe,cache_dir)
                if binary!=self.exe:shutil.copy2(binary,self.exe)
                self.build_ms=(time.perf_counter()-t)*1000
        except BaseException:self.close();raise
    def run(self,config,*,engine='auto'):
        if self._root is None:raise ValueError('joint session closed')
        r=run_joint(self.plan,config,executor=self.executor,engine=engine,_power_cache=self._powers,
                    _native_session=self if self.executor=='native' else None)
        r['reused_prepared_session']=True;return r
    def close(self):
        if self._root is not None:self._root.cleanup();self._root=None;self.exe=None;self._powers.clear()
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()

def weak_components(nodes,edges):
    """Closed components of the conservative old-state-read graph."""
    pending=set(nodes);adj={n:set() for n in nodes}
    for a,b in edges:adj[a].add(b);adj[b].add(a)
    out=[]
    for n in nodes:
        if n not in pending:continue
        seen={n};todo=[n]
        while todo:
            v=todo.pop()
            for w in adj[v]-seen:seen.add(w);todo.append(w)
        pending-=seen;out.append(tuple(x for x in nodes if x in seen))
    if pending:raise AssertionError('joint component coverage')
    return tuple(out)

@dataclass(frozen=True)
class PartitionedJointPlan:
    function:str
    graph:object
    state_groups:tuple
    input_groups:tuple
    blocks:tuple
    specs_json:str
    def certificate(self):
        return {'mode':'verified_partitioned_joint_affine_v1','function':self.function,'graph':self.graph.certificate(),
                'observation_contract':json.loads(self.specs_json),'blocks':[p.certificate() for p in self.blocks]}

def prepare_partitioned(model,function,specs):
    from .verified_dependency_graph import discover
    g=discover(model,function)
    if type(specs) is not dict or set(specs)!=set(g.nodes):raise Unsupported('partitioned joint contracts')
    parts=weak_components(g.nodes,g.edges)
    if len(parts)<2:raise Unsupported('no independent joint affine components')
    normal_cache={};blocks=tuple(_prepare_joint_group(model,function,{k:specs[k] for k in part},g,part,normal_cache=normal_cache) for part in parts)
    _check_external_coverage(model,function,blocks)
    ps={d.name:d for d in model.program.declarations if isinstance(d,ProductDecl)};fn=next(d for d in model.program.declarations if isinstance(d,FunctionDecl) and d.name==function)
    ir=IR(model)
    def groups(ty):return tuple((f.name,tuple(k for k,_ in ir.ty(f.ty).fields)) for f in ps[ty.name].fields)
    return PartitionedJointPlan(function,g,groups(fn.params[0].ty),groups(fn.params[1].ty),blocks,
                                json.dumps(specs,sort_keys=True,separators=(',',':'),allow_nan=False))

def verify_partitioned(model,cert):
    if type(cert) is not dict or type(cert.get('function')) is not str:raise Unsupported('partitioned certificate shape')
    fresh=prepare_partitioned(model,cert['function'],cert.get('observation_contract'))
    compact=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if compact(fresh.certificate())!=compact(cert):raise Unsupported('partitioned joint certificate mismatch')
    return fresh

def _project(groups,value):
    return {k:{leaf:value[k][leaf] for leaf in leaves} for k,leaves in groups}

def run_partitioned(p,config,*,executor='reference',engine='auto',cache_dir=None,_multi_session=None,_power_cache=None):
    from .verified_observation_assertions import fields
    from .verified_region import MAX_EVENTS,MAX_TICKS
    fields(config,['format','components','scenarios'])
    backend='semantic-affine' if isinstance(p,SemanticJointPlan) else 'joint-partitioned'
    if config['format']!=f'glyph.verified-{backend}.scenarios.v1' or type(config['scenarios']) is not list or not 1<=len(config['scenarios'])<=256:
        raise ValueError('partitioned scenario format')
    if json.dumps(config['components'],sort_keys=True,separators=(',',':'),allow_nan=False)!=p.specs_json:raise ValueError('partitioned observation contracts changed')
    seen=set();total=0
    # Validate global event order BEFORE routing, since otherwise duplicate
    # ticks on disjoint groups might go undetected.
    for s in config['scenarios']:
        fields(s,['name','ticks','initial_state','initial_input','events','assertions'])
        if type(s['name']) is not str or not s['name'] or s['name'] in seen:raise ValueError('partitioned scenario identity')
        seen.add(s['name']);_flatten(p.state_groups,s['initial_state']);_flatten(p.input_groups,s['initial_input'])
        fields(s['assertions'],[k for k,_ in p.state_groups])
        all_specs=json.loads(p.specs_json)
        state_fields=dict(p.state_groups)
        for top,group in s['assertions'].items():
            names=set()
            if type(group) is not list or len(group)>128:raise ValueError('partitioned assertion group')
            for a in group:
                if type(a) is not dict or type(a.get('name')) is not str or not a['name'] or a['name'] in names:raise ValueError('partitioned assertion identity')
                names.add(a['name'])
                if a.get('kind')=='final':
                    fields(a,['name','kind','field','value'])
                    if type(a.get('field')) is not str or a['field'] not in state_fields[top] or type(a['value']) is not bool:raise ValueError('partitioned assertion field')
                elif a.get('kind') in ('query_never','query_eventually','query_always'):
                    fields(a,['name','kind','query'])
                    if type(a.get('query')) is not str or a['query'] not in {q['name'] for q in all_specs[top]['queries']}:raise ValueError('partitioned assertion query')
                else:raise ValueError('partitioned assertion kind')
        if type(s['ticks']) is not int or not 0<=s['ticks']<=MAX_TICKS or type(s['events']) is not list or len(s['events'])>MAX_EVENTS:
            raise ValueError('partitioned horizon/events')
        total+=len(s['events'])
        if total>200000:raise ValueError('partitioned event budget')
        ig=dict(p.input_groups);prev=-1
        for e in s['events']:
            fields(e,['tick','set']);t=e['tick'];patch=e['set']
            if type(t) is not int or not prev<t<s['ticks'] or type(patch) is not dict or not patch or not set(patch)<=ig.keys():raise ValueError('partitioned event order/patch')
            prev=t
            for k,changes in patch.items():
                if type(changes) is not dict or not changes or not set(changes)<=set(ig[k]) or any(type(v) is not bool for v in changes.values()):raise ValueError('partitioned patch fields')
    out=[{'name':s['name'],'ticks':s['ticks'],'last_state':{},'observations':{},'assertions':{},'input_bytes':0} for s in config['scenarios']]
    result={'format':f'glyph.verified-{backend}.results.v1','function':p.function,'source_sha256':p.graph.source_sha256,
            'all_pass':True,'scenarios':out,'native_execution_ms':0.,'reference_execution_ms':0.,'native_process_count':0,'build_ms':0.,'executor':executor,'blocks':[]}
    shared_power_cache={} if _power_cache is None else _power_cache;jobs=[]
    for block in p.blocks:
        gi=dict(block.input_groups);gs=dict(block.state_groups);bspec=json.loads(block.specs_json);sc=[]
        for s in config['scenarios']:
            events=[]
            for e in s['events']:
                patch={k:{leaf:v for leaf,v in change.items() if leaf in gi[k]} for k,change in e['set'].items() if k in gi}
                patch={k:v for k,v in patch.items() if v}
                if patch:events.append({'tick':e['tick'],'set':patch})
            sc.append({'name':s['name'],'ticks':s['ticks'],'initial_state':_project(block.state_groups,s['initial_state']),
                       'initial_input':_project(block.input_groups,s['initial_input']),'events':events,
                       'assertions':{k:[a for a in s['assertions'][k] if (a['kind']=='final' and a['field'] in gs[k]) or (a['kind']!='final' and a['query'] in {q['name'] for q in bspec[k]['queries']})] for k,_ in block.state_groups}})
        jobs.append((block,{'format':'glyph.verified-joint-affine.scenarios.v1','components':json.loads(block.specs_json),'scenarios':sc}))
    from .verified_affine_multi import MultiAffineSession,MAX_BLOCKS
    if executor=='native' and len(jobs)<=MAX_BLOCKS:
        from .verified_sim_cli import prepare_affine_batch,finish_affine_batch
        packed=[prepare_affine_batch(b.affine,prepare_joint_batch_config(b,c))[0] for b,c in jobs]
        if _multi_session is None:
            with MultiAffineSession([b.affine for b,c in jobs],cache_dir) as session:
                observed,elapsed,bytes_=session.run_items(packed,engine);build=session.build_ms;hit=session.cache_hit
        else:
            if len(_multi_session.plans)!=len(jobs) or any(a is not b.affine for a,(b,_) in zip(_multi_session.plans,jobs)):raise ValueError('multi session block mismatch')
            observed,elapsed,bytes_=_multi_session.run_items(packed,engine);build=0.;hit=True
        block_results=[finish_joint_result(b,finish_affine_batch(b.affine,items,obs,0.),executor) for (b,_),items,obs in zip(jobs,packed,observed)]
        result['multi_native']=True;result['packed_input_bytes']=bytes_
    else:
        block_results=[run_joint(block,cfg,executor=executor,engine=engine,cache_dir=cache_dir,_power_cache=shared_power_cache) for block,cfg in jobs]
    for (block,_),r in zip(jobs,block_results):
        result['all_pass']&=r['all_pass']
        for k in ('native_execution_ms','reference_execution_ms','native_process_count','build_ms'):result[k]+=r[k]
        result['blocks'].append({'children':[k for k,_ in block.state_groups],'state_bits':r['state_bits'],'input_bits':r['input_bits'],'control_fields':r['control_fields']})
        for row,s in zip(out,r['scenarios']):
            if row['name']!=s['name'] or row['ticks']!=s['ticks']:raise AssertionError('partitioned result identity')
            for top,leaves in s['last_state'].items():
                dst=row['last_state'].setdefault(top,{})
                if set(dst)&set(leaves):raise AssertionError('duplicate partitioned state owner')
                dst.update(leaves)
            for top,obs in s['observations'].items():
                dst=row['observations'].setdefault(top,{'queries':{}})['queries']
                if set(dst)&set(obs['queries']):raise AssertionError('duplicate partitioned query owner')
                dst.update(obs['queries'])
            for top,checks in s['assertions'].items():row['assertions'].setdefault(top,[]).extend(checks)
            row['input_bytes']+=s['input_bytes']
    if result.get('multi_native'):
        result['native_process_count']=1;result['native_execution_ms']=elapsed*1000;result['build_ms']=build;result['native_cache_hit']=hit
    for row,source in zip(out,config['scenarios']):
        if isinstance(p,SemanticJointPlan) and p.cross_queries:
            import time
            from .verified_cross_parity import observe_cross
            t=time.perf_counter();cross,diagnostic=observe_cross(p,source);elapsed_cross=(time.perf_counter()-t)*1000
            result['cross_observation_ms']=result.get('cross_observation_ms',0.)+elapsed_cross
            result['reference_execution_ms']+=elapsed_cross;row['cross_diagnostic']=diagnostic
            for name,values in cross.items():
                top,query=name.split('.',1);dst=row['observations'].setdefault(top,{'queries':{}})['queries']
                if query in dst:raise AssertionError('duplicate cross query owner')
                dst[query]=values
                for a in source['assertions'][top]:
                    if a.get('query')!=query:continue
                    kind=a['kind'];passed=values['first_hit'] is None if kind=='query_never' else values['first_hit'] is not None if kind=='query_eventually' else values['first_miss'] is None
                    row['assertions'].setdefault(top,[]).append({**a,'passed':passed,**values});result['all_pass']&=passed
        _flatten(p.state_groups,row['last_state'])
        for top,group in source['assertions'].items():
            checks=row['assertions'].setdefault(top,[]);by_name={x['name']:x for x in checks}
            if len(checks)!=len(by_name) or set(by_name)!={x['name'] for x in group}:raise AssertionError('partitioned assertion coverage')
            row['assertions'][top]=[by_name[x['name']] for x in group]
        expected=json.loads(p.specs_json)
        for top,spec in expected.items():
            obs=row['observations'].get(top,{}).get('queries',{})
            if set(obs)!={q['name'] for q in spec['queries']}:raise AssertionError('partitioned query coverage')
    return result

@dataclass(frozen=True)
class SemanticJointPlan:
    function:str
    graph:object
    state_groups:tuple
    input_groups:tuple
    blocks:tuple
    specs_json:str
    raw:RawJoint
    state_edges:tuple
    observation_edges:tuple
    cross_queries:tuple
    def certificate(self):
        return {'mode':'verified_semantic_joint_affine_v1','function':self.function,'graph':self.graph.certificate(),
                'observation_contract':json.loads(self.specs_json),'locals':self.raw.locals,
                'global_state_groups':self.state_groups,'global_input_groups':self.input_groups,
                'global_anf_rows':[sorted(row) for row in self.raw.rows],
                'state_edges':self.state_edges,'observation_edges':self.observation_edges,'cross_queries':self.cross_queries,
                'blocks':[p.certificate() for p in self.blocks]}

def prepare_semantic(model,function,specs):
    """Partition actual nonzero global ANF dependencies (plus observations).
    This can separate aliases/cancelled edges that the syntactic graph
    conservatively connected, including fields within one child product.
    """
    raw=extract_global_anf(model,function,specs);sg,ig=raw.state_groups,raw.input_groups
    sn=tuple(f'{k}.{leaf}' for k,leaves in sg for leaf in leaves);inn=tuple(f'{k}.{leaf}' for k,leaves in ig for leaf in leaves)
    n=len(sn);sm={k:i for i,k in enumerate(sn)}
    state_edges=set();observation_edges=set()
    for i,row in enumerate(raw.rows):
        for term in row:
            for j in set_bits(term&((1<<n)-1)):state_edges.add((j,i))
    cross=[]
    # Exact state connectivity via union/find; maintain state and distinct
    # external-bit budgets incrementally, not a full graph traversal for
    # each parity query. Query co-location is optional and deterministic.
    parent=list(range(n));sizes=[1]*n;external_masks=[0]*n
    for i,row in enumerate(raw.rows):
        for term in row:external_masks[i]|=term>>n
    def find(i):
        while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
        return i
    def union(a,b):
        a=find(a);b=find(b)
        if a==b:return
        if sizes[a]<sizes[b] or sizes[a]==sizes[b] and a>b:a,b=b,a
        parent[b]=a;sizes[a]+=sizes[b];external_masks[a]|=external_masks[b]
    for a,b in sorted(state_edges):union(a,b)
    for i in range(n):
        if find(i)==i and (sizes[i]>MAX_STATE_BITS or external_masks[i].bit_count()>MAX_INPUT_BITS):
            raise Unsupported('semantic affine dependency block width budget')
    for q in raw.queries:
        bits=[sm[k] for k in q['fields']];roots={find(i) for i in bits};ex=0
        for r in roots:ex|=external_masks[r]
        if sum(sizes[r] for r in roots)<=MAX_STATE_BITS and ex.bit_count()<=MAX_INPUT_BITS:
            for j in bits[1:]:union(bits[0],j);observation_edges.add((bits[0],j))
        else:cross.append(q)
    groups={}
    for i in range(n):groups.setdefault(find(i),[]).append(i)
    parts=tuple(tuple(x) for x in groups.values());cross_names={q['name'] for q in cross}
    fn=next(d for d in model.program.declarations if isinstance(d,FunctionDecl) and d.name==function)
    sp,ip=(x.name for x in fn.params);ref=PureGlyphProgram(model);blocks=[]
    def select_groups(groups,selected):
        return tuple((k,tuple(v for v in leaves if f'{k}.{v}' in selected)) for k,leaves in groups if any(f'{k}.{v}' in selected for v in leaves))
    for part in parts:
        state=set(part);data=sorted({j-n for i in part for term in raw.rows[i] for j in set_bits(term) if j>=n})
        if len(part)>MAX_STATE_BITS or len(data)>MAX_INPUT_BITS:raise Unsupported('semantic affine block width budget')
        # Every monomial variable must be in its proven block or selected
        # external leaves. Nonlinear cross-state terms are never separated
        # just because their input coefficients are zero on sample values.
        renumber={j:i for i,j in enumerate(part)}
        renumber.update({n+j:len(part)+i for i,j in enumerate(data)})
        polys=[]
        for i in part:
            row=set()
            for term in raw.rows[i]:
                out=0
                for j in set_bits(term):
                    if j not in renumber:raise AssertionError('semantic block not closed')
                    out|=1<<renumber[j]
                if out in row:raise AssertionError('non-injective semantic renumber')
                row.add(out)
            polys.append(frozenset(row))
        names=tuple(sn[j] for j in part);inputs=tuple(inn[j] for j in data)
        bs=select_groups(sg,set(names));bi=select_groups(ig,set(inputs))
        block_queries=[];block_specs={k:{'backend':'affine','queries':[]} for k,_ in bs}
        for q in raw.queries:
            if q['name'] in cross_names:continue
            bits={sm[k] for k in q['fields']}
            if not bits&state:continue
            if not bits<=state:raise AssertionError('semantic parity observation split')
            block_queries.append(q);top,name=q['name'].split('.',1)
            block_specs[top]['queries'].append({'name':name,'fields':[k.split('.',1)[1] for k in q['fields']],'value':q['value']})
        st=Type('SemanticState','product',fields=tuple((k,B) for k in names));it=Type('SemanticInput','product',fields=tuple((k,B) for k in inputs))
        def reference(x,u,bs=bs,bi=bi,names=names,inputs=inputs):
            s={k:{v:False for v in leaves} for k,leaves in sg};e={k:{v:False for v in leaves} for k,leaves in ig}
            for k,v in _unflatten(bs,dict(zip(names,x))).items():s[k].update(v)
            for k,v in _unflatten(bi,dict(zip(inputs,u))).items():e[k].update(v)
            got=ref.invoke(function,{sp:s,ip:e})
            return tuple(got[k.split('.',1)[0]][k.split('.',1)[1]] for k in names)
        plan=build_affine_from_anf(model,function,st,it,tuple(polys),block_queries,reference)
        blocks.append(JointPlan(function,raw.graph,bs,bi,(),plan,json.dumps(block_specs,sort_keys=True,separators=(',',':'),allow_nan=False)))
    return SemanticJointPlan(function,raw.graph,sg,ig,tuple(blocks),raw.specs_json,raw,tuple(sorted(state_edges)),tuple(sorted(observation_edges)),tuple(cross))

def verify_semantic(model,cert):
    if type(cert) is not dict or type(cert.get('function')) is not str:raise Unsupported('semantic certificate shape')
    fresh=prepare_semantic(model,cert['function'],cert.get('observation_contract'))
    compact=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if compact(fresh.certificate())!=compact(cert):raise Unsupported('semantic affine certificate mismatch')
    return fresh


class PartitionedSession:
    """Reuse a verified semantic/structural partition and one native binary
    (up to MAX_BLOCKS), or a shared exact interpreted power cache."""
    def __init__(self,plan,*,executor='reference',cache_dir=None):
        from .verified_affine_multi import MultiAffineSession
        if not isinstance(plan,(PartitionedJointPlan,SemanticJointPlan)) or executor not in ('reference','native') or executor=='reference' and cache_dir is not None:
            raise ValueError('partitioned session plan/executor')
        self.plan=plan;self.executor=executor;self._active=True;self._powers={};self.native=None
        if executor=='native':self.native=MultiAffineSession([b.affine for b in plan.blocks],cache_dir)
        self.build_ms=self.native.build_ms if self.native else 0.
    def run(self,config,*,engine='auto'):
        if not self._active:raise ValueError('partitioned session closed')
        r=run_partitioned(self.plan,config,executor=self.executor,engine=engine,_multi_session=self.native,_power_cache=self._powers)
        r['reused_prepared_session']=True;return r
    def close(self):
        if self._active:
            self._active=False;self._powers.clear()
            if self.native:self.native.close();self.native=None
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()
