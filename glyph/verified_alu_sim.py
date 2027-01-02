"""Exact long-horizon simulation for source-proved modular ALU transitions.
Dedicated specialist for complete independent vector updates and identity/
input-only remaining state bits. Constant-input segments can skip all ticks,
including exact bit counts and first true/false. No other observers allowed.
"""
from dataclasses import dataclass
from .verified_region import Unsupported,MAX_TICKS,MAX_EVENTS
from .verified_rtl_source_bdd import _source,discover

def floor_sum(n,m,a,b):
    """Sum floor((a*i+b)/m), i=0..n-1, nonnegative args."""
    if n<0 or m<=0 or a<0 or b<0:raise ValueError('floor sum domain')
    total=0
    while True:
        if a>=m:total+=(n-1)*n*(a//m)//2;a%=m
        if b>=m:total+=n*(b//m);b%=m
        y=a*n+b
        if y<m:return total
        n,b=divmod(y,m);a,m=m,a

def modular_count(n,s,d,j):
    # Post-step observations for indices 1..n. Modulo 2^width
    # wrap cannot affect lower bits; exact floor difference.
    m=1<<(j+1);s%=m;d%=m
    if not d:return n*(s>>j&1)
    a=s+d
    return floor_sum(n,m>>1,d,a)-2*floor_sum(n,m,d,a)

def modular_stats(n,s,d,j):
    count=modular_count(n,s,d,j)
    def hit(want):
        if (count==0 if want else count==n):return None
        # Most nonconstant bits change within a few steps. Exponential
        # bracket first, then the same monotone prefix-count proof.
        if ((s+d)>>j&1)==want:return 1
        lo,hi=2,min(2,n)
        while hi<n:
            c=modular_count(hi,s,d,j)
            if (c>0 if want else c<hi):break
            lo=hi+1;hi=min(2*hi,n)
        while lo<hi:
            mid=(lo+hi)//2;c=modular_count(mid,s,d,j)
            if (c>0 if want else c<mid):hi=mid
            else:lo=mid+1
        return lo
    return count,hit(True),hit(False)

def const_stats(n,b):return (n,1,None) if b else (0,None,1)

def bit_stats(n,s,a,j,op,w,stats_engine=modular_stats):
    b=s>>j&1;x=a>>j&1
    if op=='hold':return const_stats(n,b)
    if op=='add':return stats_engine(n,s,a,j)
    if op=='sub':return stats_engine(n,s,(-a)% (1<<w),j)
    if op=='xor':
        if not x:return const_stats(n,b)
        first=1-b
        return ((n+1)//2 if first else n//2,1 if first else (2 if n>=2 else None),1 if not first else (2 if n>=2 else None))
    if op=='and':return const_stats(n,b&x)
    if op=='or':return const_stats(n,b|x)
    if op=='input':return const_stats(n,x)
    if op=='zero':return const_stats(n,0)
    raise Unsupported('unsupported ALU observation operation')

def final_vector(n,s,a,op,w):
    if op=='add':return (s+n*a)% (1<<w)
    if op=='sub':return (s-n*a)% (1<<w)
    if op=='hold':return s
    if op=='xor':return s^a if n&1 else s
    if op=='and':return s&a
    if op=='or':return s|a
    if op=='input':return a
    if op=='zero':return 0
    raise Unsupported('unsupported ALU transition')

@dataclass(frozen=True)
class Plan:
    cert:dict
    manager:object
    roots:tuple
    vectors:tuple
    other:tuple

def prepare(model,function):
    _,_,c,man,roots=_source(model,function);plans=discover(c,man,roots)
    c={**c,'proof_scope':'complete typed source Boolean decision diagram; independent concrete diagnostics; no machine-code formal proof'}
    if not plans:raise Unsupported('no exact modular ALU for long-horizon simulation')
    sw=c['state_width'];covered=set();other=[]
    for p in plans:
        scope=set(range(p['state_offset'],p['state_offset']+p['width']))
        if scope&covered:raise Unsupported('overlapping ALU vectors')
        covered|=scope
    for j,n in enumerate(roots):
        if j in covered:continue
        if n==man.variable(j):other.append((j,'hold'))
        elif all(v>=sw for v in man.support((n,))):other.append((j,'input-only'))
        else:raise Unsupported('unmatched state transition is not identity or input-only')
    return Plan(c,man,roots,plans,tuple(other))

def run(plan,state,inputs,ticks,events=(),bits=None,*,stats_engine=modular_stats,batch_stats_engine=None):
    from .verified_alu_native import NativeStats
    native=getattr(stats_engine,'__self__',None)
    if stats_engine is not modular_stats and (type(native) is not NativeStats or stats_engine!=native.stats):raise Unsupported('unqualified ALU observer backend')
    if batch_stats_engine is not None and (type(native) is not NativeStats or batch_stats_engine!=native.batch):raise Unsupported('unqualified batch ALU observer backend')
    sw,iw=plan.cert['state_width'],plan.cert['input_width']
    if type(state)!=int or type(inputs)!=int or not 0<=state<1<<sw or not 0<=inputs<1<<iw:raise ValueError('packed state/input range')
    if type(ticks)!=int or not 0<=ticks<=MAX_TICKS:raise ValueError('horizon')
    bits=tuple(range(sw)) if bits is None else tuple(bits)
    if len(set(bits))!=len(bits) or any(type(j)!=int or not 0<=j<sw for j in bits):raise ValueError('observation bit list')
    events=tuple(events)
    if len(events)>MAX_EVENTS:raise ValueError('event budget')
    prior=0
    for t,x in events:
        if type(t)!=int or not prior<t<ticks or type(x)!=int or not 0<=x<1<<iw:raise ValueError('event ordering/input range')
        prior=t
    stats={j:{'count_true':(state>>j)&1,'first_true':0 if state>>j&1 else None,'first_false':None if state>>j&1 else 0} for j in bits}
    def record(j,z,t):
        count,on,off=z
        if not 0<=count<=n or (on is None)!=(count==0) or (off is None)!=(count==n) or (on is not None and not 1<=on<=n) or (off is not None and not 1<=off<=n):raise Unsupported('invalid ALU observer result')
        r=stats[j];r['count_true']+=count
        if r['first_true'] is None and on is not None:r['first_true']=t+on
        if r['first_false'] is None and off is not None:r['first_false']=t+off
    start=0;segments=0
    for stop,new_inputs in (*events,(ticks,inputs)):
        n=stop-start
        if not n:continue
        nextstate=state
        for p in plan.vectors:
            lo=p['state_offset'];off=p['input_offset'];w=p['width'];mask=(1<<w)-1
            s=(state>>lo)&mask;a=(inputs>>off)&mask
            k=sum(((inputs>>j)&1)<<i for i,j in enumerate(p['controls']));op=p['operations'][k]
            local=tuple(b-lo for b in bits if lo<=b<lo+w)
            if batch_stats_engine is not None and local and op in ('add','sub'):
                d=a if op=='add' else (-a)% (1<<w)
                values=batch_stats_engine(n,s,d,local)
                if set(values)!=set(local):raise Unsupported('incomplete native bit observations')
                for j,z in values.items():record(lo+j,z,start)
            else:
                for j in local:record(lo+j,bit_stats(n,s,a,j,op,w,stats_engine),start)
            nextstate=(nextstate&~(mask<<lo))|(final_vector(n,s,a,op,w)<<lo)
        for j,kind in plan.other:
            b=state>>j&1 if kind=='hold' else plan.manager.evaluate(plan.roots[j],inputs<<sw)
            if j in stats:record(j,const_stats(n,b),start)
            nextstate=(nextstate&~(1<<j))|(b<<j)
        state=nextstate;inputs=new_inputs;start=stop;segments+=1
    return {'last_state_bits':state,'observations':stats,'ticks':ticks,'segments':segments,
            'logical_ticks_skipped':ticks,'observation_scope':'initial and all post-step bit observations',
            'backend':'source-certified-modular-alu-floor-sum' if stats_engine is modular_stats else 'source-certified-modular-alu-native-floor-sum'}
