import unittest,json,copy
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import _components,render_reset,verify_reset
from glyph.verified_rtl_encoding import prepare_dense
from glyph.verified_region import Unsupported
ROOT=Path(__file__).resolve().parents[1]

def source(n):
 m=parse_compilation_model((ROOT/f'examples/{n}.glyph').read_text());s=json.loads((ROOT/f'examples/{n}_scenarios.json').read_text())['components'];return m,s

class PartitionOnlyTests(unittest.TestCase):
 def test_legacy_and_partition_only_exact_generated_bytes(self):
  for n,strategy in [('verified_fifo','memory-array'),('verified_block_store','memory-array'),('verified_multi_bank','memory-banks')]:
   m,s=source(n);g,d,base,rf,b=_components(m,'step',s,'structural');cache={};results=[]
   for legacy in (False,True):
    r,f,c=render_reset(base,rf,b,d,d.subsets[0],transition='request-mux',datapath=strategy,datapath_cache=cache,legacy_memory_tree=legacy)
    c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function='step',strategy='structural');results.append((r,f,c));self.assertEqual(verify_reset(m,c,r,f),c)
   r,f,c=results[0];rr,ff,cc=results[1];self.assertEqual((r,f),(rr,ff));self.assertEqual(c['memory_witness'],cc['memory_witness']);self.assertEqual(len(cache),2)
   self.assertEqual(c['datapath_witness']['mode'],'reachable_residual_partition_v1');self.assertEqual(cc['datapath_witness']['mode'],'reachable_residual_mux_v1')
   self.assertEqual(c['datapath_witness']['outputs'],[{k:v for k,v in o.items() if k!='tree'} for o in cc['datapath_witness']['outputs']])
   malformed=copy.deepcopy(c);malformed['datapath_witness']='invalid'
   with self.assertRaises(Unsupported):verify_reset(m,malformed,r,f)
   bad=copy.deepcopy(c);bad['datapath_witness']['outputs'][0]['groups'][0][1].append(0)
   with self.assertRaises(Unsupported):verify_reset(m,bad,r,f)
 def test_dense_legacy_compatible_and_raw(self):
  m,s=source('verified_circular_store');res=[]
  for legacy in (False,True):
   _,r,f,c=prepare_dense(m,'step',s,encoding='lex-gray',transition='request-mux',initial_data='equal-data',datapath='memory-array',legacy_memory_tree=legacy)[0];self.assertEqual(verify_reset(m,c,r,f),c);res.append((r,f,c))
  self.assertEqual(res[0][:2],res[1][:2]);self.assertEqual(res[0][2]['memory_witness'],res[1][2]['memory_witness'])
