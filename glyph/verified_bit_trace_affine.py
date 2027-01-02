"""Exact event-free held-run acceleration via GF(2) affine cofactor proofs.

For each admitted input, every source next-state bit is proved affine in
state by equality of canonical BDD roots. An augmented constant bit gives
one homogeneous matrix A. P[k]=A^(2^k), and B[k] spans the post-step pulse
rows for that whole block. B[k+1]=span(B[k] U B[k]*P[k]). A block is
pulse-free iff every row in B[k] has zero parity against current state.
If any block cannot be skipped, replay the entire held run via the exact
original BDD engine. Never approximate pulse timing or drop observations.
"""
from .verified_region import Unsupported
from .verified_rtl_source_bdd import Manager
from .verified_bit_trace_direct import render as direct_render

LEVELS=27 # 2^26 <= 100M < 2^27
MAX_TABLE_BYTES=1024*1024

def row_mul(row,matrix):
    z=0
    while row:
        bit=row&-row;z^=matrix[bit.bit_length()-1];row^=bit
    return z

def basis(rows):
    pivots={}
    for x in rows:
        while x:
            j=x.bit_length()-1
            if j not in pivots:pivots[j]=x;break
            x^=pivots[j]
    return tuple(pivots[j] for j in sorted(pivots,reverse=True))

def powers(rows,pulse):
    p=tuple(rows);b=basis([p[pulse]]);result=[]
    for _ in range(LEVELS):
        result.append((p,b));b=basis((*b,*(row_mul(x,p) for x in b)));p=tuple(row_mul(x,p) for x in p)
    return result

def prove(p,pulse):
    sw,iw=p.cert['state_width'],p.cert['input_width']
    if not 1<=sw<=63 or not 1<=iw<=5:raise Unsupported('augmented affine cofactor width or input budget')
    names=['.'.join(x) for x in p.cert['state_leaves']];pos=names.index(pulse)
    source=p.manager;m=Manager(source.order);memo={0:0,1:1}
    def copy(r):
        if r not in memo:
            v,l,h=source.nodes[r];memo[r]=m.mk(v,copy(l),copy(h))
        return memo[r]
    roots=tuple(copy(r) for r in p.roots);variables=[m.variable(j) for j in range(sw)]
    mapping=[];unique=[];cases=[]
    for u in range(1<<iw):
        fixed={sw+j:bool(u>>j&1) for j in range(iw)};memo={};rows=[]
        for r in roots:
            c=m.cofactor(r,fixed,memo);const=int(m.evaluate(c,0));expected=const;row=const<<sw
            for j in sorted(m.support((c,))):
                if j>=sw:raise AssertionError('input cofactor not closed')
                if int(m.evaluate(c,1<<j))!=const:row|=1<<j;expected=m.xor(expected,variables[j])
            if expected!=c:break
            rows.append(row)
        if len(rows)!=sw:
            mapping.append(-1);cases.append(dict(input=u,eligible=False,first_nonaffine_bit=len(rows)));continue
        rows=tuple((*rows,1<<sw))
        if rows not in unique:unique.append(rows)
        k=unique.index(rows);mapping.append(k);cases.append(dict(input=u,eligible=True,matrix=k))
    if not unique:raise Unsupported('no complete source-affine held input cofactor')
    dim=sw+1;storage=len(unique)*LEVELS*(2*dim*8+1)+len(mapping)
    if storage>MAX_TABLE_BYTES:raise Unsupported('affine power/basis storage budget')
    return dim,pos,mapping,unique,cases,storage

def render(p,pulse,fields):
    dim,pos,mapping,unique,cases,storage=prove(p,pulse)
    files,plan=direct_render(p,pulse,fields)
    tables=[powers(r,pos) for r in unique];mat=[];bases=[];counts=[]
    for table in tables:
        for matrix,bs in table:
            mat.extend(matrix);bases.extend((*bs,*([0]*(dim-len(bs)))));counts.append(len(bs))
    arr=lambda v:','.join(str(x)+'ULL' for x in v)
    decl=(f'\n#define AFF_DIM {dim}\n#define AFF_LEVELS {LEVELS}\n'
          +'static const int8_t AFF_MAP[]={'+','.join(map(str,mapping))+'};\n'
          +'static const uint64_t AFF_P[]={'+arr(mat)+'};\n'
          +'static const uint64_t AFF_B[]={'+arr(bases)+'};\n'
          +'static const uint8_t AFF_RANK[]={'+','.join(map(str,counts))+'};\n'+CODE)
    old=files['direct.c'];mark='static int direct_span('
    assert old.count(mark)==1;old=old.replace(mark,decl+'\n'+mark,1)
    mark=' if(n<1024)return replay(state,u,n,tick,out,cap,got);'
    assert old.count(mark)==1
    old=old.replace(mark,mark+'\n uint64_t fast;if(affine_zero_span(*state,u,n,&fast)){*state=fast;return 0;}')
    files['direct.c']=old
    direct_plan=plan;trace=plan['trace']
    affine=dict(mode='source-affine-cofactor-zero-pulse-v1',augmented_dimension=dim,pulse_state_position=pos,levels=LEVELS,
                min_ticks=1024,table_bytes=storage,input_cases=cases,source_matrices=[list(x) for x in unique],
                zero_block_invariant='all B[k] row parity zero iff every pulse in next 2^k steps is zero; B[k+1]=span(B[k], B[k]*P[k]); P[k+1]=P[k]^2',
                fallback='no admitted cofactor or nonzero basis parity: complete source BDD with exact held cycle search')
    return files,dict(mode='pulse-cone-affine-zero-stream-v1',trace=trace,blocks=None,direct_plan=direct_plan,affine=affine,
            source_width=plan['source_width'],source_input_width=plan['source_input_width'],source_sample_bits=plan['source_sample_bits'],
            max_ticks=plan['max_ticks'],max_source_runs=plan['max_source_runs'],scope='exact event-free block certificates, complete source fallback, full final state and every chronological event')

CODE=r'''
static inline unsigned aff_parity(uint64_t x){
#if defined(__GNUC__) || defined(__clang__)
 return (unsigned)__builtin_parityll(x);
#else
 x^=x>>32;x^=x>>16;x^=x>>8;x^=x>>4;return (0x6996u>>(x&15))&1;
#endif
}
static int affine_zero_span(uint64_t state,uint64_t u,uint32_t n,uint64_t *final){
 int mode=AFF_MAP[u];if(mode<0)return 0;
 uint64_t s=state|(UINT64_C(1)<<(AFF_DIM-1));
 for(unsigned k=0;n;n>>=1,k++)if(n&1){
  size_t index=(size_t)mode*AFF_LEVELS+k;const uint64_t *b=AFF_B+index*AFF_DIM;
  for(unsigned j=0;j<AFF_RANK[index];j++)if(aff_parity(s&b[j]))return 0;
  const uint64_t *p=AFF_P+index*AFF_DIM;uint64_t next=0;
  for(unsigned j=0;j<AFF_DIM;j++)next|=(uint64_t)aff_parity(s&p[j])<<j;
  s=next;
 }
 *final=s&SS_MASK;return 1;
}
'''
