import copy,json,os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import (
    prepare_reset,verify_reset,sat_reset,synth_reset,prepare_reset_baseline,
    TRANSITIONS,Unsupported,
)

ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
ABC=os.environ.get('GLYPH_ABC') or shutil.which('yosys-abc')
# Multiple distinct reset seeds, state and request are not the first
# product field. Data resets fully under x.reset, depends on the old
# controller only on ordinary input. No special FIFO names are used.
SAFE='''*C(a:B,b:B,c:B)
*R(sync:B,seed:B,go:B)
>E(c:C,x:R):C
  x.sync >> C(x.seed,x.seed,!x.seed)
  x.go >> C(!c.a,!c.a,c.a)
  _ >> c
*D(q:B)
*W(sync:B,toggle:B)
>U(d:D,x:W):D
  x.sync >> D(false)
  x.toggle >> D(!d.q)
  _ >> d
*X(z:B)
*S(data:D,control:C)
*I(extra:X,req:R)
>step(s:S,x:I):S
  _ >> S(U(s.data,W(x.req.sync,s.control.a&x.extra.z)),E(s.control,x.req))
'''
# Same controller, but retains data during reset. The equal-data
# precondition is necessary; arbitrary independent data must fail.
RETAIN=SAFE.replace('x.sync >> D(false)','x.sync >> d')
# Reset synchronizes only the controller, not the data, and reset data
# still depends on an arbitrary pre-reset controller. Even equal-data
# is inadequate to promise full source-visible state equivalence.
UNSAFE=SAFE.replace('x.sync >> D(false)\n  x.toggle','x.toggle')
SPEC={'control':{'backend':'finite','queries':[]},'data':{'backend':'affine','queries':[]}}

class ResetRTLTests(unittest.TestCase):
    def test_distinct_sync_seeds_and_source_binding(self):
        model=parse_compilation_model(SAFE)
        for t in TRANSITIONS:
            opts=prepare_reset(model,'step',SPEC,transition=t,initial_data='arbitrary')
            self.assertEqual(len(opts),3)
            bits,rtl,ref,c=opts[0]
            self.assertEqual(c['root_compact_width'],1);self.assertEqual(c['total_register_bits'],2)
            self.assertEqual(len(c['reachable_states']),2)
            self.assertEqual(len(c['synchronizing_inputs']),4)
            self.assertEqual(len({x[1] for x in c['synchronizing_inputs']}),2)
            self.assertEqual(c['base_certificate']['state_leaves'][0],('data','q'))
            self.assertNotIn('input logic clk,load',rtl[rtl.index('module glyph_clocked_compact'):])
            self.assertEqual(verify_reset(model,json.loads(json.dumps(c)),rtl,ref),c)
            bad=copy.deepcopy(c);bad['initial_data']='equal-data'
            with self.assertRaises(Unsupported):verify_reset(model,bad,rtl,ref)
            bad=copy.deepcopy(c);bad['synchronizing_inputs']=()
            with self.assertRaises(Unsupported):verify_reset(model,bad,rtl,ref)
            # Contract never trusts an altered proof miter.
            with self.assertRaises(Unsupported):verify_reset(model,c,rtl,ref.replace('assign sync=','assign sync=1\'b0 & '))

    @unittest.skipUnless(YOSYS and ABC,'Yosys/ABC required')
    def test_arbitrary_initial_state_multiple_seeds_rtl_netlist(self):
        model=parse_compilation_model(SAFE)
        for t in TRANSITIONS:
            _,rtl,ref,c=prepare_reset(model,'step',SPEC,transition=t,initial_data='arbitrary')[0]
            proof=sat_reset(YOSYS,rtl,ref,'arbitrary')
            self.assertEqual([r['case'] for r in proof['cases']],['reset_base_witness','reset_base','reset_induction'])
            _,net=synth_reset(YOSYS,ABC,rtl,ref,'arbitrary');self.assertTrue(net['netlist_proof']['proved'])
        base,ref=prepare_reset_baseline(model,'step',SPEC,initial_data='arbitrary')
        self.assertTrue(sat_reset(YOSYS,base,ref,'arbitrary')['proved'])

    @unittest.skipUnless(YOSYS,'Yosys required')
    def test_negative_reset_data_contract_and_nonvacuity(self):
        model=parse_compilation_model(RETAIN)
        _,rtl,ref,c=prepare_reset(model,'step',SPEC,initial_data='equal-data')[0]
        self.assertTrue(sat_reset(YOSYS,rtl,ref,'equal-data')['proved'])
        with self.assertRaisesRegex(Unsupported,'reset_base proof failed'):sat_reset(YOSYS,rtl,ref,'arbitrary')
        bad=ref.replace('assign sync=','assign sync=1\'b0 & ')
        with self.assertRaisesRegex(Unsupported,'reset_base_witness proof failed'):sat_reset(YOSYS,rtl,bad,'equal-data')
        model=parse_compilation_model(UNSAFE)
        baseline,ref=prepare_reset_baseline(model,'step',SPEC)
        with self.assertRaisesRegex(Unsupported,'reset_base proof failed'):sat_reset(YOSYS,baseline,ref,'equal-data')

    @unittest.skipUnless(YOSYS and ABC,'Yosys/ABC required')
    def test_cli_recheck_no_overwrite_and_unsafe_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            q=Path(d);src=q/'design.glyph';src.write_text(SAFE)
            cfg=q/'spec.json';cfg.write_text(json.dumps(SPEC));out=q/'out'
            cmd=[sys.executable,'-m','glyph.verified_rtl_reset_cli',str(src),'--yosys',YOSYS]
            args=['--function','step','--contracts',str(cfg),'--abc',ABC,'--initial-data','arbitrary','--out-dir',str(out)]
            subprocess.run(cmd+args,check=True,capture_output=True,timeout=120)
            report=json.loads((out/'result.json').read_text())
            self.assertTrue(report['rtl_proof']['proved']);self.assertTrue(report['netlist_proof']['proved'])
            self.assertTrue(report['baseline']['netlist_proof']['proved'])
            self.assertEqual(report['winner']['cells'],min(x['cells'] for x in report['candidates']))
            subprocess.run(cmd+['--verify',str(out)],check=True,capture_output=True,timeout=120)
            s=subprocess.run(cmd+args,capture_output=True,timeout=120);self.assertEqual(s.returncode,2)
            bad=q/'bad';src.write_text(UNSAFE)
            args=['--function','step','--contracts',str(cfg),'--abc',ABC,'--initial-data','equal-data','--out-dir',str(bad)]
            s=subprocess.run(cmd+args,capture_output=True,timeout=120)
            self.assertEqual(s.returncode,2);self.assertFalse(bad.exists())
            self.assertIn(b'reset_base',s.stderr)
