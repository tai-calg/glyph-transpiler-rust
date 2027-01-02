import json,os,re,shutil,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components,render_reset,verify_reset,sat_reset
from glyph.verified_rtl_observed import projected_reference
from glyph.verified_region import Unsupported
from glyph.verified_rtl_bram_replicated import FABRIC_VERSIONED,admit,derive,prove,synth,replicated_rtl
from glyph.verified_rtl_fabric_auto import eligible
ROOT=Path(__file__).resolve().parents[1];YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys');CELLS=Path(os.environ.get('GLYPH_ICE40_CELLS') or '/absent')

def candidate():
 p=ROOT/'examples/verified_dual_read_collision_store';m=parse_compilation_model(p.with_suffix('.glyph').read_text());s=json.loads(p.with_name(p.name+'_scenarios.json').read_text())['components'];g,d,b,r,c0=_components(m,'step',s,'structural');rtl,ref,c=render_reset(b,r,c0,d,d.subsets[0],transition='request-mux',datapath='memory-banks');c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural');verify_reset(m,c,rtl,ref);return c,rtl,ref,json.loads(p.with_name(p.name+'_observation.json').read_text())
class VersionedReplicasTests(unittest.TestCase):
 def test_source_collision_and_resource_admission(self):
  c,r,f,o=candidate();self.assertRaisesRegex(Unsupported,'same-word',admit,c);self.assertEqual(admit(c,versioned=True)[1],2);self.assertEqual(eligible(c,1)[0],['ice40']);self.assertEqual(eligible(c,2)[0],['ice40',FABRIC_VERSIONED])
 @unittest.skipUnless(YOSYS and CELLS.is_file(),'actual Yosys/iCE40 required')
 def test_active_only_relation_and_actual_mutation(self):
  c,r,f,o=candidate();rs=replicated_rtl(c,r,o,versioned=True,proof=True);bad=rs.replace('bank_0_version[bank_0_write_address]<=!bank_0_version[bank_0_write_address]','bank_0_version[bank_0_write_address]<=bank_0_version[bank_0_write_address]');self.assertNotEqual(rs,bad)
  with self.assertRaisesRegex(Unsupported,'reset_induction'):sat_reset(YOSYS,bad,projected_reference(c,f,o),'equal-data')
  _,net,_,res=synth(YOSYS,CELLS,c,r,f,o,versioned=True);p=res['netlist_proof'];self.assertTrue(p['proved'] and p['physical_row_collision_free'] and p['active_slots_only']);self.assertEqual(res['bram'],2);self.assertIn('coherent_active_incoherent_inactive_prior_witness',[z['case'] for z in p['cases']]);self.assertEqual([x['depth'] for x in p['relation']['replicas']],[8,8])
  bad,n=re.subn(r'\.WCLKE\([^)]*\)',".WCLKE(1'b0)",net,count=1);self.assertEqual(n,1);derive(YOSYS,CELLS,bad,c,o,versioned=True)
  with self.assertRaisesRegex(Unsupported,'replicated proof (base|induction)'):prove(YOSYS,CELLS,bad,c,f,o,versioned=True)
