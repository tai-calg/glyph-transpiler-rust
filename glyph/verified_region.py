"""Recovered/generalized pure guarded multi-counter simulation backend.

Source guard truth is constant in each finite-mode/input Cartesian region.
Only literal bounds, pure boolean finite comparisons, and simultaneous
constant/identity/literal-stride updates are admitted. Proof checks all
active region arithmetic before native or Python execution.
"""
from bisect import bisect_right
from dataclasses import dataclass
from itertools import product
from functools import cached_property
from types import MappingProxyType
from math import prod
import hashlib,json
from .compiler import FunctionDecl,ProductDecl,SumDecl,CallExpr,NameExpr,FieldExpr,BinaryExpr,UnaryExpr,BoolExpr,NumberExpr,GlyphError
from .pure_runtime import PureGlyphProgram,ProductValue,VariantValue
class Unsupported(GlyphError):pass
WIDTH={'u8':8,'u16':16,'u32':32,'u64':64}
OPS=('<','<=','>','>=','==','!=','=')
REVERSE={'<':'>','>':'<','<=':'>=','>=':'<=','==':'==','!=':'!=','=':'='}
MAX_TICKS=100_000_000;MAX_EVENTS=100_000;MAX_CELLS=16384;MAX_HISTORY=32768

def number(e,m):
    if not isinstance(e,NumberExpr) or not e.value.isascii() or not e.value.isdecimal():raise Unsupported('unsigned decimal literal required')
    digits=e.value.lstrip('0') or '0'
    if len(digits)>20 or int(digits)>m:raise Unsupported('literal outside unsigned type')
    return int(digits)

def compare(op,a,b):
    if op in ('=','=='):return a==b
    if op=='!=':return a!=b
    if op=='<':return a<b
    if op=='<=':return a<=b
    if op=='>':return a>b
    if op=='>=':return a>=b
    raise AssertionError('bad comparator')

@dataclass(frozen=True)
class FieldDomain:
    name:str; type_name:str; values:tuple
    def valid(self,v):return (type(v) is bool if self.type_name=='B' else type(v) is str and v in self.values)
    def reference(self,v):return v if self.type_name=='B' else VariantValue(self.type_name,v)

@dataclass(frozen=True)
class Action:
    mode:int; updates:tuple; clause:int

@dataclass(frozen=True)
class Plan:
    function:str; state_name:str; input_name:str; mode_name:str; mode_type:str; modes:tuple
    counter_names:tuple; counter_types:tuple; maxima:tuple; fields:tuple; inputs:tuple
    cuts:tuple; table:tuple; reference_cases:int; sha:str; queries:tuple=(); relations:tuple=()
    def certificate(self):
        result={'mode':'verified_multicounter_regions_v1','function':self.function,'source_sha256':self.sha,
                'state_type':self.state_name,'input_type':self.input_name,'mode_name':self.mode_name,'mode_type':self.mode_type,
                'modes':self.modes,'counter_names':self.counter_names,'counter_types':self.counter_types,'maxima':self.maxima,
                'input_domains':[vars(f) for f in self.fields],'inputs':self.inputs,'cuts':self.cuts,
                'table':[[[vars(a) for a in cells] for cells in modes] for modes in self.table],
                'reference_cases':self.reference_cases}
        if self.queries:result['queries']=[q.spec(self) for q in self.queries]
        if self.relations:result['relations']=[(self.counter_names[a],self.counter_names[b]) for a,b in self.relations]
        return result
    def __getstate__(self):
        # The derived mappingproxy is an implementation cache, not part of
        # the proof data. Keep the original Plan pickling contract intact.
        return {k:v for k,v in self.__dict__.items() if k!='_checked_input_index'}
    @cached_property
    def _checked_input_index(self):
        names=tuple(f.name for f in self.fields)
        types=tuple(bool if f.type_name=='B' else str for f in self.fields)
        index={}
        for i,values in enumerate(self.inputs):
            if len(values)==len(self.fields) and all(f.valid(v) for f,v in zip(self.fields,values)):
                index.setdefault(values,i)
        return names,types,MappingProxyType(index)
    def input_id(self,iv):
        names,types,index=self._checked_input_index
        if type(iv) is not dict or len(iv)!=len(names):raise ValueError('invalid input fields')
        try:xs=tuple(map(iv.__getitem__,names))
        except KeyError:raise ValueError('invalid input fields') from None
        if tuple(map(type,xs))!=types:raise ValueError('invalid finite input digit')
        try:return index[xs]
        except KeyError:raise ValueError('invalid finite input digit') from None
    def cells(self,x):return tuple(bisect_right(c,a)-1 for c,a in zip(self.cuts,x))+tuple(0 if x[a]<x[b] else 1 if x[a]==x[b] else 2 for a,b in self.relations)
    def index(self,cells):
        z=0
        for c,r in zip(cells,self.cuts):z=z*(len(r)-1)+c
        for c in cells[len(self.cuts):]:z=z*3+c
        return z

@dataclass(frozen=True)
class Query:
    name:str; mode:int|None; terms:tuple
    def matches(self,m,x):
        return (self.mode is None or m==self.mode) and all(compare(op,x[j],v) for j,op,v in self.terms)
    def spec(self,p):
        return {'name':self.name,'mode':None if self.mode is None else p.modes[self.mode],
                'terms':[{'field':p.counter_names[j],'op':op,'value':v} for j,op,v in self.terms]}

def parse_queries(specs,modes,cn,maxima,cuts):
    if type(specs) not in (tuple,list) or len(specs)>32:raise Unsupported('query count budget')
    result=[];names=set()
    for q in specs:
        if type(q) is not dict or set(q)!={'name','mode','terms'} or type(q['name']) is not str or not q['name'] or q['name'] in names or len(q['name'])>128:
            raise Unsupported('invalid query identity')
        names.add(q['name']);m=q['mode']
        if m is not None and (type(m) is not str or m not in modes):raise Unsupported('invalid query mode')
        if type(q['terms']) is not list or len(q['terms'])>16 or m is None and not q['terms']:raise Unsupported('invalid query conjunction')
        terms=[]
        for t in q['terms']:
            if type(t) is not dict or set(t)!={'field','op','value'} or t['field'] not in cn or t['op'] not in OPS:raise Unsupported('invalid query term')
            j=cn.index(t['field']);v=t['value'];op=t['op']
            if type(v) is not int or not 0<=v<=maxima[j]:raise Unsupported('query literal outside type')
            if op in ('<','>=','==','!=','='):cuts[j].add(v)
            if op in ('<=','>','==','!=','='):cuts[j].add(v+1)
            terms.append((j,op,v))
        result.append(Query(q['name'],None if m is None else modes.index(m),tuple(terms)))
    return tuple(result)

def relation_sign(x,a,b):return 0 if x[a]<x[b] else 1 if x[a]==x[b] else 2

def order_bounds(lo,hi,relations,signs):
    """Exact feasibility for x[b] >= x[a] + w, w in {0,1}.
    Lower-bound relaxation computes the componentwise least feasible
    point. Dual upper-bound relaxation computes the greatest one.
    A positive cycle or bound violation means the cell is empty.
    """
    edges=[]
    for (a,b),v in zip(relations,signs):
        if v==0:edges.append((a,b,1))
        elif v==2:edges.append((b,a,1))
        else:edges.extend(((a,b,0),(b,a,0)))
    low=list(lo);high=list(hi)
    for _ in range(len(lo)):
        changed=False
        for a,b,w in edges:
            z=low[a]+w
            if z>low[b]:
                if z>hi[b]:return None
                low[b]=z;changed=True
        if not changed:break
    else:
        if edges:return None
    for _ in range(len(lo)):
        changed=False
        for a,b,w in edges:
            z=high[b]-w
            if z<high[a]:
                if z<lo[a]:return None
                high[a]=z;changed=True
        if not changed:break
    else:
        if edges:return None
    if any(a>b for a,b in zip(low,high)):return None
    return tuple(low),tuple(high)

def relation_repeat_bound(sign,lo,hi,delta,limit):
    if sign==0:
        if hi>=0:raise AssertionError('relation proof escaped negative cell')
        return min(limit,(-1-hi)//delta) if delta>0 else limit
    if sign==2:
        if lo<=0:raise AssertionError('relation proof escaped positive cell')
        return min(limit,(lo-1)//(-delta)) if delta<0 else limit
    if lo!=0 or hi!=0:raise AssertionError('relation proof escaped equality cell')
    return 0 if delta else limit

def prepare(model,function,queries=()):
    ds=model.program.declarations;fs=[d for d in ds if isinstance(d,FunctionDecl) and d.name==function]
    if (len(fs)!=1 or model.specs or model.systems or model.inline_effects or model.opaques or model.blocks or model.lambdas or
        any(not isinstance(d,(FunctionDecl,ProductDecl,SumDecl)) for d in ds)):
        raise Unsupported('pure standalone function required')
    root=fs[0];f=root
    funcs={d.name:d for d in ds if isinstance(d,FunctionDecl)}
    if len({d.name for d in ds})!=len(ds):raise Unsupported('duplicate source declaration')
    # A transparent forwarding function is definitionally the callee on
    # identical typed parameters in the same order. Do not inline arbitrary
    # expressions, reorder arguments, or alter the original source/identity.
    chain=set()
    while f.expression is not None and not f.guards and isinstance(f.expression,CallExpr) and isinstance(f.expression.callee,NameExpr) and f.expression.callee.name in funcs:
        if f.name in chain or len(chain)>=32:raise Unsupported('forwarding cycle/budget')
        if f.expression.callee.name in {z.name for z in f.params}:raise Unsupported('shadowed forwarding target')
        chain.add(f.name);target=funcs[f.expression.callee.name]
        if (tuple(f.expression.args)!=tuple(NameExpr(z.name) for z in f.params) or
            tuple(z.ty for z in f.params)!=tuple(z.ty for z in target.params) or f.return_type!=target.return_type):
            raise Unsupported('only identical typed forwarding permitted')
        f=target
    if len(f.params)!=2 or len(root.params)!=2 or (f.expression is not None and f.guards) or (f.expression is None and (not f.guards or len(f.guards)>128 or f.guards[-1].condition is not None or any(g.condition is None for g in f.guards[:-1]))):
        raise Unsupported('ordered guards or direct total expression required')
    sp,ip=f.params;root_sp,root_ip=root.params
    products={d.name:d for d in ds if isinstance(d,ProductDecl)};sums={d.name:d for d in ds if isinstance(d,SumDecl)}
    names={getattr(d,'name',None) for d in ds}
    if sp.ty.name not in products or sp.ty.args or ip.ty.args or f.return_type!=sp.ty or sp.name==ip.name:
        raise Unsupported('explicit state product required')
    st=products[sp.ty.name];it=products.get(ip.ty.name)
    scalar=it is None
    if not 1<=len(st.fields)<=5 or len({z.name for z in st.fields})!=len(st.fields) or (not scalar and (not 1<=len(it.fields)<=8 or len({z.name for z in it.fields})!=len(it.fields))):
        raise Unsupported('enum mode, 0..4 counters, flat input width')
    def variants(ty):
        if ty.args or ty.name not in sums:raise Unsupported('nullary sum required')
        vs=sums[ty.name].variants
        if not vs or any(v.fields or v.tuple_types for v in vs) or len({v.name for v in vs})!=len(vs):raise Unsupported('nullary enum only')
        return tuple(v.name for v in vs)
    modes=variants(st.fields[0].ty)
    if len(modes)>32:raise Unsupported('mode budget')
    ct=tuple(z.ty.name for z in st.fields[1:])
    if any(n not in WIDTH or n in names or z.ty.args for n,z in zip(ct,st.fields[1:])):raise Unsupported('explicit unsigned counters only')
    maxima=tuple((1<<WIDTH[n])-1 for n in ct)
    fields=[]
    if scalar:
        if ip.ty.name in ('B','bool') and ip.ty.name not in names:fields.append(FieldDomain(root_ip.name,'B',(False,True)))
        else:fields.append(FieldDomain(root_ip.name,ip.ty.name,variants(ip.ty)))
    else:
        for z in it.fields:
            if z.ty.name in ('B','bool') and z.ty.name not in names and not z.ty.args:fields.append(FieldDomain(z.name,'B',(False,True)))
            else:fields.append(FieldDomain(z.name,z.ty.name,variants(z.ty)))
    if prod(len(z.values) for z in fields)>256:raise Unsupported('finite input budget')
    domain=tuple(product(*(z.values for z in fields)));fields=tuple(fields)
    sn=NameExpr(sp.name);inn=NameExpr(ip.name);mode=FieldExpr(sn,st.fields[0].name)
    cs=tuple(FieldExpr(sn,z.name) for z in st.fields[1:]);cn=tuple(z.name for z in st.fields[1:])
    cuts=[{0,m+1} for m in maxima];relations=[]
    def inp(e):
        if scalar:return (0,fields[0]) if e==inn else None
        if isinstance(e,FieldExpr) and e.base==inn:
            return next(((i,z) for i,z in enumerate(fields) if z.name==e.field),None)
        return None
    def literal(z,e):
        if z.type_name=='B' and isinstance(e,BoolExpr):return e.value
        if z.type_name!='B' and isinstance(e,NameExpr) and e.name in z.values:return e.name
        raise Unsupported('typed finite literal')
    def guard(e):
        if isinstance(e,BoolExpr):return ('bool',e.value)
        i=inp(e)
        if i and i[1].type_name=='B':return ('input','==',i[0],True)
        if isinstance(e,UnaryExpr) and e.op=='!':return ('not',guard(e.expr))
        if isinstance(e,BinaryExpr):
            if e.op in ('&','|'):return ('and' if e.op=='&' else 'or',guard(e.left),guard(e.right))
            if e.op in OPS:
                for a,b,op in ((e.left,e.right,e.op),(e.right,e.left,REVERSE[e.op])):
                    if a in cs and b in cs:
                        j,k=cs.index(a),cs.index(b)
                        if j==k:return ('bool',compare(op,0,0))
                        pair=(min(j,k),max(j,k))
                        if pair not in relations:relations.append(pair)
                        return ('rel',op if j<k else REVERSE[op],relations.index(pair))
                    if a in cs:
                        j=cs.index(a);v=number(b,maxima[j])
                        if op in ('<','>=','==','!=','='):cuts[j].add(v)
                        if op in ('<=','>','==','!=','='):cuts[j].add(v+1)
                        return ('num',op,j,v)
                    if a==mode:
                        if op not in ('==','!=','=') or not isinstance(b,NameExpr) or b.name not in modes:raise Unsupported('mode equality required')
                        return ('mode',op,modes.index(b.name))
                    z=inp(a)
                    if z:
                        if op not in ('==','!=','='):raise Unsupported('finite input equality')
                        return ('input',op,z[0],literal(z[1],b))
        raise Unsupported('unsupported guard atom')
    def evaluate(g,m,x,iv,rel):
        op,*a=g
        if op=='bool':return a[0]
        if op=='not':return not evaluate(a[0],m,x,iv,rel)
        if op=='and':return evaluate(a[0],m,x,iv,rel) and evaluate(a[1],m,x,iv,rel)
        if op=='or':return evaluate(a[0],m,x,iv,rel) or evaluate(a[1],m,x,iv,rel)
        if op=='num':return compare(a[0],x[a[1]],a[2])
        if op=='rel':return compare(a[0],rel[a[1]],1)
        if op=='mode':return compare(a[0],m,a[1])
        if op=='input':return compare(a[0],iv[a[1]],a[2])
        raise AssertionError('unknown guard')
    def update(e):
        if e==sn:return None,tuple(('keep',0) for _ in cs)
        if not isinstance(e,CallExpr) or e.callee!=NameExpr(st.name) or len(e.args)!=len(cs)+1:raise Unsupported('direct state constructor')
        m=e.args[0];target=None if m==mode else modes.index(m.name) if isinstance(m,NameExpr) and m.name in modes else -1
        if target==-1:raise Unsupported('direct mode literal or identity')
        us=[]
        for j,x in enumerate(e.args[1:]):
            if x==cs[j]:us.append(('keep',0))
            elif isinstance(x,NumberExpr):us.append(('set',number(x,maxima[j])))
            elif isinstance(x,BinaryExpr) and x.left==cs[j] and x.op in ('+','-'):us.append(('add' if x.op=='+' else 'sub',number(x.right,maxima[j])))
            else:raise Unsupported('own counter identity, literal, or literal stride only')
        return target,tuple(us)
    qs=parse_queries(queries,modes,cn,maxima,cuts)
    rules=[(('bool',True),update(f.expression))] if f.expression is not None else [(guard(g.condition) if g.condition is not None else ('bool',True),update(g.value)) for g in f.guards]
    cuts=tuple(tuple(sorted(v)) for v in cuts)
    relations=tuple(relations);ncell=prod(len(c)-1 for c in cuts)*3**len(relations)
    if ncell*len(modes)*len(domain)>MAX_CELLS:raise Unsupported('Cartesian region budget')
    regions=tuple(product(*(range(len(c)-1) for c in cuts),*(range(3) for _ in relations)))
    ref=PureGlyphProgram(model);table=[];cases=0
    for iv in domain:
        mode_rows=[]
        for m in range(len(modes)):
            row=[]
            for cells in regions:
                numeric=cells[:len(cuts)];rel=cells[len(cuts):]
                lo=tuple(cuts[j][c] for j,c in enumerate(numeric));hi=tuple(cuts[j][c+1]-1 for j,c in enumerate(numeric))
                feasible=order_bounds(lo,hi,relations,rel) if relations else (lo,hi)
                if feasible is None:
                    # Impossible order cell; a safe identity row is never
                    # selected by any actual state. Feasibility is derived
                    # by exact integer difference-bound relaxation above.
                    row.append(Action(m,tuple(('keep',0) for _ in maxima),-1));continue
                clause=next(i for i,(g,_) in enumerate(rules) if evaluate(g,m,lo,iv,rel))
                target,us=rules[clause][1];a=Action(m if target is None else target,us,clause)
                fl,fh=feasible
                for j,(op,v) in enumerate(us):
                    if op=='add' and fh[j]+v>maxima[j] or op=='sub' and fl[j]<v:raise Unsupported('active refined region may overflow/underflow')
                points={fl,fh,tuple((l+h)//2 for l,h in zip(fl,fh))}
                # For a small total domain, exhaustively check feasible states.
                if prod(m+1 for m in maxima)*len(modes)*len(domain)<=32768:
                    points=(x for x in product(*(range(l,h+1) for l,h in zip(lo,hi)))
                            if tuple(relation_sign(x,a,b) for a,b in relations)==rel)
                for xs in points:
                    exm,exx=apply(a,xs)
                    state=ProductValue(st.name,((st.fields[0].name,VariantValue(st.fields[0].ty.name,modes[m])),*zip(cn,xs)))
                    inputs=fields[0].reference(iv[0]) if scalar else ProductValue(it.name,tuple((z.name,z.reference(v)) for z,v in zip(fields,iv)))
                    expected=ProductValue(st.name,((st.fields[0].name,VariantValue(st.fields[0].ty.name,modes[exm])),*zip(cn,exx)))
                    if ref.invoke(function,{root_sp.name:state,root_ip.name:inputs})!=expected:raise Unsupported('ordinary source diagnostic mismatch')
                    cases+=1
                row.append(a)
            mode_rows.append(tuple(row))
        table.append(tuple(mode_rows))
    return Plan(function,st.name,ip.ty.name,st.fields[0].name,st.fields[0].ty.name,modes,cn,ct,maxima,fields,domain,cuts,tuple(table),cases,
                hashlib.sha256(model.preprocess.source.encode()).hexdigest(),qs,relations)

def verify(model,payload):
    if type(payload) is not dict or type(payload.get('function')) is not str:raise Unsupported('bad certificate')
    p=prepare(model,payload['function'],payload.get('queries',()))
    canon=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canon(p.certificate())!=canon(payload):raise Unsupported('certificate mismatch')
    return p

def apply(a,x):
    return a.mode,tuple(v if op=='set' else z+v if op=='add' else z-v if op=='sub' else z for z,(op,v) in zip(x,a.updates))

def valid_state(p,m,x):
    if m not in p.modes or type(x) is not dict or set(x)!=set(p.counter_names):raise ValueError('invalid state fields')
    v=tuple(x[n] for n in p.counter_names)
    if any(type(z) is not int or not 0<=z<=mx for z,mx in zip(v,p.maxima)):raise ValueError('counter out of range')
    return p.modes.index(m),v

def prove_drift(p,history,delta,limit):
    """Bound how many future repetitions of the actual primitive cycle are valid.

    Each stored jump covers PRE-states in one region. For nonzero drift,
    constant assignment anywhere kills translation equivariance, so reject.
    All future pre-state coordinates are shifted by k*delta; extrema and
    cell bounds give the maximum safe k. Zero-drift coordinates may reset.
    """
    repeats=limit
    observed={j for q in p.queries for j,_,_ in q.terms}
    for cells,start,n,a in history:
        for j,d in enumerate(delta):
            if not d:continue
            op,v=a.updates[j]
            if op=='set':return 0
            stride=v if op=='add' else -v if op=='sub' else 0
            tail=start[j]+(n-1)*stride
            lo=min(start[j],tail);hi=max(start[j],tail)
            lower=p.cuts[j][cells[j]];upper=p.cuts[j][cells[j]+1]-1
            if not lower<=lo<=hi<=upper:raise AssertionError('stored pre-state outside proof region')
            bound=(upper-hi)//d if d>0 else (lo-lower)//(-d)
            repeats=min(repeats,bound)
            if not repeats:return 0
            # The final post-state of a jump can leave its pre-state
            # region. Bind it separately; intermediate post-states are
            # exactly the remaining pre-states of the same jump.
            if j in observed:
                post=start[j]+n*stride
                pc=bisect_right(p.cuts[j],post)-1
                pl,ph=p.cuts[j][pc],p.cuts[j][pc+1]-1
                bound=(ph-post)//d if d>0 else (post-pl)//(-d)
                repeats=min(repeats,bound)
                if not repeats:return 0
        for r,(j,k) in enumerate(p.relations):
            sj=a.updates[j][1] if a.updates[j][0]=='add' else -a.updates[j][1] if a.updates[j][0]=='sub' else 0
            sk=a.updates[k][1] if a.updates[k][0]=='add' else -a.updates[k][1] if a.updates[k][0]=='sub' else 0
            head=start[j]-start[k];tail=head+(n-1)*(sj-sk)
            repeats=relation_repeat_bound(cells[len(p.cuts)+r],min(head,tail),max(head,tail),delta[j]-delta[k],repeats)
            if not repeats:return 0
    return repeats

def observe(p,mode,counters,input_,ticks,events,*,engine='drift',diagnostic=False):
    if type(ticks) is not int or not 0<=ticks<=MAX_TICKS or engine not in ('drift','cycle','region','tick'):raise ValueError('invalid horizon or engine')
    m,x=valid_state(p,mode,counters);iv=p.input_id(input_);cursor=0
    counts=[0]*(len(p.modes)+len(p.queries));first=[None]*len(counts);counts[m]=1;first[m]=0
    for i,q in enumerate(p.queries,len(p.modes)):
        if q.matches(m,x):counts[i]=1;first[i]=0
    jumps=exact=drifts=failed=0
    def segment(end):
        nonlocal m,x,cursor,jumps,exact,drifts,failed
        exact_seen={};region_seen={};history=[]
        while cursor<end:
            rem=end-cursor;cells=p.cells(x)
            if engine in ('cycle','drift') and rem>=32:
                key=(m,x);previous=exact_seen.get(key)
                if previous is not None:
                    at,old=previous;period=cursor-at;q=rem//period
                    if q:
                        for j,v in enumerate(counts):counts[j]+=(v-old[j])*q
                        cursor+=period*q;exact+=period*q;exact_seen.clear();region_seen.clear();history.clear();continue
                elif len(exact_seen)<MAX_HISTORY:exact_seen[key]=(cursor,tuple(counts))
                if engine=='drift':
                    rkey=(m,cells);previous=region_seen.get(rkey)
                    if previous is not None:
                        at,old,old_x,pos=previous;period=cursor-at
                        delta=tuple(a-b for a,b in zip(x,old_x))
                        if any(delta):
                            q=prove_drift(p,history[pos:],delta,rem//period)
                            if q:
                                for j,v in enumerate(counts):counts[j]+=(v-old[j])*q
                                x=tuple(v+d*q for v,d in zip(x,delta))
                                if any(not 0<=v<=mx for v,mx in zip(x,p.maxima)):raise AssertionError('drift proof escaped bounds')
                                cursor+=period*q;drifts+=period*q;exact_seen.clear();region_seen.clear();history.clear();continue
                            failed+=1
                    if len(history)<MAX_HISTORY:region_seen[rkey]=(cursor,tuple(counts),x,len(history))
            a=p.table[iv][m][p.index(cells)];nm,nx=apply(a,x);n=1
            if engine!='tick' and nm==m:
                if nx==x:n=rem
                elif all(op!='set' or nx[j]==x[j] for j,(op,_) in enumerate(a.updates)):
                    n=rem
                    for j,(op,v) in enumerate(a.updates):
                        if op=='add' and v:n=min(n,(p.cuts[j][cells[j]+1]-1-x[j])//v+1)
                        if op=='sub' and v:n=min(n,(x[j]-p.cuts[j][cells[j]])//v+1)
                    for r,(j,k) in enumerate(p.relations):
                        delta=(nx[j]-x[j])-(nx[k]-x[k]);diff=x[j]-x[k]
                        n=min(n,relation_repeat_bound(cells[len(p.cuts)+r],diff,diff,delta,n-1)+1)
                    nx=tuple(v if op=='set' else z+n*v if op=='add' else z-n*v if op=='sub' else z for z,(op,v) in zip(x,a.updates))
            if engine=='drift':
                if len(history)<MAX_HISTORY:history.append((cells,x,n,a))
                else:history.clear();region_seen.clear()
            if p.queries:
                # For n>1, post states 1..n-1 are in the refined
                # pre-region (and have the same mode). Count the
                # (possibly different) last post-state separately.
                interior=apply(a,x)[1] if n>1 else None
                for i,q in enumerate(p.queries,len(p.modes)):
                    k=n-1 if n>1 and q.matches(nm,interior) else 0
                    if k and first[i] is None:first[i]=cursor+1
                    if q.matches(nm,nx):
                        k+=1
                        if first[i] is None:first[i]=cursor+n
                    counts[i]+=k
            m,x=nm,nx;counts[m]+=n
            if first[m] is None:first[m]=cursor+1
            cursor+=n;jumps+=1
    last=-1
    for i,(t,v) in enumerate(events):
        if i>=MAX_EVENTS or type(t) is not int or not last<t<ticks:raise ValueError('invalid event')
        new=p.input_id(v)
        if new!=iv:segment(t);iv=new
        last=t
    segment(ticks)
    if sum(counts[:len(p.modes)])!=ticks+1:raise AssertionError('coverage')
    result={'counts':dict(zip(p.modes,counts)),'first_tick':dict(zip(p.modes,first)),
            'last_state':{p.mode_name:p.modes[m],**dict(zip(p.counter_names,x))}}
    if p.queries:result['queries']={q.name:{'count':counts[i],'first_tick':first[i]} for i,q in enumerate(p.queries,len(p.modes))}
    if diagnostic:result['diagnostic']={'jumps':jumps,'exact_skipped_ticks':exact,'drift_skipped_ticks':drifts,'drift_rejections':failed}
    return result
