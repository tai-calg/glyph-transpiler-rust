import copy,json,os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl import prepare_rtl,verify_rtl,sat_verify,synthesize_rtl,Unsupported

SOURCE='''*Ctl(a:B,b:B,c:B)
*Mem(d0:B,d1:B,d2:B,d3:B)
*Top(control:Ctl,data:Mem)
*Input(req:Ctl,payload:Mem)
>ctl_step(s:Ctl,x:Ctl):Ctl
  x.a >> Ctl(false,true,false)
  _ >> Ctl(s.a!=x.b,s.b,s.c|x.c)
>data_step(s:Mem,x:Mem):Mem
  _ >> Mem(s.d0!=x.d3,x.d0,s.d2&!x.d1,s.d3|x.d2)
>step(s:Top,x:Input):Top
  _ >> Top(ctl_step(s.control,x.req),data_step(s.data,Mem(x.payload.d3,(!s.control.b&x.req.c),x.payload.d1,s.control.a!=x.payload.d0)))
'''
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
ABC=os.environ.get('GLYPH_ABC') or shutil.which('yosys-abc')

class RtlTests(unittest.TestCase):
    def test_independent_symbolic_layout_and_certificate(self):
        m=parse_compilation_model(SOURCE);rtl,ref,cert=prepare_rtl(m,'step')
        self.assertEqual(cert['state_width'],7);self.assertEqual(cert['input_width'],7)
        self.assertEqual(cert['state_leaves'][3],('data','d0'));self.assertEqual(cert['input_leaves'][-1],('payload','d3'))
        self.assertIn('glyph_slice_7_3_4',rtl);self.assertIn('v[6:3]',rtl)
        self.assertIn('glyph_clock_miter',ref);self.assertIn('always @(posedge clk)',ref)
        self.assertEqual(verify_rtl(m,json.loads(json.dumps(cert)),rtl,ref),cert)
        for bad in (lambda:verify_rtl(m,cert,rtl+'\n',ref),lambda:verify_rtl(m,cert,rtl,ref+'\n')):
            with self.assertRaises(Unsupported):bad()
        c=copy.deepcopy(cert);c['source_anf']=()
        with self.assertRaises(Unsupported):verify_rtl(m,c,rtl,ref)
        with self.assertRaises(Unsupported):verify_rtl(parse_compilation_model(SOURCE+'\n# changed\n'),cert,rtl,ref)
    def test_reject_unhandled_semantics(self):
        enum='''+State=Off|On
*Box(mode:State)
*Input(go:B)
>step(s:Box,x:Input):Box
  x.go >> Box(On)
  _ >> s
'''
        with self.assertRaises(Unsupported):prepare_rtl(parse_compilation_model(enum),'step')
        recursive='''*S(a:B)
*I(b:B)
>step(s:S,x:I):S
  _ >> step(s,x)
'''
        with self.assertRaises(Unsupported):prepare_rtl(parse_compilation_model(recursive),'step')
    def test_cli_certificate_only_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=p/'src';s.write_text(SOURCE);o=p/'rtl';r=p/'ref';c=p/'cert'
            cmd=[sys.executable,'-m','glyph.verified_rtl_cli',str(s),'--output',str(o),'--reference',str(r)]
            self.assertIn('SAT not run',subprocess.run([*cmd,'--function','step','--certificate',str(c)],check=True,capture_output=True,text=True).stdout)
            subprocess.run([*cmd,'--verify',str(c)],check=True,capture_output=True)
            saved=o.read_bytes();ret=subprocess.run([*cmd,'--function','step','--certificate',str(c)],capture_output=True);self.assertNotEqual(ret.returncode,0);self.assertEqual(o.read_bytes(),saved)
    @unittest.skipUnless(YOSYS,'Yosys required for external formal proof')
    def test_all_assignments_sequential_and_netlist(self):
        rtl,ref,c=prepare_rtl(parse_compilation_model(SOURCE),'step')
        p=sat_verify(YOSYS,rtl,ref)
        self.assertTrue(p['equivalent']);self.assertEqual([x['case'] for x in p['proofs']],['combinational','load_base','one_step_induction'])
        # A deliberately wrong generated design must fail independent SAT,
        # not merely be rejected by a source hash mismatch.
        bad=rtl.replace('assign next_state = glyph_fn_2(current_state, inputs);',"assign next_state = 7'b0;")
        self.assertNotEqual(bad,rtl)
        with self.assertRaises(Unsupported):sat_verify(YOSYS,bad,ref,sequential=False)
        net,report=synthesize_rtl(YOSYS,rtl,ref,abc=ABC)
        self.assertTrue(report['netlist_proof']['equivalent']);self.assertGreater(report['stats']['design']['num_cells'],0)
        self.assertIn('glyph_clocked',net)

if __name__=='__main__':unittest.main()

class RtlDecisionTests(unittest.TestCase):
    def test_exact_decision_dag_and_certificate(self):
        from glyph.verified_rtl_opt import candidates,verify_optimized
        from glyph.verified_rtl import truth
        m=parse_compilation_model(SOURCE);opts,rejected=candidates(m,'step')
        self.assertFalse(rejected)
        for k,(rtl,ref,c) in opts.items():
            if k=='structural':continue
            self.assertEqual(verify_optimized(m,json.loads(json.dumps(c)),rtl,ref),c)
            # Exhaustive all 14 input/state bits for this nested design.
            for z in range(1<<(c['state_width']+c['input_width'])):
                vals=[False,True]
                for v,a,b in c['decision_nodes']:vals.append(vals[b if z>>v&1 else a])
                self.assertEqual([vals[x] for x in c['decision_roots']],[truth(row,z) for row in c['source_anf']])
            b=copy.deepcopy(c);b['decision_nodes']=()
            with self.assertRaises(Unsupported):verify_optimized(m,b,rtl,ref)
    @unittest.skipUnless(YOSYS,'Yosys required for independent SAT')
    def test_measured_portfolio_cli(self):
        from glyph.verified_rtl_opt import prepare_optimized
        m=parse_compilation_model(SOURCE);a,b,c=prepare_optimized(m,'step','shared-support')
        self.assertTrue(sat_verify(YOSYS,a,b)['equivalent'])
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=p/'src';s.write_text(SOURCE);o=p/'rtl';r=p/'ref';c=p/'cert';n=p/'net';rep=p/'report'
            cmd=[sys.executable,'-m','glyph.verified_rtl_cli',str(s),'--output',str(o),'--reference',str(r),'--yosys',YOSYS,'--netlist',str(n)]
            args=[*cmd,'--function','step','--certificate',str(c),'--strategy','area-auto','--netlist-report',str(rep)]
            if ABC:args+=['--abc',ABC]
            subprocess.run(args,check=True,capture_output=True,timeout=120)
            result=json.loads(rep.read_text())['portfolio'];self.assertEqual(result['candidates'][result['selected']]['cells'],min(v['cells'] for v in result['candidates'].values()))
            subprocess.run([*cmd,'--verify',str(c)],check=True,capture_output=True,timeout=120)
