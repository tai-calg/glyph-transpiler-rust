"""Proof-directed active-time compression of independently periodic inputs.

An affine control valuation that is universally identity on data state
cannot change it or introduce a new first-hit/miss observation. Derive
necessary gates from exact matrix columns, intersect periodic gate
residues by CRT, then sample other streams only at active times.
Physical observation times are recovered by exact rank/select.
"""
from dataclasses import dataclass
from math import gcd,lcm
from .verified_region import Unsupported
from .verified_periodic_affine import MAX_ORBIT,MAX_PHASE_ROWS
MAX_CRT_WORK=32768


def identities(ap):
    n=len(ap.state.fields);mask=(1<<n)-1
    want=tuple(1<<i for i in range(n))+(0,)*(len(ap.data)+1)
    out=[]
    for modebit,target in enumerate(ap.controls):
        for inactive in (False,True):
            cases=[cols for mode,cols in enumerate(ap.columns) if bool(mode>>modebit&1)==inactive]
            if cases and all(tuple(x&mask for x in cols)==want for cols in cases):
                out.append((ap.input.fields[target][0],inactive))
    return tuple(out)


def at(w,t):
    pre,cyc=w
    return pre[t] if t<len(pre) else cyc[(t-len(pre))%len(cyc)]


def intersect_residues(constraints):
    """Intersect sets of congruences relative to a shared origin. No search
    over the joint period: solve each compatible residue pair algebraically.
    Return sorted canonical residues and period with bounded proof work.
    """
    period=1;res={0};work=0
    for mod,allowed in constraints:
        if not 1<=mod<=MAX_ORBIT or any(type(x) is not int or not 0<=x<mod for x in allowed):raise ValueError('CRT residues')
        if len(allowed)==mod:continue  # gate always true in this period
        g=gcd(period,mod);new=period*(mod//g);inv=pow(period//g,-1,mod//g) if mod//g>1 else 0
        nxt=set()
        for r in res:
            for q in allowed:
                work+=1
                if work>MAX_CRT_WORK:raise Unsupported('active CRT work budget')
                if (q-r)%g:continue
                v=(r+period*(((q-r)//g*inv)%(mod//g)))%new
                if v%period!=r or v%mod!=q:raise AssertionError('CRT witness')
                nxt.add(v)
                if len(nxt)>MAX_ORBIT:raise Unsupported('active residue budget')
        res=nxt;period=new
        if not res:break
    return period,tuple(sorted(res))


@dataclass(frozen=True)
class ActiveWord:
    transient:tuple
    period:tuple
    count:int
    prefix_times:tuple
    start:int
    clock_period:int
    active_offsets:tuple
    gates:tuple
    def physical(self,k):
        """Observation at update index k occurs at old-state tick t+1.
        Index zero is time zero."""
        if not 0<=k<=self.count:raise ValueError('active observation index')
        if k==0:return 0
        k-=1
        if k<len(self.prefix_times):return self.prefix_times[k]+1
        if not self.active_offsets:raise AssertionError('active rank/select')
        d,r=divmod(k-len(self.prefix_times),len(self.active_offsets))
        return self.start+d*self.clock_period+self.active_offsets[r]+1


def compress(ap,wires,keys,projected,n,*,_identity_cache=None):
    """Intersect all proved necessary gates (and single-gate alternatives).
    A root cycle contributes allowed old-state residues after the common
    transient. Other stream phases return after Lr/gcd(Lgate,Lr) gate
    cycles. Effective period length = active residues per gating cycle
    multiplied by the LCM of those ratios.
    """
    if not projected:raise Unsupported('no periodic identity gate')
    mu=max(len(pre) for pre,_ in projected)
    limit=min(MAX_ORBIT,max(1,MAX_PHASE_ROWS//max(1,2*len(ap.queries))))
    def sample(t):return tuple(at(w,t) for w in projected)
    gates=[]
    proven=identities(ap) if _identity_cache is None else _identity_cache
    for target,inactive in proven:
        wires_for=[(top,leaf) for t,o,top,leaf in wires if t==target and o=='controller']
        if len(wires_for)!=1:continue
        top,leaf=wires_for[0]
        for i,(name,leaves) in enumerate(keys):
            if top==name and leaf in leaves:
                gates.append((i,leaves.index(leaf),target,inactive));break
    choices=[tuple(gates)] if len(gates)>1 else []
    choices.extend((g,) for g in gates)
    cand=[]
    for chosen in choices:
        active=lambda t:all(at(projected[i],t)[j]!=inactive for i,j,_,inactive in chosen)
        pre=tuple(t for t in range(min(n,mu)) if active(t))
        roots=sorted({i for i,_,_,_ in chosen});constraints=[]
        for i in roots:
            mod=len(projected[i][1]);allowed=tuple(k for k in range(mod) if all(at(projected[i],mu+k)[j]!=inactive for q,j,_,inactive in chosen if q==i))
            constraints.append((mod,allowed))
        try:L0,offsets=intersect_residues(constraints)
        except Unsupported:continue
        rem=max(0,n-mu);cycles,tail=divmod(rem,L0)
        count=len(pre)+cycles*len(offsets)+sum(k<tail for k in offsets)
        block_period=1
        for _,cyc in projected:block_period=lcm(block_period,len(cyc)//gcd(L0,len(cyc)))
        period_size=block_period*len(offsets)
        finite_cost=max(1,count) if count<=limit else limit+1
        periodic_cost=len(pre)+period_size if offsets and len(pre)+period_size<=limit else limit+1
        cost=min(finite_cost,periodic_cost)
        if cost>limit:continue
        cand.append((cost,count,chosen,pre,offsets,L0,period_size,finite_cost<periodic_cost))
        if len(chosen)==len(gates) and cost==1:
            # All necessary gates, minimal possible representation. A
            # weaker gate cannot skip more operations or need zero phases.
            break
    if not cand:raise Unsupported('joint projected waveform period budget')
    _,count,chosen,pre,offsets,L0,period_size,finite=min(cand,key=lambda x:x[:3])
    def time(index):
        if index<len(pre):return pre[index]
        q,r=divmod(index-len(pre),len(offsets));return mu+q*L0+offsets[r]
    if finite or not count:
        seq=tuple(sample(time(k)) for k in range(count))
        transient,period=(seq[:-1],seq[-1:]) if seq else ((),(sample(0),))
    else:
        transient=tuple(sample(t) for t in pre)
        period=tuple(sample(time(len(pre)+k)) for k in range(period_size))
    ans=ActiveWord(transient,period,count,pre,mu,L0,offsets,tuple((t,v) for _,_,t,v in chosen))
    if count and not 0<ans.physical(count)<=n:raise AssertionError('active horizon witness')
    if count and any(v[i][j]==inactive for v in (*transient,*period) for i,j,_,inactive in chosen):raise AssertionError('active identity gate witness')
    return ans
