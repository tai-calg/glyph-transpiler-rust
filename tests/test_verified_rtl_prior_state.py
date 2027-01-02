"""Do not let proof optimization equate independent unconstrained FFs."""
import os,shutil,unittest
from glyph.verified_region import Unsupported
from glyph.verified_rtl_reset import sat_reset
from glyph.verified_rtl_compact import sat_compact
from glyph.verified_rtl import sat_verify
YOSYS=os.environ.get('GLYPH_YOSYS') or shutil.which('yosys')
CORE='''
reg a,b,qa,qb;
always @(posedge clk) begin a<=data;b<=data;qa<=a;qb<=b;end
assign mismatch=(a!=b)||(qa!=qb);
'''
# identical D signals do NOT imply identical prior Q. A one-cycle sync
# without loading qa/qb cannot make them equal from independent initial a/b.
RESET='''module glyph_reset_miter(input wire clk,data,output wire mismatch,valid_code,equal_data,sync,expected_valid);
'''+CORE+'''assign valid_code=1;assign expected_valid=1;assign sync=1;assign equal_data=!mismatch;
endmodule'''
LOAD='''module glyph_clock_miter(input wire clk,data,load,output wire mismatch);
'''+CORE+'endmodule'
COMPACT='''module glyph_compact_miter(input wire clk,data,load,output wire mismatch,valid_code,legal,hold_error,load_valid_error);
'''+CORE+'''assign valid_code=1;assign legal=1;assign hold_error=0;assign load_valid_error=0;
endmodule'''
@unittest.skipUnless(YOSYS,'Yosys required')
class PriorStateTests(unittest.TestCase):
 def test_arbitrary_reset_false_equivalence_rejected(self):
  with self.assertRaisesRegex(Unsupported,'reset_base proof failed'):sat_reset(YOSYS,'',RESET,'arbitrary')
  self.assertTrue(sat_reset(YOSYS,'',RESET,'equal-data')['proved'])
 def test_full_load_false_equivalence_rejected(self):
  with self.assertRaisesRegex(Unsupported,'load_base failed'):sat_verify(YOSYS,'',LOAD,sequential=True,combinational=False)
 def test_compact_valid_load_false_equivalence_rejected(self):
  with self.assertRaisesRegex(Unsupported,'valid_load_base'):sat_compact(YOSYS,'',COMPACT)
