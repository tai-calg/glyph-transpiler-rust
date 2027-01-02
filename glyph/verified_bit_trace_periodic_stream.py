"""Periodic trace API: explicit repeated sample block + tail.
All auto engines supply exact fallback. Affine routes specialize a runtime
pattern of source-proved joint/cofactor matrices. Compose each period,
collect all within-period chronological pulse rows, close their span
under the period matrix. Zero parity proves no pulse in any repetition
or its prefix, so logarithmic repeated period composition is exact.
"""
from .verified_bit_trace_wide import bitperm

def render(p,selected,engine,fast=False,cycle=False):
    sw,iw=p.cert['state_width'],p.cert['input_width'];sm=(1<<sw)-1;im=(1<<iw)-1
    af=engine.get('affine');joint=selected=='joint-affine-zero-pulse';usable=selected in ('affine-zero-pulse','joint-affine-zero-pulse') and af is not None
    decl='';plan=dict(mode='generic-periodic-stream-v1',max_ticks=100000000,scope='exact repeated raw pattern and tail, preserves all timestamps and full final; bounded by supplied tick cap')
    if usable:
        dim=af['augmented_dimension'];pos=af['pulse_state_position'];mats=af['source_matrices'];cases=af['input_cases']
        ctrl=af['control_input_positions'] if joint else list(range(iw));mapping=[c.get('matrix',-1) for c in cases]
        assert len(mapping)==1<<len(ctrl) and 1<=sw<=63 and dim<=64
        key=bitperm('u',[(j,i) for i,j in enumerate(ctrl)]) if ctrl else '0'
        # Substitute held input and augmented constant into the row. Joint
        # affine data dimensions are runtime values, not enumerated keys.
        subst=(f'((row&SM)|((uint64_t)parity(row&((u<<{sw})|UINT64_C({1<<(dim-1)})))<<{sw}))' if joint else 'row')
        linear_decl,linear_plan=linear_fast(sw,pos,mats,key) if fast else ('',None)
        decl=(f'#define SD {sw+1}\n#define SWIDTH {sw}\n#define AD {dim}\n#define PULSE {pos}\n'
              +'static const int8_t PMAP[]={'+','.join(map(str,mapping))+'};\n'
              +'static const uint64_t PMAT[]={'+','.join(str(v)+'ULL' for rows in mats for v in rows)+'};\n'
              +AFFINE.replace('@SUBST@',subst).replace('@KEY@',key))
        if linear_decl:
            mark='static int period_zero(';assert decl.count(mark)==1;decl=decl.replace(mark,linear_decl+'\n'+mark,1)
            mark=' uint64_t p[SD],next[SD],basis[SD]={0};';assert decl.count(mark)==1;decl=decl.replace(mark,' int quick=linear_period(state,pattern,length,repeats,tail,final);if(quick)return quick;if(length>256)return 0;\n'+mark,1)
        plan=dict(mode='source-affine-periodic-zero-pulse-v1',max_ticks=100000000,max_proof_period=256,min_proof_repeats=32,state_dimension=sw+1,source_augmented_dimension=dim,
            controls=ctrl,source_matrices=len(mats),scope='runtime period affine composition; collect every within-period pulse row and prove their span invariant under period transition; zero parity certifies repetition and tail; else exact fallback')
        if linear_plan:plan['common_linear_period']=linear_plan;plan['mode']='source-affine-periodic-zero-pulse-v2'
    opt=OPT.replace('length<=256','length<=4096') if usable and fast and linear_decl else OPT
    source=GENERIC.replace('@SM@',str(sm)+'ULL').replace('@IM@',str(im)+'ULL').replace('@DECL@',decl).replace('@OPT@',opt if usable else '')
    if cycle:
        source=forward_cycle(source)
        plan['generic_fallback']='forward full-state Brent anchor; copy every chronological cycle event with exact offsets; no additional state steps'
        if not usable:plan['mode']='generic-periodic-stream-v2'
    return {'periodic.c':source,'glyph_periodic_trace.h':HEADER},plan

HEADER=r'''#ifndef GLYPH_PERIODIC_TRACE_H
#define GLYPH_PERIODIC_TRACE_H
#include "glyph_wide_trace_stream.h"
#ifdef __cplusplus
extern "C" {
#endif
/* Repeat length native samples, repeats times, then the first tail samples.
 * tail < length, total ticks <=100M. length=0 only with repeats=tail=0.
 * Every event timestamp is zero-based across the full repeated input.
 * No heap, disjoint immutable input and scratch. Errors do not commit
 * final/written; scratch may be partial, discard it. */
int glyph_wide_trace_periodic(uint64_t state,const glyph_wide_sample *pattern,size_t length,uint32_t repeats,uint32_t tail,
 glyph_wide_event *scratch,size_t cap,uint64_t *full_final,size_t *written);
#ifdef __cplusplus
}
#endif
#endif
'''
GENERIC=r'''#include "glyph_periodic_trace.h"
#include <string.h>
#define SM @SM@
#define IM @IM@
@DECL@
int glyph_wide_trace_periodic(uint64_t state,const glyph_wide_sample *pattern,size_t length,uint32_t repeats,uint32_t tail,
 glyph_wide_event *scratch,size_t cap,uint64_t *full_final,size_t *written){
 if(!full_final||!written||(state&~SM)||length>GLYPH_WIDE_MAX_TICKS||(!pattern&&length)||(!scratch&&cap))return 1;
 if(!length){if(repeats||tail)return 1;*full_final=state;*written=0;return 0;}
 if(tail>=length||(uint64_t)length*repeats+tail>GLYPH_WIDE_MAX_TICKS)return 1;
 for(size_t j=0;j<length;j++)if(((uint64_t)pattern[j])&~IM)return 1;
 @OPT@
 size_t got=0;uint32_t tick=0;
 for(uint32_t i=0;i<repeats;i++){
  size_t n=0;uint64_t next;int rc=glyph_wide_trace_samples(state,pattern,length,scratch?scratch+got:NULL,cap-got,&next,&n);if(rc)return rc;
  for(size_t j=0;j<n;j++)scratch[got+j].tick+=tick;got+=n;state=next;tick+=(uint32_t)length;
 }
 if(tail){size_t n=0;uint64_t next;int rc=glyph_wide_trace_samples(state,pattern,tail,scratch?scratch+got:NULL,cap-got,&next,&n);if(rc)return rc;
  for(size_t j=0;j<n;j++)scratch[got+j].tick+=tick;got+=n;state=next;}
 *full_final=state;*written=got;return 0;
}
'''
OPT=r'''if(length<=256&&repeats>=32){uint64_t fast;int ok=period_zero(state,pattern,length,repeats,tail,&fast);
  if(ok<0)return 99;if(ok){*full_final=fast;*written=0;return 0;}}
'''
AFFINE=r'''
static inline unsigned parity(uint64_t x){
#if defined(__GNUC__) || defined(__clang__)
 return __builtin_parityll(x);
#else
 x^=x>>32;x^=x>>16;x^=x>>8;x^=x>>4;return (0x6996u>>(x&15))&1;
#endif
}
static inline unsigned lowbit(uint64_t x){
#if defined(__GNUC__) || defined(__clang__)
 return __builtin_ctzll(x);
#else
 unsigned j=0;while(!(x&1)){x>>=1;j++;}return j;
#endif
}
static inline unsigned highbit(uint64_t x){
#if defined(__GNUC__) || defined(__clang__)
 return 63-__builtin_clzll(x);
#else
 unsigned j=0;while(x>>=1)j++;return j;
#endif
}
static uint64_t mulrow(uint64_t row,const uint64_t p[SD]){uint64_t r=0;while(row){unsigned j=lowbit(row);r^=p[j];row&=row-1;}return r;}
static unsigned basis_add(uint64_t b[SD],uint64_t row){while(row){unsigned j=highbit(row);if(!b[j]){b[j]=row;return 1;}row^=b[j];}return 0;}
static uint64_t apply(const uint64_t p[SD],uint64_t state){uint64_t next=0;for(unsigned j=0;j<SD;j++)next|=(uint64_t)parity(p[j]&state)<<j;return next;}
static int period_zero(uint64_t state,const glyph_wide_sample *pattern,size_t length,uint32_t repeats,uint32_t tail,uint64_t *final){
 uint64_t p[SD],next[SD],basis[SD]={0};for(unsigned j=0;j<SD;j++)p[j]=UINT64_C(1)<<j;unsigned rank=0;
 for(size_t i=0;i<length;i++){
  uint64_t u=pattern[i];int mode=PMAP[@KEY@];if(mode<0)return 0;const uint64_t *a=PMAT+(size_t)mode*AD;
  for(unsigned j=0;j<SWIDTH;j++){uint64_t row=a[j];next[j]=mulrow(@SUBST@,p);}next[SWIDTH]=p[SWIDTH];
  memcpy(p,next,sizeof(p));rank+=basis_add(basis,p[PULSE]);
 }
 /* Span contains every pulse of the period. Close under period matrix.
  * Rank increase is bounded by SD; equality of rank proves invariance. */
 unsigned before;
 do{before=rank;for(unsigned j=0;j<SD;j++)if(basis[j])rank+=basis_add(basis,mulrow(basis[j],p));}while(rank!=before);
 uint64_t s=state|(UINT64_C(1)<<SWIDTH);for(unsigned j=0;j<SD;j++)if(parity(basis[j]&s))return 0;
 for(uint32_t n=repeats;n;n>>=1){if(n&1)s=apply(p,s);if(n>1){for(unsigned j=0;j<SD;j++)next[j]=mulrow(p[j],p);memcpy(p,next,sizeof(p));}}
 state=s&SM;
 if(tail){uint64_t end;size_t got;int rc=glyph_wide_trace_samples(state,pattern,tail,NULL,0,&end,&got);if(rc||got)return -1;state=end;}
 *final=state;return 1;
}
'''

# A source cofactor whose entire pulse row is zero has no pulse for ANY
# state/data. If one such cofactor covers the whole pattern, its linear
# state map A is constant; only the affine offset changes with actual data.
# Obtain c = exact one-period execution from zero. Then P(x)=A^L*x XOR c,
# and binary composition of (stride,c) uses the source-derived A powers.
# This avoids building and squaring a dense runtime period matrix.
def linear_fast(sw,pulse,mats,key):
    from .verified_bit_trace_affine_fast import matrix_powers
    sm=(1<<sw)-1;chosen=[i for i,r in enumerate(mats) if r[pulse]==0]
    if not chosen:return '',None
    maps=[chosen.index(i) if i in chosen else -1 for i in range(len(mats))]
    rows=[tuple(r&sm for r in mats[i][:sw]) for i in chosen]
    input_used=0;output_used=0
    for a in rows:
        for j,r in enumerate(a):
            input_used|=r
            if r:output_used|=1<<j
    width=32 if output_used<1<<32 else 64
    for chunk in (8,4):
        starts=[j for j in range(0,sw,chunk) if input_used&(((1<<chunk)-1)<<j)]
        storage=len(rows)*27*len(starts)*(1<<chunk)*(width//8)
        if storage<=512*1024:break
    else:return '',None
    values=[];lanes=1<<chunk
    for a in rows:
        for matrix in matrix_powers(a):
            for j in starts:
                cols=[sum(((r>>k)&1)<<i for i,r in enumerate(matrix)) if k<sw else 0 for k in range(j,j+chunk)]
                table=[0]
                for col in cols:table.extend(x^col for x in table[:])
                values.extend(table)
    decl='static const int8_t LMAP[]={'+','.join(map(str,maps))+'};\n'
    decl+=f'static const uint{width}_t LTABLE[]={{'+(','.join(str(x)+'ULL' for x in values) or '0')+'};\n'
    body='^'.join(f'((uint64_t)t[{i*lanes}+((x>>{j})&{lanes-1})])' for i,j in enumerate(starts)) or '0'
    decl+=f'static uint64_t linear_apply(unsigned mode,unsigned k,uint64_t x){{const uint{width}_t *t=LTABLE+((size_t)mode*27+k)*{len(starts)*lanes};return {body};}}\n'
    decl+=LINEAR.replace('@KEY@',key)
    plan=dict(mode='constant-linear-map-period-affine-offset-v1',eligible_matrix_indices=chosen,chunk_bits=chunk,chunk_starts=starts,table_entry_bits=width,table_bytes=storage,max_fast_period=4096,
        scope='all pattern inputs same source cofactor with identically zero pulse; direct period offset from zero; exact A powers and binary affine composition, no omitted events')
    return decl,plan
LINEAR=r'''
static uint64_t linear_jump(unsigned mode,uint64_t x,uint32_t n){for(unsigned k=0;n;n>>=1,k++)if(n&1)x=linear_apply(mode,k,x);return x;}
static int linear_period(uint64_t state,const glyph_wide_sample *pattern,size_t length,uint32_t repeats,uint32_t tail,uint64_t *final){
 uint64_t u=pattern[0];int mode=PMAP[@KEY@];if(mode<0||LMAP[mode]<0)return 0;unsigned fast=(unsigned)LMAP[mode];
 for(size_t i=1;i<length;i++){u=pattern[i];if(PMAP[@KEY@]!=mode)return 0;}
 uint64_t c;size_t got;int rc=glyph_wide_trace_samples(0,pattern,length,NULL,0,&c,&got);if(rc||got)return -1;
 uint32_t stride=(uint32_t)length;uint64_t x=state;
 for(uint32_t q=repeats;q;q>>=1){if(q&1)x=linear_jump(fast,x,stride)^c;if(q>1){c=linear_jump(fast,c,stride)^c;stride*=2;}}
 if(tail){uint64_t end;rc=glyph_wide_trace_samples(x,pattern,tail,NULL,0,&end,&got);if(rc||got)return -1;x=end;}
 *final=x;return 1;
}
'''

# Optional raw sample path. A bounded prefix proposes a period; memcmp of
# the entire original buffer is the exact equality check (not a hash).
# Run the periodic proof on the proposed pattern without committing; if
# it is not zero-pulse or the full buffer differs, use the original raw
# entry point. Never call generic periodic fallback from the raw detector.
def bind_raw_detector(sources,periodic_plan):
    if periodic_plan['mode'] not in ('source-affine-periodic-zero-pulse-v1','source-affine-periodic-zero-pulse-v2'):
        return dict(mode='unchanged-raw',reason='no affine periodic proof route')
    targets=[k for k,v in sources.items() if k!='periodic.c' and k.endswith('.c') and 'int glyph_wide_trace_samples(' in v]
    if len(targets)!=1:raise AssertionError('raw stream implementation binding')
    target=targets[0];old=sources[target];assert old.count('int glyph_wide_trace_samples(')==1
    sources[target]=old.replace('int glyph_wide_trace_samples(','int glyph_wide_trace_samples_base(')
    periodic=sources['periodic.c'].replace('glyph_wide_trace_samples(','glyph_wide_trace_samples_base(')
    marker='#include <string.h>';assert periodic.count(marker)==1
    periodic=periodic.replace(marker,marker+'\nint glyph_wide_trace_samples_base(uint64_t,const glyph_wide_sample *,size_t,glyph_wide_event *,size_t,uint64_t *,size_t *);')
    sources['periodic.c']=periodic+'\n'+RAW
    return dict(mode='raw-exact-period-prefix-v1',min_samples=4096,prefix_window=512,max_period=256,min_period=2,scope='bounded KMP prefix proposal, source-affine zero-pulse proof, full equality memcmp over all input samples; otherwise original raw stream; no unproved skips')
RAW=r'''
int glyph_wide_trace_samples(uint64_t state,const glyph_wide_sample *samples,size_t n,
 glyph_wide_event *scratch,size_t cap,uint64_t *full_final,size_t *written){
 if(!full_final||!written||(state&~SM)||n>GLYPH_WIDE_MAX_TICKS||(!samples&&n)||(!scratch&&cap))return 1;
 if(n>=4096){
  /* Shortest period of the fixed prefix. Prefix alone is NEVER sufficient. */
  uint16_t pi[512]={0};for(unsigned i=1;i<512;i++){
   unsigned j=pi[i-1];while(j&&samples[i]!=samples[j])j=pi[j-1];if(samples[i]==samples[j])++j;pi[i]=(uint16_t)j;
  }
  size_t len=512-pi[511];
  if(len>=2&&len<=256){
   int valid=1;for(size_t j=0;j<len;j++)if(((uint64_t)samples[j])&~IM){valid=0;break;}
   if(valid&&n/len>=32){uint64_t fast;uint32_t repeats=(uint32_t)(n/len),tail=(uint32_t)(n%len);
    int ok=period_zero(state,samples,len,repeats,tail,&fast);
    if(ok<0)return 99;
    if(ok&&memcmp(samples+len,samples,(n-len)*sizeof(*samples))==0){*full_final=fast;*written=0;return 0;}
   }
  }
 }
 return glyph_wide_trace_samples_base(state,samples,n,scratch,cap,full_final,written);
}
'''


# A forward exact full-state repeat at the SAME pattern phase is enough
# to reuse future transitions. Unlike a separate orbit search, the first
# cycle events are already in output scratch. No extra speculative steps.
def forward_cycle(code):
    old=""" size_t got=0;uint32_t tick=0;
 for(uint32_t i=0;i<repeats;i++){
  size_t n=0;uint64_t next;int rc=glyph_wide_trace_samples(state,pattern,length,scratch?scratch+got:NULL,cap-got,&next,&n);if(rc)return rc;
  for(size_t j=0;j<n;j++)scratch[got+j].tick+=tick;got+=n;state=next;tick+=(uint32_t)length;
 }"""
    new=""" size_t got=0,anchor_event=0;uint32_t tick=0,anchor_rep=0,power=1,i=0;uint64_t anchor_state=state;int found=0;
 while(i<repeats){
  size_t n=0;uint64_t next;int rc=glyph_wide_trace_samples(state,pattern,length,scratch?scratch+got:NULL,cap-got,&next,&n);if(rc)return rc;
  for(size_t j=0;j<n;j++)scratch[got+j].tick+=tick;got+=n;state=next;tick+=(uint32_t)length;++i;
  if(!found){
   if(state==anchor_state){
    uint32_t cycle_len=i-anchor_rep,copies=(repeats-i)/cycle_len,cycle_ticks=(uint32_t)length*cycle_len;size_t events=got-anchor_event;
    if(events&&copies>(cap-got)/events)return 2;
    if(events)for(uint32_t k=1;k<=copies;k++){uint32_t shift=k*cycle_ticks;
     for(size_t j=0;j<events;j++){glyph_wide_event e=scratch[anchor_event+j];e.tick+=shift;scratch[got++]=e;}}
    i+=copies*cycle_len;tick+=copies*cycle_ticks;found=1;
   }else if(i-anchor_rep==power){anchor_rep=i;anchor_event=got;anchor_state=state;if(power<GLYPH_WIDE_MAX_TICKS/2)power*=2;else power=GLYPH_WIDE_MAX_TICKS;}
  }
 }"""
    assert code.count(old)==1
    return code.replace(old,new,1)
