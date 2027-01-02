"""Exact periodic held-input observations without expanding event timelines.

For each independent modular translation shard, one cycle is a fixed
addition D. Each position i of the period gives a separate arithmetic
progression s+prefix[i]+kD. Count and earliest matching step are obtained
by exact floor sums, then mapped back to original tick time. Other shards
use a bounded orbit of complete *period boundary* states, recording the
entire phase trajectory. No independence assumption outside source proof.
"""
import time,subprocess
from .verified_bit_portfolio import _parse,_tree,pack,unpack,FORMAT,PACKED_FORMAT,checked_bits,MAX_ORBIT,MAX_ORBIT_WORK
from .verified_alu_sim import modular_stats
from .verified_alu_native import NativeStats
from .verified_region import Unsupported

PERIODIC_FORMAT='glyph.verified-bit-periodic.scenarios.v1'
PACKED_PERIODIC_FORMAT='glyph.verified-bit-periodic-packed.scenarios.v1'
MAX_PERIOD=4096
MAX_BATCH_PHASES=65536

def _parse_periodic(p,c):
    if type(c) is not dict or set(c)!={'format','observe','scenarios'} or c['format'] not in (PERIODIC_FORMAT,PACKED_PERIODIC_FORMAT):raise ValueError('periodic bit scenario format')
    if type(c['scenarios']) is not list or not 1<=len(c['scenarios'])<=256:raise ValueError('periodic scenario budget')
    packed=c['format']==PACKED_PERIODIC_FORMAT
    it=_tree(p.cert['input_leaves']);adapt=[];patterns=[];total=0
    for s in c['scenarios']:
        if type(s) is not dict or set(s)!=({'name','ticks','initial_state_bits','period','assertions'} if packed else {'name','ticks','initial_state','period','assertions'}):raise ValueError('periodic scenario fields')
        period=s['period'];pattern=[]
        if type(period) is not list or not 1<=len(period)<=MAX_PERIOD:raise ValueError('period spans')
        for span in period:
            if type(span) is not dict or set(span)!=({'ticks','input_bits'} if packed else {'ticks','input'}) or type(span['ticks']) is not int or not 1<=span['ticks']<=MAX_PERIOD or len(pattern)+span['ticks']>MAX_PERIOD:raise ValueError('period length')
            u=checked_bits(span['input_bits'],p.cert['input_width']) if packed else pack(it,span['input']);pattern.extend([u]*span['ticks'])
        total+=len(pattern)
        if total>MAX_BATCH_PHASES:raise ValueError('period batch phase budget')
        patterns.append(tuple(pattern))
        # Reuse strict typed state, query, tick, and assertion validation;
        # every period input is already validated, no per-tick expansion.
        common={'name':s['name'],'ticks':s['ticks'],'events':[],'assertions':s['assertions']}
        adapt.append({**common,'initial_state_bits':s['initial_state_bits'],'initial_input_bits':period[0]['input_bits']} if packed else {**common,'initial_state':s['initial_state'],'initial_input':period[0]['input']})
    st,obs,bits,paths,items=_parse(p,{'format':PACKED_FORMAT if packed else FORMAT,'observe':c['observe'],'scenarios':adapt})
    return st,obs,bits,paths,[(name,s,n,pat,checks) for (name,s,_,n,_,checks),pat in zip(items,patterns)]

def _record(r,count,on,off):
    r['count_true']+=count
    if on is not None and (r['first_true'] is None or on<r['first_true']):r['first_true']=on
    if off is not None and (r['first_false'] is None or off<r['first_false']):r['first_false']=off

def _delta(v,pattern):
    w=v['width'];mask=(1<<w)-1;off=v['input_offset'];pre=[];d=0
    for u in pattern:
        i=sum(((u>>j)&1)<<k for k,j in enumerate(v['controls']));op=v['operations'][i]
        if op not in ('add','sub','hold'):return None
        a=(u>>off)&mask
        d=(d+(a if op=='add' else -a if op=='sub' else 0))&mask
        pre.append(d)
    return tuple(pre)

def _translation(v,s,pattern,n,bits,stats,prefix,native=None):
    lo=v['state_offset'];w=v['width'];mask=(1<<w)-1;L=len(pattern);q,tail=divmod(n,L)
    x=(s>>lo)&mask;D=prefix[-1];local=tuple(j-lo for j in bits if lo<=j<lo+w)
    if q and local:
        for i,off in enumerate(prefix,1):
            # modular_stats indexes 1..q, whereas cycle index is 0..q-1.
            start=(x+off-D)&mask
            z=native.batch(q,start,D,local) if native else {j:modular_stats(q,start,D,j) for j in local}
            for j,(count,on,off_) in z.items():
                _record(stats[lo+j],count,None if on is None else (on-1)*L+i,None if off_ is None else (off_-1)*L+i)
    end=(x+q*D)&mask
    for i,off in enumerate(prefix[:tail],1):
        y=(end+off)&mask;t=q*L+i
        for j in local:
            b=y>>j&1;_record(stats[lo+j],b,t if b else None,None if b else t)
    if tail:end=(end+prefix[tail-1])&mask
    return (s&~(mask<<lo))|(end<<lo)

def _orbit(p,s,n,pattern,group,bits,stats,budget):
    mask=sum(1<<j for j in group);x=s&mask;L=len(pattern);q,tail=divmod(n,L);local=tuple(j for j in bits if j in group)
    boundary=[x];seen={x:0};wave=[];mu=None;cycle=None
    def phase(old,inputs):
        budget[0]-=1
        if budget[0]<0:raise Unsupported('periodic exact boundary orbit work budget; no approximate result')
        z=old|(inputs<<p.cert['state_width'])
        return sum(p.manager.evaluate(p.roots[j],z)<<j for j in group)
    for k in range(q):
        if len(wave)>=MAX_ORBIT:raise Unsupported('periodic boundary orbit size budget')
        path=[]
        for u in pattern:x=phase(x,u);path.append(x)
        wave.append(tuple(path));boundary.append(x)
        if x in seen:mu=seen[x];cycle=len(wave)-mu;break
        seen[x]=len(wave)
    def wave_index(k):return k if k<len(wave) else mu+(k-mu)%cycle
    if cycle is None:full_head=q;reps=rem=0
    else:full_head=mu;reps,rem=divmod(q-mu,cycle)
    for j in local:
        counts=[sum(z>>j&1 for z in path) for path in wave]
        total=sum(counts[:full_head])
        if cycle:total+=reps*sum(counts[mu:mu+cycle])+sum(counts[mu:mu+rem])
        on=off=None
        for k,path in enumerate(wave[:q]):
            for i,z in enumerate(path,1):
                if z>>j&1:
                    if on is None:on=k*L+i
                elif off is None:off=k*L+i
                if on is not None and off is not None:break
            if on is not None and off is not None:break
        _record(stats[j],total,on,off)
    x=boundary[q] if q<len(boundary) else boundary[wave_index(q)]
    for i,u in enumerate(pattern[:tail],1):
        x=phase(x,u);t=q*L+i
        for j in local:
            b=x>>j&1;_record(stats[j],b,t if b else None,None if b else t)
    return (s&~mask)|x

def run_periodic(p,config,*,executor='auto'):
    if executor not in ('auto','reference','native','compiled'):raise ValueError('periodic executor')
    st,observe,bits,paths,items=_parse_periodic(p,config);plans=[];units=0
    from .verified_bit_constant_word import discover as discover_constants,periodic_reference as constant_period
    constants=discover_constants(p) if executor!='compiled' else {}
    from .verified_bit_saturating_word import discover as discover_sat,periodic_reference as sat_period
    sats=discover_sat(p,constants) if executor!='compiled' else {}
    for name,state,n,pattern,checks in items:
        trans=[];orbits=list(p.orbits)
        for v in p.alu.vectors if p.alu else ():
            pre=_delta(v,pattern);group=tuple(range(v['state_offset'],v['state_offset']+v['width']))
            if pre is None:orbits.append(group)
            else:
                trans.append((v,pre))
                if n//len(pattern)>=65536:units+=len(pattern)*sum(j in group for j in bits)
        plans.append((name,state,n,pattern,checks,trans,orbits))
    native=None;build=0.
    if executor=='native' or executor=='auto' and units>=8192:
        if not any(x[-2] for x in plans):raise Unsupported('no periodic modular translation')
        t=time.perf_counter()
        try:native=NativeStats().__enter__()
        except (Unsupported,OSError,subprocess.SubprocessError):
            if executor=='native':raise
        build=(time.perf_counter()-t)*1000
    compiled=None
    if executor=='compiled':
        from .verified_bit_periodic_compiled import CompiledPeriodicSession
        t=time.perf_counter();compiled=CompiledPeriodicSession(p).__enter__();build=(time.perf_counter()-t)*1000
    budget=[MAX_ORBIT_WORK];rows=[];all_pass=True;t=time.perf_counter()
    try:
        for name,state,n,pattern,checks,trans,orbits in plans:
            stats={j:{'count_true':state>>j&1,'first_true':0 if state>>j&1 else None,'first_false':None if state>>j&1 else 0} for j in bits}
            if compiled:state,stats=compiled.run(state,n,pattern,bits)
            else:
                for v,pre in trans:state=_translation(v,state,pattern,n,bits,stats,pre,native)
                for group in orbits:
                    state=constant_period(group,constants[group],state,n,pattern,bits,stats) if group in constants else sat_period(group,sats[group],state,n,pattern,bits,stats) if group in sats else _orbit(p,state,n,pattern,group,bits,stats,budget)
            measured={k:stats[j] for k,j in zip(observe,bits)};results=[]
            for a in checks:
                j=paths[a['field']];value=a['value'];kind=a['kind']
                if kind=='final':actual=bool(state>>j&1);passed=actual==value;extra={'observed':actual}
                else:
                    r=stats[j];count=r['count_true'] if value else n+1-r['count_true'];first=r['first_true'] if value else r['first_false']
                    passed=count==0 if kind=='never' else count>0 if kind=='eventually' else count==n+1
                    extra={'count':count,'first_tick':first}
                all_pass&=passed;results.append({**a,**extra,'passed':passed})
            rows.append({'name':name,'ticks':n,'period_length':len(pattern),'complete_periods':n//len(pattern),'tail_ticks':n%len(pattern),'last_state':unpack(st,state),'observations':measured,'assertions':results,'selected_engines':{'translation_vectors':[v for v,_ in trans],'boundary_orbits':[g for g in orbits if g not in constants and g not in sats],'saturating_words':[{'state_bits':g,'input_bits':sats[g][0],**sats[g][1]} for g in orbits if g in sats], 'constant_words':[{'state_bits':g,'input_bits':constants[g][0],**constants[g][1]} for g in orbits if g in constants]}})
    finally:
        if native:native.__exit__(None,None,None)
        if compiled:compiled.__exit__(None,None,None)
    return {'format':'glyph.verified-bit-periodic.results.v1','all_pass':all_pass,'source_certificate':p.cert,'partition_certificate':p.partition_certificate(),'native_modular':native is not None,'compiled_periodic':compiled is not None,'native_estimated_units':units,'build_ms':build,'execution_ms':(time.perf_counter()-t)*1000,'boundary_orbit_steps':None if compiled else MAX_ORBIT_WORK-budget[0],
            'execution_plan':compiled.execution_plan if compiled else {'mode':('reference-saturating-constant-and-orbit-shards' if sats else 'reference-constant-and-orbit-shards' if constants else 'reference-shards') if not native else 'native-floor-sum-with-reference-orbits'},
            'scenario_selected_engines_scope':'source-derived per-pattern plan; execution_plan identifies actual compiled route' if compiled else 'executed reference/native shard routes',
            'scenarios':rows}
