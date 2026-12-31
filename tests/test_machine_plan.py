"""検査器の故障検出、適用除外、元の区間実行への復帰を試験する。"""
from dataclasses import replace
import unittest
from unittest.mock import patch

from experiments.machine_plan import _verify, prepare, run
from experiments.repeated_machine import SOURCE
from glyph import parse_compilation_model


class MachinePlanTests(unittest.TestCase):
    def setUp(self):
        self.model = parse_compilation_model(SOURCE)
        self.plan = prepare(self.model, "step", 4)
        self.assertIsNotNone(self.plan)

    def test_every_entry_corruption(self):
        # 全要素について、範囲内の別の遷移先への誤りを必ず検出する。
        for level, rows in enumerate(self.plan.layers):
            for e, row in enumerate(rows):
                for i, target in enumerate(row):
                    layers = list(self.plan.layers)
                    changed = list(rows)
                    changed[e] = row[:i] + ((target + 1) % 5,) + row[i+1:]
                    layers[level] = tuple(changed)
                    bad = replace(self.plan, layers=tuple(layers))
                    self.assertFalse(_verify(self.model, "step", bad, 4))
        for bad in (replace(self.plan, states=self.plan.states[::-1]),
                    replace(self.plan, layers=self.plan.layers[:-1]), bad):
            with patch("experiments.machine_plan._generate", return_value=bad):
                self.assertIsNone(prepare(self.model, "step", 4))

    def test_ineligible_before_generation(self):
        for source in (
            SOURCE.replace(">> Counter(P0)", ">> step(state,input)", 1),
            SOURCE.replace(">> Counter(P0)", ">> emit(state)", 1) +
            "\n!emit(s:Counter):Counter\n",
            SOURCE + "\n?always_reset(*Tick)=@A(reset)\n",
            SOURCE.replace("reset:B", "reset:B,other:U"),
        ):
            with self.subTest(source=source), patch("experiments.machine_plan._generate") as gen:
                self.assertIsNone(prepare(parse_compilation_model(source), "step"))
                gen.assert_not_called()

    def test_observation_and_early_stop(self):
        # 逐次処理は3番目で停止し、それ以前の作用を順序通り残す。
        trace = []

        def original():
            for i in range(10):
                trace.append(i)
                if i == 2:
                    return "stopped"

        state, event = self.plan.states[0], self.plan.events[0]
        for plan, count, opts in ((self.plan, 10, {}), (None, 10, {"final_only": True}),
                                  (self.plan, 16, {"final_only": True})):
            trace.clear()
            self.assertEqual(run(plan, state, event, count, original, **opts), "stopped")
            self.assertEqual(trace, [0, 1, 2])

    def test_all_counts_and_full_state(self):
        # 選択フィールド以外にも変化する値を持つ遷移で、全入力・全回数を確認する。
        model = parse_compilation_model("*Pair(a:B,b:B)\n>step(s:Pair,e:B):Pair=Pair(s.b,e)\n")
        plan = prepare(model, "step", 4)
        self.assertEqual(len(plan.states), 4)
        for s in plan.states:
            for e in plan.events:
                a, b = s.field("a"), s.field("b")
                for n in range(16):
                    out = run(plan, s, e, n, self.fail, final_only=True)
                    self.assertEqual((out.field("a"), out.field("b")), (a, b))
                    a, b = b, e
