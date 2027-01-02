import copy,json,random,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from benchmark_verified_fifo import source,config,state,inp,inputs,decode,FIELDS,QUERIES,CPP
from glyph.compilation import CompilationPipeline
from glyph.pure_runtime import PureGlyphProgram
from glyph.verified_dependency_graph import prepare_graph,verify_graph,run_graph,Unsupported
from glyph.verified_multi_control import MultiAutoSession,batch_items,observe_multi
from glyph.verified_multi_native import MultiNativeSession,encode,encode_scenarios
from glyph.verified_boolean_wires import wire_leaves,evaluate_wire

def plain(x):
    if hasattr(x,'items'):return {k:plain(v) for k,v in x.items()}
    return x

def source_ref(model,row):
    rt=PureGlyphProgram(model);s=copy.deepcopy(row['initial_state']);u=copy.deepcopy(row['initial_input']);ev={e['tick']:e['set'] for e in row['events']};hist=[]
    for t in range(row['ticks']+1):
        hist.append(plain(s))
        if t==row['ticks']:break
        for k,v in ev.get(t,{}).items():u[k].update(v)
        s=rt.invoke('step',{'s':s,'x':u})
    # Counts at physical tick indices including the initial state.
    def hit(pred):
        a=[i for i,x in enumerate(hist) if pred(x)]
        return len(a),a[0] if a else None
    counts=[[hit(lambda x,k=k,b=b:x['control'][k]==b) for b in (False,True)] for k in FIELDS]
    p,f=hit(lambda x:x['control']['empty'] and x['control']['full'])
    q={}
    for spec in QUERIES:
        yes=lambda x:bool(sum(x['data'][k] for k in spec['fields'])%2)==spec['value']
        q[spec['name']]={'first_hit':hit(yes)[1],'first_miss':hit(lambda x:not yes(x))[1]}
    return hist[-1],{'control':{'counts':[[x[0] for x in row] for row in counts],'first_tick':[[x[1] for x in row] for row in counts],'queries':{'impossible_flags':{'count':p,'first_tick':f}}},'data':{'queries':q}}

class FifoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src=source();cls.m=CompilationPipeline().compile_text(cls.src).model;cls.cfg=config();cls.p=prepare_graph(cls.m,'step',cls.cfg['components'])
    def test_wire_truth_and_cert(self):
        self.assertEqual(self.p.backend,'multi-control');p=self.p.plan
        self.assertEqual(p.roots[0].plan.state.size,256);self.assertEqual(len(p.data[0].plan.controls),6)
        wires=p.data[0].wires;self.assertEqual([x[1] for x in wires[:6]],['controller']*4+['logic']*2)
        from itertools import product
        for empty,full,reset,push,pop in product((False,True),repeat=5):
            c={'control':{'empty':empty,'full':full}};v={'req':{'reset':reset,'push':push,'pop':pop}}
            self.assertEqual(evaluate_wire(wires[4],c,v),not reset and push and (not full or pop and not empty))
            self.assertEqual(evaluate_wire(wires[5],c,v),not reset and pop and not empty)
        cert=json.loads(json.dumps(self.p.certificate()))
        self.assertEqual(verify_graph(self.m,cert).certificate(),self.p.certificate())
        bad=copy.deepcopy(cert);bad['certificate']['data'][0]['wires'][4][2].pop()
        with self.assertRaises(Unsupported):verify_graph(self.m,bad)
        # Unsupported data feedback is not considered a controller leaf.
        badsrc=self.src.replace('!x.req.reset&x.req.pop&!s.control.empty','!x.req.reset&x.req.pop&!s.data.out0')
        with self.assertRaises(Unsupported):prepare_graph(CompilationPipeline().compile_text(badsrc).model,'step',self.cfg['components'])
    def test_random_source_trajectories_and_cpp(self):
        rng=random.Random(176);cfg=copy.deepcopy(self.cfg);cfg['scenarios']=[]
        invalids=[]
        for i in range(48):
            n=rng.randrange(5);r=rng.randrange(4);w=(r+n)%4
            s=state(w,r,n,[rng.randrange(256) for _ in range(4)],rng.randrange(256));ticks=rng.randrange(0,150)
            def v():return inp(bool(rng.getrandbits(1)),bool(rng.getrandbits(1)),rng.randrange(9)==0,rng.randrange(256))
            row={'name':f'fifo{i}','ticks':ticks,'initial_state':s,'initial_input':v(),'events':[{'tick':t,'set':v()} for t in sorted(rng.sample(range(ticks),min(ticks,10)))],
                 'assertions':{'control':[],'data':[]}}
            cfg['scenarios'].append(row)
            bad=copy.deepcopy(row);bad['name']+='bad';bad['initial_state']['control']={k:bool(rng.getrandbits(1)) for k in FIELDS}
            invalids.append(bad)
        r=run_graph(self.p,cfg);want=[source_ref(self.m,s) for s in cfg['scenarios']]
        self.assertEqual([(s['last_state'],s['observations']) for s in r['scenarios']],want)
        if shutil.which('g++'):
            with tempfile.TemporaryDirectory() as d:
                p=Path(d);f=p/'fifo.cpp';f.write_text(CPP);exe=p/'ref'
                subprocess.run(['g++','-std=c++20','-O3',str(f),'-o',str(exe)],check=True,capture_output=True)
                got=subprocess.run([str(exe)],input=inputs(cfg),text=True,capture_output=True,check=True)
                self.assertEqual(list(map(decode,got.stdout.splitlines())),want)
        # All source states have defined semantics, even unreachable flag
        # combinations; proof must match source and not assume reachability.
        r=run_graph(self.p,{**cfg,'scenarios':invalids})
        self.assertEqual([(s['last_state'],s['observations']) for s in r['scenarios']],[source_ref(self.m,s) for s in invalids])
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_native_logic_packet_and_long(self):
        child={**copy.deepcopy(self.cfg),'format':'glyph.verified-multi-control.scenarios.v1'}
        for s in child['scenarios']:s['ticks']=200000;s['events']=[e for e in s['events'] if e['tick']<s['ticks']]
        items=batch_items(self.p.plan,child)
        with MultiNativeSession(self.p.plan) as n:
            self.assertEqual(encode(n.layout,items),encode_scenarios(n.layout,child['scenarios']))
            rows,_=n.run_scenarios(child['scenarios'])
            expected=[observe_multi(self.p.plan,*v) for v in items]
            self.assertEqual([(r['last_state'],r['observations']) for r in rows],[(r['last_state'],r['observations']) for r in expected])
        cfg={**child,'format':'glyph.verified-graph.scenarios.v1'}
        r=run_graph(self.p,cfg,multi_executor='native-tick')
        self.assertEqual([(x['last_state'],x['observations']) for x in r['scenarios']],[(x['last_state'],x['observations']) for x in rows])
        self.assertEqual(r['selected_executor'],'native-tick')
if __name__=='__main__':unittest.main()
