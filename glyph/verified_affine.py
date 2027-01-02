"""Certified GF(2) affine transition and parity observation backend.

A pure Boolean transition is normalized to bounded canonical algebraic
normal form over GF(2). Automatically split nonlinear control inputs from
linear data inputs; specialize only the controls. The homogeneous state
appends the held data input and a constant 1.
No state-space enumeration or cycle length assumption is required.
"""
from dataclasses import dataclass
import hashlib,json,random
from .compiler import FunctionDecl,ProductDecl,SumDecl
from .pure_runtime import PureGlyphProgram
from .verified_finite import IR,B
from .verified_region import Unsupported,MAX_EVENTS,MAX_TICKS

MAX_STATE_BITS=63
MAX_INPUT_BITS=63
MAX_CONTROL_BITS=6
MAX_ANF_TERMS=4096
MAX_ANF_WORK=2_000_000
MAX_QUERIES=64

def affine_and(a,b,c):
    x,y=a&(c-1),b&(c-1)
    if not x:return b if a&c else 0
    if not y:return a if b&c else 0
    if x==y:return a if a==b else 0
    raise Unsupported('non-affine Boolean product')

def affine_eq(a,b,c):
    if type(a) is tuple and type(b) is tuple and len(a)==len(b):
        out=c
        for x,y in zip(a,b):out=affine_and(out,affine_eq(x,y,c),c)
        return out
    if type(a) is int and type(b) is int:return a^b^c
    raise Unsupported('non-Boolean affine equality')

def affine_eval(node,env,c):
    op,*a=node
    def ev(x):return affine_eval(x,env,c)
    if op=='const':
        if type(a[0]) is not bool:raise Unsupported('Boolean constant required')
        return c if a[0] else 0
    if op=='param':return env[a[0]]
    if op=='field':return ev(a[0])[a[1]]
    if op=='product':return tuple(ev(v) for v in a)
    if op=='not':return ev(a[0])^c
    if op=='and':
        x=ev(a[0])
        return 0 if x==0 else affine_and(x,ev(a[1]),c)
    if op=='or':
        x=ev(a[0])
        if x==c:return c
        y=ev(a[1]);return x^y^affine_and(x,y,c)
    if op in ('eq','ne'):
        out=affine_eq(ev(a[0]),ev(a[1]),c)
        return out if op=='eq' else out^c
    if op=='ite':
        x=ev(a[0])
        if x==0:return ev(a[2])
        if x==c:return ev(a[1])
        y,z=ev(a[1]),ev(a[2])
        return z^affine_and(x,y^z,c)
    raise Unsupported('unsupported affine node')

class ANF:
    """Canonical multilinear Boolean polynomial: monomial bit masks over GF(2)."""
    def __init__(self):self.remaining=MAX_ANF_WORK
    def charge(self,n=1):
        self.remaining-=n
        if self.remaining<0:raise Unsupported('ANF normalization work budget')
    def bounded(self,p):
        if len(p)>MAX_ANF_TERMS:raise Unsupported('ANF term budget')
        return frozenset(p)
    def xor(self,a,b):
        self.charge(len(a)+len(b));return self.bounded(a^b)
    def mul(self,a,b):
        if not a or not b:return frozenset()
        if a==frozenset({0}):return b
        if b==frozenset({0}):return a
        if a==b:return a # every Boolean polynomial is idempotent
        self.charge(len(a)*len(b));out=set()
        for x in a:
            for y in b:
                z=x|y
                if z in out:out.remove(z)
                else:out.add(z)
                if len(out)>MAX_ANF_TERMS:raise Unsupported('ANF product term budget')
        return frozenset(out)
    def eq(self,a,b):
        if type(a) is tuple and type(b) is tuple and len(a)==len(b):
            out=frozenset({0})
            for x,y in zip(a,b):out=self.mul(out,self.eq(x,y))
            return out
        if type(a) is frozenset and type(b) is frozenset:return self.xor(self.xor(a,b),frozenset({0}))
        raise Unsupported('Boolean ANF equality')
    def eval(self,node,env):
        self.charge();op,*a=node;one=frozenset({0});zero=frozenset()
        def ev(x):return self.eval(x,env)
        if op=='const':
            if type(a[0]) is not bool:raise Unsupported('Boolean constant required')
            return one if a[0] else zero
        if op=='param':return env[a[0]]
        if op=='field':return ev(a[0])[a[1]]
        if op=='product':return tuple(ev(v) for v in a)
        if op=='not':return self.xor(ev(a[0]),one)
        if op=='and':
            x=ev(a[0]);return zero if not x else self.mul(x,ev(a[1]))
        if op=='or':
            x=ev(a[0])
            if x==one:return one
            y=ev(a[1]);return self.xor(self.xor(x,y),self.mul(x,y))
        if op in ('eq','ne'):
            out=self.eq(ev(a[0]),ev(a[1]));return out if op=='eq' else self.xor(out,one)
        if op=='ite':
            x=ev(a[0])
            if not x:return ev(a[2])
            if x==one:return ev(a[1])
            y,z=ev(a[1]),ev(a[2]);return self.xor(z,self.mul(x,self.xor(y,z)))
        raise Unsupported('unsupported ANF node')

def set_bits(v):
    while v:
        bit=v&-v;yield bit.bit_length()-1;v^=bit

def partition_inputs(polys,n,m):
    """Minimum bounded control cover for an exact symbolic affine residual.

    Canonical ANF with >=2 state variables has a nonzero nonlinear-state
    coefficient for some input, hence cannot be affine for all inputs.
    With one state variable every other variable in the monomial must
    be fixed. For input-only monomials, unfixed data bits cannot co-occur:
    construct a conflict graph and solve a bounded vertex cover exactly.
    """
    state_mask=(1<<n)-1;forced=0;edges=set()
    for row in polys:
        for term in row:
            s=(term&state_mask).bit_count();inputs=term>>n
            if s>=2:raise Unsupported('non-affine state dependence in canonical ANF')
            if s==1:forced|=inputs
            else:
                p=tuple(set_bits(inputs))
                for j,a in enumerate(p):
                    for b in p[j+1:]:edges.add((a,b))
    if forced.bit_count()>MAX_CONTROL_BITS:raise Unsupported('forced affine control budget')
    remaining=tuple(sorted((a,b) for a,b in edges if not forced&((1<<a)|(1<<b))))
    def cover(es,left):
        if not es:return 0
        if not left:return None
        # Branch on a high-degree endpoint pair; deterministic tie-break.
        degrees={}
        for a,b in es:degrees[a]=degrees.get(a,0)+1;degrees[b]=degrees.get(b,0)+1
        a,b=max(es,key=lambda e:(degrees[e[0]]+degrees[e[1]],-e[0],-e[1]))
        for v in sorted((a,b),key=lambda x:(-degrees[x],x)):
            sub=cover(tuple(e for e in es if v not in e),left-1)
            if sub is not None:return sub|(1<<v)
        return None
    extra=None
    for k in range(MAX_CONTROL_BITS-forced.bit_count()+1):
        extra=cover(remaining,k)
        if extra is not None:break
    if extra is None:raise Unsupported('affine control conflict-cover budget')
    chosen=forced|extra
    return tuple(set_bits(chosen)),tuple(j for j in range(m) if not chosen>>j&1)

def apply(columns,z):
    out=0
    while z:
        bit=z&-z;out^=columns[bit.bit_length()-1];z^=bit
    return out

def square(columns):return tuple(apply(columns,x) for x in columns)

def jump(columns,z,n):
    while n:
        if n&1:z=apply(columns,z)
        n>>=1
        if n:columns=square(columns)
    return z

MAX_POWER_CACHE_COLUMNS=262144
def jump_cached(columns,z,n,cache):
    """Reuse exact squared matrices across different state vectors."""
    if cache is None or n==0:return jump(columns,z,n)
    depth=n.bit_length();powers=cache.get(columns);old=0 if powers is None else len(powers)
    if old<depth:
        if sum(len(k)*len(v) for k,v in cache.items())+(depth-old)*len(columns)>MAX_POWER_CACHE_COLUMNS:
            return jump(columns,z,n)
        if powers is None:powers=[columns]
        while len(powers)<depth:powers.append(square(powers[-1]))
        cache[columns]=powers
    for j in set_bits(n):z=apply(powers[j],z)
    return z

def row_annihilator(columns,mask,n):
    """Exact first linear dependence of l, lA, ... over GF(2).

    Keep the coefficient polynomial with each elimination pivot. Verify
    the resulting relation on the independently retained raw Krylov rows.
    Multiplication by (t+1) annihilates the same functional on the
    held-data homogeneous lift, so degree(q)+1 samples suffice.
    """
    basis={};rows=[];row=mask
    for k in range(n+1):
        rows.append(row);r=row;coeff=1<<k
        while r:
            pivot=r.bit_length()-1
            if pivot not in basis:break
            t,p=basis[pivot];r^=t;coeff^=p
        if not r:
            check=0
            for j in set_bits(coeff):check^=rows[j]
            if check or coeff.bit_length()!=k+1:raise AssertionError('query Krylov annihilator')
            return coeff
        basis[r.bit_length()-1]=(r,coeff)
        row=sum(1<<j for j in range(n) if (row&columns[j]).bit_count()&1)
    raise AssertionError('query vector space dimension')

@dataclass(frozen=True)
class ParityQuery:
    name:str;mask:int;value:bool
    def spec(self,p):
        return {'name':self.name,'fields':[k for i,(k,_) in enumerate(p.state.fields) if self.mask>>i&1],'value':self.value}

@dataclass(frozen=True)
class Plan:
    function:str;state:object;input:object;columns:tuple;sha:str;queries:tuple;controls:tuple;data:tuple;anf_rows:tuple;query_recurrences:tuple
    @property
    def const(self):return 1<<(len(self.state.fields)+len(self.data))
    @property
    def state_limit(self):return 1<<len(self.state.fields)
    @property
    def dimension(self):return len(self.state.fields)+len(self.data)+1
    def mode(self,u):return sum(((u>>k)&1)<<i for i,k in enumerate(self.controls))
    def augmented(self,x,u):return (x&(self.state_limit-1))|self.const|sum(((u>>k)&1)<<(len(self.state.fields)+i) for i,k in enumerate(self.data))
    def certificate(self):
        return {'mode':'verified_affine_gf2_v2','function':self.function,'source_sha256':self.sha,
                'state_fields':[k for k,_ in self.state.fields],'input_fields':[k for k,_ in self.input.fields],
                'control_positions':self.controls,'data_positions':self.data,'anf_rows':self.anf_rows,'columns':self.columns,'queries':[q.spec(self) for q in self.queries],
                'query_recurrences':self.query_recurrences,'observation':'inclusive_first_hit_and_first_miss_krylov_bound'}

def pack(t,v):
    return sum((1<<i) for i,x in enumerate(t.value(v)) if x)

def unpack(t,v):return {k:bool(v>>i&1) for i,(k,_) in enumerate(t.fields)}

def parse_queries(st,queries):
    if type(queries) not in (tuple,list) or len(queries)>MAX_QUERIES:raise Unsupported('parity query budget')
    bits={k:1<<i for i,(k,_) in enumerate(st.fields)};seen=set();out=[]
    for q in queries:
        if (type(q) is not dict or set(q)!={'name','fields','value'} or type(q['name']) is not str or not q['name'] or len(q['name'])>128 or q['name'] in seen or type(q['value']) is not bool or type(q['fields']) is not list or not q['fields'] or any(type(k) is not str or k not in bits for k in q['fields']) or len(set(q['fields']))!=len(q['fields'])):
            raise Unsupported('invalid parity query')
        seen.add(q['name']);out.append(ParityQuery(q['name'],sum(bits[k] for k in q['fields']),q['value']))
    return tuple(out)

def normalize_boolean(model,function,*,wide=False):
    """Canonical source ANF before control partitioning; supports joint wire proofs."""
    ds=model.program.declarations;fs=[d for d in ds if isinstance(d,FunctionDecl) and d.name==function]
    if (len(fs)!=1 or model.specs or model.systems or model.inline_effects or model.opaques or model.blocks or model.lambdas or any(not isinstance(d,(FunctionDecl,ProductDecl,SumDecl)) for d in ds)):
        raise Unsupported('pure standalone function')
    f=fs[0]
    if len(f.params)!=2:raise Unsupported('two arguments')
    ir=IR(model);sn,inn=(q.name for q in f.params);st,it=(ir.ty(q.ty) for q in f.params)
    if (sn==inn or {sn,inn}&set(ir.variants) or st.kind!='product' or it.kind!='product' or ir.ty(f.return_type)!=st or
        not 1<=len(st.fields)<=(128 if wide else MAX_STATE_BITS) or not 1<=len(it.fields)<=(128 if wide else MAX_INPUT_BITS) or any(t!=B for _,t in (*st.fields,*it.fields))):
        raise Unsupported('flat Boolean products; normalization width budget')
    def projection(e):
        t,x=ir.lower(e,{sn:st,inn:it})
        if t!=st:raise Unsupported('result type')
        if x[0]=='product':return x[1:]
        if x[0]=='param':return tuple(('field',x,j) for j in range(len(st.fields)))
        raise Unsupported('projectable result')
    if f.expression is not None and not f.guards:expr=projection(f.expression)
    else:
        if not f.guards or f.guards[-1].condition is not None or any(g.condition is None for g in f.guards[:-1]):raise Unsupported('final default')
        expr=projection(f.guards[-1].value)
        for g in reversed(f.guards[:-1]):
            t,cond=ir.lower(g.condition,{sn:st,inn:it})
            if t!=B:raise Unsupported('guard type')
            expr=tuple(a if a==b else ('ite',cond,a,b) for a,b in zip(projection(g.value),expr))
    n=len(st.fields);m=len(it.fields)
    normal=ANF();env={sn:tuple(frozenset({1<<i}) for i in range(n)),inn:tuple(frozenset({1<<(n+j)}) for j in range(m))}
    polys=tuple(normal.eval(x,env) for x in expr)
    if any(type(x) is not frozenset for x in polys) or sum(map(len,polys))>32768:raise Unsupported('ANF result budget')
    return f,st,it,polys

def build_affine_from_anf(model,function,st,it,polys,queries,reference,*,reference_batch=None):
    """Lower a source-certified ANF; reference(x,u) checks original-source results.
    Caller must establish ANF semantics structurally; basis diagnostics
    alone do not prove an arbitrary Boolean function is affine.
    """
    n=len(st.fields);m=len(it.fields);matrices=[]
    if not 1<=n<=MAX_STATE_BITS or not 0<=m<=MAX_INPUT_BITS or len(polys)!=n or any(type(r) is not frozenset or any(type(t) is not int or not 0<=t<1<<(n+m) for t in r) for r in polys) or sum(map(len,polys))>32768:
        raise Unsupported('composed ANF dimensions/budget')
    controls,data=partition_inputs(polys,n,m);d=n+len(data)+1;c=1<<(d-1);parsed_queries=parse_queries(st,queries);recurrences=[]
    ctrl_mask=sum(1<<(n+j) for j in controls)
    renumber={1<<i:1<<i for i in range(n)}
    renumber.update({1<<(n+j):1<<(n+k) for k,j in enumerate(data)})
    rng=random.Random(20270101)
    samples=tuple(dict.fromkeys([0,c-1,*[1<<i for i in range(d-1)],*[rng.randrange(c) for _ in range(8)]]))
    def digits(v,width):return tuple(bool(v>>i&1) for i in range(width))
    assignments=[];lane_words=None
    if reference_batch is not None:
        for mode in range(1<<len(controls)):
            ctrl_bits=sum(((mode>>i)&1)<<j for i,j in enumerate(controls))
            assignments.extend((z&((1<<n)-1),ctrl_bits|sum(((z>>(n+i))&1)<<j for i,j in enumerate(data))) for z in samples)
        lane_words=reference_batch(assignments)
        if lane_words is not None and (len(lane_words)!=len(assignments) or any(type(x) is not int or not 0<=x<1<<n for x in lane_words)):
            raise Unsupported('independent affine lane reference shape mismatch')
    for mode in range(1<<len(controls)):
        ctrl_bits=sum(((mode>>i)&1)<<j for i,j in enumerate(controls));zeros=ctrl_mask&~(ctrl_bits<<n)
        rows=[]
        for poly in polys:
            row=0
            for term in poly:
                if term&zeros:continue
                residual=term&~ctrl_mask
                if residual==0:row^=c
                elif residual in renumber:row^=renumber[residual]
                else:raise AssertionError('control cover left nonlinear residual')
            rows.append(row)
        # Held data input bits are augmented state dimensions, unchanged
        # by the transition. They are explicitly replaced at event boundaries.
        rows.extend(1<<(n+i) for i in range(len(data)));rows.append(c)
        cols=tuple(sum(1<<i for i,row in enumerate(rows) if row>>j&1) for j in range(d))
        held_mask=((1<<len(data))-1)<<n|c
        for j,col in enumerate(cols):
            if col&held_mask!=((1<<j)&held_mask):raise AssertionError('augmented invariant')
        # Independent ordinary source diagnostic on the entire joint
        # state/data basis, fixed controls, all ones and random samples.
        for i,z in enumerate(samples):
            x=z&((1<<n)-1);u=ctrl_bits|sum(((z>>(n+i))&1)<<j for i,j in enumerate(data))
            if lane_words is None:
                got=reference(digits(x,n),digits(u,m))
                if len(got)!=n or any(type(v) is not bool for v in got):raise Unsupported('independent affine reference shape mismatch')
                word=sum(1<<i for i,v in enumerate(got) if v is True)
            else:word=lane_words[mode*len(samples)+i]
            expected=c|(z&held_mask)|word
            if apply(cols,z|c)!=expected:raise Unsupported('independent affine reference mismatch')
        matrices.append(cols);recurrences.append(tuple(row_annihilator(cols,q.mask,n) for q in parsed_queries))
    return Plan(function,st,it,tuple(matrices),hashlib.sha256(model.preprocess.source.encode()).hexdigest(),parsed_queries,controls,data,tuple(tuple(sorted(r)) for r in polys),tuple(recurrences))

def prepare_affine(model,function,queries=(),*,diagnostics='scalar'):
    f,st,it,polys=normalize_boolean(model,function)
    sn,inn=(q.name for q in f.params);ref=PureGlyphProgram(model)
    def reference(x,u):
        return tuple(v for _,v in ref.invoke(function,{sn:st.ref(x),inn:it.ref(u)}).fields)
    if diagnostics not in ('scalar','lanes'):raise ValueError('affine diagnostic mode')
    def lanes(assignments):
        from .verified_boolean_diagnostics import ConcreteLanes
        n,m=len(st.fields),len(it.fields)
        try:return ConcreteLanes(model,[x|(u<<n) for x,u in assignments]).results(function,n,m)
        except Unsupported:return None # unsupported AST only; comparison mismatches remain fatal
    return build_affine_from_anf(model,function,st,it,polys,queries,reference,reference_batch=lanes if diagnostics=='lanes' else None)

def verify_affine(model,payload):
    if type(payload) is not dict or type(payload.get('function')) is not str:raise Unsupported('bad certificate')
    p=prepare_affine(model,payload['function'],payload.get('queries',()))
    canon=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canon(p.certificate())!=canon(payload):raise Unsupported('certificate mismatch')
    return p

def observe_affine(p,state,input_,ticks,events,*,engine='jump',power_cache=None):
    if type(ticks) is not int or not 0<=ticks<=MAX_TICKS or engine not in ('jump','tick'):raise ValueError('invalid horizon or engine')
    u=pack(p.input,input_);z=p.augmented(pack(p.state,state),u);cursor=0
    result={q.name:{'first_hit':None,'first_miss':None} for q in p.queries}
    def sample(v,t):
        for q in p.queries:
            hit=bool((v&q.mask).bit_count()&1)==q.value;k='first_hit' if hit else 'first_miss'
            if result[q.name][k] is None:result[q.name][k]=t
    sample(z,0)
    def segment(end):
        nonlocal cursor,z
        count=end-cursor
        if not count:return
        mat=p.columns[p.mode(u)]
        if engine=='tick':
            for j in range(1,count+1):z=apply(mat,z);sample(z,cursor+j)
        else:
            v=z;checked=0;limit=min(count,max((r.bit_length() for q,r in zip(p.queries,p.query_recurrences[p.mode(u)]) if None in result[q.name].values()),default=0))
            while checked<limit and any(None in r.values() for r in result.values()):
                checked+=1;v=apply(mat,v);sample(v,cursor+checked)
            # If a linear functional is constant over degree(q)+1
            # successive samples, its verified Krylov relation times
            # (t+1) on the held-input lift proves the remaining samples.
            z=jump_cached(mat,v,count-checked,power_cache)
        cursor=end
    last=-1
    for i,(t,x) in enumerate(events):
        if i>=MAX_EVENTS or type(t) is not int or not last<t<ticks:raise ValueError('invalid event')
        v=pack(p.input,x)
        if v!=u:segment(t);u=v;z=p.augmented(z,u)
        last=t
    segment(ticks)
    return {'last_state':unpack(p.state,z),'queries':result}
