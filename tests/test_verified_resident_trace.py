import ctypes as C,random,json,struct,tempfile,unittest
from pathlib import Path
from glyph.verified_resident_trace import local_orbits
from glyph.verified_resident_trace_cli import main,runtime_main
from test_verified_bit_trace_finite_final import ref as queue_reference,qstep
from test_verified_bit_trace_wide import Run,Event

class Resident(unittest.TestCase):
    def test_functional_graph_tables_independent(self):
        rng=random.Random(9301)
        for sb in range(1,7):
            ns=1<<sb
            for _ in range(8):
                ib=rng.randrange(3);n=ns<<ib;pulse=rng.randrange(sb);nxt=[rng.randrange(ns) for _ in range(n)]
                mu,lam,entry,dist=local_orbits(nxt,sb,ib,pulse)
                for z in range(n):
                    base=z&~(ns-1);s=z&(ns-1);seen={s:0};i=0;first=0
                    while True:
                        s=nxt[base|s];i+=1
                        if s>>pulse&1 and not first:first=i
                        if s in seen:break
                        seen[s]=i
                    self.assertEqual((mu[z],lam[z],entry[z],dist[z]),(seen[s],i-seen[s],s,first))
    def library(self,d):
        out=d/'runtime';self.assertEqual(runtime_main(['--output',str(out)]),0);self.assertEqual(runtime_main(['--output',str(out),'--verify']),0)
        lib=C.CDLL(str(out/'resident.so'));lib.glyph_resident_context_size.restype=C.c_size_t;lib.glyph_resident_abi.restype=C.c_uint;self.assertEqual(lib.glyph_resident_abi(),24)
        lib.glyph_resident_init.argtypes=[C.c_void_p,C.c_void_p,C.c_size_t]
        tail=[C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
        lib.glyph_resident_samples.argtypes=[C.c_void_p,C.c_uint64,C.c_void_p,C.c_size_t]+tail
        lib.glyph_resident_runs.argtypes=[C.c_void_p,C.c_uint64,C.POINTER(Run),C.c_size_t]+tail
        lib.glyph_resident_periodic.argtypes=[C.c_void_p,C.c_uint64,C.c_void_p,C.c_size_t,C.c_uint32,C.c_uint32]+tail
        return lib
    def prepare(self,d,lib,src,pulse,fields):
        a=[str(src),'--function','step','--pulse',pulse,'--output',str(d)]
        for field in fields:a+=['--project-field',field]
        self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
        data=(d/'plan.bin').read_bytes();blob=C.create_string_buffer(data);ctx=(C.c_uint64*((lib.glyph_resident_context_size()+7)//8))();self.assertEqual(lib.glyph_resident_init(ctx,blob,len(data)),0)
        cert=json.loads((d/'certificate.json').read_text());return ctx,blob,cert,a
    def test_one_runtime_multiple_sources_and_full_range(self):
        rng=random.Random(9302);root=Path(__file__).resolve().parents[1]/'examples'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);lib=self.library(d);ctx,blob,cert,a=self.prepare(d/'queue',lib,root/'verified_debounce_queue_composite.glyph','deb.pulse',['deb.stable'])
            f=C.c_uint64();w=C.c_size_t();buf=(Event*200000)();self.assertEqual(cert['plan']['source_sample_bits'],8)
            def check(init,runs,raw=True):
                exp,ev=queue_reference(init,runs);arr=(Run*len(runs))(*(Run(n,u) for n,u in runs))
                self.assertEqual(lib.glyph_resident_runs(ctx,init,arr,len(arr),buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual((f.value,[(z.tick,z.state) for z in buf[:w.value]]),(exp,ev))
                if raw:
                    seq=[u for n,u in runs for _ in range(n)];xs=(C.c_uint8*len(seq))(*seq)
                    self.assertEqual(lib.glyph_resident_samples(ctx,init,xs,len(xs),buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual((f.value,[(z.tick,z.state) for z in buf[:w.value]]),(exp,ev))
            for i in range(100):check(rng.getrandbits(14),[(rng.randrange(1,500),rng.randrange(32)) for _ in range(i%9)])
            for i in range(12):check(rng.getrandbits(14),[(2000000,rng.randrange(32)) for _ in range(50)],False)
            xs=(C.c_uint8*3)(1,0,4);self.assertEqual(lib.glyph_resident_periodic(ctx,0,xs,3,33333333,1,None,0,C.byref(f),C.byref(w)),0);self.assertEqual((f.value,w.value),(33,0))
            xs=(C.c_uint8*80)(*([9]*40+[1]*40));self.assertEqual(lib.glyph_resident_periodic(ctx,0,xs,80,100000,0,buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual((f.value,w.value),(19,200000))
            for i,z in enumerate(buf):self.assertEqual((z.tick,z.state),((i//2)*80+(71 if i%2 else 31),64 if i%2 else 65))
            f.value=123;w.value=456;self.assertEqual(lib.glyph_resident_periodic(ctx,0,xs,80,100000,0,buf,len(buf)-1,C.byref(f),C.byref(w)),2);self.assertEqual((f.value,w.value),(123,456))
            bad=(C.c_uint8*2)(0,32);self.assertEqual(lib.glyph_resident_samples(ctx,0,bad,2,buf,len(buf),C.byref(f),C.byref(w)),1);self.assertEqual((f.value,w.value),(123,456))
            # A structurally valid-width but inconsistent jump table fails native init.
            data=bytearray((d/'queue'/'plan.bin').read_bytes());offset=24+32*len(cert['plan']['groups']);data[offset]^=1;badblob=C.create_string_buffer(bytes(data));badctx=(C.c_uint64*len(ctx))()
            self.assertEqual(lib.glyph_resident_init(badctx,badblob,len(data)),1)
            self.assertEqual(lib.glyph_resident_init(badctx,blob,len(blob.raw)-2),1)
            (d/'queue'/'plan.bin').write_bytes(data);self.assertEqual(main(a+['--verify']),2)
            # Same native code, a different 64-state/64-input noncontiguous
            # paired-source partition (no data or native code reuse from queue).
            fs=','.join(f'b{i}:B' for i in range(64));ins=','.join(f'i{i}:B' for i in range(64));expr=[f'(s.b{63-i}!=x.i{i})' for i in range(64)]
            src=d/'paired.glyph';src.write_text(f'*S({fs})\n*I({ins})\n>step(s:S,x:I):S\n  _ >> S('+','.join(expr)+')\n')
            c2,b2,cert2,_=self.prepare(d/'wide',lib,src,'b63',['b20']);self.assertEqual(cert2['plan']['source_sample_bits'],64);positions=cert2['plan']['projection']['source_state_positions']
            for j in range(50):
                init=rng.getrandbits(64);samples=[rng.getrandbits(64) for _ in range(j*5)];s=init;ev=[]
                for i,u in enumerate(samples):
                    s=int(f'{s:064b}'[::-1],2)^u
                    if s>>63:ev.append((i,sum(((s>>k)&1)<<ix for ix,k in enumerate(positions))))
                seq=(C.c_uint64*len(samples))(*samples);self.assertEqual(lib.glyph_resident_samples(c2,init,seq,len(seq),buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual((f.value,[(z.tick,z.state) for z in buf[:w.value]]),(s,ev))
            # The first context is still valid, immutable original buffer retained.
            self.assertEqual(lib.glyph_resident_runs(ctx,0,None,0,None,0,C.byref(f),C.byref(w)),0)
    def test_historical_runtime_and_new_runtime_share_certified_plan(self):
        root=Path(__file__).resolve().parents[1]/'examples'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);old=d/'old';self.assertEqual(runtime_main(['--output',str(old),'--version','1']),0);self.assertEqual(runtime_main(['--output',str(old),'--verify']),0)
            self.assertEqual(runtime_main(['--output',str(old),'--version','2','--verify']),2)
            lib=self.library(d);ctx,blob,cert,a=self.prepare(d/'plan',lib,root/'verified_debounce_queue_composite.glyph','deb.pulse',['deb.stable'])
            data=(d/'plan'/'plan.bin').read_bytes();o=C.CDLL(str(old/'resident.so'));o.glyph_resident_context_size.restype=C.c_size_t;o.glyph_resident_abi.restype=C.c_uint;self.assertEqual(o.glyph_resident_abi(),1)
            ctx1=(C.c_uint64*((o.glyph_resident_context_size()+7)//8))();o.glyph_resident_init.argtypes=[C.c_void_p,C.c_void_p,C.c_size_t];o.glyph_resident_samples.argtypes=lib.glyph_resident_samples.argtypes
            self.assertEqual(o.glyph_resident_init(ctx1,blob,len(data)),0)
            rng=random.Random(9404);samples=[rng.randrange(32) for _ in range(50003)];xs=(C.c_uint8*len(samples))(*samples);expected=queue_reference(88,[(1,u) for u in samples]);f=C.c_uint64();w=C.c_size_t();buf=(Event*10000)()
            for fn,c in ((o.glyph_resident_samples,ctx1),(lib.glyph_resident_samples,ctx)):
                self.assertEqual(fn(c,88,xs,len(samples),buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual((f.value,[(z.tick,z.state) for z in buf[:w.value]]),expected)
    def test_unsupported_wide_group_no_partial_output(self):
        root=Path(__file__).resolve().parents[1]/'examples';src=root/'verified_gated_crc32_byte_enable.glyph'
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'out';self.assertEqual(main([str(src),'--function','step','--pulse','p','--project-field','b0','--output',str(out)]),2);self.assertFalse(out.exists())
