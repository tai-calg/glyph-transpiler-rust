import copy,json,random,shutil,struct,subprocess,tempfile,unittest
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.verified_multi_control import prepare_multi,observe_multi,Unsupported,MultiAutoSession
from glyph.verified_multi_native import MultiNativeSession,encode,encode_scenarios,decode
from test_verified_multi_control import source,specs,reference


def clocks_source(a,b,*,identity=True):
    # Actual unequal prime periods, projected gate true only at one phase.
    # Joint period exceeds 256 but individual state tables fit.
    src='*Ctrl(reset:B,hold:B)\n'
    for k,n in [('A',a),('BPhase',b)]:
        v=[f'{k}P{i}' for i in range(n)]
        src+=f'+{k}='+'|'.join(v)+'\n'
        src+=f'*C{k}(phase:{k},gate:B)\n>ctrl_{k}(s:C{k},x:Ctrl):C{k}\n'
        src+=f'  x.reset >> C{k}({v[0]},true)\n  x.hold >> s\n'
        src+=''.join(f'  s.phase=={v[i]} >> C{k}({v[i+1]},false)\n' for i in range(n-1))
        src+=f'  _ >> C{k}({v[0]},true)\n'
    src+='''*Data(a0:B,a1:B,a2:B)
*Drive(enable:B,gate2:B,inject:B,mix:B)
*Ext(inject:B,mix:B)
>data_step(s:Data,x:Drive):Data
  x.enable >> Data(s.a1,s.a2,((((s.a0!=s.a1)!=x.inject)!=x.mix)!=x.gate2))
  _ >> s
*Top(a:CA,b:CBPhase,data:Data)
*Input(control:Ctrl,ext:Ext)
>step(s:Top,x:Input):Top
  _ >> Top(ctrl_A(s.a,x.control),ctrl_BPhase(s.b,x.control),data_step(s.data,Drive(s.a.gate,s.b.gate,x.ext.inject,x.ext.mix)))
'''
    if not identity:
        src=src.replace('  x.enable >> Data(s.a1,s.a2,((((s.a0!=s.a1)!=x.inject)!=x.mix)!=x.gate2))\n  _ >> s','  _ >> Data(s.a1,s.a2,(((((s.a0!=s.a1)!=x.inject)!=x.mix)!=x.gate2)!=x.enable))')
    return src


@unittest.skipUnless(shutil.which('g++'),'g++ required')
class MultiNativeTests(unittest.TestCase):
    def test_random_source_batched_and_protocol(self):
        n=7;m=CompilationPipeline().compile_text(source(n)).model
        p=prepare_multi(m,'step',specs(n));rng=random.Random(2991);items=[]
        def inp():return {'control':{k:bool(rng.getrandbits(1)) for k in ('reset','hold')},'ext':{k:bool(rng.getrandbits(1)) for k in ('inject','mix')}}
        for i in range(60):
            s={'a':{'phase':rng.choice(('Even','Odd')),'gate':bool(rng.getrandbits(1))},'b':{'phase':rng.choice(('First','Second','Third')),'gate':bool(rng.getrandbits(1))},'data':{f'a{j}':bool(rng.getrandbits(1)) for j in range(n)}}
            u=inp();t=rng.randrange(200);ev=[(x,inp()) for x in sorted(rng.sample(range(t),min(t,9)))]
            items.append((s,u,t,ev))
        expected=[reference(m,*x) for x in items]
        with MultiNativeSession(p) as s:
            rows,size=s.run_items(items)
            self.assertEqual([(r['last_state'],r['observations']) for r in rows],expected)
            self.assertEqual(size,40+sum(16+2+8+3+7*len(x[3]) for x in items))
            bad=copy.deepcopy(items);bad[0][1]['ext']['mix']=1
            with self.assertRaises(ValueError):s.run_items(bad)
            packet=encode(s.layout,items)
            scenarios=[{'name':str(i),'ticks':t,'initial_state':st,'initial_input':iv,'events':[{'tick':x,'set':v} for x,v in ev],'assertions':{k:[] for k in st}} for i,(st,iv,t,ev) in enumerate(items)]
            self.assertEqual(packet,encode_scenarios(s.layout,scenarios))
            self.assertEqual(s.run_scenarios(scenarios),(rows,size))
            with tempfile.TemporaryDirectory(dir=s.root) as d:
                r=Path(d);i=r/'in';o=r/'out'
                i.write_bytes(packet);subprocess.run([str(s.exe),str(i),str(o)],check=True,capture_output=True)
                actual=o.read_bytes();self.assertEqual(decode(s.layout,actual,[x[2] for x in items]),rows)
                for corrupt in (b'X'+packet[1:],packet[:-1],packet+b'X',packet[:68]+bytes([255])+packet[69:]):
                    i.write_bytes(corrupt);self.assertNotEqual(subprocess.run([str(s.exe),str(i),str(o)],capture_output=True).returncode,0)
                for corrupt in (b'X'+actual[1:],actual[:-1],actual+b'X'):
                    with self.assertRaises(ValueError):decode(s.layout,corrupt,[x[2] for x in items])
        with self.assertRaises(ValueError):s.run_items(items)
    def test_overbudget_lcm_exact_fallback(self):
        from glyph.pure_runtime import PureGlyphProgram,VariantValue
        m=CompilationPipeline().compile_text(clocks_source(17,19,identity=False)).model;p=prepare_multi(m,'step',specs(3))
        a={'a':{'phase':'AP0','gate':True},'b':{'phase':'BPhaseP0','gate':True},'data':{'a0':True,'a1':False,'a2':False}}
        u={'control':{'reset':False,'hold':False},'ext':{'inject':False,'mix':False}};ticks=1500
        with self.assertRaises(Unsupported):observe_multi(p,a,u,ticks,[])
        with MultiNativeSession(p) as s:r,_=s.run_items([(a,u,ticks,[])])
        cfg={'format':'glyph.verified-multi-control.scenarios.v1','components':specs(3),'scenarios':[{'name':'overbudget','ticks':ticks,'initial_state':a,'initial_input':u,'events':[],'assertions':{k:[] for k in a}}]}
        with MultiAutoSession(p) as s:
            got=s.run(cfg)
            self.assertEqual(got['selected_executor'],'native-tick');self.assertEqual(got['executor_reason'],'proved waveform budget exceeded')
            self.assertEqual((got['scenarios'][0]['last_state'],got['scenarios'][0]['observations']),(r[0]['last_state'],r[0]['observations']))
            got=s.run(cfg);self.assertEqual(got['build_ms'],0.)
        import sys
        with tempfile.TemporaryDirectory() as d:
            rpath=Path(d);sp=rpath/'src';sp.write_text(clocks_source(17,19,identity=False));cp=rpath/'cfg';cp.write_text(json.dumps(cfg));out=rpath/'out'
            subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(sp),str(cp),'--function','step','--output',str(out),'--multi-executor','auto'],check=True,capture_output=True)
            self.assertEqual(json.loads(out.read_text())['selected_executor'],'native-tick')
        # Independent source AST replay including all root counts and data queries.
        q=PureGlyphProgram(m);state=copy.deepcopy(a);state['a']['phase']=VariantValue('A','AP0');state['b']['phase']=VariantValue('BPhase','BPhaseP0');hist=[]
        def plain(v):
            if isinstance(v,VariantValue):return v.variant
            if hasattr(v,'items'):return {k:plain(x) for k,x in v.items()}
            return v
        for t in range(ticks+1):
            hist.append(plain(state))
            if t<ticks:state=q.invoke('step',{'s':state,'x':u})
        self.assertEqual(r[0]['last_state'],hist[-1])
        for k,ph,n in [('a','A',17),('b','BPhase',19)]:
            seqs=[[x[k]['phase'] for x in hist],[x[k]['gate'] for x in hist]]
            domains=[[f'{ph}P{i}' for i in range(n)],[False,True]]
            obs=r[0]['observations'][k]
            self.assertEqual(obs['counts'],[[seq.count(v) for v in dom] for seq,dom in zip(seqs,domains)])
            self.assertEqual(obs['first_tick'],[[seq.index(v) if v in seq else None for v in dom] for seq,dom in zip(seqs,domains)])
        for query in specs(3)['data']['queries']:
            seq=[bool(sum(x['data'][f] for f in query['fields'])%2)==query['value'] for x in hist]
            self.assertEqual(r[0]['observations']['data']['queries'][query['name']],{'first_hit':seq.index(True) if True in seq else None,'first_miss':seq.index(False) if False in seq else None})

    def test_multiple_data_shared_input_and_finite_queries(self):
        n=7;src=source(n).replace('data:Data)','data:Data,replica:Data)').replace('x.ext.mix)))','x.ext.mix)),data_step(s.replica,Drive(s.b.gate,s.a.gate,x.control.reset,x.ext.mix)))')
        sp=specs(n)
        sp['a']['queries']=[{'name':'a_gate','terms':[{'field':'phase','value':'Odd'},{'field':'gate','value':True}]}]
        sp['b']['queries']=[{'name':'b_gate','terms':[{'field':'phase','value':'Second'},{'field':'gate','value':True}]}]
        sp['replica']=copy.deepcopy(sp['data'])
        m=CompilationPipeline().compile_text(src).model;p=prepare_multi(m,'step',sp)
        state={'a':{'phase':'Even','gate':False},'b':{'phase':'First','gate':False},'data':{f'a{i}':i==0 for i in range(n)},'replica':{f'a{i}':i==1 for i in range(n)}}
        u={'control':{'reset':False,'hold':False},'ext':{'inject':False,'mix':False}}
        cfg={'format':'glyph.verified-multi-control.scenarios.v1','components':sp,'scenarios':[{'name':'dense','ticks':1600,'initial_state':state,'initial_input':u,'events':[{'tick':i,'set':{'control':{'reset':i%17==0,'hold':i%7==0},'ext':{'inject':i%2==0,'mix':i%3==0}}} for i in range(0,1600,2)],'assertions':{k:[] for k in state}}]}
        from glyph.verified_multi_control import run_multi
        want=run_multi(p,cfg)
        with MultiAutoSession(p,executor='native-tick') as s:
            got=s.run(cfg)
            self.assertEqual(got['selected_executor'],'native-tick')
            self.assertEqual([(v['last_state'],v['observations']) for v in got['scenarios']],[(v['last_state'],v['observations']) for v in want['scenarios']])
            self.assertGreater(got['packet_bytes'],0)

    def test_shared_typed_enum_incremental_wire_packet(self):
        n=7;src=source(n).replace('*Ctrl(reset:B,hold:B)','+Mode=Run|Hold|Reset\n*Ctrl(reset:B,hold:B,mode:Mode)').replace('x.reset >>','x.reset|x.mode==Reset >>').replace('x.hold >>','x.hold|x.mode==Hold >>')
        m=CompilationPipeline().compile_text(src).model;p=prepare_multi(m,'step',specs(n))
        a={'a':{'phase':'Even','gate':False},'b':{'phase':'First','gate':False},'data':{f'a{i}':i==0 for i in range(n)}}
        u={'control':{'reset':False,'hold':False,'mode':'Run'},'ext':{'inject':False,'mix':False}}
        sc={'name':'enum','ticks':100,'initial_state':a,'initial_input':u,'events':[{'tick':7,'set':{'control':{'mode':'Hold'}}},{'tick':10,'set':{'ext':{'mix':True}}},{'tick':23,'set':{'control':{'mode':'Reset','reset':True}}},{'tick':40,'set':{'control':{'mode':'Run','reset':False}}}],'assertions':{k:[] for k in a}}
        config={'format':'glyph.verified-multi-control.scenarios.v1','components':specs(n),'scenarios':[sc]}
        from glyph.verified_multi_control import batch_items
        items=batch_items(p,config)
        with MultiNativeSession(p) as s:
            self.assertEqual(encode(s.layout,items),encode_scenarios(s.layout,[sc]))
            rows,_=s.run_scenarios([sc]);want=observe_multi(p,*items[0])
            self.assertEqual(rows[0]['last_state'],want['last_state']);self.assertEqual(rows[0]['observations'],want['observations'])
            bad=copy.deepcopy(sc);bad['events'][0]['set']['control']['mode']='NotAValue'
            with self.assertRaises(ValueError):s.run_scenarios([bad])


    def test_cost_portfolio_cold_warm_and_budget(self):
        from glyph.verified_multi_control import estimate_multi_cost
        m=CompilationPipeline().compile_text(source(7)).model;p=prepare_multi(m,'step',specs(7))
        self.assertFalse(estimate_multi_cost(p,100000,1000,1)['prefer_native'])
        self.assertTrue(estimate_multi_cost(p,100000,1000,1,native_ready=True)['prefer_native'])
        self.assertTrue(estimate_multi_cost(p,100000,100000,1)['prefer_native'])
        self.assertFalse(estimate_multi_cost(p,100000000,10,1,native_ready=True)['prefer_native'])
        self.assertFalse(estimate_multi_cost(p,300000000,100000,3,native_ready=True)['prefer_native'])
