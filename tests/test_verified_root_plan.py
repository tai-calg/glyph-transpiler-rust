import random,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_root_plan import prepare
from glyph.verified_typed_composition import decompose
from glyph.verified_region import Unsupported
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
from test_verified_resident_affine_mixed import tick,period_crc
ROOT=Path(__file__).resolve().parents[1]/'examples'
class RootPlan(unittest.TestCase):
    def test_complete_canonical_comparison(self):
        for name,pulse,fields in [
            ('verified_debounce_timer_composite.glyph','deb.pulse',['deb.stable','timer.b31']),
            ('verified_mixed_crc_timer_debounce.glyph','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable']),
        ]:
            f=ROOT/name;raw=f.read_bytes();m=parse_compilation_model(raw.decode(),str(f))
            d,p,s,g=prepare(m,raw,'step',pulse,fields,cross_check=True)
            self.assertTrue(s['cross_checked']);self.assertGreater(s['diagnostic_assignments'],64)
    def test_flattened_sparse_groups_and_shared_input(self):
        # No typed child composition. A pulse state sits between LFSR bits
        # and shares the same external input. Exact supports prove independence.
        names=['b0','p',*[f'b{j}' for j in range(1,16)]]
        args=['s.b1','(s.p!=u.x)',*[f's.b{j+1}' for j in range(1,15)],'((s.b0!=s.b1)!=u.x)']
        raw=('*S('+','.join(n+':B' for n in names)+')\n*I(x:B)\n>step(s:S,u:I):S\n  _ >> S('+','.join(args)+')\n').encode()
        m=parse_compilation_model(raw.decode(),'flat.glyph')
        with self.assertRaises(Unsupported):decompose(m,'step')
        _,proof,sc,pc=prepare(m,raw,'step','p',['b15'],cross_check=True)
        self.assertEqual(sorted(len(x) for x in pc['groups']),[1,16])
        def scalar(s,u):
            word=(s&1)|((s>>2)<<1);pulse=(s>>1&1)^u
            word=(word>>1)|(((word^(word>>1)^u)&1)<<15)
            return (word&1)|(pulse<<1)|((word>>1)<<2)
        with tempfile.TemporaryDirectory() as d,Runtime() as rt:
            path=Path(d)/'flat.glyph';path.write_bytes(raw)
            with Program.from_root_components(rt,path,'step','p',['b15'],cross_check=False) as p:
                rng=random.Random(130);initial=rng.getrandbits(17);s=initial;xs=[rng.randrange(2) for i in range(2048)];ev=[]
                for i,u in enumerate(xs):
                    s=scalar(s,u)
                    if s&2:ev.append((i,s))
                b=EventBuffer(len(ev));z=p.execute_into(initial,Batch.samples(8,xs),b)
                self.assertEqual((z.final_state,b.events()),(s,tuple(ev)))
        # Cross-state dependence joins the pulse and 16-bit affine group,
        # thereby rejecting finite/affine shard selection, rather than
        # incorrectly treating the two groups as independent.
        bad=raw.replace(b'(s.p!=u.x)',b'(s.p!=s.b0)')
        m=parse_compilation_model(bad.decode(),'coupled.glyph')
        with self.assertRaises(Unsupported):prepare(m,bad,'step','p',['b15'])
    def test_long_source_and_plan_pin(self):
        source=ROOT/'verified_mixed_crc_timer_debounce.glyph';fields=['crc.b15','control.timer.b31','control.deb.stable'];pulse='control.deb.pulse'
        with Runtime() as rt,Program.from_root_components(rt,source,'step',pulse,fields,cross_check=False) as p, tempfile.TemporaryDirectory() as t:
            b=EventBuffer(0);batch=Batch.periodic(8,bytes([3,19,19,19]),25000000,0)
            state=period_crc(123,[3,19,19,19],25000000,0)|(100000000<<16)|(3<<49)
            self.assertEqual((p.execute_into(123,batch,b).final_state,b.events()),(state,()))
            directory=Path(t)/'plan';pin=p.export_pinned_plan(directory)
            with Program.from_pinned_plan(rt,source,'step',pulse,fields,directory,pin) as q:
                self.assertEqual(q.execute_into(123,batch,b).final_state,state)
