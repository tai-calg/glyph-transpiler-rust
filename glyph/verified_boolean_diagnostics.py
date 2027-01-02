"""Independent bit-sliced *concrete* Boolean source diagnostic interpreter.

One lane per specified concrete assignment, no symbolic BDD/ANF calls.
Pure Boolean product functions only after the existing source checker.
Each Boolean operator is evaluated componentwise with Python integer masks.
All original diagnostic assignments and every output bit remain checked;
no result caching across proof invocations or simulator scenarios.
"""
from dataclasses import dataclass
from .compiler import (ProductDecl,FunctionDecl,NameExpr,FieldExpr,BoolExpr,UnaryExpr,BinaryExpr,CallExpr)
from .verified_region import Unsupported

@dataclass(frozen=True)
class Value:
    type_name:str
    fields:tuple

class ConcreteLanes:
    def __init__(self,model,assignments):
        self.lanes=tuple(assignments)
        if not self.lanes or len(self.lanes)>16384:raise Unsupported('diagnostic concrete lane budget')
        self.mask=(1<<len(self.lanes))-1;self.memo={};self.stack=set();self.work=200000
        self.products={d.name:d for d in model.program.declarations if isinstance(d,ProductDecl)}
        self.functions={d.name:d for d in model.program.declarations if isinstance(d,FunctionDecl)}
    def input(self,typ,offset):
        if not typ.args and typ.name in ('B','bool') and typ.name not in self.products:
            return sum(((z>>offset)&1)<<i for i,z in enumerate(self.lanes)),offset+1
        if typ.args or typ.name not in self.products:raise Unsupported('concrete lane type')
        fs=[]
        for f in self.products[typ.name].fields:
            v,offset=self.input(f.ty,offset);fs.append((f.name,v))
        return Value(typ.name,tuple(fs)),offset
    def isbit(self,v):return type(v) is int and 0<=v<=self.mask
    def value_type(self,typ,v):
        if typ.name in ('B','bool') and typ.name not in self.products and not typ.args:return self.isbit(v)
        if typ.args or type(v) is not Value or v.type_name!=typ.name or typ.name not in self.products:return False
        d=self.products[typ.name]
        return len(d.fields)==len(v.fields) and all(f.name==n and self.value_type(f.ty,x) for f,(n,x) in zip(d.fields,v.fields))
    def equal(self,a,b):
        if self.isbit(a) and self.isbit(b):return self.mask^(a^b)
        if type(a) is Value and type(b) is Value and a.type_name==b.type_name and tuple(n for n,_ in a.fields)==tuple(n for n,_ in b.fields):
            ans=self.mask
            for (_,x),(_,y) in zip(a.fields,b.fields):ans&=self.equal(x,y)
            return ans
        raise Unsupported('concrete lane equality types')
    def choose(self,c,a,b):
        if not self.isbit(c):raise Unsupported('concrete lane guard')
        if self.isbit(a) and self.isbit(b):return (c&a)|((self.mask^c)&b)
        if type(a) is Value and type(b) is Value and a.type_name==b.type_name and tuple(n for n,_ in a.fields)==tuple(n for n,_ in b.fields):
            return Value(a.type_name,tuple((n,self.choose(c,x,y)) for (n,x),(_,y) in zip(a.fields,b.fields)))
        raise Unsupported('concrete lane branch types')
    def expr(self,e,env):
        self.work-=1
        if self.work<0:raise Unsupported('concrete lane expression budget')
        if isinstance(e,BoolExpr):return self.mask if e.value else 0
        if isinstance(e,NameExpr) and e.name in env:return env[e.name]
        if isinstance(e,FieldExpr):
            x=self.expr(e.base,env)
            if type(x) is Value:
                for n,v in x.fields:
                    if n==e.field:return v
            raise Unsupported('concrete lane field')
        if isinstance(e,UnaryExpr) and e.op=='!':
            v=self.expr(e.expr,env)
            if self.isbit(v):return self.mask^v
        if isinstance(e,BinaryExpr):
            a,b=self.expr(e.left,env),self.expr(e.right,env)
            if e.op in ('=','==','!='):
                v=self.equal(a,b);return self.mask^v if e.op=='!=' else v
            if self.isbit(a) and self.isbit(b):
                if e.op=='&':return a&b
                if e.op=='|':return a|b
        if isinstance(e,CallExpr) and isinstance(e.callee,NameExpr):
            args=tuple(self.expr(x,env) for x in e.args);name=e.callee.name
            if name in self.products:
                fields=self.products[name].fields
                if len(args)!=len(fields) or any(not self.value_type(f.ty,a) for f,a in zip(fields,args)):raise Unsupported('concrete lane constructor')
                return Value(name,tuple((f.name,a) for f,a in zip(fields,args)))
            if name in self.functions:return self.call(name,args)
        raise Unsupported('concrete lane expression')
    def call(self,name,args):
        if name in self.stack:raise Unsupported('recursive concrete lane source')
        d=self.functions[name]
        if len(args)!=len(d.params) or any(not self.value_type(p.ty,v) for p,v in zip(d.params,args)):raise Unsupported('concrete lane parameters')
        key=name,args
        if key in self.memo:return self.memo[key]
        self.stack.add(name)
        try:
            env={p.name:x for p,x in zip(d.params,args)}
            if d.expression is not None and not d.guards:out=self.expr(d.expression,env)
            else:
                if d.expression is not None or not d.guards or d.guards[-1].condition is not None or any(g.condition is None for g in d.guards[:-1]):raise Unsupported('concrete lane ordered guards')
                # Accumulate disjoint *first matching* masks in source order,
                # independent from the BDD's reversed mux construction.
                remaining=self.mask;out=None
                for g in d.guards:
                    c=remaining if g.condition is None else self.expr(g.condition,env)&remaining
                    if c:
                        v=self.expr(g.value,env)
                        out=v if out is None else self.choose(c,v,out)
                    remaining&=self.mask^c
                    if not remaining:break
                if remaining or out is None:raise Unsupported('concrete lane uncovered guard')
            if not self.value_type(d.return_type,out):raise Unsupported('concrete lane result')
            if len(self.memo)<4096:self.memo[key]=out
            return out
        finally:self.stack.remove(name)
    def flatten(self,v):
        if self.isbit(v):return (v,)
        if type(v) is not Value:raise Unsupported('concrete lane flatten')
        return tuple(x for _,val in v.fields for x in self.flatten(val))
    def planes(self,function,sw,iw):
        f=self.functions[function]
        if len(f.params)!=2:raise Unsupported('concrete lane next')
        s,off=self.input(f.params[0].ty,0);u,end=self.input(f.params[1].ty,off)
        if off!=sw or end!=sw+iw:raise Unsupported('concrete lane layout')
        out=self.flatten(self.call(function,(s,u)))
        if len(out)!=sw:raise Unsupported('concrete lane output width')
        return out
    def results(self,function,sw,iw):
        out=self.planes(function,sw,iw)
        return tuple(sum(((b>>i)&1)<<j for j,b in enumerate(out)) for i in range(len(self.lanes)))
