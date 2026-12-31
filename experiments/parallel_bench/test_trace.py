"""入力は5状態カウンタと停止位置。途中観測のある呼び出しが同じ履歴を返すか調べる。"""
import unittest

from experiments.machine_plan import prepare, run
from experiments.repeated_machine import SOURCE
from glyph import parse_compilation_model


class TraceTests(unittest.TestCase):
    def test_stop(self):
        plan = prepare(parse_compilation_model(SOURCE), "step", bits=4)
        self.assertIsNotNone(plan)
        for state in plan.states:
            start = int(state.field("mode").name[1:])
            for event in plan.events:
                for n in range(18):
                    for stop in (*range(5), None):
                        trace = []

                        # 作用を記録し、遷移後に停止判定する。未到達なら最後まで実行。
                        def original():
                            v = start
                            for _ in range(n):
                                v = 0 if event.field("reset") else (v + 1) % 5
                                trace.append(v)
                                if v == stop:
                                    break
                            return v

                        expected = [0 if event.field("reset") else (start + i) % 5
                                    for i in range(1, n + 1)]
                        if stop in expected:
                            expected = expected[:expected.index(stop) + 1]
                        result = run(plan, state, event, n, original, final_only=False)
                        self.assertEqual(trace, expected)
                        self.assertEqual(result, expected[-1] if expected else start)

    def test_external(self):
        source = SOURCE.replace(">> Counter(P0)", ">> emit(state)", 1)
        model = parse_compilation_model(source + "\n!emit(s:Counter):Counter\n")
        plan = prepare(model, "step")
        self.assertIsNone(plan)
        effects = []

        # 逐次側の外部作用後に失敗した場合も再実行しない。
        def original():
            effects.append("emit")
            raise RuntimeError("stop")

        with self.assertRaisesRegex(RuntimeError, "stop"):
            run(plan, None, None, 1000, original, final_only=True)
        self.assertEqual(effects, ["emit"])
