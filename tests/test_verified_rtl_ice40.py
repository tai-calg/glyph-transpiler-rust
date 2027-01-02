import json,os,re,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_encoding import prepare_dense
from glyph.verified_rtl_ice40 import synth_ice40,sat_ice40,proof_library,Unsupported

ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
ABC=os.environ.get('GLYPH_ABC') or shutil.which('yosys-abc')
CELLS=Path(os.environ.get('GLYPH_ICE40_CELLS') or
           (str(Path(YOSYS).resolve().parent.parent/'share/yosys/ice40/cells_sim.v') if YOSYS else '/absent'))
SOURCE=ROOT/'examples/verified_serial_receiver.glyph'
SPEC=ROOT/'examples/verified_serial_receiver_scenarios.json'

@unittest.skipUnless(YOSYS and ABC and CELLS.is_file(),'Yosys/ABC and bundled iCE40 library required')
class Ice40Tests(unittest.TestCase):
    def test_real_lut_ff_carry_mapping_arbitrary_reset_and_negative_controls(self):
        model=parse_compilation_model(SOURCE.read_text());spec=json.loads(SPEC.read_text())['components']
        _,rtl,ref,c=prepare_dense(model,'step',spec,strategy='structural',encoding='bfs-binary',
                                   initial_data='arbitrary',transition='request-mux',datapath='residual-mux')[0]
        net,r=synth_ice40(YOSYS,CELLS,rtl,ref,'arbitrary')
        self.assertGreater(r['lut4'],0);self.assertEqual(r['flip_flops'],12)
        proof=r['netlist_proof'];self.assertTrue(proof['proved']);self.assertTrue(proof['single_source_clock'])
        self.assertEqual(proof['initial_data'],'arbitrary')
        self.assertNotIn('initial Q = 0;',proof_library(CELLS)[0])
        bad=net.replace('.C(clk)', '.C(inputs[0])',1)
        self.assertNotEqual(bad,net)
        with self.assertRaisesRegex(Unsupported,'source clock'):sat_ice40(YOSYS,CELLS,bad,ref,'arbitrary')
        bad=re.sub(r"\.LUT_INIT\(16'h[0-9a-fA-F]+\)",".LUT_INIT(16'h0000)",net)
        self.assertNotEqual(bad,net)
        with self.assertRaises(Unsupported):sat_ice40(YOSYS,CELLS,bad,ref,'arbitrary')
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'cells.v';p.write_text(CELLS.read_text()+'\n// foreign library\n')
            with self.assertRaisesRegex(Unsupported,'differs from actual'):sat_ice40(YOSYS,p,net,ref,'arbitrary')

    def test_actual_fabric_cli_generate_and_verify(self):
        with tempfile.TemporaryDirectory() as d:
            q=Path(d);generic=q/'generic';fabric=q/'fabric'
            subprocess.run([sys.executable,'-m','glyph.verified_rtl_reset_cli',str(SOURCE),
                '--function','step','--contracts',str(SPEC),'--yosys',YOSYS,'--abc',ABC,
                '--initial-data','arbitrary','--strategy','structural','--encoding','dense',
                '--transition','request-mux','--datapath','source','--limit','2','--out-dir',str(generic)],
                check=True,capture_output=True,timeout=120)
            cmd=[sys.executable,'-m','glyph.verified_rtl_ice40_cli',str(SOURCE),'--yosys',YOSYS,'--cells',str(CELLS)]
            subprocess.run(cmd+['--portfolio',str(generic),'--out-dir',str(fabric)],check=True,capture_output=True,timeout=120)
            result=json.loads((fabric/'result.json').read_text())
            self.assertTrue(result['winner']['qualified']);self.assertTrue(result['winner']['netlist_proof']['proved'])
            subprocess.run(cmd+['--verify',str(fabric)],check=True,capture_output=True,timeout=120)
            p=fabric/'ice40-certificate.json';stamp=json.loads(p.read_text());stamp['netlist_sha256']='bad';p.write_text(json.dumps(stamp))
            r=subprocess.run(cmd+['--verify',str(fabric)],capture_output=True,timeout=120)
            self.assertEqual(r.returncode,2)
            self.assertIn(b'certificate mismatch',r.stderr)
