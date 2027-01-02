import copy,json,os,re,shutil,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components,render_reset,verify_reset
from glyph.verified_region import Unsupported
from glyph.verified_rtl_bram_replicated import FABRIC,admit,derive,prove,synth
from glyph.verified_rtl_fabric_auto import eligible
ROOT=Path(__file__).resolve().parents[1];YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys');CELLS=Path(os.environ.get('GLYPH_ICE40_CELLS') or '/absent')

def candidate():
 p=ROOT/'examples/verified_dual_read_store';m=parse_compilation_model(p.with_suffix('.glyph').read_text());s=json.loads(p.with_name(p.name+'_scenarios.json').read_text())['components'];g,d,b,r,c0=_components(m,'step',s,'structural');rtl,ref,c=render_reset(b,r,c0,d,d.subsets[0],transition='request-mux',datapath='memory-banks');c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural');verify_reset(m,c,rtl,ref);return c,rtl,ref,json.loads(p.with_name(p.name+'_observation.json').read_text())
class ReplicatedBRAMTests(unittest.TestCase):
 def test_source_and_budget(self):
  c,r,f,o=candidate();self.assertEqual(admit(c)[1],2);self.assertEqual(eligible(c,1)[0],['ice40']);self.assertEqual(eligible(c,2)[0],['ice40',FABRIC]);bad=copy.deepcopy(c);bad['initial_data']='arbitrary';self.assertRaises(Unsupported,admit,bad)
  bad=copy.deepcopy(c);b=bad['memory_witness']['banks'][0];b['read_ports'][0]['reads'][0]['read_enable_qualified_mask']=b['words'][0]['write_enable_qualified_mask'];self.assertRaisesRegex(Unsupported,'same-word',admit,bad)
 @unittest.skipUnless(YOSYS and CELLS.is_file(),'actual Yosys/iCE40 required')
 def test_actual_coherence_and_negative(self):
  c,r,f,o=candidate();_,net,_,res=synth(YOSYS,CELLS,c,r,f,o);p=res['netlist_proof'];self.assertEqual(res['bram'],2);self.assertTrue(p['proved'] and p['physical_row_collision_free'] and p['replica_coherence_inductively_proved']);self.assertEqual(len(p['relation']['replicas']),2);self.assertIn('arbitrary_incoherent_prior_witness',[z['case'] for z in p['cases']])
  # Disable a real replica's writes, leaving address/data/read aliases intact.
  bad,n=re.subn(r'\.WCLKE\([^)]*\)',".WCLKE(1'b0)",net,count=1);self.assertEqual(n,1);self.assertNotEqual(bad,net);derive(YOSYS,CELLS,bad,c,o)
  with self.assertRaisesRegex(Unsupported,'replicated proof (base|induction)'):prove(YOSYS,CELLS,bad,c,f,o)
