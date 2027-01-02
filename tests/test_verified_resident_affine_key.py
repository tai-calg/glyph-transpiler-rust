import unittest,tempfile,random
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
def source(keys):
    inputs=','.join(f'x{i}:B' for i in range(max(1,keys)))
    feedback='(s.b0!=s.b1)'
    for i in range(keys):feedback=f'({feedback}!=u.x{i})'
    return '\n'.join(['*W('+','.join(f'b{i}:B' for i in range(16))+')',
      '*U('+inputs+')','>f(s:W,u:U):W','  _ >> W('+','.join([f's.b{i+1}' for i in range(15)]+[feedback])+')',
      '*Flag(p:B)','*FI(x:B)','>flag(s:Flag,u:FI):Flag','  _ >> Flag(u.x)',
      '*S(w:W,f:Flag)','*I(u:U,f:FI)','>step(s:S,u:I):S','  _ >> S(f(s.w,u.u),flag(s.f,u.f))'])+'\n'
class AffineKey(unittest.TestCase):
    def test_zero_four_and_five_key_boundaries(self):
        randomizer=random.Random(127)
        with Runtime() as rt,tempfile.TemporaryDirectory() as t:
            fn=Path(t)/'source.glyph'
            for keys in (0,1,4,5):
                fn.write_text(source(keys))
                with Program(rt,fn,'step','f.p',['w.b15'],'resident') as p:
                    groups=p.resident_proof['plan']['groups'];g=next(g for g in groups if 'affine_proof' in g)
                    self.assertEqual(len(g['input_bits']),keys)
                    st=randomizer.getrandbits(17);x=st&65535;ev=[];runs=[];time=0;flagbit=max(1,keys)
                    for u in range(1<<max(1,keys)):
                        for length in (1,2,17,128,257):
                            value=u|((int(length==1))<<flagbit);runs.append((length,value))
                            for _ in range(length):
                                x=(x>>1)|(((x^(x>>1)^((u&((1<<keys)-1)).bit_count()))&1)<<15)
                                if value>>flagbit:ev.append((time,x|65536))
                                time+=1
                    buf=EventBuffer(len(ev));z=p.execute_into(st,Batch.runs(p.sample_bits,runs),buf)
                    self.assertEqual((z.final_state,buf.events()),(x,tuple(ev)))
