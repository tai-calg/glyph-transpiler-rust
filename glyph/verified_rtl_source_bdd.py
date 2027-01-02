"""Bounded canonical ROBDD evaluation of the typed Boolean source.

No expanded ANF, waveform samples, or candidate arithmetic expression is
used to construct the reference. Canonical apply recursively performs exact
Shannon cofactors with a fixed order, interning identical functions. The
existing independent typed source interpreter supplies source semantics.
"""
import random
from .verified_region import Unsupported
from .compiler import BinaryExpr
from .verified_rtl import (lower_rtl,render_source_reference,SymbolicSource,BOOL,digest)
from .verified_affine import set_bits
from .verified_rtl_alu import render_plans
from .pure_runtime import PureGlyphProgram

MODE='glyph_boolean_rtl_source_bdd_v1'
LABELS=('bdd-structural','bdd-alu','bdd-alu-shared','bdd-alu-shared-dc')
DAG_LABELS=('bdd-dag-structural','bdd-dag-alu','bdd-dag-alu-shared','bdd-dag-alu-shared-dc')
MAX_NODES=100000
MAX_WORK=2000000
MAX_WIDTH=64
MAX_CONTROLS=3

class Manager:
    def __init__(self,order):
        order=tuple(order)
        if sorted(order)!=list(range(len(order))):raise ValueError('BDD order permutation')
        self.order=order;self.rank={v:i for i,v in enumerate(order)}
        self.nodes=[None,None];self.unique={};self.cache={};self.ite_cache={};self.remaining=MAX_WORK
    def charge(self,n=1):
        self.remaining-=n
        if self.remaining<0:raise Unsupported('source BDD work budget')
    def valid(self,n):return type(n) is int and 0<=n<len(self.nodes)
    def level(self,n):return len(self.order) if n<2 else self.rank[self.nodes[n][0]]
    def mk(self,v,l,h):
        self.charge()
        if v not in self.rank or not self.valid(l) or not self.valid(h):raise AssertionError('invalid source BDD node')
        if self.rank[v]>=min(self.level(l),self.level(h)):raise AssertionError('nonordered source BDD')
        if l==h:return l
        key=v,l,h
        if key not in self.unique:
            if len(self.nodes)>=MAX_NODES:raise Unsupported('source BDD node budget')
            self.unique[key]=len(self.nodes);self.nodes.append(key)
        return self.unique[key]
    def variable(self,v):return self.mk(v,0,1)
    def apply(self,op,a,b):
        self.charge()
        if not self.valid(a) or not self.valid(b):raise AssertionError('invalid BDD operand')
        if a>b:a,b=b,a # accepted operators are commutative
        if op==6:
            if a==0:return b
            if a==b:return 0
        elif op==8:
            if a==0:return 0
            if a==1:return b
            if a==b:return a
        elif op==14:
            if a==0:return b
            if a==1:return 1
            if a==b:return a
        else:raise ValueError('unsupported BDD operation')
        if a<2 and b<2:return (op>>(2*a+b))&1
        key=op,a,b
        if key in self.cache:return self.cache[key]
        level=min(self.level(a),self.level(b));v=self.order[level]
        def split(n):return self.nodes[n][1:] if self.level(n)==level else (n,n)
        al,ah=split(a);bl,bh=split(b)
        low=self.apply(op,al,bl);high=self.apply(op,ah,bh)
        n=self.mk(v,low,high);self.cache[key]=n;return n
    def ite(self,c,a,b):
        # Direct Shannon decomposition instead of synthesizing a mux from
        # three separate Boolean apply passes. Exact on all assignments.
        self.charge()
        if c==0:return b
        if c==1 or a==b:return a
        if a==1 and b==0:return c
        key=c,a,b
        if key in self.ite_cache:return self.ite_cache[key]
        level=min(self.level(c),self.level(a),self.level(b));v=self.order[level]
        def split(n):return self.nodes[n][1:] if self.level(n)==level else (n,n)
        cl,ch=split(c);al,ah=split(a);bl,bh=split(b)
        n=self.mk(v,self.ite(cl,al,bl),self.ite(ch,ah,bh));self.ite_cache[key]=n
        return n
    def xor(self,a,b):return self.apply(6,a,b)
    def mul(self,a,b):return self.apply(8,a,b)
    def cofactor(self,n,fixed,memo):
        self.charge()
        if n<2:return n
        if n in memo:return memo[n]
        v,l,h=self.nodes[n]
        ans=self.cofactor(h if fixed[v] else l,fixed,memo) if v in fixed else self.mk(v,self.cofactor(l,fixed,memo),self.cofactor(h,fixed,memo))
        memo[n]=ans;return ans
    def support(self,roots):
        seen=set();out=set();stack=list(roots)
        while stack:
            n=stack.pop()
            if n<2 or n in seen:continue
            seen.add(n);v,l,h=self.nodes[n];out.add(v);stack.extend((l,h))
        return out
    def evaluate(self,n,z):
        while n>=2:
            v,l,h=self.nodes[n];n=h if z>>v&1 else l
        return n

class BDDSource(SymbolicSource):
    def __init__(self,model,manager,*,direct_mux=False,direct_logic=False):
        super().__init__(model);self.anf=manager;self.direct_mux=direct_mux;self.direct_logic=direct_logic
    def constant(self,v):return int(bool(v))
    def variable(self,i):return self.anf.variable(i)
    def is_boolean(self,x):return self.anf.valid(x)
    def expr(self,e,env):
        # Avoid intermediate complement-of-XOR and XOR+AND expansion for
        # Boolean primitives. All use the canonical truth-table apply.
        # Keep legacy expression route for old persisted certificates.
        if self.direct_logic and isinstance(e,BinaryExpr) and e.op in ('=','==','!=','|'):
            self.anf.charge();a=self.expr(e.left,env);b=self.expr(e.right,env)
            if self.is_boolean(a) and self.is_boolean(b):
                if e.op=='!=':return self.anf.xor(a,b)
                if e.op=='|':return self.anf.apply(14,a,b)
                return self.anf.xor(self.anf.xor(a,b),1)
            if e.op in ('=','==','!='):
                v=self.eq(a,b);return self.anf.xor(v,1) if e.op=='!=' else v
            raise Unsupported('symbolic RTL Boolean or')
        return super().expr(e,env)
    def select(self,c,a,b):
        if c==0:return b
        if c==1:return a
        if self.direct_mux and self.is_boolean(a) and self.is_boolean(b):return self.anf.ite(c,a,b)
        return super().select(c,a,b)

def _inputs(sym,f,st,it):
    s,sl=sym.input(f.params[0].ty);x,il=sym.input(f.params[1].ty)
    if (sl,il,sym.bit)!=(st.leaves(),it.leaves(),st.width+it.width):raise AssertionError('source BDD layout')
    return s,x,sl,il

def _order(sw,iw,controls):
    ctl=set(controls)
    return tuple(controls)+tuple(j for i in range(max(sw,iw)) for j in ((i,) if i<sw else ())+((sw+i,) if i<iw else ()) if j not in ctl)

def bdd_planes(man,roots,assignments,used):
    """Exact Boolean Shannon mux across every original diagnostic lane."""
    all_lanes=(1<<len(assignments))-1
    inputs=[0]*len(man.order)
    for i,z in enumerate(assignments):
        if type(z) is not int or not 0<=z<1<<len(inputs):raise AssertionError('diagnostic input width')
        lane=1<<i
        while z:
            bit=z&-z;inputs[bit.bit_length()-1]|=lane;z^=bit
    values={0:0,1:all_lanes}
    for n in sorted(used):
        v,l,h=man.nodes[n];lo,hi=values[l],values[h]
        values[n]=lo^((lo^hi)&inputs[v])
    return tuple(values[r] for r in roots)

def diagnostic_lanes(man,roots,assignments,expected,used):
    # Scalar-expected compatibility/reference helper.
    if len(assignments)!=len(expected):raise AssertionError('diagnostic count')
    wanted=[0]*len(roots)
    for i,z in enumerate(expected):
        if type(z) is not int or not 0<=z<1<<len(roots):raise AssertionError('diagnostic value width')
        lane=1<<i
        while z:
            bit=z&-z;wanted[bit.bit_length()-1]|=lane;z^=bit
    if bdd_planes(man,roots,assignments,used)!=tuple(wanted):raise Unsupported('source BDD concrete diagnostic mismatch')

def compare_packed_diagnostics(model,function,sw,iw,man,roots,assignments,used):
    """Independent concrete evaluator returns planes directly. Preserve all
    points and output bits; return immutable planes for scalar sentinels."""
    from .verified_boolean_diagnostics import ConcreteLanes
    concrete=ConcreteLanes(model,assignments).planes(function,sw,iw)
    if bdd_planes(man,roots,assignments,used)!=concrete:raise Unsupported('source BDD concrete diagnostic mismatch')
    return concrete

def _source(model,function,*,memo_diagnostics=True,direct_mux=False,direct_logic=False,packed_diagnostics=False,allow_state_guards=False):
    f,st,it,rtl=lower_rtl(model,function);sw,iw=st.width,it.width
    # Derive the guard support using the independent source evaluator,
    # before building the full BDD. Data-dependent guards may still be
    # represented but are not admitted to ALU recognition.
    probe=SymbolicSource(model);s,x,_,_=_inputs(probe,f,st,it);env={f.params[0].name:s,f.params[1].name:x}
    support=0
    for g in f.guards:
        if g.condition is None:continue
        c=probe.expr(g.condition,env)
        if not probe.is_boolean(c):raise Unsupported('source BDD Boolean guard')
        for t in c:support|=t
    guard_bits=tuple(set_bits(support))
    if any(j>=sw+iw for j in guard_bits):raise Unsupported('source BDD guard layout')
    if allow_state_guards:
        # Guard support is not an eligibility assumption for arbitrary
        # Boolean state. Only small external supports are used to order the
        # BDD/diagnostics; actual per-vector proof checks all state valuations.
        external=tuple(j for j in guard_bits if j>=sw)
        controls=external if len(external)<=MAX_CONTROLS else ()
    else:
        controls=guard_bits
        if len(controls)>MAX_CONTROLS or any(j<sw for j in controls):raise Unsupported('bounded source BDD input-only guard support required')
    man=Manager(_order(sw,iw,controls));sym=BDDSource(model,man,direct_mux=direct_mux,direct_logic=direct_logic);s,x,sl,il=_inputs(sym,f,st,it)
    roots=tuple(sym.bits(sym.call(function,(s,x))))
    if len(roots)!=sw:raise AssertionError('source BDD output layout')
    # Only reachable source nodes emitted; remap IDs deterministically and
    # bind the raw canonical graph separately. No candidate family built yet.
    def var(j):return f'current_state[{j}]' if j<sw else f'inputs[{j-sw}]'
    used=set();stack=list(roots)
    while stack:
        n=stack.pop()
        if n<2 or n in used:continue
        used.add(n);_,l,h=man.nodes[n];stack.extend((l,h))
    remap={0:0,1:1};nodes=[]
    for n in sorted(used):
        v,l,h=man.nodes[n];remap[n]=len(nodes)+2;nodes.append((v,remap[l],remap[h]))
    refroots=tuple(remap[n] for n in roots)
    def node(n):return "1'b0" if n==0 else "1'b1" if n==1 else f'source_bdd_node_{n}'
    body=''.join(f'wire {node(i)} = {var(v)} ? {node(h)} : {node(l)};\n' for i,(v,l,h) in enumerate(nodes,2))
    body+=''.join(f'assign next_state[{i}] = {node(n)};\n' for i,n in enumerate(refroots))
    ref=render_source_reference(sw,iw,body)
    # Independent concrete source evaluator checks all controls, boundary
    # inputs, one-hot bits, and randomized data. This is diagnostic only;
    # actual implementation equivalence uses full SAT, not these samples.
    from .verified_boolean_concrete import MemoBooleanProgram
    p=MemoBooleanProgram(model,proof_diagnostics_batch=direct_mux) if memo_diagnostics else PureGlyphProgram(model)
    rng=random.Random(20270101)
    def mapping(t,z,off=0):
        if t==BOOL:return bool(z>>off&1)
        return {k:mapping(v,z,off+lo) for k,v,lo in t.fields}
    def flatten(t,x):
        if t==BOOL:return int(x)
        return sum(flatten(v,x[k])<<lo for k,v,lo in t.fields)
    mask=sum(1<<j for j in controls);checked=0;assignments=[]
    for k in range(1<<len(controls)):
        ctl=sum(1<<j for i,j in enumerate(controls) if k>>i&1)
        for z in [0,(1<<(sw+iw))-1,*[1<<j for j in range(sw+iw)],*[rng.getrandbits(sw+iw) for _ in range(32)]]:
            assignments.append((z&~mask)|ctl)
    if packed_diagnostics:
        concrete=compare_packed_diagnostics(model,function,sw,iw,man,roots,assignments,used)
        # Every point checked above with an independent lane-wise evaluator.
        # Also retain original PureGlyphProgram checks at all control edges and
        # fixed random/endpoints, ensuring the interpreter boundary agrees.
        stride=sw+iw+34;sentinels={k*stride+i for k in range(1<<len(controls)) for i in (0,1,2,stride-1)}
    else:concrete=None;sentinels=set(range(len(assignments)))
    if concrete is not None:
        for i in sorted(sentinels):
            z=assignments[i];actual=p.invoke(function,{f.params[0].name:mapping(st,z),f.params[1].name:mapping(it,z>>sw)})
            if sum(((b>>i)&1)<<j for j,b in enumerate(concrete))!=flatten(st,actual):raise Unsupported('concrete lane/original diagnostic mismatch')
        checked=len(assignments)
    else:
        for z in assignments:
            actual=p.invoke(function,{f.params[0].name:mapping(st,z),f.params[1].name:mapping(it,z>>sw)})
            value=flatten(st,actual);got=sum(man.evaluate(n,z)<<j for j,n in enumerate(roots))
            if got!=value:raise Unsupported('source BDD concrete diagnostic mismatch')
            checked+=1
    if memo_diagnostics:p.clear_diagnostic_batch()
    cert={'mode':MODE,'function':function,'source_sha256':digest(model.preprocess.source),'state_width':sw,'input_width':iw,'state_leaves':sl,'input_leaves':il,
          'controls':controls,'reference_bdd_order':man.order,'reference_bdd_nodes':tuple(nodes),'reference_bdd_roots':refroots,
          'source_bdd_created_nodes':len(man.nodes)-2,'diagnostic_points':checked,'rtl_sha256':digest(rtl),'reference_sha256':digest(ref),
          'proof_scope':'complete source Boolean decision diagram, independent mapped SAT, no physical timing'}
    if packed_diagnostics:cert['source_diagnostics']='concrete-lanes-v1';cert['scalar_diagnostic_points']=len(sentinels)
    if allow_state_guards:cert['state_guard_mode']='bounded-canonical-v1';cert['guard_support']=guard_bits
    return rtl,ref,cert,man,roots

def groups(leaves):
    # Every contiguous typed product subtree, including nested words.
    # Largest groups first; downstream matches are disjoint.
    parents={}
    for i,leaf in enumerate(leaves):
        for depth in range(len(leaf)):
            parents.setdefault(tuple(leaf[:depth]),[]).append(i)
    out=set()
    for ids in parents.values():
        w=len(ids)
        if 3<=w<=MAX_WIDTH and ids==list(range(ids[0],ids[0]+w)):out.add((ids[0],w))
    return tuple(sorted(out,key=lambda x:(-x[1],x[0])))

def family(man,pos,off,w,sw):
    carry=borrow=0;rows={k:[] for k in ('add','sub','hold','xor','and','or','input','zero')}
    for i in range(w):
        a=man.variable(pos+i);b=man.variable(sw+off+i);p=man.xor(a,b);ab=man.mul(a,b)
        for k,z in [('add',man.xor(p,carry)),('sub',man.xor(p,borrow)),('hold',a),('xor',p),('and',ab),('or',man.xor(p,ab)),('input',b),('zero',0)]:rows[k].append(z)
        if i+1<w:
            carry=man.xor(ab,man.mul(p,carry))
            borrow=man.xor(man.mul(man.xor(a,1),b),man.mul(man.xor(p,1),borrow))
    return {k:tuple(v) for k,v in rows.items()}

def discover(cert,man,roots,*,simulation=False):
    sw=cert['state_width'];controls=cert['controls'];plans=[];covered=set()
    if not (0 if simulation else 1)<=len(controls)<=2:return ()
    # All control valuations, exact canonical equality.
    tabs=[]
    for k in range(1<<len(controls)):
        fixed={j:bool(k>>i&1) for i,j in enumerate(controls)};memo={}
        tabs.append(tuple(man.cofactor(n,fixed,memo) for n in roots))
    for pos,w in groups(cert['state_leaves']):
        scope=set(range(pos,pos+w))
        if covered&scope:continue
        actual_support=man.support(n for tab in tabs for n in tab[pos:pos+w])
        for off,q in groups(cert['input_leaves']):
            if q!=w or any(sw+off<=j<sw+off+w for j in controls):continue
            # Exact add/sub uses all and only its two full operands across
            # control valuations. Preclude unrelated bit groups *before*
            # constructing a potentially exponential cross-pair BDD.
            if actual_support!=scope|set(range(sw+off,sw+off+w)):continue
            fam=family(man,pos,off,w,sw);ops=[]
            for t in tabs:
                matches=[k for k,v in fam.items() if v==t[pos:pos+w]]
                if len(matches)!=1:break
                ops.append(matches[0])
            if len(ops)==len(tabs) and (bool(set(ops)&{'add','sub','xor','and','or'}) if simulation else {'add','sub'}<=set(ops)):
                plans.append({'state_offset':pos,'input_offset':off,'width':w,'controls':tuple(j-sw for j in controls),'operations':tuple(ops)});covered.update(scope);break
    return tuple(plans)

def discover_semantic_vectors(cert,man,roots):
    """Discover controls from each candidate's exact output support, not
    top-level guard names. Every full vector is proved by all control
    cofactors; old-state control outside its own word is ineligible.
    """
    sw=cert['state_width'];plans=[];covered=set()
    for pos,w in groups(cert['state_leaves']):
        scope=set(range(pos,pos+w))
        if covered&scope:continue
        support=man.support(roots[pos:pos+w])
        for off,q in groups(cert['input_leaves']):
            if q!=w:continue
            operands=scope|set(range(sw+off,sw+off+w))
            if not operands<=support:continue
            extra=tuple(sorted(support-operands))
            if len(extra)>2 or any(j<sw for j in extra):continue
            fam=family(man,pos,off,w,sw);ops=[]
            for k in range(1<<len(extra)):
                fixed={j:bool(k>>i&1) for i,j in enumerate(extra)};memo={}
                actual=tuple(man.cofactor(n,fixed,memo) for n in roots[pos:pos+w])
                matches=[op for op,v in fam.items() if v==actual]
                if len(matches)!=1:break
                ops.append(matches[0])
            if len(ops)==1<<len(extra) and set(ops)&{'add','sub','xor','and','or'}:
                plans.append({'state_offset':pos,'input_offset':off,'width':w,'controls':tuple(j-sw for j in extra),'operations':tuple(ops)})
                covered.update(scope);break
    return tuple(plans)

def _candidate(rtl,ref,cert,label,plans):
    if label==LABELS[0]:return rtl,ref,{**cert,'strategy':label}
    if label not in LABELS or not plans:raise Unsupported('no exact source BDD conditional ALU')
    a,b,c=render_plans(rtl,ref,cert,label.replace('bdd','modular'),plans)
    return a,b,{**c,'mode':MODE,'strategy':label}

def _dag_candidate(model,function,rtl,ref,cert,label,plans):
    from .verified_rtl_source_gates import lower
    base,stamp=lower(model,function,rtl)
    c={**cert,**stamp,'rtl_sha256':digest(base)}
    a,b,z=_candidate(base,ref,c,label.replace('bdd-dag-','bdd-'),plans)
    return a,b,{**z,'strategy':label}

def prepare(model,function,label):
    rtl,ref,cert,man,roots=_source(model,function)
    plans=discover(cert,man,roots) if label not in (LABELS[0],DAG_LABELS[0]) else ()
    if label in DAG_LABELS:return _dag_candidate(model,function,rtl,ref,cert,label,plans)
    return _candidate(rtl,ref,cert,label,plans)

def candidate_portfolio(model,function):
    rtl,ref,cert,man,roots=_source(model,function)
    from .verified_rtl_source_gates import inline_cost,INLINE_EXPANSION_BUDGET
    cost=inline_cost(model,function);reject={}
    use_dag=cost>INLINE_EXPANSION_BUDGET
    labels=DAG_LABELS if use_dag else LABELS[:3]
    if use_dag:reject['source-inline-budget']=f'conservative source inline occurrence estimate {cost} > {INLINE_EXPANSION_BUDGET}; use shared structural gate lowering'
    try:plans=discover(cert,man,roots)
    except Unsupported:plans=()
    out={}
    for label in labels if plans else labels[:1]:
        out[label]=_dag_candidate(model,function,rtl,ref,cert,label,plans) if use_dag else _candidate(rtl,ref,cert,label,plans)
    return out,reject

def candidates(model,function):
    return candidate_portfolio(model,function)[0]
