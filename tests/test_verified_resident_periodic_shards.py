import random,tempfile,unittest
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,TraceCapacityError
from test_verified_resident_variable_mixed import tick
from test_verified_bit_trace_finite_final import qstep
ROOT=Path(__file__).resolve().parents[1]/'examples'
def finite_period(s,pattern,n):
    seen={};i=0
    while i<n:
        if s in seen:
            cycle=i-seen[s];left=n-i;n=i+left%cycle;seen.clear()
            if i==n:break
        seen[s]=i
        for u in pattern:s=qstep(s,u)
        i+=1
    return s
class PeriodicMixed(unittest.TestCase):
    def test_long_constant_transient_and_eventful(self):
        with Runtime() as rt,Program(rt,ROOT/'verified_debounce_timer_composite.glyph','step','deb.pulse',['deb.stable','timer.b31']) as p:
            # No recurring pulse while modulo timer never repeats.
            for pattern,reps,tail,expected,events in [
                (bytes([1,9,9,9]),25000000,0,100000123|(3<<33),()),
                (bytes([9]),100000000,0,100000123|(1<<32),((31,155|(1<<32)|(1<<38)),)),
                (bytes([1,9,9,9]),24999999,3,100000122|(2<<33),()),
            ]:
                b=Batch.periodic(8,pattern,reps,tail);buf=EventBuffer(20);z=p.execute_into(123,b,buf)
                self.assertEqual((z.final_state,buf.events()),(expected,events))
            # Repeated pulse cycle is not eligible for zero-event skip.
            pat=bytes([9]*35+[1]*35);b=Batch.periodic(8,pat,20,0);buf=EventBuffer(100);v=p.execute_into(123,b,buf)
            s,k,q=0,0,123;ev=[]
            for j,u in enumerate(pat*20):
                q=(q+1)&0xffffffff;b0=u>>3&1;pulse=0
                if b0==s:k=0
                else:
                    k+=1
                    if k==32:s=b0;k=0;pulse=1
                if pulse:ev.append((j,q|(s<<32)|(1<<38)))
            self.assertGreater(len(ev),30);self.assertEqual((v.final_state,buf.events()),(q|(s<<32)|(k<<33),tuple(ev)))
            with self.assertRaises(TraceCapacityError):p.execute_into(123,b,EventBuffer(1))
    def test_variable_and_finite_independent_period(self):
        rng=random.Random(121)
        with Runtime() as rt,Program(rt,ROOT/'verified_mixed_alu_queue.glyph','step','q0.ack',['alu.word.p1.q15','q1.phase']) as p:
            for L in (1,3,17,64):
                pat=[(rng.getrandbits(35)|(4<<35)|(rng.randrange(8)<<38)) for _ in range(L)]
                reps=100_000_000//L;tail=100_000_000%L
                st=rng.getrandbits(47);w=st&0xffffffff
                d=sum(0 if u>>33&1 else -(u&0xffffffff) if u>>32&1 else u&0xffffffff for u in pat)
                w=(w+d*reps)&0xffffffff
                for u in pat[:tail]:w=(w+(0 if u>>33&1 else -(u&0xffffffff) if u>>32&1 else u&0xffffffff))&0xffffffff
                q1=finite_period(st>>40&127,[u>>38&7 for u in pat],reps)
                for u in pat[:tail]:q1=qstep(q1,u>>38&7)
                flag=(pat[tail-1] if tail else pat[-1])>>34&1
                expected=w|(flag<<32)|(q1<<40)
                raw=Batch.samples(64,pat).data;b=Batch.periodic(64,raw,reps,tail);buf=EventBuffer(0)
                v=p.execute_into(st,b,buf);self.assertEqual((v.final_state,buf.events()),(expected,()))
