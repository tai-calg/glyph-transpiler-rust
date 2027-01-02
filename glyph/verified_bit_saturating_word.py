"""Source-proved saturating arithmetic and exact composed period observations.
All control cofactors must equal saturating signed constant addition or reset.
A period of clamp translations is another clamp translation; its repeated
boundary trajectories and each phase observation split into <=3 progressions.
"""
from .verified_rtl_source_bdd import Manager
from .verified_region import Unsupported
from .verified_bit_constant_word import MAX_CONTROLS,project,scatter,action
from .verified_alu_sim import modular_stats

def prove(p,sh):
    if len(sh.inputs)>MAX_CONTROLS:return None
    try:
        source=p.manager;m=Manager(source.order);memo={0:0,1:1}
        def copy(r):
            if r not in memo:
                v,l,h=source.nodes[r];memo[r]=m.mk(v,copy(l),copy(h))
            return memo[r]
        roots=tuple(copy(p.roots[j]) for j in sh.bits);state=tuple(m.variable(j) for j in sh.bits)
        sw=p.cert['state_width'];w=len(state);mask=(1<<w)-1;allone=sum(1<<j for j in sh.bits)
        ops=[];args=[]
        for k in range(1<<len(sh.inputs)):
            fixed={sw+j:bool(k>>i&1) for i,j in enumerate(sh.inputs)};rm={}
            r=tuple(m.cofactor(x,fixed,rm) for x in roots)
            if all(x<2 for x in r):ops.append('set');args.append(sum(x<<i for i,x in enumerate(r)));continue
            lo=sum(m.evaluate(x,0)<<i for i,x in enumerate(r));hi=sum(m.evaluate(x,allone)<<i for i,x in enumerate(r))
            if hi==mask:d=lo
            elif lo==0:d=hi-mask
            else:return None
            a=d&mask;carry=0;out=[]
            for i,x in enumerate(state):
                b=a>>i&1;out.append(m.xor(m.xor(x,b),carry));carry=m.apply(14,x,carry) if b else m.mul(x,carry)
            if d>0:out=[m.ite(carry,1,y) for y in out]
            elif d<0:out=[m.ite(carry,y,0) for y in out]
            if tuple(out)!=r:return None
            ops.append('sat');args.append(d)
        return {'operations':tuple(ops),'arguments':tuple(args),'proof':'every semantic input cofactor equals full-width saturating signed constant addition or constant reset'}
    except Unsupported:return None

def discover(p,exclude=()):
    from .verified_bit_hybrid_compiled import Shard,_support,MAX_LOCAL_BITS
    out={}
    for group in p.orbits:
        g=tuple(group);inp=_support(p,g)
        if g in exclude or len(g)+len(inp)<=MAX_LOCAL_BITS:continue
        proof=prove(p,Shard(g,inp,'bdd-orbit'))
        if proof is not None:out[g]=(inp,proof)
    return out

def clamp(x,lo,hi):return max(lo,min(hi,x))
def compose(a,b):
    """b(a(x)) between clamp translations (delta,lo,hi)."""
    d,l,h=a;e,u,v=b
    return d+e,clamp(l+e,u,v),clamp(h+e,u,v)
def transform(op,arg,mask):return (0,arg,arg) if op=='set' else (arg,0,mask)
def first_index(n,predicate):
    l=0;h=n
    while l<h:
        m=(l+h)//2
        if predicate(m):h=m
        else:l=m+1
    return l

def segments(start,d,lo,hi,n):
    """(offset,length,first,delta) for clipped monotone progression."""
    if not n:return ()
    if not d or lo==hi:return ((0,n,clamp(start,lo,hi),0),)
    if d>0:
        a=first_index(n,lambda k:start+k*d>=lo);b=first_index(n,lambda k:start+k*d>hi)
        v0,v1=lo,hi
    else:
        a=first_index(n,lambda k:start+k*d<=hi);b=first_index(n,lambda k:start+k*d<lo)
        v0,v1=hi,lo
    out=[]
    if a:out.append((0,a,v0,0))
    if b>a:out.append((a,b,start+a*d,d))
    if n>b:out.append((b,n-b,v1,0))
    return tuple(out)

def record(stats,group,bits,seq,start_time,stride):
    from .verified_bit_periodic import _record
    mask=(1<<len(group))-1
    for offset,n,start,d in seq:
        for j in bits:
            if j not in group:continue
            k=group.index(j);c,on,off=modular_stats(n,(start-d)&mask,d&mask,k)
            _record(stats[j],c,None if on is None else start_time+(offset+on-1)*stride,None if off is None else start_time+(offset+off-1)*stride)

def event_reference(group,info,state,u,n,bits):
    x=project(state,group);mask=(1<<len(group))-1;op,d=action(info,u);trans=transform(op,d,mask);d,lo,hi=trans
    stats={j:{'count_true':0,'first_true':None,'first_false':None} for j in bits}
    record(stats,group,bits,segments(x+d,d,lo,hi,n),1,1)
    end=x if not n else clamp(x+n*d,lo,hi)
    return scatter(state,end,group),{j:(r['count_true'],r['first_true'],r['first_false']) for j,r in stats.items()}

def periodic_reference(group,info,state,n,pattern,bits,stats):
    x=project(state,group);M=(1<<len(group))-1;L=len(pattern);q,tail=divmod(n,L)
    phases=[];f=(0,0,M)
    for u in pattern:
        f=compose(f,transform(*action(info,u),M));phases.append(f)
    if q:
        D,lo,hi=phases[-1];x1=clamp(x+D,lo,hi)
        for i,(d,l,h) in enumerate(phases,1):
            record(stats,group,bits,((0,1,clamp(x+d,l,h),0),),i,1)
            a,b=clamp(lo+d,l,h),clamp(hi+d,l,h)
            record(stats,group,bits,segments(x1+d,D,a,b,q-1),L+i,L)
        x=clamp(x1+(q-1)*D,lo,hi)
    for i,(d,l,h) in enumerate(phases[:tail],1):
        record(stats,group,bits,((0,1,clamp(x+d,l,h),0),),q*L+i,1)
    end=clamp(x+phases[tail-1][0],phases[tail-1][1],phases[tail-1][2]) if tail else x
    return scatter(state,end,group)

def declarations(i,sh,proof):
    args=','.join(('-(Z)UINT64_C(%d)'%(-x)) if x<0 else '(Z)UINT64_C(%d)'%x for x in proof['arguments'])
    return [f'static const uint8_t JS{i}[]={{'+','.join(map(str,sh.bits))+'};',
            f'static const uint8_t JI{i}[]={{'+(','.join(map(str,sh.inputs)) or '0')+'};',
            f'static const uint8_t JO{i}[]={{'+','.join('1' if x=='set' else '0' for x in proof['operations'])+'};',
            f'static const Z JA{i}[]={{'+args+'};']

C_TYPE='typedef __int128 Z;'
C_COMMON=r'''
static Z sat_clip(Z x,Z l,Z h){return x<l?l:x>h?h:x;}
typedef struct{Z d,lo,hi;} SatMap;
static SatMap sat_transform(unsigned op,Z a,U mask){SatMap f=op?(SatMap){0,a,a}:(SatMap){a,0,(Z)mask};return f;}
static SatMap sat_compose(SatMap a,SatMap b){SatMap z={a.d+b.d,sat_clip(a.lo+b.d,b.lo,b.hi),sat_clip(a.hi+b.d,b.lo,b.hi)};return z;}
static U sat_bound(U n,Z s,Z d,Z lim,int kind){
 U lo=0,hi=n;while(lo<hi){U mid=lo+(hi-lo)/2;Z v=s+(Z)mid*d;int yes=kind==0?v>=lim:kind==1?v>lim:kind==2?v<=lim:v<lim;
 if(yes)hi=mid;else lo=mid+1;}return lo;
}
static void sat_segment(U n,U offset,Z x,Z d,U t,U stride,U local,const uint8_t*sp,U*out){
 if(!n)return;U bits=local;U a=(U)d,s=(U)(x-d);
 while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U*o=out+3*sp[j];U c=count(n,s,a,j);o[0]+=c;
 if(c){U f=first(n,s,a,j,c,1);mark(o,t+(offset+f-1)*stride,1);}
 if(c<n){U f=first(n,s,a,j,c,0);mark(o,t+(offset+f-1)*stride,0);}}
}
static void sat_progress(U n,Z x,Z d,Z lo,Z hi,U t,U stride,U local,const uint8_t*sp,U*out){
 if(!n)return;
 if(!d||lo==hi){sat_segment(n,0,sat_clip(x,lo,hi),0,t,stride,local,sp,out);return;}
 U a,b;Z v0,v1;
 if(d>0){a=sat_bound(n,x,d,lo,0);b=sat_bound(n,x,d,hi,1);v0=lo;v1=hi;}
 else{a=sat_bound(n,x,d,hi,2);b=sat_bound(n,x,d,lo,3);v0=hi;v1=lo;}
 sat_segment(a,0,v0,0,t,stride,local,sp,out);
 sat_segment(b-a,a,x+(Z)a*d,d,t,stride,local,sp,out);
 sat_segment(n-b,b,v1,0,t,stride,local,sp,out);
}
'''
C_EVENT=r'''
static void sat_events(U*state,U input,U ticks,const U*events,size_t ne,U observed,U*out,
 const uint8_t*sp,unsigned w,const uint8_t*ip,unsigned ni,const uint8_t*ops,const Z*args,U*diag){
 U mask=mask_n(w),local=project(observed,sp,w),start=0;Z x=project(*state,sp,w);
 U k=project(input,ip,ni);SatMap f=sat_transform(ops[k],args[k],mask);
 for(size_t i=0;i<ne;i++){U key=project(events[2*i+1],ip,ni);SatMap g=sat_transform(ops[key],args[key],mask);
  if(g.d==f.d&&g.lo==f.lo&&g.hi==f.hi){diag[4]++;continue;}U end=events[2*i],n=end-start;diag[2]++;
  sat_progress(n,x+f.d,f.d,f.lo,f.hi,start+1,1,local,sp,out);x=sat_clip(x+(Z)n*f.d,f.lo,f.hi);start=end;f=g;}
 if(ticks>start){U n=ticks-start;diag[2]++;sat_progress(n,x+f.d,f.d,f.lo,f.hi,start+1,1,local,sp,out);x=sat_clip(x+(Z)n*f.d,f.lo,f.hi);}
 *state=scatter(*state,(U)x,sp,w);
}
'''
C_PERIOD=r'''
static void sat_periodic(U*state,U ticks,const U*inputs,unsigned L,U observed,U*out,
 const uint8_t*sp,unsigned w,const uint8_t*ip,unsigned ni,const uint8_t*ops,const Z*args){
 if(!ticks)return;U mask=mask_n(w),local=project(observed,sp,w),q=ticks/L,tail=ticks%L;Z x=project(*state,sp,w);
 SatMap prefix[4096],f={0,0,(Z)mask};
 for(unsigned i=0;i<L;i++){U k=project(inputs[i],ip,ni);f=sat_compose(f,sat_transform(ops[k],args[k],mask));prefix[i]=f;}
 if(q){Z x1=sat_clip(x+f.d,f.lo,f.hi);
  for(unsigned i=0;i<L;i++){SatMap g=prefix[i];sat_segment(1,0,sat_clip(x+g.d,g.lo,g.hi),0,i+1,1,local,sp,out);
   Z lo=sat_clip(f.lo+g.d,g.lo,g.hi),hi=sat_clip(f.hi+g.d,g.lo,g.hi);
   sat_progress(q-1,x1+g.d,f.d,lo,hi,L+i+1,L,local,sp,out);}
  x=sat_clip(x1+(Z)(q-1)*f.d,f.lo,f.hi);}
 for(unsigned i=0;i<tail;i++){SatMap g=prefix[i];sat_segment(1,0,sat_clip(x+g.d,g.lo,g.hi),0,q*L+i+1,1,local,sp,out);}
 if(tail){SatMap g=prefix[tail-1];x=sat_clip(x+g.d,g.lo,g.hi);}
 *state=scatter(*state,(U)x,sp,w);
}
'''
