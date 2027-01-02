"""Versioned no-heap orbit strategy for generated block C library.

Brent-style doubling compares full states, never hashes or approximates. The
first pass observes every tick until horizon or a repeat, then replays the
cycle with multiplicity for exact counts and final boundary. Earliest hits
were already observed before any skip. Constant number of state words, bounded
period arrays. The new profile is opt-in; previous artifacts remain byte-exact.
"""
import re
from .verified_region import Unsupported

# Observe while traversing. Once tortoise==x the cycle starts at x and lambda
# is exact. Every phase in this cycle has already been seen. Thus replay only
# needs counts and exact final state, not new first occurrences.
FINITE_EVENT=r'''
static int finite_span(unsigned*s,unsigned u,U origin,U n,U obs,U*out,const uint8_t*sp,unsigned sb,const uint16_t*table,U*work){
 unsigned x=*s,tortoise=x;U power=1,lam=0,stored=0,period=0;
 while(stored<n){
  if(stored>=MAX_BOUND||*work>=MAX_WORK)return 5;
  x=next_local(table,x,u,sb);U bits=obs;stored++;(*work)++;
  while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;observe(out+3*sp[j],origin+stored,x>>j&1);}
  lam++;if(x==tortoise){period=lam;break;}
  if(lam==power){tortoise=x;power*=2;lam=0;}
 }
 if(stored<n){
  if(!period)return 6;U remain=n-stored,reps=remain/period,rem=remain%period,replay=reps?period:rem;
  unsigned final_x=x;if(replay>MAX_WORK-*work)return 5;
  for(U k=0;k<replay;k++){
   U factor=reps+(k<rem);x=next_local(table,x,u,sb);U bits=obs;
   while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;out[3*sp[j]]+=factor*(x>>j&1);}
   if(k+1==rem)final_x=x;
  }
  *work+=replay;x=final_x;
 }
 *s=x;return 0;
}
'''
FINITE_PERIOD=r'''
static int finite_shard(U *state,U ticks,const U*inputs,unsigned L,U observed,U*out,
 const uint8_t*sp,unsigned sb,const uint8_t*ip,unsigned ib,const uint16_t*table,U*work){
 if(!ticks)return 0;
 unsigned x=(unsigned)project(*state,sp,sb),tortoise=x;
 U obs=project(observed,sp,sb),q=ticks/L,tail=ticks%L,stored=0,power=1,lam=0,period=0;
 uint16_t pat[4096];for(unsigned i=0;i<L;i++)pat[i]=(uint16_t)project(inputs[i],ip,ib);
 while(stored<q){
  if(stored>=MAX_BOUND||L>MAX_WORK-*work)return 5;
  for(unsigned i=0;i<L;i++){x=next_local(table,x,pat[i],sb);U bits=obs,t=stored*L+i+1;
   while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;observe(out+3*sp[j],t,x>>j&1);}}
  *work+=L;stored++;lam++;if(x==tortoise){period=lam;break;}
  if(lam==power){tortoise=x;power*=2;lam=0;}
 }
 if(stored<q){
  if(!period)return 6;U remain=q-stored,reps=remain/period,rem=remain%period,replay=reps?period:rem;
  unsigned final_x=x;if(replay*L>MAX_WORK-*work)return 5;
  for(U k=0;k<replay;k++){
   U factor=reps+(k<rem);
   for(unsigned i=0;i<L;i++){x=next_local(table,x,pat[i],sb);U bits=obs;
    while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;out[3*sp[j]]+=factor*(x>>j&1);}}
   if(k+1==rem)final_x=x;
  }
  *work+=replay*L;x=final_x;
 }
 if(tail>MAX_WORK-*work)return 5;
 for(unsigned i=0;i<tail;i++){x=next_local(table,x,pat[i],sb);U bits=obs,t=q*L+i+1;
  while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;observe(out+3*sp[j],t,x>>j&1);}}
 *work+=tail;*state=scatter(*state,x,sp,sb);return 0;
}
'''
WIDE=r'''
static int wide_orbit(U*state,U ticks,const U*pat,unsigned L,U origin,U observed,U*out,
 const WideNode*nodes,const uint32_t*roots,const uint8_t*sp,unsigned sb,U*work){
 U mask=0;for(unsigned j=0;j<sb;j++)mask|=UINT64_C(1)<<sp[j];U x=*state&mask,obs=observed&mask,tortoise=x;
 U q=ticks/L,tail=ticks%L,stored=0,power=1,lam=0,period=0;
 while(stored<q){
  if(stored>=MAX_BOUND||L>MAX_WORK-*work)return 5;
  for(unsigned i=0;i<L;i++){x=wide_step(x,pat[i],nodes,roots,sp,sb);U bits=obs,t=origin+stored*L+i+1;
   while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;observe(out+3*j,t,x>>j&1);}}
  *work+=L;stored++;lam++;if(x==tortoise){period=lam;break;}
  if(lam==power){tortoise=x;power*=2;lam=0;}
 }
 if(stored<q){
  if(!period)return 6;U remain=q-stored,reps=remain/period,rem=remain%period,replay=reps?period:rem;
  U final_x=x;if(replay*L>MAX_WORK-*work)return 5;
  for(U k=0;k<replay;k++){
   U factor=reps+(k<rem);
   for(unsigned i=0;i<L;i++){x=wide_step(x,pat[i],nodes,roots,sp,sb);U bits=obs;
    while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;out[3*j]+=factor*(x>>j&1);}}
   if(k+1==rem)final_x=x;
  }
  *work+=replay*L;x=final_x;
 }
 if(tail>MAX_WORK-*work)return 5;
 for(unsigned i=0;i<tail;i++){x=wide_step(x,pat[i],nodes,roots,sp,sb);U bits=obs,t=origin+q*L+i+1;
  while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;observe(out+3*j,t,x>>j&1);}}
 *work+=tail;*state=(*state&~mask)|x;return 0;
}
'''

def _replace_function(c,name,next_marker,new):
    start='static int '+name+'('
    if c.count(start)!=1:raise Unsupported('bounded profile missing unique '+name)
    a=c.index(start)
    b=c.find(next_marker,a)
    if b<0:raise Unsupported('bounded profile end marker '+name)
    # Preserve preceding definitions and anything following the old function.
    return c[:a]+new.lstrip()+c[b:]

def transform(c,mode,period_cap):
    if 'static int finite_span(' in c:
        c=_replace_function(c,'finite_span','static int finite_events(',FINITE_EVENT)
    if 'static int finite_shard(' in c:
        c=_replace_function(c,'finite_shard','static int translation_shard(',FINITE_PERIOD)
    if 'static int wide_orbit(' in c:
        # Wide evaluator may have source-selected direct Shannon function.
        # The inline function pointer is part of its already-proved wrapper.
        new=WIDE
        if 'WideStep stepfn' in c:
            new=new.replace('unsigned sb,U*work)','unsigned sb,WideStep stepfn,U*work)').replace('wide_step(x,pat[i],nodes,roots,sp,sb)','(stepfn?stepfn(x,pat[i]):wide_step(x,pat[i],nodes,roots,sp,sb))')
        marker='static int wide_events(' if mode=='events' else 'static unsigned next_local('
        c=_replace_function(c,'wide_orbit',marker,new)
    c=c.replace('[4096]',f'[{period_cap}]').replace('L>4096',f'L>{period_cap}')
    # All active library functions must be heap-free. Native debug mains are
    # not compiled in the block bundle and may retain I/O allocations.
    active=c.split('#ifdef GLYPH_EXEC_MAIN')[0]
    if re.search(r'\b(?:malloc|calloc|realloc|free)\s*\(',active):
        raise Unsupported('bounded profile contains heap allocation')
    return c

def cost_cap(kind,width):
    n=1<<width
    # Brent detection takes less than 3N steps for an N-state orbit; the
    # repeated-state replay is at most one period, thus <=4N or twice the
    # declared first-traversal bound, whichever is less.
    return min(4*n,2*32768)
