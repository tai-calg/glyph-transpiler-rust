"""検査済みの最終状態問い合わせを既存の生成Rustに追記する実験。"""
from experiments.machine_plan import prepare
from glyph import compile_source, parse_compilation_model
from glyph.compiler import FunctionDecl, ProductDecl
from glyph.transition_analysis.concrete import ConstructorValue, VariantValue


def _render(value, ty, fields):
    """有限値とその型からRustの構築式とパターンに共通の文字列を作る。"""
    if type(value) is bool:
        return "true" if value else "false"
    if isinstance(value, VariantValue):
        return f"{ty.name}::{value.name}"
    if isinstance(value, ConstructorValue):
        items = [
            f"{key}: {_render(v, fields[ty.name][key], fields)}"
            for key, v in value.fields
        ]
        return ty.name + " { " + ", ".join(items) + " }"
    raise ValueError("表現できない有限値")


def emit(source, name="step", bits=20):
    """入力はGlyphソースと関数名、1〜64ビット。出力はRust全体と特殊化の有無。
    明示的な最終値問い合わせだけを追加する。対象外では元のRustを変更しない。
    """
    original = compile_source(source)
    model = parse_compilation_model(source)
    plan = prepare(model, name, bits)
    if plan is None or "glyph_repeat_final" in original:
        return original, False
    decls = model.program.declarations
    fn = next(d for d in decls if isinstance(d, FunctionDecl) and d.name == name)
    fields = {d.name: {f.name: f.ty for f in d.fields}
              for d in decls if isinstance(d, ProductDecl)}
    state, event = (p.ty for p in fn.params)
    states = [_render(s, state, fields) for s in plan.states]
    events = [_render(e, event, fields) for e in plan.events]
    encode_s = ",\n        ".join(f"{s} => {i}" for i, s in enumerate(states))
    encode_e = ",\n        ".join(f"{e} => {i}" for i, e in enumerate(events))
    decode = ",\n        ".join(f"{i} => {s}" for i, s in enumerate(states))
    flat = [x for layer in plan.layers for row in layer for x in row]
    # 64ビット時に 1u64 << 64 を生成しない。範囲外は同じ関数を逐次適用する。
    fallback = ""
    if bits < 64:
        fallback = f"""
    if n >= (1u64 << {bits}) {{
        let mut current = state;
        for _ in 0..n {{
            current = {name}(current, event.clone());
        }}
        return current;
    }}"""
    # 全入力・全状態で F^(2^j+1) = F^(2^j) なら、以後どの回数でも同じ最終値。
    # F^(2^j) = F^(2^(j+1)) だけでは周期軌道を除外できない。
    shortcut = ""
    for level, layer in enumerate(plan.layers):
        if all(plan.layers[0][e][target] == target
               for e, row in enumerate(layer) for target in row):
            shortcut = f"n = n.min({1 << level}u64);"
            break
    return original + f"""
// 同一入力をn回適用した最終状態だけを返す。途中観測・停止判定のある呼出しは禁止。
pub fn glyph_repeat_final(state: {state.name}, event: {event.name}, mut n: u64) -> {state.name} {{
    static TABLE: [u16; {len(flat)}] = {flat};{fallback}
    let mut i: usize = match state {{
        {encode_s}
    }};
    let e: usize = match event {{
        {encode_e}
    }};
    {shortcut}
    while n != 0 {{
        let j = n.trailing_zeros() as usize;
        i = TABLE[(j * {len(events)} + e) * {len(states)} + i] as usize;
        n &= n - 1;
    }}
    match i {{
        {decode},
        _ => unreachable!(),
    }}
}}
""", True


if __name__ == "__main__":
    from experiments.repeated_machine import SOURCE
    print(emit(SOURCE)[0])
