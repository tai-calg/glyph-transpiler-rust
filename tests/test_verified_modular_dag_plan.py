import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_modular_dag_plan import plan,cross_check
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
from test_verified_bit_trace_wide_variable import reference
ROOT=Path(__file__).resolve().parents[1]/'examples'
class DirectModularPlan(unittest.TestCase):
    def test_projected_bytes_complete_and_native(self):
        raw=(ROOT/'verified_wide_variable_pulse32.glyph').read_text()
        pred='&'.join('s.word.p0.q'+str(i) for i in range(16));part='Part('+','.join('false' for _ in range(16))+')'
        reset=raw.replace(f'x.keep >> State(s.word,(x.marker&({pred})))',f'(x.keep&x.sel) >> State(x.arg,(x.marker&({pred})))\n  x.keep >> State(Word({part},{part}),(x.marker&({pred})))')
        rng=random.Random(116)
        with Runtime() as rt,tempfile.TemporaryDirectory() as td:
            for i,source in enumerate((raw,reset,raw.replace(pred,'!s.word.p0.q0'),reset.replace(pred,'s.word.p0.q0'))):
                f=Path(td)/f'{i}.glyph';f.write_text(source)
                m=parse_compilation_model(source,str(f))
                for fields in ([],['word.p0.q0'],['word.p1.q15'],['word.p0.q5','word.p1.q2']):
                    data,proof=plan(m,'step','pulse',fields)
                    self.assertTrue(cross_check(m,'step','pulse',fields,data,proof))
                    with self.assertRaises(ValueError):cross_check(m,'step','pulse',fields,data[:-1]+bytes([data[-1]^1]),proof)
                fields=['word.p0.q0'];data,proof=plan(m,'step','pulse',fields)
                with Program(rt,f,'step','pulse',fields) as p:
                    lib,oldctx,oldblob=p._engines['resident'];blob=C.create_string_buffer(data);ctx=(C.c_uint64*((lib.glyph_resident_context_size()+7)//8))()
                    self.assertEqual(lib.glyph_resident_init(ctx,blob,len(data)),0)
                    for n in (0,1,63,64,1025,12345):
                        x=[rng.getrandbits(35) for _ in range(n)];s=rng.getrandbits(33);b=Batch.samples(64,x)
                        out=EventBuffer(n);pp=p.execute_into(s,b,out);gold=(pp.final_state,out.events())
                        end=C.c_uint64();w=C.c_size_t();buf=EventBuffer(n)
                        self.assertEqual(lib.glyph_resident_samples(ctx,s,C.c_char_p(b.data),b.n,buf._data,n,C.byref(end),C.byref(w)),0)
                        buf._written=w.value;self.assertEqual((end.value,buf.events()),gold)
                        ref=reference(s,[(1,u) for u in x],32,16 if i<2 else 1,65535 if i<2 else int(i==3),proof['projection']['source_state_positions'],i%2==1)
                        self.assertEqual((end.value,buf.events()),(ref[0],tuple(ref[1])))

    def test_explicit_direct_session_and_canonical_same_trace(self):
        from unittest.mock import patch
        f=ROOT/'verified_wide_variable_pulse32.glyph'
        fields=['word.p0.q0'];b=Batch.runs(64,[(100_000_000,(1<<34)|3)])
        with Runtime() as r,Program(r,f,'step','pulse',fields) as canonical:
            a=EventBuffer(5000);v=canonical.execute_into(17,b,a)
            gold=(v.final_state,a.events())
            with patch('glyph.verified_bit_portfolio.prepare',side_effect=AssertionError('direct-only must not build BDD')):
                with Program.from_dag_modular(r,f,'step','pulse',fields,cross_check=False) as p:
                    z=p.execute_into(17,b,a);self.assertEqual((z.final_state,a.events()),gold)
                    self.assertEqual(p._plan_bytes,canonical._plan_bytes);self.assertFalse(p.resident_proof['source']['cross_checked'])
            with Program.from_dag_modular(r,f,'step','pulse',fields) as p:
                self.assertTrue(p.resident_proof['source']['cross_checked'])
                self.assertEqual(p._plan_bytes,canonical._plan_bytes)
