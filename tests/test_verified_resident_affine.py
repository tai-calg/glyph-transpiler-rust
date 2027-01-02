import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
import test_verified_resident_trace as tr
from test_verified_bit_trace_wide import Run,Event
from test_verified_bit_trace_joint_affine import crc,jump,TARGET
from test_verified_bit_trace_affine import step as lfsr_step,jump as lfsr_jump
from test_verified_bit_trace_periodic_stream import crc_periodic
from glyph.verified_resident_trace_cli import main
class ResidentAffine(unittest.TestCase):
    def test_same_runtime_finite_crc_lfsr(self):
        rng=random.Random(9501);root=Path(__file__).resolve().parents[1]/'examples'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);helper=tr.Resident();lib=helper.library(d);c0,b0,_,_=helper.prepare(d/'queue',lib,root/'verified_debounce_queue_composite.glyph','deb.pulse',['deb.stable'])
            c,blob,cert,a=helper.prepare(d/'crc',lib,root/'verified_gated_crc32_byte.glyph','p',['b0']);self.assertEqual(cert['format'],'glyph.resident-symbolic-affine-trace.v2');self.assertEqual(cert['plan']['direct_chunks'],[dict(entries=256,index_groups=2)])
            f=C.c_uint64();w=C.c_size_t();buf=(Event*10000)();ct=C.c_uint16
            def check(init,runs,raw=True):
                x=init&0xffffffff;flag=init>>32;t=0;ev=[]
                for n,u in runs:
                    if not u&256 and n>=1024:x=jump(x,u&255,n);flag=0;t+=n
                    else:
                        for _ in range(n):flag=int(bool(u&256 and x==TARGET));x=crc(x,u&255);ev.extend([(t,x|(1<<32))] if flag else []);t+=1
                rr=(Run*len(runs))(*(Run(n,u) for n,u in runs));self.assertEqual(lib.glyph_resident_runs(c,init,rr,len(rr),buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual((f.value,[(z.tick,z.state) for z in buf[:w.value]]),(x|(flag<<32),ev))
                if raw:
                    xs=[u for n,u in runs for _ in range(n)];arr=(ct*len(xs))(*xs);self.assertEqual(lib.glyph_resident_samples(c,init,arr,len(arr),buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual((f.value,[(z.tick,z.state) for z in buf[:w.value]]),(x|(flag<<32),ev))
            for i in range(80):check(rng.getrandbits(33),[(rng.randrange(1,500),rng.getrandbits(9)) for _ in range(i%7)])
            for b in (0,1,7,255):check(rng.getrandbits(33),[(100000000,b)],False)
            check(TARGET,[(1,256),(99999999,90)],False)
            for length in (7,64,256,4096):
                pat=[rng.randrange(256) for _ in range(length)];arr=(ct*length)(*pat);reps=(100000000-3)//length;init=rng.getrandbits(33)
                self.assertEqual(lib.glyph_resident_periodic(c,init,arr,length,reps,3,None,0,C.byref(f),C.byref(w)),0);self.assertEqual((f.value,w.value),(crc_periodic(init,pat,reps,3),0))
            pat=[0,127,25,7,6,1,155];size=1000003;reps,tail=divmod(size,len(pat));xs=pat*reps+pat[:tail];arr=(ct*size)(*xs);init=123
            self.assertEqual(lib.glyph_resident_samples(c,init,arr,size,None,0,C.byref(f),C.byref(w)),0);self.assertEqual((f.value,w.value),(crc_periodic(init,pat,reps,tail),0))
            # Adversarial late mutation and marker/gate fallback.
            xs=xs[:20003];xs[-1]^=128;arr=(ct*len(xs))(*xs);x=init
            for u in xs:x=crc(x,u)
            self.assertEqual(lib.glyph_resident_samples(c,init,arr,len(xs),None,0,C.byref(f),C.byref(w)),0);self.assertEqual((f.value,w.value),(x,0))
            arr[-1]|=512;f.value=123;w.value=456;self.assertEqual(lib.glyph_resident_samples(c,init,arr,len(xs),buf,len(buf),C.byref(f),C.byref(w)),1);self.assertEqual((f.value,w.value),(123,456))
            pat=(ct*3)(256,0,90);self.assertEqual(lib.glyph_resident_periodic(c,TARGET,pat,3,1000,0,None,0,C.byref(f),C.byref(w)),2)
            # Tampering with a linear table entry inside the valid output mask
            # violates internal powers/linearity and source regeneration.
            b=bytearray((d/'crc'/'plan.bin').read_bytes());b[-8]^=1;bad=C.create_string_buffer(bytes(b));other=(C.c_uint64*len(c))();self.assertEqual(lib.glyph_resident_init(other,bad,len(b)),1);(d/'crc'/'plan.bin').write_bytes(b);self.assertEqual(main(a+['--verify']),2)
            c2,b2,cert2,_=helper.prepare(d/'lfsr',lib,root/'verified_gated_lfsr32.glyph','p',['b0']);self.assertEqual(cert2['format'],'glyph.resident-symbolic-affine-trace.v2')
            for i in range(12):
                x=rng.getrandbits(33);r=(Run*1)(Run(100000000,0));self.assertEqual(lib.glyph_resident_runs(c2,x,r,1,None,0,C.byref(f),C.byref(w)),0);self.assertEqual((f.value,w.value),(lfsr_jump(x&0xffffffff,100000000),0))
            # First (finite) context is still usable with the identical runtime.
            p=(C.c_uint8*3)(1,0,4);self.assertEqual(lib.glyph_resident_periodic(c0,0,p,3,33333333,1,None,0,C.byref(f),C.byref(w)),0);self.assertEqual((f.value,w.value),(33,0))
    def test_full64bit_old_pulse_state_dependency_and_inverted_input_guard_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);helper=tr.Resident();lib=helper.library(d);src=d/'wide.glyph';fs=','.join(f'b{i}:B' for i in range(63));expr=['(s.b1!=s.p)']+[f's.b{(j+1)%63}' for j in range(1,63)];src.write_text(f'*S({fs},p:B)\n*I(marker:B)\n>step(s:S,x:I):S\n  _ >> S('+','.join(expr+['(!x.marker)&s.b0&(!s.b62)'])+')\n')
            c,blob,cert,a=helper.prepare(d/'wide',lib,src,'p',['b0']);self.assertEqual(cert['plan']['source_width'],64);f=C.c_uint64();w=C.c_size_t();buf=(Event*1000)();mask=(1<<63)-1;rng=random.Random(9502)
            def rot(x,n):n%=63;return x if not n else (x>>n)|((x<<(63-n))&mask)
            def tick(x,u):q=x&mask;p=int(not u and q&1 and not q>>62&1);return (rot(q,1)^(x>>63))|(p<<63)
            for j in range(100):
                x=rng.getrandbits(64);samples=[rng.randrange(2) for _ in range(j%70)];s=x;ev=[]
                for i,u in enumerate(samples):s=tick(s,u);ev.extend([(i,s)] if s>>63 else [])
                arr=(C.c_uint8*len(samples))(*samples);self.assertEqual(lib.glyph_resident_samples(c,x,arr,len(arr),buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual((f.value,[(z.tick,z.state) for z in buf[:w.value]]),(s,ev))
            for x in (1<<63,0xffffffffffffffff,0x12345678abcdef01):
                r=(Run*1)(Run(100000000,1));self.assertEqual(lib.glyph_resident_runs(c,x,r,1,None,0,C.byref(f),C.byref(w)),0);self.assertEqual((f.value,w.value),(rot(rot(x&mask,1)^(x>>63),99999999),0))

    def test_right_shift_feedback_shape_and_near_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);helper=tr.Resident();lib=helper.library(d);rng=random.Random(9801);mask=0xffffff
            for near in (False,True):
                src=d/f'right-{near}.glyph';fs=','.join(f'b{i}:B' for i in range(24));expr=[f's.b{i+1}' for i in range(23)]+['((s.b0!=s.b3)!=s.p)'];
                if near:expr[12]='(s.b13!=s.b5)'
                src.write_text(f'*S({fs},p:B)\n*I(marker:B)\n>step(s:S,x:I):S\n  _ >> S('+','.join(expr+['x.marker&s.b0&(!s.b23)'])+')\n')
                c,blob,cert,a=helper.prepare(d/f'out-{near}',lib,src,'p',['b0']);end=C.c_uint64();n=C.c_size_t();buf=(Event*1000)();pos=cert['plan']['projection']['source_state_positions']
                for j in range(40):
                    init=rng.getrandbits(25);xs=[rng.randrange(2) for _ in range(j*5)];x=init;ev=[]
                    for t,u in enumerate(xs):
                        q=x&mask;p=int(bool(u and q&1 and not q>>23&1));y=(q>>1)|(((q^(q>>3)^(x>>24))&1)<<23)
                        if near:y^=(q>>5&1)<<12
                        x=y|(p<<24)
                        if p:ev.append((t,sum(((x>>k)&1)<<i for i,k in enumerate(pos))))
                    arr=(C.c_uint8*len(xs))(*xs);self.assertEqual(lib.glyph_resident_samples(c,init,arr,len(xs),buf,len(buf),C.byref(end),C.byref(n)),0);self.assertEqual((end.value,[(z.tick,z.state) for z in buf[:n.value]]),(x,ev))

    def test_crc_dense_predicate_variants_and_error(self):
        # Same proved word-byte data map, distinct pulse predicates:
        # partial state mask, old pulse dependency, negated input marker.
        root=Path(__file__).resolve().parents[1]/'examples';raw=(root/'verified_gated_crc32_byte.glyph').read_text();prefix=raw[:raw.rfind(',x.marker&')]
        rng=random.Random(102)
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);helper=tr.Resident();lib=helper.library(d)
            for name,pred,func in [
                ('partial','x.marker&s.b0',lambda s,u:bool(u&256 and s&1)),
                ('oldpulse','x.marker&!s.p&s.b0',lambda s,u:bool(u&256 and not s>>32 and s&1)),
                ('inverse','!x.marker&!s.b0',lambda s,u:bool(not u&256 and not s&1))]:
                src=d/(name+'.glyph');src.write_text(prefix+','+pred+')\n')
                c,b,cert,_=helper.prepare(d/name,lib,src,'p',['b0'])
                self.assertEqual(cert['plan']['direct_chunks'],[dict(entries=256,index_groups=2)])
                xs=[rng.randrange(512) for _ in range(5003)];init=(1<<32)|123;s=init;ev=[]
                positions=cert['plan']['projection']['source_state_positions']
                for i,u in enumerate(xs):
                    p=func(s,u);s=crc(s&0xffffffff,u&255)|(int(p)<<32)
                    if p:ev.append((i,sum(((s>>k)&1)<<j for j,k in enumerate(positions))))
                self.assertGreater(len(ev),100)
                arr=(C.c_uint16*len(xs))(*xs);f=C.c_uint64();w=C.c_size_t();out=(Event*len(xs))()
                self.assertEqual(lib.glyph_resident_samples(c,init,arr,len(arr),out,len(out),C.byref(f),C.byref(w)),0)
                self.assertEqual((f.value,[(v.tick,v.state) for v in out[:w.value]]),(s,ev))
                f.value=55;w.value=66
                self.assertEqual(lib.glyph_resident_samples(c,init,arr,len(arr),None,0,C.byref(f),C.byref(w)),2)
                self.assertEqual((f.value,w.value),(55,66))
                arr[-1]|=512
                self.assertEqual(lib.glyph_resident_samples(c,init,arr,len(arr),out,len(out),C.byref(f),C.byref(w)),1)
                self.assertEqual((f.value,w.value),(55,66))

    def test_sliced_crc_varying_bytes_exact_with_guards_and_constant(self):
        rng=random.Random(103);root=Path(__file__).resolve().parents[1]/'examples';src0=(root/'verified_gated_crc32_byte.glyph').read_text()
        prefix=src0[:src0.rfind(',x.marker&')]
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);helper=tr.Resident();lib=helper.library(d)
            for affine_constant in (0,1):
                src=d/f'const-{affine_constant}.glyph'
                raw=prefix+','+'x.marker&s.b0)\n'
                if affine_constant:
                    old='((s.b2!=s.b8)!=x.d2)';self.assertEqual(raw.count(old),1);raw=raw.replace(old,'!'+old)
                src.write_text(raw);c,b,cert,_=helper.prepare(d/f'out-{affine_constant}',lib,src,'p',['b0'])
                self.assertEqual(cert['plan']['direct_chunks'],[dict(entries=256,index_groups=2)])
                positions=cert['plan']['projection']['source_state_positions']
                for n in (0,1,7,8,15,16,17,63,64,65,1023,1024,1025,8195):
                    for gates in (0,1,2,3,4):
                        xs=[rng.randrange(256) for _ in range(n)]
                        if gates:
                            # First prefix remains guard-free, followed by
                            # all possible marker lanes and a tail marker.
                            for i in range(23,n,97):xs[i]|=256
                            if n>15:xs[-1]|=256
                            for j in range(min(n,gates-1)):xs[j]|=256
                        initial=rng.getrandbits(33);s=initial;events=[]
                        for i,u in enumerate(xs):
                            pulse=int(bool(u&256 and s&1));s=(crc(s&0xffffffff,u&255)^affine_constant)|(pulse<<32)
                            if pulse:events.append((i,sum(((s>>k)&1)<<j for j,k in enumerate(positions))))
                        f=C.c_uint64(77);w=C.c_size_t(88);out=(Event*(n+1))();arr=(C.c_uint16*n)(*xs)
                        self.assertEqual(lib.glyph_resident_samples(c,initial,arr,n,out,len(out),C.byref(f),C.byref(w)),0)
                        self.assertEqual((f.value,[(v.tick,v.state) for v in out[:w.value]]),(s,events))
                        if n>32:
                            arr[-1]|=512;f.value=77;w.value=88
                            self.assertEqual(lib.glyph_resident_samples(c,initial,arr,n,out,len(out),C.byref(f),C.byref(w)),1)
                            self.assertEqual((f.value,w.value),(77,88))
