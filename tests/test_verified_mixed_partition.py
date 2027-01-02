import copy,json,random,subprocess,sys,tempfile,unittest,shutil
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.pure_runtime import PureGlyphProgram,VariantValue
from glyph.verified_dependency_graph import prepare_graph,verify_graph,run_graph,Unsupported
ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'examples/verified_mixed_partition.glyph'
CONFIG=ROOT/'examples/verified_mixed_partition_scenarios.json'

def reference(m,specs,row):
    r=PureGlyphProgram(m);s=copy.deepcopy(row['initial_state']);u=copy.deepcopy(row['initial_input'])
    for k,f,ty in [('a','phase','A'),('b','phase','BPhase'),('region','mode','Mode')]:
        s[k][f]=VariantValue(ty,s[k][f])
    changes={e['tick']:e['set'] for e in row['events']};hist=[]
    def plain(v):
        if isinstance(v,VariantValue):return v.variant
        if hasattr(v,'items'):return {k:plain(x) for k,x in v.items()}
        return v
    for t in range(row['ticks']+1):
        hist.append(plain(s))
        if t==row['ticks']:break
        for k,patch in changes.get(t,{}).items():u[k].update(patch)
        s=r.invoke('step',{'s':s,'x':u})
    def hits(pred):
        seq=[i for i,x in enumerate(hist) if pred(x)]
        return len(seq),seq[0] if seq else None
    obs={}
    for k,phases in [('a',('Even','Odd')),('b',('First','Second','Third'))]:
        h=[[hits(lambda x,f=f,v=v:x[k][f]==v) for v in vs] for f,vs in [('phase',phases),('gate',(False,True))]]
        obs[k]={'counts':[[v[0] for v in hrow] for hrow in h],'first_tick':[[v[1] for v in hrow] for hrow in h]}
    h={v:hits(lambda x,v=v:x['region']['mode']==v) for v in ('Idle','Work','Pause','Done')}
    obs['region']={'counts':{k:v[0] for k,v in h.items()},'first_tick':{k:v[1] for k,v in h.items()}}
    for k in ('left','right','data'):
        q={}
        for spec in specs[k]['queries']:
            yes=lambda x:bool(sum(x[k][f] for f in spec['fields'])%2)==spec['value']
            q[spec['name']]={'first_hit':hits(yes)[1],'first_miss':hits(lambda x:not yes(x))[1]}
        obs[k]={'queries':q}
    return hist[-1],obs

class MixedTests(unittest.TestCase):
    def setUp(self):
        self.src=SOURCE.read_text();self.cfg=json.loads(CONFIG.read_text())
        self.m=CompilationPipeline().compile_text(self.src).model
        self.p=prepare_graph(self.m,'step',self.cfg['components'])
    def test_composition_certificate_and_feedback_rejection(self):
        self.assertEqual(self.p.backend,'mixed-partition')
        self.assertEqual([(p.nodes,p.dispatch.backend) for p in self.p.plan.parts],
                         [(('a','b','data'),'multi-control'),(('region',),'hybrid'),(('left','right'),'joint-affine')])
        self.assertIn('ext',self.p.plan.parts[0].inputs);self.assertIn('ext',self.p.plan.parts[2].inputs)
        cert=json.loads(json.dumps(self.p.certificate()));self.assertEqual(verify_graph(self.m,cert).certificate(),self.p.certificate())
        for mut in (lambda x:x['certificate']['parts'][0]['nodes'].append('region'),
                    lambda x:x['certificate']['parts'][2]['inputs'].__setitem__(0,'control'),
                    lambda x:x['certificate']['parts'].reverse(),
                    lambda x:x['certificate']['parts'][0]['dispatch']['graph'].__setitem__('source_sha256','bad')):
            bad=copy.deepcopy(cert);mut(bad)
            with self.assertRaises(Unsupported):verify_graph(self.m,bad)
        # Cross-feedback into finite root must remain a connected unsupported group.
        bad=self.src.replace('ctrl_a(s.a,x.control)','ctrl_a(s.a,Ctrl(s.left.flag,x.control.hold))')
        with self.assertRaises(Unsupported):prepare_graph(CompilationPipeline().compile_text(bad).model,'step',self.cfg['components'])
    def test_random_whole_source_trajectories(self):
        rng=random.Random(499);cfg=copy.deepcopy(self.cfg);cfg['scenarios']=[]
        for i in range(50):
            s=copy.deepcopy(self.cfg['scenarios'][0]);s['name']=str(i);s['ticks']=rng.randrange(160)
            s['initial_state']['a']={'phase':rng.choice(('Even','Odd')),'gate':bool(rng.getrandbits(1))}
            s['initial_state']['b']={'phase':rng.choice(('First','Second','Third')),'gate':bool(rng.getrandbits(1))}
            s['initial_state']['region']={'mode':rng.choice(('Idle','Work','Pause','Done')),'total':rng.choice((0,49999998,49999999,50000000)),'phase':rng.randrange(6)}
            for k in ('data','left','right'):
                s['initial_state'][k]={f:bool(rng.getrandbits(1)) for f in s['initial_state'][k]}
            s['events']=[]
            for t in sorted(rng.sample(range(s['ticks']),min(s['ticks'],5))):
                keys=rng.sample(list(s['initial_input']),rng.randrange(1,4))
                s['events'].append({'tick':t,'set':{k:{f:bool(rng.getrandbits(1)) for f in s['initial_input'][k]} for k in keys}})
            s['assertions']={k:[] for k in s['assertions']};cfg['scenarios'].append(s)
        got=run_graph(self.p,cfg)
        self.assertEqual([(x['last_state'],x['observations']) for x in got['scenarios']],[reference(self.m,cfg['components'],s) for s in cfg['scenarios']])
    def test_persistent_plan_reuses_only_proved_powers(self):
        from glyph.verified_mixed_partition import MixedSession
        cfg={**copy.deepcopy(self.cfg),'format':'glyph.verified-mixed-partition.scenarios.v1'}
        baseline=run_graph(self.p,self.cfg)
        with MixedSession(self.p.plan) as session:
            got=session.run(cfg);self.assertEqual(got['scenarios'],baseline['scenarios'])
            cfg['scenarios'][0]['initial_state']['data']['a1']=True
            cfg['scenarios'][0]['initial_input']['ext']['mix']=True
            cfg['scenarios'][0]['ticks']=91
            cfg['scenarios'][0]['assertions']={k:[] for k in cfg['components']}
            result=session.run(cfg)
            self.assertEqual((result['scenarios'][0]['last_state'],result['scenarios'][0]['observations']),reference(self.m,cfg['components'],cfg['scenarios'][0]))
        with self.assertRaises(ValueError):session.run(cfg)

    def test_global_validation_and_long_cli(self):
        r=run_graph(self.p,self.cfg);self.assertTrue(r['all_pass'])
        self.assertEqual(r['scenarios'][0]['last_state']['region']['total'],50_000_000)
        b=copy.deepcopy(self.cfg);s=b['scenarios'][0]
        s['events']=[{'tick':1,'set':{'ext':{'mix':True}}},{'tick':1,'set':{'region':{'start':False}}}]
        with self.assertRaises(ValueError):run_graph(self.p,b)
        b=copy.deepcopy(self.cfg);b['scenarios'][0]['initial_input']['region']['enable']=1
        with self.assertRaises(ValueError):run_graph(self.p,b)
        b=copy.deepcopy(self.cfg);b['scenarios'][0]['assertions']['left']=[{'name':'never_active','kind':'query_never','query':'active'}]
        self.assertFalse(run_graph(self.p,b)['all_pass'])
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);o=p/'out';q=p/'q';q.write_text(json.dumps(self.cfg['components']));cert=p/'cert'
            subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--output',str(o)],check=True,capture_output=True)
            self.assertEqual(json.loads(o.read_text())['scenarios'],r['scenarios'])
            cmd=[sys.executable,'-m','glyph.verified_build_cli',str(SOURCE),'--backend','graph']
            subprocess.run([*cmd,'--function','step','--queries',str(q),'--certificate',str(cert)],check=True,capture_output=True)
            subprocess.run([*cmd,'--verify',str(cert)],check=True,capture_output=True)

    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_native_policy_routed_only_to_eligible_child(self):
        from glyph.verified_mixed_partition import MixedSession
        cfg=copy.deepcopy(self.cfg)
        for row in cfg['scenarios']:
            row['ticks']=160;row['events']=[e for e in row['events'] if e['tick']<160];row['assertions']={k:[] for k in row['assertions']}
        want=run_graph(self.p,cfg)
        got=run_graph(self.p,cfg,multi_executor='native-tick')
        self.assertEqual(got['scenarios'],want['scenarios'])
        self.assertEqual(got['native_process_count'],1)
        self.assertEqual([x['selected_executor'] for x in got['parts']],['native-tick','reference','reference'])
        with MixedSession(self.p.plan,multi_executor='native-tick') as session:
            for i in range(2):
                r=session.run({**cfg,'format':'glyph.verified-mixed-partition.scenarios.v1'})
                self.assertEqual(r['scenarios'],want['scenarios'])
                if i:self.assertEqual(r['build_ms'],0.)
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_overbudget_native_inside_mixed_graph(self):
        from test_verified_multi_native import clocks_source
        src=clocks_source(17,19,identity=False);region=(ROOT/'examples/verified_hybrid_system.glyph').read_text().split('*AffineState')[0]
        src=region+src.replace('data:Data)','data:Data,region:RegionState)').replace('ext:Ext)','ext:Ext,region:RegionInput)').replace('x.ext.mix)))','x.ext.mix)),region_step(s.region,x.region))')
        from test_verified_multi_control import specs
        sp=specs(3);sp['region']={'backend':'region','queries':[]}
        m=CompilationPipeline().compile_text(src).model;p=prepare_graph(m,'step',sp)
        self.assertEqual(p.backend,'mixed-partition')
        state={'a':{'phase':'AP0','gate':True},'b':{'phase':'BPhaseP0','gate':True},'data':{'a0':True,'a1':False,'a2':False},'region':{'mode':'Idle','total':0,'phase':0}}
        u={'control':{'reset':False,'hold':False},'ext':{'inject':False,'mix':False},'region':{'reset':False,'start':True,'enable':True}}
        c={'format':'glyph.verified-graph.scenarios.v1','components':sp,'scenarios':[{'name':'case','ticks':1500,'initial_state':state,'initial_input':u,'events':[],'assertions':{k:[] for k in state}}]}
        with self.assertRaises(Unsupported):run_graph(p,c)
        r=run_graph(p,c,multi_executor='auto')
        self.assertTrue(r['all_pass']);self.assertEqual(r['parts'][0]['executor_reason'],'proved waveform budget exceeded')
        # Original full source replay, not the projected wrapper's result.
        from glyph.pure_runtime import PureGlyphProgram,VariantValue
        ref=PureGlyphProgram(m);st=copy.deepcopy(state)
        for k,f,ty in [('a','phase','A'),('b','phase','BPhase'),('region','mode','Mode')]:st[k][f]=VariantValue(ty,st[k][f])
        for _ in range(1500):st=ref.invoke('step',{'s':st,'x':u})
        def plain(v):
            if isinstance(v,VariantValue):return v.variant
            if hasattr(v,'items'):return {k:plain(x) for k,x in v.items()}
            return v
        self.assertEqual(r['scenarios'][0]['last_state'],plain(st))
