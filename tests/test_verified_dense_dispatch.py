import random,unittest
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
ROOT=Path(__file__).resolve().parents[1]/'examples'
class DenseDispatch(unittest.TestCase):
    def test_dense_sparse_and_misleading_samples(self):
        rng=random.Random(137)
        with Runtime() as rt,Program(rt,ROOT/'verified_mixed_crc_timer_debounce.glyph','step','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],'resident') as p:
            patterns=[('block',[rng.randrange(64) for _ in range(4096)]),('sequential',[19]*4096),('sequential',[19,3]*16)]
            # Dense hint intentionally hides long constant intervals.
            a=[3]*4096
            for i in range(64):
                k=1+i*(len(a)-2)//63
                a[k-1]=3;a[k]=19
            patterns.append(('block',a))
            for expected,xs in patterns:
                b=Batch.samples(8,xs);self.assertEqual(p.sample_strategy(123,b),expected)
                buf=EventBuffer(len(xs)+1);z=p.execute_into(123,b,buf,'resident-raw-sequential');ref=z.final_state,buf.events()
                for mode in ('resident','resident-block'):
                    z=p.execute_into(123,b,buf,mode);self.assertEqual((z.final_state,buf.events()),ref)
