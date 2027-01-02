import unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_modular_dag_probe import probe
from glyph.verified_bit_portfolio import prepare
from glyph.verified_resident_modular import plan
from glyph.verified_region import Unsupported
ROOT=Path(__file__).resolve().parents[1]/'examples'
class ModularDAGProbe(unittest.TestCase):
    def test_all_cofactors_match_canonical_proof(self):
        raw=(ROOT/'verified_wide_variable_pulse32.glyph').read_text()
        pred='&'.join('s.word.p0.q'+str(i) for i in range(16))
        part='Part('+','.join('false' for _ in range(16))+')'
        reset=raw.replace(f'x.keep >> State(s.word,(x.marker&({pred})))',
            f'(x.keep&x.sel) >> State(x.arg,(x.marker&({pred})))\n  x.keep >> State(Word({part},{part}),(x.marker&({pred})))')
        for source in (raw,reset,raw.replace(pred,'!s.word.p0.q0'),reset.replace(pred,'s.word.p0.q0')):
            m=parse_compilation_model(source,'probe.glyph');d=probe(m,'step','pulse');_,p=plan(prepare(m,'step'),'pulse',['word.p0.q0'])
            for k in ('word_positions','operand_positions','key_positions'):self.assertEqual(d[k],p[k])
            self.assertEqual(len(d['input_cases']),len(p['input_cases']))
            for a,b in zip(d['input_cases'],p['input_cases']):self.assertEqual(a,{k:b[k] for k in a})
    def test_near_shapes_reject(self):
        raw=(ROOT/'verified_wide_variable_pulse32.glyph').read_text()
        for source in (raw.replace('s.word.p0.q0&s.word.p0.q1','s.word.p0.q0|s.word.p0.q1'),raw.replace('State(aword(s.word,x.arg),','State(sword(s.word,s.word),'),raw.replace('State(s.word,','State(s.word,',1).replace('x.marker&','s.pulse&',1)):
            m=parse_compilation_model(source,'bad.glyph')
            with self.assertRaises(Unsupported):probe(m,'step','pulse')
