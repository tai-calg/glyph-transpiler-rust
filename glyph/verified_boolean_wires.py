"""Canonical Boolean combinational wiring proof for synchronous data paths.

Wire expressions read only OLD controller Boolean leaves and held external
Boolean leaves. Lower the actual source AST to canonical Boolean ANF;
the polynomial is a certificate witness, not a runtime inference.
No arbitrary function, data feedback, or numerical/enum wire is accepted.
"""
from .compiler import NameExpr,FieldExpr,BoolExpr,UnaryExpr,BinaryExpr
from .verified_region import Unsupported
from .verified_affine import ANF,set_bits

MAX_LEAVES=64
MAX_TERMS=256

def lower_wire(target,expr,resolve):
    """resolve(top-level field AST) validates a Boolean source leaf and
    returns (origin,top,leaf). Keep raw leaf reads for input coverage."""
    anf=ANF();leaves=[];raw=set()
    def ev(e):
        if isinstance(e,BoolExpr):return frozenset({0}) if e.value else frozenset()
        if isinstance(e,FieldExpr):
            leaf=resolve(e);raw.add(leaf)
            if leaf not in leaves:
                if len(leaves)>=MAX_LEAVES:raise Unsupported('Boolean wire leaf budget')
                leaves.append(leaf)
            return frozenset({1<<leaves.index(leaf)})
        if isinstance(e,UnaryExpr) and e.op=='!':return anf.xor(ev(e.expr),frozenset({0}))
        if isinstance(e,BinaryExpr) and e.op in ('&','|','=','==','!='):
            a,b=ev(e.left),ev(e.right)
            if e.op=='&':return anf.mul(a,b)
            if e.op=='|':return anf.xor(anf.xor(a,b),anf.mul(a,b))
            v=anf.xor(a,b)
            return anf.xor(v,frozenset({0})) if e.op!='!=' else v
        raise Unsupported('unsupported combinational Boolean wire expression')
    poly=ev(expr)
    if len(poly)>MAX_TERMS:raise Unsupported('Boolean wire term budget')
    terms=tuple(sorted(tuple(sorted(leaves[i] for i in set_bits(v))) for v in poly))
    if len(terms)==1 and len(terms[0])==1:
        return (target,*terms[0][0]),raw
    return (target,'logic',terms,None),raw


def wire_leaves(wire):
    _,origin,top,leaf=wire
    if origin=='logic':return frozenset(x for term in top for x in term)
    return frozenset({(origin,top,leaf)})


def evaluate_wire(wire,controller,external):
    _,origin,top,leaf=wire
    if origin=='controller':return controller[top][leaf]
    if origin=='external':return external[top][leaf]
    if origin!='logic':raise AssertionError('unknown proved wire')
    value=False
    for term in top:
        value^=all((controller if o=='controller' else external)[k][f] for o,k,f in term)
    return value
