import json,random,shutil,subprocess,tempfile,unittest
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite,verify_finite,observe_finite,groups,maximal_closed_projections
from glyph.verified_finite_native import render,encode,decode
from glyph.verified_region import Unsupported
def source(channels):
    fields=['root']+[f'{n}{i}' for i in range(channels) for n in ('a','b')]
    inputs=['clock']+[f'{n}{i}' for i in range(channels) for n in ('en','rst')]
    expr=['s.root!=x.clock']
    for i in range(channels):
        en=f'(s.root&x.en{i})'
        expr.extend([f'!x.rst{i}&(({en}&!s.b{i})|(!{en}&s.a{i}))',f'!x.rst{i}&(({en}&s.a{i})|(!{en}&s.b{i}))'])
    return '*State('+','.join(n+':B' for n in fields)+')\n*Input('+','.join(n+':B' for n in inputs)+')\n>step(s:State,x:Input):State\n  _ >> State('+','.join(expr)+')\n'
def qs(channels):
    def q(name,a,av,b,bv):return {'name':name,'terms':[{'field':a,'value':av},{'field':b,'value':bv}]}
    return [q('root_leaf','root',True,f'a{channels-1}',True),q('cross_leaf','a0',True,f'b{channels-1}',False),q('same_leaf','a0',True,'b0',True)]
def reference(p,s,v,n,events,channels):
    s=s.copy();fields=[k for k,_ in p.state.fields];counts=[[0,0] for _ in fields];first=[[None,None] for _ in fields];qs_={q['name']:{'count':0,'first_tick':None} for q in qs(channels)};ev=dict(events)
    for t in range(n+1):
        if t:
            v=ev.get(t-1,v);root=s['root'];s['root']=root!=v['clock']
            for i in range(channels):
                a,b=s[f'a{i}'],s[f'b{i}']
                if v[f'rst{i}']:a=b=False
                elif root and v[f'en{i}']:a,b=not b,a
                s[f'a{i}'],s[f'b{i}']=a,b
        for i,k in enumerate(fields):
            d=int(s[k]);counts[i][d]+=1
            if first[i][d] is None:first[i][d]=t
        for q in qs(channels):
            if all(s[z['field']]==z['value'] for z in q['terms']):
                z=qs_[q['name']];z['count']+=1
                if z['first_tick'] is None:z['first_tick']=t
    return {'counts':counts,'first_tick':first,'last_state':s,'queries':qs_}
class Overlap(unittest.TestCase):
    def test_layout_and_independent_reference(self):
        channels=16;model=CompilationPipeline().compile_text(source(channels)).model;p=prepare_finite(model,'step',qs(channels))
        self.assertEqual(len(groups(p.state_deps)),1);self.assertEqual(len(p.factors),channels)
        self.assertEqual(p.state.size*p.input.size,2**66)
        self.assertEqual(sum(len(f.states)*len(f.input_values) for f in p.factors),channels*64)
        self.assertTrue(all(0 in f.fields for f in p.factors));self.assertEqual(sum(0 in f.owned_fields for f in p.factors),1)
        self.assertEqual(sorted(i for f in p.factors for i in f.owned_fields),list(range(2*channels+1)))
        cert=json.loads(json.dumps(p.certificate()));self.assertEqual(verify_finite(model,cert),p)
        bad=json.loads(json.dumps(cert));bad['factors'][1]['owned_fields'].append(0)
        with self.assertRaises(Unsupported):verify_finite(model,bad)
        rng=random.Random(581)
        def vals(fields):return {k:bool(rng.getrandbits(1)) for k,_ in fields}
        for i in range(80):
            n=rng.randrange(300);s=vals(p.state.fields);v=vals(p.input.fields)
            ev=[] if i%4==0 else [(t,vals(p.input.fields)) for t in sorted(rng.sample(range(n),rng.randrange(min(n,12)+1)))]
            self.assertEqual(observe_finite(p,s,v,n,ev),reference(p,s,v,n,ev,channels))
        s={k:False for k,_ in p.state.fields};v={k:not k.startswith('rst') for k,_ in p.input.fields};n=100_000_000
        base=reference(p,s,v,7,[],channels);tail=reference(p,s,v,n%8,[],channels)
        expected=observe_finite(p,s,v,n,[])
        self.assertEqual(expected['counts'],[[a*(n//8)+b for a,b in zip(c,d)] for c,d in zip(base['counts'],tail['counts'])])
        self.assertEqual(expected['queries'],{k:{'count':q['count']*(n//8)+tail['queries'][k]['count'],'first_tick':q['first_tick']} for k,q in base['queries'].items()})
    def test_directed_closures_reject_large_coupled_component(self):
        ds=tuple(frozenset({i,(i+1)%12}) for i in range(12))
        self.assertEqual(maximal_closed_projections(ds),(tuple(range(12)),))
        # Irreducible ring of 12 bits requires 4096 local states; not admitted.
        fields=[f'a{i}' for i in range(12)]
        code='*State('+','.join(f'{x}:B' for x in fields)+')\n*Input(enable:B)\n>step(s:State,x:Input):State\n  _ >> State('+','.join(f's.a{i}!=s.a{(i+1)%12}' for i in range(12))+')\n'
        with self.assertRaises(Unsupported):prepare_finite(CompilationPipeline().compile_text(code).model,'step')
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_native_overlap_sparse_and_mask(self):
        channels=8;p=prepare_finite(CompilationPipeline().compile_text(source(channels)).model,'step',qs(channels));rng=random.Random(298)
        def vals(fields):return {k:bool(rng.getrandbits(1)) for k,_ in fields}
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);exes=[]
            for pref in (False,True):
                src=r/f'{pref}.cpp';exe=r/f'{pref}';src.write_text(render(p,mask_summaries=pref))
                subprocess.run(['g++','-std=c++20','-O3','-fsanitize=undefined','-fno-sanitize-recover=all',str(src),'-o',str(exe)],check=True,capture_output=True);exes.append(exe)
            for i in range(30):
                s=vals(p.state.fields);v=vals(p.input.fields);n=rng.randrange(200)
                ev=[] if i%4==0 else [(t,vals(p.input.fields)) for t in sorted(rng.sample(range(n),rng.randrange(min(n,8)+1)))]
                expected=reference(p,s,v,n,ev,channels);raw=[]
                for sparse in (False,True):
                    ip=r/'in';ip.write_bytes(encode(p,s,v,n,ev,sparse=sparse))
                    for j,exe in enumerate(exes):
                        for mode in ('tick','routed'):
                            out=r/f'{i}-{sparse}-{j}-{mode}';subprocess.run([str(exe),str(ip),str(out),mode],check=True,capture_output=True)
                            raw.append(out.read_bytes());self.assertEqual(decode(p,raw[-1],n),expected)
                self.assertTrue(all(a==raw[0] for a in raw))
