import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_wide import Run,Event
M=0xffffffff;TARGET=0x1234abcd

def crc(x,b):
    x^=b
    for _ in range(8):x=(x>>1)^((-(x&1))&0xedb88320)
    return x

def fixture(two=False):
    # Symbolically propagate XOR masks through eight bit-serial CRC steps;
    # source equations are independent of the compiler's affine recognition.
    v=[(1<<j)^((1<<(32+j)) if j<8 else 0) for j in range(32)]
    for _ in range(8):
        bit=v[0];v=v[1:]+[0];v=[r^(bit if 0xedb88320>>j&1 else 0) for j,r in enumerate(v)]
    terms=lambda row:[('s.b'+str(j)) if j<32 else ('x.d'+str(j-32)) for j in range(40) if row>>j&1]
    expr=[]
    for j,row in enumerate(v):
        xs=terms(row);s='false' if not xs else xs[0]
        for z in xs[1:]:s=f'({s}!={z})'
        if two:s=f'(x.enable&{s})|((!x.enable)&s.b{j})'
        expr.append(s)
    pred='&'.join(('' if TARGET>>j&1 else '!')+f's.b{j}' for j in range(32))
    fs=','.join(f'b{j}:B' for j in range(32));inp=','.join(f'd{j}:B' for j in range(8))+',marker:B'+(',enable:B' if two else '')
    return f'*S({fs},p:B)\n*I({inp})\n>step(s:S,x:I):S\n  _ >> S('+','.join(expr+[f'x.marker&({pred})'])+')\n'

def jump(x,b,n):
    # Independently exponentiate column maps with an extra constant bit;
    # input byte is fixed and different for every case.
    c=crc(0,b);cols=[crc(1<<j,b)^c for j in range(32)]+[c|(1<<32)]
    def apply(mat,z):
        r=0
        while z:
            v=z&-z;r^=mat[v.bit_length()-1];z^=v
        return r
    x|=1<<32
    while n:
        if n&1:x=apply(cols,x)
        cols=[apply(cols,v) for v in cols];n>>=1
    return x&M

class JointAffine(unittest.TestCase):
    def test_crc_data_control_cofactors(self):
        rng=random.Random(8501)
        for two in (False,True):
            with self.subTest(two=two),tempfile.TemporaryDirectory() as tmp:
                d=Path(tmp);src=d/'crc.glyph';src.write_text(fixture(two));out=d/'out';a=[str(src),'--function','step','--pulse','p','--project-field','b0','--auto-stream','--output',str(out)]
                self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
                cert=json.loads((out/'certificate.json').read_text());p=cert['plan'];self.assertEqual(p['selected'],'joint-affine-zero-pulse')
                af=p['engine_plan']['affine'];self.assertEqual(af['control_input_positions'],[8,9] if two else [8]);self.assertEqual(af['data_input_positions'],list(range(8)));self.assertLessEqual(af['proof_cases'],256)
                lib=C.CDLL(str(out/'trace.so'));r=lib.glyph_wide_trace_runs;s=lib.glyph_wide_trace_samples
                tail=[C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
                r.argtypes=[C.c_uint64,C.POINTER(Run)]+tail;s.argtypes=[C.c_uint64,C.POINTER(C.c_uint16)]+tail
                f=C.c_uint64();w=C.c_size_t();buf=(Event*5000)();pos=p['trace']['projection']['source_state_positions']
                def check(init,runs,raw=True):
                    x=init&M;flag=init>>32;tick=0;ev=[]
                    for n,u in runs:
                        en=not two or u&512;marker=u&256
                        if not marker and n>=1024:
                            x=jump(x,u&255,n) if en else x;flag=0;tick+=n
                        else:
                            for _ in range(n):
                                flag=int(bool(marker and x==TARGET));x=crc(x,u&255) if en else x
                                if flag:ev.append((tick,sum((((x|(1<<32))>>j)&1)<<k for k,j in enumerate(pos))))
                                tick+=1
                    rr=(Run*len(runs))(*(Run(n,u) for n,u in runs));self.assertEqual(r(init,rr,len(rr),buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual(f.value,x|flag<<32);self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],ev)
                    if raw:
                        xs=[u for n,u in runs for _ in range(n)];arr=(C.c_uint16*len(xs))(*xs);self.assertEqual(s(init,arr,len(arr),buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual(f.value,x|flag<<32);self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],ev)
                for j in range(40):check(rng.getrandbits(33),[(rng.randrange(1,1000),rng.getrandbits(10 if two else 9)) for _ in range(j%7)])
                for b in (0,1,7,127,128,255):check(rng.getrandbits(33),[(100000000,b|(512 if two else 0))],False)
                if two:check(TARGET,[(100000000,17)],False)
                check(TARGET,[(1,256|(512 if two else 0)),(99998,51|(512 if two else 0)),(1,256)])
                af['control_input_positions']=[0];(out/'certificate.json').write_text(json.dumps(cert));self.assertEqual(main(a+['--verify']),2)
