"""Source-renamed/non-unit modular siblings with shared external controls."""
import random,tempfile,unittest
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
ROOT=Path(__file__).resolve().parents[1]/'examples'
def generated(widths,reversed_order=False):
    lines=['*Control(enable:B,down:B,reset:B)']
    for j,w in enumerate(widths):
        typ=f'Word{j}';mask=(1<<w)-1
        def expr(delta):
            carry='false';out=[]
            for i in range(w):
                x=f's.b{i}';d=delta>>i&1
                out.append(f'(({x}!=true)!=({carry}))' if d else f'({x}!=({carry}))')
                carry=f'({x}|({carry}))' if d else f'({x}&({carry}))'
            return typ+'('+','.join(out)+')'
        lines.extend(['*'+typ+'('+','.join(f'b{k}:B'for k in range(w))+')',f'>update{j}(s:{typ},u:Control):{typ}',
            '  u.reset >> '+typ+'('+','.join('true' if 45>>i&1 else 'false' for i in range(w))+')',
            '  (!u.enable) >> s','  u.down >> '+expr(-5&mask),'  _ >> '+expr(3)])
    deb=(ROOT/'verified_debounce_timer_composite.glyph').read_text().split('*DebState',1)[1].split('*Combined',1)[0]
    lines.append('*DebState'+deb.rstrip())
    order=['a','b','d'] if not reversed_order else ['d','b','a']
    types={'a':'Word0','b':'Word1','d':'DebState'}
    calls={'a':'update0(s.a,x.ctrl)','b':'update1(s.b,x.ctrl)','d':'deb_step(s.d,x.gpio)'}
    lines.extend(['*S('+','.join(f'{v}:{types[v]}'for v in order)+')','*I(ctrl:Control,gpio:DebInput)','>step(s:S,x:I):S','  _ >> S('+','.join(calls[v]for v in order)+')'])
    return '\n'.join(lines)+'\n',order
def scalar(widths,order,s,u):
    off=0;out=0
    for v in order:
        if v=='d':
            stable=s>>off&1;k=s>>(off+1)&31;b=u>>3&3;p=0
            if b&2:stable=k=0
            elif b==stable:k=0
            elif k+1==32:stable=b;k=0;p=1
            else:k+=1
            out|=(stable|k<<1|p<<6)<<off;off+=7
        else:
            w=widths['ab'.index(v)];mask=(1<<w)-1;q=s>>off&mask;a=u&7
            if a&4:q=45&mask
            elif a&1:q=(q+(-5 if a&2 else 3))&mask
            out|=q<<off;off+=w
    return out
class RootVariants(unittest.TestCase):
    def test_nonunit_reset_shared_input_permuted_state(self):
        rng=random.Random(138)
        with Runtime() as rt,tempfile.TemporaryDirectory()as t:
            f=Path(t)/'case.glyph'
            for widths,rev in [((12,17),False),((24,32),True),((16,20),True)]:
                source,order=generated(widths,rev);f.write_text(source)
                fields=[f'a.b{widths[0]-1}',f'b.b{widths[1]-1}','d.stable'];pulse='d.pulse'
                with Program(rt,f,'step',pulse,fields,'resident')as p:
                    self.assertEqual(p.source_proof_mode,'glyph.canonical-root-components-v1')
                    self.assertEqual(p.input_bits,5)
                    self.assertEqual(p.state_bits,sum(widths)+7)
                    ps=(0 if rev else sum(widths))+6
                    xs=[rng.randrange(32)for _ in range(3000)]
                    for k in range(0,2800,100):xs[k:k+64]=[9]*32+[1]*32
                    state=rng.getrandbits(p.state_bits);s=state;ev=[]
                    for i,u in enumerate(xs):
                        s=scalar(widths,order,s,u)
                        if s>>ps&1:ev.append((i,s))
                    buf=EventBuffer(len(ev));b=Batch.samples(8,xs)
                    z=p.execute_into(state,b,buf)
                    self.assertEqual((z.final_state,buf.events()),(s,tuple(ev)))
