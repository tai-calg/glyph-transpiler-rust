import json,random,unittest
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite
from glyph.pure_runtime import PureGlyphProgram
from glyph.verified_finite_reference import MemoizedFiniteReference
from test_verified_finite_overlap import source,qs
class ReferenceMemo(unittest.TestCase):
    def test_same_full_ordinary_outputs_and_certificate(self):
        m=CompilationPipeline().compile_text(source(8)).model;p=prepare_finite(m,'step',qs(8))
        raw=prepare_finite(m,'step',qs(8),memo_reference=False)
        self.assertEqual(json.dumps(p.certificate(),sort_keys=True),json.dumps(raw.certificate(),sort_keys=True))
        a=PureGlyphProgram(m);b=MemoizedFiniteReference(m,a.functions['step']);rng=random.Random(71)
        for i in range(200):
            s={k:bool(rng.getrandbits(1)) for k,_ in p.state.fields};v={k:bool(rng.getrandbits(1)) for k,_ in p.input.fields}
            ctx={'s':p.state.ref(p.state.value(s)),'x':p.input.ref(p.input.value(v))}
            self.assertEqual(a.invoke('step',ctx),b.invoke('step',ctx))
        self.assertGreater(b.hits,0);self.assertGreater(b.entries,0)
    def test_ordered_guards_and_identity(self):
        src='''+Mode=A|B
*State(mode:Mode,flag:B)
*Input(reset:B,enable:B)
>step(s:State,x:Input):State
  x.reset >> State(A,false)
  s.mode==A&x.enable >> State(B,s.flag)
  s.mode==B&x.enable >> State(A,!s.flag)
  _ >> s
'''
        m=CompilationPipeline().compile_text(src).model
        a=prepare_finite(m,'step',memo_reference=False);b=prepare_finite(m,'step',memo_reference=True)
        self.assertEqual(a.certificate(),b.certificate())
