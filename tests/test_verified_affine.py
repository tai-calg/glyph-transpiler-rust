import json,random,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.pure_runtime import PureGlyphProgram
from glyph.verified_affine import prepare_affine,verify_affine,observe_affine,affine_and,Unsupported,apply,jump
from glyph.verified_affine_native import render,encode,decode,encode_batch,decode_batch
ROOT=Path(__file__).resolve().parents[1]
def bank_source(n=31):
    if not 2<=n<=31:raise ValueError('width')
    names=[f'{a}{i}:B' for a in ('a','b') for i in range(n)]+['flag:B']
    expr=[]
    for a in ('a','b'):
        expr += [f's.{a}{i}' for i in range(1,n)]+[f'((s.{a}0!=s.{a}{n//2})!=x.inject)']
    expr.append('((s.flag!=s.a0)!=s.b0)')
    return f"*State({','.join(names)})\n*Input(reset:B,enable:B,inject:B)\n>step(s:State,x:Input):State\n  x.reset >> State({','.join('false' for _ in names)})\n  x.enable >> State({','.join(expr)})\n  _ >> s\n"
def bank_queries(n=31):
    return [{'name':'equal_head','fields':['a0','b0'],'value':False},
            {'name':'flag_zero','fields':['flag'],'value':False},
            {'name':'mixed','fields':['a0',f'a{n-1}','b0'],'value':True}]
def reference(p,model,state,iv,n,events):
    interpreter=PureGlyphProgram(model);sv=p.state.ref(p.state.value(state));u=iv.copy();obs={q.name:{'first_hit':None,'first_miss':None} for q in p.queries};changes=dict(events)
    def sample(i):
        v=dict(sv.fields)
        for q in p.queries:
            parity=False
            for j,(name,_) in enumerate(p.state.fields):
                if q.mask>>j&1:parity^=v[name]
            k='first_hit' if parity==q.value else 'first_miss'
            if obs[q.name][k] is None:obs[q.name][k]=i
    sample(0)
    for i in range(n):
        if i in changes:u=changes[i]
        sv=interpreter.invoke('step',{'s':sv,'x':p.input.ref(p.input.value(u))});sample(i+1)
    return {'last_state':dict(sv.fields),'queries':obs}
class AffineTests(unittest.TestCase):
    def test_symbolic_and_rules(self):
        for a in range(8):
            for b in range(8):
                actual=[bool((a&(i|4)).bit_count()&1) and bool((b&(i|4)).bit_count()&1) for i in range(4)]
                try:c=affine_and(a,b,4)
                except Unsupported:
                    self.assertFalse(any(actual==[bool((v&(i|4)).bit_count()&1) for i in range(4)] for v in range(8)))
                else:self.assertEqual(actual,[bool((c&(i|4)).bit_count()&1) for i in range(4)])
    def test_state_guard_affine_and_nonlinear_rejection(self):
        source='*State(a:B,b:B)\n*Input(dummy:B)\n>step(s:State,x:Input):State\n  s.a >> State(!s.b,s.a)\n  _ >> State(s.b,s.a)\n'
        model=CompilationPipeline().compile_text(source).model;p=prepare_affine(model,'step')
        self.assertEqual(apply(p.columns[0],p.const|3),p.const|2)
        bad='*State(a:B,b:B)\n*Input(dummy:B)\n>step(s:State,x:Input):State\n  _ >> State(s.a&s.b,s.a)\n'
        with self.assertRaises(Unsupported):prepare_affine(CompilationPipeline().compile_text(bad).model,'step')
    def test_random_reference_and_certificate(self):
        n=6;model=CompilationPipeline().compile_text(bank_source(n)).model;p=prepare_affine(model,'step',bank_queries(n))
        rng=random.Random(546)
        def vals(t):return {k:bool(rng.getrandbits(1)) for k,_ in t.fields}
        for i in range(100):
            ticks=rng.randrange(200);s,v=vals(p.state),vals(p.input)
            ev=[(t,vals(p.input)) for t in sorted(rng.sample(range(ticks),rng.randrange(min(ticks,8)+1)))]
            exp=reference(p,model,s,v,ticks,ev)
            self.assertEqual(observe_affine(p,s,v,ticks,ev),exp)
            self.assertEqual(observe_affine(p,s,v,ticks,ev,engine='tick'),exp)
        cert=json.loads(json.dumps(p.certificate()))
        self.assertEqual(verify_affine(model,cert).certificate(),p.certificate())
        cert['columns'][0][0]^=1
        with self.assertRaises(Unsupported):verify_affine(model,cert)
    def test_max_width_long_horizon_invariant(self):
        n=31;p=prepare_affine(CompilationPipeline().compile_text(bank_source(n)).model,'step',bank_queries(n))
        self.assertEqual(p.dimension,65);self.assertEqual(p.controls,(0,1));self.assertEqual(p.data,(2,));s={k:False for k,_ in p.state.fields};s['a0']=s['b0']=True
        v={'reset':False,'enable':True,'inject':False};ev=[(12345,{**v,'inject':True}),(23456,v)]
        got=observe_affine(p,s,v,100_000_000,ev)
        self.assertEqual(got['queries']['equal_head'],{'first_hit':0,'first_miss':None})
        self.assertEqual(got['queries']['flag_zero'],{'first_hit':0,'first_miss':None})
        self.assertTrue(all(got['last_state'][f'a{i}']==got['last_state'][f'b{i}'] for i in range(n)))
        self.assertFalse(got['last_state']['flag'])
        z=p.const|1|(1<<n)
        self.assertEqual(jump(p.columns[2],jump(p.columns[2],z,4567),1234),jump(p.columns[2],z,5801))
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_native_random_and_batch(self):
        n=31;p=prepare_affine(CompilationPipeline().compile_text(bank_source(n)).model,'step',bank_queries(n));rng=random.Random(264)
        def vals(t):return {k:bool(rng.getrandbits(1)) for k,_ in t.fields}
        items=[];expect=[];horizons=[]
        for i in range(36):
            ticks=rng.randrange(400);s,v=vals(p.state),vals(p.input)
            ev=[(t,vals(p.input)) for t in sorted(rng.sample(range(ticks),rng.randrange(min(ticks,8)+1)))]
            items.append(encode(p,s,v,ticks,ev));expect.append(observe_affine(p,s,v,ticks,ev,engine='tick'));horizons.append(ticks)
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);cpp=r/'sim.cpp';exe=r/'sim';cpp.write_text(render(p))
            subprocess.run(['g++','-std=c++20','-O1','-fsanitize=undefined','-fno-sanitize-recover=all',str(cpp),'-o',str(exe)],capture_output=True,check=True)
            ip=r/'in';ip.write_bytes(encode_batch(p,items));raw=[]
            for mode in ('batch-jump','batch-tick'):
                out=r/mode;subprocess.run([str(exe),str(ip),str(out),mode],check=True,capture_output=True)
                raw.append(out.read_bytes());self.assertEqual(decode_batch(p,raw[-1],horizons),expect)
            self.assertEqual(raw[0],raw[1])
            # Single-scenario endpoint and exact initial observation.
            ip.write_bytes(items[0]);out=r/'single';subprocess.run([str(exe),str(ip),str(out),'jump'],check=True,capture_output=True)
            self.assertEqual(decode(p,out.read_bytes(),horizons[0]),expect[0])
            ip.write_bytes(encode_batch(p,items)+b'trailing')
            bad=r/'bad';self.assertNotEqual(subprocess.run([str(exe),str(ip),str(bad),'batch-jump'],capture_output=True).returncode,0);self.assertFalse(bad.exists())

    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_cli_and_certificate(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);src=ROOT/'examples/verified_affine_shift_bank.glyph';sc=ROOT/'examples/verified_affine_shift_scenarios.json'
            cmd=[sys.executable,'-m','glyph.verified_sim_cli',str(src),str(sc),'--function','step']
            out=r/'out.json';proc=subprocess.run([*cmd,'--output',str(out)],capture_output=True,text=True)
            self.assertEqual(proc.returncode,0,proc.stderr);obj=json.loads(out.read_text())
            self.assertTrue(obj['all_pass']);self.assertEqual(obj['native_process_count'],1)
            self.assertEqual(obj['scenarios'][0]['queries']['flag_zero'],{'first_hit':0,'first_miss':None})
            bad=json.loads(sc.read_text());bad['scenarios'][0]['assertions'][0]['kind']='query_never';config=r/'bad.json';config.write_text(json.dumps(bad))
            fail=r/'fail.json';proc=subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(config),'--function','step','--output',str(fail)],capture_output=True,text=True)
            self.assertEqual(proc.returncode,1,proc.stderr);self.assertFalse(json.loads(fail.read_text())['all_pass'])
            query=r/'query.json';query.write_text(json.dumps(bad['queries']));cert=r/'cert.json';cpp=r/'sim.cpp'
            cmd=[sys.executable,'-m','glyph.verified_build_cli',str(src),'--backend','affine']
            subprocess.run([*cmd,'--function','step','--queries',str(query),'--cpp-output',str(cpp),'--certificate',str(cert)],check=True,capture_output=True)
            subprocess.run([*cmd,'--verify',str(cert)],check=True,capture_output=True)
