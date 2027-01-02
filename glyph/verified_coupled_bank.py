"""One finite controller shared by a bank of certified affine data children.

Generalized source topology: one finite control dependency root, one or
more own-state affine children, arbitrary direct held-input Boolean leaf
routing (including shared external fields), no data feedback.
"""
from dataclasses import dataclass
import json
from .compiler import FunctionDecl,ProductDecl,SumDecl,CallExpr,NameExpr,FieldExpr
from .verified_region import Unsupported,MAX_TICKS,MAX_EVENTS
from .verified_finite import prepare_finite,observe_finite,B
from .verified_affine import prepare_affine
from .verified_coupled import controller_orbit
from .verified_periodic_affine import _observe_periodic_affine,MAX_ORBIT
MAX_CHILDREN=16
@dataclass(frozen=True)
class DataChild:
    field:str
    plan:object
    wires:tuple # target input, origin ('controller'/'external'), top field, leaf
@dataclass(frozen=True)
class BankPlan:
    function:str
    controller_field:str
    controller_input_field:str
    controller:object
    external:tuple # top field, Boolean leaf names
    data:tuple
    def certificate(self):
        return {'mode':'verified_control_affine_bank_v1','function':self.function,'source_sha256':self.controller.sha,
                'controller_field':self.controller_field,'controller_input_field':self.controller_input_field,
                'controller_certificate':self.controller.certificate(),'external':self.external,
                'data':[{'field':c.field,'wires':c.wires,'certificate':c.plan.certificate()} for c in self.data]}
def prepare_bank(model,function,specs):
    ds=model.program.declarations
    if (model.specs or model.systems or model.inline_effects or model.opaques or model.blocks or model.lambdas or
        any(not isinstance(d,(FunctionDecl,ProductDecl,SumDecl)) for d in ds)):raise Unsupported('bank pure standalone source')
    fs={d.name:d for d in ds if isinstance(d,FunctionDecl)};ps={d.name:d for d in ds if isinstance(d,ProductDecl)}
    f=fs.get(function)
    if f is None or len(f.params)!=2:raise Unsupported('bank two arguments')
    sp,ip=f.params;st=ps.get(sp.ty.name);it=ps.get(ip.ty.name)
    reserved={d.name for d in ds}|{v.name for d in ds if isinstance(d,SumDecl) for v in d.variants}
    if (st is None or it is None or sp.ty.args or ip.ty.args or f.return_type!=sp.ty or sp.name==ip.name or
        {sp.name,ip.name}&reserved or not 2<=len(st.fields)<=MAX_CHILDREN+1 or not 1<=len(it.fields)<=MAX_CHILDREN+1):
        raise Unsupported('bank nested product budget')
    if f.expression is not None and not f.guards:e=f.expression
    elif f.expression is None and len(f.guards)==1 and f.guards[0].condition is None:e=f.guards[0].value
    else:raise Unsupported('bank unconditional result constructor')
    if not isinstance(e,CallExpr) or e.callee!=NameExpr(st.name) or len(e.args)!=len(st.fields):
        raise Unsupported('bank product constructor')
    if type(specs) is not dict or set(specs)!={z.name for z in st.fields}:raise Unsupported('bank observation contracts')
    controller=None;children=[]
    for field,call in zip(st.fields,e.args):
        spec=specs[field.name]
        if type(spec) is not dict or set(spec)!={'backend','queries'} or spec['backend'] not in ('finite','affine') or type(spec['queries']) not in (list,tuple):
            raise Unsupported('bank finite/affine observation contract')
        if not isinstance(call,CallExpr) or not isinstance(call.callee,NameExpr) or len(call.args)!=2 or call.args[0]!=FieldExpr(NameExpr(sp.name),field.name):
            raise Unsupported('bank child must read own previous state')
        fn=fs.get(call.callee.name)
        if fn is None or fn==f or len(fn.params)!=2 or fn.params[0].ty!=field.ty or fn.return_type!=field.ty:
            raise Unsupported('bank child signature')
        entry=(field.name,fn,call.args[1],spec['queries'])
        if spec['backend']=='finite':
            if controller is not None:raise Unsupported('bank exactly one finite root')
            controller=entry
        else:children.append(entry)
    if controller is None or not children:raise Unsupported('bank one finite root and affine children')
    cf,ctrl,ctrlarg,cq=controller;inputs={z.name:z.ty for z in it.fields}
    if not isinstance(ctrlarg,FieldExpr) or ctrlarg.base!=NameExpr(ip.name) or ctrlarg.field not in inputs or ctrl.params[1].ty!=inputs[ctrlarg.field]:
        raise Unsupported('bank root closed direct input')
    ci=ctrlarg.field;cp=prepare_finite(model,ctrl.name,cq)
    if cp.state.size>MAX_ORBIT:raise Unsupported('bank full controller orbit budget')
    ext={}
    for top,ty in inputs.items():
        if top==ci:continue
        prod=ps.get(ty.name)
        if prod is None or ty.args or any(z.ty.args or z.ty.name not in ('B','bool') or z.ty.name in reserved for z in prod.fields):
            # Reserved includes declarations; builtin B/Bool names cannot be shadowed.
            raise Unsupported('bank held external Boolean product')
        ext[top]=tuple(f.name for f in prod.fields)
    ctl_types=dict(cp.state.fields);ctl_input=dict(cp.input.fields);used=set();data=[];dependent=False
    memo={}
    for name,fn,arg,queries in children:
        key=(fn.name,json.dumps(queries,sort_keys=True,separators=(',',':')))
        ap=memo.get(key)
        if ap is None:ap=prepare_affine(model,fn.name,queries);memo[key]=ap
        if not isinstance(arg,CallExpr) or arg.callee!=NameExpr(ap.input.name) or len(arg.args)!=len(ap.input.fields):
            raise Unsupported('bank data input constructor')
        wires=[]
        for (target,_),wire in zip(ap.input.fields,arg.args):
            if not isinstance(wire,FieldExpr) or not isinstance(wire.base,FieldExpr):raise Unsupported('bank direct leaf wire')
            top=wire.base.field;leaf=wire.field
            if wire.base.base==NameExpr(sp.name) and top==cf and ctl_types.get(leaf)==B:
                wires.append((target,'controller',cf,leaf));dependent=True
            elif wire.base.base==NameExpr(ip.name) and ((top==ci and ctl_input.get(leaf)==B) or (top in ext and leaf in ext[top])):
                wires.append((target,'external',top,leaf));used.add((top,leaf))
            else:raise Unsupported('bank unproved wire or feedback')
        data.append(DataChild(name,ap,tuple(wires)))
    if not dependent or not {(top,k) for top,leaves in ext.items() for k in leaves}<=used:
        raise Unsupported('bank control dependency / held input coverage')
    return BankPlan(function,cf,ci,cp,tuple(ext.items()),tuple(data))
def verify_bank(model,cert):
    if type(cert) is not dict or type(cert.get('function')) is not str or type(cert.get('controller_field')) is not str or type(cert.get('controller_certificate')) is not dict or type(cert.get('data')) is not list:
        raise Unsupported('bank certificate structure')
    specs={cert['controller_field']:{'backend':'finite','queries':cert['controller_certificate'].get('queries',[])}}
    for c in cert['data']:
        if type(c) is not dict or type(c.get('field')) is not str or c['field'] in specs or type(c.get('certificate')) is not dict:raise Unsupported('bank certificate child')
        specs[c['field']]={'backend':'affine','queries':c['certificate'].get('queries',[])}
    fresh=prepare_bank(model,cert['function'],specs)
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canonical(fresh.certificate())!=canonical(cert):raise Unsupported('bank certificate mismatch')
    return fresh
def observe_bank(p,state,input_,ticks,events):
    if type(ticks) is not int or not 0<=ticks<=MAX_TICKS:raise ValueError('bank horizon')
    if type(state) is not dict or set(state)!={p.controller_field,*[c.field for c in p.data]}:raise ValueError('bank state')
    ext=dict(p.external);cfn=tuple(k for k,_ in p.controller.state.fields)
    def validate(u):
        if type(u) is not dict or set(u)!={p.controller_input_field,*ext}:raise ValueError('bank input fields')
        cv=p.controller.input.value(u[p.controller_input_field])
        for top,leaves in ext.items():
            if type(u[top]) is not dict or set(u[top])!=set(leaves) or any(type(v) is not bool for v in u[top].values()):raise ValueError('bank held Boolean input')
        return cv
    prior=input_;ci=validate(prior);cs=p.controller.state.value(state[p.controller_field]);initial_c=state[p.controller_field];initial_u=input_[p.controller_input_field]
    children={c.field:state[c.field] for c in p.data}
    for c in p.data:c.plan.state.value(children[c.field])
    queries={c.field:{q.name:{'first_hit':None,'first_miss':None} for q in c.plan.queries} for c in p.data}
    matrices={id(c.plan):{} for c in p.data};phases={id(c.plan):{} for c in p.data};powers={id(c.plan):{} for c in p.data};cache={};cursor=0;segments=0;proof_rows=0;c_events=[]
    def segment(end):
        nonlocal cursor,cs,segments,proof_rows
        count=end-cursor;key=(cs,ci);orb=cache.get(key)
        if orb is None:
            orb=controller_orbit(p.controller,cs,ci)
            if len(cache)<1024:cache[key]=orb
        path,mu=orb;L=len(path)-mu
        # One source-certified controller orbit; all children see the same
        # previous state at a tick. No child can affect any other child.
        cv=[dict(zip(cfn,x)) for x in path]
        for c in p.data:
            iv=[{target:(vals[leaf] if origin=='controller' else prior[top][leaf]) for target,origin,top,leaf in c.wires} for vals in cv]
            r=_observe_periodic_affine(c.plan,children[c.field],iv[:mu],iv[mu:],count,prior=queries[c.field],offset=cursor,specialized=matrices[id(c.plan)],phase_cache=phases[id(c.plan)],power_cache=powers[id(c.plan)])
            children[c.field]=r.last_state;queries[c.field]=r.queries;proof_rows+=r.diagnostic['verified_absence_rows']
        cs=path[count if count<mu else mu+(count-mu)%L];cursor=end;segments+=1
    last=-1
    for i,(t,u) in enumerate(events):
        if i>=MAX_EVENTS or type(t) is not int or not last<t<ticks:raise ValueError('bank event order')
        nc=validate(u)
        if u!=prior:segment(t);prior=u;ci=nc
        c_events.append((t,u[p.controller_input_field]));last=t
    segment(ticks)
    co=observe_finite(p.controller,initial_c,initial_u,ticks,c_events)
    if co['last_state']!=dict(zip(cfn,cs)):raise AssertionError('bank final controller mismatch')
    return {'last_state':{p.controller_field:co['last_state'],**children},
            'observations':{p.controller_field:{k:v for k,v in co.items() if k!='last_state'},**{name:{'queries':q} for name,q in queries.items()}},
            'diagnostic':{'segments':segments,'controller_orbits':len(cache),'data_children':len(p.data),'shared_compiled_data_plans':len(matrices),'shared_power_keys':sum(map(len,powers.values())),'verified_absence_rows':proof_rows}}

def run_bank(plan,config):
    import time
    from .verified_observation_assertions import fields,finite_assertions,affine_assertions
    fields(config,['format','components','scenarios'])
    if config['format']!='glyph.verified-coupled-bank.scenarios.v1' or type(config['scenarios']) is not list or not 1<=len(config['scenarios'])<=256:raise ValueError('bank scenarios')
    expected={plan.controller_field:{'backend':'finite','queries':plan.controller.certificate().get('queries',[])},**{
        c.field:{'backend':'affine','queries':c.plan.certificate().get('queries',[])} for c in plan.data}}
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canonical(config['components'])!=canonical(expected):raise ValueError('bank observation contract changed')
    out=[];seen=set();total=0;wall=0.;passed=True
    for s in config['scenarios']:
        fields(s,['name','ticks','initial_state','initial_input','events','assertions'])
        name=s['name']
        if type(name) is not str or not name or name in seen:raise ValueError('bank scenario identity')
        seen.add(name);fields(s['initial_input'],[plan.controller_input_field,*[k for k,_ in plan.external]])
        fields(s['assertions'],[plan.controller_field,*[c.field for c in plan.data]])
        if any(type(v) is not dict for v in s['initial_input'].values()):raise ValueError('bank nested inputs')
        current={k:v.copy() for k,v in s['initial_input'].items()};events=[]
        if type(s['events']) is not list or len(s['events'])>MAX_EVENTS:raise ValueError('bank event budget')
        total+=len(s['events'])
        if total>200000:raise ValueError('bank batch event budget')
        for e in s['events']:
            fields(e,['tick','set']);patch=e['set']
            if type(patch) is not dict or not patch or not set(patch)<=current.keys():raise ValueError('bank patch')
            new=current.copy()
            for top,change in patch.items():
                if type(change) is not dict or not change or not set(change)<=current[top].keys():raise ValueError('bank nested patch')
                new[top]={**current[top],**change}
            current=new;events.append((e['tick'],current))
        t=time.perf_counter();r=observe_bank(plan,s['initial_state'],s['initial_input'],s['ticks'],events);wall+=time.perf_counter()-t
        cf=plan.controller_field
        checks={cf:finite_assertions(plan.controller,s['assertions'][cf],{**r['observations'][cf],'last_state':r['last_state'][cf]})}
        for c in plan.data:checks[c.field]=affine_assertions(c.plan,s['assertions'][c.field],{**r['observations'][c.field],'last_state':r['last_state'][c.field]})
        passed&=all(x['passed'] for group in checks.values() for x in group)
        out.append({'name':name,'ticks':s['ticks'],**r,'assertions':checks})
    return {'format':'glyph.verified-coupled-bank.results.v1','source_sha256':plan.controller.sha,'function':plan.function,'all_pass':passed,'scenarios':out,'build_ms':0.,'native_process_count':0,'native_execution_ms':0.,'reference_execution_ms':wall*1000}
