"""Source-proved wide modular word + pulse equality congruence streaming.

For each semantic input cofactor, the word update must be constant modular
addition or constant reset, and the pulse must be false, true, or equality
of a contiguous low prefix of the OLD word. The pulse cannot depend on its
old value. Solve d*j == target-old modulo 2^k exactly for all held-input
ticks j. Output includes every chronological projected post-state, not merely
a count or the first event. No enumeration of the wide state space.
"""
from .verified_bit_trace_projection import derive
from .verified_bit_trace_composed import complement
from .verified_bit_trace_stream import lower_affine_stream
from .verified_bit_constant_word import prove
from .verified_bit_hybrid_compiled import Shard
from .verified_rtl_source_bdd import Manager
from .verified_region import Unsupported

def prove_wide(p,pulse,fields,allow_sat=False):
    if fields is None:raise ValueError('explicit projected payload required')
    _,pr=derive(p,pulse,fields)
    names=['.'.join(x) for x in p.cert['state_leaves']]
    pos=names.index(pulse);sp=tuple(pr['source_state_positions'])
    # Complete the independent source partition for arithmetic evaluation.
    # Event payload remains the originally requested dependency cone; do not
    # expose extra high word bits merely because the final word needs them.
    groups=list(p.orbits)
    if p.alu:groups.extend(tuple(range(v['state_offset'],v['state_offset']+v['width'])) for v in p.alu.vectors)
    calc=set(sp)
    for g in groups:
        if calc.intersection(g):calc.update(g)
    calc=tuple(sorted(calc))
    support=p.manager.support(tuple(p.roots[j] for j in calc))
    if any(j<p.cert['state_width'] and j not in calc for j in support):raise Unsupported('wide pulse calculation partition is not closed')
    word=tuple(j for j in calc if j!=pos);ip=tuple(sorted(j-p.cert['state_width'] for j in support if j>=p.cert['state_width']))
    if not ip:ip=(0,)
    if not 1<=len(word)<=63 or len(ip)>8:raise Unsupported('wide pulse word/input proof budget')
    proof=prove(p,Shard(word,ip,'bdd-orbit'))
    if proof is None and allow_sat and len(word)<=32:
        from .verified_bit_saturating_word import prove as sat_prove
        proof=sat_prove(p,Shard(word,ip,'bdd-orbit'))
    if proof is None:raise Unsupported('wide pulse requires a closed constant modular/reset word or proved <=32-bit saturating word')
    source=p.manager;m=Manager(source.order);memo={0:0,1:1}
    def copy(r):
        if r not in memo:
            v,l,h=source.nodes[r];memo[r]=m.mk(v,copy(l),copy(h))
        return memo[r]
    root=copy(p.roots[pos]);sw=p.cert['state_width'];cases=[]
    for key,(op,arg) in enumerate(zip(proof['operations'],proof['arguments'])):
        fixed={sw+j:bool(key>>i&1) for i,j in enumerate(ip)}
        r=m.cofactor(root,fixed,{})
        mode='never';bits=0;target=0
        if r==1:mode='always'
        elif r!=0:
            # A conjunction of fixed bits has one nonfalse branch per
            # decision. Canonical BDD proves exact equality to that cube;
            # any other Boolean form is rejected, not approximated.
            assignments={}
            while r>=2:
                v,l,h=m.nodes[r]
                if v not in word or v in assignments or (l!=0)==(h!=0):
                    raise Unsupported('wide pulse predicate is not a low-prefix equality')
                assignments[v]=int(l==0);r=h if l==0 else l
            if r!=1:raise Unsupported('wide pulse predicate terminal')
            bits=len(assignments)
            if set(assignments)!=set(word[:bits]):raise Unsupported('wide pulse equality must cover a contiguous low-word prefix')
            target=sum(assignments[j]<<i for i,j in enumerate(word[:bits]));mode='equal'
            # Independently reconstruct the conjunction in the same manager.
            want=1
            for j,val in assignments.items():
                x=m.variable(j);want=m.mul(want,x if val else m.xor(x,1))
            if want!=m.cofactor(root,fixed,{}):raise AssertionError('wide pulse cube proof')
        mask=(1<<bits)-1;shift=0;inverse=0;period=1
        if mode=='equal' and op in ('add','sat'):
            d=arg&mask
            shift=bits if not d else (d&-d).bit_length()-1
            period=1<<(bits-shift)
            if period>1:inverse=pow(d>>shift,-1,period)
        cases.append(dict(operation=op,argument=arg,predicate=mode,equality_bits=bits,target=target,
                          low_mask=mask,divisor_shift=shift,period=period,inverse=inverse))
    return pr,word,pos,ip,proof,cases

def packed(expr,positions):
    return '('+'|'.join(f'((({expr}>>{j})&UINT64_C(1))<<{i})' for i,j in enumerate(positions))+')'

def scattered(expr,positions):
    return '('+'|'.join(f'((({expr}>>{i})&UINT64_C(1))<<{j})' for i,j in enumerate(positions))+')'

def render(p,pulse,fields,optimized=True):
    pr,word,pos,ip,wordproof,cases=prove_wide(p,pulse,fields,allow_sat=optimized)
    calc=tuple(sorted((*word,pos)));fast=complement(p,calc)
    if fast is None:raise Unsupported('wide pulse requires closed proved algebra complement')
    decl,initial,_,finish,proofs=fast;extra,update,dense,affine=lower_affine_stream(proofs)
    decl+=extra;sw,iw=p.cert['state_width'],p.cert['input_width'];sp=pr['source_state_positions']
    local_p=sp.index(pos);event_word='('+'|'.join(f'(((q>>{word.index(j)})&UINT64_C(1))<<{i})' for i,j in enumerate(sp) if j!=pos)+')';bits=next(w for w in (8,16,32,64) if iw<=w)
    modes={'never':0,'always':1,'equal':2};ops={'add':0,'set':1,'sat':2}
    table=',\n'.join('{'+','.join(map(str,(ops[c['operation']],modes[c['predicate']],c['divisor_shift'])))+','+
                      ','.join(f'UINT64_C({c[k]})' for k in ('argument','low_mask','target','period','inverse'))+'}' for c in cases)
    vals={'@DECL@':decl,'@INIT@':initial,'@UPDATE@':update,'@DENSE@':dense,'@FINISH@':finish,
          '@SM@':str((1<<sw)-1)+'ULL','@IM@':str((1<<iw)-1)+'ULL','@WM@':str((1<<len(word))-1)+'ULL',
          '@TABLE@':table,'@WORD@':packed('state',word),'@KEY@':packed('u',ip),
          '@PULSE_OLD@':f'((state>>{pos})&1)','@EVENT@':(event_word if len(sp)>1 else 'UINT64_C(0)')+f'|((uint64_t)pulse<<{local_p})',
          '@SCATTER@':scattered('q',word)+f'|((uint64_t)pulse<<{pos})',
          '@CONE_MASK@':str(sum(1<<j for j in calc))+'ULL','@SAMPLE_BITS@':str(bits)}
    code=CODE
    if optimized:
        code,vals=optimized_code(vals,cases,word,ip,sp,pos)
    for k,v in vals.items():code=code.replace(k,v)
    header=HEADER.replace('@SAMPLE_BITS@',str(bits))
    plan=dict(mode='pulse-cone-wide-congruence-stream-v2' if optimized else 'pulse-cone-wide-congruence-stream-v1',trace=dict(mode='wide-modular-pulse-congruence-v2' if optimized else 'wide-modular-pulse-congruence-v1',pulse=pulse,projection=pr,
                word_state_positions=list(word),calculation_state_positions=list(calc),calculation_input_positions=list(ip),pulse_state_position=pos,source_word_proof=wordproof,input_cases=cases,
                scope='all source cofactors; exact canonical low-prefix equality; divide by gcd with power-of-two modulus, inverse of odd coefficient'),
              blocks=None,complement_proofs=proofs,affine_lowering=affine,source_width=sw,source_input_width=iw,source_sample_bits=bits,
              max_ticks=100000000,max_source_runs=100000000,event_payload_bits=len(sp),scope='full final state and every chronological projected post-state, no heap, scratch discarded on error')
    if optimized:plan['trace']['saturating_intermediate_bound']='sat only width<=32; abs(delta)*ticks+word <2^59; clamp progression then constant plateau'
    return {'wide.c':code,'glyph_wide_trace_stream.h':header},plan

def bitperm(expr,mapping):
    """Combine adjacent source/destination positions into masks and shifts."""
    if not mapping:return 'UINT64_C(0)'
    groups=[]
    for a,b in mapping:
        if groups and a==groups[-1][0]+groups[-1][2] and b==groups[-1][1]+groups[-1][2]:
            x,y,n=groups[-1];groups[-1]=(x,y,n+1)
        else:groups.append((a,b,1))
    return '('+'|'.join(f'((({expr}>>{a})&UINT64_C({(1<<n)-1}))<<{b})' for a,b,n in groups)+')'

def optimized_code(vals,cases,word,ip,sp,pos):
    mask=(1<<len(word))-1;ops={'add':0,'set':1,'sat':2};modes={'never':0,'always':1,'equal':2}
    table=',\n'.join('{'+','.join(map(str,(ops[c['operation']],modes[c['predicate']],c['divisor_shift'])))+','+
                     ','.join(f'UINT64_C({c[k] if k!="argument" else c[k]&mask})' for k in ('argument','low_mask','target','period','inverse'))+','+
                     (f'-INT64_C({-c["argument"]})' if c['operation']=='sat' and c['argument']<0 else f'INT64_C({c["argument"]})' if c['operation']=='sat' else 'INT64_C(0)')+'}' for c in cases)
    sat=any(c['operation']=='sat' for c in cases)
    arr=lambda name,typ,data: f'static const {typ} {name}[]={{'+','.join(data)+'};'
    decl=vals['@DECL@']+'\n'+arr('W_SET','uint8_t',[str(int(c['operation']=='set')) for c in cases])
    decl+='\n'+arr('W_MODE','uint8_t',[str(modes[c['predicate']]) for c in cases])
    eq={(c['low_mask'],c['target']) for c in cases if c['predicate']=='equal'}
    if not eq:dense_pulse='pulse=W_MODE[key]==1;'
    elif len(eq)==1:
        low,target=next(iter(eq));dense_pulse=f'unsigned mode=W_MODE[key];pulse=(mode==1)|((mode==2)&((q&UINT64_C({low}))==UINT64_C({target})));'
    else:
        decl+='\n'+arr('W_LOW','uint64_t',[f'UINT64_C({c["low_mask"]})' for c in cases])
        decl+='\n'+arr('W_TARGET','uint64_t',[f'UINT64_C({c["target"]})' for c in cases])
        dense_pulse='unsigned mode=W_MODE[key];pulse=(mode==1)|((mode==2)&((q&W_LOW[key])==W_TARGET[key]));'
    if sat:
        assert all(c['operation'] in ('sat','set') for c in cases)
        decl+='\n'+arr('W_A','int64_t',[f'-INT64_C({-c["argument"]})' if c['argument']<0 else f'INT64_C({c["argument"]})' for c in cases])
        dense_word=f'int64_t z=(int64_t)(q&-(uint64_t)(1-W_SET[key]))+W_A[key];q=z<0?0:z>INT64_C({mask})?W_MASK:(uint64_t)z;'
    else:
        decl+='\n'+arr('W_A','uint64_t',[f'UINT64_C({c["argument"]})' for c in cases])
        dense_word='q=((q&-(uint64_t)(1-W_SET[key]))+W_A[key])&W_MASK;'
    vals={**vals,'@DECL@':decl,'@TABLE@':table,'@WORD@':bitperm('state',[(j,i) for i,j in enumerate(word)]),
          '@KEY@':bitperm('u',[(j,i) for i,j in enumerate(ip)]),'@EVENT@':bitperm('q',[(word.index(j),i) for i,j in enumerate(sp) if j!=pos])+f'|((uint64_t)pulse<<{sp.index(pos)})',
          '@SCATTER@':bitperm('q',[(i,j) for i,j in enumerate(word)])+f'|((uint64_t)pulse<<{pos})',
          '@DENSE_PULSE@':dense_pulse,'@DENSE_WORD@':dense_word,'@SAT@':str(int(sat))}
    code=CODE.replace('uint64_t a,mask,target,period,inverse;} word_case;','uint64_t a,mask,target,period,inverse;int64_t delta;} word_case;')
    start=code.index('static inline int wide_span(');end=code.index('static size_t source_run_end',start)
    code=code[:start]+V2_SPAN+code[end:]
    code=code.replace('word_case c=CASES[@KEY@];pulse=pulse_match(c,q);q=(c.set?c.a:q+c.a)&W_MASK;','unsigned key=(unsigned)@KEY@;@DENSE_PULSE@@DENSE_WORD@')
    return code,vals

HEADER=r'''#ifndef GLYPH_WIDE_TRACE_STREAM_H
#define GLYPH_WIDE_TRACE_STREAM_H
#include <stdint.h>
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef uint@SAMPLE_BITS@_t glyph_wide_sample;
typedef struct {uint32_t ticks;uint64_t input;} glyph_wide_run;
typedef struct {uint32_t tick;uint64_t state;} glyph_wide_event;
#define GLYPH_WIDE_SAMPLE_BITS @SAMPLE_BITS@
#define GLYPH_WIDE_MAX_TICKS 100000000u
/* Scratch events carry the source dependency cone packed in its declared
 * leaf order, with complete full_final separate. Inputs immutable, all
 * buffers disjoint. Return 0 commits outputs. On error event scratch may
 * have partial entries; full_final and written are unchanged. */
int glyph_wide_trace_runs(uint64_t state,const glyph_wide_run *runs,size_t n,
 glyph_wide_event *scratch,size_t cap,uint64_t *full_final,size_t *written);
int glyph_wide_trace_samples(uint64_t state,const glyph_wide_sample *samples,size_t n,
 glyph_wide_event *scratch,size_t cap,uint64_t *full_final,size_t *written);
#ifdef __cplusplus
}
#endif
#endif
'''
CODE=r'''#include "glyph_wide_trace_stream.h"
#define SS_MASK @SM@
#define SI_MASK @IM@
#define W_MASK @WM@
#define CONE_MASK @CONE_MASK@
@DECL@
typedef struct {uint8_t set,mode,shift;uint64_t a,mask,target,period,inverse;} word_case;
static const word_case CASES[]={@TABLE@};
static inline unsigned pulse_match(word_case c,uint64_t q){return c.mode==1||(c.mode==2&&(q&c.mask)==c.target);}
static inline uint64_t event_state(uint64_t q,unsigned pulse){return @EVENT@;}
static inline int append(glyph_wide_event *o,size_t cap,size_t *got,uint32_t t,uint64_t q){
 if(*got==cap)return 2;o[(*got)++]=(glyph_wide_event){t,event_state(q,1)};return 0;
}
static inline int wide_span(uint64_t *q_out,unsigned *p_out,word_case c,uint32_t len,uint32_t tick,
 glyph_wide_event *o,size_t cap,size_t *got){
 uint64_t q=*q_out;unsigned last=0;
 if(len==1){
  last=pulse_match(c,q);q=(c.set?c.a:q+c.a)&W_MASK;
  if(last){int rc=append(o,cap,got,tick,q);if(rc)return rc;}
 }else if(c.set){
  unsigned first=pulse_match(c,q);last=pulse_match(c,c.a);
  if(first){int rc=append(o,cap,got,tick,c.a);if(rc)return rc;}
  if(last)for(uint32_t i=1;i<len;i++){int rc=append(o,cap,got,tick+i,c.a);if(rc)return rc;}
  q=c.a;
 }else{
  uint64_t start=q;
  if(c.mode==1){
   for(uint32_t j=0;j<len;j++){int rc=append(o,cap,got,tick+j,(start+(uint64_t)(j+1)*c.a)&W_MASK);if(rc)return rc;}
  }else if(c.mode==2){
   uint64_t diff=(c.target-start)&c.mask;
   uint64_t divmask=(UINT64_C(1)<<c.shift)-1;
   if(!(diff&divmask)){
    uint64_t first=((diff>>c.shift)*c.inverse)&(c.period-1);
    for(uint64_t j=first;j<len;j+=c.period){int rc=append(o,cap,got,tick+(uint32_t)j,(start+(j+1)*c.a)&W_MASK);if(rc)return rc;}
   }
  }
  last=pulse_match(c,(start+(uint64_t)(len-1)*c.a)&W_MASK);
  q=(start+(uint64_t)len*c.a)&W_MASK;
 }
 *q_out=q;*p_out=last;return 0;
}
static size_t source_run_end(const glyph_wide_sample *samples,size_t n,size_t i,glyph_wide_sample u){
 ++i;
#if (defined(__GNUC__) || defined(__clang__)) && GLYPH_WIDE_SAMPLE_BITS < 64
 const size_t lanes=64/GLYPH_WIDE_SAMPLE_BITS;
 uint64_t pat=(UINT64_MAX/((UINT64_C(1)<<GLYPH_WIDE_SAMPLE_BITS)-1))*(uint64_t)u;
 while(n-i>=lanes){uint64_t v;__builtin_memcpy(&v,samples+i,8);if(v!=pat)break;i+=lanes;}
#endif
 while(i<n&&samples[i]==u)++i;return i;
}
int glyph_wide_trace_runs(uint64_t state,const glyph_wide_run *runs,size_t n,
 glyph_wide_event *scratch,size_t cap,uint64_t *full_final,size_t *written){
 if(!full_final||!written||(state&~SS_MASK)||n>GLYPH_WIDE_MAX_TICKS||(!runs&&n)||(!scratch&&cap))return 1;
 uint64_t q=@WORD@;unsigned pulse=@PULSE_OLD@;uint32_t tick=0;size_t got=0;
 @INIT@
 for(size_t i=0;i<n;i++){
  uint32_t len=runs[i].ticks;uint64_t u=runs[i].input;
  if(!len||len>GLYPH_WIDE_MAX_TICKS-tick||(u&~SI_MASK))return 1;
  @UPDATE@
  int rc=wide_span(&q,&pulse,CASES[@KEY@],len,tick,scratch,cap,&got);if(rc)return rc;tick+=len;
 }
 uint64_t final=(state&~CONE_MASK)|(@SCATTER@);
 @FINISH@
 *full_final=final;*written=got;return 0;
}
int glyph_wide_trace_samples(uint64_t state,const glyph_wide_sample *samples,size_t n,
 glyph_wide_event *scratch,size_t cap,uint64_t *full_final,size_t *written){
 if(!full_final||!written||(state&~SS_MASK)||n>GLYPH_WIDE_MAX_TICKS||(!samples&&n)||(!scratch&&cap))return 1;
 uint64_t q=@WORD@;unsigned pulse=@PULSE_OLD@;size_t got=0,i=0;
 @INIT@
 while(i<n){
  size_t m=n-i<64?n-i:64,changes=0;
  for(size_t j=1;j<m;j++)changes+=samples[i+j]!=samples[i+j-1];
  if(m<=16||changes*8>=m){
   size_t end=n-i<1024?n:i+1024;
   for(;i<end;i++){
    const uint32_t len=1;uint64_t u=samples[i];if(u&~SI_MASK)return 1;
    @DENSE@
    word_case c=CASES[@KEY@];pulse=pulse_match(c,q);q=(c.set?c.a:q+c.a)&W_MASK;
    if(pulse){int rc=append(scratch,cap,&got,(uint32_t)i,q);if(rc)return rc;}
   }
  }else{
   uint64_t u=samples[i];if(u&~SI_MASK)return 1;
   size_t end=source_run_end(samples,n,i,(glyph_wide_sample)u);uint32_t len=(uint32_t)(end-i);
   @UPDATE@
   int rc=wide_span(&q,&pulse,CASES[@KEY@],len,(uint32_t)i,scratch,cap,&got);if(rc)return rc;i=end;
  }
 }
 uint64_t final=(state&~CONE_MASK)|(@SCATTER@);
 @FINISH@
 *full_final=final;*written=got;return 0;
}
'''

V2_SPAN=r'''#define HAS_SAT @SAT@
static inline uint64_t advance(word_case c,uint64_t q,uint64_t n){
 if(!n)return q;
 if(c.set==1)return c.a;
#if HAS_SAT
 if(c.set==2){int64_t v=(int64_t)q+(int64_t)n*c.delta;return v<0?0:v>(int64_t)W_MASK?W_MASK:(uint64_t)v;}
#endif
 return (q+n*c.a)&W_MASK;
}
static inline int wide_span(uint64_t *q_out,unsigned *p_out,word_case c,uint32_t len,uint32_t tick,
 glyph_wide_event *o,size_t cap,size_t *got){
 uint64_t q=*q_out;unsigned last=0;
 if(len==1){
  last=pulse_match(c,q);q=advance(c,q,1);
  if(last){int rc=append(o,cap,got,tick,q);if(rc)return rc;}
 }else if(c.set==1){
  unsigned first=pulse_match(c,q);last=pulse_match(c,c.a);
  if(first){int rc=append(o,cap,got,tick,c.a);if(rc)return rc;}
  if(last)for(uint32_t i=1;i<len;i++){int rc=append(o,cap,got,tick+i,c.a);if(rc)return rc;}
  q=c.a;
 }else{
  uint64_t start=q;uint64_t linear=len;
#if HAS_SAT
  if(c.set==2){
   uint64_t dist=c.delta<0?q:W_MASK-q;
   uint64_t d=c.delta<0?(uint64_t)(-c.delta):(uint64_t)c.delta;
   uint64_t until=d?(dist+d-1)/d:0;linear=until<len?until:len;
  }
#endif
  if(c.mode==1){
   for(uint64_t j=0;j<linear;j++){int rc=append(o,cap,got,tick+(uint32_t)j,advance(c,start,j+1));if(rc)return rc;}
  }else if(c.mode==2){
   uint64_t diff=(c.target-start)&c.mask;
   uint64_t divmask=(UINT64_C(1)<<c.shift)-1;
   if(!(diff&divmask)){
    uint64_t first=((diff>>c.shift)*c.inverse)&(c.period-1);
    for(uint64_t j=first;j<linear;j+=c.period){int rc=append(o,cap,got,tick+(uint32_t)j,advance(c,start,j+1));if(rc)return rc;}
   }
  }
#if HAS_SAT
  if(linear<len){
   uint64_t plateau=advance(c,start,linear);
   if(pulse_match(c,plateau))for(uint64_t j=linear;j<len;j++){int rc=append(o,cap,got,tick+(uint32_t)j,plateau);if(rc)return rc;}
  }
#endif
  last=pulse_match(c,advance(c,start,len-1));q=advance(c,start,len);
 }
 *q_out=q;*p_out=last;return 0;
}
'''
