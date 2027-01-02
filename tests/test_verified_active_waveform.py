import copy,random,shutil,unittest
from glyph.compilation import CompilationPipeline
from glyph.verified_multi_control import prepare_multi,observe_multi,Unsupported
from glyph.verified_multi_native import MultiNativeSession
from glyph.pure_runtime import PureGlyphProgram,VariantValue
from test_verified_multi_native import clocks_source
from test_verified_multi_control import specs

def state(a,b,*,pa=0,pb=0,ga=True,gb=True):
 return {'a':{'phase':f'AP{pa}','gate':ga},'b':{'phase':f'BPhaseP{pb}','gate':gb},'data':{'a0':True,'a1':False,'a2':False}}
def inp(reset=False,hold=False,inject=False,mix=False):
 return {'control':{'reset':reset,'hold':hold},'ext':{'inject':inject,'mix':mix}}
def ref(m,s,u,n,events,a,b):
    p=PureGlyphProgram(m);s=copy.deepcopy(s);s['a']['phase']=VariantValue('A',s['a']['phase']);s['b']['phase']=VariantValue('BPhase',s['b']['phase'])
    def plain(v):
        if isinstance(v,VariantValue):return v.variant
        if hasattr(v,'items'):return {k:plain(x) for k,x in v.items()}
        return v
    hist=[];ev=dict(events)
    for t in range(n+1):
        hist.append(plain(s))
        if t==n:break
        u=ev.get(t,u);s=p.invoke('step',{'s':s,'x':u})
    obs={}
    for k,ph,count in [('a','A',a),('b','BPhase',b)]:
        seqs=[[x[k]['phase'] for x in hist],[x[k]['gate'] for x in hist]]
        domains=[[f'{ph}P{i}' for i in range(count)],[False,True]]
        obs[k]={'counts':[[seq.count(v) for v in dom] for seq,dom in zip(seqs,domains)],
                'first_tick':[[seq.index(v) if v in seq else None for v in dom] for seq,dom in zip(seqs,domains)]}
    q={}
    for spec in specs(3)['data']['queries']:
        seq=[bool(sum(x['data'][f] for f in spec['fields'])%2)==spec['value'] for x in hist]
        q[spec['name']]={'first_hit':seq.index(True) if True in seq else None,'first_miss':seq.index(False) if False in seq else None}
    obs['data']={'queries':q};return hist[-1],obs

class ActiveTests(unittest.TestCase):
    def test_random_transients_events_and_physical_time(self):
        rng=random.Random(799)
        for a,b in ((17,19),(23,29),(31,37)):
            m=CompilationPipeline().compile_text(clocks_source(a,b)).model;p=prepare_multi(m,'step',specs(3))
            c=observe_multi(p,state(a,b),inp(),100_000_000,[])
            self.assertGreater(c['diagnostic']['active_skipped_ticks'],90_000_000)
            self.assertEqual(c['diagnostic']['max_active_period'],b)
            for i in range(12):
                s=state(a,b,pa=rng.randrange(a),pb=rng.randrange(b),ga=bool(rng.getrandbits(1)),gb=bool(rng.getrandbits(1)))
                s['data']={k:bool(rng.getrandbits(1)) for k in s['data']}
                u=inp();n=rng.randrange(600,1600)
                ev=[(400,inp(hold=i%3==0,inject=True)),(500,inp(reset=i%4==0,mix=True)),(600,inp(inject=bool(i%2)))] if n>600 else []
                got=observe_multi(p,s,u,n,ev)
                self.assertEqual((got['last_state'],got['observations']),ref(m,s,u,n,ev,a,b))
    def test_absence_of_identity_never_skips(self):
        p=prepare_multi(CompilationPipeline().compile_text(clocks_source(17,19,identity=False)).model,'step',specs(3))
        with self.assertRaises(Unsupported):observe_multi(p,state(17,19),inp(),1000000,[])
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_large_independent_native_truth(self):
        a,b=53,59
        m=CompilationPipeline().compile_text(clocks_source(a,b)).model;p=prepare_multi(m,'step',specs(3))
        items=[(state(a,b),inp(),100_000_000,[]),(state(a,b,pa=18,pb=7,ga=False,gb=True),inp(),100_000_000,[(1003,inp(inject=True)),(50_000_003,inp(mix=True))])]
        with MultiNativeSession(p) as s:r,_=s.run_items(items)
        for row,item in zip(r,items):
            got=observe_multi(p,*item)
            self.assertEqual((got['last_state'],got['observations']),(row['last_state'],row['observations']))
            self.assertGreater(got['diagnostic']['active_skipped_ticks'],95_000_000)

    def test_non_coprime_crt_residue_sets(self):
        from math import lcm
        from glyph.verified_active_waveform import intersect_residues
        rng=random.Random(1235)
        for _ in range(120):
            mods=[rng.randrange(2,13) for _ in range(3)]
            constraints=[(m,tuple(i for i in range(m) if rng.randrange(3)==0)) for m in mods]
            try:p,got=intersect_residues(constraints)
            except Unsupported:continue
            period=lcm(*mods)
            expanded={v for v in range(period) if v%p in got}
            expected={v for v in range(period) if all(v%m in r for m,r in constraints)}
            self.assertEqual(expanded,expected)
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_four_gate_intersection_and_time_remap(self):
        import sys
        from pathlib import Path
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        from benchmark_verified_multi_gate import make_source,make_config
        from glyph.verified_multi_control import batch_items
        from glyph.verified_active_waveform import identities
        periods=(17,19,23,29);m=CompilationPipeline().compile_text(make_source(periods,7)).model
        cfg=make_config(periods,7,1000000);p=prepare_multi(m,'step',cfg['components'])
        self.assertEqual(len(identities(p.data[0].plan)),4)
        items=batch_items(p,cfg)
        with MultiNativeSession(p) as native:
            want,_=native.run_items(items)
            for x,y in zip(items,want):
                got=observe_multi(p,*x)
                self.assertEqual((got['last_state'],got['observations']),(y['last_state'],y['observations']))
                self.assertGreater(got['diagnostic']['active_skipped_ticks'],999990)
            # Non-coprime periods can yield no compatible active residue;
            # no transition is invented. High-period compatible/incompatible
            # combinations are checked against independently native tick.
            periods2=(12,18,25,49);cfg2=make_config(periods2,7,1000000)
            p2=prepare_multi(CompilationPipeline().compile_text(make_source(periods2,7)).model,'step',cfg2['components'])
            items2=batch_items(p2,cfg2)
            with MultiNativeSession(p2) as native2:
                want2,_=native2.run_items(items2)
                for x,y in zip(items2,want2):
                    got=observe_multi(p2,*x)
                    self.assertEqual((got['last_state'],got['observations']),(y['last_state'],y['observations']))
