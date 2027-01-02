import json,os,shutil,unittest
from pathlib import Path
from glyph.verified_rtl_fabric_auto import eligible,rank,synth_auto
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components,render_reset,verify_reset
from scripts.generate_verified_block_store import generate
ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=Path(os.environ.get('GLYPH_ICE40_CELLS') or '/absent')

def fixture(offset):
 m=parse_compilation_model(generate(4,8,offset));s={'control':{'backend':'finite','queries':[]},'data':{'backend':'rtl','queries':[]}};g,d,b,ref,bc=_components(m,'step',s,'structural');r,f,c=render_reset(b,ref,bc,d,d.subsets[0],datapath='memory-array',transition='request-mux');c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural');assert verify_reset(m,c,r,f)==c;return c,r,f,{'fields':[['data',f'q{i}'] for i in range(8)]}
class FabricAutoTests(unittest.TestCase):
 def test_explicit_objective_and_budget(self):
  a={'fabric':'a','metrics':dict(lut4=3,flip_flops=8,carry=0,bram=0,physical_rows_used=0)};b={'fabric':'b','metrics':dict(lut4=5,flip_flops=2,carry=0,bram=1,physical_rows_used=4)}
  self.assertLess(rank(a,'lut'),rank(b,'lut'));self.assertLess(rank(b,'ff'),rank(a,'ff'))
  c,r,f,o=fixture(0);self.assertEqual(eligible(c,0)[0],['ice40']);self.assertEqual(eligible(c,1)[0],['ice40','ice40-bram-versioned-packed','ice40-bram-versioned-row'])
  with self.assertRaises(ValueError):synth_auto('',None,None,c,r,f,o,budget=-1,objective='lut')
  with self.assertRaises(ValueError):synth_auto('',None,None,c,r,f,o,budget=1,objective='invalid')
 @unittest.skipUnless(YOSYS and CELLS.is_file(),'Yosys iCE40 required')
 def test_actual_portfolio_filters_packed_collision(self):
  c,r,f,o=fixture(1);(_,_,_,p),portfolio,artifacts=synth_auto(YOSYS,None,CELLS,c,r,f,o,budget=1,objective='lut')
  self.assertEqual(set(artifacts),{'ice40','ice40-bram-row'});self.assertTrue(all(x['source_and_mapped_proof'] for x in portfolio['accepted']))
  self.assertEqual(portfolio['rejected'][0]['fabric'],'ice40-bram');self.assertIn('physical-row collision',portfolio['rejected'][0]['reason'])
  self.assertEqual(portfolio['selected'],'ice40-bram-row');self.assertTrue(p['netlist_proof']['physical_row_collision_free'])
