"""区間最終値の直接式と、適用できない場合の元の経路を検査する。"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from experiments.bench_history import SOURCE
from experiments.machine_rust import emit


class ProjectionTests(unittest.TestCase):
    def test_selection(self):
        rust, enabled = emit(SOURCE)
        self.assertTrue(enabled)
        self.assertNotIn("static TABLE", rust)
        self.assertIn("static TABLE", emit(SOURCE, project=False)[0])
        for args in ("s.b,s.a,e", "!s.b,s.c,e", "s.a&s.b,s.c,e"):
            with self.subTest(args=args):
                source = SOURCE.replace("s.b,s.c,e", args)
                self.assertIn("static TABLE", emit(source)[0])

    def test_effect_exclusion(self):
        source = SOURCE + "!observe(s:History):History\n"
        self.assertFalse(emit(source)[1])

    @unittest.skipUnless(shutil.which("rustc"), "rustc required")
    def test_native_all_states(self):
        # 8状態×2入力×34回数。4ビットの上限を超える逐次処理も含める。
        harness = """
fn main() {
    for i in 0..8 {
        for e in [false, true] {
            let s = History { a:i&1!=0, b:i&2!=0, c:i&4!=0 };
            let mut expected = s.clone();
            for n in 0..34 {
                assert_eq!(glyph_repeat_final(s.clone(), e, n), expected);
                expected = step(expected, e);
            }
        }
    }
}
"""
        for expr in ("s.b,s.c,e", "s.a,false,s.b", "s.a,s.b,s.c"):
            with self.subTest(expr=expr), tempfile.TemporaryDirectory() as tmp:
                source = SOURCE.replace("s.b,s.c,e", expr)
                rust, enabled = emit(source, bits=4)
                self.assertTrue(enabled)
                self.assertNotIn("static TABLE", rust)
                path = Path(tmp) / "projection.rs"
                exe = Path(tmp) / "projection"
                path.write_text(rust + harness, encoding="utf-8")
                subprocess.run(["rustc", "--edition=2021", "-O", path, "-o", exe], check=True)
                subprocess.run([exe], check=True, timeout=15)
