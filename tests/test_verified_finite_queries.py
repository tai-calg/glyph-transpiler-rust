import json,random,shutil,subprocess,tempfile,unittest
from pathlib import Path
from itertools import product
from math import lcm
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite,verify_finite,observe_finite,orbit,pair_hits,Factor
from glyph.verified_finite_native import render,encode,decode
from glyph.verified_region import Unsupported
PERIODS=(4,6,5)
BITS=3
def fixture(periods=PERIODS):
    fields=[f'c{g}b{j}' for g in range(len(periods)) for j in range(BITS)]
    inputs=[f'{kind}{g}' for g in range(len(periods)) for kind in ('en','rst')]
    outputs=[]
    for g,p in enumerate(periods):
        for j in range(BITS):
            mins=[]
            for v in range(1<<BITS):
                y=(v+1)%p if v<p else 0
                if y>>j&1:mins.append('('+'&'.join(('' if v>>k&1 else '!')+f's.c{g}b{k}' for k in range(BITS))+')')
            move='('+'|'.join(mins)+')' if mins else 'false'
            outputs.append(f'!x.rst{g}&((x.en{g}&{move})|(!x.en{g}&s.c{g}b{j}))')
    return '*State('+','.join(n+':B' for n in fields)+')\n*Input('+','.join(n+':B' for n in inputs)+')\n>step(s:State,x:Input):State\n  _ >> State('+','.join(outputs)+')\n'
def q(name,a,av,b,bv):return {'name':name,'terms':[{'field':a,'value':av},{'field':b,'value':bv}]}
QS=[q('noncoprime','c0b0',True,'c1b1',True),q('coprime','c1b2',True,'c2b0',False),
    q('same_factor','c1b0',True,'c1b2',True),q('false_pair','c0b2',True,'c2b2',True)]
def tick_ref(p,state,iv,n,events,qs=QS):
    x=state.copy();r={q['name']:{'count':0,'first_tick':None} for q in qs};ev=dict(events)
    for t in range(n+1):
        if t:
            iv=ev.get(t-1,iv)
            for g,period in enumerate(PERIODS):
                v=sum(int(x[f'c{g}b{j}'])<<j for j in range(BITS))
                if iv[f'rst{g}']:v=0
                elif iv[f'en{g}']:v=(v+1)%period if v<period else 0
                for j in range(BITS):x[f'c{g}b{j}']=bool(v>>j&1)
        for q in qs:
            if all(x[z['field']]==z['value'] for z in q['terms']):
                k=r[q['name']];k['count']+=1
                if k['first_tick'] is None:k['first_tick']=t
    return r
class FiniteQueries(unittest.TestCase):
    def test_crt_random_orbits(self):
        rng=random.Random(9945)
        for _ in range(500):
            ns=[rng.randrange(1,50) for _ in range(2)];rows=[tuple(rng.randrange(n) for _ in range(n)) for n in ns]
            fs=tuple(Factor((0,),(),tuple((bool(rng.getrandbits(1)),) for _ in range(n)),(),(),()) for n in ns)
            os=tuple(orbit(row,rng.randrange(n)) for n,row in zip(ns,rows));terms=((0,0,True),(1,0,True));n=rng.randrange(2000)
            hits=[k for k in range(1,n+1) if fs[0].states[os[0].at(k)][0] and fs[1].states[os[1].at(k)][0]]
            self.assertEqual(pair_hits(fs,terms,os,n),(len(hits),hits[0] if hits else None))
    def test_queries_tamper_and_reference(self):
        model=CompilationPipeline().compile_text(fixture()).model;p=prepare_finite(model,'step',QS)
        self.assertEqual(len(p.factors),3)
        cert=json.loads(json.dumps(p.certificate()));self.assertEqual(verify_finite(model,cert),p)
        cert['queries'][0]['terms'][0]['value']=False
        # A different *valid* query can be independently certified; the stored
        # certificate itself need not claim the previous query set. Its native
        # identity changes, so old encoded requests cannot be silently reused.
        mutated=verify_finite(model,cert)
        from glyph.verified_finite_native import fp
        self.assertNotEqual(fp(p),fp(mutated))
        rng=random.Random(51)
        def vals(fields):return {n:bool(rng.getrandbits(1)) for n,_ in fields}
        for i in range(100):
            s=vals(p.state.fields);v=vals(p.input.fields);n=rng.randrange(800)
            ev=[] if i%3==0 else [(t,vals(p.input.fields)) for t in sorted(rng.sample(range(n),rng.randrange(min(n,8)+1)))]
            self.assertEqual(observe_finite(p,s,v,n,ev)['queries'],tick_ref(p,s,v,n,ev))
    def test_exact_100m(self):
        p=prepare_finite(CompilationPipeline().compile_text(fixture()).model,'step',QS)
        s={k:False for k,_ in p.state.fields};v={k:k.startswith('en') for k,_ in p.input.fields}
        n=100_000_000;period=lcm(*PERIODS)
        # t=0 inclusive, reference explicitly evaluates one whole 60-tick period.
        a=tick_ref(p,s,v,period-1,[]);b=tick_ref(p,s,v,n%period,[])
        expected={k:{'count':z['count']*(n//period)+b[k]['count'],'first_tick':z['first_tick']} for k,z in a.items()}
        self.assertEqual(observe_finite(p,s,v,n,[])['queries'],expected)
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_native_sparse_full_tick_routed(self):
        p=prepare_finite(CompilationPipeline().compile_text(fixture()).model,'step',QS);rng=random.Random(100)
        def vals(fields):return {n:bool(rng.getrandbits(1)) for n,_ in fields}
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);src=r/'sim.cpp';exe=r/'sim';src.write_text(render(p))
            subprocess.run(['g++','-std=c++20','-O3','-fsanitize=undefined','-fno-sanitize-recover=all',str(src),'-o',str(exe)],check=True,capture_output=True)
            for i in range(40):
                s=vals(p.state.fields);v=vals(p.input.fields);n=rng.randrange(500)
                ev=[] if i%3==0 else [(t,vals(p.input.fields)) for t in sorted(rng.sample(range(n),rng.randrange(min(n,8)+1)))]
                exp=tick_ref(p,s,v,n,ev);raw=[]
                for sparse,eng in product((True,False),('tick','routed')):
                    ip=r/'in';ip.write_bytes(encode(p,s,v,n,ev,sparse=sparse));out=r/f'{i}-{sparse}-{eng}'
                    subprocess.run([str(exe),str(ip),str(out),eng],check=True,capture_output=True)
                    data=out.read_bytes();raw.append(data);self.assertEqual(decode(p,data,n)['queries'],exp)
                self.assertTrue(all(x==raw[0] for x in raw))
