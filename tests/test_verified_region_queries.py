import json,random,shutil,subprocess,tempfile,unittest,sys
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.pure_runtime import PureGlyphProgram,ProductValue,VariantValue
from glyph.verified_region import prepare,observe,verify,Unsupported
from glyph.verified_region_native import render,encode,decode,encode_batch,decode_batch
from test_verified_region import design
ROOT=Path(__file__).resolve().parents[1]
IV={'reset':False,'start':True,'enable':True}
def term(field,op,value):return dict(field=field,op=op,value=value)
def query(name,mode,*terms):return dict(name=name,mode=mode,terms=list(terms))
def queries(t):
    return [query('warm_work','Work',term('total','>=',t//3),term('phase','!=',0)),
            query('cross',None,term('total','>=',t//2)),
            query('at_threshold',None,term('total','==',t//2)),
            query('pause_low','Pause',term('total','<',t//2),term('phase','<=',2)),
            query('unreachable','Idle',term('total','>',t)),
            query('done','Done')]
def reference(model,p,m,x,iv,ticks,events):
    state=ProductValue('State',(('mode',VariantValue('Mode',m)),('total',x['total']),('phase',x['phase'])))
    interp=PureGlyphProgram(model)
    result={q.name:dict(count=0,first_tick=None) for q in p.queries}
    compare={'<':lambda a,b:a<b,'<=':lambda a,b:a<=b,'>':lambda a,b:a>b,'>=':lambda a,b:a>=b,'==':lambda a,b:a==b,'!=':lambda a,b:a!=b,'=':lambda a,b:a==b}
    specs=[q.spec(p) for q in p.queries];ev=dict(events)
    for t in range(ticks+1):
        if t:iv=ev.get(t-1,iv);state=interp.invoke('step',{'s':state,'x':ProductValue('Input',tuple(iv.items()))})
        for q in specs:
            if (q['mode'] is None or state['mode'].variant==q['mode']) and all(compare[z['op']](state[z['field']],z['value']) for z in q['terms']):
                r=result[q['name']];r['count']+=1
                if r['first_tick'] is None:r['first_tick']=t
    return result
class Queries(unittest.TestCase):
    def test_independent_source_and_tamper(self):
        model=CompilationPipeline().compile_text(design(223,5,3,'u8')).model;p=prepare(model,'step',queries(223))
        cert=json.loads(json.dumps(p.certificate()));self.assertEqual(verify(model,cert),p)
        cert['queries'][0]['terms'][0]['value']+=1
        with self.assertRaises(Unsupported):verify(model,cert)
        rng=random.Random(821)
        def iv():return {k:bool(rng.getrandbits(1)) for k in IV}
        for i in range(100):
            m=rng.choice(p.modes);x={'total':rng.randrange(256),'phase':rng.randrange(256)};v=iv();n=rng.randrange(500)
            if i%5==0:m='Idle';x={'total':0,'phase':0};v=IV;n=500;events=[]
            else:events=[(t,iv()) for t in sorted(rng.sample(range(n),rng.randrange(min(n,10)+1)))]
            expected=reference(model,p,m,x,v,n,events)
            for eng in ('tick','region','cycle','drift'):
                self.assertEqual(observe(p,m,x,v,n,events,engine=eng)['queries'],expected)
    def test_large_analytic_observations(self):
        model=CompilationPipeline().compile_text(design(50_000_000)).model
        qs=[query('at_25m',None,term('total','==',25_000_000)),
            query('post_boundary','Pause',term('total','>=',25_000_000),term('phase','==',0)),
            query('last_total',None,term('total','==',50_000_000))]
        p=prepare(model,'step',qs);o=observe(p,'Idle',{'total':0,'phase':0},IV,100_000_000,[],diagnostic=True)
        # The first Work block starts at t=1 and contains five increments;
        # every complete subsequent block lasts ten ticks.
        self.assertEqual(o['queries']['at_25m'],{'count':6,'first_tick':49_999_996})
        self.assertEqual(o['queries']['post_boundary'],{'count':5_000_000,'first_tick':49_999_997})
        self.assertEqual(o['queries']['last_total'],{'count':5,'first_tick':99_999_996})
        self.assertGreater(o['diagnostic']['drift_skipped_ticks'],99_000_000)
    def test_signed_stride_and_u64_endpoint(self):
        src='''+Mode=A|B
*State(mode:Mode,total:u64,phase:u8)
*Input(reset:B,start:B,enable:B)
>step(s:State,x:Input):State
  s.total>=3&s.mode==A >> State(A,s.total-3,s.phase)
  s.total<3&s.mode==A >> State(B,s.total,0)
  _ >> s
'''
        model=CompilationPipeline().compile_text(src).model
        qs=[query('max',None,term('total','==',2**64-1)),query('threshold',None,term('total','<=',2**64-1-300)),
            query('one',None,term('total','==',2**64-1-301)),query('terminal','B')]
        p=prepare(model,'step',qs)
        args=(p,'A',{'total':2**64-1,'phase':7},IV,1000,[])
        self.assertEqual(observe(*args),observe(*args,engine='tick'))
        self.assertEqual(observe(*args)['queries']['max'],{'count':1,'first_tick':0})
        self.assertEqual(observe(*args)['queries']['threshold'],{'count':901,'first_tick':100})
        self.assertEqual(observe(*args)['queries']['one'],{'count':0,'first_tick':None})
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_native_independent_and_boundary(self):
        model=CompilationPipeline().compile_text(design(223,5,3,'u8')).model;p=prepare(model,'step',queries(223))
        rng=random.Random(10221)
        def iv():return {k:bool(rng.getrandbits(1)) for k in IV}
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);src=r/'sim.cpp';exe=r/'sim';src.write_text(render(p))
            subprocess.run(['g++','-std=c++20','-O3','-DGLYPH_RUNTIME_CHECKS','-fsanitize=undefined','-fno-sanitize-recover=all',str(src),'-o',str(exe)],check=True,capture_output=True)
            items=[];expected=[];ns=[]
            for i in range(60):
                m=rng.choice(p.modes);x={'total':rng.randrange(256),'phase':rng.randrange(256)};v=iv();n=rng.randrange(500)
                if i%3==0:m='Idle';x={'total':0,'phase':0};v=IV;n=500;events=[]
                else:events=[(t,iv()) for t in sorted(rng.sample(range(n),rng.randrange(min(n,10)+1)))]
                items.append(encode(p,m,x,v,n,events));expected.append(reference(model,p,m,x,v,n,events));ns.append(n)
            inp=r/'in';inp.write_bytes(encode_batch(p,items))
            for mode in ('tick','region','cycle','drift','auto'):
                out=r/mode;subprocess.run([str(exe),str(inp),str(out),'batch-'+mode],check=True,capture_output=True)
                self.assertEqual([o['queries'] for o in decode_batch(p,out.read_bytes(),ns)],expected)
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_cli_query(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);conf=r/'c.json';out=r/'o.json'
            sc=json.loads((ROOT/'examples/verified_drift_scenarios.json').read_text())
            sc['queries']=[query('cross',None,term('total','>=',25_000_000))]
            sc['scenarios'][0]['assertions'].append(dict(name='cross',kind='query_eventually',query='cross'))
            conf.write_text(json.dumps(sc))
            z=subprocess.run([sys.executable,str(ROOT/'scripts/glyph_sim_recovered.py'),str(ROOT/'examples/verified_drift_work_pause.glyph'),str(conf),'--function','step','--output',str(out)],capture_output=True,text=True)
            self.assertEqual(z.returncode,0,z.stderr)
            self.assertEqual(json.loads(out.read_text())['scenarios'][0]['queries']['cross'],dict(count=50_000_005,first_tick=49_999_996))
