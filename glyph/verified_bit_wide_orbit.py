"""Canonical closed-shard BDD evaluator + bounded reachable orbit observer.
No Cartesian transition table is materialized; the actual trajectory is
followed until its exact boundary state repeats. On cap exhaustion reject.
"""
import hashlib,struct
from .verified_region import Unsupported

MAX_BDD_NODES=262144
MAX_INLINE_NODES=4096

def graph(p,sh):
    """Canonical postorder compact graph; roots enumerate exact shard outputs."""
    sw=p.cert['state_width'];allowed=set(sh.bits)|{sw+j for j in sh.inputs}
    memo={0:0,1:1};nodes=[]
    def visit(r):
        if r not in memo:
            j,l,h=p.manager.nodes[r]
            if j not in allowed:raise Unsupported('unproved variable in wide orbit')
            l=visit(l);h=visit(h)
            if len(nodes)>=MAX_BDD_NODES:raise Unsupported('wide orbit BDD node budget')
            memo[r]=len(nodes)+2;nodes.append((j,l,h))
        return memo[r]
    roots=tuple(visit(p.roots[j]) for j in sh.bits)
    return tuple(nodes),roots

def digest(g):
    nodes,roots=g
    raw=struct.pack('<II',len(nodes),len(roots))+b''.join(struct.pack('<III',*x) for x in nodes)+struct.pack('<'+'I'*len(roots),*roots)
    return hashlib.sha256(raw).hexdigest()

def declarations(i,sh,g):
    nodes,roots=g
    return [f'static const uint8_t WS{i}[]={{'+','.join(map(str,sh.bits))+'};',
            f'static const WideNode WN{i}[]={{'+(','.join('{%d,%d,%d}'%x for x in nodes) or '{0,0,0}')+'};',
            f'static const uint32_t WR{i}[]={{'+','.join(map(str,roots))+'};']


def inline_declaration(i,sh,g,sw):
    nodes,roots=g
    name=lambda r: str(r)+'ULL' if r<2 else 'v'+str(r)
    code=[f'static U WI{i}(U x,U u){{']
    # Same topological Shannon expression, every node consumes only earlier
    # node values and original source state/input bits.
    for n,(j,l,h) in enumerate(nodes,2):
        value=f'((x>>{j})&1)' if j<sw else f'((u>>{j-sw})&1)'
        code.append(f' U v{n}={value}?{name(h)}:{name(l)};')
    code.append(' return '+'|'.join(f'({name(r)}<<{j})' for j,r in zip(sh.bits,roots))+';}')
    return '\n'.join(code)

def inline_c(event=False):
    """Versioned native step dispatch; original interpreter source unchanged."""
    c=C_EVENT if event else C_WIDE
    if event:
        return c.replace('unsigned sb,U im,U*diag)', 'unsigned sb,U im,WideStep stepfn,U*diag)').replace('roots,sp,sb,diag)', 'roots,sp,sb,stepfn,diag)')
    c=c.replace('static int wide_orbit(', 'typedef U (*WideStep)(U,U);\nstatic int wide_orbit(')
    c=c.replace('const uint8_t*sp,unsigned sb,U*work)', 'const uint8_t*sp,unsigned sb,WideStep stepfn,U*work)')
    for call in ('wide_step(x,pat[k%L],nodes,roots,sp,sb)','wide_step(x,pat[i],nodes,roots,sp,sb)'):
        inp='pat[k%L]' if 'k%L' in call else 'pat[i]'
        c=c.replace(call,f'(stepfn?stepfn(x,{inp}):{call})')
    return c

C_WIDE=r'''
typedef struct {uint32_t var,lo,hi;} WideNode;
static U wide_eval(const WideNode*nodes,uint32_t n,U state,U input){
 while(n>=2){WideNode a=nodes[n-2];U b=a.var<SW?(state>>a.var)&1:(input>>(a.var-SW))&1;n=b?a.hi:a.lo;}
 return n;
}
static U wide_step(U x,U u,const WideNode*nodes,const uint32_t*roots,const uint8_t*sp,unsigned sb){
 U y=0;for(unsigned j=0;j<sb;j++)y|=wide_eval(nodes,roots[j],x,u)<<sp[j];return y;
}
static U wide_hash(U x){x^=x>>30;x*=UINT64_C(0xbf58476d1ce4e5b9);x^=x>>27;x*=UINT64_C(0x94d049bb133111eb);return x^(x>>31);}
static size_t wide_slot(U x,const U*boundary,const uint32_t*slots,size_t mask){
 size_t h=(size_t)wide_hash(x)&mask;
 while(slots[h]&&boundary[slots[h]-1]!=x)h=(h+1)&mask;
 return h;
}
// Input progression of fixed L defines deterministic whole-boundary map.
// Observe all ticks, not just boundaries. Second traversal of one exact
// detected cycle counts its contribution; earliest hits already occurred.
// At most two complete traversals of the bounded stored orbit.
static int wide_orbit(U*state,U ticks,const U*pat,unsigned L,U origin,U observed,U*out,
 const WideNode*nodes,const uint32_t*roots,const uint8_t*sp,unsigned sb,U*work){
 U mask=0;for(unsigned j=0;j<sb;j++)mask|=UINT64_C(1)<<sp[j];U x=*state&mask,obs=observed&mask;
 U q=ticks/L,tail=ticks%L,stored=0,mu=0,period=0;
 if(q<=8){
  if(q*L+tail>MAX_WORK-*work)return 5;
  for(U k=0;k<q*L+tail;k++){x=wide_step(x,pat[k%L],nodes,roots,sp,sb);U bits=obs;
   while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;observe(out+3*j,origin+k+1,x>>j&1);}}
  *work+=q*L+tail;*state=(*state&~mask)|x;return 0;
 }
 U cap=q<MAX_BOUND?q:MAX_BOUND;if(sb<64&&cap>(UINT64_C(1)<<sb))cap=UINT64_C(1)<<sb;
 size_t count=1;while(count<2*(cap+1))count*=2;
 if((cap+1)*sizeof(U)+count*sizeof(uint32_t)>MAX_ALLOC)return 4;
 U*boundary=malloc((cap+1)*sizeof(U));uint32_t*slots=calloc(count,sizeof(uint32_t));
 if(!boundary||!slots){free(boundary);free(slots);return 4;}
 boundary[0]=x;slots[wide_slot(x,boundary,slots,count-1)]=1;int rc=0;
 for(U k=0;k<q;k++){
  if(stored>=cap||L>MAX_WORK-*work){rc=5;goto done;}
  for(unsigned i=0;i<L;i++){x=wide_step(x,pat[i],nodes,roots,sp,sb);U bits=obs,t=origin+k*L+i+1;
   while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;observe(out+3*j,t,x>>j&1);}}
  *work+=L;stored++;boundary[stored]=x;size_t h=wide_slot(x,boundary,slots,count-1);
  if(slots[h]){mu=slots[h]-1;period=stored-mu;break;}slots[h]=(uint32_t)(stored+1);
 }
 if(stored<q){
  if(!period){rc=6;goto done;}U remain=q-stored,reps=remain/period,rem=remain%period;
  U final_x=x;
  // If no full unseen repetition is needed, replay only the remainder.
  U replay=reps?period:rem;
  if(replay*L>MAX_WORK-*work){rc=5;goto done;}
  for(U k=0;k<replay;k++){
   U factor=reps+(k<rem);
   for(unsigned i=0;i<L;i++){x=wide_step(x,pat[i],nodes,roots,sp,sb);U bits=obs;
    while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;out[3*j]+=factor*(x>>j&1);}}
   if(k+1==rem)final_x=x;
  }
  *work+=replay*L;x=final_x;
 }
 if(tail>MAX_WORK-*work){rc=5;goto done;}
 for(unsigned i=0;i<tail;i++){x=wide_step(x,pat[i],nodes,roots,sp,sb);U bits=obs,t=origin+q*L+i+1;
  while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;observe(out+3*j,t,x>>j&1);}}
 *work+=tail;*state=(*state&~mask)|x;
 done:free(boundary);free(slots);return rc;
}
'''
C_EVENT=r'''
static int wide_events(U*state,U input,U ticks,const U*events,size_t ne,U observed,U*out,
 const WideNode*nodes,const uint32_t*roots,const uint8_t*sp,unsigned sb,U im,U*diag){
 U u=input,start=0;int rc;
 for(size_t i=0;i<ne;i++){U v=events[2*i+1];if((v&im)==(u&im)){diag[3]++;continue;}
  U end=events[2*i];diag[1]++;rc=wide_orbit(state,end-start,&u,1,start,observed,out,nodes,roots,sp,sb,diag);if(rc)return rc;
  u=v;start=end;}
 if(ticks>start){diag[1]++;rc=wide_orbit(state,ticks-start,&u,1,start,observed,out,nodes,roots,sp,sb,diag);if(rc)return rc;}
 return 0;
}
'''
