"""Exact generic native Boolean pulse trace, optional bounded cycle shortcut.
No assumption of separability or algebra. Source BDD is the complete step
relation. For held input only, Brent's exact FULL-state repeat can accelerate
a cycle, with every event copied to its exact time; otherwise replay all ticks.
"""
from .verified_bit_trace_projection import derive
from .verified_bit_trace_wide import HEADER,bitperm
from .verified_bit_hybrid_compiled import Shard
from .verified_bit_wide_orbit import graph,digest,inline_declaration,MAX_INLINE_NODES,declarations
from .verified_region import Unsupported

def render(p,pulse,fields,optimized=False):
    if fields is None:raise ValueError('explicit projected payload required')
    _,pr=derive(p,pulse,fields);sw,iw=p.cert['state_width'],p.cert['input_width']
    if not 1<=sw<=64 or not 1<=iw<=64:raise Unsupported('direct stream widths')
    sh=Shard(tuple(range(sw)),tuple(range(iw)),'bdd-orbit');g=graph(p,sh)
    nodes,roots=g;inline=len(nodes)<=MAX_INLINE_NODES
    if inline:engine='typedef uint64_t U;\n'+inline_declaration(0,sh,g,sw)+'\n#define STEP WI0\n'
    else:
        engine='typedef uint64_t U;typedef struct{uint32_t var,lo,hi;} WideNode;\n'+'\n'.join(declarations(0,sh,g))+f'''
static U step_direct(U x,U u){{
 U y=0;
 for(unsigned j=0;j<{sw};j++){{uint32_t n=WR0[j];while(n>=2){{WideNode a=WN0[n-2];unsigned b=a.var<{sw}?(x>>a.var)&1:(u>>(a.var-{sw}))&1;n=b?a.hi:a.lo;}}y|=(U)n<<j;}}
 return y;
}}
#define STEP step_direct
'''
    lowering=None
    if optimized:
        from .verified_bit_trace_step import lower
        try:engine,lowering=lower(p,g,table_lowering=optimized==2)
        except Unsupported as e:lowering=dict(mode='original-bdd',reason=str(e))
    names=['.'.join(x) for x in p.cert['state_leaves']];pos=names.index(pulse)
    bits=next(w for w in (8,16,32,64) if iw<=w)
    code=CODE
    for k,v in {'@SM@':str((1<<sw)-1)+'ULL','@IM@':str((1<<iw)-1)+'ULL','@STEP@':engine,'@PULSE@':str(pos),
                '@PAYLOAD@':bitperm('s',[(j,i) for i,j in enumerate(pr['source_state_positions'])])}.items():code=code.replace(k,v)
    header=HEADER.replace('@SAMPLE_BITS@',str(bits))
    plan=dict(mode='pulse-cone-direct-bdd-stream-v3' if optimized==2 else 'pulse-cone-direct-bdd-stream-v2' if optimized else 'pulse-cone-direct-bdd-stream-v1',trace=dict(mode='direct-canonical-source-step-v3' if optimized==2 else 'direct-canonical-source-step-v2' if optimized else 'direct-canonical-source-step-v1',pulse=pulse,projection=pr,bdd_nodes=len(nodes),bdd_digest=digest(g),inline=inline),
        blocks=None,source_width=sw,source_input_width=iw,source_sample_bits=bits,max_ticks=100000000,max_source_runs=100000000,
        cycle_search_cap=32768,cycle_work_fraction='at most n/4 search plus at most 3*n/4 repeat localization; total source steps <=2*n',
        scope='complete source step semantics, full chronological projected post-state and full final; held-input cycle skip only on exact full-state equality, otherwise direct replay; no universal speed claim')
    if optimized:plan['step_lowering']=lowering
    return {'direct.c':code,'glyph_wide_trace_stream.h':header},plan

CODE=r'''#include "glyph_wide_trace_stream.h"
#define SS_MASK @SM@
#define SI_MASK @IM@
#define SEARCH_CAP 32768u
@STEP@
static inline int observe(uint64_t s,uint32_t tick,glyph_wide_event *out,size_t cap,size_t *got){
 if((s>>@PULSE@)&1){if(*got==cap)return 2;out[(*got)++]=(glyph_wide_event){tick,@PAYLOAD@};}return 0;
}
static inline int replay(uint64_t *state,uint64_t u,uint32_t n,uint32_t tick,glyph_wide_event *out,size_t cap,size_t *got){
 uint64_t s=*state;
 for(uint32_t k=0;k<n;k++){s=STEP(s,u);int rc=observe(s,tick+k,out,cap,got);if(rc)return rc;}
 *state=s;return 0;
}
static int direct_span(uint64_t *state,uint64_t u,uint32_t n,uint32_t tick,glyph_wide_event *out,size_t cap,size_t *got){
 if(n<1024)return replay(state,u,n,tick,out,cap,got);
 uint32_t limit=n/4;if(limit>SEARCH_CAP)limit=SEARCH_CAP;
 uint64_t initial=*state,tortoise=initial,hare=STEP(initial,u);
 uint32_t power=1,lam=1,used=1;
 while(tortoise!=hare&&used<limit){
  if(power==lam){tortoise=hare;power*=2;lam=0;}
  hare=STEP(hare,u);++used;++lam;
 }
 if(tortoise!=hare)return replay(state,u,n,tick,out,cap,got);
 /* Localize the exact first repeat; extra work is bounded. */
 tortoise=hare=initial;
 for(uint32_t i=0;i<lam;i++)hare=STEP(hare,u);
 uint32_t mu=0;
 while(tortoise!=hare&&mu<limit){tortoise=STEP(tortoise,u);hare=STEP(hare,u);++mu;}
 if(tortoise!=hare||mu+lam>n)return replay(state,u,n,tick,out,cap,got);
 uint64_t s=initial;int rc=replay(&s,u,mu,tick,out,cap,got);if(rc)return rc;
 uint64_t boundary=s;uint32_t cycles=(n-mu)/lam,tail=(n-mu)%lam;
 size_t base=*got;
 rc=replay(&s,u,lam,tick+mu,out,cap,got);if(rc)return rc;
 if(s!=boundary)return 99;
 size_t count=*got-base;
 if(count&&cycles>1){
  if((size_t)(cycles-1)>(cap-*got)/count)return 2;
  for(uint32_t c=1;c<cycles;c++){
   uint32_t shift=c*lam;
   for(size_t j=0;j<count;j++){
    glyph_wide_event e=out[base+j];e.tick+=shift;out[(*got)++]=e;
   }
  }
 }
 rc=replay(&s,u,tail,tick+mu+cycles*lam,out,cap,got);if(rc)return rc;
 *state=s;return 0;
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
 uint32_t tick=0;size_t got=0;
 for(size_t i=0;i<n;i++){
  uint32_t len=runs[i].ticks;uint64_t u=runs[i].input;
  if(!len||len>GLYPH_WIDE_MAX_TICKS-tick||(u&~SI_MASK))return 1;
  int rc=direct_span(&state,u,len,tick,scratch,cap,&got);if(rc)return rc;tick+=len;
 }
 *full_final=state;*written=got;return 0;
}
int glyph_wide_trace_samples(uint64_t state,const glyph_wide_sample *samples,size_t n,
 glyph_wide_event *scratch,size_t cap,uint64_t *full_final,size_t *written){
 if(!full_final||!written||(state&~SS_MASK)||n>GLYPH_WIDE_MAX_TICKS||(!samples&&n)||(!scratch&&cap))return 1;
 size_t got=0,i=0;
 while(i<n){
  size_t m=n-i<64?n-i:64,changes=0;
  for(size_t j=1;j<m;j++)changes+=samples[i+j]!=samples[i+j-1];
  if(m<=16||changes*8>=m){
   size_t end=n-i<1024?n:i+1024;
   for(;i<end;i++){
    uint64_t u=samples[i];if(u&~SI_MASK)return 1;
    state=STEP(state,u);int rc=observe(state,(uint32_t)i,scratch,cap,&got);if(rc)return rc;
   }
  }else{
   uint64_t u=samples[i];if(u&~SI_MASK)return 1;
   size_t end=source_run_end(samples,n,i,(glyph_wide_sample)u);uint32_t len=(uint32_t)(end-i);
   int rc=direct_span(&state,u,len,(uint32_t)i,scratch,cap,&got);if(rc)return rc;i=end;
  }
 }
 *full_final=state;*written=got;return 0;
}
'''
