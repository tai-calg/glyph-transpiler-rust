import json,random,shutil,subprocess,tempfile,unittest
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.verified_affine import prepare_affine,verify_affine,observe_affine,partition_inputs,Unsupported
from glyph.verified_affine_native import render,encode,decode_batch,encode_batch,powers,separated_powers,shift_terms
from test_verified_affine import reference,bank_queries

def wide_source(n=31):
    names=[f'{a}{i}:B' for a in ('a','b') for i in range(n)]+['flag:B']
    inputs=['reset:B','enable:B']+[f'd{i}:B' for i in range(2*n-1)]
    expr=[]
    # Both lanes receive a wide linear data bus. Every one of the
    # 2n-1 data bits affects an output, including the high input bits.
    for a in ('a','b'):
        for i in range(n):
            base=f's.{a}{i+1}' if i<n-1 else f'(s.{a}0!=s.{a}{n//2})'
            expr.append(f'(({base}!=x.d{i})!=x.d{i+n-1})')
    expr.append('((s.flag!=s.a0)!=s.b0)')
    return f"*State({','.join(names)})\n*Input({','.join(inputs)})\n>step(s:State,x:Input):State\n  x.reset >> State({','.join('false' for _ in names)})\n  x.enable >> State({','.join(expr)})\n  _ >> s\n"

class PartitionTests(unittest.TestCase):
    def test_anf_cancellation_and_minimum_cover(self):
        # AND/OR disguised XOR and input-only nonlinear products.
        src="""*State(a:B,b:B)
*Input(x:B,y:B,z:B,p:B,q:B)
>step(s:State,x:Input):State
  _ >> State((((s.a|s.b)&!(s.a&s.b))!=(x.x&x.y))!=(x.y&x.z),(s.b!=x.p)!=x.q)
"""
        model=CompilationPipeline().compile_text(src).model;p=prepare_affine(model,'step',[{'name':'a','fields':['a'],'value':True}])
        self.assertEqual(p.controls,(1,));self.assertEqual(p.data,(0,2,3,4))
        self.assertEqual(len(p.columns),2);self.assertEqual(p.dimension,7)
        rng=random.Random(67)
        def vals(t):return {k:bool(rng.getrandbits(1)) for k,_ in t.fields}
        for j in range(40):
            s,u=vals(p.state),vals(p.input);ticks=rng.randrange(200)
            ev=[(i,vals(p.input)) for i in sorted(rng.sample(range(ticks),rng.randrange(min(ticks,6)+1)))]
            self.assertEqual(observe_affine(p,s,u,ticks,ev),reference(p,model,s,u,ticks,ev))
        # Validate exact minimum vertex cover for a triangle and forced bit.
        polys=(frozenset({(1<<0)|(1<<2), (1<<3)|(1<<4),(1<<3)|(1<<5),(1<<4)|(1<<5)}),)
        controls,data=partition_inputs(polys,2,4)
        self.assertEqual(len(controls),3);self.assertIn(0,controls)
    def test_grouped_shift_reconstruction_and_fallback(self):
        cols=(2,4,8,1)
        terms=shift_terms(cols,4)
        for x in range(16):
            z=0
            for d,mask in terms:
                q=x&mask;z^=q<<d if d>0 else q>>(-d)
            self.assertEqual(z,((x<<1)&15)|(x>>3))
        self.assertIsNone(shift_terms((15,15,15,15),4,max_groups=1))
    def test_reject_forced_budget_and_nonlinear_state(self):
        with self.assertRaises(Unsupported):partition_inputs((frozenset({1|((1<<7)-1)<<1}),),1,7)
        with self.assertRaises(Unsupported):partition_inputs((frozenset({7}),),2,1)
    def test_fully_linear_data_no_control_enumeration(self):
        m=40;inputs=','.join(f'd{i}:B' for i in range(m));expr='!='.join(f'x.d{i}' for i in range(m))
        src=f'*State(a:B)\n*Input({inputs})\n>step(s:State,x:Input):State\n  _ >> State(s.a!=({expr}))\n'
        p=prepare_affine(CompilationPipeline().compile_text(src).model,'step',[{'name':'on','fields':['a'],'value':True}])
        self.assertEqual(p.controls,());self.assertEqual(len(p.data),40);self.assertEqual(len(p.columns),1)
        iv={f'd{i}':i==39 for i in range(m)}
        obs=observe_affine(p,{'a':False},iv,100_000_000,[])
        self.assertEqual(obs['last_state'],{'a':False});self.assertEqual(obs['queries']['on'],{'first_hit':1,'first_miss':0})
    def test_wide_data_ordinary_reference_and_long_horizon(self):
        model=CompilationPipeline().compile_text(wide_source()).model;p=prepare_affine(model,'step',bank_queries())
        self.assertEqual(p.controls,(0,1));self.assertEqual(len(p.data),61);self.assertEqual(len(p.columns),4);self.assertEqual(p.dimension,125)
        cert=json.loads(json.dumps(p.certificate()));self.assertEqual(verify_affine(model,cert).certificate(),p.certificate())
        bad=json.loads(json.dumps(cert));bad['control_positions'][0]=2
        with self.assertRaises(Unsupported):verify_affine(model,bad)
        bad=json.loads(json.dumps(cert));bad['query_recurrences'][0][0]^=1
        with self.assertRaises(Unsupported):verify_affine(model,bad)
        rng=random.Random(405)
        def vals(t):return {k:bool(rng.getrandbits(1)) for k,_ in t.fields}
        for _ in range(25):
            s,u=vals(p.state),vals(p.input);ticks=rng.randrange(80)
            ev=[(i,vals(p.input)) for i in sorted(rng.sample(range(ticks),rng.randrange(min(ticks,4)+1)))]
            exp=reference(p,model,s,u,ticks,ev);self.assertEqual(observe_affine(p,s,u,ticks,ev),exp)
        s={k:k in ('a0','b0') for k,_ in p.state.fields};uv={k:k in ('enable','d60') for k,_ in p.input.fields}
        obs=observe_affine(p,s,uv,100_000_000,[(5000,{**uv,'d60':False}),(20000,{**uv,'d14':True})])
        self.assertEqual(obs['queries']['equal_head'],{'first_hit':0,'first_miss':None});self.assertEqual(obs['queries']['flag_zero'],{'first_hit':0,'first_miss':None})
        self.assertTrue(all(obs['last_state'][f'a{i}']==obs['last_state'][f'b{i}'] for i in range(31)))
        matrices,table=powers(p);self.assertTrue(all(len(m)==125 for m in matrices));self.assertEqual(len(table),4)
        reduced,ai,si,off,kinds=separated_powers(p);self.assertTrue(all(len(m)==63 for m in reduced));self.assertEqual(len(ai),4)
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_wide_native_ubsan_and_event_boundary(self):
        p=prepare_affine(CompilationPipeline().compile_text(wide_source()).model,'step',bank_queries());rng=random.Random(217)
        def vals(t):return {k:bool(rng.getrandbits(1)) for k,_ in t.fields}
        items=[];expected=[];h=[]
        for i in range(25):
            s,u=vals(p.state),vals(p.input);n=rng.randrange(240)
            ev=[(j,vals(p.input)) for j in sorted(rng.sample(range(n),rng.randrange(min(n,5)+1)))]
            items.append(encode(p,s,u,n,ev));expected.append(observe_affine(p,s,u,n,ev,engine='tick'));h.append(n)
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);inp=r/'in';inp.write_bytes(encode_batch(p,items));raw=[]
            for layout,bitwise in (('augmented',False),('separated',False),('separated',True)):
                label=layout+str(bitwise);cpp=r/(label+'.cpp');exe=r/label;cpp.write_text(render(p,layout=layout,bitwise=bitwise))
                subprocess.run(['g++','-std=c++20','-O1','-fsanitize=undefined','-fno-sanitize-recover=all',str(cpp),'-o',str(exe)],check=True,capture_output=True)
                for mode in ('batch-jump','batch-tick'):
                    out=r/(label+'-'+mode);subprocess.run([str(exe),str(inp),str(out),mode],check=True,capture_output=True)
                    raw.append(out.read_bytes());self.assertEqual(decode_batch(p,raw[-1],h),expected)
            self.assertTrue(all(x==raw[0] for x in raw))

    def test_late_first_hit_krylov_bound(self):
        fields=[f'b{i}' for i in range(63)]
        src='*State('+','.join(f'{k}:B' for k in fields)+')\n*Input(dummy:B)\n>step(s:State,x:Input):State\n  _ >> State('+','.join([f's.b{i}' for i in range(1,63)]+['false'])+')\n'
        p=prepare_affine(CompilationPipeline().compile_text(src).model,'step',[{'name':'late','fields':['b0'],'value':True}])
        self.assertEqual(p.query_recurrences[0][0].bit_length(),64)
        v=observe_affine(p,{k:k=='b62' for k in fields},{'dummy':False},100_000_000,[])
        self.assertEqual(v['queries']['late'],{'first_hit':62,'first_miss':0});self.assertFalse(any(v['last_state'].values()))
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_maximum_homogeneous_width(self):
        n=63;states=[f'b{i}' for i in range(n)];inputs=[f'd{i}' for i in range(n)]
        src='*State('+','.join(f'{k}:B' for k in states)+')\n*Input('+','.join(f'{k}:B' for k in inputs)+')\n>step(s:State,x:Input):State\n  _ >> State('+','.join(f's.{a}!=x.{b}' for a,b in zip(states,inputs))+')\n'
        p=prepare_affine(CompilationPipeline().compile_text(src).model,'step',[{'name':'high','fields':['b62'],'value':True}])
        self.assertEqual(p.dimension,127);self.assertEqual(p.controls,());self.assertEqual(len(p.data),63)
        s={k:False for k in states};u={k:k=='d62' for k in inputs};nsteps=99_999_999
        exp=observe_affine(p,s,u,nsteps,[]);self.assertTrue(exp['last_state']['b62']);self.assertEqual(exp['queries']['high'],{'first_hit':1,'first_miss':0})
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);inp=root/'in';inp.write_bytes(encode_batch(p,[encode(p,s,u,nsteps,[])]))
            for layout in ('augmented','separated'):
                src=root/(layout+'.cpp');exe=root/layout;out=root/(layout+'.out');src.write_text(render(p,layout=layout))
                subprocess.run(['g++','-std=c++20','-O1','-fsanitize=undefined','-fno-sanitize-recover=all',str(src),'-o',str(exe)],check=True,capture_output=True)
                subprocess.run([str(exe),str(inp),str(out),'batch-jump'],check=True,capture_output=True)
                self.assertEqual(decode_batch(p,out.read_bytes(),[nsteps]),[exp])
