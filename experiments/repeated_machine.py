"""固定の純粋な Glyph 遷移を検証する実験。外部入力なし。失敗時は例外で停止する。"""
from experiments.machine_plan import prepare, run
from glyph.compilation import CompilationPipeline


SOURCE = """+Phase=P0|P1|P2|P3|P4
*Counter(mode:Phase)
*Tick(reset:B)
>step(state:Counter,input:Tick):Counter
  input.reset >> Counter(P0)
  state.mode==P0 >> Counter(P1)
  state.mode==P1 >> Counter(P2)
  state.mode==P2 >> Counter(P3)
  state.mode==P3 >> Counter(P4)
  _ >> Counter(P0)

machine CounterMachine(state:Counter,input:Tick)
  select=state.mode
  init=Counter(P0)
  next=step(state,input)
  success=P4
  failure=P3
"""


def main():
    """全状態・全入力で二つの評価器を比較し、反復結果を独立な数式で確認する。"""
    model = CompilationPipeline().compile_text(SOURCE, source_name="counter.glyph").model
    plan = prepare(model, "step")
    if plan is None:
        raise ValueError("検査済みの表がない")

    def unexpected():
        raise AssertionError("予期しない逐次処理")

    total = 0
    for event in plan.events:
        reset = event.field("reset")
        for state in plan.states:
            initial = int(state.field("mode").name[1:])
            for n in [*range(257), 524287, 524288, 1000000, 1048575]:
                final = run(plan, state, event, n, unexpected, final_only=True)
                expected = 0 if reset and n else (initial + n) % 5
                if final.field("mode").name != f"P{expected}":
                    raise ValueError((state, reset, n))
                total += 1
    pairs = len(plan.states) * len(plan.events)
    print(f"one_step={pairs} repeated={total} entries={pairs * len(plan.layers)} "
          f"reads_at_1M={(1_000_000).bit_count()}")


if __name__ == "__main__":
    main()
