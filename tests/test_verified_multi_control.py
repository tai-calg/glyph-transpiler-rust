import random,copy,json,unittest,subprocess,sys,tempfile
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.pure_runtime import PureGlyphProgram,VariantValue
from glyph.verified_multi_control import prepare_multi,verify_multi,observe_multi,project_orbit,combine_waveforms,run_multi,Unsupported
def source(n):
    names=','.join(f'a{i}:B' for i in range(n))
    expr=','.join([f's.a{i}' for i in range(1,n)]+[f'((((s.a0!=s.a{n//2})!=x.inject)!=x.mix)!=x.gate2)'])
    return f'''+A=Even|Odd
+BPhase=First|Second|Third
*CA(phase:A,gate:B)
*CB(phase:BPhase,gate:B)
*Ctrl(reset:B,hold:B)
>ctrl_a(s:CA,x:Ctrl):CA
  x.reset >> CA(Even,false)
  x.hold >> s
  s.phase==Even >> CA(Odd,true)
  _ >> CA(Even,false)
>ctrl_b(s:CB,x:Ctrl):CB
  x.reset >> CB(First,false)
  x.hold >> s
  s.phase==First >> CB(Second,true)
  s.phase==Second >> CB(Third,false)
  _ >> CB(First,false)
*Data({names})
*Drive(enable:B,gate2:B,inject:B,mix:B)
*Ext(inject:B,mix:B)
>data_step(s:Data,x:Drive):Data
  x.enable >> Data({expr})
  _ >> s
*Top(a:CA,b:CB,data:Data)
*Input(control:Ctrl,ext:Ext)
>step(s:Top,x:Input):Top
  _ >> Top(ctrl_a(s.a,x.control),ctrl_b(s.b,x.control),data_step(s.data,Drive(s.a.gate,s.b.gate,x.ext.inject,x.ext.mix)))
'''
def specs(n):return {'a':{'backend':'finite','queries':[]},'b':{'backend':'finite','queries':[]},'data':{'backend':'affine','queries':[{'name':'head','fields':['a0'],'value':True},{'name':'tail','fields':[f'a{n-1}'],'value':False}]}}
def reference(m,state,inp,ticks,events):
    r=PureGlyphProgram(m);s=copy.deepcopy(state);s['a']['phase']=VariantValue('A',s['a']['phase']);s['b']['phase']=VariantValue('BPhase',s['b']['phase']);u=inp;changes=dict(events)
    hist=[]
    def plain(x):
        if isinstance(x,VariantValue):return x.variant
        if isinstance(x,dict) or hasattr(x,'items'):return {k:plain(v) for k,v in x.items()}
        return x
    for t in range(ticks+1):
        hist.append(plain(s))
        if t==ticks:break
        if t in changes:u=changes[t]
        s=r.invoke('step',{'s':s,'x':u})
    obs={}
    for k,phases in [('a',('Even','Odd')),('b',('First','Second','Third'))]:
        rows=[[x[k][field] for x in hist] for field in ('phase','gate')]
        obs[k]={'counts':[[seq.count(v) for v in dom] for seq,dom in zip(rows,(phases,(False,True)))],
                'first_tick':[[seq.index(v) if v in seq else None for v in dom] for seq,dom in zip(rows,(phases,(False,True)))]}
    n=len(state['data']);d={}
    for q in specs(n)['data']['queries']:
        seq=[bool(sum(x['data'][k] for k in q['fields'])%2)==q['value'] for x in hist]
        d[q['name']]={'first_hit':seq.index(True) if True in seq else None,'first_miss':seq.index(False) if False in seq else None}
    obs['data']={'queries':d};return hist[-1],obs

class MultiControlTests(unittest.TestCase):
    def test_projection_period_lcm_and_budget(self):
        full=tuple((i%2==0,i%3==0) for i in range(6))
        pre,cyc=project_orbit(full,0,(0,));self.assertEqual(len(cyc),2)
        pre2,cyc2=project_orbit(full,0,(1,));self.assertEqual(len(cyc2),3)
        self.assertEqual(len(combine_waveforms([(pre,cyc),(pre2,cyc2)])[1]),6)
        with self.assertRaises(Unsupported):combine_waveforms([((),tuple(range(13))),((),tuple(range(23)))])
    def test_random_original_source_and_certificate(self):
        n=7;src=source(n);m=CompilationPipeline().compile_text(src).model;p=prepare_multi(m,'step',specs(n));rng=random.Random(252)
        cert=json.loads(json.dumps(p.certificate()));self.assertEqual(verify_multi(m,cert).certificate(),p.certificate())
        bad=copy.deepcopy(cert);bad['data'][0]['wires'][0][2]='b'
        with self.assertRaises(Unsupported):verify_multi(m,bad)
        badsrc=src.replace('ctrl_a(s.a,x.control)','ctrl_a(s.a,Ctrl(s.data.a0,x.control.hold))')
        with self.assertRaises(Unsupported):prepare_multi(CompilationPipeline().compile_text(badsrc).model,'step',specs(n))
        def inp():return {'control':{k:bool(rng.getrandbits(1)) for k in ('reset','hold')},'ext':{k:bool(rng.getrandbits(1)) for k in ('inject','mix')}}
        for i in range(60):
            s={'a':{'phase':rng.choice(('Even','Odd')),'gate':bool(rng.getrandbits(1))},'b':{'phase':rng.choice(('First','Second','Third')),'gate':bool(rng.getrandbits(1))},'data':{f'a{j}':bool(rng.getrandbits(1)) for j in range(n)}}
            u=inp();ticks=rng.randrange(120);events=[(t,inp()) for t in sorted(rng.sample(range(ticks),min(ticks,7)))]
            got=observe_multi(p,s,u,ticks,events)
            self.assertEqual((got['last_state'],got['observations']),reference(m,s,u,ticks,events))
    def test_wide_two_clock_domains(self):
        n=63;src=source(n);p=prepare_multi(CompilationPipeline().compile_text(src).model,'step',specs(n))
        s={'a':{'phase':'Even','gate':False},'b':{'phase':'First','gate':False},'data':{f'a{i}':i==0 for i in range(n)}}
        u={'control':{'reset':False,'hold':False},'ext':{'inject':False,'mix':False}}
        got=observe_multi(p,s,u,100_000_000,[]);self.assertEqual(got['diagnostic']['max_projected_period'],6)
        prev=observe_multi(p,s,u,99_999_999,[]);self.assertEqual(got['last_state'],observe_multi(p,prev['last_state'],u,1,[])['last_state'])
    def test_cli_and_graph_dispatch(self):
        from glyph.verified_dependency_graph import prepare_graph,run_graph
        root=Path(__file__).resolve().parents[1];src=root/'examples/verified_multi_control.glyph';sc=root/'examples/verified_multi_control_scenarios.json'
        cfg=json.loads(sc.read_text());model=CompilationPipeline().compile_text(src.read_text()).model;p=prepare_multi(model,'step',cfg['components']);expected=run_multi(p,cfg)
        self.assertTrue(expected['all_pass']);g=prepare_graph(model,'step',cfg['components']);self.assertEqual(g.backend,'multi-control')
        from glyph.verified_multi_control import MultiControlSession
        with MultiControlSession(p) as session:
            for _ in range(2):
                r=session.run(cfg)
                self.assertEqual([(x['last_state'],x['observations'],x['assertions']) for x in r['scenarios']],[(x['last_state'],x['observations'],x['assertions']) for x in expected['scenarios']])
        with self.assertRaises(ValueError):session.run(cfg)
        gc={**cfg,'format':'glyph.verified-graph.scenarios.v1'};self.assertEqual(run_graph(g,gc)['scenarios'],expected['scenarios'])
        bad=copy.deepcopy(cfg);bad['scenarios'][0]['assertions']['a'][0]['kind']='never'
        self.assertFalse(run_multi(p,bad)['all_pass'])
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);out=r/'out';subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(sc),'--function','step','--output',str(out)],check=True,capture_output=True)
            self.assertEqual(json.loads(out.read_text())['scenarios'],expected['scenarios'])
            q=r/'q';q.write_text(json.dumps(cfg['components']));cert=r/'cert';cmd=[sys.executable,'-m','glyph.verified_build_cli',str(src),'--backend','multi-control']
            subprocess.run([*cmd,'--function','step','--queries',str(q),'--certificate',str(cert)],check=True,capture_output=True)
            subprocess.run([*cmd,'--verify',str(cert)],check=True,capture_output=True)

    def test_rotated_orbit_memo_equivalence(self):
        from glyph.verified_multi_control import memo_orbit
        from glyph.verified_coupled import controller_orbit
        p=prepare_multi(CompilationPipeline().compile_text(source(7)).model,'step',specs(7))
        for r in p.roots:
            # Include inconsistent initial gate bits and held/reset inputs;
            # the transient suffix and cycle rotations are independently checked.
            memo={}
            for u in r.plan.input.domain():
                for z in r.plan.state.domain():
                    orb=controller_orbit(r.plan,z,u)
                    memo_orbit(memo,(z,u),orb)
                    self.assertEqual(memo[(z,u)],orb)
                    for k,v in memo.items():
                        self.assertEqual(v,controller_orbit(r.plan,*k))
