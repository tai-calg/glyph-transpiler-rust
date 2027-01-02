import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_composed import SourceRun,ref
from test_verified_bit_trace import Event
from test_verified_bit_trace_algebra import expected

class Stream(unittest.TestCase):
    def test_stream_all_widths_and_exact_errors(self):
        root=Path(__file__).resolve().parents[1]/'examples'
        rng=random.Random(7509)
        specs=[('timer',39,5,8),('saturating',39,5,8),('variable',40,37,64),('timer',39,9,16),('timer',39,17,32)]
        for index,(kind,sw,iw,width) in enumerate(specs):
            with tempfile.TemporaryDirectory() as tmp:
                d=Path(tmp);src=root/('verified_debounce_'+kind+'_composite.glyph')
                if iw in (9,17):
                    contents=src.read_text().replace('deb:DebInput)', 'deb:DebInput,'+','.join('dummy'+str(j)+':B' for j in range(iw-5))+')')
                    # Only extend CombinedInput, not the source State record.
                    src=d/'extended.glyph';src.write_text(contents)
                out=d/'stream';args=[str(src),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--stream','--output',str(out)]
                self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
                cert=json.loads((out/'certificate.json').read_text())
                self.assertEqual(cert['plan']['source_sample_bits'],width)
                self.assertEqual(cert['plan']['mode'],'pulse-cone-native-stream-v3')
                lib=C.CDLL(str(out/'trace.so'));raw=lib.glyph_trace_stream_samples;run=lib.glyph_trace_stream_runs
                typ={8:C.c_uint8,16:C.c_uint16,32:C.c_uint32,64:C.c_uint64}[width]
                raw.argtypes=[C.c_uint64,C.POINTER(typ),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
                run.argtypes=[C.c_uint64,C.POINTER(SourceRun),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
                for f in (raw,run):f.restype=C.c_int
                buf=(Event*250000)();fin=C.c_uint64();got=C.c_size_t()
                def check(init,runs,do_raw=True):
                    base_iw=37 if kind=='variable' else 5
                    cleaned=[(n,u&((1<<base_iw)-1)) for n,u in runs]
                    exp,events=(ref(init,cleaned) if kind=='timer' else expected(init,cleaned,kind))
                    a=(SourceRun*len(runs))(*(SourceRun(n,u) for n,u in runs))
                    self.assertEqual(run(init,a,len(a),buf,len(buf),C.byref(fin),C.byref(got)),0)
                    self.assertEqual(fin.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:got.value]],events)
                    if do_raw:
                        samples=[u for n,u in runs for _ in range(n)]
                        arr=(typ*len(samples))(*samples)
                        self.assertEqual(raw(init,arr,len(arr),buf,len(buf),C.byref(fin),C.byref(got)),0)
                        self.assertEqual(fin.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:got.value]],events)
                check(0,[]);check((1<<sw)-1,[])
                for i in range(70):
                    init=rng.getrandbits(sw)
                    n=1 if i%4==0 else 8 if i%4==1 else 64 if i%4==2 else 200
                    runs=[(rng.randrange(1,4) if i%2 else rng.randrange(1,300),rng.getrandbits(iw)) for _ in range(n)]
                    check(init,runs)
                # All possible inputs for 5-bit source over byte/word/tail/chunk boundaries.
                up=(1<<3)|1 if kind!='variable' else (1<<35)|1
                for n in (1,7,8,9,15,16,17,31,32,33,63,64,65,1023,1024,1025):
                    check(0,[(n,up),(n,1),(n,up)])
                # Dense prefix, huge sparse region, then dense suffix. Ensure policy changes
                # do not suppress early or late pulses, and old run budget is surpassed.
                if index==0:
                    runs=[(1,i%2) for i in range(130000)]+[(7000,9),(33,1)]+[(1,i%2) for i in range(200)]
                    check(0,runs)
                runs=[(2000000,rng.getrandbits(iw)) for _ in range(50)]
                check(rng.getrandbits(sw),runs,False)
                # Invalid high source bits and output capacity after first event; metadata untouched.
                invalid=1<<iw
                if iw<width:
                    a=(typ*65)(*([up]*64+[invalid]));fin.value=123;got.value=456
                    self.assertEqual(raw(0,a,len(a),buf,len(buf),C.byref(fin),C.byref(got)),1)
                    self.assertEqual((fin.value,got.value),(123,456))
                a=(typ*64)(*([up]*64));fin.value=123;got.value=456
                self.assertEqual(raw(0,a,len(a),None,0,C.byref(fin),C.byref(got)),2)
                self.assertEqual((fin.value,got.value),(123,456))
                a=(SourceRun*2)(SourceRun(64,up),SourceRun(0,0));fin.value=123;got.value=456
                self.assertEqual(run(0,a,2,buf,len(buf),C.byref(fin),C.byref(got)),1)
                self.assertEqual((fin.value,got.value),(123,456))
                self.assertEqual(raw(0,None,100000001,buf,len(buf),C.byref(fin),C.byref(got)),1)
                self.assertEqual((fin.value,got.value),(123,456))
                # Reproducible proof rejects tampered certificate and incompatible force mode.
                self.assertEqual(main(args+['--force-full-block','--verify']),2)
                cert['plan']['source_sample_bits']=width*2
                (out/'certificate.json').write_text(json.dumps(cert))
                self.assertEqual(main(args+['--verify']),2)

    def test_cyclic_pulse_and_unsupported_nonalgebra(self):
        root=Path(__file__).resolve().parents[1]/'examples'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            src=d/'pulse.glyph';src.write_text('*S(p:B,q:B)\n*I(x:B)\n>step(s:S,x:I):S\n  _ >> S((s.q|x.x),!s.q)\n')
            out=d/'out';self.assertEqual(main([str(src),'--function','step','--pulse','p','--project-field','q','--stream','--output',str(out)]),0)
            lib=C.CDLL(str(out/'trace.so'));raw=lib.glyph_trace_stream_samples
            raw.argtypes=[C.c_uint64,C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
            buf=(Event*1000)();fin=C.c_uint64();got=C.c_size_t()
            rng=random.Random(7501)
            for i in range(100):
                init=rng.randrange(4);samples=[rng.randrange(2) for _ in range(256)] if i%2 else [1]*64+[0]*300
                x=init;events=[]
                for tick,u in enumerate(samples):
                    q=x>>1;x=(q|u)|(1-q)<<1
                    if x&1:events.append((tick,x))
                a=(C.c_uint8*len(samples))(*samples)
                self.assertEqual(raw(init,a,len(a),buf,len(buf),C.byref(fin),C.byref(got)),0)
                self.assertEqual(fin.value,x);self.assertEqual([(z.tick,z.state) for z in buf[:got.value]],events)
            # Small independent nonlinear complement now handled exactly by local finite table; larger than budget still rejected.
            src=d/'bad.glyph';src.write_text('*S(p:B,q:B,r:B)\n*I(x:B)\n>step(s:S,x:I):S\n  _ >> S(x.x,((s.q&s.r)|!s.r),(s.q!=s.r))\n')
            self.assertEqual(main([str(src),'--function','step','--pulse','p','--project-field','p','--stream','--output',str(d/'bad')]),0)
            fields=','.join(f'b{i}:B' for i in range(11))
            too=d/'too.glyph';too.write_text('*S(p:B,'+fields+')\n*I(x:B)\n>step(s:S,x:I):S\n  _ >> S(x.x,'+','.join(f'(s.b{i}!=s.b{(i+1)%11})' for i in range(11))+')\n')
            self.assertEqual(main([str(too),'--function','step','--pulse','p','--project-field','p','--stream','--output',str(d/'too')]),2)
