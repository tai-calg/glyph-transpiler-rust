import copy,json,random,shutil,subprocess,sys,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.pure_runtime import PureGlyphProgram,VariantValue,ProductValue
from glyph.verified_hybrid import prepare_hybrid,verify_hybrid,Unsupported
from glyph.verified_hybrid_native import run_hybrid,HybridSession
ROOT=Path(__file__).resolve().parents[1]
SOURCE=(ROOT/'examples/verified_hybrid_system.glyph').read_text()
CONFIG=json.loads((ROOT/'examples/verified_hybrid_scenarios.json').read_text())
def model(src=SOURCE):return CompilationPipeline().compile_text(src).model
def whole_reference(m,s):
    """Independent full source AST trajectory, including observations at tick 0."""
    ref=PureGlyphProgram(m);ss=copy.deepcopy(s['initial_state']);u=copy.deepcopy(s['initial_input'])
    ss['region']['mode']=VariantValue('Mode',ss['region']['mode'])
    ss['finite']['phase']=VariantValue('Phase',ss['finite']['phase'])
    change={ev['tick']:ev['set'] for ev in s['events']};hist=[]
    def plain(v):
        if isinstance(v,ProductValue) or isinstance(v,dict):return {k:plain(x) for k,x in v.items()}
        return v.variant if isinstance(v,VariantValue) else v
    for tick in range(s['ticks']+1):
        hist.append(plain(ss))
        if tick==s['ticks']:break
        for name,patch in change.get(tick,{}).items():u[name].update(patch)
        ss=ref.invoke('step',{'s':ss,'x':u})
    def hits(f):
        ii=[i for i,x in enumerate(hist) if f(x)]
        return {'count':len(ii),'first_tick':ii[0] if ii else None}
    rg=[hits(lambda x,m=m:x['region']['mode']==m) for m in ('Idle','Work','Pause','Done')]
    fin=[[hits(lambda x,k=k,v=v:x['finite'][k]==v) for v in vals] for k,vals in [('phase',('Off','On','Hold')),('latched',(False,True))]]
    af={}
    for q in CONFIG['components']['affine']['queries']:
        def yes(x):return bool(sum(x['affine'][k] for k in q['fields'])%2)==q['value']
        af[q['name']]={'first_hit':hits(yes)['first_tick'],'first_miss':hits(lambda x:not yes(x))['first_tick']}
    return hist[-1],{
        'region':{'counts':dict(zip(('Idle','Work','Pause','Done'),(x['count'] for x in rg))),
                  'first_tick':dict(zip(('Idle','Work','Pause','Done'),(x['first_tick'] for x in rg))),
                  'queries':{'work_total':hits(lambda x:x['region']['mode']=='Work' and x['region']['total']>=100)}},
        'finite':{'counts':[[x['count'] for x in row] for row in fin],
                  'first_tick':[[x['first_tick'] for x in row] for row in fin],
                  'queries':{'held_latched':hits(lambda x:x['finite']['phase']=='Hold' and x['finite']['latched'])}},
        'affine':{'queries':af}}
class HybridTests(unittest.TestCase):
    def test_certificate_and_rejections(self):
        m=model();p=prepare_hybrid(m,'step',CONFIG['components']);cert=json.loads(json.dumps(p.certificate()))
        self.assertEqual(verify_hybrid(m,cert).certificate(),p.certificate())
        for mutate in (lambda c:c['components'][0].__setitem__('input_field','affine'),
                       lambda c:c['components'][1]['certificate']['columns'][0].__setitem__(0,0),
                       lambda c:c['components'].reverse()):
            bad=copy.deepcopy(cert);mutate(bad)
            with self.assertRaises(Unsupported):verify_hybrid(m,bad)
        with self.assertRaises(Unsupported):verify_hybrid(model(SOURCE+'\n# different source\n'),'bad') # malformed
        with self.assertRaises(Unsupported):verify_hybrid(model(SOURCE+'\n# different source\n'),cert)
        bad=copy.deepcopy(CONFIG['components']);bad.pop('finite')
        with self.assertRaises(Unsupported):prepare_hybrid(m,'step',bad)
        bad=copy.deepcopy(CONFIG['components']);bad['region']['backend']='finite'
        with self.assertRaises(Unsupported):prepare_hybrid(m,'step',bad)
    def test_shared_input_and_cross_state_rejected(self):
        src='''*A(flag:B)
*X(go:B)
*S(a:A,b:A)
*I(shared:X)
>child(s:A,x:X):A
  _ >> A(s.flag!=x.go)
>step(s:S,x:I):S
  _ >> S(child(s.a,x.shared),child(s.b,x.shared))
'''
        specs={k:{'backend':'affine','queries':[]} for k in ('a','b')}
        self.assertEqual([c.input_field for c in prepare_hybrid(model(src),'step',specs).components],['shared','shared'])
        for bad in (src.replace('child(s.b,x.shared)','child(s.a,x.shared)'),
                    src.replace('  _ >> S(child','  x.shared.go >> S(child')+'  _ >> s\n'):
            with self.assertRaises(Unsupported):prepare_hybrid(model(bad),'step',specs)
    def test_reference_session_does_not_compile(self):
        with patch('glyph.verified_hybrid_native.compile_native',side_effect=AssertionError('must not compile')):
            with HybridSession(SOURCE,'step',CONFIG['components'],executor='reference') as session:
                self.assertEqual(session.build_ms,0.)
                got=session.run(CONFIG['scenarios'])
                self.assertTrue(got['all_pass'])
                self.assertEqual(got['native_process_count'],0)
                self.assertEqual(got['build_ms'],0.)
                bad=copy.deepcopy(CONFIG['scenarios']);bad[0]['assertions']['region'][0]['kind']='never'
                self.assertFalse(session.run(bad)['all_pass'])
                invalid=copy.deepcopy(bad);invalid[0]['assertions']['region'][0]['kind']='unknown'
                with self.assertRaises(ValueError):session.run(invalid)
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_full_source_trajectory_and_native_cli(self):
        m=model();p=prepare_hybrid(m,'step',CONFIG['components']);rng=random.Random(211);cfg=copy.deepcopy(CONFIG);cfg['scenarios']=[]
        for i,n in enumerate((0,1,2,9,35,64,128,211,321)):
            s=copy.deepcopy(CONFIG['scenarios'][0]);s['name']=str(i);s['ticks']=n
            s['initial_state']['affine']={k:bool(rng.getrandbits(1)) for k in s['initial_state']['affine']}
            s['events']=[{'tick':t,'set':{'region':{'enable':bool(rng.getrandbits(1))},'affine':{'inject':bool(rng.getrandbits(1))},'finite':{'clear':bool(rng.getrandbits(1))}}} for t in sorted(rng.sample(range(n),min(n,3)))]
            s['assertions']={k:[] for k in s['assertions']};cfg['scenarios'].append(s)
        expected=[whole_reference(m,s) for s in cfg['scenarios']]
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);cache=r/'cache';cache.mkdir(mode=0o700)
            for engine in ('auto','tick'):
                work=r/engine;work.mkdir();got=run_hybrid(p,cfg,work,cache,engine=engine)
                self.assertTrue(got['all_pass'])
                self.assertEqual([(s['last_state'],s['observations']) for s in got['scenarios']],expected)
            with HybridSession(SOURCE,'step',CONFIG['components'],executor='reference') as session:
                got=session.run(cfg['scenarios'])
                self.assertEqual([(s['last_state'],s['observations']) for s in got['scenarios']],expected)
            changed=copy.deepcopy(cfg);changed['components']['affine']['queries']=[]
            with self.assertRaises(ValueError):run_hybrid(p,changed,r,cache)
            with HybridSession(SOURCE,'step',CONFIG['components'],cache,jobs=3) as session:
                self.assertEqual(session.source_sha256,p.components[0].plan.sha)
                for engine in ('auto','tick'):
                    got=session.run(cfg['scenarios'],engine=engine)
                    self.assertEqual(got['prepare_ms'],0.)
                    self.assertEqual(got['build_ms'],0.)
                    self.assertTrue(got['reused_prepared_session'])
                    self.assertEqual([(s['last_state'],s['observations']) for s in got['scenarios']],expected)
                mutable=session.certificate();mutable['components'][0]['input_field']='broken'
                self.assertEqual(session.certificate()['components'][0]['input_field'],'region')
            with self.assertRaises(ValueError):session.run(cfg['scenarios'])
            bad=copy.deepcopy(cfg);bad['scenarios'][1]['events'].append({'tick':0,'set':{'region':{'enable':True}}})
            with self.assertRaises(ValueError):run_hybrid(p,bad,r,cache)
            src=ROOT/'examples/verified_hybrid_system.glyph';sc=ROOT/'examples/verified_hybrid_scenarios.json'
            out=r/'result';proc=subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(sc),'--function','step','--output',str(out),'--cache-dir',str(cache)],capture_output=True,text=True)
            self.assertEqual(proc.returncode,0,proc.stderr)
            self.assertTrue(json.loads(out.read_text())['all_pass'])
            ref=r/'reference-result';subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(sc),'--function','step','--output',str(ref),'--hybrid-executor','reference'],check=True,capture_output=True)
            self.assertEqual(json.loads(out.read_text())['scenarios'],json.loads(ref.read_text())['scenarios'])
            queries=r/'queries';queries.write_text(json.dumps(CONFIG['components']));cert=r/'cert'
            cmd=[sys.executable,'-m','glyph.verified_build_cli',str(src),'--backend','hybrid']
            subprocess.run([*cmd,'--function','step','--queries',str(queries),'--certificate',str(cert)],check=True,capture_output=True)
            subprocess.run([*cmd,'--verify',str(cert)],check=True,capture_output=True)
