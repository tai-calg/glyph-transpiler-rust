"""Source-affine held-run zero-pulse invariant plus compact nibble jump.
A single invariant basis replaces repeated per-power pulse checks. For a
fixed input A, r_j = pulse(A^(j+1)z). When a new row is dependent on all
previous rows, that span is closed under right multiplication by A.
Therefore zero parity for its basis proves zero pulse FOREVER. Since this
basis includes at most dimension+1 chronological rows, it is also a
necessary condition for a run longer than the basis horizon.
"""
from .verified_bit_trace_affine import prove,row_mul,basis,LEVELS,MAX_TABLE_BYTES
from .verified_bit_trace_direct import render as direct_render

def invariant(rows,pulse):
    r=rows[pulse];b=()
    for horizon in range(1,len(rows)+2):
        new=basis((*b,r))
        if len(new)==len(b):
            # Every basis row multiplied by A remains in the same span.
            assert len(basis((*b,*(row_mul(x,rows) for x in b))))==len(b)
            return b,horizon
        b=new;r=row_mul(r,rows)
    raise AssertionError('finite dimension invariant not reached')

def matrix_powers(rows):
    a=rows
    for _ in range(LEVELS):
        yield a;a=tuple(row_mul(x,a) for x in a)

def nibble_table(matrix,dim):
    cols=[sum(((r>>j)&1)<<i for i,r in enumerate(matrix)) for j in range(dim)]
    cols+= [0]*((-dim)%4)
    result=[]
    for i in range(0,len(cols),4):
        a,b,c,d=cols[i:i+4]
        result.extend((a if x&1 else 0)^(b if x&2 else 0)^(c if x&4 else 0)^(d if x&8 else 0) for x in range(16))
    return result

def render(p,pulse,fields,optimized_direct=False,short_adaptive=False):
    dim,pos,mapping,unique,cases,_=prove(p,pulse)
    files,plan=direct_render(p,pulse,fields,optimized=optimized_direct);nibbles=(dim+3)//4
    bs=[invariant(r,pos) for r in unique];mat=[];brows=[];ranks=[]
    nibble_bytes=len(unique)*(LEVELS*nibbles*16*8+dim*8+1)+len(mapping)
    use_nibbles=nibble_bytes<=MAX_TABLE_BYTES
    table_bytes=nibble_bytes if use_nibbles else len(unique)*(LEVELS*dim*8+dim*8+1)+len(mapping)
    assert table_bytes<=MAX_TABLE_BYTES
    for rows,(b,h) in zip(unique,bs):
        assert h<=dim+1 and h<=1024
        brows.extend((*b,*([0]*(dim-len(b)))));ranks.append(len(b))
        for matrix in matrix_powers(rows):mat.extend(nibble_table(matrix,dim) if use_nibbles else matrix)
    arr=lambda v:','.join(str(x)+'ULL' for x in v)
    decl=(f'\n#define AFF_DIM {dim}\n#define AFF_LEVELS {LEVELS}\n#define AFF_NIBBLES {nibbles}\n#define AFF_USE_NIBBLES {int(use_nibbles)}\n'
          +'static const int8_t AFF_MAP[]={'+','.join(map(str,mapping))+'};\n'
          +'static const uint64_t AFF_P[]={'+arr(mat)+'};\n'
          +'static const uint64_t AFF_B[]={'+arr(brows)+'};\n'
          +'static const uint8_t AFF_RANK[]={'+','.join(map(str,ranks))+'};\n'+(adaptive_code(CODE) if short_adaptive else CODE))
    old=files['direct.c'];mark='static int direct_span(';assert old.count(mark)==1;old=old.replace(mark,decl+'\n'+mark,1)
    mark=' if(n<1024)return replay(state,u,n,tick,out,cap,got);';assert old.count(mark)==1
    old=old.replace(mark,span_gate(mark,short_adaptive));files['direct.c']=old
    af=dict(mode='source-affine-invariant-zero-pulse-v2',augmented_dimension=dim,pulse_state_position=pos,levels=LEVELS,min_ticks=16 if short_adaptive else 1024,table_bytes=table_bytes,
            input_cases=cases,source_matrices=[list(r) for r in unique],invariant_bases=[dict(rows=list(b),horizon=h) for b,h in bs],
            matrix_lowering='nibble-xor' if use_nibbles else 'row-parity',
            invariant='span of first chronological pulse rows until first dependence; closed under A and tested once for all subsequent pulses',
            fallback='nonadmitted or failed invariant: complete exact source BDD held cycle or replay')
    if short_adaptive:af['short_span_cost']='popcount(n)*matrix_chunks + 2*invariant_rank + 8 < n; otherwise exact replay'
    return files,dict(mode='pulse-cone-affine-zero-stream-v3' if short_adaptive else 'pulse-cone-affine-zero-stream-v2',trace=plan['trace'],blocks=None,direct_plan=plan,affine=af,
        source_width=plan['source_width'],source_input_width=plan['source_input_width'],source_sample_bits=plan['source_sample_bits'],max_ticks=plan['max_ticks'],max_source_runs=plan['max_source_runs'],
        scope='exact invariant-certified pulse absence and full final via GF2 powers; complete BDD fallback preserves every event')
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
 uint64_t s=state|(UINT64_C(1)<<(AFF_DIM-1));const uint64_t *b=AFF_B+(size_t)mode*AFF_DIM;
 for(unsigned j=0;j<AFF_RANK[mode];j++)if(aff_parity(s&b[j]))return 0;
 for(unsigned k=0;n;n>>=1,k++)if(n&1){
  size_t index=(size_t)mode*AFF_LEVELS+k;uint64_t next=0;
#if AFF_USE_NIBBLES
  const uint64_t *p=AFF_P+index*AFF_NIBBLES*16;
  for(unsigned j=0;j<AFF_NIBBLES;j++)next^=p[j*16+((s>>(j*4))&15)];
#else
  const uint64_t *p=AFF_P+index*AFF_DIM;
  for(unsigned j=0;j<AFF_DIM;j++)next|=(uint64_t)aff_parity(s&p[j])<<j;
#endif
  s=next;
 }
 *final=s&SS_MASK;return 1;
}
'''


def adaptive_code(code):
    mark='if(mode<0)return 0;'
    assert code.count(mark)==1
    return code.replace(mark,mark+"""
 if(n<1024){unsigned bits=0;for(uint32_t v=n;v;v&=v-1)++bits;
  unsigned work=bits*(AFF_USE_NIBBLES?AFF_NIBBLES:AFF_DIM)+2*AFF_RANK[mode]+8;
  if(work>=n)return 0;
 }
 """)

def span_gate(mark,short_adaptive):
    call=' uint64_t fast;if(affine_zero_span(*state,u,n,&fast)){*state=fast;return 0;}'
    if not short_adaptive:return mark+'\n'+call
    return ' uint64_t fast;if(n>=16&&affine_zero_span(*state,u,n,&fast)){*state=fast;return 0;}\n'+mark
