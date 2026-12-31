"""固定の純粋な Glyph 遷移を検証する実験。外部入力なし。失敗時は例外で停止する。"""
from experiments.machine_budget import table_budget
from glyph.compilation import CompilationPipeline
from glyph.transition_analysis.oracle import compare_bounded_ast_and_teir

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


def repeat(layers, state, count):
    """入力は表内の状態と表で表せる非負回数。最終状態と参照数だけを返す。"""
    if not 0 <= count < 1 << len(layers):
        raise ValueError(count)
    reads = 0
    for bit, layer in enumerate(layers):
        if count & (1 << bit):
            state = layer[state]
            reads += 1
    return state, reads


def main():
    """全状態・全入力で二つの評価器を比較し、反復結果を独立な数式で確認する。"""
    model = CompilationPipeline().compile_text(SOURCE, source_name="counter.glyph").model
    budget = table_budget(model, "step")
    if budget is None:
        raise ValueError("表生成の対象外")
    report = compare_bounded_ast_and_teir(model, "step")
    if not report.exact or len(report.cases) != 10:
        raise ValueError("ASTとTEIRの不一致、または列挙不足")
    tables = {False: {}, True: {}}
    for case in report.cases:
        state, event = case.arguments
        result = case.teir
        if result.completion != "returned" or result.effect_trace or result.error is not None:
            raise ValueError("反復の対象外")
        tables[event.field("reset")][state] = result.return_value
    total = 0
    for reset, table in tables.items():
        if len(table) != 5 or not set(table.values()) <= set(table):
            raise ValueError("状態空間が閉じていない")
        # 2の累乗回の遷移を合成する。途中経過・時刻・停止判定は観測しない。
        layers = [table]
        for _ in range(19):
            prev = layers[-1]
            layers.append({s: prev[prev[s]] for s in table})
        for state in table:
            initial = int(state.field("mode").name[1:])
            for n in [*range(257), 524287, 524288, 1000000, 1048575]:
                final, reads = repeat(layers, state, n)
                expected = 0 if reset and n else (initial + n) % 5
                if final.field("mode").name != f"P{expected}" or reads != n.bit_count():
                    raise ValueError((state, reset, n))
                total += 1
    print(f"one_step={len(report.cases)} repeated={total} entries={budget[2] // 2} reads_at_1M={(1_000_000).bit_count()}")


if __name__ == "__main__":
    main()
