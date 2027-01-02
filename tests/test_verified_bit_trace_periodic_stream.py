import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_wide import Event
from test_verified_bit_trace_joint_affine import crc,TARGET,M
from test_verified_bit_trace_finite_final import ref as queue_ref

def crc_periodic(init,pat,reps,tail):
    def seq(x):
        for b in pat:x=crc(x,b)
        return x
    c=seq(0);cols=[seq(1<<j)^c for j in range(32)]+[c|(1<<32)]
    def apply(a,x):
        r=0
        while x:
            v=x&-x;r^=a[v.bit_length()-1];x^=v
        return r
    x=(init&M)|(1<<32)
    while reps:
        if reps&1:x=apply(cols,x)
        cols=[apply(cols,v) for v in cols];reps>>=1
    x&=M
    for b in pat[:tail]:x=crc(x,b)
    return x

class Periodic(unittest.TestCase):
    def build(self,d,src,pulse,payload,typ):
        out=d/'out';a=[str(src),'--function','step','--pulse',pulse,'--project-field',payload,'--auto-stream','--output',str(out)]
        self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
        cert=json.loads((out/'certificate.json').read_text());self.assertEqual(cert['plan']['mode'],'pulse-cone-auto-stream-v11')
        lib=C.CDLL(str(out/'trace.so'));f=lib.glyph_wide_trace_periodic
        f.argtypes=[C.c_uint64,C.POINTER(typ),C.c_size_t,C.c_uint32,C.c_uint32,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
        return f,cert,a,out
    def test_joint_crc_runtime_period_composition(self):
        src=Path(__file__).resolve().parents[1]/'examples/verified_gated_crc32_byte.glyph';rng=random.Random(8901)
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);f,cert,a,out=self.build(d,src,'p','b0',C.c_uint16);self.assertEqual(cert['plan']['periodic']['mode'],'source-affine-periodic-zero-pulse-v2')
            result=C.c_uint64();n=C.c_size_t();buf=(Event*10000)()
            for length in (1,3,8,31,64,127,256):
                for i in range(3):
                    pat=[rng.randrange(256) for _ in range(length)];x=rng.getrandbits(33);tail=i%length;reps=(100000000-tail)//length;arr=(C.c_uint16*length)(*pat)
                    exp=crc_periodic(x,pat,reps,tail);self.assertEqual(f(x,arr,length,reps,tail,None,0,C.byref(result),C.byref(n)),0);self.assertEqual((result.value,n.value),(exp,0))
            # The same-source linear specialization accepts longer
            # periods than the general invariant path without expansion.
            self.assertEqual(cert['plan']['periodic']['common_linear_period']['max_fast_period'],4096)
            for length in (1024,4096):
                pat=[rng.randrange(256) for _ in range(length)];arr=(C.c_uint16*length)(*pat);reps=(100000000-7)//length;x=rng.getrandbits(33)
                exp=crc_periodic(x,pat,reps,7);self.assertEqual(f(x,arr,length,reps,7,None,0,C.byref(result),C.byref(n)),0);self.assertEqual((result.value,n.value),(exp,0))
            # Nonlinear marker input must trigger complete exact fallback.
            for i in range(15):
                x=TARGET if i%2 else rng.getrandbits(32);flag=0;pattern=[256]+[rng.getrandbits(9) for _ in range(i+1)];reps=40+i;tail=i%len(pattern);arr=(C.c_uint16*len(pattern))(*pattern);ev=[];t=0;init=x
                for u in pattern*reps+pattern[:tail]:
                    flag=int(bool(u&256 and x==TARGET));x=crc(x,u&255)
                    if flag:ev.append((t,x|(1<<32)))
                    t+=1
                self.assertEqual(f(init,arr,len(arr),reps,tail,buf,len(buf),C.byref(result),C.byref(n)),0);self.assertEqual((result.value,[(z.tick,z.state) for z in buf[:n.value]]),(x|flag<<32,ev))
            result.value=123;n.value=456;arr=(C.c_uint16*2)(256,1)
            self.assertEqual(f(TARGET,arr,2,40,0,None,0,C.byref(result),C.byref(n)),2);self.assertEqual((result.value,n.value),(123,456))
            self.assertEqual(f(0,arr,2,50000001,0,buf,len(buf),C.byref(result),C.byref(n)),1)
            self.assertEqual(f(0,arr,2,2,2,buf,len(buf),C.byref(result),C.byref(n)),1)
            arr=(C.c_uint16*1)(512);self.assertEqual(f(0,arr,1,0,0,buf,len(buf),C.byref(result),C.byref(n)),1);self.assertEqual((result.value,n.value),(123,456))
            self.assertEqual(f(123,None,0,0,0,None,0,C.byref(result),C.byref(n)),0);self.assertEqual((result.value,n.value),(123,0))
            cert['plan']['periodic']['max_proof_period']=999;(out/'certificate.json').write_text(json.dumps(cert));self.assertEqual(main(a+['--verify']),2)
    def test_different_affine_control_modes_still_use_general_proof(self):
        src=Path(__file__).resolve().parents[1]/'examples/verified_gated_crc32_byte_enable.glyph'
        with tempfile.TemporaryDirectory() as tmp:
            f,cert,a,out=self.build(Path(tmp),src,'p','b0',C.c_uint16)
            pat=[0,513,9,640,17,767,128];reps=14285713;tail=5;init=0x12345678
            # Holds produce no CRC word update, independently reduce only
            # the enabled bytes in period and tail for reference.
            active=[u&255 for u in pat if u&512];partial=[u&255 for u in pat[:tail] if u&512]
            expected=crc_periodic(init,active,reps,0)
            for byte in partial:expected=crc(expected,byte)
            arr=(C.c_uint16*len(pat))(*pat);result=C.c_uint64();n=C.c_size_t()
            self.assertEqual(f(init,arr,len(pat),reps,tail,None,0,C.byref(result),C.byref(n)),0);self.assertEqual((result.value,n.value),(expected,0))
    def test_generic_finite_pulse_timestamps(self):
        src=Path(__file__).resolve().parents[1]/'examples/verified_debounce_queue_composite.glyph';rng=random.Random(8902)
        with tempfile.TemporaryDirectory() as tmp:
            f,cert,a,out=self.build(Path(tmp),src,'deb.pulse','deb.stable',C.c_uint8);self.assertEqual(cert['plan']['periodic']['mode'],'generic-periodic-stream-v2')
            result=C.c_uint64();n=C.c_size_t();buf=(Event*10000)()
            for i in range(50):
                pat=[9]*40+[1]*40 if i%2 else [rng.randrange(32) for _ in range(i+1)];arr=(C.c_uint8*len(pat))(*pat);reps=10+i;tail=i%len(pat);init=rng.getrandbits(14)
                expected=queue_ref(init,[(1,u) for u in pat*reps+pat[:tail]])
                self.assertEqual(f(init,arr,len(pat),reps,tail,buf,len(buf),C.byref(result),C.byref(n)),0);self.assertEqual((result.value,[(z.tick,z.state) for z in buf[:n.value]]),expected)
    def test_generic_forward_cycle_full_trace_at_scale(self):
        src=Path(__file__).resolve().parents[1]/'examples/verified_debounce_queue_composite.glyph'
        with tempfile.TemporaryDirectory() as tmp:
            f,cert,a,out=self.build(Path(tmp),src,'deb.pulse','deb.stable',C.c_uint8)
            self.assertIn('forward full-state',cert['plan']['periodic']['generic_fallback'])
            end=C.c_uint64();n=C.c_size_t();pat=(C.c_uint8*3)(1,0,4)
            self.assertEqual(f(0,pat,3,33333333,1,None,0,C.byref(end),C.byref(n)),0)
            self.assertEqual((end.value,n.value),(33,0))
            pat=(C.c_uint8*80)(*([9]*40+[1]*40));reps=100000;ev=(Event*(reps*2))()
            self.assertEqual(f(0,pat,80,reps,0,ev,len(ev),C.byref(end),C.byref(n)),0)
            self.assertEqual((end.value,n.value),(19,reps*2))
            for j,v in enumerate(ev):self.assertEqual((v.tick,v.state),((j//2)*80+(71 if j%2 else 31),64 if j%2 else 65))
            end.value=123;n.value=456;self.assertEqual(f(0,pat,80,reps,0,ev,len(ev)-1,C.byref(end),C.byref(n)),2);self.assertEqual((end.value,n.value),(123,456))
    def test_nonconstant_equal_rotation_invariant(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);src=d/'rot.glyph';fields=','.join(f'b{i}:B' for i in range(20));expr=[f's.b{(j//10)*10+(j+1)%10}' for j in range(20)]
            src.write_text(f'*S({fields},p:B)\n*I(x:B)\n>step(s:S,x:I):S\n  _ >> S('+','.join(expr+['(s.b0!=s.b10)'])+')\n');f,cert,a,out=self.build(d,src,'p','b0',C.c_uint8)
            result=C.c_uint64();n=C.c_size_t();arr=(C.c_uint8*3)(0,1,0)
            for x in (1,3,512,1023):
                init=x|(x<<10)|(1<<20);self.assertEqual(f(init,arr,3,33333333,1,None,0,C.byref(result),C.byref(n)),0);self.assertEqual((result.value,n.value),(init&((1<<20)-1),0))
            buf=(Event*10000)();reps=40;initial=1;expected=[];x=1;flag=0
            pos=cert['plan']['trace']['projection']['source_state_positions']
            for t in range(reps*3):
                flag=x&1;x=(x>>1)|((x&1)<<9)
                if flag:expected.append((t,sum((((x|(1<<20))>>j)&1)<<k for k,j in enumerate(pos))))
            self.assertEqual(f(initial,arr,3,reps,0,buf,len(buf),C.byref(result),C.byref(n)),0);self.assertEqual((result.value,[(z.tick,z.state) for z in buf[:n.value]]),(x|flag<<20,expected))
