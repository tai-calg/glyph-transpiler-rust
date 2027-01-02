import copy,unittest
from glyph.verified_rtl_timing_cli import selection
from glyph.verified_region import Unsupported
class TimingRank(unittest.TestCase):
    def test_robust_median_and_resource_tie_break(self):
        q={'accepted':[{'strategy':'a','lut4':2,'flip_flops':2,'carry':1,'actual_netlist_sha256':'A'},
                       {'strategy':'b','lut4':3,'flip_flops':2,'carry':1,'actual_netlist_sha256':'B'}]}
        r={'summary':{'a':{'min_mhz':50,'median_mhz':110},'b':{'min_mhz':90,'median_mhz':100}},'source_portfolio_sha256':'P','timing_constraint_mhz':100}
        self.assertEqual(selection(q,r,'robust-fmax',5)['selected'],'b')
        self.assertEqual(selection(q,r,'median-fmax',5)['selected'],'a')
        r['summary']['a']={'min_mhz':90,'median_mhz':100}
        self.assertEqual(selection(q,r,'robust-fmax',5)['selected'],'a')
        bad=copy.deepcopy(r);bad['summary'].pop('a')
        with self.assertRaises(Unsupported):selection(q,bad,'robust-fmax',5)
        with self.assertRaises(ValueError):selection(q,r,'invented',5)
