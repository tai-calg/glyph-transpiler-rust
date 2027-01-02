import ctypes as C,json,random,subprocess,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from glyph.verified_bit_trace_cli import main as trace_main
from glyph.verified_bit_trace import render
from glyph.verified_bit_portfolio import prepare
from glyph.assembly_frontend import parse_compilation_model
from test_verified_bit_trace import Run,Event

class SourceRun(C.Structure):_fields_=[('ticks',C.c_uint32),('input',C.c_uint64)]
MASK=2**32-1
def ref(initial,runs):
    timer=initial&MASK;s=initial>>32&1;k=initial>>33&31;pulse=initial>>38&1;t=0;out=[]
    for n,u in runs:
        a=u&7;b=(u>>3)&3
        if a&4:timer=0
        elif a&1:timer=(timer+(-n if a&2 else n))&MASK
        pulse=0
        if b&2:s=k=0
        elif b==s:k=0
        elif n>=32-k:
            dt=32-k;s=b;k=0;pulse=int(dt==n);out.append((t+dt-1,s|64))
        else:k+=n
        t+=n
    return timer|(s<<32)|(k<<33)|(pulse<<38),out

class Composed(unittest.TestCase):
    def test_certified_composition_and_rejection(self):
        src=Path(__file__).resolve().parents[1]/'examples/verified_debounce_timer_composite.glyph'
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp);out=tmp/'out';args=[str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--output',str(out)]
            self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
            cert=json.loads((out/'certificate.json').read_text());plan=cert['plan']['trace']['projection']
            self.assertEqual(plan['source_state_positions'],list(range(32,39)))
            self.assertEqual(plan['source_input_positions'],[3,4])
            self.assertEqual(cert['plan']['trace']['complete_transition_assignments'],512)
            self.assertEqual(cert['plan']['source_width'],39)
            self.assertEqual(cert['plan']['trace']['min_pulse_spacing'],32)
            self.assertEqual(cert['plan']['mode'],'pulse-cone-final-only-composition-v2')
            fallback=tmp/'fallback';fb=[str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--force-full-block','--output',str(fallback)]
            self.assertEqual(main(fb),0);self.assertEqual(main(fb+['--verify']),0)
            lib=C.CDLL(str(out/'trace.so'));libfb=C.CDLL(str(fallback/'trace.so'));f=lib.glyph_trace_composed;ff=libfb.glyph_trace_composed
            f.argtypes=[C.c_uint64,C.POINTER(SourceRun),C.c_size_t,C.POINTER(C.c_uint64),C.c_size_t,C.POINTER(Run),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
            f.restype=C.c_int;ff.argtypes=f.argtypes;ff.restype=C.c_int
            rng=random.Random(7305);words=(C.c_uint64*4096)();projected=(Run*2048)();buf=(Event*2048)();final=C.c_uint64();written=C.c_size_t()
            for i in range(212):
                initial=rng.getrandbits(39);n=1_000_000 if i<12 else rng.randrange(1,200)
                runs=[(n,rng.randrange(32)) for _ in range(i%23)]
                if i<12:runs=[(2_000_000,rng.randrange(32)) for _ in range(50)]
                exp,events=ref(initial,runs);a=(SourceRun*len(runs))(*(SourceRun(n,u) for n,u in runs))
                self.assertEqual(f(initial,a,len(runs),words,len(words),projected,len(projected),buf,len(buf),C.byref(final),C.byref(written)),0)
                self.assertEqual(final.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:written.value]],events)
                self.assertEqual(ff(initial,a,len(runs),words,len(words),projected,len(projected),buf,len(buf),C.byref(final),C.byref(written)),0)
                self.assertEqual(final.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:written.value]],events)
                if events:
                    final.value=999;written.value=777
                    self.assertNotEqual(f(initial,a,len(runs),words,len(words),projected,len(projected),buf,len(events)-1,C.byref(final),C.byref(written)),0)
                    self.assertEqual((final.value,written.value),(999,777))
            bad=(SourceRun*2)(SourceRun(100,8),SourceRun(100,32))
            final.value=999;written.value=777
            self.assertEqual(f(0,bad,2,words,len(words),projected,len(projected),buf,len(buf),C.byref(final),C.byref(written)),1)
            self.assertEqual((final.value,written.value),(999,777))
            self.assertEqual(f(0,bad,2,words,4,projected,1,buf,len(buf),C.byref(final),C.byref(written)),1)
            c=out/'certificate.json';q=json.loads(c.read_text());q['plan']['trace']['projection']['source_state_positions'][0]=31;c.write_text(json.dumps(q));self.assertEqual(main(args+['--verify']),2)
            # The original full-state trace mode cannot enumerate 44 bits.
            self.assertEqual(trace_main([str(src),'--function','step','--pulse','deb.pulse','--output',str(tmp/'full')]),2)
            # Explicit timer payload or cross-coupling makes the true cone too large.
            self.assertEqual(trace_main([str(src),'--function','step','--pulse','deb.pulse','--project-field','timer.b31','--output',str(tmp/'wide')]),2)
            coupled=tmp/'coupled.glyph';coupled.write_text(src.read_text().replace('deb_step(s.deb,x.deb)','deb_step(s.deb,DebInput((x.deb.sample!=s.timer.b31),x.deb.reset))'))
            self.assertEqual(trace_main([str(coupled),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--output',str(tmp/'cross')]),2)
            # All generated native units compile without unresolved external
            # dependencies other than their own intra-bundle calls.
            obj=tmp/'freestanding.o';subprocess.run(['cc','-Os','-ffreestanding','-c',str(out/'compose.c'),'-o',str(obj)],check=True)
            symbols=subprocess.run(['nm','-u',str(obj)],capture_output=True,text=True,check=True).stdout
            self.assertFalse(any(x in symbols for x in ('malloc','calloc','free','memcpy','memset')))
