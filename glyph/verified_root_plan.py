"""Experimental exact source-root plan without full portfolio construction.

Evaluate the entire typed source into canonical BDD roots. Exact state
support determines connected independent components; no declared grouping
is trusted. Existing resident plan proof machinery then proves finite
tables, constant modular words or affine complements. The old canonical
portfolio may separately check the result. No unsound sampled admission.
"""
import random
from types import SimpleNamespace
from .verified_region import Unsupported
from .verified_rtl import Lower
from .verified_rtl_source_bdd import Manager,BDDSource,_order,compare_packed_diagnostics
from .verified_resident_trace import plan as resident_plan,digest


def _partition(sw,manager,roots):
    parent=list(range(sw))
    def find(x):
        while parent[x]!=x:
            parent[x]=parent[parent[x]];x=parent[x]
        return x
    for i,r in enumerate(roots):
        for j in manager.support((r,)):
            if j<sw:
                a,b=find(i),find(j)
                if a!=b:parent[b]=a
    groups={}
    for i in range(sw):groups.setdefault(find(i),[]).append(i)
    return tuple(sorted(tuple(g) for g in groups.values()))

def prepare(model,raw,function,pulse,fields,*,cross_check=False):
    lower=Lower(model);f=lower.functions.get(function)
    if f is None or len(f.params)!=2 or f.params[0].name==f.params[1].name:raise Unsupported('root plan two distinct typed params')
    st,it=(lower.ty(p.ty) for p in f.params);sw,iw=st.width,it.width
    if not 1<=sw<=64 or not 1<=iw<=64 or lower.ty(f.return_type)!=st:raise Unsupported('root plan packed layout')
    # Small external control vectors first are just a BDD variable-order
    # choice, never a semantic assumption. Large inputs retain interleaving.
    controls=tuple(range(sw,sw+iw)) if iw<=8 else ()
    man=Manager(_order(sw,iw,controls));sym=BDDSource(model,man,direct_mux=True,direct_logic=True)
    s,sl=sym.input(f.params[0].ty);u,il=sym.input(f.params[1].ty)
    if (sl,il,sym.bit)!=(st.leaves(),it.leaves(),sw+iw):raise ValueError('root plan source layout mismatch')
    roots=tuple(sym.bits(sym.call(function,(s,u))))
    if len(roots)!=sw:raise ValueError('root plan output width mismatch')
    groups=_partition(sw,man,roots)
    used=set();stack=list(roots)
    while stack:
        n=stack.pop()
        if n<2 or n in used:continue
        used.add(n);_,l,h=man.nodes[n];stack.extend((l,h))
    # Extra independent diagnostics, not the proof. Exact roots are already
    # constructed for all assignments. No random outcome can admit a plan.
    rng=random.Random(130);mask=(1<<(sw+iw))-1
    assignments=[0,mask,*[1<<i for i in range(sw+iw)],*[mask^(1<<i) for i in range(sw+iw)],*[rng.getrandbits(sw+iw) for _ in range(64)]]
    try:compare_packed_diagnostics(model,function,sw,iw,man,roots,assignments,used)
    except Unsupported as exc:
        if str(exc)=='source BDD concrete diagnostic mismatch':
            raise ValueError('root source/independent concrete mismatch') from exc
        raise
    p=SimpleNamespace(cert=dict(state_width=sw,input_width=iw,state_leaves=sl,input_leaves=il),manager=man,roots=roots,orbits=groups,alu=None)
    data,proof=resident_plan(p,pulse,fields,mixed=True,affine=True,automatic_mixed=True)
    sc=dict(mode='glyph.canonical-root-components-v1',function=function,source_sha256=digest(raw),preprocessed_sha256=digest(model.preprocess.source.encode()),state_leaves=sl,input_leaves=il,source_bdd_nodes=len(used),diagnostic_assignments=len(assignments),cross_checked=bool(cross_check),scope='canonical BDD source roots, exact closed components, complete native plan proof; no machine-code proof')
    pc=dict(mode='exact-state-support-components',groups=groups)
    if cross_check:
        from .verified_bit_portfolio import prepare as full
        from .verified_resident_dispatch import plan_bdd
        canonical,ref=plan_bdd(full(model,function),pulse,fields)
        if canonical!=data or ref['projection']!=proof['projection']:raise ValueError('root components vs full portfolio plan mismatch')
    return data,proof,sc,pc

def mixed_source_hint(model,function,pulse):
    """Cheap structural cost hint, not an admission proof.

    Only narrow-input independent product children with a nontrivial finite
    pulse component and at least one wide sibling enter the root route.
    Global specialist shapes (single pulse bit), variable-wide operand
    sources, and arbitrary sources retain established portfolio dispatch.
    Actual BDD roots/closure independently determine exact feasibility.
    """
    from .verified_typed_composition import decompose
    try:st,it,parts=decompose(model,function)
    except Unsupported:return False
    names=['.'.join(x)for x in st.leaves()]
    if pulse not in names:return False
    pb=names.index(pulse);pulse_parts=[s.width for _,so,_,s,i in parts if so<=pb<so+s.width]
    if len(pulse_parts)!=1 or not 2<=pulse_parts[0]<=10:return False
    if any(i.width>8 for _,_,_,s,i in parts):return False
    return any(s.width>10 for _,_,_,s,i in parts)
