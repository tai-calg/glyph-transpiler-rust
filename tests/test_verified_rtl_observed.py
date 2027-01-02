import json,os,re,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_encoding import prepare_dense
from glyph.verified_rtl_observed import observe_indices,projected_rtl,synth_projected,prove_projected,Unsupported

ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
ABC=os.environ.get('GLYPH_ABC') or shutil.which('yosys-abc')
CELLS=Path(os.environ.get('GLYPH_ICE40_CELLS') or
           (str(Path(YOSYS).resolve().parent.parent/'share/yosys/ice40/cells_sim.v') if YOSYS else '/absent'))
SOURCE=ROOT/'examples/verified_circular_store.glyph'
SPEC=ROOT/'examples/verified_circular_store_scenarios.json'
OBS=ROOT/'examples/verified_circular_store_observation.json'

def candidate():
    m=parse_compilation_model(SOURCE.read_text());s=json.loads(SPEC.read_text())['components']
    _,r,f,c=prepare_dense(m,'step',s,strategy='structural',encoding='bfs-gray',initial_data='equal-data',
                           datapath='memory-array',transition='request-mux')[0]
    return r,f,c

class ObservedTests(unittest.TestCase):
    def test_explicit_leaf_contract(self):
        r,f,c=candidate();valid=json.loads(OBS.read_text())
        self.assertEqual(observe_indices(c,valid),(12,13,14,15))
        self.assertEqual(observe_indices(c,{'fields':list(reversed(valid['fields']))}),(15,14,13,12))
        for x in ({'fields':[]},{'fields':[valid['fields'][0]]*2},{'fields':[['data','unknown']]},{'fields':['data.z0']},{'fields':valid['fields'],'drop':True}):
            with self.assertRaises(Unsupported):observe_indices(c,x)
        rtl=projected_rtl(c,r,valid)
        self.assertIn('output wire [3:0] observed',rtl)
        self.assertNotIn('proof_state',rtl)
        self.assertIn('proof_state',projected_rtl(c,r,valid,proof=True))

    @unittest.skipUnless(YOSYS and ABC,'Yosys/ABC required')
    def test_actual_generic_projection_and_wrong_output(self):
        r,f,c=candidate();contract=json.loads(OBS.read_text())
        rtl,net,ref,res=synth_projected(YOSYS,ABC,None,c,r,f,contract,'generic')
        self.assertTrue(res['rtl_proof']['proved']);self.assertTrue(res['netlist_proof']['proved'])
        self.assertEqual(res['observed_width'],4);self.assertEqual(res['source_width'],19)
        self.assertIn('u.mem_words[0]',res['netlist_proof']['relation']['witness_wires'])
        # Maintain actual hidden state, change only externally visible bit.
        bad=re.sub(r'(?<![\w.])observed(?![\w.])','old_observed',net)
        bad=bad.replace('module glyph_observed(clk, inputs, old_observed, valid_code);',
                        'module glyph_observed(clk, inputs, observed, valid_code);')
        bad=bad.replace('output [3:0] old_observed;','wire [3:0] old_observed;')
        # Some Yosys versions repeat wire declaration after output.
        bad=bad.replace('wire [3:0] old_observed;\n  wire [3:0] old_observed;','wire [3:0] old_observed;')
        bad=bad.replace('endmodule','  output [3:0] observed; assign observed=old_observed ^ 4\'b1;\nendmodule')
        with self.assertRaises(Unsupported):prove_projected(YOSYS,bad,c,f,contract,'generic')
        bad=net.replace('u.mem_words[0]','u.hidden_word0')
        with self.assertRaisesRegex(Unsupported,'witness missing'):prove_projected(YOSYS,bad,c,f,contract,'generic')

    @unittest.skipUnless(YOSYS and ABC and CELLS.is_file(),'Yosys and iCE40 cells required')
    def test_actual_projection_cli_ice40(self):
        with tempfile.TemporaryDirectory() as d:
            q=Path(d);full=q/'full';obs=q/'observed';full.mkdir()
            r,f,c=candidate()
            (full/'impl.sv').write_text(r);(full/'ref.sv').write_text(f)
            (full/'certificate.json').write_text(json.dumps(c))
            cmd=[sys.executable,'-m','glyph.verified_rtl_observed_cli',str(SOURCE),'--yosys',YOSYS,'--cells',str(CELLS)]
            subprocess.run(cmd+['--candidate',str(full),'--observe',str(OBS),'--out-dir',str(obs),'--fabric','ice40'],check=True,capture_output=True,timeout=120)
            b=json.loads((obs/'result.json').read_text());self.assertTrue(b['netlist_proof']['proved'])
            subprocess.run(cmd+['--verify',str(obs)],check=True,capture_output=True,timeout=120)
            p=obs/'observation.json';x=json.loads(p.read_text());x['fields'].reverse();p.write_text(json.dumps(x))
            r=subprocess.run(cmd+['--verify',str(obs)],capture_output=True,timeout=120)
            self.assertEqual(r.returncode,2);self.assertIn(b'artifact mismatch',r.stderr)
