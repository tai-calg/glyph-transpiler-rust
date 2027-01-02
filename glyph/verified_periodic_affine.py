"""Exact affine observation under a finite eventually-periodic input sequence.

This is the arithmetic core for a future finite-controller -> affine-product
proof. It accepts an already stated input orbit, not yet a source-level proof
that a controller produces that orbit. All held inputs are specialized into
the certified child's homogeneous state-only map at each phase.
"""
from dataclasses import dataclass
from .verified_region import MAX_TICKS,Unsupported
from .verified_affine import apply,jump_cached,pack,unpack,set_bits
MAX_ORBIT=256
MAX_PHASE_ROWS=4096
MAX_MATRIX_CACHE=1024
MAX_PHASE_CACHE_COLUMNS=262144

def compose(left,right):
    """Column form of left ∘ right."""
    if len(left)!=len(right):raise ValueError('matrix dimension')
    return tuple(apply(left,col) for col in right)

def pullback(row,columns):
    return sum(1<<i for i,col in enumerate(columns) if (row&col).bit_count()&1)

def specialize(p,u):
    """Fix all input values, preserving homogeneous state+constant.
    Verify every state basis column and the actual affine offset.
    """
    n=len(p.state.fields);c=1<<n;mask=c-1;mat=p.columns[p.mode(u)]
    off=apply(mat,p.augmented(0,u))&mask
    out=tuple(x&mask for x in mat[:n])+(off|c,)
    # Projection of the actual augmented action on each affine basis.
    for i in range(n):
        v=1<<i
        if apply(out,c|v)!=(c|(apply(mat,p.augmented(v,u))&mask)):
            raise AssertionError('phase specialization mismatch')
    if apply(out,c)!=(c|off):raise AssertionError('phase offset mismatch')
    return out

@dataclass(frozen=True)
class PeriodicResult:
    last_state:dict
    queries:dict
    diagnostic:dict

def observe_periodic_affine(p,state,transient,period,ticks):
    return _observe_periodic_affine(p,state,transient,period,ticks)

def _observe_periodic_affine(p,state,transient,period,ticks,*,prior=None,offset=0,specialized=None,phase_cache=None,power_cache=None):
    if type(ticks) is not int or not 0<=ticks<=MAX_TICKS:raise ValueError('invalid horizon')
    if type(transient) not in (list,tuple) or type(period) not in (list,tuple) or not 1<=len(period)<=MAX_ORBIT or len(transient)+len(period)>MAX_ORBIT:
        raise Unsupported('periodic input orbit budget')
    if len(period)*len(p.queries)*2>MAX_PHASE_ROWS:raise Unsupported('periodic observation row budget')
    # Validate all declared inputs even if the requested horizon is short.
    transient=tuple(pack(p.input,u) for u in transient);period=tuple(pack(p.input,u) for u in period)
    n=len(p.state.fields);d=n+1;c=1<<n;mask=c-1;z=pack(p.state,state)|c
    obs={q.name:{'first_hit':None,'first_miss':None} if prior is None else prior[q.name].copy() for q in p.queries}
    def sample(z,t):
        for q in p.queries:
            key='first_hit' if bool((q.mask&z).bit_count()&1)==q.value else 'first_miss'
            if obs[q.name][key] is None:obs[q.name][key]=offset+t
    sample(z,0);specialized={} if specialized is None else specialized;before=len(specialized)
    local={}
    def matrix(u):
        if u in specialized:return specialized[u]
        if u not in local:
            local[u]=specialize(p,u)
            if len(specialized)<MAX_MATRIX_CACHE:specialized[u]=local[u]
        return local[u]
    used=min(ticks,len(transient))
    for i,u in enumerate(transient[:used],1):z=apply(matrix(u),z);sample(z,i)
    rem=ticks-used;checked=0;proof_rows=0;periods=0;rank=0;collapsed=False;effective_updates=0
    if 0<rem<=32:
        # No orbit construction or matrix powering for dense/short spans.
        for j in range(rem):z=apply(matrix(period[j%len(period)]),z);sample(z,used+j+1)
        periods=rem//len(period)
    elif rem:
        # Detect an exact repeated-transform subcase from specialized
        # columns, not from user-supplied names or controller semantics.
        # Identity phases cannot introduce a new first-hit/miss, and the
        # same map commutes with itself. Observe effective updates only.
        id_=tuple(1<<i for i in range(d));phase_mats=[matrix(u) for u in period]
        active=[i+1 for i,m in enumerate(phase_mats) if m!=id_]
        distinct={m for m in phase_mats if m!=id_}
        if len(distinct)<=1:
            collapsed=True;L=len(period);periods,tail=divmod(rem,L)
            effective_updates=periods*len(active)+sum(k<=tail for k in active)
            if effective_updates:
                A=next(iter(distinct));w=z;raw=[];basis={};closed=False
                for j in range(min(effective_updates,d+1)):
                    if all(None not in values.values() for values in obs.values()):break
                    w=apply(A,w);v=w;coef=1<<j
                    while v:
                        pivot=v.bit_length()-1
                        if pivot not in basis:break
                        r,a=basis[pivot];v^=r;coef^=a
                    if not v:
                        check=w
                        for k in set_bits(coef^(1<<j)):check^=raw[k]
                        if check or coef.bit_length()!=j+1:raise AssertionError('collapsed Krylov span witness')
                        closed=True;break
                    basis[v.bit_length()-1]=(v,coef);raw.append(w);rank+=1;checked+=1
                    at=(j//len(active))*L+active[j%len(active)]
                    if at>rem:raise AssertionError('collapsed update time')
                    sample(w,used+at)
                if checked<effective_updates:
                    for q in p.queries:
                        for key,value in obs[q.name].items():
                            if value is not None:continue
                            if not closed:raise AssertionError('collapsed unexamined update')
                            target=q.value if key=='first_hit' else not q.value;row=q.mask^(0 if target else c)
                            if any((row&v).bit_count()&1 for v in raw):raise AssertionError('collapsed zero indicator proof')
                            proof_rows+=1
                z=jump_cached(A,z,effective_updates,power_cache)
            else:
                # Every phase is identity; transient-final observation
                # already included, exact non-occurrence is immediate.
                proof_rows=sum(value is None for values in obs.values() for value in values.values())
        else:
            cached=None if phase_cache is None else phase_cache.get(period)
            if cached is None:
                identity=tuple(1<<i for i in range(d));prefix=[identity];mats=[matrix(u) for u in period]
                for mat in mats:prefix.append(compose(mat,prefix[-1]))
                if phase_cache is not None and sum((len(k)+1)*d for k in phase_cache)+(len(period)+1)*d<=MAX_PHASE_CACHE_COLUMNS:
                    phase_cache[period]=(tuple(prefix),tuple(mats))
            else:prefix,mats=cached
            M=prefix[-1];L=len(period);periods,tail=divmod(rem,L)
            # Build the exact Krylov state span of z, M z, ... with original
            # vectors and coefficient witnesses. A first dependence proves
            # invariance of their span because M maps each earlier generator
            # to the next, and the last maps into the verified span. This one
            # proof covers ALL phase/observation indicator rows simultaneously.
            window=(rem+L-1)//L;w=z;basis={};raw=[];closed=False
            for j in range(min(window,d+1)):
                if all(None not in values.values() for values in obs.values()):break
                v=w;coef=1<<j
                while v:
                    pivot=v.bit_length()-1
                    if pivot not in basis:break
                    r,a=basis[pivot];v^=r;coef^=a
                if not v:
                    check=w
                    for k in set_bits(coef^(1<<j)):check^=raw[k]
                    if check or coef.bit_length()!=j+1:raise AssertionError('periodic Krylov span witness')
                    closed=True;break
                basis[v.bit_length()-1]=(v,coef);raw.append(w);rank+=1
                upto=min(L,rem-j*L);v=w
                for k in range(1,upto+1):v=apply(mats[k-1],v);sample(v,used+j*L+k)
                checked+=1;w=apply(M,w)
            for q in p.queries:
                for key,value in obs[q.name].items():
                    if value is not None:continue
                    target=q.value if key=='first_hit' else not q.value
                    indicator=q.mask^(0 if target else c)
                    for k in range(1,L+1):
                        instances=0 if rem<k else ((rem-k)//L+1)
                        if instances<=checked:continue
                        if not closed:raise AssertionError('unexamined period without invariant span proof')
                        row=pullback(indicator,prefix[k])
                        # Explicitly check annihilation of every generator.
                        # Thus no later period can create a new witness.
                        if any((row&v).bit_count()&1 for v in raw):raise AssertionError('periodic zero indicator proof')
                        proof_rows+=1
            z=apply(prefix[tail],jump_cached(M,z,periods,power_cache))
    return PeriodicResult(unpack(p.state,z&mask),obs,{'transient_steps':used,'period_length':len(period),
                          'periods':periods,'checked_periods':0 if collapsed else checked,'checked_effective_updates':checked if collapsed else 0,'verified_absence_rows':proof_rows,
                          'specialized_maps':len(specialized)-before,'krylov_state_rank':rank,'collapsed_period':collapsed,'effective_updates':effective_updates})
