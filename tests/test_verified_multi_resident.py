import copy,random,shutil,tempfile,unittest
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.verified_multi_control import prepare_multi
from glyph.verified_multi_native import MultiNativeSession,encode
from glyph.verified_multi_resident import MultiResidentSession,build,plan
from test_verified_multi_control import source,specs,reference
from test_verified_multi_native import clocks_source

@unittest.skipUnless(shutil.which('g++'),'g++ required')
class MultiResidentTests(unittest.TestCase):
    def test_reused_runtime_multiple_sources_full_observations(self):
        rng=random.Random(14400)
        with tempfile.TemporaryDirectory() as d:
            binary=build(Path(d)/'runtime.so')
            for n in (3,7,13):
                original=source(n)
                # Arbitrary Boolean wire logic and shared external root input.
                if n==7:original=original.replace('x.ext.inject,x.ext.mix','x.ext.inject|s.b.gate,x.ext.mix!=x.control.reset')
                m=CompilationPipeline().compile_text(original).model;sp=specs(n)
                sp['a']['queries']=[{'name':'g','terms':[{'field':'phase','value':'Odd'},{'field':'gate','value':True}]}]
                p=prepare_multi(m,'step',sp);items=[]
                def inp():return {'control':{k:bool(rng.getrandbits(1)) for k in ('reset','hold')},'ext':{k:bool(rng.getrandbits(1)) for k in ('inject','mix')}}
                for i in range(25):
                    st={'a':{'phase':rng.choice(('Even','Odd')),'gate':bool(rng.getrandbits(1))},'b':{'phase':rng.choice(('First','Second','Third')),'gate':bool(rng.getrandbits(1))},'data':{f'a{j}':bool(rng.getrandbits(1)) for j in range(n)}}
                    t=rng.randrange(250);ev=[(x,inp()) for x in sorted(rng.sample(range(t),min(t,15)))]
                    items.append((st,inp(),t,ev))
                # Independent pure reference for default queries, plus existing
                # source-generated native oracle for the extra finite query.
                with MultiNativeSession(p) as native:want,_=native.run_items(items)
                got=MultiResidentSession(p,binary)
                rows,size=got.run_items(items);self.assertEqual(rows,want)
                scenarios=[{'name':str(i),'ticks':t,'initial_state':s,'initial_input':u,'events':[{'tick':x,'set':v} for x,v in ev],'assertions':{k:[] for k in s}} for i,(s,u,t,ev) in enumerate(items)]
                self.assertEqual(got.run_scenarios(scenarios),(rows,size))
                self.assertEqual(got.encoder.encode(scenarios),encode(got.layout,items))
                # Cache cannot admit integer 1 for Boolean true.
                bad=copy.deepcopy(scenarios);bad[0]['events']=[{'tick':0,'set':copy.deepcopy(bad[0]['initial_input'])}]
                bad[0]['ticks']=max(1,bad[0]['ticks']);bad[0]['events'][0]['set']['ext']['mix']=1
                with self.assertRaises(ValueError):got.encoder.encode(bad)
                partial=copy.deepcopy(scenarios)
                for sc in partial:
                    if sc['events']:sc['events'][0]['set']={'ext':{'mix':True}};break
                from glyph.verified_multi_native import encode_scenarios
                self.assertEqual(got.encoder.encode(partial),encode_scenarios(got.layout,partial))
                # Independent source interpreter when default observations apply.
                p2=prepare_multi(m,'step',specs(n));r2=MultiResidentSession(p2,binary)
                independent=[reference(m,*x) for x in items]
                actual,_=r2.run_items(items)
                self.assertEqual([(r['last_state'],r['observations']) for r in actual],independent)
                packet=encode(got.layout,items);h=[x[2] for x in items]
                self.assertEqual(got.run_encoded(packet,h),(rows,size))
                impossible=bytearray(packet);impossible[67]=impossible[66]^1
                with self.assertRaises(ValueError):got.run_encoded(bytes(impossible),h)
                for damaged in (b'X'+packet[1:],packet[:-1],packet+b'X',packet[:56]+bytes([255])+packet[57:]):
                    with self.assertRaises(ValueError):got.run_encoded(damaged,h)
    def test_budget_rejects_large_joint_but_existing_path_remains(self):
        m=CompilationPipeline().compile_text(clocks_source(17,19,identity=False)).model
        p=prepare_multi(m,'step',specs(3))
        from glyph.verified_multi_native import layout
        from glyph.verified_region import Unsupported
        with self.assertRaises(Unsupported):plan(layout(p))
    def test_cycle_jump_with_long_spans_and_unresolved_parities(self):
        rng=random.Random(14401)
        with tempfile.TemporaryDirectory() as d:
            binary=build(Path(d)/'runtime.so')
            for n in (3,7,13,63):
                m=CompilationPipeline().compile_text(source(n)).model
                p=prepare_multi(m,'step',specs(n));items=[]
                for i in range(10):
                    st={'a':{'phase':rng.choice(('Even','Odd')),'gate':bool(rng.getrandbits(1))},'b':{'phase':rng.choice(('First','Second','Third')),'gate':bool(rng.getrandbits(1))},'data':{f'a{j}':bool(rng.getrandbits(1)) for j in range(n)}}
                    def inp():return {'control':{k:bool(rng.getrandbits(1)) for k in ('reset','hold')},'ext':{k:bool(rng.getrandbits(1)) for k in ('inject','mix')}}
                    u=inp()
                    ticks=16384+i*131;ev=[(0,inp()),(1023,inp()),(4097,inp()),(8192,inp())]
                    items.append((st,u,ticks,ev))
                # Compare every count, absolute first tick, parity and bit.
                with MultiNativeSession(p) as native:want,_=native.run_items(items)
                fast=MultiResidentSession(p,binary);slow=MultiResidentSession(p,binary,jump=False)
                self.assertEqual(fast.run_items(items),slow.run_items(items))
                self.assertEqual(fast.run_items(items)[0],want)
    def test_logical_batch_exceeds_tick_budget_with_exact_counts(self):
        from glyph.verified_multi_control import MultiAutoSession,observe_multi
        from glyph.verified_region import Unsupported
        n=7;m=CompilationPipeline().compile_text(source(n)).model;p=prepare_multi(m,'step',specs(n))
        rng=random.Random(14403);items=[]
        for j in range(5):
            s={'a':{'phase':rng.choice(('Even','Odd')),'gate':bool(rng.getrandbits(1))},'b':{'phase':rng.choice(('First','Second','Third')),'gate':bool(rng.getrandbits(1))},'data':{f'a{i}':bool(rng.getrandbits(1)) for i in range(n)}}
            u={'control':{'reset':False,'hold':False},'ext':{'inject':bool(j%2),'mix':False}}
            items.append((s,u,100_000_000,[(1123,{'control':{'reset':False,'hold':bool(j%2)},'ext':{'inject':True,'mix':False}})]))
        want=[observe_multi(p,*x) for x in items]
        with tempfile.TemporaryDirectory() as d:
            lib=build(Path(d)/'runtime.so');r=MultiResidentSession(p,lib)
            rows,_=r.run_items(items);self.assertEqual([(x['last_state'],x['observations']) for x in rows],[(x['last_state'],x['observations']) for x in want])
            sc=[{'name':str(j),'ticks':t,'initial_state':s,'initial_input':u,'events':[{'tick':x,'set':{'control':{'hold':v['control']['hold']},'ext':{'inject':True}}} for x,v in ev],'assertions':{k:[] for k in s}} for j,(s,u,t,ev) in enumerate(items)]
            cfg={'format':'glyph.verified-multi-control.scenarios.v1','components':specs(n),'scenarios':sc}
            with MultiAutoSession(p,executor='auto',resident_binary=lib) as ss:
                g=ss.run(cfg);self.assertEqual(g['selected_executor'],'resident-cycle')
                self.assertEqual(g['resident_work']['logical_ticks'],500_000_000)
                self.assertLess(g['resident_work']['concrete_ticks'],10000)
                self.assertEqual([(x['last_state'],x['observations']) for x in g['scenarios']],[(x['last_state'],x['observations']) for x in want])
            with self.assertRaises(ValueError):MultiResidentSession(p,lib,jump=False).run_items(items)
            limited=MultiResidentSession(p,lib,work_budget=10)
            with self.assertRaisesRegex(Unsupported,'concrete work budget'):limited.run_items(items)
            self.assertIsNone(limited.last_stats)
    def test_multi_child_shared_enum_and_no_external_wires(self):
        from glyph.verified_multi_control import observe_multi,batch_items
        from glyph.verified_multi_native import encode_scenarios
        n=7;src=source(n).replace('data:Data)','data:Data,replica:Data)').replace('x.ext.mix)))','x.ext.mix)),data_step(s.replica,Drive(s.b.gate,s.a.gate,x.control.reset,x.ext.mix)))')
        src=src.replace('*Ctrl(reset:B,hold:B)','+Mode=Run|Hold|Reset\n*Ctrl(reset:B,hold:B,mode:Mode)').replace('x.reset >>','x.reset|x.mode==Reset >>').replace('x.hold >>','x.hold|x.mode==Hold >>')
        sp=specs(n);sp['replica']=copy.deepcopy(sp['data'])
        m=CompilationPipeline().compile_text(src).model;p=prepare_multi(m,'step',sp,diagnostics='lanes')
        st={'a':{'phase':'Even','gate':True},'b':{'phase':'Second','gate':False},'data':{f'a{i}':i==6 for i in range(n)},'replica':{f'a{i}':i==1 for i in range(n)}}
        u={'control':{'reset':False,'hold':False,'mode':'Run'},'ext':{'inject':False,'mix':False}}
        sc={'name':'enum-two-children','ticks':55000,'initial_state':st,'initial_input':u,'events':[{'tick':1250,'set':{'control':{'mode':'Hold'}}},{'tick':9000,'set':{'ext':{'inject':True}}},{'tick':22000,'set':{'control':{'mode':'Reset','reset':True}}},{'tick':31000,'set':{'control':{'mode':'Run','reset':False},'ext':{'mix':True}}}],'assertions':{k:[] for k in st}}
        cfg={'format':'glyph.verified-multi-control.scenarios.v1','components':sp,'scenarios':[sc]}
        items=batch_items(p,cfg);want=observe_multi(p,*items[0])
        with tempfile.TemporaryDirectory() as d:
            lib=build(Path(d)/'runtime.so')
            r=MultiResidentSession(p,lib);rows,_=r.run_scenarios([sc]);self.assertEqual((rows[0]['last_state'],rows[0]['observations']),(want['last_state'],want['observations']))
            self.assertGreater(r.last_stats['skipped_ticks'],10000)
            with MultiNativeSession(p) as base:other,_=base.run_items(items)
            self.assertEqual(rows,other)
            packet=bytearray(encode_scenarios(r.layout,[sc]))
            j=r.layout.ext_fields.index(('control','reset'));offset=40+16+len(r.layout.roots)+8*len(p.data)+len(r.layout.roots)
            packet[offset+j//8]^=1<<(j%8)
            with self.assertRaises(ValueError):r.run_encoded(bytes(packet),[sc['ticks']])
            # Control-only input, no external wire bits at all.
            src2=source(n).replace('*Input(control:Ctrl,ext:Ext)','*Input(control:Ctrl)').replace('x.ext.inject,x.ext.mix','false,true')
            p2=prepare_multi(CompilationPipeline().compile_text(src2).model,'step',specs(n))
            s2={k:v for k,v in st.items() if k!='replica'};u2={'control':{'reset':False,'hold':False}}
            item=(s2,u2,100000,[(1203,{'control':{'reset':True,'hold':False}}),(40000,u2)])
            h=MultiResidentSession(p2,lib);self.assertEqual(h.layout.ext_bytes,0)
            want2=observe_multi(p2,*item);got,_=h.run_items([item]);self.assertEqual((got[0]['last_state'],got[0]['observations']),(want2['last_state'],want2['observations']))
