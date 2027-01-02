"""Recovered finite-product factorization and exact periodic observation.

Typed state/input projection proves closed components before local enumeration.
Never enumerates the whole Cartesian product of independent state/input fields.
"""
from dataclasses import dataclass
from itertools import product
from math import prod,gcd
import hashlib,json
from .compiler import FunctionDecl,ProductDecl,SumDecl,CallExpr,NameExpr,FieldExpr,BinaryExpr,UnaryExpr,BoolExpr
from .pure_runtime import PureGlyphProgram,ProductValue,VariantValue
from .verified_region import Unsupported,MAX_EVENTS,MAX_TICKS
@dataclass(frozen=True)
class Type:
    name:str;kind:str;variants:tuple=();fields:tuple=()
    @property
    def size(self):
        return 2 if self.kind=='bool' else len(self.variants) if self.kind=='enum' else prod(t.size for _,t in self.fields)
    def domain(self):
        if self.kind=='bool':return (False,True)
        if self.kind=='enum':return self.variants
        return tuple(product(*(t.domain() for _,t in self.fields)))
    def value(self,v):
        if self.kind=='bool' and type(v) is bool:return v
        if self.kind=='enum' and type(v) is str and v in self.variants:return v
        if self.kind=='product' and type(v) is dict and set(v)=={n for n,_ in self.fields}:return tuple(t.value(v[n]) for n,t in self.fields)
        raise ValueError('invalid typed finite value')
    def ref(self,v):
        if self.kind=='bool':return v
        if self.kind=='enum':return VariantValue(self.name,v)
        return ProductValue(self.name,tuple((n,t.ref(x)) for (n,t),x in zip(self.fields,v)))
B=Type('B','bool')
class IR:
    def __init__(self,model):
        self.types={d.name:d for d in model.program.declarations if isinstance(d,(ProductDecl,SumDecl))}
        self.variants={};self.ambiguous=set();self.cache={}
        for d in self.types.values():
            if isinstance(d,SumDecl):
                for v in d.variants:
                    if v.name in self.variants:self.ambiguous.add(v.name)
                    self.variants[v.name]=d.name
    def ty(self,ref):
        if ref.args:raise Unsupported('generic type')
        name=ref.name
        if name in ('B','bool') and name not in self.types:return B
        if name in self.cache:return self.cache[name]
        d=self.types.get(name)
        if isinstance(d,SumDecl):
            if not d.variants or len(d.variants)>256 or any(v.fields or v.tuple_types or v.name in self.ambiguous for v in d.variants):raise Unsupported('nullary unique enum required')
            t=Type(name,'enum',tuple(v.name for v in d.variants))
        elif isinstance(d,ProductDecl):
            if not 1<=len(d.fields)<=128 or len({f.name for f in d.fields})!=len(d.fields) or any(isinstance(self.types.get(f.ty.name),ProductDecl) for f in d.fields):raise Unsupported('flat product required')
            t=Type(name,'product',fields=tuple((f.name,self.ty(f.ty)) for f in d.fields))
        else:raise Unsupported('unsupported finite type')
        self.cache[name]=t;return t
    def lower(self,e,env):
        if isinstance(e,NameExpr):
            if e.name in env:return env[e.name],('param',e.name)
            if e.name in self.variants and e.name not in self.ambiguous:
                from .compiler import TypeRef
                return self.ty(TypeRef(self.variants[e.name])),('const',e.name)
        if isinstance(e,BoolExpr):return B,('const',e.value)
        if isinstance(e,FieldExpr):
            t,x=self.lower(e.base,env)
            for i,(n,ty) in enumerate(t.fields):
                if n==e.field:return ty,('field',x,i)
        if isinstance(e,UnaryExpr) and e.op=='!':
            t,x=self.lower(e.expr,env)
            if t==B:return B,('not',x)
        if isinstance(e,BinaryExpr):
            lt,l=self.lower(e.left,env);rt,r=self.lower(e.right,env)
            if lt==rt and e.op in ('=','==','!='):return B,('ne' if e.op=='!=' else 'eq',l,r)
            if lt==rt==B and e.op in ('&','|'):return B,('and' if e.op=='&' else 'or',l,r)
        if isinstance(e,CallExpr) and isinstance(e.callee,NameExpr) and isinstance(self.types.get(e.callee.name),ProductDecl):
            from .compiler import TypeRef
            t=self.ty(TypeRef(e.callee.name));args=[self.lower(x,env) for x in e.args]
            if tuple(ty for ty,_ in args)==tuple(ty for _,ty in t.fields):return t,('product',*(x for _,x in args))
        raise Unsupported('unsupported finite expression')
def eval_(x,env):
    op,*a=x
    if op=='const':return a[0]
    if op=='param':return env[a[0]]
    if op=='field':return eval_(a[0],env)[a[1]]
    if op=='product':return tuple(eval_(v,env) for v in a)
    if op=='not':return not eval_(a[0],env)
    if op=='and':return eval_(a[0],env) and eval_(a[1],env)
    if op=='or':return eval_(a[0],env) or eval_(a[1],env)
    if op=='eq':return eval_(a[0],env)==eval_(a[1],env)
    if op=='ne':return eval_(a[0],env)!=eval_(a[1],env)
    if op=='ite':return eval_(a[1] if eval_(a[0],env) else a[2],env)
    raise AssertionError('unknown node')
def deps(x,name,width):
    op,*a=x
    if op=='const':return frozenset()
    if op=='param':return frozenset(range(width)) if a[0]==name else frozenset()
    if op=='field':return frozenset((a[1],)) if a[0]==('param',name) else deps(a[0],name,width)
    if op in ('product','not','and','or','eq','ne','ite'):return frozenset().union(*(deps(y,name,width) for y in a))
    raise AssertionError('unknown dependency')
def groups(ds):
    graph=[set(v)|{i} for i,v in enumerate(ds)]
    for i,v in enumerate(ds):
        for j in v:graph[j].add(i)
    todo=set(range(len(ds)));result=[]
    while todo:
        v=min(todo);seen={v};q=[v]
        while q:
            for j in graph[q.pop()]-seen:seen.add(j);q.append(j)
        if not all(ds[i]<=seen for i in seen):raise AssertionError('not closed')
        todo-=seen;result.append(tuple(sorted(seen)))
    return tuple(result)

def maximal_closed_projections(ds):
    """Maximal directed ancestor closures of the state dependency DAG.

    Closure(s) contains s and every recursively read state field. Fields
    in a strongly connected component necessarily share the same closure.
    Distinct maximal closures can overlap on shared ancestors; projection
    remains closed and deterministic. Every field belongs to a closure.
    """
    closures=set()
    for i in range(len(ds)):
        seen={i};todo=[i]
        while todo:
            new=set(ds[todo.pop()])-seen;seen.update(new);todo.extend(new)
        closures.add(frozenset(seen))
    maximal=[g for g in closures if not any(g<h for h in closures)]
    result=tuple(sorted(tuple(sorted(g)) for g in maximal))
    if set().union(*(set(g) for g in result))!=set(range(len(ds))) or any(not all(ds[i]<=set(g) for i in g) for g in result):
        raise AssertionError('nonclosed ancestor projection')
    return result

@dataclass(frozen=True)
class Orbit:
    path:tuple;mu:int
    @property
    def period(self):return len(self.path)-self.mu
    def at(self,n):return self.path[n if n<self.mu else self.mu+(n-self.mu)%self.period]
def orbit(row,s):
    seen={};path=[];x=s
    while x not in seen:
        seen[x]=len(path);path.append(x);x=row[x]
    w=Orbit(tuple(path),seen[x])
    if path[0]!=s or len(set(path))!=len(path) or any(row[a]!=b for a,b in zip(path,path[1:])) or row[path[-1]]!=path[w.mu]:raise AssertionError('orbit proof')
    return w
@dataclass(frozen=True)
class Factor:
    fields:tuple;inputs:tuple;states:tuple;input_values:tuple;table:tuple;orbits:tuple;owned:tuple=()
    @property
    def owned_fields(self):return self.owned or self.fields
    @property
    def owned_positions(self):return tuple(j for j,i in enumerate(self.fields) if i in self.owned_fields)
@dataclass(frozen=True)
class JointQuery:
    name:str;terms:tuple # (factor index, field position in factor, typed value)
    def spec(self,p):
        return {'name':self.name,'terms':[{'field':p.state.fields[p.factors[g].fields[j]][0],'value':v} for g,j,v in self.terms]}

@dataclass(frozen=True)
class Plan:
    function:str;state:Type;input:Type;state_deps:tuple;input_deps:tuple;factors:tuple;sha:str;queries:tuple=()
    def certificate(self):
        result={'mode':'verified_finite_product_v1','function':self.function,'source_sha256':self.sha,
                'state_domain':self.state.size,'input_domain':self.input.size,
                'state_deps':[sorted(x) for x in self.state_deps],'input_deps':[sorted(x) for x in self.input_deps],
                'factors':[{'fields':f.fields,'inputs':f.inputs,'states':f.states,'input_values':f.input_values,'table':f.table,
                            'orbits':[[vars(w) for w in row] for row in f.orbits],**({'owned_fields':f.owned_fields} if f.owned_fields!=f.fields else {})} for f in self.factors]}
        if self.queries:result['queries']=[q.spec(self) for q in self.queries]
        return result

def parse_joint_specs(st,factors,specs):
    if type(specs) not in (tuple,list) or len(specs)>16:raise Unsupported('joint query budget')
    fields={n:(i,t) for i,(n,t) in enumerate(st.fields)};seen=set();queries=[]
    locations={f.fields[j]:(g,j) for g,f in enumerate(factors) for j in f.owned_positions}
    for q in specs:
        if type(q) is not dict or set(q)!={'name','terms'} or type(q['name']) is not str or not q['name'] or len(q['name'])>128 or q['name'] in seen or type(q['terms']) is not list or len(q['terms'])!=2:raise Unsupported('invalid pair query')
        seen.add(q['name']);terms=[]
        for t in q['terms']:
            if type(t) is not dict or set(t)!={'field','value'} or type(t['field']) is not str or t['field'] not in fields:raise Unsupported('invalid pair term')
            i,ty=fields[t['field']];g,j=locations[i]
            try:v=ty.value(t['value'])
            except ValueError as e:raise Unsupported('invalid pair value') from e
            terms.append((g,j,v))
        if terms[0][:2]==terms[1][:2]:raise Unsupported('pair requires distinct fields')
        queries.append(JointQuery(q['name'],tuple(terms)))
    return tuple(queries)

def prepare_finite(model,function,queries=(),*,memo_reference=None):
    ds=model.program.declarations;fs=[d for d in ds if isinstance(d,FunctionDecl) and d.name==function]
    if (len(fs)!=1 or model.specs or model.systems or model.inline_effects or model.opaques or model.blocks or model.lambdas or any(not isinstance(d,(FunctionDecl,ProductDecl,SumDecl)) for d in ds)):
        raise Unsupported('pure standalone function')
    f=fs[0]
    if len(f.params)!=2:raise Unsupported('two arguments')
    ir=IR(model);sn,inn=(q.name for q in f.params);st,it=(ir.ty(q.ty) for q in f.params)
    if sn==inn or {sn,inn}&set(ir.variants) or st.kind!='product' or it.kind!='product' or ir.ty(f.return_type)!=st:raise Unsupported('flat product argument and result')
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
    sd=tuple(deps(x,sn,len(st.fields)) for x in expr);id_=tuple(deps(x,inn,len(it.fields)) for x in expr)
    sa=[t.domain() for _,t in st.fields];ia=[t.domain() for _,t in it.fields];base_s=[x[0] for x in sa];base_i=[x[0] for x in ia]
    factors=[];work=paths=0
    def cost(group):
        uses=set().union(*(id_[i] for i in group))
        return prod(len(sa[i]) for i in group),prod(len(ia[i]) for i in uses)
    def met_budget(layout):
        return all(max(cost(g))<=256 for g in layout) and sum(prod(cost(g)) for g in layout)<=4096
    layout=groups(sd)
    # Preserve the original smaller disjoint backend whenever admitted.
    # For a large undirected component, try maximal directed ancestor
    # closures. Each may duplicate a common controller, but is closed.
    if not met_budget(layout):layout=maximal_closed_projections(sd)
    if not met_budget(layout):raise Unsupported('local enumeration budget including directed closures')
    # Memoization is selected only for overlapping layouts by default;
    # disjoint workloads keep the ordinary full diagnostic path.
    if memo_reference is None:memo_reference=sum(map(len,layout))>len(st.fields)
    if memo_reference:
        from .verified_finite_reference import MemoizedFiniteReference
        ref=MemoizedFiniteReference(model,f)
    else:ref=PureGlyphProgram(model)
    owned=set()
    for group in layout:
        if not all(sd[i]<=set(group) for i in group):raise AssertionError('projection not closed')
        owners=tuple(i for i in group if i not in owned);owned.update(group)
        if not owners:raise AssertionError('duplicate projection ownership')
        uses=tuple(sorted(set().union(*(id_[i] for i in group))))
        ns=prod(len(sa[i]) for i in group);ni=prod(len(ia[i]) for i in uses);work+=ns*ni
        if max(ns,ni)>256 or work>4096:raise Unsupported('local enumeration budget')
        states=tuple(product(*(sa[i] for i in group)));inputs=tuple(product(*(ia[i] for i in uses)));lookup={v:i for i,v in enumerate(states)}
        tables=[];orbits=[]
        for iv in inputs:
            full_i=base_i.copy()
            for i,v in zip(uses,iv):full_i[i]=v
            row=[]
            for sv in states:
                full_s=base_s.copy()
                for i,v in zip(group,sv):full_s[i]=v
                ctx={sn:tuple(full_s),inn:tuple(full_i)}
                out=tuple(eval_(expr[i],ctx) for i in group)
                expected=ref.invoke(function,{sn:st.ref(ctx[sn]),inn:it.ref(ctx[inn])})
                if out not in lookup or tuple(expected.fields[i][1] for i in group)!=tuple(st.fields[j][1].ref(v) for j,v in zip(group,out)):raise Unsupported('independent local reference mismatch')
                row.append(lookup[out])
            row=tuple(row);ws=tuple(orbit(row,j) for j in range(ns));paths+=sum(len(w.path) for w in ws)
            if paths>1_048_576:raise Unsupported('orbit path budget')
            tables.append(row);orbits.append(ws)
        factors.append(Factor(group,uses,states,inputs,tuple(tables),tuple(orbits),owners if owners!=group else ()))
    if owned!=set(range(len(st.fields))):raise AssertionError('projection ownership coverage')
    return Plan(function,st,it,sd,id_,tuple(factors),hashlib.sha256(model.preprocess.source.encode()).hexdigest(),parse_joint_specs(st,factors,queries))
def verify_finite(model,payload):
    if type(payload) is not dict or type(payload.get('function')) is not str:raise Unsupported('bad certificate')
    p=prepare_finite(model,payload['function'],payload.get('queries',()));canon=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canon(p.certificate())!=canon(payload):raise Unsupported('certificate mismatch')
    return p
def pair_hits(factors,terms,orbits,n):
    """Exact intersection of two eventually-periodic Boolean sequences.

    Observe post-state indices 1..n. Prefix positions are evaluated
    directly. Periodic matching residues are intersected by generalized
    CRT; incompatible residue pairs are empty, compatible pairs have
    one distinct residue modulo lcm. No product state is constructed.
    """
    (g0,j0,v0),(g1,j1,v1)=terms;o0,o1=orbits
    def hit(which,k):
        g,j,v=terms[which];return factors[g].states[orbits[which].at(k)][j]==v
    count=0;first=None
    def add(k,c):
        nonlocal count,first
        count+=c
        if first is None or k<first:first=k
    # No CRT overhead for short segments (same observations).
    if n<=max(o0.mu,o1.mu)+min(o0.period*o1.period,64):
        for k in range(1,n+1):
            if hit(0,k) and hit(1,k):add(k,1)
        return count,first
    prefix=max(o0.mu,o1.mu)
    for k in range(1,prefix):
        if hit(0,k) and hit(1,k):add(k,1)
    start=max(1,prefix);a,b=o0.period,o1.period
    ar=[k%a for k in range(o0.mu,o0.mu+a) if hit(0,k)]
    br=[k%b for k in range(o1.mu,o1.mu+b) if hit(1,k)]
    d=gcd(a,b);mod=a//d*b;inv=pow(a//d,-1,b//d) if b//d>1 else 0
    for x in ar:
        for y in br:
            if (y-x)%d:continue
            r=(x+a*(((y-x)//d*inv)%(b//d)))%mod
            k=start+(r-start)%mod
            if k<=n:add(k,1+(n-k)//mod)
    return count,first

def observe_finite(p,state,input_,ticks,events):
    if type(ticks) is not int or not 0<=ticks<=MAX_TICKS:raise ValueError('invalid horizon')
    initial=p.state.value(state);input_=p.input.value(input_);axes=[t.domain() for _,t in p.state.fields]
    counts=[[0]*len(x) for x in axes];first=[[None]*len(x) for x in axes]
    for i,v in enumerate(initial):d=axes[i].index(v);counts[i][d]=1;first[i][d]=0
    route=[set() for _ in p.input.fields];groups_=[]
    for j,f in enumerate(p.factors):
        for i in f.inputs:route[i].add(j)
        groups_.append([f.states.index(tuple(initial[i] for i in f.fields)),f.input_values.index(tuple(input_[i] for i in f.inputs)),0])
    joint=[]
    for q in p.queries:
        gs=tuple(g for g,_,_ in q.terms)
        states=[groups_[g][0] for g in gs];ivs=[groups_[g][1] for g in gs]
        init_hit=all(p.factors[g].states[s][j]==v for (g,j,v),s in zip(q.terms,states))
        joint.append(dict(states=states,ivs=ivs,cursor=0,count=int(init_hit),first_tick=0 if init_hit else None))
    def advance_query(q,rec,end,new_input):
        n=end-rec['cursor'];gs=tuple(g for g,_,_ in q.terms)
        if n:
            ws=tuple(p.factors[g].orbits[i][s] for g,i,s in zip(gs,rec['ivs'],rec['states']))
            count,first=pair_hits(p.factors,q.terms,ws,n)
            rec['count']+=count
            if first is not None and rec['first_tick'] is None:rec['first_tick']=rec['cursor']+first
            rec['states']=[w.at(n) for w in ws];rec['cursor']=end
        rec['ivs']=[p.factors[g].input_values.index(tuple(new_input[i] for i in p.factors[g].inputs)) for g in gs]
    def segment(j,end):
        f=p.factors[j];s,iv,cursor=groups_[j];n=end-cursor
        if not n:return
        w=f.orbits[iv][s];positions=f.owned_positions
        def add(k,amount,t):
            for j in positions:
                i=f.fields[j];v=f.states[w.path[k]][j]
                d=axes[i].index(v);counts[i][d]+=amount
                if first[i][d] is None or t<first[i][d]:first[i][d]=t
        for k in range(1,min(n+1,w.mu)):add(k,1,cursor+k)
        for k in range(w.mu,len(w.path)):
            x=k or w.period
            if x<=n:add(k,1+(n-x)//w.period,cursor+x)
        groups_[j][0]=w.at(n);groups_[j][2]=end
    last=-1
    for k,(t,v) in enumerate(events):
        if k>=MAX_EVENTS or type(t) is not int or not last<t<ticks:raise ValueError('invalid event')
        next_=p.input.value(v);affected=set()
        for i,(a,b) in enumerate(zip(input_,next_)):
            if a!=b:affected.update(route[i])
        for q,rec in zip(p.queries,joint):
            if any(g in affected for g,_,_ in q.terms):advance_query(q,rec,t,next_)
        for j in affected:
            segment(j,t);f=p.factors[j];groups_[j][1]=f.input_values.index(tuple(next_[i] for i in f.inputs))
        input_=next_;last=t
    for q,rec in zip(p.queries,joint):advance_query(q,rec,ticks,input_)
    final=list(initial)
    for j,f in enumerate(p.factors):
        segment(j,ticks)
        for k in f.owned_positions:final[f.fields[k]]=f.states[groups_[j][0]][k]
    # Closed projections of the same deterministic source share a
    # consistent value for any duplicated ancestor, by induction.
    for j,f in enumerate(p.factors):
        if any(final[i]!=v for i,v in zip(f.fields,f.states[groups_[j][0]])):raise AssertionError('overlapping projection disagreement')
    if any(sum(c)!=ticks+1 for c in counts):raise AssertionError('coverage')
    result={'counts':counts,'first_tick':first,'last_state':dict(zip((n for n,_ in p.state.fields),final))}
    if p.queries:result['queries']={q.name:{k:rec[k] for k in ('count','first_tick')} for q,rec in zip(p.queries,joint)}
    return result
