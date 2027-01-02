"""Per-invocation pure Boolean concrete diagnostic call sharing.

Only standalone acyclic Boolean-product RTL source admitted by lower_rtl
may use this diagnostic. The concrete interpreter is still the original
PureGlyphProgram, including its type checking and guard evaluation. No
results cross user scenarios, effects, or mutable values. An explicit proof-local
mode shares immutable typed function calls among diagnostic points of the same
source-only check; its cache is discarded before the proof returns.
"""
from .pure_runtime import PureGlyphProgram,ProductValue
class MemoBooleanProgram(PureGlyphProgram):
    def __init__(self,model,*,proof_diagnostics_batch=False):
        super().__init__(model);self._memo={};self._proof_diagnostics_batch=proof_diagnostics_batch
    def invoke(self,function,arguments):
        if not self._proof_diagnostics_batch:self._memo.clear()
        try:return super().invoke(function,arguments)
        finally:
            if not self._proof_diagnostics_batch:self._memo.clear()
    def clear_diagnostic_batch(self):
        self._memo.clear()
    def _call_function(self,declaration,arguments,call_stack,depth):
        # lower_rtl has already checked acyclic calls, with at most 64
        # function declarations and PureGlyphProgram built-in depth>=256.
        # Reject recursion and depth failures even before cache lookup.
        if depth>=self.max_call_depth or declaration.name in call_stack:
            return super()._call_function(declaration,arguments,call_stack,depth)
        if not all(type(x) in (bool,ProductValue) for x in arguments):
            return super()._call_function(declaration,arguments,call_stack,depth)
        key=declaration.name,tuple(arguments)
        try:
            if key in self._memo:return self._memo[key]
        except TypeError:return super()._call_function(declaration,arguments,call_stack,depth)
        v=super()._call_function(declaration,arguments,call_stack,depth)
        if type(v) in (bool,ProductValue) and len(self._memo)<4096:self._memo[key]=v
        return v
