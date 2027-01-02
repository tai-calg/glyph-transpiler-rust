"""Source-certified finite-controller -> periodic affine data path.

Exactly two state children: one closed finite controller and one affine
child driven by direct old controller Boolean fields and held external
Boolean fields. No feedback from data to controller. The whole source AST
is the authority for wiring; child source proofs and orbit checks are
retained. No arbitrary coupled system or cross-component observation.
"""
from dataclasses import dataclass
import json
from .compiler import FunctionDecl,ProductDecl,SumDecl,CallExpr,NameExpr,FieldExpr
from .verified_region import Unsupported,MAX_EVENTS,MAX_TICKS
from .verified_finite import prepare_finite,observe_finite,B
from .verified_affine import prepare_affine
from .verified_periodic_affine import _observe_periodic_affine,MAX_ORBIT

@dataclass(frozen=True)
class CoupledPlan:
    function:str
    controller_field:str
    data_field:str
    controller_input_field:str
    external_field:str
    external_fields:tuple
    wires:tuple
    controller:object
    data:object
    def certificate(self):
        return {'mode':'verified_periodic_control_affine_v1','function':self.function,
                'source_sha256':self.controller.sha,'controller_field':self.controller_field,
                'data_field':self.data_field,'controller_input_field':self.controller_input_field,
                'external_field':self.external_field,'external_fields':self.external_fields,
                'wires':self.wires,'controller_certificate':self.controller.certificate(),
                'data_certificate':self.data.certificate()}

def prepare_coupled(model,function,specs):
    ds=model.program.declarations
    if (model.specs or model.systems or model.inline_effects or model.opaques or model.blocks or model.lambdas or
        any(not isinstance(d,(FunctionDecl,ProductDecl,SumDecl)) for d in ds)):
        raise Unsupported('coupled pure standalone source')
    fs={d.name:d for d in ds if isinstance(d,FunctionDecl)};ps={d.name:d for d in ds if isinstance(d,ProductDecl)}
    f=fs.get(function)
    if f is None or len(f.params)!=2:raise Unsupported('coupled two arguments')
    sp,ip=f.params;st=ps.get(sp.ty.name);it=ps.get(ip.ty.name)
    reserved={d.name for d in ds}|{v.name for d in ds if isinstance(d,SumDecl) for v in d.variants}
    if (st is None or it is None or sp.ty.args or ip.ty.args or f.return_type!=sp.ty or sp.name==ip.name or
        {sp.name,ip.name}&reserved or len(st.fields)!=2 or len(it.fields)!=2):
        raise Unsupported('coupled two distinct nested products')
    if f.expression is not None and not f.guards:e=f.expression
    elif f.expression is None and len(f.guards)==1 and f.guards[0].condition is None:e=f.guards[0].value
    else:raise Unsupported('coupled unconditional top-level constructor')
    if not isinstance(e,CallExpr) or e.callee!=NameExpr(st.name) or len(e.args)!=2:
        raise Unsupported('coupled result constructor')
    if type(specs) is not dict or set(specs)!={z.name for z in st.fields}:
        raise Unsupported('coupled observation contracts')
    entries={}
    for field,call in zip(st.fields,e.args):
        spec=specs[field.name]
        if type(spec) is not dict or set(spec)!={'backend','queries'} or type(spec['backend']) is not str or spec['backend'] not in ('finite','affine') or type(spec['queries']) not in (tuple,list) or spec['backend'] in entries:
            raise Unsupported('one finite and one affine observation contract')
        if (not isinstance(call,CallExpr) or not isinstance(call.callee,NameExpr) or len(call.args)!=2 or
            call.args[0]!=FieldExpr(NameExpr(sp.name),field.name)):
            raise Unsupported('coupled own pre-state required')
        fn=fs.get(call.callee.name)
        if fn is None or fn==f or len(fn.params)!=2 or fn.params[0].ty!=field.ty or fn.return_type!=field.ty:
            raise Unsupported('coupled child signature')
        entries[spec['backend']]=(field.name,fn,call.args[1],spec['queries'])
    cf,ctrl,ctrlarg,cq=entries['finite'];df,data,dataarg,dq=entries['affine']
    inputs={z.name:z.ty for z in it.fields}
    if not isinstance(ctrlarg,FieldExpr) or ctrlarg.base!=NameExpr(ip.name) or ctrlarg.field not in inputs or ctrl.params[1].ty!=inputs[ctrlarg.field]:
        raise Unsupported('finite controller must be closed and have direct external input')
    ci=ctrlarg.field;ex=next(k for k in inputs if k!=ci);ext=ps.get(inputs[ex].name)
    if ext is None or inputs[ex].args or any(z.ty.args or z.ty.name not in ('B','bool') or z.ty.name in ps for z in ext.fields):
        raise Unsupported('external data input must be flat Boolean fields')
    ep=tuple(z.name for z in ext.fields)
    cp=prepare_finite(model,ctrl.name,cq);ap=prepare_affine(model,data.name,dq)
    if cp.state.size>MAX_ORBIT:raise Unsupported('full finite controller orbit budget')
    if not isinstance(dataarg,CallExpr) or dataarg.callee!=NameExpr(ap.input.name) or len(dataarg.args)!=len(ap.input.fields):
        raise Unsupported('affine child input constructor required')
    cfields={k:t for k,t in cp.state.fields};wires=[];used=set();controlled=False
    for (target,_),arg in zip(ap.input.fields,dataarg.args):
        if not isinstance(arg,FieldExpr):raise Unsupported('wire must be direct Boolean field')
        if arg.base==FieldExpr(NameExpr(sp.name),cf) and cfields.get(arg.field)==B:
            wires.append((target,'controller',arg.field));controlled=True
        elif arg.base==FieldExpr(NameExpr(ip.name),ex) and arg.field in ep:
            wires.append((target,'external',arg.field));used.add(arg.field)
        else:raise Unsupported('unproved cross-component wire or feedback')
    if not controlled or used!=set(ep):raise Unsupported('controller dependency and external input coverage required')
    return CoupledPlan(function,cf,df,ci,ex,ep,tuple(wires),cp,ap)

def verify_coupled(model,cert):
    if type(cert) is not dict or any(type(cert.get(k)) is not str for k in ('function','controller_field','data_field')) or any(type(cert.get(k)) is not dict for k in ('controller_certificate','data_certificate')):
        raise Unsupported('coupled certificate structure')
    plan=prepare_coupled(model,cert['function'],{
        cert['controller_field']:{'backend':'finite','queries':cert['controller_certificate'].get('queries',[])},
        cert['data_field']:{'backend':'affine','queries':cert['data_certificate'].get('queries',[])}})
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canonical(plan.certificate())!=canonical(cert):raise Unsupported('coupled certificate mismatch')
    return plan

def finite_step(p,x,u):
    """Read exact local source-certified tables; reconcile copied ancestors."""
    prior=tuple(x);out=[None]*len(prior);copies=[]
    for f in p.factors:
        si=f.states.index(tuple(prior[i] for i in f.fields))
        ui=f.input_values.index(tuple(u[i] for i in f.inputs))
        nxt=f.states[f.table[ui][si]];copies.append((f.fields,nxt))
        for j in f.owned_positions:out[f.fields[j]]=nxt[j]
    if any(out[i]!=v for fields,values in copies for i,v in zip(fields,values)):
        raise AssertionError('controller overlapping projection disagreement')
    return tuple(out)

def controller_orbit(p,x,u):
    seen={};path=[];current=x
    while current not in seen:
        if len(path)>=MAX_ORBIT:raise Unsupported('finite controller exceeded orbit proof budget')
        seen[current]=len(path);path.append(current);current=finite_step(p,current,u)
    mu=seen[current]
    # Verify edge closure before use, including the cycle back edge.
    if any(finite_step(p,a,u)!=b for a,b in zip(path,(*path[1:],path[mu]))):
        raise AssertionError('controller orbit edge proof')
    return tuple(path),mu

def observe_coupled(p,state,input_,ticks,events):
    if type(ticks) is not int or not 0<=ticks<=MAX_TICKS:raise ValueError('coupled horizon')
    if type(state) is not dict or set(state)!={p.controller_field,p.data_field}:raise ValueError('coupled state fields')
    def inputs(u):
        if type(u) is not dict or set(u)!={p.controller_input_field,p.external_field}:raise ValueError('coupled input fields')
        ext=u[p.external_field]
        if type(ext) is not dict or set(ext)!=set(p.external_fields) or any(type(x) is not bool for x in ext.values()):
            raise ValueError('coupled external Boolean input')
        return p.controller.input.value(u[p.controller_input_field]),ext
    ci,ext=inputs(input_);cs=p.controller.state.value(state[p.controller_field]);ds=state[p.data_field];p.data.state.value(ds)
    initial_c=state[p.controller_field];initial_u=input_[p.controller_input_field]
    c_events=[];queries={q.name:{'first_hit':None,'first_miss':None} for q in p.data.queries};cursor=0;memo={};matrices={};phases={};powers={};segments=0;proof_rows=0;checked=0;collapsed=0;effective=0
    cn=tuple(k for k,_ in p.controller.state.fields)
    def segment(end):
        nonlocal cursor,cs,ds,segments,queries,proof_rows,checked,collapsed,effective
        count=end-cursor
        key=(cs,ci);orb=memo.get(key)
        if orb is None:
            orb=controller_orbit(p.controller,cs,ci)
            if len(memo)<1024:memo[key]=orb
        path,mu=orb;L=len(path)-mu
        def iv(x):
            cvals=dict(zip(cn,x))
            return {target:(cvals[leaf] if origin=='controller' else ext[leaf]) for target,origin,leaf in p.wires}
        result=_observe_periodic_affine(p.data,ds,[iv(x) for x in path[:mu]],[iv(x) for x in path[mu:]],count,prior=queries,offset=cursor,specialized=matrices,phase_cache=phases,power_cache=powers)
        queries=result.queries
        ds=result.last_state;cs=path[count if count<mu else mu+(count-mu)%L];cursor=end;segments+=1
        proof_rows+=result.diagnostic['verified_absence_rows'];checked+=result.diagnostic['checked_periods'];collapsed+=int(result.diagnostic['collapsed_period']);effective+=result.diagnostic['effective_updates']
    last=-1
    for i,(t,u) in enumerate(events):
        if i>=MAX_EVENTS or type(t) is not int or not last<t<ticks:raise ValueError('coupled events increasing and within horizon')
        nc,ne=inputs(u)
        if nc!=ci or ne!=ext:segment(t);ci,ext=nc,ne
        c_events.append((t,u[p.controller_input_field]));last=t
    segment(ticks)
    # The finite observer retains exact controller counts/queries and independently
    # proves its final state agrees with the controller orbit used to drive data.
    co=observe_finite(p.controller,initial_c,initial_u,ticks,c_events)
    if co['last_state']!=dict(zip(cn,cs)):raise AssertionError('controller observation disagrees with data-driving orbit')
    return {'last_state':{p.controller_field:co['last_state'],p.data_field:ds},
            'observations':{p.controller_field:{k:v for k,v in co.items() if k!='last_state'},
                            p.data_field:{'queries':queries}},
            'diagnostic':{'segments':segments,'memoized_controller_orbits':len(memo),
                          'verified_absence_rows':proof_rows,'checked_periods':checked,'matrix_cache_size':len(matrices),'phase_cache_size':len(phases),'power_cache_size':len(powers),'collapsed_segments':collapsed,'effective_updates':effective}}

def run_coupled(plan,config,*,native=None):
    """Validated batch entry point; same assertion semantics as other engines."""
    import time
    from .verified_observation_assertions import fields,finite_assertions,affine_assertions
    fields(config,['format','components','scenarios'])
    if config['format']!='glyph.verified-coupled.scenarios.v1' or type(config['scenarios']) is not list or not 1<=len(config['scenarios'])<=256:
        raise ValueError('coupled scenario format/budget')
    expected={plan.controller_field:{'backend':'finite','queries':plan.controller.certificate().get('queries',[])},
              plan.data_field:{'backend':'affine','queries':plan.data.certificate().get('queries',[])}}
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canonical(config['components'])!=canonical(expected):raise ValueError('coupled observation contract changed')
    result=[];seen=set();total=0;wall=0.;all_pass=True;items=[]
    for s in config['scenarios']:
        fields(s,['name','ticks','initial_state','initial_input','events','assertions'])
        name=s['name']
        if type(name) is not str or not name or name in seen:raise ValueError('coupled scenario identity')
        seen.add(name);fields(s['initial_input'],[plan.controller_input_field,plan.external_field])
        fields(s['assertions'],[plan.controller_field,plan.data_field])
        if any(type(x) is not dict for x in s['initial_input'].values()):raise ValueError('coupled nested input')
        if native is not None:continue # native patch encoder validates all values and events
        current={k:v.copy() for k,v in s['initial_input'].items()}
        if type(s['events']) is not list or len(s['events'])>MAX_EVENTS:raise ValueError('coupled events')
        total+=len(s['events'])
        if total>200000:raise ValueError('coupled event budget')
        events=[]
        for e in s['events']:
            fields(e,['tick','set']);patch=e['set']
            if type(patch) is not dict or not patch or not set(patch)<=current.keys():raise ValueError('coupled input patch')
            new=current.copy()
            for key,changes in patch.items():
                if type(changes) is not dict or not changes or not set(changes)<=current[key].keys():raise ValueError('coupled nested patch')
                new[key]={**current[key],**changes}
            current=new;events.append((e['tick'],current))
        items.append((s['initial_state'],s['initial_input'],s['ticks'],events))
    t=time.perf_counter()
    if native is None:observed=[observe_coupled(plan,*item) for item in items]
    else:
        if native.plan is not plan:raise ValueError('native session belongs to another plan')
        observed=native.run_scenarios(config['scenarios'])
    wall=time.perf_counter()-t
    if len(observed)!=len(config['scenarios']):raise ValueError('coupled result count')
    for s,obs in zip(config['scenarios'],observed):
        name=s['name'];cf=plan.controller_field;df=plan.data_field
        checks={cf:finite_assertions(plan.controller,s['assertions'][cf],{**obs['observations'][cf],'last_state':obs['last_state'][cf]}),
                df:affine_assertions(plan.data,s['assertions'][df],{**obs['observations'][df],'last_state':obs['last_state'][df]})}
        all_pass&=all(a['passed'] for group in checks.values() for a in group)
        result.append({'name':name,'ticks':s['ticks'],**obs,'assertions':checks})
    return {'format':'glyph.verified-coupled.results.v1','function':plan.function,'source_sha256':plan.controller.sha,
            'all_pass':all_pass,'scenarios':result,'build_ms':0.,'native_execution_ms':wall*1000 if native is not None else 0.,'native_process_count':int(native is not None),
            'reference_execution_ms':wall*1000 if native is None else 0.}
