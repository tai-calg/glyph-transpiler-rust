"""Exact piecewise input schedules. Each block explicitly supplies a finite
horizon and either held input changes or a repeated period. No extrapolation
outside that block. Compose initial-inclusive observations at shared boundaries.
"""
from contextlib import ExitStack
import subprocess,time
from .verified_region import Unsupported,MAX_TICKS,MAX_EVENTS
from .verified_bit_portfolio import _parse,PACKED_FORMAT,checked_bits,unpack,_orbit,MAX_ORBIT_WORK
from .verified_bit_periodic import _delta,_translation,_orbit as period_orbit,MAX_PERIOD,MAX_BATCH_PHASES
from .verified_alu_sim import run as alu_run,modular_stats

FORMAT='glyph.verified-bit-blocks.scenarios.v1'
MAX_BLOCKS=4096
MAX_NATIVE_WORK=2_000_000

def parse_blocks(p,config):
    if type(config) is not dict or set(config)!={'format','observe','scenarios'} or config['format']!=FORMAT:raise ValueError('bit block scenario format')
    ss=config['scenarios']
    if type(ss) is not list or not 1<=len(ss)<=256:raise ValueError('block scenario budget')
    adapted=[];schedules=[];nb=ne=np=0; iw=p.cert['input_width']
    for row in ss:
        if type(row) is not dict or set(row)!={'name','initial_state_bits','blocks','assertions'}:raise ValueError('block scenario fields')
        blocks=row['blocks']
        if type(blocks) is not list or len(blocks)>MAX_BLOCKS:raise ValueError('block count')
        nb+=len(blocks)
        if nb>MAX_BLOCKS:raise ValueError('batch block budget')
        total=0;pattern=[]
        for b in blocks:
            if type(b) is not dict or type(b.get('ticks')) is not int or not 1<=b['ticks']<=MAX_TICKS:raise ValueError('positive block horizon')
            n=b['ticks'];total+=n
            if total>MAX_TICKS:raise ValueError('scenario total horizon')
            kind=b.get('kind')
            if kind=='events':
                if set(b)!={'kind','ticks','initial_input_bits','events'}:raise ValueError('event block fields')
                u=checked_bits(b['initial_input_bits'],iw);es=b['events']
                if type(es) is not list or len(es)>MAX_EVENTS:raise ValueError('block event count')
                ne+=len(es)
                if ne>200000:raise ValueError('batch event budget')
                parsed=[];last=0
                for e in es:
                    if type(e) is not list or len(e)!=2 or type(e[0]) is not int or not last<e[0]<n:raise ValueError('block event ordering')
                    last=e[0];parsed.append((last,checked_bits(e[1],iw)))
                pattern.append((kind,n,u,tuple(parsed)))
            elif kind=='periodic':
                if set(b)!={'kind','ticks','period'}:raise ValueError('period block fields')
                pat=[]
                if type(b['period']) is not list or not 1<=len(b['period'])<=MAX_PERIOD:raise ValueError('block period spans')
                for span in b['period']:
                    if type(span) is not dict or set(span)!={'ticks','input_bits'} or type(span['ticks']) is not int or not 1<=span['ticks']<=MAX_PERIOD or len(pat)+span['ticks']>MAX_PERIOD:raise ValueError('block period length')
                    pat.extend([checked_bits(span['input_bits'],iw)]*span['ticks'])
                np+=len(pat)
                if np>MAX_BATCH_PHASES:raise ValueError('batch period phase budget')
                pattern.append((kind,n,tuple(pat),()))
            else:raise ValueError('unknown block kind')
        adapted.append({'name':row['name'],'ticks':total,'initial_state_bits':row['initial_state_bits'],'initial_input_bits':0,'events':[],'assertions':row['assertions']})
        schedules.append(pattern)
    st,names,bits,paths,items=_parse(p,{'format':PACKED_FORMAT,'observe':config['observe'],'scenarios':adapted})
    return st,names,bits,paths,[(name,state,n,blocks,checks) for (name,state,_,n,_,checks),blocks in zip(items,schedules)]

def initial(state,bits):
    return {j:{'count_true':state>>j&1,'first_true':0 if state>>j&1 else None,'first_false':None if state>>j&1 else 0} for j in bits}

def event_reference(p,state,n,u,events,bits,budget,constants=None,sats=None):
    from .verified_bit_constant_word import event_reference as constant_event
    from .verified_bit_saturating_word import event_reference as sat_event,periodic_reference as sat_period
    sats={} if sats is None else sats
    constants={} if constants is None else constants
    stats=initial(state,bits)
    if p.alu:
        ab=tuple(j for j in bits if any(v['state_offset']<=j<v['state_offset']+v['width'] for v in p.alu.vectors))
        mask=sum(((1<<v['width'])-1)<<v['state_offset'] for v in p.alu.vectors)
        z=alu_run(p.alu,state,u,n,events,ab,stats_engine=modular_stats)
        state=(state&~mask)|(z['last_state_bits']&mask);stats.update(z['observations'])
    start=0
    for stop,new in (*events,(n,u)):
        if stop>start:
            for group in p.orbits:
                m=sum(1<<j for j in group);gb=tuple(j for j in bits if j in group)
                end,obs=constant_event(group,constants[group],state,u,stop-start,gb) if group in constants else sat_event(group,sats[group],state,u,stop-start,gb) if group in sats else _orbit(p,group,state,u,stop-start,gb,budget);state=(state&~m)|end
                for j,(c,on,off) in obs.items():
                    r=stats[j];r['count_true']+=c
                    if on is not None and r['first_true'] is None:r['first_true']=start+on
                    if off is not None and r['first_false'] is None:r['first_false']=start+off
        u=new;start=stop
    return state,stats

def period_reference(p,state,n,pattern,bits,budget,constants=None,sats=None):
    from .verified_bit_constant_word import periodic_reference as constant_period
    from .verified_bit_saturating_word import event_reference as sat_event,periodic_reference as sat_period
    sats={} if sats is None else sats
    constants={} if constants is None else constants
    stats=initial(state,bits);groups=list(p.orbits)
    for v in p.alu.vectors if p.alu else ():
        pre=_delta(v,pattern)
        if pre is None:groups.append(tuple(range(v['state_offset'],v['state_offset']+v['width'])))
        else:state=_translation(v,state,pattern,n,bits,stats,pre)
    for g in groups:state=constant_period(g,constants[g],state,n,pattern,bits,stats) if g in constants else sat_period(g,sats[g],state,n,pattern,bits,stats) if g in sats else period_orbit(p,state,n,pattern,g,bits,stats,budget)
    return state,stats

def merge(stats,part,before,offset):
    for j,r in stats.items():
        q=part[j];r['count_true']+=q['count_true']-(before>>j&1)
        for k in ('first_true','first_false'):
            if r[k] is None and q[k] is not None:r[k]=offset+q[k]

def compiled_work_bound(session,kind,n,arg,es):
    """Conservative source-independent upper bound, never rely on reset limits."""
    if session.strategy in ('legacy-modular','translation'):return 0
    if session.strategy=='finite-table':
        groups=[tuple(range(session.sw))]
    else:groups=[sh['state_bits'] for sh in session.execution_plan['shards'] if sh['kind']=='finite-table']
    wide=[sh['state_bits'] for sh in session.execution_plan.get('shards',[]) if sh['kind']=='bdd-orbit']
    # Wide orbit uses one bounded first traversal and at most one cycle replay.
    # The direct short path can take eight boundaries even for a 1-bit group.
    caps=[max(8,2*min(32768,1<<len(g))) for g in wide]
    if kind=='events':
        # Actual spans are coalesced, so original spans are an upper bound.
        stops=[k for k,_ in es]+[n];starts=[0]+stops[:-1]
        return sum((t-s if t-s<=8 else max(8,min(t-s,1<<len(g)))) for g in groups for s,t in zip(starts,stops))+sum(min(t-s,cap) for cap in caps for s,t in zip(starts,stops))
    L=len(arg)
    return sum(min(n//L,1<<len(g))*L+n%L for g in groups)+sum(min(n//L,cap)*L+n%L for cap in caps)

def run_blocks(p,config,*,executor='auto',_resident=None):
    if executor not in ('auto','reference','compiled'):raise ValueError('block executor')
    st,names,bits,paths,items=parse_blocks(p,config)
    kinds={kind for _,_,_,schedule,_ in items for kind,*_ in schedule}
    # Preserve the no-compiler path for auto until cold multi-block crossover
    # is measured. Explicit compiled uses at most one build of each kind.
    budget=[MAX_ORBIT_WORK];native_left=MAX_NATIVE_WORK;rows=[];all_pass=True;sessions={};build=0.
    from .verified_bit_constant_word import discover as discover_constants
    constants=discover_constants(p) if executor!='compiled' else {}
    from .verified_bit_saturating_word import discover as discover_sat
    sats=discover_sat(p,constants) if executor!='compiled' else {}
    from .verified_bit_block_native import CompiledBlockSession
    with ExitStack() as stack:
        t=time.perf_counter()
        native=None
        if _resident is not None:
            if not isinstance(_resident,CompiledBlockSession) or _resident.p is not p or _resident.fn is None or not kinds<=_resident.kinds or executor!='compiled':raise ValueError('incompatible resident block session')
            native=_resident
        elif executor=='compiled':native=stack.enter_context(CompiledBlockSession(p,kinds))
        if native:sessions={k:native.plans[k] for k in kinds}
        build=(time.perf_counter()-t)*1000
        t=time.perf_counter()
        for name,state,n,schedule,checks in items:
            stats=initial(state,bits);offset=0
            if native:
                for kind,length,arg,es in schedule:
                    native_left-=compiled_work_bound(sessions[kind],kind,length,arg,es)
                    if native_left<0:raise Unsupported('compiled block aggregate finite work budget')
                state,stats=native._run_schedule(state,n,schedule,bits)
            else:
                for kind,length,arg,es in schedule:
                    before=state
                    if kind=='events':state,part=event_reference(p,state,length,arg,es,bits,budget,constants,sats)
                    else:state,part=period_reference(p,state,length,arg,bits,budget,constants,sats)
                    merge(stats,part,before,offset);offset+=length
            results=[]
            for a in checks:
                j=paths[a['field']];value=a['value'];kind=a['kind']
                if kind=='final':actual=bool(state>>j&1);passed=actual==value;extra={'observed':actual}
                else:
                    r=stats[j];count=r['count_true'] if value else n+1-r['count_true'];first=r['first_true'] if value else r['first_false']
                    passed=count==0 if kind=='never' else count>0 if kind=='eventually' else count==n+1
                    extra={'count':count,'first_tick':first}
                all_pass&=passed;results.append({**a,**extra,'passed':passed})
            rows.append({'name':name,'ticks':n,'blocks':len(schedule),'last_state':unpack(st,state),'observations':{k:stats[j] for k,j in zip(names,bits)},'assertions':results})
        runtime=(time.perf_counter()-t)*1000
        execution_plans={k:s.execution_plan for k,s in sessions.items()}
    return {'format':'glyph.verified-bit-blocks.results.v1','all_pass':all_pass,'source_certificate':p.cert,'partition_certificate':p.partition_certificate(),'execution_plans':execution_plans,'block_dispatch':'native' if native else 'reference','saturating_reference_words':[{'state_bits':g,'input_bits':info[0],**info[1]} for g,info in sats.items()], 'constant_reference_words':[{'state_bits':g,'input_bits':info[0],**info[1]} for g,info in constants.items()],'resident_reused':_resident is not None,'reference_orbit_work':MAX_ORBIT_WORK-budget[0] if not sessions else None,'native_work_upper_bound':MAX_NATIVE_WORK-native_left if sessions else None,'build_ms':build,'execution_ms':runtime,'scenarios':rows}
