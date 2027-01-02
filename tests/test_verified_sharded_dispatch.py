import random,struct,unittest
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
ROOT=Path(__file__).resolve().parents[1]/'examples'
class ShardedDispatch(unittest.TestCase):
    def test_strategy_selects_local_and_rejects_random_and_dense_pulses(self):
        rng=random.Random(134)
        with Runtime() as rt,Program(rt,ROOT/'verified_mixed_crc_timer_debounce.glyph','step','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],'resident') as p:
            patterns=[
              ('sequential',[(17,rng.randrange(64)) for _ in range(512)]),
              ('sharded',[(17,32|(i&1)) for i in range(512)]),
              ('sharded',[(17,32|(i&1)) for i in range(512)]+[(30,19),(30,3)]),
              ('sequential',[(2,32)]*16)
            ]
            for expected,rows in patterns:
                for b in (Batch.runs(8,rows),Batch.packed_wire_runs(8,b''.join(struct.pack('<IQ',*r)for r in rows))):
                    self.assertEqual(p.run_strategy(123,b),expected)
                    buf=EventBuffer(b.ticks+1);z=p.execute_into(123,b,buf,'resident-sequential');ref=(z.final_state,buf.events())
                    for mode in ('resident','resident-sharded'):
                        z=p.execute_into(123,b,buf,mode);self.assertEqual((z.final_state,buf.events()),ref)
            # Samples deliberately hide almost all changes. The estimate
            # can be imperfect, but every actual input and event is processed.
            rows=[(1,rng.randrange(64)) for _ in range(2048)]
            for i in range(64):
                j=1+i*(len(rows)-2)//63
                rows[j]=rows[j-1]=(1,32)
            b=Batch.runs(8,rows);buf=EventBuffer(b.ticks+1)
            z=p.execute_into(123,b,buf,'resident-sequential');ref=z.final_state,buf.events()
            z=p.execute_into(123,b,buf);self.assertEqual((z.final_state,buf.events()),ref)
