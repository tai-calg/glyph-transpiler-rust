import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_wide import Event
from test_verified_bit_trace_joint_affine import crc,TARGET
from test_verified_bit_trace_periodic_stream import crc_periodic
class RawPeriod(unittest.TestCase):
    def test_full_buffer_equality_and_near_period_fallback(self):
        src=Path(__file__).resolve().parents[1]/'examples/verified_gated_crc32_byte.glyph';rng=random.Random(9101)
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'out';a=[str(src),'--function','step','--pulse','p','--project-field','b0','--auto-stream','--output',str(out)];self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
            cert=json.loads((out/'certificate.json').read_text());self.assertEqual(cert['plan']['raw_detector']['mode'],'raw-exact-period-prefix-v1')
            lib=C.CDLL(str(out/'trace.so'));f=lib.glyph_wide_trace_samples;f.argtypes=[C.c_uint64,C.POINTER(C.c_uint16),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
            end=C.c_uint64();n=C.c_size_t();buf=(Event*1000)()
            for length in (2,7,16,63,127,256):
                pat=[rng.randrange(256) for _ in range(length)];pat[0]=0;pat[1]=127;size=1000000+length;reps,tail=divmod(size,length);xs=pat*reps+pat[:tail];arr=(C.c_uint16*size)(*xs);init=rng.getrandbits(33)
                expected=crc_periodic(init,pat,reps,tail);self.assertEqual(f(init,arr,size,None,0,C.byref(end),C.byref(n)),0);self.assertEqual((end.value,n.value),(expected,0))
                # Corrupt at the very end, beyond bounded detector prefix.
                size=20003;reps,tail=divmod(size,length);xs=pat*reps+pat[:tail];xs[-1]^=128;arr=(C.c_uint16*size)(*xs);x=init&0xffffffff
                for u in xs:x=crc(x,u)
                self.assertEqual(f(init,arr,size,None,0,C.byref(end),C.byref(n)),0);self.assertEqual((end.value,n.value),(x,0))
                # A forbidden high bit at the end cannot be silently skipped.
                arr[-1]|=512;end.value=123;n.value=456;self.assertEqual(f(init,arr,size,buf,len(buf),C.byref(end),C.byref(n)),1);self.assertEqual((end.value,n.value),(123,456))
            xs=[256,1,7]*10000;arr=(C.c_uint16*len(xs))(*xs);x=TARGET;ev=[];flag=0
            for j,u in enumerate(xs):flag=int(bool(u&256 and x==TARGET));x=crc(x,u&255);ev.extend([(j,x|(1<<32))] if flag else [])
            self.assertEqual(f(TARGET,arr,len(xs),buf,len(buf),C.byref(end),C.byref(n)),0);self.assertEqual((end.value,[(z.tick,z.state) for z in buf[:n.value]]),(x|flag<<32,ev))
            cert['plan']['raw_detector']['prefix_window']=7;(out/'certificate.json').write_text(json.dumps(cert));self.assertEqual(main(a+['--verify']),2)
