"""Experimental direct typed composition, independent of global BDD build.
Admits only exact product constructor composition of independent state
subfunctions, exhaustive finite leaves, exact affine Boolean forms, and
structurally proved constant modulo words. Canonical verifier remains an
independent reconstruction. Production selection unchanged.
"""
import struct
from .compiler import CallExpr,NameExpr,FieldExpr
from .verified_rtl import Lower
from .verified_region import Unsupported
from .verified_boolean_diagnostics import ConcreteLanes
from .verified_resident_symbolic import DirectSymbolic
from .verified_modular_dag_probe import Source
from .verified_resident_trace import local_orbits,digest,MAX_WORDS,MAX_TICKS
from .verified_resident_affine_shard import encode as affine_encode

def _body(f):
    if f.expression is not None and not f.guards:return f.expression
    if f.expression is None and len(f.guards)==1 and f.guards[0].condition is None:return f.guards[0].value
    return None

def _path(e,base,layout):
    path=[]
    while isinstance(e,FieldExpr):path.append(e.field);e=e.base
    if not isinstance(e,NameExpr) or e.name!=base:raise Unsupported('typed composition input must be direct product field')
    off=0
    for n in reversed(path):
        row=next((x for x in layout.fields if x[0]==n),None)
        if row is None:raise Unsupported('typed composition field')
        _,layout,o=row;off+=o
    return layout,off

def decompose(m,function):
    l=Lower(m)
    def rec(name,so,io,active):
        if name in active:raise Unsupported('recursive typed composition')
        f=l.functions.get(name)
        if f is None or len(f.params)!=2 or f.params[0].name==f.params[1].name:raise Unsupported('typed composition two parameters')
        st,it=(l.ty(p.ty) for p in f.params)
        if l.ty(f.return_type)!=st:raise Unsupported('typed same-state next')
        body=_body(f)
        if not (st.fields and isinstance(body,CallExpr) and isinstance(body.callee,NameExpr) and body.callee.name==st.name and len(body.args)==len(st.fields)):
            return [(name,so,io,st,it)]
        children=[]
        try:
            for (field,child,off),e in zip(st.fields,body.args):
                if not isinstance(e,CallExpr) or not isinstance(e.callee,NameExpr) or len(e.args)!=2 or e.callee.name not in l.functions or e.callee.name in l.products:raise Unsupported('not independent child call')
                sl,ss=_path(e.args[0],f.params[0].name,st);il,ii=_path(e.args[1],f.params[1].name,it)
                g=l.functions[e.callee.name]
                if len(g.params)!=2 or g.params[0].name==g.params[1].name or sl!=child or ss!=off or l.ty(g.params[0].ty)!=child or l.ty(g.params[1].ty)!=il or l.ty(g.return_type)!=child:raise Unsupported('child state/input binding')
                children.extend(rec(g.name,so+ss,io+ii,active|{name}))
        except Unsupported:return [(name,so,io,st,it)]
        return children
    parts=rec(function,0,0,set())
    if len(parts)<2:raise Unsupported('no independent typed composition')
    f=l.functions[function];st,it=(l.ty(p.ty) for p in f.params)
    if [j for _,so,_,sl,_ in parts for j in range(so,so+sl.width)]!=list(range(st.width)):raise AssertionError('typed partition coverage')
    return st,it,parts

def _bit_support(planes,nb):
    # Truth table bit slices: compare paired assignments differing in one
    # variable. This is exhaustive, independent of BDD and not sampling.
    total=1<<nb;all_lanes=(1<<total)-1;out=[]
    for j in range(nb):
        shift=1<<j;mask=((1<<shift)-1)* (all_lanes//((1<<(2*shift))-1))
        out.append([i for i,x in enumerate(planes) if ((x^(x>>shift))&mask)])
    return out

def finite(m,name,so,io,sb,ib,sw,pb):
    if not (1<=sb<=10 and 0<=ib<=8 and sb+ib<=12):raise Unsupported('typed finite budget')
    planes=ConcreteLanes(m,range(1<<(sb+ib))).planes(name,sb,ib)
    deps=_bit_support(planes,sb+ib);actual=[j for j in range(ib) if deps[sb+j]]
    support=[set() for _ in range(sb)]
    for q,outs in enumerate(deps):
        for j in outs:support[j].add(so+q if q<sb else sw+io+q-sb)
    ns=1<<sb
    def full(z):
        out=0
        for j in range(sb):out|=((planes[j]>>z)&1)<<j
        return out
    nxt=tuple(full((sum((u>>j&1)<<k for j,k in enumerate(actual))<<sb)|s) for u in range(1<<len(actual)) for s in range(ns))
    levels=sb+1;count=len(nxt);mask=ns-1;jumps=[nxt]
    for _ in range(sb):
        old=jumps[-1];jumps.append(tuple(old[(z&~mask)|s] for z,s in enumerate(old)))
    has=so<=pb<so+sb
    mu,lam,entry,dist=local_orbits(nxt,sb,len(actual),pb-so if has else None)
    words=[v for row in jumps for v in row]+mu+lam+entry+dist
    return dict(kind='finite',state=list(range(so,so+sb)),inputs=[io+j for j in actual],rows=count,levels=levels,flags=int(has),words=words,support=support)

def affine(m,name,so,io,sb,ib,sw):
    sym=DirectSymbolic(m);f=sym.functions[name];a,_=sym.input(f.params[0].ty);b,_=sym.input(f.params[1].ty);rr=sym.bits(sym.call(name,(a,b)))
    if len(rr)!=sb or any(x.kind!='affine' or x.mask>> (sb+ib) for x in rr):raise Unsupported('typed affine leaf not GF2')
    cs=[0]*sb;ci=[0]*ib;c=0;rows=[];support=[]
    for j,v in enumerate(rr):
        c|=v.value<<j;deps=[]
        for k in range(sb+ib):
            if v.mask>>k&1:
                if k<sb:cs[k]|=1<<j;deps.append(so+k)
                else:ci[k-sb]|=1<<j;deps.append(sw+io+k-sb)
        rows.append(dict(output=so+j,constant=v.value,source_variables=sorted(deps)));support.append(set(deps))
    used=[j for j,v in enumerate(ci) if v]
    proof=dict(mode='typed-affine-complement-v1',constant=c,state_columns=cs,input_columns=[ci[j] for j in used],rows=rows)
    return dict(kind='affine',state=list(range(so,so+sb)),inputs=[io+j for j in used],rows=sb,levels=27,flags=4,words=affine_encode(proof),support=support,proof=proof)

def constant(m,name,so,io,sb,ib,sw):
    if not (1<=sb<=63 and ib<=8):raise Unsupported('typed modulo budget')
    sym=Source(m);f=sym.functions[name];dag=sym.anf
    # All input cofactors; concrete zero-state results propose a constant,
    # but every symbolic output must exactly match a carry/borrow DAG.
    scalar=ConcreteLanes(m,[u<<sb for u in range(1<<ib)]).results(name,sb,ib)
    old=[dag.var(j) for j in range(sb)];ops=[];args=[];mask=(1<<sb)-1
    # Lower once with all inputs symbolic. Substitute each exact control
    # assignment into the shared DAG, rather than rewalking source AST 2^ib
    # times. Structural equality is still checked on every cofactor.
    a,_=sym.input(f.params[0].ty);b,_=sym.input(f.params[1].ty);roots=sym.bits(sym.call(name,(a,b)))
    for u,d in enumerate(scalar):
        memo={0:0,1:1}
        def cofactor(root):
            if root in memo:return memo[root]
            op,v=dag.nodes[root]
            if op=='var':r=root if v<sb else u>>(v-sb)&1
            else:
                if op=='and':r=1;combine=dag.mul;stop=0
                elif op=='or':r=0;combine=dag.either;stop=1
                elif op=='xor':r=0;combine=dag.xor;stop=None
                else:raise AssertionError('unknown symbolic cofactor operation')
                # Controls come first: for conjunction/disjunction their
                # annihilating constants avoid irrelevant carry subtrees.
                seq=sorted(v,key=lambda q:0 if dag.nodes[q][0]=='var' and dag.nodes[q][1]>=sb else 1)
                for q in seq:
                    r=combine(r,cofactor(q))
                    if r==stop:break
            memo[root]=r;return r
        rr=tuple(cofactor(root) for root in roots)
        if len(rr)!=sb:raise Unsupported('typed modulo result width')
        if all(r in (0,1) for r in rr):
            if d!=sum(r<<j for j,r in enumerate(rr)):raise AssertionError('independent reset value mismatch')
            ops.append('set');args.append(d);continue
        def expected(delta,sub):
            carry=0;out=[]
            for j,x in enumerate(old):
                bit=delta>>j&1;par=dag.xor(x,bit);out.append(dag.xor(par,carry))
                carry=dag.either(dag.mul(dag.neg(x) if sub else x,bit),dag.mul(dag.neg(par) if sub else par,carry))
            return tuple(out)
        if rr!=expected(d,False) and rr!=expected(-d&mask,True):raise Unsupported('typed modulo cofactor identity not established')
        ops.append('add');args.append(d)
    table=list(zip(ops,args))
    actual=[j for j in range(ib) if any(a!=table[k^(1<<j)] for k,a in enumerate(table))]
    support=[set() for _ in range(sb)]
    for j in range(sb):
        signatures=[]
        for op,d in table:
            if op=='set':signatures.append(('set',d>>j&1))
            else:
                signatures.append(('add',d&((1<<(j+1))-1)));support[j].add(so+j)
                low=d&((1<<j)-1)
                if low:support[j].update(so+k for k in range((low&-low).bit_length()-1,j))
        for i in actual:
            if any(v!=signatures[k^(1<<i)] for k,v in enumerate(signatures)):support[j].add(sw+io+i)
    local=[table[sum((u>>j&1)<<k for j,k in enumerate(actual))] for u in range(1<<len(actual))]
    words=[]
    for op,d in local:words.extend([int(op=='set'),*(d>>j&65535 for j in (0,16,32,48))])
    proof=dict(operations=tuple(x[0] for x in local),arguments=tuple(x[1] for x in local),proof='typed exact cofactor carry/borrow or constant reset DAG identity')
    return dict(kind='constant',state=list(range(so,so+sb)),inputs=[io+j for j in actual],rows=len(local),levels=0,flags=2,words=words,support=support,proof=proof)

def plan(m,function,pulse,fields):
    st,it,parts=decompose(m,function);sw,iw=st.width,it.width;sl,il=st.leaves(),it.leaves();names=['.'.join(x) for x in sl]
    if not 1<=sw<=64 or not 1<=iw<=64 or len(parts)>64:raise Unsupported('typed composition width budget')
    if type(fields) not in (tuple,list) or any(type(x) is not str or x not in names for x in fields) or pulse not in names or len(set(fields))!=len(fields):raise ValueError('typed composition projection')
    pb=names.index(pulse);groups=[];support={}
    for name,so,io,s,i in parts:
        if s.width<=10 and i.width<=8 and s.width+i.width<=12:rec=finite(m,name,so,io,s.width,i.width,sw,pb)
        else:
            if so<=pb<so+s.width:raise Unsupported('typed composition pulse must be finite')
            try:rec=constant(m,name,so,io,s.width,i.width,sw)
            except Unsupported:rec=affine(m,name,so,io,s.width,i.width,sw)
        groups.append(rec);support.update(zip(rec['state'],rec['support']))
    states={names.index(v) for v in fields}|{pb}
    while True:
        deps=set().union(*(support[j] for j in states));closed=states|{j for j in deps if j<sw}
        if closed==states:break
        states=closed
    sp=sorted(states);ip=sorted(j-sw for j in deps if j>=sw) or [0]
    pr=dict(mode='closed-source-observation-projection-v1',requested_fields=list(fields),source_state_width=sw,source_input_width=iw,source_state_positions=sp,source_input_positions=ip,state_leaves=[names[j] for j in sp],source_input_leaves=['.'.join(il[j]) for j in ip],complete_source_support=sorted(deps),scope='pulse and projected post-state trace only; unselected source state is not returned')
    records=[];words=[];details=[]
    for g in groups:
        offset=len(words);ws=g['words'];words+=ws
        sm=sum(1<<j for j in g['state']);im=sum(1<<j for j in g['inputs'])
        records.append(struct.pack('<QQIIII',sm,im,offset,g['rows'],g['levels'],g['flags']))
        z=dict(state_bits=g['state'],input_bits=g['inputs'],rows=g['rows'],levels=g['levels'],word_offset=offset,contains_pulse=bool(g['flags']&1),table_sha256=digest(struct.pack('<'+'H'*len(ws),*ws)))
        if g['kind']=='constant':z['modular_proof']=g['proof']
        if g['kind']=='affine':z['affine_proof']=g['proof']
        details.append(z)
    if len(words)>MAX_WORDS:raise Unsupported('typed composition plan budget')
    aff=any(g['kind']=='affine' for g in groups);mod=any(g['kind']=='constant' for g in groups)
    if not (aff or mod):raise Unsupported('typed composition needs at least one nonfinite group')
    data=struct.pack('<8sBBBBQI',b'GLYRES04' if aff else b'GLYRES02',sw,iw,pb,len(groups),sum(1<<j for j in sp),len(words))+b''.join(records)+struct.pack('<'+'H'*len(words),*words)
    cert=dict(mode='resident-affine-mixed-trace-v1' if aff else 'resident-mixed-trace-v1',projection=pr,pulse=pulse,source_width=sw,source_input_width=iw,source_sample_bits=next(w for w in (8,16,32,64) if iw<=w),groups=details,table_words=len(words),data_bytes=len(data),data_sha256=digest(data),max_ticks=MAX_TICKS,scope='exact typed independent constructor binding, exhaustive finite truth table and arithmetic/affine identities; native structure checks, no machine-code proof')
    return data,cert

def cross_check(model,function,pulse,fields,data,proof):
    from .verified_bit_portfolio import prepare
    from .verified_resident_trace import plan as canonical
    p=prepare(model,function)
    b,c=canonical(p,pulse,fields,mixed=True,variable=proof['mode']=='resident-affine-mixed-trace-v1',affine=proof['mode']=='resident-affine-mixed-trace-v1')
    if b!=data or c['projection']!=proof['projection']:raise ValueError('typed composition vs global canonical BDD plan mismatch')
    return True
