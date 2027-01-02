"""Exact canonical affine complement, local GF(2) column maps."""
from .verified_rtl_source_bdd import Manager
from .verified_region import Unsupported

def apply(cols,x):
    y=0
    while x:
        b=x&-x;y^=cols[b.bit_length()-1];x^=b
    return y

def prove(p,g,ip):
    sw=p.cert['state_width'];src=p.manager;m=Manager(src.order);memo={0:0,1:1}
    def cp(r):
        if r not in memo:
            j,l,h=src.nodes[r];memo[r]=m.mk(j,cp(l),cp(h))
        return memo[r]
    gs={j:k for k,j in enumerate(g)};ins={sw+j:k for k,j in enumerate(ip)}
    a=[0]*len(g);b=[0]*len(ip);constant=0;rows=[]
    for k,j in enumerate(g):
        r=cp(p.roots[j]);c=m.evaluate(r,0);want=c;deps=[]
        for q in sorted(m.support((r,))):
            if q not in gs and q not in ins:raise Unsupported('affine mixed shard not closed')
            if m.evaluate(r,1<<q)!=c:
                want=m.xor(want,m.variable(q));deps.append(q)
                if q in gs:a[gs[q]]|=1<<k
                else:b[ins[q]]|=1<<k
        if want!=r:raise Unsupported('mixed affine complement not exact GF2')
        constant|=c<<k;rows.append(dict(output=j,constant=c,source_variables=deps))
    return dict(mode='canonical-affine-complement-v1',constant=constant,state_columns=a,input_columns=b,rows=rows)

def encode(proof):
    a=tuple(proof['state_columns']);n=len(a);s=tuple(1<<j for j in range(n));words=[proof['constant'],*proof['input_columns']]
    for _ in range(27):
        words.extend(a);words.extend(s)
        s=tuple(x^apply(a,x) for x in s)
        a=tuple(apply(a,x) for x in a)
    return [v>>k&65535 for v in words for k in (0,16,32,48)]
