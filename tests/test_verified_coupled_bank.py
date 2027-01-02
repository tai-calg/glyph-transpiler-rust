import copy,json,random,unittest,subprocess,sys,tempfile
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.pure_runtime import PureGlyphProgram,VariantValue
from glyph.verified_coupled_bank import prepare_bank,verify_bank,observe_bank,run_bank,Unsupported
from test_verified_coupled import source,specs
def bank_source(n,lanes):
    src=source(n).split('*SystemState(')[0]
    state=','.join(f'd{i}:State' for i in range(lanes));ext=','.join(f'e{i}:External' for i in range(2))
    calls=','.join(f'data_step(s.d{i},Input(x.e{i%2}.reset,s.control.gate,x.e{i%2}.inject))' for i in range(lanes))
    return src+f'*BankState(control:CState,{state})\n*BankInput(control:CInput,{ext})\n>step(s:BankState,x:BankInput):BankState\n  _ >> BankState(ctrl_step(s.control,x.control),{calls})\n'
def bank_specs(n,lanes):
    base=specs(n);return {'control':base['control'],**{f'd{i}':copy.deepcopy(base['data']) for i in range(lanes)}}
class BankTests(unittest.TestCase):
    def test_bank_whole_source_and_shared_plan(self):
        n=5;lanes=3;src=bank_source(n,lanes);m=CompilationPipeline().compile_text(src).model;p=prepare_bank(m,'step',bank_specs(n,lanes))
        self.assertIs(p.data[0].plan,p.data[2].plan)
        cert=json.loads(json.dumps(p.certificate()));self.assertEqual(verify_bank(m,cert).certificate(),p.certificate())
        bad=copy.deepcopy(cert);bad['data'][1]['wires'][0][2]='e0'
        with self.assertRaises(Unsupported):verify_bank(m,bad)
        for badsrc in (src.replace('s.control.gate','s.d0.flag'),src.replace('s.control.gate','!s.control.gate')):
            with self.assertRaises(Unsupported):prepare_bank(CompilationPipeline().compile_text(badsrc).model,'step',bank_specs(n,lanes))
        rng=random.Random(2027)
        def iv():return {'control':{k:bool(rng.getrandbits(1)) for k in ('reset','hold')},**{f'e{i}':{k:bool(rng.getrandbits(1)) for k in ('reset','inject')} for i in range(2)}}
        for _ in range(40):
            state={'control':{'phase':rng.choice(('Boot','Run','Wait')),'gate':bool(rng.getrandbits(1))},**{c.field:{k:bool(rng.getrandbits(1)) for k,_ in c.plan.state.fields} for c in p.data}}
            inp=iv();ticks=rng.randrange(120);events=[(t,iv()) for t in sorted(rng.sample(range(ticks),min(ticks,5)))]
            got=observe_bank(p,state,inp,ticks,events);ref=PureGlyphProgram(m);s=copy.deepcopy(state);s['control']['phase']=VariantValue('Phase',s['control']['phase']);changes=dict(events);u=inp
            hist=[]
            def plain(x):
                if isinstance(x,VariantValue):return x.variant
                if isinstance(x,dict) or hasattr(x,'items'):return {k:plain(v) for k,v in x.items()}
                return x
            for t in range(ticks+1):
                hist.append(plain(s))
                if t==ticks:break
                if t in changes:u=changes[t]
                s=ref.invoke('step',{'s':s,'x':u})
            self.assertEqual(got['last_state'],hist[-1])
            for c in p.data:
                for q in c.plan.queries:
                    seq=[bool(sum(x[c.field][k] for j,(k,_) in enumerate(c.plan.state.fields) if q.mask>>j&1)%2)==q.value for x in hist]
                    self.assertEqual(got['observations'][c.field]['queries'][q.name],{'first_hit':seq.index(True) if True in seq else None,'first_miss':seq.index(False) if False in seq else None})
            for j,(field,domain) in enumerate((('phase',('Boot','Run','Wait')),('gate',(False,True)))):
                seq=[x['control'][field] for x in hist]
                self.assertEqual(got['observations']['control']['counts'][j],[seq.count(v) for v in domain])
                self.assertEqual(got['observations']['control']['first_tick'][j],[seq.index(v) if v in seq else None for v in domain])
    def test_eight_wide_bank_long(self):
        n=31;lanes=8;m=CompilationPipeline().compile_text(bank_source(n,lanes)).model;p=prepare_bank(m,'step',bank_specs(n,lanes))
        s={'control':{'phase':'Boot','gate':False},**{c.field:{k:k in ('a0','b0') for k,_ in c.plan.state.fields} for c in p.data}}
        u={'control':{'reset':False,'hold':False},'e0':{'reset':False,'inject':False},'e1':{'reset':False,'inject':True}}
        got=observe_bank(p,s,u,100_000_000,[])
        self.assertEqual(got['diagnostic']['controller_orbits'],1)
        self.assertEqual(got['diagnostic']['shared_compiled_data_plans'],1)
        for c in p.data:self.assertEqual(got['observations'][c.field]['queries']['equal_head'],{'first_hit':0,'first_miss':None})
        self.assertEqual(got['last_state']['d0'],got['last_state']['d2'])
        self.assertEqual(got['last_state']['d1'],got['last_state']['d3'])
    def test_cli_bank_and_cert(self):
        root=Path(__file__).resolve().parents[1];src=root/'examples/verified_coupled_bank.glyph';sc=root/'examples/verified_coupled_bank_scenarios.json'
        cfg=json.loads(sc.read_text());p=prepare_bank(CompilationPipeline().compile_text(src.read_text()).model,'step',cfg['components'])
        expected=run_bank(p,cfg);self.assertTrue(expected['all_pass'])
        bad=copy.deepcopy(cfg);bad['scenarios'][0]['assertions']['d3'][0]['kind']='query_never';self.assertFalse(run_bank(p,bad)['all_pass'])
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);out=r/'out';subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(sc),'--function','step','--output',str(out)],check=True,capture_output=True)
            actual=json.loads(out.read_text());self.assertEqual(actual['scenarios'],expected['scenarios'])
            q=r/'q';q.write_text(json.dumps(cfg['components']));cert=r/'cert';cmd=[sys.executable,'-m','glyph.verified_build_cli',str(src),'--backend','coupled-bank']
            subprocess.run([*cmd,'--function','step','--queries',str(q),'--certificate',str(cert)],check=True,capture_output=True)
            subprocess.run([*cmd,'--verify',str(cert)],check=True,capture_output=True)
