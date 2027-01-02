import random,tempfile,unittest,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_typed_composition import plan,cross_check
from glyph.verified_region import Unsupported
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
from test_verified_resident_affine_mixed import tick,period_crc
ROOT=Path(__file__).resolve().parents[1]/'examples'
SOURCE=ROOT/'verified_mixed_crc_timer_debounce.glyph'
PULSE='control.deb.pulse'
FIELDS=['crc.b15','control.timer.b31','control.deb.stable']
class TypedComposition(unittest.TestCase):
    def test_global_proof_and_projection_variants(self):
        for src,pulse,fieldsets in [(SOURCE,PULSE,[FIELDS,['crc.b0'],['control.timer.b0'],['control.deb.stable']]),(ROOT/'verified_debounce_timer_composite.glyph','deb.pulse',[['deb.stable','timer.b31'],['timer.b0'],['deb.stable']])]:
            m=parse_compilation_model(src.read_text(),str(src))
            for fields in fieldsets:
                d,c=plan(m,'step',pulse,fields)
                self.assertTrue(cross_check(m,'step',pulse,fields,d,c))
    def test_nonindependent_rejected(self):
        # One child now observes another domain. The optimized proof route
        # cannot assume independence, even if the function remains well typed.
        src=SOURCE.read_text().replace('crc_step(s.crc,x.crc)','crc_step(s.crc,CrcInput(s.control.deb.stable))')
        m=parse_compilation_model(src,'dependent.glyph')
        with self.assertRaises(Unsupported):plan(m,'step',PULSE,FIELDS)
    def test_native_exact_direct_and_dual(self):
        rng=random.Random(124)
        with Runtime() as rt:
            with Program.from_typed_composition(rt,SOURCE,'step',PULSE,FIELDS) as checked,Program.from_typed_composition(rt,SOURCE,'step',PULSE,FIELDS,cross_check=False) as direct:
                self.assertEqual(checked._plan_bytes,direct._plan_bytes)
                self.assertTrue(checked.resident_proof['source']['cross_checked'])
                self.assertFalse(direct.resident_proof['source']['cross_checked'])
                for n in [0,1,31,1000,8193]:
                    st=rng.getrandbits(55);s=st;xs=[rng.randrange(64) for i in range(n)]
                    if n>=64:xs[1:33]=[19]*32
                    ev=[]
                    for i,u in enumerate(xs):
                        s=tick(s,u)
                        if s>>54:ev.append((i,s))
                    for p in [checked,direct]:
                        buf=EventBuffer(n+1);z=p.execute_into(st,Batch.samples(8,xs),buf)
                        self.assertEqual((z.final_state,buf.events()),(s,tuple(ev)))
                pat=[3,19,19,19];buf=EventBuffer(0);z=direct.execute_into(123,Batch.periodic(8,bytes(pat),25_000_000,0),buf)
                self.assertEqual((z.final_state,buf.events()),(period_crc(123,pat,25_000_000,0)|(100_000_000<<16)|(3<<49),()))
                with tempfile.TemporaryDirectory() as t:
                    folder=Path(t)/'plan';pin=direct.export_pinned_plan(folder)
                    with Program.from_pinned_plan(rt,SOURCE,'step',PULSE,FIELDS,folder,pin) as p:
                        self.assertEqual(p.execute_into(123,Batch.periodic(8,bytes(pat),25_000_000,0),EventBuffer(0)).final_state,z.final_state)
