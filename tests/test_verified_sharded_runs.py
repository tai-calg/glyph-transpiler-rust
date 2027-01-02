import random,struct,unittest
from dataclasses import replace
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,TraceCapacityError
from test_verified_resident_affine_mixed import tick
ROOT=Path(__file__).resolve().parents[1]/'examples'
class ShardedRuns(unittest.TestCase):
    def test_full_and_partial_projection_native_and_packed(self):
        rng=random.Random(133)
        workloads=[
          ('verified_debounce_queue_composite.glyph','deb.pulse',['deb.stable']),
          ('verified_debounce_timer_composite.glyph','deb.pulse',['deb.stable','timer.b31']),
          ('verified_mixed_crc_timer_debounce.glyph','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable']),
          ('verified_mixed_crc_timer_debounce.glyph','control.deb.pulse',['control.deb.stable']),
          ('verified_mixed_alu_queue.glyph','q0.ack',['alu.word.p1.q15','q1.phase']),
          ('verified_gated_crc32_byte.glyph','p',['b0']),
          ('verified_wide_variable_pulse32.glyph','pulse',['word.p0.q0']),
        ]
        with Runtime() as rt:
            for name,pulse,fields in workloads:
                with Program(rt,ROOT/name,'step',pulse,fields,'resident') as p:
                    for n in (0,1,2,11,99):
                        state=rng.getrandbits(p.state_bits);rows=[];last=0
                        for j in range(n):
                            if j%4==0:last=rng.getrandbits(p.input_bits)
                            else:last^=1<<rng.randrange(p.input_bits)
                            rows.append((rng.randrange(1,90),last))
                        native=Batch.runs(p.sample_bits,rows)
                        wire=Batch.packed_wire_runs(p.sample_bits,b''.join(struct.pack('<IQ',*r)for r in rows))
                        buf=EventBuffer(native.ticks+1);v=p.execute_into(state,native,buf,'resident-sequential');ref=v.final_state,buf.events()
                        for b in (native,wire):
                            for mode in ('resident','resident-sharded','resident-sequential'):
                                v=p.execute_into(state,b,buf,mode)
                                self.assertEqual((v.final_state,buf.events()),ref,(name,fields,n,mode))
                        with self.assertRaises(ValueError):p.execute_into(state,replace(wire,ticks=wire.ticks+1),buf,'resident-sharded')
                        with self.assertRaises(ValueError):buf.events()
    def test_independent_scalar_event_boundaries_and_capacity(self):
        src=ROOT/'verified_mixed_crc_timer_debounce.glyph'
        with Runtime() as rt,Program(rt,src,'step','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],'resident') as p:
            # Local inputs change while global run boundaries differ;
            # events at start, middle and end of merged runs.
            rows=[(31,19),(1,18),(32,3),(1,2),(64,19),(3,17),(30,3),(1,2)]*100
            s=123;ev=[];t=0
            for n,u in rows:
                for _ in range(n):
                    s=tick(s,u)
                    if s>>54:ev.append((t,s))
                    t+=1
            self.assertGreater(len(ev),100)
            for b in (Batch.runs(8,rows),Batch.packed_wire_runs(8,b''.join(struct.pack('<IQ',*r)for r in rows))):
                buf=EventBuffer(len(ev))
                z=p.execute_into(123,b,buf,'resident-sharded')
                self.assertEqual((z.final_state,buf.events()),(s,tuple(ev)))
                with self.assertRaises(TraceCapacityError):p.execute_into(123,b,EventBuffer(len(ev)-1),'resident-sharded')
            long=Batch.runs(8,[(25000000,19),(25000000,3),(25000000,19),(25000000,3)])
            buf=EventBuffer(8);r=p.execute_into(123,long,buf);ref=r.final_state,buf.events()
            r=p.execute_into(123,long,buf,'resident-sharded');self.assertEqual((r.final_state,buf.events()),ref)
