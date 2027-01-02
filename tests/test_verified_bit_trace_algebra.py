import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_composed import SourceRun,ref,MASK
from test_verified_bit_trace import Run,Event
from scripts.debounce_fixture import runs_ref

def expected(initial,runs,kind):
    off=32 if kind=='saturating' else 33;io=3 if kind=='saturating' else 35
    word=initial&MASK;flag=initial>>32&1;stable=initial>>off&1;k=initial>>(off+1)&31;initpulse=initial>>(off+6)&1
    trace=[];t=0;lastpulse=initpulse
    for n,u in runs:
        if kind=='saturating':
            a=u&7
            if a&4:word=0
            elif a&1:word=max(0,min(MASK,word+(-n if a&2 else n)))
        else:
            a=u&MASK;sel=u>>32&1;keep=u>>33&1;flag=u>>34&1
            if not keep:word=(word+(-n*a if sel else n*a))&MASK
        b=(u>>io)&3;lastpulse=0
        if b&2:stable=k=0
        elif b==stable:k=0
        elif n>=32-k:
            dt=32-k;stable=b;k=0;lastpulse=int(dt==n);trace.append((t+dt-1,stable|64))
        else:k+=n
        t+=n
    full=word|((flag<<32) if kind=='variable' else 0)|(stable<<off)|(k<<(off+1))|(lastpulse<<(off+6))
    return full,trace

class Algebra(unittest.TestCase):
    def test_variable_and_saturating_final_complement(self):
        root=Path(__file__).resolve().parents[1]/'examples'
        rng=random.Random(7401)
        for kind,sw,iw,proof in [('saturating',39,5,'saturating-word'),('variable',40,37,'modular-vector')]:
            with tempfile.TemporaryDirectory() as tmp:
                d=Path(tmp);src=root/('verified_debounce_'+kind+'_composite.glyph')
                libs=[]
                for label in ('fast','full'):
                    out=d/label;args=[str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--output',str(out)]
                    if label=='full':args+=['--force-full-block']
                    self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
                    c=json.loads((out/'certificate.json').read_text())
                    if label=='fast':self.assertIn(proof,[x.get('kind') for x in c['plan']['complement_proofs']])
                    lib=C.CDLL(str(out/'trace.so'));fn=lib.glyph_trace_composed
                    fn.argtypes=[C.c_uint64,C.POINTER(SourceRun),C.c_size_t,C.POINTER(C.c_uint64),C.c_size_t,C.POINTER(Run),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)];fn.restype=C.c_int;libs.append((lib,fn))
                words=(C.c_uint64*4096)();proj=(Run*2048)();buf=(Event*2048)();f=C.c_uint64();got=C.c_size_t()
                for i in range(112):
                    init=rng.getrandbits(sw)
                    runs=[(2_000_000,rng.getrandbits(iw)) for _ in range(50)] if i<12 else [(rng.randrange(1,10000),rng.getrandbits(iw)) for _ in range(i%29)]
                    exp,trace=expected(init,runs,kind);arr=(SourceRun*len(runs))(*(SourceRun(n,u) for n,u in runs))
                    for _,fn in libs:
                        self.assertEqual(fn(init,arr,len(runs),words,len(words),proj,len(proj),buf,len(buf),C.byref(f),C.byref(got)),0)
                        self.assertEqual(f.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:got.value]],trace)
