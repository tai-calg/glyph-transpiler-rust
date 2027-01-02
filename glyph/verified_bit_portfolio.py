"""Exact typed Boolean observation portfolio, independent source-proved shards.

Canonical BDD roots define the synchronous transition. A shard may read held
inputs and its OWN old state only. Entire modular vectors are recognized by
canonical equality; arbitrary other closed components use bounded exact orbit
summaries. No approximate answer, unproved cross-shard edge, or dropped query.
"""
from dataclasses import dataclass
from .verified_rtl_source_bdd import _source,discover,discover_semantic_vectors
from .verified_alu_sim import Plan as ALUPlan,run as alu_run,modular_stats
from .verified_alu_native import NativeStats
from .verified_region import Unsupported,MAX_TICKS,MAX_EVENTS
import time,subprocess,json

MAX_ORBIT=32768
MAX_ORBIT_WORK=2_000_000
FORMAT='glyph.verified-bit.scenarios.v1'
PACKED_FORMAT='glyph.verified-bit-packed.scenarios.v1'

def checked_bits(x,width):
    if type(x) is not int or not 0<=x<1<<width:raise ValueError('packed bit value/width')
    return x

@dataclass(frozen=True)
class Portfolio:
    cert:dict
    manager:object
    roots:tuple
    alu:object
    orbits:tuple
    state_support:tuple
    # In-memory exact candidate evidence. Not added to historical certificate.
    semantic_vectors:tuple=()
    def partition_certificate(self):
        return {'mode':'glyph_source_bit_partition_v1','modular_vectors':self.alu.vectors if self.alu else (),
                'orbit_shards':self.orbits,
                'state_support':self.state_support}

def verify(model,source_certificate,partition_certificate):
    """Reconstruct independently from source; no supplied plan or result trusted."""
    if type(source_certificate) is not dict or type(source_certificate.get('function')) is not str or type(partition_certificate) is not dict:
        raise Unsupported('bit portfolio certificate shape')
    primitive=source_certificate.get('source_logic')
    if primitive not in (None,'canonical-primitives-v1'):raise Unsupported('unknown source primitive certificate')
    diag=source_certificate.get('source_diagnostics')
    if diag not in (None,'concrete-lanes-v1'):raise Unsupported('unknown source diagnostic certificate')
    sm=source_certificate.get('state_guard_mode');dispatch=source_certificate.get('source_dispatch')
    if sm not in (None,'bounded-canonical-v1') or dispatch not in (None,'semantic-vector-controls-v1') or (sm is None)!=(dispatch is None):raise Unsupported('unknown source dispatch certificate')
    fresh=prepare(model,source_certificate['function'],direct_logic=primitive is not None,packed_diagnostics=diag is not None,semantic_dispatch=sm is not None)
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canonical(fresh.cert)!=canonical(source_certificate) or canonical(fresh.partition_certificate())!=canonical(partition_certificate):
        raise Unsupported('bit portfolio certificate mismatch')
    return fresh

def prepare(model,function,*,direct_logic=True,packed_diagnostics=True,semantic_dispatch=True):
    _,_,c,man,roots=_source(model,function,direct_mux=True,direct_logic=direct_logic,packed_diagnostics=packed_diagnostics,allow_state_guards=semantic_dispatch)
    c={**c,'proof_scope':'complete typed source Boolean decision diagram; independent concrete diagnostics; no machine-code formal proof','source_mux':'direct-shannon'}
    if direct_logic:c['source_logic']='canonical-primitives-v1'
    if semantic_dispatch:c['source_dispatch']='semantic-vector-controls-v1'
    sw=c['state_width']
    # Discovery may run out of its additional proof budget. The complete
    # source BDD already exists: use only its original roots for orbit fallback.
    try:vectors=discover_semantic_vectors(c,man,roots) if semantic_dispatch else discover(c,man,roots,simulation=True)
    except Unsupported:vectors=()
    support=[man.support((r,)) & set(range(sw)) for r in roots]
    # Weakly connected components of *semantic* state dependencies.
    # Union each full candidate vector even if a particular bit has no edge.
    parent=list(range(sw))
    def find(x):
        while parent[x]!=x:
            parent[x]=parent[parent[x]];x=parent[x]
        return x
    def union(a,b):parent[find(a)]=find(b)
    for j,reads in enumerate(support):
        for k in reads:union(j,k)
    for p in vectors:
        lo=p['state_offset']
        for j in range(lo+1,lo+p['width']):union(lo,j)
    groups={}
    for j in range(sw):groups.setdefault(find(j),[]).append(j)
    picked=[];orbits=[]
    for g in groups.values():
        group=set(g)
        chosen=[p for p in vectors if set(range(p['state_offset'],p['state_offset']+p['width']))==group]
        if len(chosen)==1:picked.extend(chosen)
        else:orbits.append(tuple(g))
        if any(not support[j]<=group for j in g):raise AssertionError('unclosed BDD shard')
    alu=ALUPlan(c,man,roots,tuple(picked),()) if picked else None
    return Portfolio(c,man,roots,alu,tuple(orbits),tuple(tuple(sorted(x)) for x in support),tuple(vectors) if semantic_dispatch else ())

def _tree(leaves):
    root={}
    for i,path in enumerate(leaves):
        node=root
        for k in path[:-1]:node=node.setdefault(k,{})
        node[path[-1]]=i
    return root

def pack(tree,value):
    if type(tree) is int:
        if type(value) is not bool:raise ValueError('Boolean leaf required')
        return int(value)<<tree
    if type(value) is not dict or set(value)!=set(tree):raise ValueError('typed product fields')
    return sum(pack(v,value[k]) for k,v in tree.items())

def unpack(tree,value):
    if type(tree) is int:return bool(value>>tree&1)
    return {k:unpack(v,value) for k,v in tree.items()}

def _orbit(plan,group,state,inputs,n,bits,budget):
    """Post-step count/first hit/miss using exact per-constant-input orbit."""
    mask=sum(1<<j for j in group);x=state&mask
    path=[x];seen={x:0};mu=None;period=None
    while len(path)<=n:
        budget[0]-=1
        if budget[0]<0 or len(path)>MAX_ORBIT:raise Unsupported('exact bit portfolio orbit budget; no approximate result')
        z=path[-1]|(inputs<<plan.cert['state_width'])
        x=sum(plan.manager.evaluate(plan.roots[j],z)<<j for j in group)
        if x in seen:mu=seen[x];period=len(path)-mu;break
        seen[x]=len(path);path.append(x)
    def at(t):
        return path[t] if t<len(path) else path[mu+(t-mu)%period]
    if mu is None:head=path[1:];cycle=();q=0;rem=0
    else:
        # post-step sequence starts at 1; if mu is zero, rotate by one.
        start=max(1,mu);head=path[1:start]
        cycle=tuple(at(t) for t in range(start,start+period))
        q,rem=divmod(n-len(head),period)
    out={}
    for j in bits:
        def b(x):return x>>j&1
        count=sum(map(b,head))+q*sum(map(b,cycle))+sum(map(b,cycle[:rem]))
        def first(want):
            for i,x in enumerate(head,1):
                if b(x)==want:return i
            for i,x in enumerate(cycle[:min(len(cycle),n-len(head))],len(head)+1):
                if b(x)==want:return i
            return None
        out[j]=(count,first(1),first(0))
    return at(n),out

def _parse(p,config):
    if type(config) is not dict or set(config)!={'format','observe','scenarios'} or config['format'] not in (FORMAT,PACKED_FORMAT):raise ValueError('typed bit portfolio config')
    packed=config['format']==PACKED_FORMAT
    st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);paths={'.'.join(x):i for i,x in enumerate(p.cert['state_leaves'])}
    observe=config['observe']
    if type(observe) is not list or any(type(k) is not str or k not in paths for k in observe) or len(set(observe))!=len(observe):raise ValueError('observe must list unique Boolean leaf paths')
    bits=tuple(paths[k] for k in observe);seen=set();items=[];total_events=0
    ss=config['scenarios']
    if type(ss) is not list or not 1<=len(ss)<=256:raise ValueError('scenario budget')
    for s in ss:
        if type(s) is not dict or set(s)!=({'name','ticks','initial_state_bits','initial_input_bits','events','assertions'} if packed else {'name','ticks','initial_state','initial_input','events','assertions'}):raise ValueError('scenario fields')
        name=s['name'];n=s['ticks']
        if type(name) is not str or not name or name in seen:raise ValueError('scenario identity')
        seen.add(name)
        if type(n) is not int or not 0<=n<=MAX_TICKS:raise ValueError('horizon')
        if packed:x=checked_bits(s['initial_state_bits'],p.cert['state_width']);u=checked_bits(s['initial_input_bits'],p.cert['input_width'])
        else:x=pack(st,s['initial_state']);u=pack(it,s['initial_input'])
        prior=0;e=[]
        es=s['events']
        if type(es) is not list or len(es)>MAX_EVENTS:raise ValueError('events budget')
        total_events+=len(es)
        if total_events>200000:raise ValueError('batch event budget')
        for row in es:
            if packed:
                if type(row) is not list or len(row)!=2 or type(row[0]) is not int or not prior<row[0]<n:raise ValueError('packed event ordering/input')
                prior=row[0];e.append((prior,checked_bits(row[1],p.cert['input_width'])))
            else:
                if type(row) is not dict or set(row)!={'tick','input'} or type(row['tick']) is not int or not prior<row['tick']<n:raise ValueError('event ordering/input')
                prior=row['tick'];e.append((prior,pack(it,row['input'])))
        checks=s['assertions'];ns=set()
        if type(checks) is not list or len(checks)>128:raise ValueError('assertions budget')
        for a in checks:
            if type(a) is not dict or set(a)!={'name','kind','field','value'} or type(a['name']) is not str or not a['name'] or a['name'] in ns or type(a['value']) is not bool or type(a['field']) is not str or a['field'] not in paths or a['kind'] not in ('final','never','eventually','always'):raise ValueError('invalid typed bit assertion')
            if a['kind']!='final' and a['field'] not in observe:raise ValueError('temporal assertion requires observed leaf')
            ns.add(a['name'])
        items.append((name,x,u,n,tuple(e),checks))
    return st,observe,bits,paths,items

def run(p,config,*,executor='auto',_resident_native=None,_resident_compiled=None):
    """No compiler necessary; optional native ALU count kernel on large batches.
    The auto estimate is a lifecycle heuristic, not a correctness criterion:
    reference and native use the same full source proof and observer semantics.
    """
    if executor not in ('auto','reference','native','compiled'):raise ValueError('bit executor')
    st,observe,bits,paths,items=_parse(p,config)
    from .verified_bit_constant_word import discover as discover_constants,event_reference as constant_event
    constants=discover_constants(p) if executor!='compiled' else {}
    from .verified_bit_saturating_word import discover as discover_sat,event_reference as sat_event
    sats=discover_sat(p,constants) if executor!='compiled' else {}
    alu_bits=set()
    if p.alu:
        for v in p.alu.vectors:alu_bits.update(range(v['state_offset'],v['state_offset']+v['width']))
    ab=tuple(j for j in bits if j in alu_bits);mask=sum(1<<j for j in alu_bits)
    # Recalibrated after v54 early-hit search: ~80 ms build vs ~8 ms
    # saving for ~600 long modular bit observations. Include a margin.
    # Only count proven add/sub spans >=2^16 ticks; other cases don't pay build.
    units=0
    if p.alu:
        for _,_,u,n,events,_ in items:
            start=0
            for stop,new in (*events,(n,u)):
                if stop-start>=65536:
                    for v in p.alu.vectors:
                        k=sum(((u>>j)&1)<<i for i,j in enumerate(v['controls']))
                        if v['operations'][k] in ('add','sub'):units+=sum(v['state_offset']<=j<v['state_offset']+v['width'] for j in ab)
                u=new;start=stop
    if _resident_native is not None and (type(_resident_native) is not NativeStats or _resident_native.fn is None):raise Unsupported('unqualified resident native kernel')
    # Lifecycle-only heuristic, calibrated on cold source-prepared batches:
    # mixed 15 finite bits crossed between 2048 and 4096 events; the 7-bit
    # queue crossed between 4096 and 8192. A conservative margin avoids
    # eagerly compiling small/unsupported cases. No correctness implication.
    event_units=sum(len(row[4]) for row in items)*sum(len(g) for g in p.orbits)
    hybrid_auto=False;hybrid_fallback=None
    if executor=='auto' and _resident_native is None and _resident_compiled is None and event_units>=100000:
        from .verified_bit_hybrid_events import event_strategy
        try:hybrid_auto=event_strategy(p)=='partitioned-hybrid-events'
        except Unsupported as e:hybrid_fallback=str(e)
    want_native=bool(not hybrid_auto and p.alu and ab and (executor=='native' or executor=='auto' and _resident_compiled is None and units>=(1 if _resident_native else 8192)))
    if executor=='native' and not want_native:raise Unsupported('no native modular observer in this portfolio')
    native=_resident_native if want_native else None;build=0.0;fallback=None;owned=False
    if want_native and native is None:
        t=time.perf_counter()
        try:native=NativeStats().__enter__();owned=True
        except (Unsupported,OSError,subprocess.SubprocessError) as e:
            if executor=='native':raise
            fallback=str(e)
        build=(time.perf_counter()-t)*1000
    compiled=None;compiled_owned=False
    if executor=='compiled' or executor=='auto' and (_resident_compiled is not None or hybrid_auto):
        from .verified_bit_compiled import CompiledBitSession
        if _resident_compiled is not None:
            if type(_resident_compiled) is not CompiledBitSession or _resident_compiled.plan is not p or _resident_compiled.fn is None:raise Unsupported('unqualified compiled resident kernel')
            compiled=_resident_compiled
        else:
            btime=time.perf_counter()
            try:compiled=CompiledBitSession(p).__enter__();compiled_owned=True
            except (Unsupported,OSError,subprocess.SubprocessError) as e:
                if executor=='compiled':raise
                hybrid_fallback=str(e)
            build+=(time.perf_counter()-btime)*1000
    all_pass=True;rows=[];budget=[MAX_ORBIT_WORK];native_diag={};t=time.perf_counter()
    try:
        for name,state,inputs,n,events,checks in items:
            if compiled is not None:
                state,stats=compiled.run(state,inputs,n,events,bits)
                if compiled.last_diagnostics is not None:
                    for k,v in compiled.last_diagnostics.items():native_diag[k]=native_diag.get(k,0)+v
            else:
                stats={j:{'count_true':state>>j&1,'first_true':0 if state>>j&1 else None,'first_false':None if state>>j&1 else 0} for j in bits}
                if p.alu:
                    z=alu_run(p.alu,state,inputs,n,events,ab,stats_engine=native.stats if native else modular_stats,batch_stats_engine=native.batch if native else None)
                    state=(state&~mask)|(z['last_state_bits']&mask);stats.update(z['observations'])
                start=0;u=inputs
                for stop,new in (*events,(n,inputs)):
                    k=stop-start
                    if k:
                        for group in p.orbits:
                            m=sum(1<<j for j in group);gb=tuple(j for j in bits if j in group)
                            end,obs=constant_event(group,constants[group],state,u,k,gb) if group in constants else sat_event(group,sats[group],state,u,k,gb) if group in sats else _orbit(p,group,state,u,k,gb,budget)
                            state=(state&~m)|end
                            for j,(count,on,off) in obs.items():
                                r=stats[j];r['count_true']+=count
                                if on is not None and r['first_true'] is None:r['first_true']=start+on
                                if off is not None and r['first_false'] is None:r['first_false']=start+off
                    u=new;start=stop
            measured={k:stats[j] for k,j in zip(observe,bits)};results=[]
            for a in checks:
                j=paths[a['field']];value=a['value'];kind=a['kind']
                if kind=='final':actual=bool(state>>j&1);passed=actual==value;extra={'observed':actual}
                else:
                    r=stats[j];count=r['count_true'] if value else n+1-r['count_true'];first=r['first_true'] if value else r['first_false']
                    passed=count==0 if kind=='never' else count>0 if kind=='eventually' else count==n+1
                    extra={'count':count,'first_tick':first}
                all_pass&=passed;results.append({**a,**extra,'passed':passed})
            rows.append({'name':name,'ticks':n,'last_state':unpack(st,state),'observations':measured,'assertions':results})
    finally:
        if owned:native.__exit__(None,None,None)
        if compiled_owned:compiled.__exit__(None,None,None)
    return {'format':'glyph.verified-bit.results.v1','all_pass':all_pass,'source_certificate':p.cert,'partition_certificate':p.partition_certificate(),
            'selected_engines':{'modular_vectors':p.alu.vectors if p.alu else (), 'orbit_shards':tuple(g for g in p.orbits if g not in constants and g not in sats), 'saturating_words':[{'state_bits':g,'input_bits':info[0],**info[1]} for g,info in sats.items()], 'constant_words':[{'state_bits':g,'input_bits':info[0],**info[1]} for g,info in constants.items()],'native_modular':native is not None,'whole_compiled':compiled is not None,'resident_compiled_reused':compiled is not None and not compiled_owned,'resident_native_reused':native is not None and not owned,'native_estimated_units':units,'native_fallback':fallback,'hybrid_estimated_event_bit_units':event_units,'hybrid_auto_selected':hybrid_auto,'hybrid_auto_fallback':hybrid_fallback},
            'build_ms':build,'execution_ms':(time.perf_counter()-t)*1000,'orbit_steps':None if compiled else MAX_ORBIT_WORK-budget[0],
            'execution_plan':compiled.execution_plan if compiled else {'mode':'native-floor-sum-with-reference-orbits' if native else 'reference-saturating-constant-and-orbit-shards' if sats else 'reference-constant-and-orbit-shards' if constants else 'reference-shards'},'execution_diagnostics':native_diag or None,'scenarios':rows}


class BitSession:
    """Resident source proof and optionally compiled arithmetic kernel.
    Each run validates every scenario afresh; no cached scenario outcomes.
    Explicit native enablement charges its build cost to session setup.
    """
    def __init__(self,p,*,native=False,compiled=False):
        if type(native) is not bool or type(compiled) is not bool or native and compiled:raise ValueError('resident executor flags')
        self.plan=p;self.enable_native=native;self.enable_compiled=compiled;self.kernel=None;self.open=False;self.setup_ms=0.
    def __enter__(self):
        if self.open:raise RuntimeError('bit session already open')
        t=time.perf_counter()
        if self.enable_native:
            if self.plan.alu is None:raise Unsupported('no modular vector for resident kernel')
            self.kernel=NativeStats().__enter__()
        elif self.enable_compiled:
            from .verified_bit_compiled import CompiledBitSession
            self.kernel=CompiledBitSession(self.plan).__enter__()
        self.setup_ms=(time.perf_counter()-t)*1000;self.open=True
        return self
    def __exit__(self,*exc):
        try:
            if self.kernel:self.kernel.__exit__(*exc)
        finally:self.open=False;self.kernel=None
    def run(self,config,*,executor='auto'):
        if not self.open:raise RuntimeError('bit session is closed')
        return run(self.plan,config,executor=executor,_resident_native=self.kernel if self.enable_native else None,_resident_compiled=self.kernel if self.enable_compiled else None)
