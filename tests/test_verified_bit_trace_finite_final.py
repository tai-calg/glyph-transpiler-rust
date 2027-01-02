import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_composed import SourceRun
from test_verified_bit_trace import Event
from scripts.debounce_fixture import runs_ref
def qstep(s,u):
    if u&4:return 0
    lo=s&1;hi=s>>1&1;busy=s>>2&1;phase=s>>6&1
    req=u&1;service=u>>1&1
    deq=(not busy)&service&(lo|hi);inc=req&((not(lo&hi))|deq)
    only_inc=inc&(~deq&1);only_dec=deq&(~inc&1)
    ack=busy&service
    return (lo^(inc!=deq))|((hi^((only_inc&lo)|(only_dec&(not lo))))<<1)|(((busy&(not service))|deq)<<2)|(ack<<3)|((req&(not inc))<<4)|(inc<<5)|((phase!=ack)<<6)

def qspan(s,u,n):
    path=[];seen={}
    while n and s not in seen:seen[s]=len(path);path.append(s);s=qstep(s,u);n-=1
    if n:
        n%=len(path)-seen[s]
        for _ in range(n):s=qstep(s,u)
    return s

def ref(init,runs):
    q=init&127
    for n,u in runs:q=qspan(q,u&7,n)
    s,k,events=runs_ref(32,[(n,u>>3&3) for n,u in runs],init>>7&1,init>>8&31)
    ticks=sum(n for n,u in runs);pulse=int(bool(events and events[-1][0]==ticks-1)) if ticks else init>>13&1
    return q|(s<<7)|(k<<8)|(pulse<<13),[(t,v|64) for t,v in events]
class FiniteFinal(unittest.TestCase):
    def test_complete_queue_source_and_stream(self):
        src=Path(__file__).resolve().parents[1]/'examples/verified_debounce_queue_composite.glyph'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);out=d/'stream'
            a=[str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--stream','--output',str(out)]
            self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
            cert=json.loads((out/'certificate.json').read_text());self.assertEqual(cert['plan']['mode'],'pulse-cone-native-stream-v3')
            self.assertTrue(any(p.get('kind')=='finite-final' for p in cert['plan']['complement_proofs']))
            lib=C.CDLL(str(out/'trace.so'));r=lib.glyph_trace_stream_runs;s=lib.glyph_trace_stream_samples
            r.argtypes=[C.c_uint64,C.POINTER(SourceRun),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
            s.argtypes=[C.c_uint64,C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
            f=C.c_uint64();w=C.c_size_t();buf=(Event*10000)();rng=random.Random(8001)
            def check(init,runs,raw=True):
                exp,events=ref(init,runs);a=(SourceRun*len(runs))(*(SourceRun(n,u) for n,u in runs))
                self.assertEqual(r(init,a,len(a),buf,len(buf),C.byref(f),C.byref(w)),0)
                self.assertEqual(f.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],events)
                if raw:
                    samples=[u for n,u in runs for _ in range(n)];a=(C.c_uint8*len(samples))(*samples)
                    self.assertEqual(s(init,a,len(a),buf,len(buf),C.byref(f),C.byref(w)),0)
                    self.assertEqual(f.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],events)
            for q in range(128):
                for u in range(8):check(q,[(1,u)])
            for i in range(100):
                init=rng.getrandbits(14)
                check(init,[(rng.randrange(1,200),rng.randrange(32)) for _ in range(i%11)])
            check(0,[(1,i%8) for i in range(130000)]+[(1000,9)])
            for i in range(16):
                check(rng.getrandbits(14),[(2000000,rng.randrange(32)) for _ in range(50)],False)
            p=next(x for x in cert['plan']['complement_proofs'] if x.get('kind')=='finite-final');p['table_sha256']='0'*64;(out/'certificate.json').write_text(json.dumps(cert))
            self.assertEqual(main(a+['--verify']),2)
