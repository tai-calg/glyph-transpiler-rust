"""Source-certified standalone native mixed-block executable and independent audit.
The executable processes independent scenarios in the packed decimal protocol:
state observed_mask word_count [kind ticks initial_input count data...]...
No Python runtime is needed after a successful build.
"""
import argparse,hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path
from .assembly_frontend import parse_compilation_model
from .verified_bit_portfolio import prepare,verify
from .verified_bit_block_native import _event,_period,DISPATCH
from .verified_cli_json import strict_json
from .compiler import GlyphError
from .verified_bit_compile_cli import compiler_id,OPTIMIZATIONS,SCOPE

FORMAT_LEGACY='glyph.compiled-bit-blocks.v1'
FORMAT_API='glyph.compiled-bit-blocks.v2'
FORMAT_BOUNDED='glyph.compiled-bit-blocks.v3'
FORMAT='glyph.compiled-bit-blocks.v4'
KINDS=('events','periodic')
MAX_WORDS=4096*4+200000*2+65536
MAX_WORK=2000000
def sha(x):return hashlib.sha256(x).hexdigest()

def caps(strategy,plan,sw):
    if strategy in ('legacy-modular','translation'):return (),()
    if strategy=='finite-table':return (1<<sw,),()
    finite=tuple(1<<len(x['state_bits']) for x in plan.get('shards',[]) if x['kind']=='finite-table')
    wide=tuple(max(8,2*min(32768,1<<len(x['state_bits']))) for x in plan.get('shards',[]) if x['kind']=='bdd-orbit')
    return finite,wide

MAIN=r'''
#include <stdio.h>
#include <stdlib.h>
#include <inttypes.h>
#include <ctype.h>
#define WORD_LIMIT @WORDS@
#define WORK_LIMIT @WORK@
static int number(U*out){
 int c;do{c=getchar();if(c==EOF)return 0;}while(isspace((unsigned char)c));
 U x=0;unsigned len=0;do{if(c<'0'||c>'9'||++len>20||x>(UINT64_MAX-(unsigned)(c-'0'))/10)return -1;
 x=x*10+(unsigned)(c-'0');c=getchar();}while(c!=EOF&&!isspace((unsigned char)c));*out=x;return 1;
}
static U min_u(U a,U b){return a<b?a:b;}
static const U EC[] = {@EC@};
static const U PC[] = {@PC@};
static const U WC[] = {@WC@};
static int add_work(U*work,U n){if(n>WORK_LIMIT-*work)return 0;*work+=n;return 1;}
static int preflight(const U*a,size_t size){
 size_t pos=0,nb=0,ne=0,np=0;U total=0,work=0;
 while(pos<size){
  if(size-pos<4||++nb>4096)return 0;U kind=a[pos++],n=a[pos++],u=a[pos++],k=a[pos++];
  if(!n||n>100000000-total||(u&~IM))return 0;total+=n;
  if(kind==0){
   if(k>100000||k>(size-pos)/2||k>200000-ne)return 0;ne+=(size_t)k;
   U last=0;for(U i=0;i<=k;i++){U t=i==k?n:a[pos+2*i];
    if(i<k&&(t<=last||t>=n||a[pos+2*i+1]&~IM))return 0;
    U span=t-last;for(unsigned j=0;j<@NEC@;j++)if(!add_work(&work,min_u(span,EC[j])))return 0;
    last=t;
   }pos+=(size_t)k*2;
  }else if(kind==1){
   if(u||!k||k>4096||k>size-pos||k>65536-np)return 0;np+=(size_t)k;
   for(U i=0;i<k;i++)if(a[pos+i]&~IM)return 0;pos+=(size_t)k;
   U q=n/k,tail=n%k;
   for(unsigned j=0;j<@NPC@;j++)if(!add_work(&work,min_u(q,PC[j])*k+tail))return 0;
   for(unsigned j=0;j<@NWC@;j++)if(!add_work(&work,min_u(q,WC[j])*k+tail))return 0;
  }else return 0;
 }
 return 1;
}
int main(void){
 U s,mask,nwords,final,out[3*SW];int r;
 while((r=number(&s))==1){
  if(number(&mask)!=1||number(&nwords)!=1||nwords>WORD_LIMIT||(s&~SM)||(mask&~SM))return 2;
  U*data=nwords?malloc((size_t)nwords*sizeof(U)):NULL;if(nwords&&!data)return 3;
  for(U i=0;i<nwords;i++)if(number(data+i)!=1){free(data);return 2;}
  if(!preflight(data,(size_t)nwords)){free(data);fprintf(stderr,"block input/work budget rejected\n");return 2;}
  int rc=glyph_compiled_blocks(s,mask,data,(size_t)nwords,&final,out);free(data);
  if(rc){fprintf(stderr,"native block kernel rejected status=%d\n",rc);return 2;}
  printf("%" PRIu64,final);for(unsigned j=0;j<SW;j++)if(mask>>j&1){
   printf(" %" PRIu64,out[3*j]);
   for(unsigned k=1;k<=2;k++)if(out[3*j+k]==MISSING)printf(" -1");else printf(" %" PRIu64,out[3*j+k]);}
  putchar('\n');fflush(stdout);
 }
 return r<0?2:0;
}
'''

def render_bundle(p,*,checked_api=True,bounded_period=None,portable_arithmetic=False):
    sw,iw=p.cert['state_width'],p.cert['input_width']
    if not 1<=sw<=64 or not 1<=iw<=64:raise ValueError('compiled block width')
    if portable_arithmetic and bounded_period is None:raise ValueError('portable arithmetic requires bounded period')
    es,ep,ec=_event(p);ps,pp,pc=_period(p)
    if bounded_period is not None:
        if not checked_api or type(bounded_period) is not int or not 1<=bounded_period<=4096:raise ValueError('invalid bounded period cap')
        if ps=='finite-table':
            # Select the same independently certified finite shard relation,
            # using the common no-heap observer rather than the old whole-table emitter.
            from .verified_bit_hybrid_compiled import compile_plan,render_hybrid
            a=compile_plan(p);pp=a[2];pc=render_hybrid(p,a);ps='partitioned-hybrid'
        from .verified_bit_bounded_native import transform
        ec=transform(ec,'events',bounded_period);pc=transform(pc,'periodic',bounded_period)
    if portable_arithmetic:
        from .verified_bit_portable_native import transform as portable
        ec=portable(ec,ep);pc=portable(pc,pp)
    pc='#define glyph_compiled_bits glyph_period_internal_bits\n#define glyph_alu_stats glyph_period_internal_alu_stats\n#define glyph_alu_stats_batch glyph_period_internal_alu_stats_batch\n'+pc
    fe,we=caps(es,ep,sw);fp,wp=caps(ps,pp,sw)
    # The standalone stream's scenarios are independent. Bound the aggregate
    # finite work across all blocks of each scenario exactly as Python's
    # conservative calculation; no unknown execution beyond the horizon.
    ecap=tuple(max(8,x) for x in fe)+we
    if bounded_period is not None:
        from .verified_bit_bounded_native import cost_cap
        ecap=tuple(cost_cap(x['kind'],len(x['state_bits'])) for x in ep.get('shards',[]) if x['kind'] in ('finite-table','bdd-orbit'))
        fp=tuple(cost_cap(x['kind'],len(x['state_bits'])) for x in pp.get('shards',[]) if x['kind']=='finite-table')
        wp=tuple(cost_cap(x['kind'],len(x['state_bits'])) for x in pp.get('shards',[]) if x['kind']=='bdd-orbit')

    values={'SW':str(sw),'SM':str((1<<sw)-1)+'ULL','IM':str((1<<iw)-1)+'ULL','WORDS':str(MAX_WORDS),'WORK':str(MAX_WORK),
            'EC':','.join(map(str,ecap)) or '0','PC':','.join(map(str,fp)) or '0','WC':','.join(map(str,wp)) or '0',
            'NEC':str(len(ecap)),'NPC':str(len(fp)),'NWC':str(len(wp))}
    d=DISPATCH+MAIN
    if checked_api:
        # Keep the checked C ABI separate from the optional process wrapper.
        # Existing v1 artifact bytes remain exactly reproducible.
        d=d.replace('#include <stdio.h>\n#include <stdlib.h>\n#include <inttypes.h>\n#include <ctype.h>', '#ifdef GLYPH_BLOCK_MAIN\n#include <stdio.h>\n#include <stdlib.h>\n#include <inttypes.h>\n#include <ctype.h>\n#endif')
        d=d.replace('static int number(U*out){','#ifdef GLYPH_BLOCK_MAIN\nstatic int number(U*out){',1).replace('static U min_u(U a,U b){','#endif\nstatic U min_u(U a,U b){',1)
        checked=r'''int glyph_compiled_blocks_checked(U state,U observed,const U*words,size_t size,U*final,U*out,size_t out_words){
 if(out_words<3*SW||!final||!out||(size&&!words)||size>WORD_LIMIT||(state&~SM)||(observed&~SM))return 1;
 if(!preflight(words,size))return 2;
 return glyph_compiled_blocks(state,observed,words,size,final,out);
}
#ifdef GLYPH_BLOCK_MAIN
'''
        d=d.replace('int main(void){',checked+'int main(void){',1)
        d=d.replace('  if(!preflight(data,(size_t)nwords)){free(data);fprintf(stderr,"block input/work budget rejected\\n");return 2;}\n','')
        d=d.replace('int rc=glyph_compiled_blocks(s,mask,data,(size_t)nwords,&final,out);','int rc=glyph_compiled_blocks_checked(s,mask,data,(size_t)nwords,&final,out,3*SW);')
        d+='\n#endif\n'
    for k,v in values.items():d=d.replace('@'+k+'@',v)
    sources={'events.c':ec,'periodic.c':pc,'dispatch.c':d}
    plan={'events':ep,'periodic':pp,'protocol':'packed-decimal-blocks-v1','max_words':MAX_WORDS,'max_finite_work_per_scenario':MAX_WORK}
    if checked_api:
        sources['glyph_blocks.h']=f'''#ifndef GLYPH_BLOCKS_H
#define GLYPH_BLOCKS_H
#include <stdint.h>
#include <stddef.h>
#define GLYPH_BLOCK_STATE_BITS {sw}
#define GLYPH_BLOCK_INPUT_BITS {iw}
#define GLYPH_BLOCK_OUTPUT_WORDS {3*sw}
#define GLYPH_BLOCK_MAX_WORDS {MAX_WORDS}
#define GLYPH_BLOCK_MISSING UINT64_MAX
#ifdef __cplusplus
extern "C" {{
#endif
/* State/input bits follow source leaf layout. Each block is kind,ticks,
 * initial_input (0 for periodic),count,data. Events: relative tick/input
 * pairs; periodic: input phases. out must hold GLYPH_BLOCK_OUTPUT_WORDS
 * uint64_t values (count, first_true, first_false per original state bit).
 * out_words is checked before any output is written. Only observed bits
 * are meaningful. Time zero is included. UINT64_MAX
 * denotes absent first observation. Return 0 only on an exact valid result;
 * discard outputs on any nonzero return. No state is retained between calls.
 */
int glyph_compiled_blocks_checked(uint64_t state,uint64_t observed,
    const uint64_t *words,size_t size,uint64_t *final,uint64_t *out,size_t out_words);
#ifdef __cplusplus
}}
#endif
#endif
'''
        plan.update(c_api='glyph_compiled_blocks_checked.v1',output_words=3*sw,optional_main_macro='GLYPH_BLOCK_MAIN')
    if bounded_period is not None:
        # Runtime and header stipulate the same cap, and commit output only
        # on successful complete execution. CLI parsing may allocate input;
        # direct linked C API never allocates.
        sources['dispatch.c']=sources['dispatch.c'].replace('k>4096||',f'k>{bounded_period}||').replace(
            'return glyph_compiled_blocks(state,observed,words,size,final,out);',
            'U f=0,o[3*SW];int rc=glyph_compiled_blocks(state,observed,words,size,&f,o);if(rc)return rc;for(unsigned j=0;j<3*SW;j++)out[j]=o[j];*final=f;return 0;')
        sources['glyph_blocks.h']=sources['glyph_blocks.h'].replace('#define GLYPH_BLOCK_MISSING',f'#define GLYPH_BLOCK_MAX_PERIOD {bounded_period}\n#define GLYPH_BLOCK_MISSING')
        plan.update(memory_profile='brent-no-heap-v1',max_period=bounded_period,transactional_output=True,orbit_observation='doubling-full-state-repeat-then-bounded-replay')
    if portable_arithmetic:
        from .verified_bit_portable_native import widths
        plan.update(arithmetic_profile='word32-int64-v1',arithmetic_shard_widths={'events':widths(ep),'periodic':widths(pp)},
                    arithmetic_proof='n<=100000000, each arithmetic word<=32, normalized floor sum and signed clamp bounds <2^64/<2^63 respectively')
        sources['glyph_blocks.h']=sources['glyph_blocks.h'].replace('#define GLYPH_BLOCK_MISSING','#define GLYPH_BLOCK_PORTABLE_ARITHMETIC 1\n#define GLYPH_BLOCK_MISSING')
        # The dispatch source has one nonzero bit scan.
        d=sources['dispatch.c'].replace('__builtin_ctzll(', 'glyph_ctz64(')
        scan=sources['events.c'].split('static unsigned glyph_ctz64(U x){',1)
        if len(scan)==2:
            helper='static unsigned glyph_ctz64(U x){'+scan[1].split('\n}',1)[0]+'\n}'
        else:
            helper='static unsigned glyph_ctz64(U x){unsigned j=0;while(!(x&1)){x>>=1;j++;}return j;}'
        sources['dispatch.c']=d.replace('typedef uint64_t U;','typedef uint64_t U;\n'+helper,1)
    return sources,plan

def build(cc,root,sources,opt):
    for name,code in sources.items():(root/name).write_text(code)
    flags=['-std=c11',OPTIMIZATIONS[opt],'-DEVENT','-DPERIOD']+(['-DGLYPH_BLOCK_MAIN'] if 'glyph_blocks.h' in sources else [])
    subprocess.run([cc,*flags,*(str(root/name) for name in sources if name.endswith('.c')),'-o',str(root/'engine')],check=True,capture_output=True,timeout=120)
    return flags

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('source',type=Path);a.add_argument('--function',required=True);a.add_argument('--output',type=Path,required=True);a.add_argument('--verify',action='store_true');a.add_argument('--optimization',choices=tuple(OPTIMIZATIONS));a.add_argument('--cc',default='cc');a.add_argument('--bounded-period',type=int,help='no heap in linked C API; max period length');a.add_argument('--portable-arithmetic',action='store_true',help='no 128-bit integers; proved arithmetic words <=32 bits; requires bounded period');a=a.parse_args(argv)
    try:
        if a.source.stat().st_size>4*1024**2:raise ValueError('source size')
        model=parse_compilation_model(a.source.read_text(),str(a.source))
        if a.verify:
            c=strict_json((a.output/'certificate.json').read_text())
            if type(c) is not dict or set(c)!={'format','source_certificate','partition_certificate','native_plan','source_hashes','executable_sha256','compiler_id','compiler_flags','proof_scope'} or c['format'] not in (FORMAT_LEGACY,FORMAT_API,FORMAT_BOUNDED,FORMAT) or c['source_certificate']['function']!=a.function or c['proof_scope']!=SCOPE:raise ValueError('block certificate shape')
            p=verify(model,c['source_certificate'],c['partition_certificate'])
            bounded=c['native_plan'].get('max_period') if c['format'] in (FORMAT_BOUNDED,FORMAT) else None
            if c['format'] in (FORMAT_BOUNDED,FORMAT) and bounded is None:raise ValueError('bounded profile missing period cap')
            if a.bounded_period is not None and a.bounded_period!=bounded:raise ValueError('bounded profile cap mismatch')
            if a.portable_arithmetic and c['format']!=FORMAT:raise ValueError('portable profile mismatch')
            sources,plan=render_bundle(p,checked_api=c['format']!=FORMAT_LEGACY,bounded_period=bounded,portable_arithmetic=c['format']==FORMAT)
            canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'))
            if canonical(plan)!=canonical(c['native_plan']) or {k:sha(v.encode()) for k,v in sources.items()}!=c['source_hashes']:raise ValueError('block native plan mismatch')
            for name,code in sources.items():
                if (a.output/name).read_text()!=code:raise ValueError('block generated source mismatch')
            opts=[k for k,v in OPTIMIZATIONS.items() if c['compiler_flags']==['-std=c11',v,'-DEVENT','-DPERIOD']+(['-DGLYPH_BLOCK_MAIN'] if c['format']!=FORMAT_LEGACY else [])]
            if len(opts)!=1 or a.optimization and a.optimization!=opts[0] or c['compiler_id']!=compiler_id(a.cc) or sha((a.output/'engine').read_bytes())!=c['executable_sha256']:raise ValueError('block artifact mismatch')
            with tempfile.TemporaryDirectory(prefix='glyph-block-audit-') as d:
                d=Path(d);build(a.cc,d,sources,opts[0])
                if sha((d/'engine').read_bytes())!=c['executable_sha256']:raise ValueError('independent block rebuild mismatch')
            print('Source partition, generated C bundle and independently rebuilt binary matched (not machine-code proof)');return 0
        if a.output.exists():raise ValueError('new output directory required')
        p=prepare(model,a.function);sources,plan=render_bundle(p,bounded_period=a.bounded_period,portable_arithmetic=a.portable_arithmetic)
        with tempfile.TemporaryDirectory(prefix='glyph-block-build-',dir=a.output.parent) as d:
            d=Path(d);flags=build(a.cc,d,sources,a.optimization or 'speed')
            c={'format':FORMAT if a.portable_arithmetic else FORMAT_BOUNDED if a.bounded_period is not None else FORMAT_API,'source_certificate':p.cert,'partition_certificate':p.partition_certificate(),'native_plan':plan,'source_hashes':{k:sha(v.encode()) for k,v in sources.items()},'executable_sha256':sha((d/'engine').read_bytes()),'compiler_flags':flags,'compiler_id':compiler_id(a.cc),'proof_scope':SCOPE}
            (d/'certificate.json').write_text(json.dumps(c,indent=2)+'\n');a.output.mkdir(exist_ok=False)
            for name in (*sources,'engine','certificate.json'):os.link(d/name,a.output/name)
        print('Compiled standalone block engine:',a.output/'engine');return 0
    except (ValueError,OSError,GlyphError,subprocess.SubprocessError,KeyError,TypeError) as e:print('error:',e,file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
