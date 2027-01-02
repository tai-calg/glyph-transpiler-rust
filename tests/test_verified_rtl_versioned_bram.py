import json,os,shutil,unittest,re
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components,render_reset,verify_reset,sat_reset
from glyph.verified_rtl_bram import block_rtl,synth_bram,require_row_layout,derive_relation,prove_bram
from glyph.verified_rtl_observed import projected_reference
from glyph.verified_region import Unsupported
from scripts.generate_verified_block_store import generate
ROOT=Path(__file__).resolve().parents[1]
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CELLS=Path(os.environ.get('GLYPH_ICE40_CELLS') or '/absent')

def candidate():
 m=parse_compilation_model(generate(4,8,0));spec={'control':{'backend':'finite','queries':[]},'data':{'backend':'rtl','queries':[]}};g,dom,base,ref,b=_components(m,'step',spec,'structural');r,f,c=render_reset(base,ref,b,dom,dom.subsets[0],transition='request-mux',datapath='memory-array');c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural');obs={'fields':[['data',f'q{i}'] for i in range(8)]};assert verify_reset(m,c,r,f)==c;return c,r,f,obs
class VersionedBRAMTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.c,cls.r,cls.f,cls.obs=candidate()
 def test_same_address_legacy_rejects_versioned_admits(self):
  c,r,f,o=self.c,self.r,self.f,self.obs
  for layout in ('packed','row'):
   with self.assertRaisesRegex(Unsupported,'same-word collision'):block_rtl(c,r,o,layout=layout)
  v=block_rtl(c,r,o,layout='versioned-row');self.assertIn('mem_words [0:15]',v);self.assertIn('logic [3:0] mem_version;',v);self.assertIn('mem_version[mem_write_address]<=!mem_version[mem_write_address]',v)
  self.assertIn("mem_words[{mem_versioned_write_address,1'b0}]",v)
 @unittest.skipUnless(YOSYS and CELLS.is_file(),'Yosys iCE40 required')
 def test_actual_versioned_collision_proof_and_mutations(self):
  c,r,f,o=self.c,self.r,self.f,self.obs
  proof=block_rtl(c,r,o,proof=True,layout='versioned-row');ref=projected_reference(c,f,o)
  self.assertTrue(sat_reset(YOSYS,proof,ref,'equal-data')['proved'])
  bad=proof.replace('mem_version[mem_write_address]<=!mem_version[mem_write_address]','mem_version[mem_write_address]<=mem_version[mem_write_address]');self.assertNotEqual(proof,bad)
  with self.assertRaisesRegex(Unsupported,'reset_induction'):sat_reset(YOSYS,bad,ref,'equal-data')
  # Wrong logical data slot read is detected even under equal logical initial state.
  bad=proof.replace('mem_read_port_address,mem_version[mem_read_port_address]','mem_read_port_address,!mem_version[mem_read_port_address]');self.assertNotEqual(proof,bad)
  with self.assertRaisesRegex(Unsupported,'reset_induction'):sat_reset(YOSYS,bad,ref,'equal-data')
  _,net,_,p=synth_bram(YOSYS,CELLS,c,r,f,o,layout='versioned-row');self.assertEqual(p['bram'],1);q=p['netlist_proof'];self.assertTrue(q['proved']);self.assertTrue(q['source_logical_collision_possible']);self.assertTrue(q['physical_slot_collision_free']);self.assertTrue(q['physical_row_collision_free']);require_row_layout(q);self.assertEqual(q['relation']['depth'],8);self.assertEqual(q['relation']['logical_depth'],4)

  # Actual mapped corruption, not a checksum-only negative: wire the
  # read-slot selector to the write address and prove source refinement.
  read_slot=re.search(r'\.RADDR\(\{[^\n]*,\s*([^,{}]+)\s*\}\)',net)
  self.assertIsNotNone(read_slot)
  bad,n=re.subn(r'(\.WADDR\(\{[^\n]*,\s*)([^,{}]+)(\s*\}\))',
                lambda m:m[1]+read_slot[1]+m[3],net,count=1)
  self.assertEqual(n,1);self.assertNotEqual(bad,net)
  self.assertEqual(derive_relation(YOSYS,CELLS,bad,c,o,layout='versioned-row')['depth'],8)
  with self.assertRaisesRegex(Unsupported,'block proof (base|induction|physical_slot)'):
   prove_bram(YOSYS,CELLS,bad,c,f,o,layout='versioned-row')
