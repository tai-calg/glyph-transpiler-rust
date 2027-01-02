import unittest
from glyph.compiler import NameExpr,UnaryExpr,BinaryExpr,FieldExpr,TryExpr,CallExpr,walk_expr_preorder
from glyph.assembly_frontend import parse_compilation_model
from glyph.preprocessor import remap_source_lines
class FrontendLatencyEquivalence(unittest.TestCase):
    def test_preorder_preserves_occurrences_and_order(self):
        a,b=NameExpr('a'),NameExpr('b')
        expr=CallExpr(FieldExpr(a,'f'),(UnaryExpr('!',b),BinaryExpr('&',a,b),TryExpr(a)))
        nodes=list(walk_expr_preorder(expr))
        self.assertEqual([type(x).__name__ for x in nodes],['CallExpr','FieldExpr','NameExpr','UnaryExpr','NameExpr','BinaryExpr','NameExpr','NameExpr','TryExpr','NameExpr'])
        self.assertEqual([x.name for x in nodes if isinstance(x,NameExpr)],['a','b','a','b','a'])
        deep=a
        for _ in range(10000):deep=UnaryExpr('!',deep)
        self.assertEqual(sum(1 for _ in walk_expr_preorder(deep)),10001)
    def test_identity_remap_equals_full_copy(self):
        m=parse_compilation_model('>f(x:B):B\n  _ >> !x\n','plain.glyph')
        self.assertEqual(m.program,remap_source_lines(m.expanded.program,m.preprocess))
        self.assertIs(m.program,m.expanded.program)
