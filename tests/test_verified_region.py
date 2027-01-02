import json,random,unittest
from glyph.compilation import CompilationPipeline
from glyph.verified_region import prepare,verify,observe,Unsupported
def design(total=100000000,work=5,pause=3,ty='u32'):
    return f'''+Mode=Idle|Work|Pause|Done
*State(mode:Mode,total:{ty},phase:{ty})
*Input(reset:B,start:B,enable:B)
>step(s:State,x:Input):State
  x.reset >> State(Idle,0,0)
  s.mode==Idle&x.start >> State(Work,0,0)
  s.mode==Work&s.total>={total} >> State(Done,s.total,s.phase)
  s.mode==Work&s.phase>={work} >> State(Pause,s.total,0)
  s.mode==Work&x.enable&s.total<{total}&s.phase<{work} >> State(Work,s.total+1,s.phase+1)
  s.mode==Pause&s.phase>={pause} >> State(Work,s.total,0)
  s.mode==Pause&x.enable&s.phase<{pause} >> State(Pause,s.total,s.phase+1)
  _ >> s
'''
class RegionTest(unittest.TestCase):
    def test_checked_finite_input_index_and_serialization(self):
        import pickle,copy
        source="""+Mode=Active|Done
+Choice=Third|First|Second
*State(mode:Mode,count:u8)
*Input(choice:Choice,enable:B)
>step(s:State,x:Input):State
  s.count>=100 >> State(Done,s.count)
  s.mode==Active&x.choice==First&x.enable&s.count<100 >> State(Active,s.count+1)
  x.choice==Second >> State(Active,0)
  _ >> s
"""
        p=prepare(CompilationPipeline().compile_text(source).model,'step')
        raw=pickle.dumps(p);names=[f.name for f in p.fields]
        self.assertEqual(p.inputs,(('Third',False),('Third',True),('First',False),('First',True),('Second',False),('Second',True)))
        for i,v in enumerate(p.inputs):self.assertEqual(p.input_id(dict(zip(names,v))),i)
        self.assertEqual(pickle.dumps(p),raw)
        for q in (copy.copy(p),copy.deepcopy(p),pickle.loads(raw)):
            self.assertEqual(q,p);self.assertEqual(q.certificate(),p.certificate())
            for i,v in enumerate(p.inputs):self.assertEqual(q.input_id(dict(zip(names,v))),i)
        for x in ({'choice':1,'enable':False},{'choice':'bad','enable':True},{'choice':'First','enable':1},{'choice':'First','other':True},{'choice':'First'},{'choice':'First','enable':True,'extra':0},{'choice':[],'enable':True}):
            with self.assertRaises(ValueError):p.input_id(x)
    def test_drift_and_reference(self):
        p=prepare(CompilationPipeline().compile_text(design(50000000)).model,'step')
        iv={'reset':False,'start':True,'enable':True}
        got=observe(p,'Idle',{'total':0,'phase':0},iv,100000000,[],diagnostic=True)
        print(got)
        self.assertGreater(got['diagnostic']['drift_skipped_ticks'],99_000_000)
        self.assertLess(got['diagnostic']['jumps'],50)
        self.assertEqual(sum(got['counts'].values()),100000001)
        self.assertEqual(got['last_state']['total'],50000000)
    def test_random_modes_comparison(self):
        p=prepare(CompilationPipeline().compile_text(design(20,5,3,'u8')).model,'step')
        self.assertEqual(verify(CompilationPipeline().compile_text(design(20,5,3,'u8')).model,json.loads(json.dumps(p.certificate()))),p)
        rng=random.Random(991)
        def iv():return {k:bool(rng.getrandbits(1)) for k in ('reset','start','enable')}
        for _ in range(500):
            m=rng.choice(p.modes);x={'total':rng.randrange(256),'phase':rng.randrange(256)};i=iv();n=rng.randrange(400)
            ev=[(t,iv()) for t in sorted(rng.sample(range(n),rng.randrange(min(n,10)+1)))]
            expected=observe(p,m,x,i,n,ev,engine='tick')
            self.assertEqual(observe(p,m,x,i,n,ev),expected)
            self.assertEqual(observe(p,m,x,i,n,ev,engine='region'),expected)
    def test_drift_not_cross_guard(self):
        p=prepare(CompilationPipeline().compile_text(design(50,5,3,'u8')).model,'step')
        got=observe(p,'Idle',{'total':0,'phase':0},{'reset':False,'start':True,'enable':True},1000,[])
        self.assertEqual(got['last_state']['total'],50)
        self.assertEqual(got['last_state']['mode'],'Done')
        self.assertEqual(got,observe(p,'Idle',{'total':0,'phase':0},{'reset':False,'start':True,'enable':True},1000,[],engine='tick'))
    def test_overflow_reject(self):
        src=design(20,5,3,'u8').replace('s.total<20','s.total<=255').replace('s.total>=20','s.total==20')
        with self.assertRaises(Unsupported):prepare(CompilationPipeline().compile_text(src).model,'step')

    def test_original_traffic_source(self):
        from pathlib import Path
        source=Path(__file__).resolve().parents[1]/'examples/state_diagrams/traffic_light.glyph'
        p=prepare(CompilationPipeline().compile_text(source.read_text()).model,'traffic_step')
        self.assertEqual(p.counter_names,())
        got=observe(p,'Red',{}, {'tick':True,'fault':False},100000000,[])
        self.assertEqual(got['counts'],{'Red':33333334,'Green':33333334,'Yellow':33333333,'TrafficFault':0})
        self.assertEqual(got['last_state'],{'mode':'Green'})

    def test_independent_ordinary_source_trajectories(self):
        from glyph.pure_runtime import PureGlyphProgram,ProductValue,VariantValue
        model=CompilationPipeline().compile_text(design(30,7,4,'u8')).model;p=prepare(model,'step');ref=PureGlyphProgram(model)
        rng=random.Random(104)
        def iv():return {n:bool(rng.getrandbits(1)) for n in ('reset','start','enable')}
        for _ in range(100):
            m=rng.choice(p.modes);x={'total':rng.randrange(256),'phase':rng.randrange(256)};v=iv();ticks=rng.randrange(100)
            events=[(t,iv()) for t in sorted(rng.sample(range(ticks),rng.randrange(min(ticks,8)+1)))]
            got=observe(p,m,x,v,ticks,events)
            state=ProductValue('State',(('mode',VariantValue('Mode',m)),('total',x['total']),('phase',x['phase'])))
            counts={k:0 for k in p.modes};first={k:None for k in counts};ev=dict(events)
            for t in range(ticks+1):
                if t:
                    v=ev.get(t-1,v);state=ref.invoke('step',{'s':state,'x':ProductValue('Input',tuple(v.items()))})
                k=state['mode'].variant;counts[k]+=1
                if first[k] is None:first[k]=t
            self.assertEqual(got,{'counts':counts,'first_tick':first,'last_state':{'mode':state['mode'].variant,'total':state['total'],'phase':state['phase']}})
    def test_negative_drift_and_reset_rejection(self):
        src='''+Mode=Work|Pause|Done
*State(mode:Mode,remaining:u64,phase:u8)
*Input(enable:B)
>step(s:State,x:Input):State
  s.mode==Work&s.remaining==0 >> State(Done,s.remaining,s.phase)
  s.mode==Work&s.phase>=5 >> State(Pause,s.remaining,0)
  s.mode==Work&x.enable&s.remaining>0&s.phase<5 >> State(Work,s.remaining-1,s.phase+1)
  s.mode==Pause&s.phase>=3 >> State(Work,s.remaining,0)
  s.mode==Pause&x.enable&s.phase<3 >> State(Pause,s.remaining,s.phase+1)
  _ >> s
'''
        p=prepare(CompilationPipeline().compile_text(src).model,'step')
        got=observe(p,'Work',{'remaining':2**64-1,'phase':0},{'enable':True},100000000,[],diagnostic=True)
        self.assertGreater(got['diagnostic']['drift_skipped_ticks'],99_000_000)
        self.assertEqual(got['last_state']['remaining'],2**64-1-50000000)
        for n in (0,1,7,1000):
            args=(p,'Work',{'remaining':123,'phase':0},{'enable':True},n,[])
            self.assertEqual(observe(*args),observe(*args,engine='tick'))
        reset_src='''+Mode=A
*State(mode:Mode,x:u16)
*Input(e:B)
>step(s:State,i:Input):State
  _ >> State(A,7)
'''
        # A constant assignment is not translation equivariant. It cannot
        # authorize a nonzero affine replay even if the guard cell repeats.
        p=prepare(CompilationPipeline().compile_text(reset_src).model,'step')
        got=observe(p,'A',{'x':17},{'e':True},1000,[],diagnostic=True)
        self.assertEqual(got['diagnostic']['drift_skipped_ticks'],0)
        self.assertGreater(got['diagnostic']['drift_rejections'],0)
        self.assertEqual(got['last_state']['x'],7)
