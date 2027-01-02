"""Discover exact unsigned modular addition in typed Boolean-product RTL.

The declared leaf order defines an unsigned little-endian interpretation for
a candidate only; algebraic equality over all bits is mandatory. No design
names or numerical sampling are used to admit a candidate. Unmatched output
leaves retain the original typed network. This recognizes a bounded family,
not general arithmetic or signed/overflow semantics.
"""
from .verified_affine import ANF
from .verified_region import Unsupported
from .verified_rtl import digest

LABEL='modular-add'
MODE='glyph_boolean_rtl_arithmetic_v1'
MAX_GROUP_BITS=10


def groups(leaves):
    # Direct Boolean children of the same structural parent in declaration
    # order; never cross unrelated parent products or gaps.
    starts={}
    for i,path in enumerate(leaves):
        starts.setdefault(tuple(path[:-1]),[]).append(i)
    return tuple((v[0],len(v)) for v in starts.values()
                 if 3<=len(v)<=MAX_GROUP_BITS and v==list(range(v[0],v[0]+len(v))))


def discover(cert):
    sw,iw=cert['state_width'],cert['input_width']
    rows=tuple(frozenset(r) for r in cert['source_anf'])
    result=[]
    for pos,w in groups(cert['state_leaves']):
        for off,q in groups(cert['input_leaves']):
            if w!=q:continue
            s=frozenset({1<<pos})
            x=frozenset({1<<(sw+off)})
            gate=None
            if rows[pos]!=s^x:
                # Optional single-bit hold enable (both polarities).
                # Lowest sum bit differs from old state by enable XOR input.
                delta=rows[pos]^s
                matches=[]
                for j in range(iw):
                    if off<=j<off+w:continue
                    cross=frozenset({(1<<(sw+j))|(1<<(sw+off))})
                    if delta==cross:matches.append((j,True))
                    elif delta==cross^x:matches.append((j,False))
                if len(matches)!=1:continue
                gate=matches[0]
            try:
                anf=ANF();c=frozenset();expected=[]
                for k in range(w):
                    a=frozenset({1<<(pos+k)});b=frozenset({1<<(sw+off+k)})
                    p=anf.xor(a,b);total=anf.xor(p,c)
                    if k+1<w:c=anf.xor(anf.mul(a,b),anf.mul(p,c))
                    if gate is not None:
                        g=frozenset({1<<(sw+gate[0])})
                        if not gate[1]:g=g^frozenset({0})
                        total=anf.xor(a,anf.mul(g,anf.xor(a,total)))
                    expected.append(total)
                if tuple(expected)==rows[pos:pos+w]:
                    result.append({'state_offset':pos,'input_offset':off,'width':w,'enable':gate})
                    break
            except Unsupported:
                # A proof budget miss is not equivalence.
                continue
    return tuple(result)


def candidate(base,reference,cert):
    plans=discover(cert)
    if not plans:raise Unsupported('no exactly proved modular-add product')
    pos=base.index('assign next_state = ')
    end=base.index(';',pos)
    old=base[pos:end+1]
    sw=cert['state_width']
    replacement=f'wire [{sw-1}:0] arithmetic_original;\n'+old.replace('assign next_state =','assign arithmetic_original =')+'\n'
    covered=set()
    for n,p in enumerate(plans):
        a,b,w=p['state_offset'],p['input_offset'],p['width']
        lo=f'current_state[{a+w-1}:{a}]'
        rhs=f'{lo} + inputs[{b+w-1}:{b}]'
        if p['enable'] is not None:
            j,positive=p['enable'];g=f'inputs[{j}]' if positive else f'!inputs[{j}]'
            rhs=f'{g} ? ({rhs}) : {lo}'
        replacement+=f'assign next_state[{a+w-1}:{a}] = {rhs};\n'
        covered.update(range(a,a+w))
    replacement+=''.join(f'assign next_state[{j}] = arithmetic_original[{j}];\n'
                         for j in range(sw) if j not in covered)
    rtl=base[:pos]+replacement+base[end+1:]
    c={**cert,'mode':MODE,'strategy':LABEL,'structural_rtl_sha256':digest(base),
       'rtl_sha256':digest(rtl),'arithmetic_plans':plans}
    return rtl,reference,c
