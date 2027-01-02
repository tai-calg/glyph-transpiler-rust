"""Independent explicit scalar recurrences across nibble boundaries/fallback."""
import random,tempfile,unittest
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
def source(widths):
    chunks=[];states=[];inputs=[];steps=[]
    for j,w in enumerate(widths):
        word=f'W{j}';inp=f'U{j}';fn=f'f{j}'
        chunks.extend([f'*{word}('+','.join(f'b{k}:B' for k in range(w))+')',
            f'*{inp}(x:B)',f'>{fn}(s:{word},u:{inp}):{word}',
            '  _ >> '+word+'('+','.join([f's.b{k+1}' for k in range(w-1)]+[f'((s.b0!=s.b1)!=u.x)'])+')'])
        states.append(f'w{j}:{word}');inputs.append(f'u{j}:{inp}');steps.append(f'{fn}(s.w{j},u.u{j})')
    chunks+=['*Flag(p:B)','*FlagInput(x:B)','>flag(s:Flag,u:FlagInput):Flag','  _ >> Flag(u.x)',
             '*S('+','.join(states+['f:Flag'])+')','*I('+','.join(inputs+['f:FlagInput'])+')',
             '>step(s:S,u:I):S','  _ >> S('+','.join(steps+['flag(s.f,u.f)'])+')']
    return '\n'.join(chunks)+'\n'
def tick(widths,s,u):
    out=0;off=0
    for j,w in enumerate(widths):
        x=s>>off&((1<<w)-1);y=(x>>1)|(((x^(x>>1)^(u>>j))&1)<<(w-1));out|=y<<off;off+=w
    return out|((u>>len(widths)&1)<<off)
class AffineLut(unittest.TestCase):
    def test_widths_and_pool_and_fallback(self):
        rng=random.Random(126)
        with tempfile.TemporaryDirectory() as tmp,Runtime() as rt:
            for widths in ((8,9,12,16),(15,17,13,14),(11,11,11,11,11)):
                fn=Path(tmp)/'s.glyph';fn.write_text(source(widths));fields=[f'w{j}.b{w-1}' for j,w in enumerate(widths)]
                with Program(rt,fn,'step','f.p',fields,'resident') as p:
                    self.assertEqual(p._plan_bytes[:8],b'GLYRES04')
                    for n in [0,17,1200]:
                        st=rng.getrandbits(sum(widths)+1);s=st;xs=[rng.getrandbits(len(widths)+1) for _ in range(n)];ev=[]
                        for j,u in enumerate(xs):
                            s=tick(widths,s,u)
                            if s>>sum(widths):ev.append((j,s))
                        for b in (Batch.samples(p.sample_bits,xs),Batch.runs(p.sample_bits,[(1,u) for u in xs])):
                            z=p.execute_into(st,b,buf:=EventBuffer(n+1))
                            self.assertEqual((z.final_state,buf.events()),(s,tuple(ev)))
                    # Long multi-bit power selection and reset-free periods,
                    # checked by scalar recurrence on independent inputs.
                    pat=[0,1,0,2];n=16387;st=rng.getrandbits(sum(widths)+1);s=st
                    for i in range(n):s=tick(widths,s,pat[i%4])
                    for b in (Batch.periodic(p.sample_bits,Batch.samples(p.sample_bits,pat).data,n//4,n%4),Batch.runs(p.sample_bits,[(n,1)])):
                        expected=s
                        if b.mode=='runs':
                            expected=st
                            for i in range(n):expected=tick(widths,expected,1)
                        z=p.execute_into(st,b,buf:=EventBuffer(0));self.assertEqual((z.final_state,buf.events()),(expected,()))
