"""Exact parity first-hit/miss across independently proved affine blocks.

The concatenated augmented state has a block-diagonal held-input
transition. A checked Krylov state-span dependency proves that no future
state can make an unresolved parity indicator nonzero during that held
input segment. No cross-block enumeration or combined dense matrix is
required. Counts are deliberately not claimed.
"""
from .verified_affine import apply,jump_cached,pack,set_bits
from .verified_region import Unsupported
MAX_CROSS_DIM=4096

def observe_cross(plan,scenario):
    blocks=plan.blocks
    widths=[b.affine.dimension for b in blocks];offsets=[];D=0
    for d in widths:offsets.append(D);D+=d
    if D>MAX_CROSS_DIM:raise Unsupported('cross-parity augmented dimension budget')
    owner={k:(i,j) for i,b in enumerate(blocks) for j,(k,_) in enumerate(b.affine.state.fields)}
    masks={q['name']:sum(1<<(offsets[owner[k][0]]+owner[k][1]) for k in q['fields']) for q in plan.cross_queries}
    const=1<<(offsets[0]+widths[0]-1)
    obs={q['name']:{'first_hit':None,'first_miss':None} for q in plan.cross_queries}
    def complete():return all(None not in q.values() for q in obs.values())
    def concat(z):return sum(v<<o for v,o in zip(z,offsets))
    def sample(v,t):
        for q in plan.cross_queries:
            row=obs[q['name']];hit=bool((v&masks[q['name']]).bit_count()&1)==q['value'];key='first_hit' if hit else 'first_miss'
            if row[key] is None:row[key]=t
    from .verified_joint_affine import _project,_flatten
    states=[pack(b.affine.state,_flatten(b.state_groups,_project(b.state_groups,scenario['initial_state']))) for b in blocks]
    u=scenario['initial_input'];cursor=0;cache={};segments=0;proof_rows=0;rank=0
    def inputs(v):return [pack(b.affine.input,_flatten(b.input_groups,_project(b.input_groups,v))) for b in blocks]
    def segment(end):
        nonlocal states,cursor,segments,proof_rows,rank
        n=end-cursor;iv=inputs(u);initial=[b.affine.augmented(s,q) for b,s,q in zip(blocks,states,iv)]
        mats=[b.affine.columns[b.affine.mode(q)] for b,q in zip(blocks,iv)]
        w=initial.copy();basis={};raw=[];closed=False
        # Chronological inclusive samples. If the first dependent Krylov
        # vector occurs, it is verified as a combination of all prior raw
        # vectors. M maps the span into itself for every later tick.
        for j in range(min(n+1,D+1)):
            v=concat(w);r=v;coef=1<<j
            while r:
                pivot=r.bit_length()-1
                if pivot not in basis:break
                a,b=basis[pivot];r^=a;coef^=b
            if not r:
                check=v
                for k in set_bits(coef^(1<<j)):check^=raw[k]
                if check or coef.bit_length()!=j+1:raise AssertionError('cross-parity span witness')
                closed=True;break
            basis[r.bit_length()-1]=(r,coef);raw.append(v);rank+=1;sample(v,cursor+j)
            if complete():return True
            if j<n:w=[apply(mat,z) for mat,z in zip(mats,w)]
        if len(raw)<n+1:
            if not closed:raise AssertionError('cross-parity unproved skipped samples')
            for q in plan.cross_queries:
                for k,value in obs[q['name']].items():
                    if value is not None:continue
                    target=q['value'] if k=='first_hit' else not q['value'];indicator=masks[q['name']]^(0 if target else const)
                    if any((indicator&v).bit_count()&1 for v in raw):raise AssertionError('cross-parity absent indicator proof')
                    proof_rows+=1
        states=[jump_cached(mat,z,n,cache)&(b.affine.state_limit-1) for b,mat,z in zip(blocks,mats,initial)]
        cursor=end;segments+=1;return False
    for e in scenario['events']:
        if segment(e['tick']):break
        u={**u,**{k:{**u[k],**changes} for k,changes in e['set'].items()}}
    if not complete():segment(scenario['ticks'])
    return obs,{'dimensions':D,'segments':segments,'state_rank_sum':rank,'verified_absence_rows':proof_rows}
