import random,unittest
from glyph.verified_joint_affine import substitute_anf,evaluate_anf,Unsupported
class JointSubstitutionTests(unittest.TestCase):
    def test_alias_cancellation_and_boolean_idempotence(self):
        self.assertEqual(substitute_anf([(1,2,3)],(0,0),1),(frozenset({1}),))
        self.assertEqual(substitute_anf([(1,2)],(0,0),1),(frozenset(),))
        self.assertEqual(substitute_anf([(0,3)],(0,0),1),(frozenset({0,1}),))
        with self.assertRaises(Unsupported):substitute_anf([(1,1)],(0,),1)
    def test_exhaustive_random_wire_aliases(self):
        rng=random.Random(1411)
        for _ in range(100):
            n=rng.randrange(1,8);w=rng.randrange(1,7);mapping=tuple(rng.randrange(w) for _ in range(n))
            rows=tuple(tuple(sorted(rng.sample(range(1<<n),rng.randrange(min(1<<n,16)+1)))) for _ in range(4))
            rewritten=substitute_anf(rows,mapping,w)
            for x in range(1<<w):
                local=sum(((x>>k)&1)<<j for j,k in enumerate(mapping))
                self.assertEqual(evaluate_anf(rows,local),evaluate_anf(rewritten,x))

import copy,json,shutil,subprocess,sys,tempfile
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.pure_runtime import PureGlyphProgram
from glyph.verified_joint_affine import prepare_joint,verify_joint,observe_joint,run_joint
from glyph.verified_dependency_graph import prepare_graph
def feedback_source(n):
    names=','.join(f'a{i}:B' for i in range(n))
    nxt=','.join([f's.a{i}' for i in range(1,n)]+[f'(((s.a0!=s.a{n//2})!=x.cross)!=x.inject)'])
    return f'''*State({names})
*Drive(reset:B,enable:B,cross:B,inject:B)
*Ext(reset:B,enable:B,inject:B)
>step_lane(s:State,x:Drive):State
  x.reset >> State({','.join('false' for _ in range(n))})
  x.enable >> State({nxt})
  _ >> s
*System(left:State,right:State)
*Input(left:Ext,right:Ext)
>step(s:System,x:Input):System
  _ >> System(step_lane(s.left,Drive(x.left.reset,x.left.enable,s.right.a0,x.left.inject)),step_lane(s.right,Drive(x.right.reset,x.right.enable,s.left.a0,x.right.inject)))
'''
def specs(n):
    return {top:{'backend':'affine','queries':[{'name':'head','fields':['a0'],'value':True},{'name':'parity','fields':['a0',f'a{n-1}'],'value':False}]} for top in ('left','right')}
def reference(m,p,state,inp,n,events):
    ref=PureGlyphProgram(m);s=state;u=inp;changes=dict(events);out={top:{q['name']:{'first_hit':None,'first_miss':None} for q in spec['queries']} for top,spec in specs(len(state['left'])).items()}
    def plain(x):return {k:{j:v for j,v in val.items()} for k,val in x.items()}
    for t in range(n+1):
        for top,sp in specs(len(state['left'])).items():
            for q in sp['queries']:
                v=bool(sum(s[top][k] for k in q['fields'])%2)==q['value'];key='first_hit' if v else 'first_miss'
                if out[top][q['name']][key] is None:out[top][q['name']][key]=t
        if t==n:break
        if t in changes:u=changes[t]
        s=ref.invoke('step',{'s':s,'x':u})
    return {'last_state':plain(s),'observations':{k:{'queries':v} for k,v in out.items()}}
class JointFeedbackTests(unittest.TestCase):
    def test_feedback_random_whole_source(self):
        n=5;m=CompilationPipeline().compile_text(feedback_source(n)).model;p=prepare_joint(m,'step',specs(n));rng=random.Random(992)
        self.assertIn(('left','right'),p.graph.sccs)
        self.assertEqual(prepare_graph(m,'step',specs(n)).backend,'joint-affine')
        def iv():return {k:{j:bool(rng.getrandbits(1)) for j in ('reset','enable','inject')} for k in ('left','right')}
        for _ in range(80):
            s={k:{f'a{i}':bool(rng.getrandbits(1)) for i in range(n)} for k in ('left','right')};u=iv();ticks=rng.randrange(100)
            ev=[(t,iv()) for t in sorted(rng.sample(range(ticks),min(ticks,6)))]
            self.assertEqual(observe_joint(p,s,u,ticks,ev),reference(m,p,s,u,ticks,ev))
        cert=json.loads(json.dumps(p.certificate()));self.assertEqual(verify_joint(m,cert).certificate(),p.certificate())
        bad=copy.deepcopy(cert);bad['locals'][0]['global_indices'][0]+=1
        with self.assertRaises(Unsupported):verify_joint(m,bad)
        bad=copy.deepcopy(cert);bad['joint']['anf_rows'][0]=[]
        with self.assertRaises(Unsupported):verify_joint(m,bad)
    def test_nonlinear_feedback_rejection_and_alias_cancel(self):
        src='''*S(a:B)
*I(v:B,w:B)
*Ext(v:B)
>f(s:S,x:I):S
  _ >> S((s.a&x.v)!=(s.a&x.w))
>g(s:S,x:I):S
  _ >> S(x.v!=x.w)
*Top(left:S,right:S)
*Input(e:Ext)
>step(s:Top,x:Input):Top
  _ >> Top(f(s.left,I(s.right.a,s.right.a)),g(s.right,I(s.left.a,x.e.v)))
'''
        sp={k:{'backend':'affine','queries':[]} for k in ('left','right')}
        p=prepare_joint(CompilationPipeline().compile_text(src).model,'step',sp)
        self.assertEqual(p.affine.anf_rows[0],())
        bad=src.replace('I(s.right.a,s.right.a)','I(s.right.a,x.e.v)')
        with self.assertRaises(Unsupported):prepare_joint(CompilationPipeline().compile_text(bad).model,'step',sp)
        bad=src.replace('I(s.right.a,s.right.a)','I(s.right.a,!s.right.a)')
        with self.assertRaises(Unsupported):prepare_joint(CompilationPipeline().compile_text(bad).model,'step',sp)
    def test_62bit_feedback_long_and_native(self):
        n=31;m=CompilationPipeline().compile_text(feedback_source(n)).model;p=prepare_joint(m,'step',specs(n))
        self.assertEqual(len(p.affine.state.fields),62);self.assertIn(('left','right'),p.graph.sccs)
        s={k:{f'a{i}':i==0 for i in range(n)} for k in ('left','right')};u={k:{'reset':False,'enable':True,'inject':False} for k in ('left','right')}
        got=observe_joint(p,s,u,100_000_000,[])
        prev=observe_joint(p,s,u,99_999_999,[])
        self.assertEqual(got['last_state'],observe_joint(p,prev['last_state'],u,1,[],engine='tick')['last_state'])
        cfg={'format':'glyph.verified-joint-affine.scenarios.v1','components':specs(n),'scenarios':[
            {'name':'wide','ticks':100_000_000,'initial_state':s,'initial_input':u,'events':[{'tick':3000,'set':{'left':{'inject':True}}}],
             'assertions':{'left':[{'name':'hit','kind':'query_eventually','query':'head'}],'right':[{'name':'hit','kind':'query_eventually','query':'head'}]}}]}
        a=run_joint(p,cfg);self.assertTrue(a['all_pass'])
        from glyph.verified_joint_affine import JointSession
        with JointSession(p) as session:
            for _ in range(2):self.assertEqual(session.run(cfg)['scenarios'],a['scenarios'])
            changed=copy.deepcopy(cfg);changed['components']['left']['queries']=[]
            with self.assertRaises(ValueError):session.run(changed)
        with self.assertRaises(ValueError):session.run(cfg)
        if shutil.which('g++'):
            with JointSession(p,executor='native') as native:
                b=native.run(cfg);self.assertEqual(a['scenarios'],b['scenarios'])
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);src=r/'s.glyph';src.write_text(feedback_source(n));sc=r/'sc.json';sc.write_text(json.dumps(cfg));out=r/'out.json'
            subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(sc),'--function','step','--output',str(out)],check=True,capture_output=True)
            self.assertEqual(json.loads(out.read_text())['scenarios'],a['scenarios'])
            q=r/'q';q.write_text(json.dumps(cfg['components']));cert=r/'cert';cmd=[sys.executable,'-m','glyph.verified_build_cli',str(src),'--backend','joint-affine']
            subprocess.run([*cmd,'--function','step','--queries',str(q),'--certificate',str(cert)],check=True,capture_output=True)
            subprocess.run([*cmd,'--verify',str(cert)],check=True,capture_output=True)

from glyph.verified_joint_affine import prepare_partitioned,verify_partitioned,run_partitioned,weak_components
def partition_source(n):
    src=feedback_source(n).split('*System(')[0]
    return src+'''*System(a:State,b:State,c:State,d:State)
*Input(left:Ext,right:Ext)
>step(s:System,x:Input):System
  _ >> System(step_lane(s.a,Drive(x.left.reset,x.left.enable,s.b.a0,x.left.inject)),step_lane(s.b,Drive(x.right.reset,x.right.enable,s.a.a0,x.right.inject)),step_lane(s.c,Drive(x.left.reset,x.left.enable,s.d.a0,x.left.inject)),step_lane(s.d,Drive(x.right.reset,x.right.enable,s.c.a0,x.right.inject)))
'''
def partition_specs(n):
    return {k:copy.deepcopy(specs(n)['left']) for k in ('a','b','c','d')}
class PartitionedJointTests(unittest.TestCase):
    def test_wide_closed_feedback_blocks(self):
        n=31;src=partition_source(n);m=CompilationPipeline().compile_text(src).model;sp=partition_specs(n)
        with self.assertRaises(Unsupported):prepare_joint(m,'step',sp)
        p=prepare_partitioned(m,'step',sp);self.assertEqual([len(b.affine.state.fields) for b in p.blocks],[62,62])
        self.assertEqual(prepare_graph(m,'step',sp).backend,'joint-partitioned')
        cert=json.loads(json.dumps(p.certificate()));self.assertEqual(verify_partitioned(m,cert).certificate(),p.certificate())
        bad=copy.deepcopy(cert);bad['blocks'].reverse()
        with self.assertRaises(Unsupported):verify_partitioned(m,bad)
        s={k:{f'a{i}':i==j for i in range(n)} for j,k in enumerate('abcd')}
        u={k:{'reset':False,'enable':True,'inject':False} for k in ('left','right')}
        cfg={'format':'glyph.verified-joint-partitioned.scenarios.v1','components':sp,'scenarios':[{'name':'wide','ticks':100_000_000,'initial_state':s,'initial_input':u,
             'events':[{'tick':1003,'set':{'right':{'inject':True}}}],'assertions':{k:[] for k in s}}]}
        a=run_partitioned(p,cfg);self.assertTrue(a['all_pass']);self.assertEqual(len(a['blocks']),2)
        if shutil.which('g++'):
            b=run_partitioned(p,cfg,executor='native');self.assertEqual(a['scenarios'],b['scenarios']);self.assertEqual(b['native_process_count'],1)
        bad=copy.deepcopy(cfg);bad['scenarios'][0]['events'].append({'tick':1003,'set':{'left':{'inject':True}}})
        with self.assertRaises(ValueError):run_partitioned(p,bad)
    def test_independent_original_source_and_zero_external_group(self):
        src='''*S(a:B)
*I(v:B)
>f(s:S,x:I):S
  _ >> S(s.a!=x.v)
*Top(a:S,b:S,c:S,d:S)
*Input(ex:I)
>step(s:Top,x:Input):Top
  _ >> Top(f(s.a,I(s.b.a)),f(s.b,I(s.a.a)),f(s.c,I(s.d.a)),f(s.d,I(x.ex.v)))
'''
        sp={k:{'backend':'affine','queries':[{'name':'one','fields':['a'],'value':True}]} for k in 'abcd'}
        m=CompilationPipeline().compile_text(src).model;p=prepare_partitioned(m,'step',sp)
        self.assertEqual([len(b.affine.input.fields) for b in p.blocks],[0,1])
        rng=random.Random(719);ref=PureGlyphProgram(m)
        for j in range(25):
            state={k:{'a':bool(rng.getrandbits(1))} for k in 'abcd'};u={'ex':{'v':bool(rng.getrandbits(1))}};ticks=rng.randrange(80)
            cfg={'format':'glyph.verified-joint-partitioned.scenarios.v1','components':sp,'scenarios':[{'name':'test','ticks':ticks,'initial_state':state,'initial_input':u,'events':[],'assertions':{k:[] for k in 'abcd'}}]}
            a=run_partitioned(p,cfg)['scenarios'][0];s=state;obs={k:{'first_hit':None,'first_miss':None} for k in 'abcd'}
            for t in range(ticks+1):
                for k in 'abcd':
                    key='first_hit' if s[k]['a'] else 'first_miss'
                    if obs[k][key] is None:obs[k][key]=t
                if t<ticks:s=ref.invoke('step',{'s':s,'x':u})
            self.assertEqual(a['last_state'],{k:{'a':s[k]['a']} for k in 'abcd'})
            self.assertEqual(a['observations'],{k:{'queries':{'one':obs[k]}} for k in 'abcd'})
        if shutil.which('g++'):
            a=run_partitioned(p,cfg);b=run_partitioned(p,cfg,executor='native');self.assertEqual(a['scenarios'],b['scenarios'])

from glyph.verified_joint_affine import prepare_semantic,verify_semantic
def cancelled_source(n):
    names=','.join(f'a{i}:B' for i in range(n));nxt=','.join([f's.a{i}' for i in range(1,n)]+['(((s.a0!=x.v)!=x.w)!=x.inject)'])
    return f'''*S({names})
*I(v:B,w:B,inject:B)
*Ext(inject:B)
>lane(s:S,x:I):S
  _ >> S({nxt})
*Top(left:S,right:S)
*Input(left:Ext,right:Ext)
>step(s:Top,x:Input):Top
  _ >> Top(lane(s.left,I(s.right.a0,s.right.a0,x.left.inject)),lane(s.right,I(s.left.a0,s.left.a0,x.right.inject)))
'''
class SemanticPartitionTests(unittest.TestCase):
    def test_cancelled_cycle_beyond_width(self):
        n=32;src=cancelled_source(n);m=CompilationPipeline().compile_text(src).model;sp=specs(n)
        with self.assertRaises(Unsupported):prepare_joint(m,'step',sp)
        p=prepare_semantic(m,'step',sp);self.assertEqual(sorted(len(b.affine.state.fields) for b in p.blocks),[32,32]);self.assertIn(('left','right'),p.graph.sccs)
        self.assertEqual(prepare_graph(m,'step',sp).backend,'semantic-affine')
        cf=json.loads(json.dumps(p.certificate()));self.assertEqual(verify_semantic(m,cf).certificate(),p.certificate())
        bad=copy.deepcopy(cf);bad['state_edges']=[]
        with self.assertRaises(Unsupported):verify_semantic(m,bad)
        s={k:{f'a{i}':i==0 for i in range(n)} for k in ('left','right')};u={k:{'inject':False} for k in s}
        cfg={'format':'glyph.verified-semantic-affine.scenarios.v1','components':sp,'scenarios':[{'name':'wide','ticks':100_000_000,'initial_state':s,'initial_input':u,'events':[],'assertions':{k:[] for k in s}}]}
        got=run_partitioned(p,cfg)['scenarios'][0];self.assertEqual(got['last_state'],s)
        cfg['scenarios'][0]['ticks']=71
        ref=PureGlyphProgram(m);state=s
        for _ in range(71):state=ref.invoke('step',{'s':state,'x':u})
        got=run_partitioned(p,cfg)['scenarios'][0];self.assertEqual(got['last_state'],{k:dict(state[k].items()) for k in s})
        # Removing alias cancellation reconnects 64 state bits and must
        # NOT be silently partitioned beyond the backend width.
        badsrc=src.replace('I(s.right.a0,s.right.a0,x.left.inject)','I(s.right.a0,s.right.a1,x.left.inject)').replace('I(s.left.a0,s.left.a0,x.right.inject)','I(s.left.a0,s.left.a1,x.right.inject)')
        with self.assertRaises(Unsupported):prepare_semantic(CompilationPipeline().compile_text(badsrc).model,'step',sp)
    def test_leaf_granularity_query_join_and_assertion_order(self):
        src='''*S(a:B,b:B,c:B)
*I(v:B,w:B)
*Ext(v:B)
>lane(s:S,x:I):S
  _ >> S(s.a!=x.v,s.b!=x.w,!s.c)
*Top(left:S,right:S)
*Input(ex:Ext)
>step(s:Top,x:Input):Top
  _ >> Top(lane(s.left,I(s.right.a,x.ex.v)),lane(s.right,I(s.left.a,x.ex.v)))
'''
        sp={top:{'backend':'affine','queries':[{'name':'pair','fields':['a','b'],'value':True},{'name':'c','fields':['c'],'value':True}]} for top in ('left','right')}
        m=CompilationPipeline().compile_text(src).model;p=prepare_semantic(m,'step',sp)
        self.assertEqual(sorted(len(b.affine.state.fields) for b in p.blocks),[1,1,4])
        s={k:{'a':False,'b':True,'c':False} for k in ('left','right')};u={'ex':{'v':True}}
        cfg={'format':'glyph.verified-semantic-affine.scenarios.v1','components':sp,'scenarios':[{'name':'leaf','ticks':9,'initial_state':s,'initial_input':u,'events':[],'assertions':{k:[{'name':'check c','kind':'final','field':'c','value':True},{'name':'pair seen','kind':'query_eventually','query':'pair'},{'name':'check parity','kind':'query_eventually','query':'c'}] for k in s}}]}
        got=run_partitioned(p,cfg);self.assertTrue(got['all_pass']);row=got['scenarios'][0]
        ordinary=prepare_joint(m,'step',sp);r=observe_joint(ordinary,s,u,9,[])
        self.assertEqual((row['last_state'],row['observations']),(r['last_state'],r['observations']))
        for top in s:self.assertEqual([x['name'] for x in row['assertions'][top]],['check c','pair seen','check parity'])
        bad=copy.deepcopy(cfg);bad['scenarios'][0]['assertions']['left'][1]['name']='check c'
        with self.assertRaises(ValueError):run_partitioned(p,bad)

    def test_wide_single_child_partition_and_cross_query_budget(self):
        names=[f'b{i}_{j}' for i in range(3) for j in range(32)]
        expr=[]
        for i in range(3):
            expr.extend([f's.b{i}_{j}' for j in range(1,32)]+[f'(s.b{i}_0!=x.i{i})'])
        src=f'''*S({','.join(k+':B' for k in names)})
*I(i0:B,i1:B,i2:B)
>lane(s:S,x:I):S
  _ >> S({','.join(expr)})
*Top(block:S)
*Input(ex:I)
>step(s:Top,x:Input):Top
  _ >> Top(lane(s.block,x.ex))
'''
        sp={'block':{'backend':'affine','queries':[{'name':f'p{i}','fields':[f'b{i}_0',f'b{i}_31'],'value':True} for i in range(3)]}}
        m=CompilationPipeline().compile_text(src).model;p=prepare_semantic(m,'step',sp)
        self.assertEqual(sorted(len(b.affine.state.fields) for b in p.blocks),[32,32,32])
        self.assertEqual(prepare_graph(m,'step',sp).backend,'semantic-affine')
        s={'block':{k:k.endswith('_0') for k in names}};u={'ex':{'i0':False,'i1':False,'i2':False}}
        cfg={'format':'glyph.verified-semantic-affine.scenarios.v1','components':sp,'scenarios':[{'name':'wide-child','ticks':100_000_000,'initial_state':s,'initial_input':u,'events':[],'assertions':{'block':[]}}]}
        got=run_partitioned(p,cfg)['scenarios'][0];self.assertEqual(got['last_state'],s)
        bad=copy.deepcopy(sp);bad['block']['queries'].append({'name':'cross','fields':['b0_0','b1_0'],'value':True})
        cross=prepare_semantic(m,'step',bad);self.assertEqual(len(cross.cross_queries),1)
        cfg['components']=bad;cfg['scenarios'][0]['assertions']['block']=[{'name':'cross absent','kind':'query_never','query':'cross'}]
        got=run_partitioned(cross,cfg);self.assertTrue(got['all_pass'])
        self.assertEqual(got['scenarios'][0]['observations']['block']['queries']['cross'],{'first_hit':None,'first_miss':0})
        self.assertGreater(got['scenarios'][0]['cross_diagnostic']['verified_absence_rows'],0)
        cfg['scenarios'][0]['ticks']=75;cfg['scenarios'][0]['events']=[{'tick':17,'set':{'ex':{'i1':True}}}]
        cfg['scenarios'][0]['assertions']['block']=[{'name':'cross now seen','kind':'query_eventually','query':'cross'}]
        got=run_partitioned(cross,cfg);self.assertTrue(got['all_pass'])
        state=s;inp=u;ref=PureGlyphProgram(m);hits={'first_hit':None,'first_miss':None}
        for t in range(76):
            key='first_hit' if state['block']['b0_0']!=state['block']['b1_0'] else 'first_miss'
            if hits[key] is None:hits[key]=t
            if t==75:break
            if t==17:inp={'ex':{'i0':False,'i1':True,'i2':False}}
            state=ref.invoke('step',{'s':state,'x':inp})
        self.assertEqual(got['scenarios'][0]['observations']['block']['queries']['cross'],hits)
    def test_semantic_cli_graph_certificate(self):
        root=Path(__file__).resolve().parents[1];src=root/'examples/verified_semantic_cancelled_graph.glyph';sc=root/'examples/verified_semantic_cancelled_graph_scenarios.json'
        cfg=json.loads(sc.read_text());p=prepare_semantic(CompilationPipeline().compile_text(src.read_text()).model,'step',cfg['components'])
        expected=run_partitioned(p,cfg)
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);out=r/'out';subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(sc),'--function','step','--output',str(out)],check=True,capture_output=True)
            self.assertEqual(json.loads(out.read_text())['scenarios'],expected['scenarios'])
            cfg['format']='glyph.verified-graph.scenarios.v1';g=r/'g';g.write_text(json.dumps(cfg));go=r/'go'
            subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(g),'--function','step','--output',str(go)],check=True,capture_output=True)
            actual=json.loads(go.read_text());self.assertEqual(actual['selected_backend'],'semantic-affine');self.assertEqual(actual['scenarios'],expected['scenarios'])
            q=r/'q';q.write_text(json.dumps(cfg['components']));cert=r/'cert';cmd=[sys.executable,'-m','glyph.verified_build_cli',str(src),'--backend','semantic-affine']
            subprocess.run([*cmd,'--function','step','--queries',str(q),'--certificate',str(cert)],check=True,capture_output=True)
            subprocess.run([*cmd,'--verify',str(cert)],check=True,capture_output=True)
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_semantic_multi_native_session_and_corrupt_envelope(self):
        from glyph.verified_joint_affine import PartitionedSession
        from glyph.verified_affine_multi import encode_multi
        root=Path(__file__).resolve().parents[1];src=root/'examples/verified_semantic_cancelled_graph.glyph';sc=root/'examples/verified_semantic_cancelled_graph_scenarios.json'
        cfg=json.loads(sc.read_text());p=prepare_semantic(CompilationPipeline().compile_text(src.read_text()).model,'step',cfg['components'])
        expected=run_partitioned(p,cfg)
        with PartitionedSession(p,executor='native') as session:
            for i in range(2):
                r=session.run(cfg);self.assertEqual(r['scenarios'],expected['scenarios']);self.assertEqual(r['native_process_count'],1);self.assertTrue(r['multi_native'])
            plans=session.native.plans
            from glyph.verified_affine_native import encode
            blocks=[]
            for b in p.blocks:
                st={k:False for k,_ in b.affine.state.fields};inp={k:False for k,_ in b.affine.input.fields}
                blocks.append([('one',{'ticks':0},encode(b.affine,st,inp,0,[]))])
            payload=encode_multi(plans,blocks);bad=session.native.root/'bad';out=session.native.root/'out'
            for data in (payload+b'x',payload[:-1],payload[:8]+bytes([payload[8]^1])+payload[9:]):
                bad.write_bytes(data);proc=subprocess.run([str(session.native.exe),str(bad),str(out),'jump'],capture_output=True)
                self.assertNotEqual(proc.returncode,0);self.assertFalse(out.exists())
        with self.assertRaises(ValueError):session.run(cfg)
