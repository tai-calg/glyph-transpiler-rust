import copy,json,os,shutil,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_region import Unsupported
from glyph.verified_rtl_reset import _components,render_reset,verify_reset,sat_reset,synth_reset
from glyph.verified_rtl_observed import synth_projected
from glyph.verified_rtl_memory_masked import detect_masked
ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys');ABC=os.environ.get('GLYPH_ABC') or shutil.which('yosys-abc');CELLS=Path(os.environ.get('GLYPH_ICE40_CELLS') or '/absent')

def candidate():
 m=parse_compilation_model((ROOT/'examples/verified_masked_store.glyph').read_text());s=json.loads((ROOT/'examples/verified_masked_store_scenarios.json').read_text())['components'];g,d,b,r,c0=_components(m,'step',s,'structural');rtl,ref,c=render_reset(b,r,c0,d,d.subsets[0],transition='request-mux',datapath='memory-masked');c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural');o=json.loads((ROOT/'examples/verified_masked_store_observation.json').read_text());return m,rtl,ref,c,o
class MaskedMemoryTests(unittest.TestCase):
 def test_partial_masks_and_mutation(self):
  m,rtl,ref,c,o=candidate();w=c['memory_witness'];self.assertEqual((w['depth'],w['width']),(4,8));self.assertEqual(len(set(w['lane_enable_qualified_masks'])),2);self.assertEqual(verify_reset(m,c,rtl,ref),c)
  b=c['base_certificate'];others=tuple(i for i,p in enumerate(b['state_leaves']) if p[0]!=c['root']);ip=tuple(i for i,p in enumerate(b['input_leaves']) if p[0]==c['root_input_field']);bad=copy.deepcopy(c['datapath_witness']);first=w['words'][0]['state_bits'][0];second=w['words'][1]['state_bits'][0];by={z['source_bit']:z for z in bad['outputs']}
  # Swap lane's two write enable masks, leaving read target ordering unchanged.
  g1=by[first]['groups'];g2=by[second]['groups'];i1=next(i for i,(_,pol) in enumerate(g1) if pol!=[1<<first]);i2=next(i for i,(_,pol) in enumerate(g2) if pol!=[1<<second]);m1,m2=g1[i1][0],g2[i2][0]
  for g,old,new in [(g1,m1,m2),(g2,m2,m1)]:
   index=next(i for i,(ms,_) in enumerate(g) if ms==old);g[index]=(new,g[index][1]);other=1-index;g[other]=(hex(int(w['qualified_control_rows'],16)^int(new,16)),g[other][1])
  with self.assertRaisesRegex(Unsupported,'different words'):detect_masked(bad,b['state_width'],b['input_width'],others,ip,c['root_compact_width']+len(ip))
 @unittest.skipUnless(YOSYS and ABC and CELLS.is_file(),'Yosys/ABC/iCE40 required')
 def test_real_source_and_mapped_mask_behavior(self):
  m,r,f,c,o=candidate();self.assertTrue(sat_reset(YOSYS,r,f,'equal-data')['proved']);_,p=synth_reset(YOSYS,ABC,r,f,'equal-data');self.assertTrue(p['netlist_proof']['proved']);_,_,_,p=synth_projected(YOSYS,ABC,CELLS,c,r,f,o,'ice40');self.assertTrue(p['netlist_proof']['proved'])
  bad=r.replace('mem_write_enable && mem_lane_enable[0]','mem_write_enable',1);self.assertNotEqual(bad,r)
  with self.assertRaisesRegex(Unsupported,'reset_induction'):sat_reset(YOSYS,bad,f,'equal-data')
