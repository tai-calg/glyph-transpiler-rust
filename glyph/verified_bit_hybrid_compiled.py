"""Native periodic portfolio combining independently certified state shards.

Every finite shard is closed under its own old-state bits. Only its actual
canonical input support is projected into a complete local table. Distinct
arithmetic words use their recognized modular translation algorithms.
Finite tables never enumerate the global Cartesian state/input product.
"""
from dataclasses import dataclass
import hashlib,struct
from .verified_region import Unsupported
from .verified_bit_compiled import OPS
from .verified_alu_native import _CODE
MAX_LOCAL_BITS=16
MAX_TOTAL_TABLE_ROWS=262144
MAX_ORBIT_WORK=2_000_000
MAX_BOUNDARIES=32768
MAX_ALLOC_BYTES=8*1024*1024
TRANSLATIONS={'add','sub','hold'}

def _support(p,g):
    sw=p.cert['state_width'];support=p.manager.support(tuple(p.roots[j] for j in g))
    local=tuple(sorted(j-sw for j in support if j>=sw))
    if any(j<sw and j not in g for j in support) or any(j>=p.cert['input_width'] for j in local):
        raise Unsupported('native hybrid shard is not closed')
    return local

@dataclass(frozen=True)
class Shard:
    bits:tuple
    inputs:tuple
    kind:str
    vector:object=None
    def rows(self):return 1<<(len(self.bits)+len(self.inputs)) if self.kind=='finite-table' else 0

def layout(p,*,mode="periodic",wide_orbits=False):
    if mode not in ("periodic","events"):raise ValueError("hybrid layout mode")
    sw,iw=p.cert['state_width'],p.cert['input_width']
    if not 1<=sw<=64 or not 1<=iw<=64:raise Unsupported('native hybrid packed widths must be <=64')
    groups=[]
    for v in p.alu.vectors if p.alu else ():
        g=tuple(range(v['state_offset'],v['state_offset']+v['width']))
        inp=_support(p,g)
        ops=set(v['operations'])
        if mode=='events':kind='modular-segment'
        elif ops<=TRANSLATIONS:kind='translation'
        elif len(g)+len(inp)<=MAX_LOCAL_BITS:kind='finite-table'
        elif ops&TRANSLATIONS:kind='translation' # strict input-pattern admission at runtime
        elif wide_orbits:kind='bdd-orbit'
        else:raise Unsupported('native hybrid vector needs a bounded table or translation')
        if kind in ('translation','modular-segment'):
            admitted=set(range(v['input_offset'],v['input_offset']+v['width']))|set(v['controls'])
            if not set(inp)<=admitted:raise Unsupported('native translation input support mismatch')
        groups.append(Shard(g,inp,kind,v))
    for g in p.orbits:
        g=tuple(g);inp=_support(p,g)
        if len(g)+len(inp)>MAX_LOCAL_BITS:
            if not wide_orbits:raise Unsupported('native hybrid local finite table exceeds 16 combined support bits')
            groups.append(Shard(g,inp,'bdd-orbit'))
        else:groups.append(Shard(g,inp,'finite-table'))
    groups=tuple(sorted(groups,key=lambda x:x.bits))
    if sorted(j for sh in groups for j in sh.bits)!=list(range(sw)):
        raise Unsupported('native hybrid does not cover each state bit exactly once')
    if sum(s.rows() for s in groups)>MAX_TOTAL_TABLE_ROWS:raise Unsupported('native hybrid total table row budget')
    return groups

def _planes(p,sh):
    """Evaluate canonical BDD over every local assignment simultaneously.

    Each lane index is packed local state | local input << state width.
    The Boolean Shannon identity is applied to lane bitsets. No sampled
    transition table or global state enumeration.
    """
    sw=p.cert['state_width'];positions=sh.bits+tuple(sw+j for j in sh.inputs)
    n=sh.rows();full=(1<<n)-1;variables={}
    for i,j in enumerate(positions):
        block=1<<i;plane=((1<<block)-1)<<block;size=block*2
        while size<n:plane|=plane<<size;size*=2
        variables[j]=plane
    memo={0:0,1:full}
    def ev(r):
        if r not in memo:
            j,l,h=p.manager.nodes[r]
            if j not in variables:raise Unsupported('unproved variable in finite shard')
            x=variables[j];memo[r]=(x&ev(h))|((full^x)&ev(l))
        return memo[r]
    return tuple(ev(p.roots[j]).to_bytes((n+7)//8,'little') for j in sh.bits)

def table(p,sh):
    if sh.kind!='finite-table':raise ValueError('finite shard required')
    n=sh.rows();planes=_planes(p,sh);out=[0]*n
    for j,plane in enumerate(planes):
        for i in range(n):
            out[i]|=((plane[i>>3]>>(i&7))&1)<<j
    return tuple(out)

def compile_plan(p,*,mode="periodic",short_spans=False,wide_orbits=False,wide_inline=False,constant_words=False,saturating_words=False):
    if saturating_words and not constant_words:raise ValueError('saturating proof needs constant-word portfolio')
    if constant_words and not wide_orbits:raise ValueError('constant word needs wide eligibility')
    if wide_inline and not wide_orbits:raise ValueError('inline wide orbit needs wide eligibility')
    if short_spans and mode!="events":raise ValueError("short spans require event mode")
    groups=layout(p,mode=mode,wide_orbits=wide_orbits);tables={};desc=[];graphs={};constants={};saturating={}
    if constant_words:
        from .verified_bit_constant_word import prove
        converted=[]
        for i,sh in enumerate(groups):
            proof=prove(p,sh) if sh.kind=='bdd-orbit' else None
            if proof is not None:
                constants[i]=proof;sh=Shard(sh.bits,sh.inputs,'constant-modular')
            elif saturating_words and sh.kind=='bdd-orbit':
                from .verified_bit_saturating_word import prove as prove_sat
                proof=prove_sat(p,sh)
                if proof is not None:saturating[i]=proof;sh=Shard(sh.bits,sh.inputs,'saturating-word')
            converted.append(sh)
        groups=tuple(converted)
    for i,sh in enumerate(groups):
        d={'kind':sh.kind,'state_bits':sh.bits,'input_bits':sh.inputs}
        if sh.kind=='finite-table':
            data=table(p,sh);tables[i]=data
            d.update(rows=len(data),table_sha256=hashlib.sha256(struct.pack('<'+'H'*len(data),*data)).hexdigest())
        elif sh.kind=='constant-modular':d.update(constants[i])
        elif sh.kind=='saturating-word':d.update(saturating[i])
        elif sh.kind=='bdd-orbit':
            from .verified_bit_wide_orbit import graph,digest,MAX_BDD_NODES
            g=graph(p,sh);graphs[i]=g
            if sum(len(x[0]) for x in graphs.values())>MAX_BDD_NODES:raise Unsupported('wide orbit aggregate node budget')
            d.update(bdd_nodes=len(g[0]),bdd_sha256=digest(g))
            if wide_inline:
                from .verified_bit_wide_orbit import MAX_INLINE_NODES
                d.update(bdd_step_mode='inline-shannon' if len(g[0])<=MAX_INLINE_NODES else 'interpreter')
        else:d.update(vector=sh.vector,allowed_operations=tuple(sorted(set(sh.vector['operations'])&(TRANSLATIONS if mode=='periodic' else set(OPS)))))
        desc.append(d)
    cert={'mode':'glyph_native_partitioned_periodic_v1' if mode=='periodic' else 'glyph_native_partitioned_events_v1','shards':desc,'total_table_rows':sum(len(v) for v in tables.values()),
          'max_local_combined_bits':MAX_LOCAL_BITS,'max_total_table_rows':MAX_TOTAL_TABLE_ROWS,'max_orbit_work':MAX_ORBIT_WORK,
          'max_boundary_states':MAX_BOUNDARIES,'max_finite_allocation_bytes':MAX_ALLOC_BYTES,
          'proof_scope':'exact source BDD closure and complete local table or exact modular family; not machine-code proof'}
    if short_spans:cert.update(mode='glyph_native_partitioned_events_v2',modular_short_span_direct_limit=8)
    if graphs:
        cert.update(mode='glyph_native_partitioned_'+mode+'_wide_v1',wide_graphs={str(i):g for i,g in graphs.items()},wide_max_replay_factor=2,proof_scope='exact canonical source BDD closure and complete local table, modular family or reachable orbit; not machine-code proof')
    if graphs and wide_inline:
        from .verified_bit_wide_orbit import MAX_INLINE_NODES
        cert.update(mode='glyph_native_partitioned_'+mode+'_wide_v2',wide_inline_node_cap=MAX_INLINE_NODES)
    if constants:
        from .verified_bit_constant_word import MAX_CONTROLS
        cert.update(mode='glyph_native_partitioned_'+mode+'_constant_v1',constant_words=True,constant_control_cap=MAX_CONTROLS,proof_scope='exact canonical source BDD closure and complete table, modular family, all input cofactors of constant modular word or reachable orbit; not machine-code proof')
    if saturating:cert.update(mode='glyph_native_partitioned_'+mode+'_saturating_v1',saturating_words=True,saturating_control_cap=8,proof_scope='exact source BDD closure, modular/constant/saturating word proof or bounded reachable orbit; not machine-code proof')
    if mode=='events':cert['event_coalescing']='consecutive equal semantic local inputs and equivalent modular operation/operand'
    return groups,tables,cert

def _arr(x):return ','.join(map(str,x)) or '0'
def _lit(n):return f'UINT64_C({n})'

def render_hybrid(p,compiled_plan=None):
    groups,tables,cert=compile_plan(p) if compiled_plan is None else compiled_plan
    sw,iw=p.cert['state_width'],p.cert['input_width'];declarations=[];body=[]
    for i,sh in enumerate(groups):
        if sh.kind=='finite-table':
            declarations.append(f'static const uint8_t S{i}[]={{'+_arr(sh.bits)+'};')
            declarations.append(f'static const uint8_t I{i}[]={{'+_arr(sh.inputs)+'};')
            declarations.append(f'static const uint16_t T{i}[]={{'+_arr(tables[i])+'};')
            body.append(f' rc=finite_shard(&state,ticks,inputs,L,observed,out,S{i},{len(sh.bits)},I{i},{len(sh.inputs)},T{i},&work);if(rc)return rc;')
        elif sh.kind=='saturating-word':
            from .verified_bit_saturating_word import declarations as jd
            declarations.extend(jd(i,sh,cert['shards'][i]))
            body.append(f' sat_periodic(&state,ticks,inputs,L,observed,out,JS{i},{len(sh.bits)},JI{i},{len(sh.inputs)},JO{i},JA{i});')
        elif sh.kind=='constant-modular':
            from .verified_bit_constant_word import declarations as kd
            declarations.extend(kd(i,sh,cert['shards'][i]))
            body.append(f' constant_word_periodic(&state,ticks,inputs,L,observed,out,KS{i},{len(sh.bits)},KI{i},{len(sh.inputs)},KO{i},KA{i});')
        elif sh.kind=='bdd-orbit':
            from .verified_bit_wide_orbit import declarations as wd
            declarations.extend(wd(i,sh,cert['wide_graphs'][str(i)]))
            step=''
            if 'wide_inline_node_cap' in cert:
                from .verified_bit_wide_orbit import inline_declaration
                if cert['shards'][i]['bdd_step_mode']=='inline-shannon':
                    declarations.append(inline_declaration(i,sh,cert['wide_graphs'][str(i)],sw));step=f'WI{i},'
                else:step='NULL,'
            body.append(f' rc=wide_orbit(&state,ticks,inputs,L,0,observed,out,WN{i},WR{i},WS{i},{len(sh.bits)},{step}&work);if(rc)return rc;')
        else:
            v=sh.vector;lo=v['state_offset'];w=v['width'];off=v['input_offset']
            declarations.append(f'static const uint8_t C{i}[]={{'+_arr(v['controls'])+'};')
            declarations.append(f'static const uint8_t O{i}[]={{'+_arr(OPS[k] for k in v['operations'])+'};')
            body.append(f' rc=translation_shard(&state,ticks,inputs,L,observed,out,{lo},{w},{off},C{i},{len(v["controls"])},O{i});if(rc)return rc;')
    core=_CODE.split('int glyph_alu_stats(')[0]
    c=r'''
#include <stddef.h>
#include <stdlib.h>
#include <stdio.h>
#include <inttypes.h>
#include <ctype.h>
#include <string.h>
#define MISSING UINT64_MAX
#define SW @SW@
#define SM @SM@
#define IM @IM@
#define MAX_WORK @WORK@
#define MAX_BOUND @BOUND@
#define MAX_ALLOC @ALLOC@
@DECL@
static U mask_n(unsigned n){return n==64?UINT64_MAX:(UINT64_C(1)<<n)-1;}
static U project(U z,const uint8_t*pos,unsigned w){U x=0;for(unsigned i=0;i<w;i++)x|=((z>>pos[i])&1)<<i;return x;}
static U scatter(U z,U x,const uint8_t*pos,unsigned w){for(unsigned i=0;i<w;i++){U mask=UINT64_C(1)<<pos[i];z=(z&~mask)|(((x>>i)&1)<<pos[i]);}return z;}
static void mark(U*o,U t,U b){unsigned k=b?1:2;if(o[k]==MISSING||t<o[k])o[k]=t;}
static void observe(U*o,U t,U b){o[0]+=b;mark(o,t,b);}
static unsigned next_local(const uint16_t*table,unsigned s,unsigned u,unsigned sb){return table[(u<<sb)|s];}
static int finite_shard(U *state,U ticks,const U*inputs,unsigned L,U observed,U*out,
 const uint8_t*sp,unsigned sb,const uint8_t*ip,unsigned ib,const uint16_t*table,U*work){
 if(!ticks)return 0;
 unsigned s=(unsigned)project(*state,sp,sb),ns=1u<<sb;
 U obs=project(observed,sp,sb),q=ticks/L,tail=ticks%L,cap=q<ns?q:ns;
 if(cap>MAX_BOUND)cap=MAX_BOUND;
 uint16_t pat[4096];for(unsigned i=0;i<L;i++)pat[i]=(uint16_t)project(inputs[i],ip,ib);
 size_t bytes=(size_t)ns*sizeof(int32_t)+(size_t)(cap+1)*sizeof(uint16_t)+(size_t)(cap+1)*sb*sizeof(U);
 if(bytes>MAX_ALLOC)return 4;
 int32_t*seen=malloc(ns*sizeof(int32_t));uint16_t*boundary=malloc((cap+1)*sizeof(uint16_t));
 U*prefix=calloc((cap+1)*sb,sizeof(U));if(!seen||!boundary||!prefix){free(seen);free(boundary);free(prefix);return 4;}
 for(unsigned i=0;i<ns;i++)seen[i]=-1;
 boundary[0]=s;seen[s]=0;U stored=0,mu=0,period=0;int rc=0;
 for(U k=0;k<q;k++){
 if(stored>=cap||MAX_WORK-*work<L){rc=5;goto done;}
 U*row=prefix+(k+1)*sb;memcpy(row,prefix+k*sb,sb*sizeof(U));
 for(unsigned i=0;i<L;i++){s=next_local(table,s,pat[i],sb);U t=k*L+i+1,bits=obs;
 while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U b=s>>j&1;row[j]+=b;mark(out+3*sp[j],t,b);}}
 *work+=L;stored++;boundary[stored]=s;
 if(seen[s]>=0){mu=(U)seen[s];period=stored-mu;break;}seen[s]=(int32_t)stored;
 }
 U bits=obs;while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U total;
 if(q<=stored)total=prefix[q*sb+j];
 else{if(!period){rc=6;goto done;}U reps=(q-mu)/period,rem=(q-mu)%period;
 total=prefix[mu*sb+j]+reps*(prefix[stored*sb+j]-prefix[mu*sb+j])+prefix[(mu+rem)*sb+j]-prefix[mu*sb+j];}
 out[3*sp[j]]+=total;
 }
 s=q<=stored?boundary[q]:boundary[mu+(q-mu)%period];
 if(MAX_WORK-*work<tail){rc=5;goto done;}
 for(unsigned i=0;i<tail;i++){s=next_local(table,s,pat[i],sb);U b=obs,t=q*L+i+1;
 while(b){unsigned j=__builtin_ctzll(b);b&=b-1;observe(out+3*sp[j],t,s>>j&1);}}
 *work+=tail;*state=scatter(*state,s,sp,sb);
 done:free(seen);free(boundary);free(prefix);return rc;
}
static int translation_shard(U*state,U ticks,const U*inputs,unsigned L,U observed,U*out,
 unsigned lo,unsigned w,unsigned off,const uint8_t*ctrl,unsigned nc,const uint8_t*ops){
 if(!ticks)return 0;
 U m=mask_n(w),prefix[4096],D=0,x=(*state>>lo)&m,q=ticks/L,tail=ticks%L;
 unsigned active=q?L:(unsigned)tail;
 for(unsigned i=0;i<active;i++){
 U u=inputs[i],a=(u>>off)&m;unsigned op=ops[project(u,ctrl,nc)];
 if(op==1)D=(D+a)&m;else if(op==2)D=(D-a)&m;else if(op!=0)return 3;prefix[i]=D;
 }
 U local=(observed>>lo)&m;
 for(unsigned i=0;i<active;i++){U bits=local;
 while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U*o=out+3*(lo+j);
 if(q){U start=(x+prefix[i]-D)&m,c=count(q,start,D,j);o[0]+=c;
 if(c&&(o[1]==MISSING||o[1]>i+1)){U f=first(q,start,D,j,c,1);mark(o,(f-1)*L+i+1,1);}
 if(c<q&&(o[2]==MISSING||o[2]>i+1)){U f=first(q,start,D,j,c,0);mark(o,(f-1)*L+i+1,0);}}
 if(i<tail)observe(o,q*L+i+1,((x+q*D+prefix[i])&m)>>j&1);
 }}
 U end=(x+q*D+(tail?prefix[tail-1]:0))&m;*state=(*state&~(m<<lo))|(end<<lo);return 0;
}
int glyph_compiled_periodic(U state,U ticks,const U*inputs,unsigned L,U observed,U*final,U*out){
 if(!final||!out||!inputs||!L||L>4096||ticks>100000000||(state&~SM)||(observed&~SM))return 1;
 for(unsigned i=0;i<L;i++)if(inputs[i]&~IM)return 2;
 for(unsigned j=0;j<SW;j++){U b=state>>j&1;out[3*j]=b;out[3*j+1]=b?0:MISSING;out[3*j+2]=b?MISSING:0;}
 U work=0;int rc=0;
 @BODY@
 *final=state;return 0;
}
#ifdef GLYPH_EXEC_MAIN
static int number(U*out){int c;do{c=getchar();if(c==EOF)return 0;}while(isspace((unsigned char)c));U x=0;unsigned len=0;
 do{if(c<'0'||c>'9'||++len>20||x>(UINT64_MAX-(unsigned)(c-'0'))/10)return -1;x=x*10+(unsigned)(c-'0');c=getchar();}while(c!=EOF&&!isspace((unsigned char)c));*out=x;return 1;}
int main(void){U s,n,L,mask,final,o[SW*3],p[4096];int rc;
 while((rc=number(&s))==1){if(number(&n)!=1||number(&L)!=1||number(&mask)!=1||!L||L>4096)return 2;
 for(U i=0;i<L;i++)if(number(p+i)!=1)return 2;
 rc=glyph_compiled_periodic(s,n,p,(unsigned)L,mask,&final,o);if(rc){fprintf(stderr,"native periodic status=%d\n",rc);return 2;}
 printf("%" PRIu64,final);for(unsigned j=0;j<SW;j++)if(mask>>j&1){printf(" %" PRIu64,o[3*j]);for(unsigned k=1;k<=2;k++){if(o[3*j+k]==MISSING)printf(" -1");else printf(" %" PRIu64,o[3*j+k]);}}
 putchar('\n');fflush(stdout);}return rc<0?2:0;}
#endif
'''
    if cert.get('saturating_words'):
        from .verified_bit_saturating_word import C_TYPE,C_COMMON,C_PERIOD as CJ
        c=c.replace('@DECL@',C_TYPE+'\n@DECL@').replace('static unsigned next_local',C_COMMON+CJ+'\nstatic unsigned next_local',1)
    if cert.get('constant_words'):
        from .verified_bit_constant_word import C_PERIOD
        c=c.replace('static unsigned next_local',C_PERIOD+'\nstatic unsigned next_local',1)
    if 'wide_graphs' in cert:
        from .verified_bit_wide_orbit import C_WIDE
        from .verified_bit_wide_orbit import inline_c
        wc=inline_c() if 'wide_inline_node_cap' in cert else C_WIDE
        typedef,impl=wc.split('static U wide_eval',1)
        c=c.replace('@DECL@',typedef+'\n@DECL@').replace('static unsigned next_local', 'static U wide_eval'+impl+'\nstatic unsigned next_local',1)
    for k,v in {'SW':str(sw),'SM':_lit((1<<sw)-1),'IM':_lit((1<<iw)-1),'WORK':str(MAX_ORBIT_WORK),
                'BOUND':str(MAX_BOUNDARIES),'ALLOC':str(MAX_ALLOC_BYTES),'DECL':'\n'.join(declarations),'BODY':'\n'.join(body)}.items():
        c=c.replace('@'+k+'@',v)
    return core+c
