import random,shutil,subprocess,tempfile,unittest
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite,observe_finite
from glyph.verified_finite_native import render,encode,decode
def fixture():
    # A 64-state cycle and a 64-state transient prefix followed by a
    # saturated fixed point. Invalid high encodings converge to 64 in one step.
    fields=[f'a{j}' for j in range(6)]+[f'b{j}' for j in range(7)]
    outputs=[]
    for g,bits in [('a',6),('b',7)]:
        for j in range(bits):
            if g=='b' and j==6:move='(s.b6|('+'&'.join(f's.b{k}' for k in range(6))+'))'
            else:
                move=f'!s.{g}0' if j==0 else f'(s.{g}{j}!=('+'&'.join(f's.{g}{k}' for k in range(j))+'))'
                if g=='b':move='(!s.b6&'+move+')'
            outputs.append(f'!x.r{g}&((x.e{g}&{move})|(!x.e{g}&s.{g}{j}))')
    return '*State('+','.join(n+':B' for n in fields)+')\n*Input(ea:B,ra:B,eb:B,rb:B)\n>step(s:State,x:Input):State\n  _ >> State('+','.join(outputs)+')\n'
Q=[{'name':'wide','terms':[{'field':'a5','value':True},{'field':'b6','value':True}]},
   {'name':'lower','terms':[{'field':'a0','value':False},{'field':'a5','value':True}]},
   {'name':'transient','terms':[{'field':'b6','value':False},{'field':'b0','value':True}]}]
def ref(p,s,v,n,ev):
    x=s.copy();counts=[[0,0] for _ in x];first=[[None,None] for _ in x];q={z['name']:{'count':0,'first_tick':None} for z in Q};events=dict(ev)
    for t in range(n+1):
        if t:
            v=events.get(t-1,v)
            for g,bits in [('a',6),('b',7)]:
                a=sum(int(x[f'{g}{j}'])<<j for j in range(bits))
                if v['r'+g]:a=0
                elif v['e'+g]:a=(a+1)%64 if g=='a' else min(a+1,64)
                for j in range(bits):x[f'{g}{j}']=bool(a>>j&1)
        for j,(field,_) in enumerate(p.state.fields):
            d=int(x[field]);counts[j][d]+=1
            if first[j][d] is None:first[j][d]=t
        for z in Q:
            if all(x[k['field']]==k['value'] for k in z['terms']):
                r=q[z['name']];r['count']+=1
                if r['first_tick'] is None:r['first_tick']=t
    return {'counts':counts,'first_tick':first,'queries':q,'last_state':x}
@unittest.skipUnless(shutil.which('g++'),'g++ required')
class MaskObserver(unittest.TestCase):
    def test_64bit_window_prefix_cycle_and_fallback(self):
        p=prepare_finite(CompilationPipeline().compile_text(fixture()).model,'step',Q)
        self.assertEqual(len(p.factors),2)
        self.assertEqual(max(w.period for f in p.factors for row in f.orbits for w in row),64)
        self.assertEqual(max(w.mu for f in p.factors for row in f.orbits for w in row),64)
        rng=random.Random(402);zeros={k:False for k,_ in p.state.fields};enable={'ea':True,'ra':False,'eb':True,'rb':False}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);exes=[]
            for use in (False,True):
                code=render(p,mask_summaries=use)
                self.assertEqual('static constexpr uint16_t OM0[]' in code,use)
                src=root/f'{use}.cpp';exe=root/f'{use}';src.write_text(code)
                subprocess.run(['g++','-std=c++20','-O3','-fsanitize=undefined','-fno-sanitize-recover=all',str(src),'-o',str(exe)],check=True,capture_output=True);exes.append(exe)
            for i,n in enumerate([0,1,31,32,62,63,64,65,66,127,128,129,257,1000]*3):
                s=zeros.copy() if i<14 else {k:bool(rng.getrandbits(1)) for k,_ in p.state.fields}
                v=enable.copy()
                ev=[] if i<28 or n==0 else [(t,{k:bool(rng.getrandbits(1)) for k in v}) for t in sorted(rng.sample(range(n),min(n,5)))]
                expected=ref(p,s,v,n,ev);self.assertEqual(observe_finite(p,s,v,n,ev),expected)
                ip=root/'in';ip.write_bytes(encode(p,s,v,n,ev));raw=[]
                for j,exe in enumerate(exes):
                    out=root/f'{i}-{j}';subprocess.run([str(exe),str(ip),str(out),'routed'],check=True,capture_output=True)
                    raw.append(out.read_bytes());self.assertEqual(decode(p,raw[-1],n),expected)
                self.assertEqual(raw[0],raw[1])
