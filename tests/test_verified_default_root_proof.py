import unittest,tempfile
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_root_plan import mixed_source_hint
from glyph.verified_bit_portfolio import prepare
from glyph.verified_resident_dispatch import plan_bdd
ROOT=Path(__file__).resolve().parents[1]/'examples'
class DefaultRootProof(unittest.TestCase):
    def test_auto_admission_and_unchanged_specialists(self):
        cases=[
            ('verified_debounce_timer_composite.glyph','deb.pulse',['deb.stable','timer.b31'],True),
            ('verified_mixed_crc_timer_debounce.glyph','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],True),
            ('verified_debounce_queue_composite.glyph','deb.pulse',['deb.stable'],False),
            ('verified_mixed_alu_queue.glyph','q0.ack',['alu.word.p1.q15','q1.phase'],False),
            ('verified_gated_crc32_byte.glyph','p',['b0'],False),
            ('verified_wide_variable_pulse32.glyph','pulse',['word.p0.q0'],False),
        ]
        with Runtime() as rt:
            for name,pulse,fields,auto in cases:
                path=ROOT/name;m=parse_compilation_model(path.read_text(),str(path))
                self.assertEqual(mixed_source_hint(m,'step',pulse),auto)
                with Program(rt,path,'step',pulse,fields,'resident') as p:
                    self.assertEqual(p.source_proof_mode=='glyph.canonical-root-components-v1',auto)
                    if auto:
                        d,cert=plan_bdd(prepare(m,'step'),pulse,fields)
                        self.assertEqual((p._plan_bytes,p.projection),(d,cert['projection']))
                        with tempfile.TemporaryDirectory() as t:
                            b=Batch.runs(p.sample_bits,[(1,0),(99999999,0)]);buf=EventBuffer(10)
                            z=p.execute_into(123,b,buf);ref=z.final_state,buf.events()
                            pin=p.export_pinned_plan(Path(t)/'p')
                            with Program.from_pinned_plan(rt,path,'step',pulse,fields,Path(t)/'p',pin) as q:
                                z=q.execute_into(123,b,buf);self.assertEqual((z.final_state,buf.events()),ref)
    def test_cross_dependent_child_hint_does_not_admit(self):
        path=ROOT/'verified_mixed_crc_timer_debounce.glyph'
        s=path.read_text().replace('crc_step(s.crc,x.crc)','crc_step(s.crc,CrcInput(s.control.deb.stable))')
        m=parse_compilation_model(s,'dependent.glyph')
        self.assertFalse(mixed_source_hint(m,'step','control.deb.pulse'))

    def test_mismatch_fatal_not_fallback(self):
        from unittest.mock import patch
        from glyph.verified_region import Unsupported
        with Runtime() as rt,patch('glyph.verified_root_plan.compare_packed_diagnostics',side_effect=Unsupported('source BDD concrete diagnostic mismatch')):
            with self.assertRaisesRegex(ValueError,'independent concrete mismatch'):
                Program(rt,ROOT/'verified_mixed_crc_timer_debounce.glyph','step','control.deb.pulse',['crc.b15'])
