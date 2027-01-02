"""Fused, scratch-only chronological trace and final state replay.
Uses the same proved pulse cone and independent final-only arithmetic
complement as composed replay. Raw samples are never packed or copied.
Both dense loops and held-input skips preserve the same transition.
"""
from .verified_bit_trace_composed import complement
from .verified_bit_trace import render as trace_render
from .verified_region import Unsupported

def render(p,pulse,fields,optimized=True,allow_finite=False,wide_abi=False):
    if fields is None:raise ValueError('explicit projected payload required')
    trace,tc=trace_render(p,pulse,project_fields=fields)
    sw,iw=p.cert['state_width'],p.cert['input_width']
    if not (1<=sw<=64 and 1<=iw<=64):raise Unsupported('stream source width')
    fast=complement(p,tc['projection']['source_state_positions'],allow_finite=allow_finite)
    if fast is None:raise Unsupported('raw streaming requires proved disjoint closed algebra complement; ordinary composed full-state profile remains available')
    decl,initial,updates,finish,proofs=fast
    dense_updates=updates
    affine=None
    if optimized:
        extra,updates,dense_updates,affine=lower_affine_stream(proofs)
        decl+=extra
    sample_bits=next(w for w in (8,16,32,64) if iw<=w)
    vals={'@DECL@':decl,'@INIT@':initial,'@UPDATE@':updates,'@FINISH@':finish,
          '@SOURCE_SM@':str((1<<sw)-1)+'ULL','@SOURCE_IM@':str((1<<iw)-1)+'ULL','@SAMPLE_BITS@':str(sample_bits),
          '@PULSE@':str(tc['pulse_bit']),'@DENSE_UPDATE@':dense_updates}
    source=CODE if optimized else CODE.replace('@DENSE_UPDATE@','@UPDATE@')
    for k,v in vals.items():source=source.replace(k,v)
    header=HEADER.replace('@SAMPLE_BITS@',str(sample_bits))
    # Single translation unit: reuse already-proved transition tables and
    # helpers. No FFI calls per sample or run; no separate projected buffer.
    if wide_abi:
        # Generate directly into the common wide scratch ABI, not a cast,
        # temporary narrow buffer, or in-place expansion. Historical narrow
        # exports in the underlying trace translation unit remain untouched.
        from .verified_bit_trace_wide import HEADER as WIDE_HEADER
        names={'glyph_trace_stream.h':'glyph_wide_trace_stream.h',
               'glyph_trace_stream_samples':'glyph_wide_trace_samples',
               'glyph_trace_stream_runs':'glyph_wide_trace_runs',
               'glyph_source_sample':'glyph_wide_sample','glyph_source_run':'glyph_wide_run',
               'glyph_trace_event':'glyph_wide_event','GLYPH_SOURCE_SAMPLE_BITS':'GLYPH_WIDE_SAMPLE_BITS',
               'GLYPH_STREAM_MAX_TICKS':'GLYPH_WIDE_MAX_TICKS'}
        for old,new in names.items():source=source.replace(old,new)
        trace['glyph_wide_trace_stream.h']=WIDE_HEADER.replace('@SAMPLE_BITS@',str(sample_bits))
    else:trace['glyph_trace_stream.h']=header
    trace['trace.c']+=source
    plan=dict(mode='pulse-cone-native-stream-v3' if allow_finite else 'pulse-cone-native-stream-v2' if optimized else 'pulse-cone-native-stream-v1',trace=tc,blocks=None,complement_proofs=proofs,
                      source_width=sw,source_input_width=iw,source_sample_bits=sample_bits,
                      max_ticks=100000000,max_source_runs=100000000,dense_sample_window=64,dense_chunk=1024,
                      scope='same source: closed pulse cone plus closed proved algebra complement, full timestamped projected trace and complete final state; scratch discarded on error')
    if optimized:plan['affine_lowering']=affine
    if wide_abi:plan['event_abi']='uint32-tick/uint64-payload-v1'
    return trace,plan

def lower_affine_stream(proofs):
    """Use mask+delta for held input operations whose one-step action is
    affine modulo 2^width. For x'=r*x+d*a, r in {0,1}, D in {-1,0,1},
    repetition is x'=x+n*d*a when retained, otherwise d*a. One-step clamp
    uses signed64 only for <=32-bit saturating constants. All arithmetic
    follows the already-certified source proof. Nonaffine ops keep switch.
    """
    extra=[];generic=[];dense=[];lowered=[]
    from .verified_bit_compiled import OPS
    def project(expr,positions):
        if not positions:return '0'
        if list(positions)==list(range(positions[0],positions[0]+len(positions))):
            return f'(({expr}>>{positions[0]})&UINT64_C({(1<<len(positions))-1}))'
        return '('+'|'.join(f'((({expr}>>{j})&1)<<{k})' for k,j in enumerate(positions))+')'
    for i,proof in enumerate(proofs):
        g=proof['state_bits'];ip=proof['input_bits'];mask=(1<<len(g))-1
        kind=proof.get('kind','constant')
        if kind=='finite-final':
            key=project('u',ip)
            generic.append(f'x{i}=F{i}_skip((unsigned)x{i},(unsigned){key},len);')
            dense.append(f'x{i}=F{i}_J[((unsigned){key}<<{len(g)})|(unsigned)x{i}];')
            lowered.append(dict(shard=i,mode='finite-local-terminal-orbit'))
            continue
        if kind=='modular-vector':
            v=proof['vector'];ops=v['operations'];key=project('u',tuple(v['controls']))
            arg=project('u',tuple(range(v['input_offset'],v['input_offset']+v['width'])))
            if set(ops)<={'hold','add','sub','input','zero'}:
                # Affine independent constant operand; reset controls do not
                # multiply the operand by the span length.
                retain=[int(op not in ('input','zero')) for op in ops]
                coef=[{'hold':0,'add':1,'sub':-1,'input':1,'zero':0}[op] for op in ops]
                extra.append(f'static const uint8_t R{i}[]={{'+','.join(map(str,retain))+'};')
                extra.append(f'static const int8_t D{i}[]={{'+','.join(map(str,coef))+'};')
                pre=f'unsigned key{i}=(unsigned){key};uint64_t a{i}={arg};uint64_t keep{i}=R{i}[key{i}];uint64_t delta{i}=a{i}*(uint64_t)(int64_t)D{i}[key{i}];'
                if all(retain):
                    generic.append(pre+f'x{i}=(x{i}+len*delta{i})&UINT64_C({mask});')
                    dense.append(pre+f'x{i}=(x{i}+delta{i})&UINT64_C({mask});')
                else:
                    generic.append(pre+f'x{i}=((x{i}&-keep{i})+(1+keep{i}*(len-1))*delta{i})&UINT64_C({mask});')
                    dense.append(pre+f'x{i}=((x{i}&-keep{i})+delta{i})&UINT64_C({mask});')
                lowered.append(dict(shard=i,mode='affine-modular-vector',retain=retain,coefficient=coef))
                continue
            switch=f'uint64_t a{i}={arg};switch(O{i}[(unsigned){key}]){{case 0:break;case 1:x{i}+=len*a{i};break;case 2:x{i}-=len*a{i};break;case 3:if(len&1)x{i}^=a{i};break;case 4:x{i}&=a{i};break;case 5:x{i}|=a{i};break;case 6:x{i}=a{i};break;case 7:x{i}=0;break;}}x{i}&=UINT64_C({mask});'
            generic.append(switch);dense.append(switch);lowered.append(dict(shard=i,mode='nonaffine-switch'))
            continue
        pre=f'unsigned key{i}=(unsigned){project("u",ip)};'
        if kind=='constant':
            generic.append(pre+f'x{i}=(O{i}[key{i}]?A{i}[key{i}]:x{i}+(uint64_t)len*A{i}[key{i}])&UINT64_C({mask});')
            dense.append(pre+f'x{i}=((x{i}&-(uint64_t)(1-O{i}[key{i}]))+A{i}[key{i}])&UINT64_C({mask});')
            lowered.append(dict(shard=i,mode='dense-mask-constant'))
        else:
            clamp=f'x{i}=v{i}<0?0:v{i}>INT64_C({mask})?UINT64_C({mask}):(uint64_t)v{i};'
            generic.append(pre+f'int64_t v{i}=O{i}[key{i}]?A{i}[key{i}]:(int64_t)x{i}+(int64_t)len*A{i}[key{i}];'+clamp)
            dense.append(pre+f'int64_t v{i}=(int64_t)(x{i}&-(uint64_t)(1-O{i}[key{i}]))+A{i}[key{i}];'+clamp)
            lowered.append(dict(shard=i,mode='dense-mask-saturating'))
    return '\n'+'\n'.join(extra),'\n'.join(generic),'\n'.join(dense),lowered

HEADER=r'''#ifndef GLYPH_TRACE_STREAM_H
#define GLYPH_TRACE_STREAM_H
#include "glyph_trace.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef uint@SAMPLE_BITS@_t glyph_source_sample;
typedef struct {uint32_t ticks;uint64_t input;} glyph_source_run;
#define GLYPH_SOURCE_SAMPLE_BITS @SAMPLE_BITS@
#define GLYPH_STREAM_MAX_TICKS 100000000u
/* Immutable disjoint input and scratch. No heap, no projected buffer,
 * no byte packing. 0 commits final and written; otherwise BOTH remain
 * unchanged and event scratch may have partial contents, discard it.
 * Timestamps zero-based over the supplied samples. Payload is projected
 * source state only; final is the full original source state.
 * Raw sample type is the smallest native unsigned width that holds all
 * original input bits, with all unused high bits required to be zero. */
int glyph_trace_stream_samples(uint64_t state,const glyph_source_sample *samples,size_t n,
 glyph_trace_event *scratch,size_t cap,uint64_t *full_final,size_t *written);
int glyph_trace_stream_runs(uint64_t state,const glyph_source_run *runs,size_t n,
 glyph_trace_event *scratch,size_t cap,uint64_t *full_final,size_t *written);
#ifdef __cplusplus
}
#endif
#endif
'''

CODE=r'''
#include "glyph_trace_stream.h"
#define SS_MASK @SOURCE_SM@
#define SI_MASK @SOURCE_IM@
@DECL@
/* All paths use the same source-derived pulse table. Shortcut only the
 * proven held-input transitions; when n=1 the direct table is exact. */
static inline int composed_span(unsigned *p,unsigned u,uint32_t n,uint32_t tick,
 glyph_trace_event *out,size_t cap,size_t *got){
 unsigned s=*p;
 if(n==1){
  s=JUMP[(u<<SW)|s];
  if((s>>@PULSE@)&1){if(*got==cap)return 2;out[(*got)++]=(glyph_trace_event){tick,s};}
 }else{
  unsigned base=u<<SW;
#if SINGLE
  unsigned z=base+s,d=DIST[z];
  if(d&&d<=n){if(*got==cap)return 2;out[(*got)++]=(glyph_trace_event){tick+d-1,HIT[z]};}
  s=skip(s,u,n,0);
#else
  while(n){
   unsigned z=base+s,d=DIST[z];if(!d||d>n){s=skip(s,u,n,0);break;}
   if(*got==cap)return 2;
   s=HIT[z];tick+=d;n-=d;out[(*got)++]=(glyph_trace_event){tick-1,s};
  }
#endif
 }
 *p=s;return 0;
}
/* Unaligned-safe fixed-width word scanning, only complete in-bounds loads.
 * All native element values in an equal run are validated by validating u. */
static size_t source_run_end(const glyph_source_sample *samples,size_t n,size_t i,glyph_source_sample u){
 ++i;
#if (defined(__GNUC__) || defined(__clang__)) && GLYPH_SOURCE_SAMPLE_BITS < 64
 const size_t lanes=64/GLYPH_SOURCE_SAMPLE_BITS;
 uint64_t pat=(UINT64_MAX/((UINT64_C(1)<<GLYPH_SOURCE_SAMPLE_BITS)-1))*(uint64_t)u;
 while(n-i>=lanes){uint64_t v;__builtin_memcpy(&v,samples+i,8);if(v!=pat)break;i+=lanes;}
#endif
 while(i<n&&samples[i]==u)++i;
 return i;
}
int glyph_trace_stream_runs(uint64_t state,const glyph_source_run *runs,size_t n,
 glyph_trace_event *scratch,size_t cap,uint64_t *full_final,size_t *written){
 if(!full_final||!written||(state&~SS_MASK)||n>GLYPH_STREAM_MAX_TICKS||(!runs&&n)||(!scratch&&cap))return 1;
 unsigned ps=glyph_trace_project_source_state(state);uint32_t tick=0;size_t got=0;
 @INIT@
 for(size_t i=0;i<n;i++){
  uint32_t len=runs[i].ticks;uint64_t u=runs[i].input;
  if(!len||len>GLYPH_STREAM_MAX_TICKS-tick||(u&~SI_MASK))return 1;
  @UPDATE@
  unsigned pu=glyph_trace_project_source_input(u);
  int rc=composed_span(&ps,pu,len,tick,scratch,cap,&got);if(rc)return rc;tick+=len;
 }
 uint64_t final=glyph_trace_scatter_source_state(ps,state);
 @FINISH@
 *full_final=final;*written=got;return 0;
}
int glyph_trace_stream_samples(uint64_t state,const glyph_source_sample *samples,size_t n,
 glyph_trace_event *scratch,size_t cap,uint64_t *full_final,size_t *written){
 if(!full_final||!written||(state&~SS_MASK)||n>GLYPH_STREAM_MAX_TICKS||(!samples&&n)||(!scratch&&cap))return 1;
 unsigned ps=glyph_trace_project_source_state(state);size_t got=0,i=0;
 @INIT@
 while(i<n){
  /* Re-evaluate density after each short dense chunk; sparse long runs
   * continue directly to their actual end. The heuristic affects cost only. */
  size_t m=n-i<64?n-i:64,changes=0;
  for(size_t j=1;j<m;j++)changes+=samples[i+j]!=samples[i+j-1];
  if(m<=16||changes*8>=m){
   size_t end=n-i<1024?n:i+1024;
   for(;i<end;i++){
    const uint32_t len=1;uint64_t u=samples[i];if(u&~SI_MASK)return 1;
    @DENSE_UPDATE@
    unsigned pu=glyph_trace_project_source_input(u);ps=JUMP[(pu<<SW)|ps];
    if((ps>>@PULSE@)&1){if(got==cap)return 2;scratch[got++]=(glyph_trace_event){(uint32_t)i,ps};}
   }
  }else{
   uint64_t u=samples[i];if(u&~SI_MASK)return 1;
   size_t end=source_run_end(samples,n,i,(glyph_source_sample)u);
   uint32_t len=(uint32_t)(end-i);
   @UPDATE@
   unsigned pu=glyph_trace_project_source_input(u);
   int rc=composed_span(&ps,pu,len,(uint32_t)i,scratch,cap,&got);if(rc)return rc;i=end;
  }
 }
 uint64_t final=glyph_trace_scatter_source_state(ps,state);
 @FINISH@
 *full_final=final;*written=got;return 0;
}
'''
