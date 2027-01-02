import json,os,shutil,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components,render_reset,verify_reset
from glyph.verified_rtl_bram import block_rtl,synth_bram,require_row_layout
from glyph.verified_region import Unsupported
from scripts.generate_verified_block_store import generate
ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=Path(os.environ.get('GLYPH_ICE40_CELLS') or '/absent')

def source():
 m=parse_compilation_model(generate(4,8,1));spec={'control':{'backend':'finite','queries':[]},'data':{'backend':'rtl','queries':[]}};g,dom,base,ref,b=_components(m,'step',spec,'structural');r,f,c=render_reset(base,ref,b,dom,dom.subsets[0],transition='request-mux',datapath='memory-array');c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural');obs={'fields':[['data',f'q{i}'] for i in range(8)]};assert verify_reset(m,c,r,f)==c;return c,r,f,obs
class RowLayoutTests(unittest.TestCase):
 def test_explicit_layout_source_and_guards(self):
  c,r,f,obs=source();pad=block_rtl(c,r,obs,layout='row')
  self.assertIn('mem_words [0:7]',pad);self.assertIn("mem_words[{mem_write_address,1'b0}]",pad);self.assertIn("mem_words[{mem_read_port_address,1'b0}]",pad)
  self.assertIn('mem_words[6][7]',pad);self.assertNotIn('mem_words[3][7]',pad)
  with self.assertRaises(Unsupported):block_rtl(c,r.replace('mem_words[0][0]','1\'b0',1),obs,layout='row')
  with self.assertRaises(Unsupported):block_rtl(c,r,obs,layout='bogus')
 @unittest.skipUnless(YOSYS and CELLS.is_file(),'Yosys with iCE40 library required')
 def test_actual_row_placement_repair_without_changing_source(self):
  c,r,f,obs=source();_,_,_,packed=synth_bram(YOSYS,CELLS,c,r,f,obs);_,_,_,row=synth_bram(YOSYS,CELLS,c,r,f,obs,layout='row')
  self.assertTrue(packed['netlist_proof']['proved']);self.assertTrue(packed['netlist_proof']['logical_same_word_collision_free']);self.assertFalse(packed['netlist_proof']['physical_row_collision_free'])
  with self.assertRaisesRegex(Unsupported,'row-spaced'):require_row_layout(packed['netlist_proof'])
  self.assertTrue(row['netlist_proof']['proved']);self.assertTrue(row['netlist_proof']['physical_row_collision_free']);self.assertEqual(row['bram'],1);self.assertEqual(row['fabric'],'ice40-bram-row')
  require_row_layout(row['netlist_proof']);self.assertEqual(len(set(x[0] for x in row['netlist_proof']['relation']['locations'])),4)
