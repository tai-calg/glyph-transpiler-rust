"""Hash-consed, noncanonical structural Boolean source lowering.

Avoid repeated HDL function inlining by memoizing typed calls through the
existing source interpreter and interning identical structural gates. This
network is not the canonical BDD reference and does not compare meanings to
merge nonidentical expressions. All output semantics are proved separately.
"""
from dataclasses import is_dataclass,fields
from .verified_region import Unsupported
from .verified_rtl import SymbolicSource,lower_rtl,digest
from .compiler import CallExpr,NameExpr

MAX_GATES=100000
MAX_WORK=2000000
INLINE_EXPANSION_BUDGET=12000

class Gates:
    def __init__(self):
        self.nodes=[None,None];self.unique={};self.remaining=MAX_WORK
    def charge(self,n=1):
        self.remaining-=n
        if self.remaining<0:raise Unsupported('structural gate construction budget')
    def valid(self,n):return type(n) is int and 0<=n<len(self.nodes)
    def intern(self,k,*args):
        self.charge();key=(k,*args)
        if key not in self.unique:
            if len(self.nodes)>=MAX_GATES:raise Unsupported('structural gate node budget')
            self.unique[key]=len(self.nodes);self.nodes.append(key)
        return self.unique[key]
    def variable(self,i):return self.intern('var',i)
    def xor(self,a,b):
        if not self.valid(a) or not self.valid(b):raise AssertionError('non-gate operand')
        if a==b:return 0
        if a==0:return b
        if b==0:return a
        return self.intern('xor',*sorted((a,b)))
    def mul(self,a,b):
        if not self.valid(a) or not self.valid(b):raise AssertionError('non-gate operand')
        if a==0 or b==0:return 0
        if a==1:return b
        if b==1 or a==b:return a
        return self.intern('and',*sorted((a,b)))
    def mux(self,c,a,b):
        if not all(self.valid(n) for n in (c,a,b)):raise AssertionError('non-gate mux operand')
        if c==0:return b
        if c==1:return a
        if a==b:return a
        return self.intern('mux',c,a,b)

class GateSource(SymbolicSource):
    def __init__(self,model):
        super().__init__(model);self.anf=Gates()
    def constant(self,v):return int(bool(v))
    def variable(self,i):return self.anf.variable(i)
    def is_boolean(self,x):return self.anf.valid(x)
    def select(self,c,a,b):
        if c==0:return b
        if c==1:return a
        if self.is_boolean(a) and self.is_boolean(b):return self.anf.mux(c,a,b)
        return super().select(c,a,b)

def inline_cost(model,function):
    """Conservative occurrence count before cross-call sharing.
    Pure source AST, no names-as-hints; bounded to avoid expensive counters.
    """
    s=SymbolicSource(model);cache={};active=set()
    def visit(x):
        if x is None:return 0
        if isinstance(x,(str,bytes,int,bool)):return 0
        if isinstance(x,(list,tuple)):return sum(visit(y) for y in x)
        if isinstance(x,CallExpr) and isinstance(x.callee,NameExpr) and x.callee.name in s.functions:
            return 1+visit(x.args)+fun(x.callee.name)
        if is_dataclass(x):return 1+sum(visit(getattr(x,f.name)) for f in fields(x))
        return 0
    def fun(name):
        if name in active:raise Unsupported('recursive source inlining estimate')
        if name in cache:return cache[name]
        active.add(name);f=s.functions[name]
        v=visit(f.expression)+sum(visit(g.condition)+visit(g.value) for g in f.guards)
        active.remove(name);cache[name]=min(v,10**9);return cache[name]
    return fun(function)

def lower(model,function,base=None):
    f,st,it,old=lower_rtl(model,function)
    if base is not None and base!=old:raise AssertionError('source renderer identity')
    sw,iw=st.width,it.width;sym=GateSource(model)
    s,sl=sym.input(f.params[0].ty);x,il=sym.input(f.params[1].ty)
    if (sl,il,sym.bit)!=(st.leaves(),it.leaves(),sw+iw):raise AssertionError('source gate layout')
    roots=tuple(sym.bits(sym.call(function,(s,x))))
    if len(roots)!=sw:raise AssertionError('source gate state count')
    g=sym.anf;used=set();stack=list(roots)
    while stack:
        n=stack.pop()
        if n<2 or n in used:continue
        used.add(n);k,*a=g.nodes[n]
        if k!='var':stack.extend(a)
    def name(n):
        if n==0:return "1'b0"
        if n==1:return "1'b1"
        k,*a=g.nodes[n]
        if k=='var':
            j=a[0];return f'current_state[{j}]' if j<sw else f'inputs[{j-sw}]'
        return f'struct_gate_{n}'
    body=''
    for n in sorted(used):
        k,*a=g.nodes[n]
        if k=='var':continue
        if any(j>=n for j in a):raise AssertionError('structural gate topology')
        if k in ('and','xor'):expr=f'{name(a[0])} {"&" if k=="and" else "^"} {name(a[1])}'
        elif k=='mux':expr=f'{name(a[0])} ? {name(a[1])} : {name(a[2])}'
        else:raise AssertionError('unknown structural gate')
        body+=f'wire {name(n)} = {expr};\n'
    body+='assign next_state = {'+','.join(name(n) for n in reversed(roots))+'};\n'
    end=old.index(');',old.index('module glyph_next'))+2
    stop=old.index('\nendmodule',end)
    rtl=old[:end]+'\n'+body+old[stop:]
    stamp={'source_gate_lowering':'hash-consed-structural-v1','source_inline_estimate':inline_cost(model,function),
           'source_gate_created_nodes':len(g.nodes)-2,'source_gate_reachable_nodes':len(used),'source_gate_roots':roots,
           'source_gate_graph_sha256':digest(repr(tuple(g.nodes))),'structural_gate_rtl_sha256':digest(rtl)}
    return rtl,stamp
