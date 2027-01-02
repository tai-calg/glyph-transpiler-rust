"""Multiple independently proved finite roots driving affine data paths.

Each finite root reads only its own previous state and a held external
product. Each affine child reads its own previous state and explicitly
wired old-state Boolean outputs from any finite roots, and/or held Boolean
external leaves. Direct held Boolean product projections are admitted. Project each root's orbit to only the fields actually
consumed, find the exact minimal projected period, combine periods by LCM
within a bounded proof budget. No Cartesian state enumeration or feedback.
"""
from dataclasses import dataclass
from math import lcm
import json
from .compiler import FunctionDecl,ProductDecl,NameExpr,FieldExpr,CallExpr
from .verified_region import Unsupported,MAX_EVENTS,MAX_TICKS
from .verified_finite import prepare_finite,observe_finite,B
from .verified_affine import prepare_affine
from .verified_coupled import controller_orbit
from .verified_periodic_affine import _observe_periodic_affine,MAX_ORBIT
from .verified_coupled_bank import DataChild
from .verified_boolean_wires import lower_wire,wire_leaves,evaluate_wire
MAX_ROOTS=8
MAX_CHILDREN=16

@dataclass(frozen=True)
class Root:
    field:str
    input_field:str
    plan:object
@dataclass(frozen=True)
class MultiControlPlan:
    function:str
    graph:object
    roots:tuple
    data:tuple
    external:tuple
    specs_json:str
    def certificate(self):
        return {'mode':'verified_multi_control_v1','function':self.function,'graph':self.graph.certificate(),
                'observation_contract':json.loads(self.specs_json),'external':self.external,
                'roots':[{'field':r.field,'input_field':r.input_field,'certificate':r.plan.certificate()} for r in self.roots],
                'data':[{'field':c.field,'wires':c.wires,'certificate':c.plan.certificate()} for c in self.data]}

def prepare_multi(model,function,specs,*,diagnostics='scalar'):
    from .verified_dependency_graph import discover
    g=discover(model,function);ds=model.program.declarations;ps={d.name:d for d in ds if isinstance(d,ProductDecl)}
    fs={d.name:d for d in ds if isinstance(d,FunctionDecl)}
    fn=fs[function];sp,ip=fn.params;st,it=ps[sp.ty.name],ps[ip.ty.name]
    e=fn.expression if fn.expression is not None else fn.guards[0].value
    if type(specs) is not dict or set(specs)!=set(g.nodes):raise Unsupported('multi-control observation contracts')
    entries=[]
    for field,call in zip(st.fields,e.args):
        spec=specs[field.name]
        if type(spec) is not dict or set(spec)!={'backend','queries'} or spec['backend'] not in ('finite','affine') or type(spec['queries']) not in (list,tuple):
            raise Unsupported('multi-control child contract')
        entries.append((field.name,fs[call.callee.name],call.args[1],spec))
    inputs={z.name:z.ty for z in it.fields};roots=[];root_inputs={};root_types={};root_leaves={};memo={}
    for name,f,arg,spec in entries:
        if spec['backend']!='finite':continue
        if not isinstance(arg,FieldExpr) or arg.base!=NameExpr(ip.name) or arg.field not in inputs or f.params[1].ty!=inputs[arg.field]:
            raise Unsupported('multi-control finite root must be closed with direct input')
        key=('finite',f.name,json.dumps(spec['queries'],sort_keys=True,separators=(',',':')))
        p=memo.get(key)
        if p is None:p=prepare_finite(model,f.name,spec['queries']);memo[key]=p
        if p.state.size>MAX_ORBIT:raise Unsupported('finite root orbit budget')
        if arg.field in root_inputs and root_inputs[arg.field]!=p.input:raise Unsupported('shared finite root input type mismatch')
        roots.append(Root(name,arg.field,p));root_inputs[arg.field]=p.input;root_types[name]=dict(p.state.fields);root_leaves[name]=tuple(k for k,_ in p.state.fields)
    if len(roots)>MAX_ROOTS:raise Unsupported('multi-control supports up to 8 closed finite roots')
    fields={}
    for top,ty in inputs.items():
        if top in root_inputs:continue
        prod=ps.get(ty.name)
        if prod is None or ty.args or any(z.ty.args or z.ty.name not in ('B','bool') or z.ty.name in ps for z in prod.fields):
            raise Unsupported('held external Boolean input')
        fields[top]=tuple(x.name for x in prod.fields)
    data=[];used=set()
    for name,f,arg,spec in entries:
        if spec['backend']!='affine':continue
        key=('affine',f.name,json.dumps(spec['queries'],sort_keys=True,separators=(',',':')))
        ap=memo.get(key)
        if ap is None:ap=prepare_affine(model,f.name,spec['queries'],diagnostics=diagnostics);memo[key]=ap
        if isinstance(arg,CallExpr) and arg.callee==NameExpr(ap.input.name) and len(arg.args)==len(ap.input.fields):
            wire_args=arg.args
        elif isinstance(arg,FieldExpr) and arg.base==NameExpr(ip.name) and inputs.get(arg.field)==f.params[1].ty:
            # Independent full-AST proof: a held typed product is the
            # ordered tuple of its Boolean leaves, not a new assumption.
            wire_args=tuple(FieldExpr(arg,leaf) for leaf,_ in ap.input.fields)
        else:raise Unsupported('multi-control affine direct held input/leaf constructor')
        wires=[]
        def resolve(wire):
            if not isinstance(wire,FieldExpr) or not isinstance(wire.base,FieldExpr):raise Unsupported('multi-control Boolean leaf wire')
            top,leaf=wire.base.field,wire.field
            if wire.base.base==NameExpr(sp.name) and top in root_types and root_types[top].get(leaf)==B:
                return ('controller',top,leaf)
            if wire.base.base==NameExpr(ip.name) and ((top in root_inputs and dict(root_inputs[top].fields).get(leaf)==B) or (top in fields and leaf in fields[top])):
                return ('external',top,leaf)
            raise Unsupported('multi-control unproved wire or feedback')
        for (target,_),wire in zip(ap.input.fields,wire_args):
            lowered,raw=lower_wire(target,wire,resolve);wires.append(lowered)
            used.update((k,f) for o,k,f in raw if o=='external')
        data.append(DataChild(name,ap,tuple(wires)))
    if not 1<=len(data)<=MAX_CHILDREN or not {(top,leaf) for top,leaves in fields.items() for leaf in leaves}<=used:
        raise Unsupported('multi-control dependency/coverage')
    return MultiControlPlan(function,g,tuple(roots),tuple(data),tuple(fields.items()),json.dumps(specs,sort_keys=True,separators=(',',':'),allow_nan=False))

def verify_multi(model,cert):
    if type(cert) is not dict or type(cert.get('function')) is not str:raise Unsupported('multi-control certificate shape')
    fresh=prepare_multi(model,cert['function'],cert.get('observation_contract'))
    compact=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if compact(fresh.certificate())!=compact(cert):raise Unsupported('multi-control source certificate mismatch')
    return fresh

def project_orbit(path,mu,positions):
    """Project exact root orbit; derive and check minimal periodic suffix.
    Can shorten the cycle before combining roots, avoiding unused state
    defeating a sufficient joint observation budget.
    """
    seq=tuple(tuple(x[j] for j in positions) for x in path);L=len(seq)-mu
    period=next(d for d in range(1,L+1) if L%d==0 and all(seq[mu+i]==seq[mu+i%d] for i in range(L)))
    # Shorten transient only where the backward phase is actually equal.
    start=mu
    while start>0 and seq[start-1]==seq[mu+(start-1-mu)%period]:start-=1
    cycle=tuple(seq[mu+(start-mu+i)%period] for i in range(period))
    pre=seq[:start]
    for i,x in enumerate(seq):
        if x!=(pre[i] if i<start else cycle[(i-start)%period]):raise AssertionError('projected period witness')
    return pre,cycle

def combine_waveforms(projected):
    """Exact product in time of independent projected transients/periods."""
    mu=max((len(pre) for pre,cyc in projected),default=0);L=1
    for _,cyc in projected:
        L=lcm(L,len(cyc))
        if mu+L>MAX_ORBIT:raise Unsupported('joint projected waveform period budget')
    def at(pre,cyc,t):return pre[t] if t<len(pre) else cyc[(t-len(pre))%len(cyc)]
    seq=tuple(tuple(at(pre,cyc,t) for pre,cyc in projected) for t in range(mu+L))
    return seq[:mu],seq[mu:]

def _cache_for(p):
    return {'matrices':{id(c.plan):{} for c in p.data},'phases':{id(c.plan):{} for c in p.data},'powers':{id(c.plan):{} for c in p.data},'roots':{r.field:{} for r in p.roots},
            'identity':{},'projections':{r.field:{} for r in p.roots}}

def memo_orbit(memo,key,orb):
    # Original path and closure were checked from actual finite transition
    # tables. Suffixes and cycle rotations have exactly the same verified
    # directed edges and closure; no new transition assumption.
    path,mu=orb;_,inp=key
    if len(memo)>=1024:return
    for i,state in enumerate(path):
        k=(state,inp)
        result=(path[i:],mu-i) if i<mu else (path[i:]+path[mu:i],0)
        if k in memo:
            if memo[k]!=result:raise AssertionError('rotated controller orbit witness')
        elif len(memo)<1024:memo[k]=result


def observe_multi(p,state,input_,ticks,events,*,_cache=None):
    if type(ticks) is not int or not 0<=ticks<=MAX_TICKS:raise ValueError('multi-control horizon')
    if type(state) is not dict or set(state)!={*[r.field for r in p.roots],*[c.field for c in p.data]}:raise ValueError('multi-control state')
    ext=dict(p.external);root_inputs={r.input_field:r.plan.input for r in p.roots}
    def validate(u):
        if type(u) is not dict or set(u)!={*root_inputs,*ext}:raise ValueError('multi-control input fields')
        for k,t in root_inputs.items():t.value(u[k])
        for k,leaves in ext.items():
            if type(u[k]) is not dict or set(u[k])!=set(leaves) or any(type(x) is not bool for x in u[k].values()):raise ValueError('held Boolean external input')
    validate(input_);prior=input_
    rs={r.field:r.plan.state.value(state[r.field]) for r in p.roots}
    ds={c.field:state[c.field] for c in p.data}
    for c in p.data:c.plan.state.value(ds[c.field])
    queries={c.field:{q.name:{'first_hit':None,'first_miss':None} for q in c.plan.queries} for c in p.data}
    cache=_cache_for(p) if _cache is None else _cache
    matrices=cache['matrices'];phases=cache['phases'];powers=cache['powers'];root_memo=cache['roots'];project_memo=cache['projections'];root_index={r.field:{k:i for i,(k,_) in enumerate(r.plan.state.fields)} for r in p.roots}
    root_events={r.field:[] for r in p.roots};cursor=0;segments=0;proof_rows=0;max_period=1;root_orbits=0;truncated=0;active_segments=0;active_skips=0;max_active_period=0
    def segment(end):
        nonlocal cursor,segments,proof_rows,max_period,root_orbits,truncated,active_segments,active_skips,max_active_period
        n=end-cursor;orbits={};projections={}
        for r in p.roots:
            iv=r.plan.input.value(prior[r.input_field]);key=(rs[r.field],iv);orb=root_memo[r.field].get(key)
            if orb is None:
                orb=controller_orbit(r.plan,rs[r.field],iv);root_orbits+=1
                memo_orbit(root_memo[r.field],key,orb)
            orbits[r.field]=orb
        for c in p.data:
            # A root may feed several wires. Project only those leaves,
            # keeping stable deterministic index order for the waveform.
            deps=set().union(*(wire_leaves(w) for w in c.wires));roots=sorted({top for origin,top,_ in deps if origin=='controller'});keys=[];projected=[]
            for top in roots:
                leaves=tuple(sorted({leaf for origin,k,leaf in deps if origin=='controller' and k==top}));key=(top,leaves)
                if key not in projections:
                    path,mu=orbits[top];pk=(path,mu,leaves)
                    value=project_memo[top].get(pk)
                    if value is None:
                        value=project_orbit(path,mu,tuple(root_index[top][v] for v in leaves))
                        if len(project_memo[top])<1024:project_memo[top][pk]=value
                    projections[key]=value
                projected.append(projections[key]);keys.append((top,leaves))
            def iv(row):
                vals={top:dict(zip(leaves,v)) for (top,leaves),v in zip(keys,row)}
                return {wire[0]:evaluate_wire(wire,vals,prior) for wire in c.wires}
            active=None
            try:pre,cyc=combine_waveforms(projected);max_period=max(max_period,len(cyc))
            except Unsupported:
                if n>MAX_ORBIT:
                    from .verified_active_waveform import compress,identities
                    if id(c.plan) not in cache['identity']:cache['identity'][id(c.plan)]=identities(c.plan)
                    active=compress(c.plan,c.wires,keys,projected,n,_identity_cache=cache['identity'][id(c.plan)])
                    pre,cyc=active.transient,active.period
                    active_segments+=1;active_skips+=n-active.count;max_active_period=max(max_active_period,len(cyc))
                else:
                    # For a short horizon exact samples are sufficient.
                    seq=tuple(tuple(pre[t] if t<len(pre) else cyc[(t-len(pre))%len(cyc)] for pre,cyc in projected) for t in range(max(1,n)))
                    pre,cyc=seq[:-1],seq[-1:];truncated+=1
            if active is None:
                r=_observe_periodic_affine(c.plan,ds[c.field],[iv(v) for v in pre],[iv(v) for v in cyc],n,prior=queries[c.field],offset=cursor,
                    specialized=matrices[id(c.plan)],phase_cache=phases[id(c.plan)],power_cache=powers[id(c.plan)])
            else:
                # Already observed predicates are suppressed in the local
                # active-time observer; their absolute physical witness is
                # preserved. New witnesses are mapped back by rank/select.
                from .verified_periodic_affine import PeriodicResult
                previous=queries[c.field]
                local={q:{k:0 if v is not None else None for k,v in row.items()} for q,row in previous.items()}
                rr=_observe_periodic_affine(c.plan,ds[c.field],[iv(v) for v in pre],[iv(v) for v in cyc],active.count,prior=local,
                    specialized=matrices[id(c.plan)],phase_cache=phases[id(c.plan)],power_cache=powers[id(c.plan)])
                mapped={q:{k:old if old is not None else (None if rr.queries[q][k] is None else cursor+active.physical(rr.queries[q][k])) for k,old in row.items()} for q,row in previous.items()}
                r=PeriodicResult(rr.last_state,mapped,rr.diagnostic)
            ds[c.field]=r.last_state;queries[c.field]=r.queries;proof_rows+=r.diagnostic['verified_absence_rows']
        for root in p.roots:
            path,mu=orbits[root.field];rs[root.field]=path[n if n<mu else mu+(n-mu)%(len(path)-mu)]
        cursor=end;segments+=1
    last=-1
    for i,(t,u) in enumerate(events):
        if i>=MAX_EVENTS or type(t) is not int or not last<t<ticks:raise ValueError('multi-control event order')
        validate(u)
        if u!=prior:segment(t);prior=u
        for r in p.roots:root_events[r.field].append((t,u[r.input_field]))
        last=t
    segment(ticks)
    obs={};out={}
    for r in p.roots:
        co=observe_finite(r.plan,state[r.field],input_[r.input_field],ticks,root_events[r.field])
        if co['last_state']!=dict(zip(root_leaves(r),rs[r.field])):raise AssertionError('multi-control finite state mismatch')
        out[r.field]=co['last_state'];obs[r.field]={k:v for k,v in co.items() if k!='last_state'}
    return {'last_state':{**out,**ds},'observations':{**obs,**{k:{'queries':v} for k,v in queries.items()}},
            'diagnostic':{'segments':segments,'root_orbits':root_orbits,'roots':len(p.roots),'data_children':len(p.data),'max_projected_period':max_period,'truncated_waveforms':truncated,'verified_absence_rows':proof_rows,'active_compressed_segments':active_segments,'active_skipped_ticks':active_skips,'max_active_period':max_active_period}}
def root_leaves(r):return tuple(k for k,_ in r.plan.state.fields)

def batch_meta(p,config):
    """Validate global metadata without allocating expanded event snapshots."""
    from .verified_observation_assertions import fields
    fields(config,['format','components','scenarios'])
    if config['format']!='glyph.verified-multi-control.scenarios.v1' or type(config['scenarios']) is not list or not 1<=len(config['scenarios'])<=256:raise ValueError('multi-control scenarios')
    if json.dumps(config['components'],sort_keys=True,separators=(',',':'),allow_nan=False)!=p.specs_json:raise ValueError('multi-control observation contracts changed')
    seen=set();total=total_ticks=0
    top_inputs={r.input_field for r in p.roots}|{k for k,_ in p.external};top_state={r.field for r in p.roots}|{c.field for c in p.data}
    for s in config['scenarios']:
        fields(s,['name','ticks','initial_state','initial_input','events','assertions'])
        name=s['name']
        if type(name) is not str or not name or name in seen:raise ValueError('multi scenario identity')
        seen.add(name);fields(s['initial_input'],top_inputs);fields(s['initial_state'],top_state);fields(s['assertions'],top_state)
        if type(s['ticks']) is not int or not 0<=s['ticks']<=MAX_TICKS:raise ValueError('multi horizon')
        if any(type(v) is not dict for v in s['initial_input'].values()):raise ValueError('multi nested input')
        if type(s['events']) is not list or len(s['events'])>MAX_EVENTS:raise ValueError('multi event budget')
        total+=len(s['events']);total_ticks+=s['ticks']
        if total>200000:raise ValueError('multi batch event budget')
    return total_ticks,total

def batch_items(p,config):
    from .verified_observation_assertions import fields
    batch_meta(p,config)
    items=[]
    for s in config['scenarios']:
        current={k:v.copy() for k,v in s['initial_input'].items()};events=[];last=-1
        for e in s['events']:
            fields(e,['tick','set']);patch=e['set'];tick=e['tick']
            if type(tick) is not int or not last<tick<s['ticks'] or type(patch) is not dict or not patch or not set(patch)<=current.keys():raise ValueError('multi patch/event order')
            new=current.copy()
            for top,changes in patch.items():
                if type(changes) is not dict or not changes or not set(changes)<=current[top].keys():raise ValueError('multi nested patch')
                new[top]={**current[top],**changes}
            current=new;events.append((tick,current));last=tick
        items.append((s['initial_state'],s['initial_input'],s['ticks'],events))
    return items

def finish_batch(p,config,rows,*,reference_ms=0.,native_ms=0.,build_ms=0.,packet_bytes=0,mode='periodic'):
    from .verified_observation_assertions import finite_assertions,affine_assertions
    out=[];passed=True
    if len(rows)!=len(config['scenarios']):raise AssertionError('multi result cardinality')
    for s,r in zip(config['scenarios'],rows):
        checks={}
        for c in p.roots:checks[c.field]=finite_assertions(c.plan,s['assertions'][c.field],{**r['observations'][c.field],'last_state':r['last_state'][c.field]})
        for c in p.data:checks[c.field]=affine_assertions(c.plan,s['assertions'][c.field],{**r['observations'][c.field],'last_state':r['last_state'][c.field]})
        passed&=all(x['passed'] for group in checks.values() for x in group)
        out.append({'name':s['name'],'ticks':s['ticks'],**r,'assertions':checks})
    return {'format':'glyph.verified-multi-control.results.v1','source_sha256':p.graph.source_sha256,'function':p.function,'all_pass':passed,'scenarios':out,'build_ms':build_ms,'native_process_count':int(mode=='native-tick'),'native_execution_ms':native_ms,'reference_execution_ms':reference_ms,'packet_bytes':packet_bytes,'selected_executor':mode}

def run_multi(p,config,*,_cache=None):
    import time
    items=batch_items(p,config);cache=_cache_for(p) if _cache is None else _cache
    t=time.perf_counter();rows=[observe_multi(p,*item,_cache=cache) for item in items]
    return finish_batch(p,config,rows,reference_ms=(time.perf_counter()-t)*1000)


class MultiControlSession:
    """Reuse only verified root orbits / exact maps and powers, not results."""
    def __init__(self,plan):
        if not isinstance(plan,MultiControlPlan):raise ValueError('multi-control session plan')
        self.plan=plan;self._cache=_cache_for(plan)
    def run(self,config):
        if self._cache is None:raise ValueError('multi-control session closed')
        r=run_multi(self.plan,config,_cache=self._cache);r['reused_prepared_session']=True;return r
    def close(self):self._cache=None
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()



def estimate_multi_cost(plan,ticks,events,batches,*,native_ready=False):
    """Initial empirical cost model in milliseconds. Calibrated on the
    measured 2-root/1-data density crossover (Jan 1); not a universal speed
    guarantee. Report estimates and keep correctness independent of cost.
    """
    scale=max(1.,.5*len(plan.data)+.25*len(plan.roots))
    periodic=2.+.15*(events+batches)*scale
    native=5.+(.000035*ticks+.008*events)*scale+(0. if native_ready else 1300.)
    from .verified_multi_native import MAX_NATIVE_TICKS
    return {'periodic_ms':periodic,'native_ms':native,'native_ready':native_ready,'native_budget':ticks<=MAX_NATIVE_TICKS,
            'prefer_native':ticks<=MAX_NATIVE_TICKS and native<.95*periodic}


class MultiAutoSession:
    """Optional proof-preserving portfolio with explicit cost estimates and
    a proved native fallback for long joint periods. No final-result cache.
    """
    def __init__(self,plan,*,executor='auto',cache_dir=None,resident_binary=None,resident_sha256=None):
        if not isinstance(plan,MultiControlPlan) or executor not in ('auto','native-tick','reference','resident'):raise ValueError('multi auto executor')
        if (executor=='resident' and resident_binary is None) or (resident_binary is not None and executor not in ('auto','resident')):raise ValueError('resident binary/executor mismatch')
        self.plan=plan;self.executor=executor;self.cache_dir=cache_dir;self._cache=_cache_for(plan);self._native=None
        self.resident_binary=resident_binary;self.resident_sha256=resident_sha256;self._resident=None;self._resident_rejected=None
    def run(self,config):
        import time,subprocess
        from .verified_multi_native import MultiNativeSession
        if self._cache is None:raise ValueError('multi auto session closed')
        begin=time.perf_counter();ticks,events=batch_meta(self.plan,config)
        estimate=estimate_multi_cost(self.plan,ticks,events,len(config['scenarios']),native_ready=self._native is not None)
        reason=None;attempt_ms=0.
        # An installed reusable runtime is discretionary in auto mode.
        # Selection is not a proof: unsupported bounded layouts retain
        # the existing exact portfolio; native validation errors are fatal.
        if self.resident_binary is not None and (self.executor=='resident' or
            ((estimate['native_budget'] or ticks>=2048*(events+len(config['scenarios']))) and (ticks>=10_000 or events>=200))):
            load=0.
            if self._resident is None and self._resident_rejected is None:
                from .verified_multi_resident import MultiResidentSession
                t=time.perf_counter()
                try:self._resident=MultiResidentSession(self.plan,self.resident_binary,runtime_sha256=self.resident_sha256)
                except Unsupported as e:
                    if self.executor=='resident':raise
                    self._resident_rejected=str(e)
                load=(time.perf_counter()-t)*1000
            if self._resident is not None:
                t=time.perf_counter()
                try:rows,nbytes=self._resident.run_scenarios(config['scenarios'])
                except Unsupported as e:
                    if self.executor=='resident' or str(e)!='resident concrete work budget':raise
                    estimate['resident_work_budget_exceeded_ms']=(time.perf_counter()-t)*1000
                else:
                    r=finish_batch(self.plan,config,rows,native_ms=(time.perf_counter()-t)*1000,packet_bytes=nbytes,mode='resident-cycle')
                    r.update(resident_plan_load_ms=load,resident_runtime_sha256=self._resident.artifact_pin,resident_work=dict(self._resident.last_stats),executor_reason='explicit' if self.executor=='resident' else 'bounded reusable resident portfolio',cost_estimate=estimate,wall_ms=(time.perf_counter()-begin)*1000);return r
            if self._resident_rejected is not None:estimate['resident_rejected']=self._resident_rejected
        if self.executor=='native-tick':reason='explicit'
        elif self.executor=='auto' and estimate['prefer_native']:reason='estimated lower total cost'
        if reason is None:
            items=batch_items(self.plan,config)
            t=time.perf_counter()
            try:rows=[observe_multi(self.plan,*x,_cache=self._cache) for x in items]
            except Unsupported as e:
                if self.executor!='auto' or str(e)!='joint projected waveform period budget':raise
                attempt_ms=(time.perf_counter()-t)*1000;reason='proved waveform budget exceeded'
            else:
                r=finish_batch(self.plan,config,rows,reference_ms=(time.perf_counter()-t)*1000)
                r.update(cost_estimate=estimate,wall_ms=(time.perf_counter()-begin)*1000);return r
        build=0.
        if self._native is None:
            t=time.perf_counter()
            try:self._native=MultiNativeSession(self.plan,self.cache_dir)
            except (Unsupported,OSError,subprocess.SubprocessError) as e:
                # Only a discretionary optimization may fall back here.
                # Do not suppress a native failure for an explicit request
                # or pretend a waveform beyond the proof budget is periodic.
                if reason!='estimated lower total cost':raise
                failed=(time.perf_counter()-t)*1000
                r=run_multi(self.plan,config,_cache=self._cache)
                r.update(cost_estimate=estimate,executor_reason='native preparation failed; exact periodic fallback',
                         native_prepare_failure=type(e).__name__,failed_native_prepare_ms=failed,wall_ms=(time.perf_counter()-begin)*1000)
                return r
            build=(time.perf_counter()-t)*1000
        t=time.perf_counter();rows,nbytes=self._native.run_scenarios(config['scenarios'])
        r=finish_batch(self.plan,config,rows,native_ms=(time.perf_counter()-t)*1000,build_ms=build,packet_bytes=nbytes,mode='native-tick')
        r.update(executor_reason=reason,cost_estimate=estimate,failed_periodic_attempt_ms=attempt_ms,wall_ms=(time.perf_counter()-begin)*1000)
        return r
    def close(self):
        if self._cache is not None:self._cache=None
        if self._native is not None:self._native.close();self._native=None
        self._resident=None
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()
