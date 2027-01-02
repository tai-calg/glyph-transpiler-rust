"""Conservative direct typed Boolean DAG modular recognizer (research probe).
Every accepted cofactor is an exact structural identity under Boolean
algebra, not samples. It does not yet publish a resident certificate:
canonical source BDD and proof remain required in production.
"""
from .compiler import BinaryExpr
from .verified_rtl import SymbolicSource,Lower
from .verified_rtl_source_bdd import groups
from .verified_region import Unsupported

class DAG:
    def __init__(self):
        self.nodes=[('const',0),('const',1)];self.ids={x:i for i,x in enumerate(self.nodes)};self.remaining=1_000_000
    def charge(self,n=1):
        self.remaining-=n
        if self.remaining<0:raise Unsupported('direct modular DAG budget')
    def intern(self,node):
        self.charge()
        if node not in self.ids:
            self.ids[node]=len(self.nodes);self.nodes.append(node)
        return self.ids[node]
    def var(self,i):return self.intern(('var',i))
    def operands(self,op,a):return self.nodes[a][1] if self.nodes[a][0]==op else (a,)
    def xor(self,a,b):
        self.charge();v=set(self.operands('xor',a))^set(self.operands('xor',b));v.discard(0)
        if not v:return 0
        if len(v)==1:return next(iter(v))
        return self.intern(('xor',tuple(sorted(v))))
    def neg(self,a):return self.xor(a,1)
    def merge(self,op,a,b,zero,identity):
        self.charge()
        if zero in (a,b):return zero
        terms=set(self.operands(op,a))|set(self.operands(op,b));terms.discard(identity)
        if not terms:return identity
        if len(terms)==1:return next(iter(terms))
        return self.intern((op,tuple(sorted(terms))))
    def mul(self,a,b):return self.merge('and',a,b,0,1)
    def either(self,a,b):return self.merge('or',a,b,1,0)
    def literal(self,a):
        op,v=self.nodes[a]
        if op=='var':return v,1
        if op=='xor' and len(v)==2 and v[0]==1 and self.nodes[v[1]][0]=='var':return self.nodes[v[1]][1],0
        raise Unsupported('direct modular pulse nonliteral')

class Source(SymbolicSource):
    def __init__(self,model):super().__init__(model);self.anf=DAG();self.fixed={}
    def constant(self,v):return int(bool(v))
    def variable(self,i):return self.fixed[i] if i in self.fixed else self.anf.var(i)
    def is_boolean(self,x):return type(x) is int and 0<=x<len(self.anf.nodes)
    def select(self,c,a,b):
        if c==0:return b
        if c==1:return a
        return super().select(c,a,b)
    def expr(self,e,env):
        if isinstance(e,BinaryExpr) and e.op=='|':
            self.anf.charge();a,b=self.expr(e.left,env),self.expr(e.right,env)
            if self.is_boolean(a) and self.is_boolean(b):return self.anf.either(a,b)
            raise Unsupported('direct modular OR type')
        return super().expr(e,env)

def probe(model,function,pulse):
    l=Lower(model);f=l.functions.get(function)
    if f is None or len(f.params)!=2:raise Unsupported('modular DAG needs two typed inputs')
    st,it=(l.ty(q.ty) for q in f.params);sw,iw=st.width,it.width
    if l.ty(f.return_type)!=st or not 4<=sw<=64 or not 1<=iw<=64:raise Unsupported('modular DAG source shape')
    sl,il=st.leaves(),it.leaves();names=['.'.join(x) for x in sl]
    if pulse not in names:raise ValueError('pulse leaf')
    pb=names.index(pulse);word=tuple(i for i in range(sw) if i!=pb);width=len(word)
    if word!=tuple(range(word[0],word[0]+width)) or (word[0],width) not in groups(sl):raise Unsupported('modular DAG complete typed word')
    for off,n in groups(il):
        if n!=width:continue
        keys=tuple(i for i in range(iw) if not off<=i<off+n)
        if len(keys)>8:continue
        sym=Source(model);a=sym.anf
        old=[a.var(i) for i in word];arg=[a.var(sw+off+i) for i in range(width)]
        add=[];sub=[];carry=borrow=0
        for x,y in zip(old,arg):
            p=a.xor(x,y);add.append(a.xor(p,carry));sub.append(a.xor(p,borrow))
            carry=a.either(a.mul(x,y),a.mul(p,carry))
            borrow=a.either(a.mul(a.neg(x),y),a.mul(a.neg(p),borrow))
        family={k:tuple(v) for k,v in [('add',add),('sub',sub),('hold',old),('input',arg),('zero',[0]*width)]}
        table=[]
        try:
            for key in range(1<<len(keys)):
                sym.fixed={sw+j:(key>>i)&1 for i,j in enumerate(keys)};sym.bit=0
                s,sle=sym.input(f.params[0].ty);u,ile=sym.input(f.params[1].ty)
                if (sle,ile,sym.bit)!=(sl,il,sw+iw):raise AssertionError('modular DAG layout')
                rr=sym.bits(sym.call(function,(s,u)))
                actual=tuple(rr[j] for j in word);ops=[k for k,v in family.items() if v==actual]
                if len(ops)!=1:raise Unsupported('modular DAG operation identity not proved')
                op=ops[0];root=rr[pb];bits=target=0
                if root==0:mode='never'
                elif root==1:mode='always'
                else:
                    literals=dict(a.literal(v) for v in a.operands('and',root));bits=len(literals)
                    if set(literals)!=set(word[:bits]):raise Unsupported('modular DAG pulse not low-prefix')
                    # Rebuild literal conjunction and compare exact interned node.
                    want=1
                    for j,v in literals.items():want=a.mul(want,a.var(j) if v else a.neg(a.var(j)))
                    if root!=want:raise Unsupported('modular DAG pulse identity not proved')
                    mode='equal';target=sum(literals[j]<<i for i,j in enumerate(word[:bits]))
                table.append(dict(vector_operation=op,predicate=mode,equality_bits=bits,target=target))
            if not any(c['vector_operation'] in ('add','sub') for c in table):raise Unsupported('modular DAG no arithmetic operation')
        except Unsupported:continue
        return dict(word_positions=list(word),operand_positions=list(range(off,off+width)),key_positions=list(keys),pulse_position=pb,input_cases=table,dag_nodes=len(a.nodes))
    raise Unsupported('no exact direct typed modular DAG identity')
