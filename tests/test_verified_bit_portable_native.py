"""Range-checked 64-bit-only arithmetic, exact host and freestanding i386."""
import ctypes,json,random,subprocess,tempfile,unittest
from pathlib import Path
from glyph.verified_alu_native import _CODE
from glyph.verified_alu_sim import modular_stats
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,pack
from glyph.verified_bit_blocks import FORMAT,run_blocks,parse_blocks
from glyph.verified_bit_block_compile_cli import main
from test_verified_bit_block_compile import stream

class PortableNative(unittest.TestCase):
    def test_boundary_floor_sum_and_first_hit(self):
        rng=random.Random(7103);U=ctypes.c_uint64
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);c=d/'stats.c';c.write_text(_CODE.replace('typedef unsigned __int128 X;','typedef uint64_t X;').replace('j>=64','j>=32'))
            subprocess.run(['cc','-O2','-fsanitize=undefined','-shared','-fPIC',str(c),'-o',str(d/'stats.so')],check=True,capture_output=True)
            lib=ctypes.CDLL(str(d/'stats.so'));fn=lib.glyph_alu_stats;fn.argtypes=[U,U,U,ctypes.c_uint,ctypes.POINTER(U)];fn.restype=ctypes.c_int
            out=(U*3)()
            edge=[0,1,2,2**31-1,2**31,2**32-1,2**64-1]
            trials=[(n,s,u,j) for n in (1,2,99999999,100000000) for s in edge for u in edge for j in (0,1,15,30,31)]
            trials.extend((rng.randrange(1,100000001),rng.getrandbits(64),rng.getrandbits(64),rng.randrange(32)) for _ in range(2000))
            for n,s,d,j in trials:
                self.assertEqual(fn(n,s,d,j,out),0)
                exp=modular_stats(n,s,d,j);self.assertEqual(tuple(out),(exp[0],2**64-1 if exp[1] is None else exp[1],2**64-1 if exp[2] is None else exp[2]))
            self.assertNotEqual(fn(1,0,1,32,out),0)

    def test_portable_artifacts_and_freestanding_objects(self):
        root=Path(__file__).resolve().parents[1]/'examples';rng=random.Random(7104)
        for ex in ('verified_mixed_alu_queue','verified_constant_timer32','verified_saturating_timer32','verified_feedback_register24','verified_nested_alu32','verified_transaction_queue'):
            with self.subTest(example=ex),tempfile.TemporaryDirectory() as d:
                src=root/(ex+'.glyph');p=prepare(parse_compilation_model(src.read_text()),'step');sw=p.cert['state_width'];iw=p.cert['input_width'];names=['.'.join(x) for x in p.cert['state_leaves']]
                rows=[]
                for i in range(10):
                    blocks=[]
                    for j in range(i%5):
                        n=rng.randrange(1,301);u=rng.getrandbits(iw);v=rng.getrandbits(iw)
                        if j%2:blocks.append(dict(kind='events',ticks=n,initial_input_bits=u,events=[[1,v]] if n>1 else []))
                        else:blocks.append(dict(kind='periodic',ticks=n,period=[dict(ticks=2,input_bits=u),dict(ticks=1,input_bits=v)]))
                    rows.append(dict(name=str(i),initial_state_bits=rng.getrandbits(sw),blocks=blocks,assertions=[]))
                # Include extreme starting state and long period with finite
                # orbit (feedback held-load on its explicit input).
                u=2 if ex=='verified_feedback_register24' else 0
                rows.append(dict(name='long',initial_state_bits=(1<<sw)-1,blocks=[dict(kind='periodic',ticks=50000001,period=[dict(ticks=2,input_bits=u),dict(ticks=1,input_bits=u)]),dict(kind='events',ticks=49999999,initial_input_bits=u,events=[[17,u]])],assertions=[]))
                cfg=dict(format=FORMAT,observe=names,scenarios=rows);st,_,bits,_,items=parse_blocks(p,cfg);ref=run_blocks(p,cfg)
                expected=[]
                for row in ref['scenarios']:
                    line=[pack(st,row['last_state'])]
                    for name in names:
                        o=row['observations'][name];line.extend((o['count_true'],-1 if o['first_true'] is None else o['first_true'],-1 if o['first_false'] is None else o['first_false']))
                    expected.append(' '.join(map(str,line)))
                out=Path(d)/'out';args=[str(src),'--function','step','--output',str(out),'--bounded-period','16','--portable-arithmetic','--optimization','size']
                self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
                actual=subprocess.run([str(out/'engine')],input=stream(items,bits),text=True,capture_output=True,check=True).stdout
                self.assertEqual(actual,'\n'.join(expected)+'\n')
                for name in ('events','periodic','dispatch'):
                    c=out/(name+'.c');obj=out/(name+'.o')
                    self.assertNotIn('__int128',c.read_text())
                    subprocess.run(['cc','-m32','-ffreestanding','-Os','-DEVENT','-DPERIOD','-c',str(c),'-o',str(obj)],check=True,capture_output=True)
                    symbols=subprocess.run(['nm','-u',str(obj)],capture_output=True,text=True,check=True).stdout
                    self.assertFalse(any(x.split()[-1] in ('malloc','calloc','realloc','free','printf','memcpy','memset') for x in symbols.splitlines() if x.split()))
                cert=out/'certificate.json';q=json.loads(cert.read_text());q['native_plan']['arithmetic_shard_widths']['events']=[64];cert.write_text(json.dumps(q))
                self.assertEqual(main([str(src),'--function','step','--output',str(out),'--verify']),2)

    def test_reject_wide_arithmetic(self):
        n=40
        fields=','.join(f'b{i}:B' for i in range(n))
        expr=['(s.b0!=x.enable)']
        for i in range(1,n):
            expr.append('(s.b%d!=(x.enable&%s))'%(i,'&'.join(f's.b{j}' for j in range(i))))
        src_text=f'*Reg({fields})\n*Input(enable:B)\n>step(s:Reg,x:Input):Reg\n  _ >> Reg('+','.join(expr)+')\n'
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);src=d/'wide.glyph';src.write_text(src_text)
            normal=d/'normal';out=d/'out'
            self.assertEqual(main([str(src),'--function','step','--output',str(normal),'--bounded-period','16']),0)
            self.assertEqual(main([str(src),'--function','step','--output',str(out),'--bounded-period','16','--portable-arithmetic']),2)
            self.assertFalse(out.exists())
