"""Source-certified chronological pulse traces, finite exact input replay.

The selected Boolean leaf is a post-step pulse, NOT a level-change detector.
Every asserted tick emits its zero-based input tick and the entire post-state.
All transitions are taken from the complete canonical source BDD. Binary
lifting composes exact next-state and pulse counts; the first-hit table walks
the complete finite graph up to repetition, never extrapolates sampled data.
"""
from .verified_region import Unsupported

MAX_TICKS=100_000_000
MAX_COMBINED=12
MAX_STATE=10
MAX_INPUT=8

def render(p,pulse,*,project_fields=None):
    if project_fields is not None:
        from .verified_bit_trace_projection import derive,header
        local,projection=derive(p,pulse,project_fields)
        files,plan=render(local,pulse)
        marker='#define GLYPH_TRACE_STATE_BITS '
        if files['glyph_trace.h'].count(marker)!=1:raise AssertionError('projection header marker')
        files['glyph_trace.h']=files['glyph_trace.h'].replace(marker,header(projection)+chr(10)+marker,1)
        plan['projection']=projection
        return files,plan
    sw,iw=p.cert['state_width'],p.cert['input_width']
    if not (1<=sw<=MAX_STATE and 1<=iw<=MAX_INPUT and sw+iw<=MAX_COMBINED):
        raise Unsupported('trace finite table exceeds declared width budget')
    names=['.'.join(x) for x in p.cert['state_leaves']]
    if pulse not in names:raise ValueError('pulse must name a Boolean state leaf')
    b=names.index(pulse);ns=1<<sw;total=1<<(sw+iw);mask=ns-1
    nxt=[sum(p.manager.evaluate(r,z)<<j for j,r in enumerate(p.roots)) for z in range(total)]
    jumps=[nxt];counts=[[(s>>b)&1 for s in nxt]]
    levels=sw+1
    for k in range(1,levels):
        last=jumps[-1];c=counts[-1]
        pos=[(z&~mask)|s for z,s in enumerate(last)]
        jumps.append([last[q] for q in pos])
        counts.append([x+c[q] for x,q in zip(c,pos)])
    # The earliest pulse is at most ns steps away or unreachable, because
    # a repeated finite state under a fixed input repeats its future forever.
    ds=[];hits=[];mus=[];periods=[];entries=[];prefixes=[];cycle_counts=[]
    for z in range(total):
        base=z&~mask;s=z&mask;d=0;h=0;seen={s:0};prefix=[0]
        for i in range(1,ns+1):
            s=nxt[base|s];is_pulse=(s>>b)&1;prefix.append(prefix[-1]+is_pulse)
            if is_pulse and not d:d=i;h=s
            if s in seen:
                mu=seen[s];period=i-mu;break
            seen[s]=i
        else:raise AssertionError('finite graph must repeat')
        ds.append(d);hits.append(h);mus.append(mu);periods.append(period)
        entries.append(s);prefixes.append(prefix[mu]);cycle_counts.append(prefix[i]-prefix[mu])
    # Source-derived specialization. No held-input cycle may emit, and
    # the exact prefix must contain at most one pulse, for every assignment.
    single=all(v<=1 and c==0 for v,c in zip(prefixes,cycle_counts))
    fixed=all(v==1 for v in periods)
    # All emitted pulses are post-states of a real source transition. Find
    # the minimum distance between any two such pulses across ALL input paths.
    # Multi-source BFS proves a conservative total-event capacity bound even
    # for arbitrary initial states (first event may occur at the first tick).
    pulse_states={x for x in nxt if x>>b&1}
    gap=0
    if pulse_states:
        seen=set(pulse_states);front=set(pulse_states)
        for distance in range(1,ns+1):
            successors={nxt[(u<<sw)|x] for x in front for u in range(1<<iw)}
            if successors&pulse_states:gap=distance;break
            front=successors-seen;seen.update(front)
            if not front:break
        # No next pulse reachable: arbitrary replay has at most one pulse.
        if not gap:gap=MAX_TICKS
    flat=lambda v:','.join(str(x) for r in v for x in r)
    arr=lambda v:','.join(map(str,v))
    c=CODE.replace('@SW@',str(sw)).replace('@SM@',str(mask)).replace('@IM@',str((1<<iw)-1)).replace('@JUMP@',flat(jumps)).replace('@COUNT@',flat(counts)).replace('@DIST@',arr(ds)).replace('@HIT@',arr(hits)).replace('@TOTAL@',str(total)).replace('@MU@',arr(mus)).replace('@LAMBDA@',arr(periods)).replace('@ENTRY@',arr(entries)).replace('@PREFIX@',arr(prefixes)).replace('@CYCLE@',arr(cycle_counts)).replace('@PULSE@',str(b)).replace('@GAP@',str(gap)).replace('@SINGLE@',str(int(single))).replace('@FIXED@',str(int(fixed)))
    h=HEADER.replace('@SW@',str(sw)).replace('@IW@',str(iw)).replace('@PULSE@',str(b)).replace('@GAP@',str(gap))
    plan=dict(mode='complete-finite-pulse-trace-v5',pulse=pulse,pulse_bit=b,state_width=sw,input_width=iw,complete_transition_assignments=total,
              levels=levels,min_pulse_spacing=gap,held_input_single_pulse=single,held_input_all_fixed_points=fixed,max_ticks=MAX_TICKS,table_bytes=total*(levels*6+14),post_step_tick_base=0,
              certificate_scope='exact source BDD transition relation and deterministic table recurrence, not machine-code proof')
    return {'trace.c':c,'glyph_trace.h':h},plan

HEADER=r'''#ifndef GLYPH_TRACE_H
#define GLYPH_TRACE_H
#include <stdint.h>
#include <stddef.h>
#define GLYPH_TRACE_STATE_BITS @SW@
#define GLYPH_TRACE_INPUT_BITS @IW@
#define GLYPH_TRACE_PULSE_BIT @PULSE@
#define GLYPH_TRACE_MIN_PULSE_SPACING @GAP@
/* Number of possible emitted pulses, for any valid initial state/input. */
static inline size_t glyph_trace_capacity(uint32_t ticks){
#if GLYPH_TRACE_MIN_PULSE_SPACING == 0
 (void)ticks;return 0;
#else
 return ticks?1+(ticks-1)/GLYPH_TRACE_MIN_PULSE_SPACING:0;
#endif
}
typedef struct {uint32_t ticks;uint8_t input;} glyph_trace_run;
typedef struct {uint32_t tick;uint32_t state;} glyph_trace_event;
#ifdef __cplusplus
extern "C" {
#endif
/* Buffers may not overlap; input must remain immutable during the call.
 * A pulse is asserted in the post-step state; tick zero is first input sample.
 * 0 success; 1 invalid; 2 insufficient output capacity (outputs unchanged).
 * No heap, no I/O, no hidden state. Raw samples include all input acquisition
 * data; this API never advances outside the supplied trace. */
int glyph_trace_runs(uint32_t state,const glyph_trace_run *runs,size_t n,
 glyph_trace_event *out,size_t cap,uint32_t *final,size_t *written);
int glyph_trace_samples(uint32_t state,const uint8_t *samples,size_t n,
 glyph_trace_event *out,size_t cap,uint32_t *final,size_t *written);
/* Single-pass replay to caller-owned SCRATCH. On failure scratch may contain
 * a partial trace and must be discarded; final and written are unchanged.
 * Only the 0 status authorizes use of any of the scratch contents. */
int glyph_trace_runs_scratch(uint32_t state,const glyph_trace_run *runs,size_t n,
 glyph_trace_event *scratch,size_t cap,uint32_t *final,size_t *written);
int glyph_trace_samples_scratch(uint32_t state,const uint8_t *samples,size_t n,
 glyph_trace_event *scratch,size_t cap,uint32_t *final,size_t *written);
#ifdef __cplusplus
}
#endif
#endif
'''
CODE=r'''#include "glyph_trace.h"
#define SW @SW@
#define SM @SM@
#define IM @IM@
#define TOTAL @TOTAL@
#define LIMIT 100000000u
#define SINGLE @SINGLE@
#define FIXED @FIXED@
static const uint16_t JUMP[]={@JUMP@};
static const uint32_t COUNT[]={@COUNT@};
static const uint16_t DIST[]={@DIST@};
static const uint16_t HIT[]={@HIT@};
static const uint16_t MU[]={@MU@};
static const uint16_t LAMBDA[]={@LAMBDA@};
static const uint16_t ENTRY[]={@ENTRY@};
static const uint16_t PREFIX[]={@PREFIX@};
static const uint16_t CYCLE[]={@CYCLE@};
static unsigned skip(unsigned s,unsigned u,uint32_t n,uint32_t *count){
 uint32_t k=0,base=u<<SW,z=base+s;
#if SINGLE
 if(count&&DIST[z]&&DIST[z]<=n)(*count)++;
 count=0;
#endif
 if(n==1){if(count)*count+=COUNT[z];return JUMP[z];}
#if FIXED && SINGLE
 if(n>=MU[z])return ENTRY[z];
#endif
 if(n>=MU[z]){
  n-=MU[z];unsigned period=LAMBDA[z];
  if(count)*count+=PREFIX[z]+(n/period)*CYCLE[z];
  n=period==1?0:n%period;s=ENTRY[z];
 }
 while(n){if(n&1){uint32_t z=k*TOTAL+base+s;if(count)*count+=COUNT[z];s=JUMP[z];}n>>=1;k++;}
 return s;
}
static unsigned emit(unsigned s,unsigned u,uint32_t n,uint32_t tick,glyph_trace_event *out,size_t *written){
 uint32_t base=u<<SW;
#if SINGLE
 unsigned z=base+s,d=DIST[z];
 if(d&&d<=n){out[(*written)++]=(glyph_trace_event){tick+d-1,HIT[z]};}
 return skip(s,u,n,0);
#else
 while(n){
  unsigned z=base+s,d=DIST[z];
  if(!d||d>n)return skip(s,u,n,0);
  s=HIT[z];tick+=d;n-=d;out[*written]=(glyph_trace_event){tick-1,s};++*written;
 }
 return s;
#endif
}
/* One iterator for prepacked and raw sample input. No allocation for packing. */
typedef struct {const glyph_trace_run *runs;const uint8_t *samples;size_t n;} input;
static unsigned span(input a,size_t *i,uint32_t *n){
 if(a.runs){glyph_trace_run r=a.runs[(*i)++];*n=r.ticks;return r.input;}
 unsigned u=a.samples[*i];size_t start=(*i)++;
 /* Match eight bytes at a time without aligned loads or out-of-range reads.
  * The C standard fallback is bytewise; the fixed-size GNU builtin is
  * emitted inline on the qualified host and has no library dependency. */
#if defined(__GNUC__) || defined(__clang__)
 uint64_t repeated=UINT64_C(0x0101010101010101)*u;
 while(a.n-*i>=8){uint64_t value;__builtin_memcpy(&value,a.samples+*i,8);if(value!=repeated)break;*i+=8;}
#endif
 while(*i<a.n&&a.samples[*i]==u)++*i;
 *n=(uint32_t)(*i-start);return u;
}
/* The policy affects performance only; both paths implement exact same
 * transition table. Dense raw traces avoid expensive run formation. */
static unsigned dense_input(input in){
 unsigned dense=in.samples&&in.n<=256;
 if(in.samples&&!dense&&in.n>1){
  size_t m=64,changes=0;
  for(size_t j=1;j<m;j++)changes+=in.samples[j]!=in.samples[j-1];
  dense=changes*8>=m;
 }
 return dense;
}
static int replay(unsigned s,input in,glyph_trace_event *out,size_t cap,uint32_t *final,size_t *written){
 if(!final||!written||s>SM||(!out&&cap)||in.n>LIMIT||(!in.runs&&!in.samples&&in.n))return 1;
 unsigned dense=dense_input(in);
 uint32_t total=0,n,count=0;size_t i=0;unsigned u,x=s;
 if(dense){
  unsigned need_count=cap<glyph_trace_capacity((uint32_t)in.n);
  if(need_count){
   for(i=0;i<in.n;i++){u=in.samples[i];if(u>IM)return 1;x=JUMP[(u<<SW)|x];count+=(x>>@PULSE@)&1;}
  }else{
   i=0;
#if defined(__GNUC__) || defined(__clang__)
   const uint64_t invalid=UINT64_C(0x0101010101010101)*(255u-IM);
   for(;in.n-i>=8;i+=8){uint64_t value;__builtin_memcpy(&value,in.samples+i,8);if(value&invalid)return 1;}
#endif
   for(;i<in.n;i++)if(in.samples[i]>IM)return 1;
  }
  if(count>cap)return 2;
  size_t got=0;
  for(i=0;i<in.n;i++){s=JUMP[(in.samples[i]<<SW)|s];if((s>>@PULSE@)&1)out[got++]=(glyph_trace_event){(uint32_t)i,s};}
  *final=s;*written=got;return 0;
 }
 /* Validate and count in the same preflight traversal before touching outputs. */
 unsigned need_count=cap<glyph_trace_capacity((uint32_t)(in.samples?in.n:LIMIT));
 while(i<in.n){u=span(in,&i,&n);if(!n||n>LIMIT-total||u>IM)return 1;total+=n;if(need_count)x=skip(x,u,n,&count);}
 if(count>cap)return 2;
 uint32_t tick=0;size_t got=0;i=0;
 while(i<in.n){u=span(in,&i,&n);s=emit(s,u,n,tick,out,&got);tick+=n;}
 *final=s;*written=got;return 0;
}
static int replay_scratch(unsigned s,input in,glyph_trace_event *out,size_t cap,uint32_t *final,size_t *written){
 if(!final||!written||s>SM||(!out&&cap)||in.n>LIMIT||(!in.runs&&!in.samples&&in.n))return 1;
 size_t i=0,got=0;uint32_t tick=0,n;unsigned u;
 if(dense_input(in)){
  for(;i<in.n;i++){u=in.samples[i];if(u>IM)return 1;s=JUMP[(u<<SW)|s];
   if((s>>@PULSE@)&1){if(got==cap)return 2;out[got++]=(glyph_trace_event){(uint32_t)i,s};}}
 }else{
  while(i<in.n){
   u=span(in,&i,&n);if(!n||n>LIMIT-tick||u>IM)return 1;
   unsigned base=u<<SW;
#if SINGLE
   unsigned z=base+s,d=DIST[z];
   if(d&&d<=n){if(got==cap)return 2;out[got++]=(glyph_trace_event){tick+d-1,HIT[z]};}
   s=skip(s,u,n,0);tick+=n;
#else
   while(n){
    unsigned z=base+s,d=DIST[z];if(!d||d>n){s=skip(s,u,n,0);tick+=n;break;}
    if(got==cap)return 2;
    s=HIT[z];tick+=d;n-=d;out[got++]=(glyph_trace_event){tick-1,s};
   }
#endif
  }
 }
 *final=s;*written=got;return 0;
}
int glyph_trace_runs_scratch(uint32_t s,const glyph_trace_run *r,size_t n,glyph_trace_event *o,size_t cap,uint32_t *f,size_t *w){
 return replay_scratch(s,(input){r,0,n},o,cap,f,w);
}
int glyph_trace_samples_scratch(uint32_t s,const uint8_t *r,size_t n,glyph_trace_event *o,size_t cap,uint32_t *f,size_t *w){
 return replay_scratch(s,(input){0,r,n},o,cap,f,w);
}
int glyph_trace_runs(uint32_t s,const glyph_trace_run *r,size_t n,glyph_trace_event *o,size_t cap,uint32_t *f,size_t *w){
 return replay(s,(input){r,0,n},o,cap,f,w);
}
int glyph_trace_samples(uint32_t s,const uint8_t *r,size_t n,glyph_trace_event *o,size_t cap,uint32_t *f,size_t *w){
 return replay(s,(input){0,r,n},o,cap,f,w);
}
'''
