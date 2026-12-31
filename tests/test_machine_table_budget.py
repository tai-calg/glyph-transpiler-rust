"""反復表を確保する前の上限検査。入力は型検査済みの小さなモデル。"""
import unittest

from experiments.machine_budget import table_budget
from experiments.repeated_machine import SOURCE
from glyph import parse_compilation_model


class TableBudgetTests(unittest.TestCase):
    def test_counter(self):
        model = parse_compilation_model(SOURCE)
        self.assertEqual(table_budget(model, "step"), (5, 2, 400))
        self.assertIsNone(table_budget(model, "missing"))
        for bits in (0, 65, True):
            self.assertIsNone(table_budget(model, "step", bits))

    def test_excessive_or_unbounded_input(self):
        # 追加フィールドは未参照でも状態空間の計算から除外しない。
        for extra in ("number:U", ",".join(f"flag{i}:B" for i in range(40))):
            source = SOURCE.replace("reset:B", "reset:B," + extra)
            self.assertIsNone(table_budget(parse_compilation_model(source), "step"))

    def test_exact_limit(self):
        source = "*Flags(" + ",".join(f"flag{i}:B" for i in range(11)) + ")\n>step(s:Flags,e:B):Flags=s\n"
        model = parse_compilation_model(source)
        self.assertEqual(table_budget(model, "step", 64), (2048, 2, 524288))
