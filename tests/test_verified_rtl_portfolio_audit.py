import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from glyph.verified_rtl_observed_cli import verify_portfolio
from glyph.verified_rtl_fabric_auto import eligible
from glyph.verified_rtl import digest
from glyph.verified_region import Unsupported

class PortfolioAuditTests(unittest.TestCase):
 def test_actual_count_rank_source_and_completeness_checks(self):
  w={'mode':'qualified_single_bank_read_first_v1','width':8,'depth':2,'address_width':1,
     'words':[{'write_enable_qualified_mask':'0x3'},{'write_enable_qualified_mask':'0xc'}],
     'reads':[{'read_enable_qualified_mask':'0x5'},{'read_enable_qualified_mask':'0xa'}]}
  c={'memory_witness':w};winner='ice40-bram-versioned-row';other='ice40';attempts,pre=eligible(c,1);self.assertEqual(attempts,[other,winner])
  def checked(fabric):return {'certificate':c,'contract':{'fields':[['data','q']]},'full':'full','full_ref':'ref','net':'net'+fabric,'fabric':fabric,'proof':{'physical_row_collision_free':True}}
  top=checked(winner);baseline=checked(other)
  counts={winner:dict(lut4=6,flip_flops=2,carry=0,bram=1,physical_rows_used=4),other:dict(lut4=10,flip_flops=20,carry=0,bram=0,physical_rows_used=0)}
  rows=[{'fabric':n,'metrics':counts[n],'elapsed_ms':10,'actual_netlist_sha256':digest('net'+n),'source_and_mapped_proof':True} for n in attempts]
  p={'mode':'qualified_ice40_resource_portfolio_v1','objective':'lut','bram_budget':1,'selected':winner,'accepted':rows,'rejected':[],'source_precluded':pre,'scope':'test'}
  with tempfile.TemporaryDirectory() as td:
   d=Path(td);a=d/'portfolio'/winner;a.mkdir(parents=True)
   for n in ('source-certificate.json','certificate.json','observation.json','full.sv','full-ref.sv','impl.sv','ref.sv','netlist.v'):
    (d/n).write_text(n);(a/n).write_text(n)
   with patch('glyph.verified_rtl_observed_cli.verify_artifact',return_value=baseline),patch('glyph.verified_rtl_observed_cli.audited_metrics',side_effect=lambda ck,*_:counts[ck['fabric']]):
    def run(x):
     (d/'portfolio.json').write_text(json.dumps(x));return verify_portfolio(None,d,None,None,top)
    self.assertEqual(run(p)['selected'],winner)
    bad=copy.deepcopy(p);bad['accepted'][0]['metrics']['lut4']=0
    with self.assertRaisesRegex(Unsupported,'actual resource/hash'):run(bad)
    bad=copy.deepcopy(p);bad['selected']=other
    with self.assertRaisesRegex(Unsupported,'selection mismatch'):run(bad)
    bad=copy.deepcopy(p);bad['accepted'].pop(0)
    with self.assertRaisesRegex(Unsupported,'incomplete'):run(bad)
    bad=copy.deepcopy(p);bad['source_precluded']={}
    with self.assertRaisesRegex(Unsupported,'source-admission'):run(bad)
    (a/'netlist.v').write_text('different')
    with self.assertRaisesRegex(Unsupported,'differs from delivered'):run(p)
