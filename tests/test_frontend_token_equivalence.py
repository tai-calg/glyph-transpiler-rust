import random,unittest,string
from glyph.compiler import lex_expr,_lex_expr_reference,parse_type,_TypeParser,GlyphError
class FrontendTokenEquivalence(unittest.TestCase):
    def test_ascii_and_unicode_differential(self):
        rng=random.Random(129)
        def outcome(fn,s):
            try:return ('token',fn(s))
            except GlyphError as e:return ('error',str(e))
        atoms=['0.','123.456','a0','_','true','false','True','0..1','<=','>=','!=','==','!','<','>','(',')','&','|','?',',','\x1c','\t','\r\n','日本語','３.８','²','β','\u2003','@','\0']
        for ch in map(chr,range(128)):
            for s in (ch,'a'+ch+'0','1'+ch+'=x'):
                self.assertEqual(outcome(lex_expr,s),outcome(_lex_expr_reference,s))
        for _ in range(10000):
            s=''.join(rng.choices(atoms,k=rng.randint(0,40)))
            self.assertEqual(outcome(lex_expr,s),outcome(_lex_expr_reference,s))
        for _ in range(10000):
            s=''.join(rng.choices(string.printable,k=rng.randint(0,100)))
            self.assertEqual(outcome(lex_expr,s),outcome(_lex_expr_reference,s))
    def test_types_identical_and_errors_unmodified(self):
        for s in ('B',' B ','u32','Fn<(A,B),R<C,D>>','()','Ａ<β>','A<>','A<','A$'):
            try:old=_TypeParser(s.strip()).parse()
            except GlyphError as e:
                with self.assertRaises(GlyphError) as ctx:parse_type(s)
                self.assertEqual(str(ctx.exception),str(e))
            else:self.assertEqual(parse_type(s),old);self.assertEqual(parse_type(s),old)
