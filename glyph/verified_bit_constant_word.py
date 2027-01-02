"""Exact source proof of modular constant addition / constant reset words.
The word may have sparse original bit positions. All actual input-support
assignments are examined; each next bit is compared to canonical BDD addition
or a terminal constant, not inferred from sampled trajectories.
"""
from .verified_rtl_source_bdd import Manager
from .verified_region import Unsupported

MAX_CONTROLS=8

def prove(p,sh):
    if len(sh.inputs)>MAX_CONTROLS:return None
    try:
        # Independent proof workspace avoids altering the source manager's
        # remaining budget or node IDs when this candidate fails.
        source=p.manager;m=Manager(source.order);memo={0:0,1:1}
        def copy(r):
            if r not in memo:
                v,l,h=source.nodes[r];memo[r]=m.mk(v,copy(l),copy(h))
            return memo[r]
        roots=tuple(copy(p.roots[j]) for j in sh.bits)
        state=tuple(m.variable(j) for j in sh.bits);sw=p.cert['state_width'];ops=[];args=[]
        for k in range(1<<len(sh.inputs)):
            fixed={sw+j:bool(k>>i&1) for i,j in enumerate(sh.inputs)};memo={}
            r=tuple(m.cofactor(x,fixed,memo) for x in roots)
            if all(x<2 for x in r):
                ops.append('set');args.append(sum(x<<i for i,x in enumerate(r)));continue
            d=sum(m.evaluate(x,0)<<i for i,x in enumerate(r));carry=0;expected=[]
            for i,x in enumerate(state):
                a=d>>i&1;expected.append(m.xor(m.xor(x,a),carry));carry=m.apply(14,x,carry) if a else m.mul(x,carry)
            if tuple(expected)!=r:return None
            ops.append('add');args.append(d)
        return {'operations':tuple(ops),'arguments':tuple(args),'proof':'every semantic input cofactor equals modular addition of a constant or constant reset'}
    except Unsupported:return None

def declarations(i,sh,proof):
    return [f'static const uint8_t KS{i}[]={{'+','.join(map(str,sh.bits))+'};',
            f'static const uint8_t KI{i}[]={{'+(','.join(map(str,sh.inputs)) or '0')+'};',
            f'static const uint8_t KO{i}[]={{'+','.join('1' if x=='set' else '0' for x in proof['operations'])+'};',
            f'static const U KA{i}[]={{'+','.join(f'UINT64_C({x})' for x in proof['arguments'])+'};']

C_EVENT=r'''
static void constant_word_span(U*x,U n,U origin,U a,unsigned op,U local,U*out,const uint8_t*sp,unsigned w,U mask){
 if(!n)return;
 U s=*x;U bits=local;
 while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U*o=out+3*sp[j];
  if(op){U b=a>>j&1;o[0]+=n*b;mark(o,origin+1,b);}
  else{U c=count(n,s,a,j);o[0]+=c;
   if(c&&o[1]==MISSING)mark(o,origin+first(n,s,a,j,c,1),1);
   if(c<n&&o[2]==MISSING)mark(o,origin+first(n,s,a,j,c,0),0);}}
 *x=(op?a:s+n*a)&mask;
}
static void constant_word_events(U*state,U input,U ticks,const U*events,size_t ne,U observed,U*out,
 const uint8_t*sp,unsigned w,const uint8_t*ip,unsigned ni,const uint8_t*ops,const U*args,U*diag){
 U x=project(*state,sp,w),mask=mask_n(w),local=project(observed,sp,w),start=0;
 U key=project(input,ip,ni),a=args[key];unsigned op=ops[key];
 for(size_t i=0;i<ne;i++){U k=project(events[2*i+1],ip,ni),b=args[k];unsigned v=ops[k];
  if(v==op&&b==a){diag[4]++;continue;}U end=events[2*i];diag[2]++;
  constant_word_span(&x,end-start,start,a,op,local,out,sp,w,mask);a=b;op=v;start=end;}
 if(ticks>start)diag[2]++;
 constant_word_span(&x,ticks-start,start,a,op,local,out,sp,w,mask);*state=scatter(*state,x,sp,w);
}
'''
C_PERIOD=r'''
static void constant_word_periodic(U*state,U ticks,const U*inputs,unsigned L,U observed,U*out,
 const uint8_t*sp,unsigned w,const uint8_t*ip,unsigned ni,const uint8_t*ops,const U*args){
 if(!ticks)return;
 U x=project(*state,sp,w),m=mask_n(w),local=project(observed,sp,w),q=ticks/L,tail=ticks%L;
 U keys[4096],prefix[4096],D=0;unsigned active=q?L:(unsigned)tail;int reset=0;
 for(unsigned i=0;i<active;i++){U k=project(inputs[i],ip,ni);keys[i]=k;reset|=ops[k];D=(D+args[k])&m;prefix[i]=D;}
 if(!reset){
  for(unsigned i=0;i<active;i++){U bits=local;
   while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U*o=out+3*sp[j];
    if(q){U start=(x+prefix[i]-D)&m,c=count(q,start,D,j);o[0]+=c;
     if(c&&(o[1]==MISSING||o[1]>i+1))mark(o,(first(q,start,D,j,c,1)-1)*L+i+1,1);
     if(c<q&&(o[2]==MISSING||o[2]>i+1))mark(o,(first(q,start,D,j,c,0)-1)*L+i+1,0);}
    if(i<tail)observe(o,q*L+i+1,((x+q*D+prefix[i])&m)>>j&1);}}
  x=(x+q*D+(tail?prefix[tail-1]:0))&m;
 }else{
  // A period containing a reset maps every initial value to the same final
  // value. Observe first period then one stationary repeat, multiplying
  // by q-1; no boundary-orbit search needed.
  if(q){
   for(unsigned i=0;i<L;i++){U k=keys[i];x=(ops[k]?args[k]:x+args[k])&m;U bits=local;
    while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;observe(out+3*sp[j],i+1,x>>j&1);}}
   if(q>1)for(unsigned i=0;i<L;i++){U k=keys[i];x=(ops[k]?args[k]:x+args[k])&m;U bits=local;
    while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U b=x>>j&1,*o=out+3*sp[j];o[0]+=(q-1)*b;mark(o,L+i+1,b);}}
  }
  for(unsigned i=0;i<tail;i++){U k=keys[i];x=(ops[k]?args[k]:x+args[k])&m;U bits=local;
   while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;observe(out+3*sp[j],q*L+i+1,x>>j&1);}}
 }
 *state=scatter(*state,x,sp,w);
}
'''

def discover(p):
    """Wide orbit candidates only, leaving already-qualified small tables alone."""
    from .verified_bit_hybrid_compiled import Shard,_support,MAX_LOCAL_BITS
    out={}
    for group in p.orbits:
        g=tuple(group);inp=_support(p,g)
        if len(g)+len(inp)<=MAX_LOCAL_BITS:continue
        sh=Shard(g,inp,'bdd-orbit');proof=prove(p,sh)
        if proof is not None:out[g]=(inp,proof)
    return out

def project(value,positions):
    return sum(((value>>j)&1)<<i for i,j in enumerate(positions))

def scatter(state,x,group):
    mask=sum(1<<j for j in group)
    return (state&~mask)|sum(((x>>i)&1)<<j for i,j in enumerate(group))

def action(info,u):
    inp,proof=info;k=project(u,inp)
    return proof['operations'][k],proof['arguments'][k]

def event_reference(group,info,state,u,n,bits):
    from .verified_alu_sim import modular_stats,const_stats
    x=project(state,group);mask=(1<<len(group))-1;op,a=action(info,u)
    out={}
    for j in bits:
        i=group.index(j);out[j]=const_stats(n,a>>i&1) if op=='set' else modular_stats(n,x,a,i)
    end=x if not n else a if op=='set' else (x+n*a)&mask
    return scatter(state,end,group),out

def periodic_reference(group,info,state,n,pattern,bits,stats):
    """Exact period using addition progressions or a reset-fixed boundary."""
    from .verified_alu_sim import modular_stats
    from .verified_bit_periodic import _record
    x=project(state,group);mask=(1<<len(group))-1;L=len(pattern);q,tail=divmod(n,L);active=L if q else tail
    ops=[action(info,u) for u in pattern[:active]];local=tuple((group.index(j),j) for j in bits if j in group)
    if not any(op=='set' for op,_ in ops):
        D=0;prefix=[]
        for _,a in ops:D=(D+a)&mask;prefix.append(D)
        if q:
            for i,pre in enumerate(prefix,1):
                for k,j in local:
                    count,on,off=modular_stats(q,(x+pre-D)&mask,D,k)
                    _record(stats[j],count,None if on is None else (on-1)*L+i,None if off is None else (off-1)*L+i)
        end=(x+q*D)&mask
        for i,pre in enumerate(prefix[:tail],1):
            y=(end+pre)&mask
            for k,j in local:
                b=y>>k&1;_record(stats[j],b,q*L+i if b else None,q*L+i if not b else None)
        x=(end+(prefix[tail-1] if tail else 0))&mask
    else:
        def tick(x,op,a):return (a if op=='set' else x+a)&mask
        if q:
            for i,(op,a) in enumerate(ops,1):
                x=tick(x,op,a)
                for k,j in local:
                    b=x>>k&1;_record(stats[j],b,i if b else None,i if not b else None)
            if q>1:
                for i,(op,a) in enumerate(ops,1):
                    x=tick(x,op,a)
                    for k,j in local:
                        b=x>>k&1;_record(stats[j],(q-1)*b,L+i if b else None,L+i if not b else None)
        for i,(op,a) in enumerate(ops[:tail],1):
            x=tick(x,op,a)
            for k,j in local:
                b=x>>k&1;_record(stats[j],b,q*L+i if b else None,q*L+i if not b else None)
    return scatter(state,x,group)
