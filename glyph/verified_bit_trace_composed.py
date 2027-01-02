"""Joint trace+complete final-state source compiler; independently verified bundle."""
from .verified_bit_trace import render as trace_render
from .verified_bit_block_compile_cli import render_bundle
from .verified_region import Unsupported

def render(p,pulse,fields,period=16,force_full=False):
    if fields is None:raise ValueError('explicit projected payload required')
    trace,tc=trace_render(p,pulse,project_fields=fields)
    sw,iw=p.cert['state_width'],p.cert['input_width']
    if not (1<=sw<=64 and 1<=iw<=64):raise Unsupported('composed source width')
    fast=None if force_full else complement(p,tc['projection']['source_state_positions'])
    if fast is not None:
        declarations,initial,updates,finish,proofs=fast
        source=FAST.replace('@DECL@',declarations).replace('@INIT@',initial).replace('@UPDATE@',updates).replace('@FINISH@',finish).replace('@SM@',str((1<<sw)-1)+'ULL').replace('@IM@',str((1<<iw)-1)+'ULL')
        header=HEADER.replace('#include "glyph_blocks.h"','#define GLYPH_COMPOSED_FINAL_ONLY 1').replace('For n>0, words must hold 4+2*(n-1) and projected must hold n elements.','For this proved final-only profile, words is unused; projected must hold n elements.')
        return {**trace,'compose.c':source,'glyph_trace_composed.h':header},dict(mode='pulse-cone-final-only-composition-v2',trace=tc,blocks=None,complement_proofs=proofs,source_width=sw,source_input_width=iw,max_source_runs=100001,max_ticks=100000000,scope='same source: closed pulse cone and disjoint closed exact final-only arithmetic complement; scratch discarded on error')
    blocks,bc=render_bundle(p,bounded_period=period,portable_arithmetic=True)
    source=CODE.replace('@SM@',str((1<<sw)-1)+'ULL').replace('@IM@',str((1<<iw)-1)+'ULL')
    return {**trace,**blocks,'compose.c':source,'glyph_trace_composed.h':HEADER},dict(mode='pulse-cone-full-state-composition-v1',trace=tc,blocks=bc,source_width=sw,source_input_width=iw,
            max_source_runs=100001,max_ticks=100000000,scope='projected event payload plus full final state, same complete source; scratch discarded on any error')

HEADER=r'''#ifndef GLYPH_TRACE_COMPOSED_H
#define GLYPH_TRACE_COMPOSED_H
#include "glyph_trace.h"
#include "glyph_blocks.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef struct {uint32_t ticks;uint64_t input;} glyph_source_run;
#define GLYPH_COMPOSED_MAX_RUNS 100001u
/* For n>0, words must hold 4+2*(n-1) and projected must hold n elements.
 * All buffers must be disjoint. No heap. Event scratch and workspaces may
 * change on error; full_final and written remain unchanged. Only a 0 return
 * authorizes use of event scratch. Events hold the explicit projected state,
 * NOT the whole source state; full_final is the entire source state. */
int glyph_trace_composed(uint64_t state,const glyph_source_run *runs,size_t n,
 uint64_t *words,size_t words_cap,glyph_trace_run *projected,size_t projected_cap,
 glyph_trace_event *scratch,size_t cap,uint64_t *full_final,size_t *written);
#ifdef __cplusplus
}
#endif
#endif
'''
CODE=r'''#include "glyph_trace_composed.h"
#define SOURCE_SM @SM@
#define SOURCE_IM @IM@
#if GLYPH_TRACE_SOURCE_STATE_BITS != GLYPH_BLOCK_STATE_BITS || GLYPH_TRACE_SOURCE_INPUT_BITS != GLYPH_BLOCK_INPUT_BITS
#error incompatible source layouts
#endif
int glyph_trace_composed(uint64_t state,const glyph_source_run *runs,size_t n,
 uint64_t *words,size_t words_cap,glyph_trace_run *projected,size_t projected_cap,
 glyph_trace_event *scratch,size_t cap,uint64_t *full_final,size_t *written){
 if(!full_final||!written||(state&~SOURCE_SM)||n>GLYPH_COMPOSED_MAX_RUNS||(!scratch&&cap))return 1;
 if(n&&(!runs||!words||!projected||words_cap<4+2*(n-1)||projected_cap<n))return 1;
 uint32_t ticks=0;size_t ne=0,np=0;uint64_t prior=0,first=0;
 for(size_t i=0;i<n;i++){
  uint32_t len=runs[i].ticks;uint64_t u=runs[i].input;if(!len||len>100000000u-ticks||(u&~SOURCE_IM))return 1;
  if(!i)first=prior=u;
  else if(u!=prior){words[4+2*ne]=ticks;words[5+2*ne++]=u;prior=u;}
  uint8_t p=glyph_trace_project_source_input(u);
  if(np&&projected[np-1].input==p)projected[np-1].ticks+=len;
  else projected[np++]=(glyph_trace_run){len,p};
  ticks+=len;
 }
 size_t nw=0;if(n){words[0]=0;words[1]=ticks;words[2]=first;words[3]=ne;nw=4+2*ne;}
 uint64_t final,stats[GLYPH_BLOCK_OUTPUT_WORDS];uint32_t projected_final;size_t count;
 int rc=glyph_compiled_blocks_checked(state,0,words,nw,&final,stats,GLYPH_BLOCK_OUTPUT_WORDS);
 if(rc)return 10+rc;
 rc=glyph_trace_runs_scratch(glyph_trace_project_source_state(state),projected,np,scratch,cap,&projected_final,&count);
 if(rc)return 30+rc;
 if(glyph_trace_project_source_state(final)!=projected_final)return 99;
 *full_final=final;*written=count;return 0;
}
'''

def complement(p,cone,allow_finite=False):
    """Proof-gated final-state optimization. Every bit must be covered by
    the closed trace cone or a disjoint closed, canonically proved constant
    modular word. No observer on complementary bits is requested."""
    from .verified_bit_hybrid_compiled import Shard,_support
    from .verified_bit_constant_word import prove
    groups=list(p.orbits)
    vectors={tuple(range(v['state_offset'],v['state_offset']+v['width'])):v for v in p.alu.vectors} if p.alu else {}
    groups.extend(vectors)
    cone=set(cone);covered=set(cone);proofs=[];declarations=[];initial=[];updates=[];finish=[];finite_bytes=0
    for group in groups:
        g=set(group)
        if g<=cone:continue
        if g&covered:return None
        try:ip=_support(p,group)
        except Unsupported:return None
        proof=prove(p,Shard(group,ip,'bdd-orbit'));kind='constant'
        vector=vectors.get(group)
        if proof is None and vector is not None:
            from .verified_bit_compiled import OPS
            if any(x not in OPS for x in vector['operations']):return None
            admitted=set(range(vector['input_offset'],vector['input_offset']+vector['width']))|set(vector['controls'])
            if not set(ip)<=admitted:return None
            proof=dict(kind='modular-vector',vector=vector,proof='source canonical modular vector operations; repeated identical operand closed form')
            kind='vector'
        if proof is None and len(group)<=32:
            from .verified_bit_saturating_word import prove as sat_prove
            proof=sat_prove(p,Shard(group,ip,'bdd-orbit'))
            if proof is not None:kind='saturating';proof={**proof,'kind':'saturating-word','intermediate_bound':'abs(delta)*ticks+word <= (2^32-1)*100000001 <2^59'}
        if proof is None and allow_finite:
            from .verified_bit_trace_finite_final import emit,MAX_FINITE_BYTES
            try:proof,finite_decl=emit(p,group,ip,len(proofs))
            except Unsupported:return None
            finite_bytes+=proof['table_bytes']
            if finite_bytes>MAX_FINITE_BYTES:return None
            kind='finite'
        if proof is None:return None
        i=len(proofs);proofs.append(dict(state_bits=list(group),input_bits=list(ip),**proof));covered|=g
        mask=(1<<len(group))-1;source_mask=sum(1<<j for j in group)
        # Original leaf positions may be sparse; contiguous packing is direct.
        def project(expr,positions):
            if not positions:return '0'
            if list(positions)==list(range(positions[0],positions[0]+len(positions))):
                return f'(({expr}>>{positions[0]})&UINT64_C({(1<<len(positions))-1}))'
            return '('+'|'.join(f'((({expr}>>{j})&1)<<{k})' for k,j in enumerate(positions))+')'
        if kind=='constant':
            declaration=f'static const uint8_t O{i}[]={{'+','.join('1' if x=='set' else '0' for x in proof['operations'])+'};'
            declaration+=f'static const uint64_t A{i}[]={{'+','.join(f'UINT64_C({x})' for x in proof['arguments'])+'};'
            update=f'unsigned key{i}=(unsigned){project("u",ip)};x{i}=(O{i}[key{i}]?A{i}[key{i}]:x{i}+(uint64_t)len*A{i}[key{i}])&UINT64_C({mask});'
        elif kind=='vector':
            declaration=f'static const uint8_t O{i}[]={{'+','.join(str(OPS[x]) for x in vector['operations'])+'};'
            arg=project('u',tuple(range(vector['input_offset'],vector['input_offset']+vector['width'])))
            key=project('u',tuple(vector['controls']))
            update=f'uint64_t a{i}={arg};switch(O{i}[(unsigned){key}]){{case 0:break;case 1:x{i}+=len*a{i};break;case 2:x{i}-=len*a{i};break;case 3:if(len&1)x{i}^=a{i};break;case 4:x{i}&=a{i};break;case 5:x{i}|=a{i};break;case 6:x{i}=a{i};break;case 7:x{i}=0;break;}}x{i}&=UINT64_C({mask});'
        elif kind=='finite':
            declaration=finite_decl
            update=f'x{i}=F{i}_skip((unsigned)x{i},(unsigned){project("u",ip)},len);'
        else:
            declaration=f'static const uint8_t O{i}[]={{'+','.join('1' if x=='set' else '0' for x in proof['operations'])+'};'
            declaration+=f'static const int64_t A{i}[]={{'+','.join((f'-INT64_C({-x})' if x<0 else f'INT64_C({x})') for x in proof['arguments'])+'};'
            update=f'unsigned key{i}=(unsigned){project("u",ip)};int64_t v{i}=O{i}[key{i}]?A{i}[key{i}]:(int64_t)x{i}+(int64_t)len*A{i}[key{i}];x{i}=v{i}<0?0:v{i}>INT64_C({mask})?UINT64_C({mask}):(uint64_t)v{i};'
        declarations.append(declaration);initial.append(f'uint64_t x{i}={project("state",group)};')
        updates.append(update)
        scatter=(f'(x{i}<<{group[0]})' if list(group)==list(range(group[0],group[0]+len(group))) else '('+'|'.join(f'(((x{i}>>{k})&1)<<{j})' for k,j in enumerate(group))+')')
        finish.append(f'final=(final&~UINT64_C({source_mask}))|{scatter};')
    if covered!=set(range(p.cert['state_width'])):return None
    return tuple('\n'.join(v) for v in (declarations,initial,updates,finish))+(proofs,)

FAST=r'''#include "glyph_trace_composed.h"
#define SOURCE_SM @SM@
#define SOURCE_IM @IM@
@DECL@
int glyph_trace_composed(uint64_t state,const glyph_source_run *runs,size_t n,
 uint64_t *words,size_t words_cap,glyph_trace_run *projected,size_t projected_cap,
 glyph_trace_event *scratch,size_t cap,uint64_t *full_final,size_t *written){
 (void)words;(void)words_cap;
 if(!full_final||!written||(state&~SOURCE_SM)||n>GLYPH_COMPOSED_MAX_RUNS||(!scratch&&cap))return 1;
 if(n&&(!runs||!projected||projected_cap<n))return 1;
 uint32_t ticks=0;size_t np=0;
 @INIT@
 for(size_t i=0;i<n;i++){
  uint32_t len=runs[i].ticks;uint64_t u=runs[i].input;if(!len||len>100000000u-ticks||(u&~SOURCE_IM))return 1;
  @UPDATE@
  uint8_t p=glyph_trace_project_source_input(u);
  if(np&&projected[np-1].input==p)projected[np-1].ticks+=len;
  else projected[np++]=(glyph_trace_run){len,p};
  ticks+=len;
 }
 uint32_t pf;size_t count;int rc=glyph_trace_runs_scratch(glyph_trace_project_source_state(state),projected,np,scratch,cap,&pf,&count);
 if(rc)return 30+rc;
 uint64_t final=glyph_trace_scatter_source_state(pf,state);
 @FINISH@
 *full_final=final;*written=count;return 0;
}
'''
