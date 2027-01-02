import random,tempfile,unittest
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,TraceCapacityError
from test_verified_resident_affine_mixed import tick
from test_verified_resident_affine_lut import source as multi_source,tick as multi_tick
from test_verified_resident_affine_key import source as key_source
ROOT=Path(__file__).resolve().parents[1]/'examples'
class DenseBlock(unittest.TestCase):
    def test_multiple_native_layouts_and_fallback(self):
        rng=random.Random(136)
        with Runtime() as rt:
            cases=[
                ('verified_debounce_queue_composite.glyph','deb.pulse',['deb.stable']),
                ('verified_mixed_crc_timer_debounce.glyph','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable']),
                ('verified_mixed_alu_queue.glyph','q0.ack',['alu.word.p1.q15','q1.phase']),
                ('verified_wide_variable_pulse32.glyph','pulse',['word.p0.q0']),
                ('verified_gated_crc32_byte.glyph','p',['b0']),
            ]
            for name,pulse,fields in cases:
                with Program(rt,ROOT/name,'step',pulse,fields,'resident') as p:
                    for n in (0,1,7,8,9,31,127,2049):
                        xs=[rng.getrandbits(p.input_bits) for _ in range(n)];state=rng.getrandbits(p.state_bits);buf=EventBuffer(n+1);b=Batch.samples(p.sample_bits,xs)
                        z=p.execute_into(state,b,buf,'resident-raw-sequential');ref=z.final_state,buf.events()
                        for mode in ('resident','resident-block'):
                            z=p.execute_into(state,b,buf,mode)
                            self.assertEqual((z.final_state,buf.events()),ref,(name,n,mode))
                    if p.input_bits<p.sample_bits:
                        b=Batch.samples(p.sample_bits,[1<<p.input_bits])
                        with self.assertRaises(ValueError):p.execute_into(0,b,EventBuffer(1),'resident-block')
    def test_exact_widths_keys_and_arbitrary_events(self):
        rng=random.Random(1362)
        with Runtime() as rt,tempfile.TemporaryDirectory() as t:
            fn=Path(t)/'temp.glyph'
            for widths in ((8,9,12,16),(11,11,11,11,11),(15,17,13,14)):
                fn.write_text(multi_source(widths))
                with Program(rt,fn,'step','f.p',[f'w{j}.b{w-1}' for j,w in enumerate(widths)],'resident') as p:
                    state=rng.getrandbits(p.state_bits);s=state;xs=[rng.getrandbits(p.input_bits) for _ in range(4001)];ev=[]
                    for i,u in enumerate(xs):
                        s=multi_tick(widths,s,u)
                        if s>>sum(widths):ev.append((i,s))
                    buf=EventBuffer(len(ev));z=p.execute_into(state,Batch.samples(p.sample_bits,xs),buf,'resident-block')
                    self.assertEqual((z.final_state,buf.events()),(s,tuple(ev)))
            for keys in (0,1,4,5):
                fn.write_text(key_source(keys))
                with Program(rt,fn,'step','f.p',['w.b15'],'resident') as p:
                    state=rng.getrandbits(17);x=state&65535;xs=[rng.getrandbits(p.input_bits) for _ in range(777)];ev=[];flagbit=max(1,keys)
                    for i,u in enumerate(xs):
                        x=(x>>1)|(((x^(x>>1)^((u&((1<<keys)-1)).bit_count()))&1)<<15)
                        if u>>flagbit:ev.append((i,x|65536))
                    buf=EventBuffer(len(ev));z=p.execute_into(state,Batch.samples(p.sample_bits,xs),buf,'resident-block')
                    self.assertEqual((z.final_state,buf.events()),(x|((xs[-1]>>flagbit)<<16),tuple(ev)))
    def test_independent_crc_scalar_and_capacity(self):
        src=ROOT/'verified_mixed_crc_timer_debounce.glyph';rng=random.Random(1363)
        with Runtime() as rt,Program(rt,src,'step','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],'resident') as p:
            xs=[rng.randrange(64) for _ in range(10001)]
            for i in range(7,9900,80):xs[i:i+64]=[19]*32+[3]*32
            s=123;ev=[]
            for i,u in enumerate(xs):
                s=tick(s,u)
                if s>>54:ev.append((i,s))
            self.assertGreater(len(ev),100)
            b=Batch.samples(8,xs);buf=EventBuffer(len(ev));z=p.execute_into(123,b,buf,'resident-block')
            self.assertEqual((z.final_state,buf.events()),(s,tuple(ev)))
            with self.assertRaises(TraceCapacityError):p.execute_into(123,b,EventBuffer(len(ev)-1),'resident-block')

    def test_all_joint_byte_keys(self):
        src=ROOT/'verified_mixed_crc_timer_debounce.glyph';rng=random.Random(1364)
        with Runtime() as rt,Program(rt,src,'step','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],'resident') as p:
            for key in range(256):
                # Pulse reset holds no events; timer controls vary independently.
                xs=[32|(rng.randrange(8)<<1)|(key>>j&1) for j in range(8)]
                state=rng.getrandbits(55);s=state
                for u in xs:s=tick(s,u)
                buf=EventBuffer(0);z=p.execute_into(state,Batch.samples(8,xs),buf,'resident-block')
                self.assertEqual((z.final_state,buf.events()),(s,()))
