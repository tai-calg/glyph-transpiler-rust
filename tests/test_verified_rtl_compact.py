import copy,json,os,random,shutil,unittest,subprocess,sys,tempfile
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_compact import prepare_compact,verify_compact,cube_cover,sat_compact,synth_compact,Unsupported
ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
ABC=os.environ.get('GLYPH_ABC') or shutil.which('yosys-abc')
SMALL='''*Ctrl(a:B,b:B)
*Req(reset:B,go:B)
>ctrl(s:Ctrl,x:Req):Ctrl
  x.reset >> Ctrl(false,false)
  x.go >> Ctrl(!s.a,!s.a)
  _ >> Ctrl(s.a,s.a)
*Data(flag:B)
*Drive(en:B)
>dstep(s:Data,x:Drive):Data
  x.en >> Data(!s.flag)
  _ >> s
*Top(control:Ctrl,data:Data)
*Input(req:Req)
>step(s:Top,x:Input):Top
  _ >> Top(ctrl(s.control,x.req),dstep(s.data,Drive(s.control.a)))
'''
SPEC={'control':{'backend':'finite','queries':[]},'data':{'backend':'affine','queries':[]}}
class CompactTests(unittest.TestCase):
    def test_truth_masks_preserve_deterministic_set_cover(self):
        # Independent old qualifications: set-based cube evaluation for
        # both permitted and prohibited rows, exact greedy tie ordering.
        rng=random.Random(391)
        def reference(on,off,width):
            if not on:return (),0
            covers=[]
            for mask in range(1<<width):
                groups={}
                for x in on:groups.setdefault(x&mask,set()).add(x)
                prohibited={x&mask for x in off}
                covers.extend((mask,v,h) for v,h in groups.items() if v not in prohibited)
            left=set(on);chosen=[]
            while left:
                m,v,h=min(((m,v,h&left) for m,v,h in covers if h&left),key=lambda x:((x[0].bit_count()+1)/len(x[2]),x[0].bit_count(),x[0],x[1]))
                chosen.append((m,v));left-=h
            for m,v in tuple(chosen):
                other=[x for x in chosen if x!=(m,v)]
                if all(any(x&a==b for a,b in other) for x in on):chosen=other
            return tuple(chosen),sum(m.bit_count()+1 for m,_ in chosen)
        for width in range(1,9):
            for _ in range(20):
                choices=[rng.randrange(3) for x in range(1<<width)]
                on={x for x,v in enumerate(choices) if v==1};off={x for x,v in enumerate(choices) if v==2}
                self.assertEqual(cube_cover(on,off,width),reference(on,off,width))
                self.assertEqual(cube_cover(off,on,width),reference(off,on,width))

    def test_fifo_root_domain_certificate(self):
        f=ROOT/'examples/verified_fifo.glyph';cfg=json.loads((ROOT/'examples/verified_fifo_scenarios.json').read_text())
        model=parse_compilation_model(f.read_text());opts=prepare_compact(model,'step',cfg['components'])
        self.assertEqual(len(opts),18)
        for bits,rtl,ref,c in opts:
            self.assertEqual(c['root_original_width'],8);self.assertEqual(c['root_compact_width'],5)
            self.assertEqual(c['total_register_bits'],45);self.assertEqual(len(c['reachable_states']),20)
            for v in c['reachable_states']:
                w=int(v[0])+2*int(v[1]);r=int(v[2])+2*int(v[3]);n=0 if v[4] else 4 if v[5] else int(v[6])+2*int(v[7])
                self.assertEqual((w-r)%4,n%4);self.assertFalse(v[4] and v[5])
            self.assertIn('load_valid',rtl)
        bits,rtl,ref,c=opts[0];self.assertEqual(verify_compact(model,json.loads(json.dumps(c)),rtl,ref),c)
        bad=copy.deepcopy(c);bad['reachable_states']=()
        with self.assertRaises(Unsupported):verify_compact(model,bad,rtl,ref)
    def test_cube_cover_all_admitted_codes(self):
        r=random.Random(889)
        for _ in range(100):
            w=r.randrange(1,7);on=set();off=set()
            for j in range(1<<w):
                k=r.randrange(3)
                if k==1:on.add(j)
                elif k==2:off.add(j)
            cover,_=cube_cover(on,off,w)
            self.assertTrue(all(any(x&m==v for m,v in cover) for x in on))
            self.assertFalse(any(any(x&m==v for m,v in cover) for x in off))
    @unittest.skipUnless(YOSYS and ABC,'Yosys/ABC required for qualified RTL')
    def test_small_load_membership_induction_and_netlist(self):
        m=parse_compilation_model(SMALL)
        opts=prepare_compact(m,'step',SPEC,strategy='shared-support')
        bits,rtl,ref,c=opts[0]
        self.assertEqual(c['root_compact_width'],1);self.assertEqual(c['total_register_bits'],2)
        proof=sat_compact(YOSYS,rtl,ref)
        self.assertEqual([x['case'] for x in proof['cases']],['load_membership','valid_load_base','valid_code_induction','invalid_load_hold'])
        net,r=synth_compact(YOSYS,ABC,rtl,ref);self.assertTrue(r['netlist_proof']['proved'])
        bad=rtl.replace('assign load_valid=valid_root(initial_code) && (decode_root(initial_code)==initial_root);',"assign load_valid=1'b1;")
        self.assertNotEqual(bad,rtl)
        with self.assertRaises(Unsupported):sat_compact(YOSYS,bad,ref)
    def test_no_synchronizing_input_rejected(self):
        src=SMALL.replace('x.reset >> Ctrl(false,false)\n  x.go >> Ctrl(!s.a,!s.a)\n  _ >> Ctrl(s.a,s.a)','x.reset >> Ctrl(!s.a,!s.b)\n  x.go >> Ctrl(s.a,!s.b)\n  _ >> s')
        with self.assertRaises(Unsupported):prepare_compact(parse_compilation_model(src),'step',SPEC)


    @unittest.skipUnless(YOSYS and ABC,'Yosys/ABC required for qualified RTL')
    def test_direct_minimized_transition_and_cli(self):
        m=parse_compilation_model(SMALL);opts=prepare_compact(m,'step',SPEC,transition='minimized')
        _,rtl,ref,cert=opts[0]
        self.assertEqual(cert['transition_strategy'],'minimized');self.assertIn('next_compact',rtl)
        self.assertTrue(sat_compact(YOSYS,rtl,ref)['proved'])
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);f=p/'src';f.write_text(SMALL);q=p/'contract';q.write_text(json.dumps(SPEC));out=p/'out'
            cmd=[sys.executable,'-m','glyph.verified_rtl_compact_cli',str(f),'--yosys',YOSYS]
            subprocess.run([*cmd,'--function','step','--contracts',str(q),'--abc',ABC,'--out-dir',str(out)],check=True,capture_output=True,timeout=120)
            r=json.loads((out/'result.json').read_text())
            self.assertTrue(r['rtl_proof']['proved']);self.assertTrue(r['netlist_proof']['proved'])
            self.assertEqual(r['winner']['cells'],min(x['cells'] for x in r['candidates']))
            subprocess.run([*cmd,'--verify',str(out)],check=True,capture_output=True,timeout=120)
