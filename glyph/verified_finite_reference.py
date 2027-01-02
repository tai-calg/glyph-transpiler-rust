"""Memoized ordinary AST diagnostics; independent of the optimization IR.

Evaluate all original guards and output constructor arguments via
PureGlyphProgram. Cache only a raw AST Boolean/finite expression when
every input read can be conservatively identified without using the
optimizer's projection/dependency analysis. The cache is local to one
verified source function and bounded; unrecognized expressions use the
normal interpreter.
"""
from .compiler import NameExpr,FieldExpr,BoolExpr,UnaryExpr,BinaryExpr,CallExpr
from .pure_runtime import PureGlyphProgram
MAX_ENTRIES=65536
class MemoizedFiniteReference(PureGlyphProgram):
    def __init__(self,model,declaration):
        super().__init__(model)
        self.reads={};self.memo={};self.entries=0;self.hits=0;self.target=declaration.name;self.keys={};self.fields={}
        params={p.name for p in declaration.params}
        def reads(expr):
            if isinstance(expr,BoolExpr):return set()
            if isinstance(expr,NameExpr):
                return {(expr.name,None)} if expr.name in params else set()
            if isinstance(expr,FieldExpr):
                if isinstance(expr.base,NameExpr) and expr.base.name in params:return {(expr.base.name,expr.field)}
                return None
            if isinstance(expr,UnaryExpr):return reads(expr.expr)
            if isinstance(expr,BinaryExpr):
                a,b=reads(expr.left),reads(expr.right)
                return None if a is None or b is None else a|b
            return None
        def register(expr):
            xs=reads(expr)
            if xs is not None:
                # A whole-product read subsumes its individual fields.
                xs={x for x in xs if x[1] is None or (x[0],None) not in xs}
                self.reads[id(expr)]=tuple(sorted(xs,key=lambda x:(x[0],x[1] or '')))
                self.memo[id(expr)]={}
        def output(expr):
            if isinstance(expr,CallExpr) and isinstance(expr.callee,NameExpr) and expr.callee.name in self.products:
                for arg in expr.args:register(arg)
            # An identity expression is cheap; no memo needed.
        if declaration.expression is not None:output(declaration.expression)
        for guard in declaration.guards:
            if guard.condition is not None:register(guard.condition)
            output(guard.value)
    def invoke(self,function,arguments):
        self.keys.clear();self.fields.clear()
        return super().invoke(function,arguments)
    def _evaluate(self,expression,environment,call_stack,depth):
        i=id(expression);reads=self.reads.get(i)
        if reads is None or call_stack!=(self.target,):return super()._evaluate(expression,environment,call_stack,depth)
        # Actual typed ordinary interpreter input values; keys never use
        # reduced IR, certificate tables, or optimization results.
        key=self.keys.get(reads)
        if key is None:
            def value(p,f):
                if f is None:return environment[p]
                if p not in self.fields:
                    d={}
                    for name,v in environment[p].fields:d.setdefault(name,v)
                    self.fields[p]=d
                return self.fields[p][f]
            key=tuple(value(p,f) for p,f in reads);self.keys[reads]=key
        values=self.memo[i]
        if key in values:
            self.hits+=1
            return values[key]
        result=super()._evaluate(expression,environment,call_stack,depth)
        if self.entries<MAX_ENTRIES:
            values[key]=result;self.entries+=1
        return result
