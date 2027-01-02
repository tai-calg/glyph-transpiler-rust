import copy,json,os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import prepare_reset,prepare_reset_baseline,verify_reset,sat_reset,synth_reset,Unsupported
from glyph.verified_rtl_encoding import prepare_dense,ENCODINGS

ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
ABC=os.environ.get('GLYPH_ABC') or shutil.which('yosys-abc')
SPEC={'control':{'backend':'finite','queries':[]},'data':{'backend':'affine','queries':[]}}
# Four reachable states: zero and three distinct one-hot states. No
# original-bit subset of width two can distinguish all four states.
STAR='''*Ctrl(a:B,b:B,c:B)
*Req(reset:B,go:B)
>ctrl(s:Ctrl,x:Req):Ctrl
  x.reset >> Ctrl(false,false,false)
  (x.go&!s.a&!s.b&!s.c) >> Ctrl(true,false,false)
  (x.go&s.a&!s.b&!s.c) >> Ctrl(false,true,false)
  (x.go&!s.a&s.b&!s.c) >> Ctrl(false,false,true)
  (x.go&!s.a&!s.b&s.c) >> Ctrl(false,false,false)
  _ >> s
*Data(q:B)
*Drive(reset:B,toggle:B)
>dstep(s:Data,x:Drive):Data
  x.reset >> Data(false)
  x.toggle >> Data(!s.q)
  _ >> s
*Top(control:Ctrl,data:Data)
*Input(req:Req)
>step(s:Top,x:Input):Top
  _ >> Top(ctrl(s.control,x.req),dstep(s.data,Drive(x.req.reset,s.control.a&x.req.go)))
'''
class DenseRTLTests(unittest.TestCase):
    def test_nonprojective_states_and_certificate(self):
        m=parse_compilation_model(STAR)
        with self.assertRaises(Unsupported):prepare_reset(m,'step',SPEC)
        opts=prepare_dense(m,'step',SPEC,initial_data='arbitrary')
        self.assertTrue(opts)
        for mode,rtl,ref,c in opts:
            self.assertEqual(c['root_original_width'],3)
            self.assertEqual(c['root_compact_width'],2)
            self.assertEqual(c['total_register_bits'],3)
            self.assertEqual(len(c['reachable_states']),4)
            self.assertEqual(len(c['decoder']),4)
            self.assertEqual(verify_reset(m,json.loads(json.dumps(c)),rtl,ref),c)
            bad=copy.deepcopy(c);bad['decoder']=list(reversed(bad['decoder']))
            with self.assertRaises(Unsupported):verify_reset(m,bad,rtl,ref)
            bad=copy.deepcopy(c);bad['encoding']='wrong'
            with self.assertRaises(Unsupported):verify_reset(m,bad,rtl,ref)

    def test_serial_receiver_encoding_bound(self):
        m=parse_compilation_model((ROOT/'examples/verified_serial_receiver.glyph').read_text())
        projections=prepare_reset(m,'step',SPEC,initial_data='arbitrary')
        self.assertEqual(projections[0][3]['root_compact_width'],7)
        dense=prepare_dense(m,'step',SPEC,initial_data='arbitrary')
        self.assertTrue(dense)
        for _,_,_,c in dense:
            self.assertEqual(c['root_original_width'],8);self.assertEqual(c['root_compact_width'],3)
            self.assertEqual(c['total_register_bits'],12);self.assertEqual(len(c['decoder']),8)

    @unittest.skipUnless(YOSYS and ABC,'Yosys/ABC required')
    def test_nonprojective_real_rtl_netlist_and_auto_cli(self):
        m=parse_compilation_model(STAR)
        base,ref=prepare_reset_baseline(m,'step',SPEC,initial_data='arbitrary')
        self.assertTrue(sat_reset(YOSYS,base,ref,'arbitrary')['proved'])
        for mode,rtl,ref,c in prepare_dense(m,'step',SPEC,initial_data='arbitrary'):
            self.assertTrue(sat_reset(YOSYS,rtl,ref,'arbitrary')['proved'])
            _,r=synth_reset(YOSYS,ABC,rtl,ref,'arbitrary')
            self.assertTrue(r['netlist_proof']['proved'])
        with tempfile.TemporaryDirectory() as d:
            q=Path(d);src=q/'source.glyph';src.write_text(STAR)
            cfg=q/'contract.json';cfg.write_text(json.dumps(SPEC));out=q/'out'
            cmd=[sys.executable,'-m','glyph.verified_rtl_reset_cli',str(src),'--yosys',YOSYS]
            subprocess.run(cmd+['--function','step','--contracts',str(cfg),'--abc',ABC,'--initial-data','arbitrary','--out-dir',str(out)],
                           check=True,capture_output=True,timeout=120)
            cert=json.loads((out/'certificate.json').read_text())
            self.assertEqual(cert['mode'],'glyph_dense_reset_v1')
            report=json.loads((out/'result.json').read_text())
            self.assertEqual(report['winner']['cells'],min(x['cells'] for x in report['candidates']))
            subprocess.run(cmd+['--verify',str(out)],check=True,capture_output=True,timeout=120)
