"""実験用Rust出力を元の逐次関数と同一バイナリで比較する。"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from experiments.machine_rust import emit
from experiments.repeated_machine import SOURCE
from glyph import compile_source


class MachineRustTests(unittest.TestCase):
    def test_original_is_preserved(self):
        source = ">step(s:U,e:B):U=s\n"
        self.assertEqual(emit(source), (compile_source(source), False))

    def test_fixed_point_requires_one_more_step(self):
        # 2周期の遷移は2回と4回が等しいが、3回は異なるため打ち切れない。
        toggle = ">step(s:B,e:B):B=!s\n"
        text, enabled = emit(toggle)
        self.assertTrue(enabled)
        self.assertNotIn("n.min(", text)
        self.assertIn("n.min(1u64)", emit(">step(s:B,e:B):B=e\n")[0])

    def test_width(self):
        text, enabled = emit(SOURCE, bits=64)
        self.assertTrue(enabled)
        self.assertIn("[u16; 640]", text)
        self.assertNotIn("1u64 << 64", text)

    @unittest.skipUnless(shutil.which("rustc"), "rustc required")
    def test_native_saturation(self):
        # 8状態・2入力の全組合せ。飽和点の前後と生成表の上限を照合する。
        from experiments.bench_history import saturation
        glyph, harness = saturation()
        rust, enabled = emit(glyph)
        self.assertTrue(enabled)
        self.assertIn("n.min(8u64)", rust)
        test = harness[harness.index("fn direct"):harness.index("type Kernel")] + """
fn main() {
    use Level::*;
    for mode in [L0,L1,L2,L3,L4,L5,L6,L7] {
        for e in [false,true] {
            let s = Filter { mode: mode.clone() };
            for n in [0,1,2,3,4,5,6,7,8,9,1023,1024,1048575] {
                assert_eq!(glyph_repeat_final(s.clone(),e,n),direct(s.clone(),e,n));
            }
        }
    }
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sat.rs"
            exe = Path(tmp) / "sat"
            path.write_text(rust + test, encoding="utf-8")
            subprocess.run(["rustc", "--edition=2021", "-C", "opt-level=3", path, "-o", exe], check=True)
            subprocess.run([exe], check=True, timeout=15)

    @unittest.skipUnless(shutil.which("rustc"), "rustc required")
    def test_native_repeat(self):
        # 入力は全状態・全入力、表の内外と0回を含む。出力は最終値の一致。
        harness = """
fn main() {
    for mode in [Phase::P0, Phase::P1, Phase::P2, Phase::P3, Phase::P4] {
        for reset in [false, true] {
            let input = Tick { reset };
            let start = Counter { mode: mode.clone() };
            let mut expected = start.clone();
            for n in 0..=257 {
                assert_eq!(glyph_repeat_final(start.clone(), input.clone(), n), expected);
                expected = step(expected, input.clone());
            }
        }
    }
}
"""
        for bits in (8, 64):
            with self.subTest(bits=bits), tempfile.TemporaryDirectory() as tmp:
                source = Path(tmp) / "test.rs"
                exe = Path(tmp) / "test_bin"
                source.write_text(emit(SOURCE, bits=bits)[0] + harness, encoding="utf-8")
                subprocess.run(["rustc", "--edition=2021", "-O", source, "-o", exe], check=True)
                subprocess.run([exe], check=True, timeout=15)
