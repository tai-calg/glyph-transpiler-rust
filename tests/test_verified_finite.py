import json,random,unittest
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite,verify_finite,observe_finite
def fixture(channels):
    s=[n+str(i) for i in range(channels) for n in ('a','b')]
    ins=[n+str(i) for i in range(channels) for n in ('en','rst')]
    expr=[]
    for i in range(channels):
        expr.extend([f'!x.rst{i}&((x.en{i}&!s.b{i})|(!x.en{i}&s.a{i}))',
                     f'!x.rst{i}&((x.en{i}&s.a{i})|(!x.en{i}&s.b{i}))'])
    return '*State('+','.join(n+':B' for n in s)+')\n*Input('+','.join(n+':B' for n in ins)+')\n>step(s:State,x:Input):State\n  _ >> State('+','.join(expr)+')\n'
class FiniteTest(unittest.TestCase):
    def test_scale(self):
        model=CompilationPipeline().compile_text(fixture(32)).model;p=prepare_finite(model,'step')
        self.assertEqual(p.state.size*p.input.size,2**128);self.assertEqual(len(p.factors),32)
        self.assertEqual(sum(len(f.states)*len(f.input_values) for f in p.factors),512)
        self.assertEqual(verify_finite(model,json.loads(json.dumps(p.certificate()))),p)
        rng=random.Random(139)
        def vals(fields):return {n:bool(rng.getrandbits(1)) for n,_ in fields}
        for _ in range(30):
            s=vals(p.state.fields);v=vals(p.input.fields);n=rng.randrange(100)
            ev=[(t,vals(p.input.fields)) for t in sorted(rng.sample(range(n),rng.randrange(min(n,10)+1)))]
            got=observe_finite(p,s,v,n,ev);c=[[0,0] for _ in s];f=[[None,None] for _ in s];em=dict(ev);s=s.copy()
            for t in range(n+1):
                if t:
                    v=em.get(t-1,v)
                    for j in range(32):
                        a,b=s[f'a{j}'],s[f'b{j}']
                        if v[f'rst{j}']:a=b=False
                        elif v[f'en{j}']:a,b=not b,a
                        s[f'a{j}'],s[f'b{j}']=a,b
                for j,b in enumerate(s.values()):
                    d=int(b);c[j][d]+=1
                    if f[j][d] is None:f[j][d]=t
            self.assertEqual(got,{'counts':c,'first_tick':f,'last_state':s})

    def test_native_routed(self):
        import shutil,subprocess,tempfile
        from pathlib import Path
        from glyph.verified_finite_native import render,encode,decode
        if not shutil.which('g++'):self.skipTest('g++')
        p=prepare_finite(CompilationPipeline().compile_text(fixture(8)).model,'step')
        rng=random.Random(10)
        def vals(fields):return {n:bool(rng.getrandbits(1)) for n,_ in fields}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'a.cpp';exe=root/'a';src.write_text(render(p))
            subprocess.run(['g++','-std=c++20','-O3',str(src),'-o',str(exe)],check=True,capture_output=True)
            for j in range(20):
                n=rng.randrange(100);s=vals(p.state.fields);iv=vals(p.input.fields)
                ev=[(t,vals(p.input.fields)) for t in sorted(rng.sample(range(n),rng.randrange(min(n,8)+1)))]
                expected=observe_finite(p,s,iv,n,ev);raw=[]
                for sparse in (False,True):
                    ip=root/'in';ip.write_bytes(encode(p,s,iv,n,ev,sparse=sparse))
                    for mode in ('routed','tick'):
                        out=root/f'{j}-{sparse}-{mode}';subprocess.run([str(exe),str(ip),str(out),mode],check=True,capture_output=True)
                        raw.append(out.read_bytes());self.assertEqual(decode(p,raw[-1],n),expected)
                self.assertTrue(all(x==raw[0] for x in raw))
