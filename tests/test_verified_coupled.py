import copy,json,random,unittest,subprocess,sys,tempfile,shutil
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.pure_runtime import PureGlyphProgram,VariantValue
from glyph.verified_coupled import prepare_coupled,verify_coupled,observe_coupled,run_coupled,Unsupported
from test_verified_affine import bank_source,bank_queries
def source(n):
    return bank_source(n).replace('>step','>data_step')+'''
+Phase=Boot|Run|Wait
*CState(phase:Phase,gate:B)
*CInput(reset:B,hold:B)
>ctrl_step(s:CState,x:CInput):CState
  x.reset >> CState(Boot,false)
  x.hold >> s
  s.phase==Boot >> CState(Run,true)
  s.phase==Run >> CState(Wait,false)
  _ >> CState(Run,true)
*External(reset:B,inject:B)
*SystemState(control:CState,data:State)
*SystemInput(control:CInput,data:External)
>step(s:SystemState,x:SystemInput):SystemState
  _ >> SystemState(ctrl_step(s.control,x.control),data_step(s.data,Input(x.data.reset,s.control.gate,x.data.inject)))
'''
def specs(n):
    return {'control':{'backend':'finite','queries':[{'name':'active','terms':[{'field':'phase','value':'Run'},{'field':'gate','value':True}]}]},'data':{'backend':'affine','queries':bank_queries(n)}}
def reference(m,p,s,u,ticks,events):
    r=PureGlyphProgram(m);state=copy.deepcopy(s);state['control']['phase']=VariantValue('Phase',state['control']['phase'])
    iv=copy.deepcopy(u);states=[];e=dict(events)
    for t in range(ticks+1):
        states.append(state)
        if t==ticks:break
        if t in e:iv=e[t]
        state=r.invoke('step',{'s':state,'x':iv})
    def plain(v):
        if isinstance(v,VariantValue):return v.variant
        if isinstance(v,dict) or hasattr(v,'items'):return {k:plain(j) for k,j in v.items()}
        return v
    hist=list(map(plain,states))
    def hits(predicate):
        xs=[i for i,s in enumerate(hist) if predicate(s)]
        return {'count':len(xs),'first_tick':xs[0] if xs else None}
    control=[[hits(lambda x,field=field,v=v:x['control'][field]==v) for v in dom] for field,dom in [('phase',('Boot','Run','Wait')),('gate',(False,True))]]
    data={}
    for q in p.data.queries:
        def match(x):return bool(sum(x['data'][k] for i,(k,_) in enumerate(p.data.state.fields) if q.mask>>i&1)%2)==q.value
        data[q.name]={'first_hit':hits(match)['first_tick'],'first_miss':hits(lambda x:not match(x))['first_tick']}
    return hist[-1],{'control':{'counts':[[x['count'] for x in row] for row in control],'first_tick':[[x['first_tick'] for x in row] for row in control],
                        'queries':{'active':hits(lambda x:x['control']['phase']=='Run' and x['control']['gate'])}},'data':{'queries':data}}
class CoupledTests(unittest.TestCase):
    def test_source_wiring_and_certificate(self):
        src=source(4);m=CompilationPipeline().compile_text(src).model;p=prepare_coupled(m,'step',specs(4));cert=json.loads(json.dumps(p.certificate()))
        self.assertEqual(verify_coupled(m,cert).certificate(),p.certificate())
        bad=copy.deepcopy(cert);bad['wires'][1][2]='phase'
        with self.assertRaises(Unsupported):verify_coupled(m,bad)
        with self.assertRaises(Unsupported):verify_coupled(CompilationPipeline().compile_text(src+'\n# changed\n').model,cert)
        for badsrc in (src.replace('s.control.gate','s.data.flag'),
                       src.replace('s.control.gate','x.data.reset'),
                       src.replace('s.control.gate','!s.control.gate'),
                       src.replace('s.control.gate','ctrl_step(s.control,x.control).gate')):
            with self.assertRaises(Unsupported):prepare_coupled(CompilationPipeline().compile_text(badsrc).model,'step',specs(4))
    def test_whole_ast_randomized_old_state_and_events(self):
        n=5;m=CompilationPipeline().compile_text(source(n)).model;p=prepare_coupled(m,'step',specs(n));rng=random.Random(8401)
        def iv():return {'control':{k:bool(rng.getrandbits(1)) for k in ('reset','hold')},'data':{k:bool(rng.getrandbits(1)) for k in ('reset','inject')}}
        for i in range(80):
            s={'control':{'phase':rng.choice(('Boot','Run','Wait')),'gate':bool(rng.getrandbits(1))},'data':{k:bool(rng.getrandbits(1)) for k,_ in p.data.state.fields}}
            n=rng.randrange(140);u=iv();events=[(t,iv()) for t in sorted(rng.sample(range(n),rng.randrange(min(n,8)+1)))]
            got=observe_coupled(p,s,u,n,events)
            self.assertEqual((got['last_state'],got['observations']),reference(m,p,s,u,n,events))
    def test_long_63bit_controlled_period_with_partial_event(self):
        n=31;m=CompilationPipeline().compile_text(source(n)).model;p=prepare_coupled(m,'step',specs(n))
        s={'control':{'phase':'Boot','gate':False},'data':{k:False for k,_ in p.data.state.fields}}
        s['data']['a0']=s['data']['b0']=True
        u={'control':{'reset':False,'hold':False},'data':{'reset':False,'inject':False}}
        got=observe_coupled(p,s,u,100_000_000,[(1003,{**u,'data':{'reset':False,'inject':True}})])
        self.assertEqual(got['observations']['data']['queries']['equal_head'],{'first_hit':0,'first_miss':None})
        self.assertEqual(got['observations']['data']['queries']['flag_zero'],{'first_hit':0,'first_miss':None})
        self.assertGreater(got['diagnostic']['verified_absence_rows'],0)
        self.assertEqual(sum(got['observations']['control']['counts'][0]),100_000_001)
        prev=observe_coupled(p,s,u,99_999_999,[(1003,{**u,'data':{'reset':False,'inject':True}})])
        self.assertEqual(got['last_state'],observe_coupled(p,prev['last_state'],{**u,'data':{'reset':False,'inject':True}},1,[])['last_state'])
    def test_cli_and_assertion_contract(self):
        root=Path(__file__).resolve().parents[1];src=root/'examples/verified_coupled_periodic.glyph';sc=root/'examples/verified_coupled_periodic_scenarios.json'
        cfg=json.loads(sc.read_text());m=CompilationPipeline().compile_text(src.read_text()).model;p=prepare_coupled(m,'step',cfg['components'])
        good=run_coupled(p,cfg);self.assertTrue(good['all_pass'])
        bad=copy.deepcopy(cfg);bad['scenarios'][0]['assertions']['data'][0]['kind']='query_never'
        self.assertFalse(run_coupled(p,bad)['all_pass'])
        invalid=copy.deepcopy(bad);invalid['scenarios'][0]['assertions']['data'][0]['kind']='count'
        with self.assertRaises(ValueError):run_coupled(p,invalid)
        changed=copy.deepcopy(cfg);changed['components']['data']['queries']=[]
        with self.assertRaises(ValueError):run_coupled(p,changed)
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);out=r/'out';cmd=[sys.executable,'-m','glyph.verified_sim_cli',str(src),str(sc),'--function','step','--output',str(out)]
            subprocess.run(cmd,check=True,capture_output=True)
            got=json.loads(out.read_text());self.assertEqual(got['scenarios'],good['scenarios'])
            q=r/'q';q.write_text(json.dumps(cfg['components']));cert=r/'cert';cmd=[sys.executable,'-m','glyph.verified_build_cli',str(src),'--backend','coupled']
            subprocess.run([*cmd,'--function','step','--queries',str(q),'--certificate',str(cert)],check=True,capture_output=True)
            subprocess.run([*cmd,'--verify',str(cert)],check=True,capture_output=True)
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_native_dense_fallback_and_binary_validation(self):
        from glyph.verified_coupled_native import CoupledNativeSession,encode,decode
        n=31;m=CompilationPipeline().compile_text(source(n)).model;p=prepare_coupled(m,'step',specs(n));rng=random.Random(661)
        def iv():return {'control':{k:bool(rng.getrandbits(1)) for k in ('reset','hold')},'data':{k:bool(rng.getrandbits(1)) for k in ('reset','inject')}}
        items=[]
        for i in range(30):
            s={'control':{'phase':rng.choice(('Boot','Run','Wait')),'gate':bool(rng.getrandbits(1))},'data':{k:bool(rng.getrandbits(1)) for k,_ in p.data.state.fields}}
            ticks=rng.randrange(180);u=iv();events=[(t,iv()) for t in sorted(rng.sample(range(ticks),rng.randrange(min(ticks,25)+1)))]
            items.append((s,u,ticks,events))
        with CoupledNativeSession(p) as session:
            got=session.run_items(items)
            for row,item in zip(got,items):
                expect=observe_coupled(p,*item)
                self.assertEqual((row['last_state'],row['observations']),(expect['last_state'],expect['observations']))
            from glyph.verified_coupled_native import encode_patches
            cfg={'format':'glyph.verified-coupled.scenarios.v1','components':specs(n),'scenarios':[]}
            for i,(s,u,ticks,events) in enumerate(items):
                prior=u;patches=[]
                for t,now in events:
                    # Use a mix of sparse patches and full sets, keeping
                    # explicit no-op events (valid and same binary state).
                    diff={k:{a:b for a,b in now[k].items() if prior[k][a]!=b} for k in now}
                    diff={k:v for k,v in diff.items() if v}
                    patches.append({'tick':t,'set':diff or now});prior=now
                cfg['scenarios'].append({'name':str(i),'ticks':ticks,'initial_state':s,'initial_input':u,'events':patches,'assertions':{'control':[],'data':[]}})
            raw=encode(session.l,items)
            self.assertEqual(raw,encode_patches(session.l,cfg['scenarios']))
            self.assertEqual(len(raw),40+sum(48+session.l.event_struct.size*len(e) for _,_,_,e in items))
            test=run_coupled(p,cfg,native=session)
            self.assertTrue(test['all_pass'])
            self.assertEqual([(x['last_state'],x['observations']) for x in test['scenarios']],[(x['last_state'],x['observations']) for x in got])
            invalid=copy.deepcopy(cfg);invalid['scenarios'][0]['initial_input']['data']['inject']=1
            with self.assertRaises(ValueError):run_coupled(p,invalid,native=session)
            bad=session.root/'bad';out=session.root/'badout'
            for payload in (raw+b'x',bytes([raw[0]^1])+raw[1:],raw[:-1]):
                bad.write_bytes(payload);r=subprocess.run([str(session.exe),str(bad),str(out)],capture_output=True)
                self.assertNotEqual(r.returncode,0)
            with self.assertRaises(ValueError):decode(session.l,b'wrong',[0])
