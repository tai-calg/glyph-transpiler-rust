import json,os,shutil,unittest
from pathlib import Path
from glyph.verified_rtl_bram import versioned_packing_bit,_swap_slot_bit,block_rtl,synth_bram,require_versioned_packed
from glyph.verified_region import Unsupported
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components,render_reset,verify_reset
from scripts.generate_verified_block_store import generate
ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=Path(os.environ.get('GLYPH_ICE40_CELLS') or '/absent')

def candidate(src,spec):
 m=parse_compilation_model(src);g,dom,base,ref,b=_components(m,'step',spec,'structural');r,f,c=render_reset(base,ref,b,dom,dom.subsets[0],transition='request-mux',datapath='memory-array');c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural');assert verify_reset(m,c,r,f)==c;return c,r,f
class VersionedPackedTests(unittest.TestCase):
 def test_source_conflict_graph_and_permutation(self):
  w={'depth':4,'address_width':2,'words':[{'write_enable_qualified_mask':hex(1<<i)} for i in range(4)],'reads':[{'read_enable_qualified_mask':hex(1<<(i^1))} for i in range(4)]}
  self.assertEqual(versioned_packing_bit(w),1)
  for k in (0,1):self.assertEqual(set(_swap_slot_bit(i,k) for i in range(8)),set(range(8)))
  c,r,f=candidate((ROOT/'examples/verified_fifo.glyph').read_text(),json.loads((ROOT/'examples/verified_fifo_scenarios.json').read_text())['components']);o=json.loads((ROOT/'examples/verified_fifo_observation.json').read_text())
  with self.assertRaisesRegex(Unsupported,'no source-qualified'):block_rtl(c,r,o,layout='versioned-packed')
 @unittest.skipUnless(YOSYS and CELLS.is_file(),'Yosys iCE40 required')
 def test_actual_half_row_capacity_for_same_address_only(self):
  c,r,f=candidate(generate(4,8,0),{'control':{'backend':'finite','queries':[]},'data':{'backend':'rtl','queries':[]}});o={'fields':[['data',f'q{i}'] for i in range(8)]}
  self.assertEqual(versioned_packing_bit(c['memory_witness']),0)
  src,net,ref,p=synth_bram(YOSYS,CELLS,c,r,f,o,layout='versioned-packed');q=p['netlist_proof'];self.assertTrue(q['proved'] and q['physical_row_collision_free'] and q['physical_slot_collision_free']);self.assertTrue(q['source_logical_collision_possible']);self.assertEqual(p['bram'],1)
  require_versioned_packed(q,c);self.assertEqual(len(set(x[0] for x in q['relation']['locations'])),4)
  self.assertIn('mem_words [0:7]',src)
