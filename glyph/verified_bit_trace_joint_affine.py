"""Held-input joint affine source certificate, separating control and data.
No enumeration of data words. Source state plus held data/input bits and
an affine constant form a homogeneous GF(2) state. A bounded deterministic
control search identifies cofactors affine in both state and remaining
input data; canonical source BDD equality is required for every output.
Partial eligibility is explicit; other inputs use complete BDD replay.
"""
from itertools import combinations
from .verified_region import Unsupported
from .verified_rtl_source_bdd import Manager
from .verified_bit_trace_direct import render as direct_render
from .verified_bit_trace_affine import LEVELS,MAX_TABLE_BYTES
from .verified_bit_trace_affine_fast import invariant,matrix_powers,nibble_table,CODE,adaptive_code,span_gate
from .verified_bit_trace_wide import bitperm

MAX_PROOF_CASES=256

def prove_joint(p,pulse):
    sw,iw=p.cert['state_width'],p.cert['input_width'];dim=sw+iw+1
    if not 1<=sw or not 1<=iw or dim>64:raise Unsupported('joint affine augmented width')
    names=['.'.join(x) for x in p.cert['state_leaves']];pos=names.index(pulse)
    source=p.manager;m=Manager(source.order);memo={0:0,1:1}
    def copy(r):
        if r not in memo:
            v,l,h=source.nodes[r];memo[r]=m.mk(v,copy(l),copy(h))
        return memo[r]
    roots=tuple(copy(r) for r in p.roots);variables=[m.variable(j) for j in range(sw+iw)]
    spent=0;attempts=[]
    def cofactor(ctrl,key):
        nonlocal spent
        spent+=1;fixed={sw+j:bool(key>>i&1) for i,j in enumerate(ctrl)};cache={};rows=[];bad=[]
        for j,r in enumerate(roots):
            c=m.cofactor(r,fixed,cache);const=int(m.evaluate(c,0));expect=const;row=const<<(dim-1)
            for bit in sorted(m.support((c,))):
                if bit in fixed:raise AssertionError('uneliminated control')
                if int(m.evaluate(c,1<<bit))!=const:row|=1<<bit;expect=m.xor(expect,variables[bit])
            if expect!=c:bad.append(j)
            rows.append(row)
        if bad:return None,bad
        # Held inputs, including fixed controls, remain unchanged. Data
        # input bits retain their actual runtime value during every power.
        return tuple((*rows,*(1<<j for j in range(sw,dim)))),[]
    def trial(ctrl):
        mats=[];cases=[];mapping=[]
        for key in range(1<<len(ctrl)):
            rows,bad=cofactor(ctrl,key)
            if rows is None:cases.append(dict(key=key,eligible=False,nonaffine_bits=bad));mapping.append(-1);continue
            if rows not in mats:mats.append(rows)
            k=mats.index(rows);cases.append(dict(key=key,eligible=True,matrix=k));mapping.append(k)
        good=sum(k>=0 for k in mapping)
        attempts.append(dict(controls=list(ctrl),admitted=good,total=len(mapping)))
        return good,ctrl,mapping,mats,cases
    best=trial(())
    if not best[0]:
        # Prioritize inputs shared by nonlinear roots in the unfixed source.
        bad=best[4][0]['nonaffine_bits'];support=[m.support((roots[j],)) for j in bad]
        ordered=sorted(range(iw),key=lambda j:(-sum(sw+j in s for s in support),j))
        ordered=[j for j in ordered if any(sw+j in s for s in support)]
        def consider(ctrl):
            nonlocal best
            if spent+(1<<len(ctrl))>MAX_PROOF_CASES:return False
            row=trial(tuple(sorted(ctrl)));a=row[0]*(1<<len(best[1]));b=best[0]*(1<<len(ctrl))
            if a>b or a==b and row[0] and (len(ctrl),len(row[3]),tuple(sorted(ctrl)))<(len(best[1]),len(best[3]),best[1]):best=row
            return True
        for j in ordered:
            if not consider((j,)) or best[0]==1<<len(best[1]):break
        # Two-control search among nonlinear-support candidates, bounded.
        if best[0]!=1<<len(best[1]):
            for ctrl in combinations(ordered[:12],2):
                if not consider(ctrl) or best[0]==1<<len(best[1]):break
    good,ctrl,mapping,mats,cases=best
    if not good:raise Unsupported('no joint-affine source control cofactor within budget')
    return dim,pos,ctrl,mapping,mats,cases,attempts,spent

def render(p,pulse,fields,optimized_direct=False,short_adaptive=False):
    dim,pos,ctrl,mapping,mats,cases,attempts,spent=prove_joint(p,pulse)
    files,plan=direct_render(p,pulse,fields,optimized=optimized_direct);sw=p.cert['state_width'];nibbles=(dim+3)//4
    bs=[invariant(r,pos) for r in mats];mat=[];brows=[];ranks=[]
    nibble_bytes=len(mats)*(LEVELS*nibbles*16*8+dim*8+1)+len(mapping)
    use_nibbles=nibble_bytes<=MAX_TABLE_BYTES
    storage=nibble_bytes if use_nibbles else len(mats)*(LEVELS*dim*8+dim*8+1)+len(mapping)
    if storage>MAX_TABLE_BYTES:raise Unsupported('joint affine table budget')
    for rows,(b,h) in zip(mats,bs):
        assert h<=dim+1 and h<=1024
        brows.extend((*b,*([0]*(dim-len(b)))));ranks.append(len(b))
        for matrix in matrix_powers(rows):mat.extend(nibble_table(matrix,dim) if use_nibbles else matrix)
    arr=lambda v:','.join(str(x)+'ULL' for x in v)
    key=bitperm('u',[(j,i) for i,j in enumerate(ctrl)]) if ctrl else '0'
    code=CODE.replace('int mode=AFF_MAP[u]',f'int mode=AFF_MAP[{key}]').replace('uint64_t s=state|(UINT64_C(1)<<(AFF_DIM-1));',f'uint64_t s=state|(u<<{sw})|(UINT64_C(1)<<(AFF_DIM-1));')
    if short_adaptive:code=adaptive_code(code)
    decl=(f'\n#define AFF_DIM {dim}\n#define AFF_LEVELS {LEVELS}\n#define AFF_NIBBLES {nibbles}\n#define AFF_USE_NIBBLES {int(use_nibbles)}\n'
          +'static const int8_t AFF_MAP[]={'+','.join(map(str,mapping))+'};\n'
          +'static const uint64_t AFF_P[]={'+arr(mat)+'};\n'
          +'static const uint64_t AFF_B[]={'+arr(brows)+'};\n'
          +'static const uint8_t AFF_RANK[]={'+','.join(map(str,ranks))+'};\n'+code)
    old=files['direct.c'];mark='static int direct_span(';assert old.count(mark)==1;old=old.replace(mark,decl+'\n'+mark,1)
    mark=' if(n<1024)return replay(state,u,n,tick,out,cap,got);';assert old.count(mark)==1
    old=old.replace(mark,span_gate(mark,short_adaptive));files['direct.c']=old
    af=dict(mode='source-joint-affine-control-invariant-v1',augmented_dimension=dim,pulse_state_position=pos,levels=LEVELS,min_ticks=16 if short_adaptive else 1024,table_bytes=storage,
            control_input_positions=list(ctrl),data_input_positions=[j for j in range(p.cert['input_width']) if j not in ctrl],cofactor_search=attempts,proof_cases=spent,input_cases=cases,
            source_matrices=[list(r) for r in mats],invariant_bases=[dict(rows=list(b),horizon=h) for b,h in bs],matrix_lowering='nibble-xor' if use_nibbles else 'row-parity',
            invariant='source joint augmented state+held input+constant GF2 and closed chronological pulse row span; all-zero once proves no pulse for entire held run',fallback='nonadmitted mode or nonzero basis parity uses exact source BDD')
    if short_adaptive:af['short_span_cost']='popcount(n)*matrix_chunks + 2*invariant_rank + 8 < n; otherwise exact replay'
    return files,dict(mode='pulse-cone-joint-affine-zero-stream-v2' if short_adaptive else 'pulse-cone-joint-affine-zero-stream-v1',trace=plan['trace'],blocks=None,direct_plan=plan,affine=af,source_width=plan['source_width'],source_input_width=plan['source_input_width'],source_sample_bits=plan['source_sample_bits'],max_ticks=plan['max_ticks'],max_source_runs=plan['max_source_runs'],scope='exact source joint affine cofactor and invariant; whole final state, all chronological events, complete BDD fallback')
