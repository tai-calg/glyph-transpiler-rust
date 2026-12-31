"""検査済み有限遷移から、真偽値のコピーだけで表せる反復結果を求める。"""


def projection_body(plan, state, event, fields):
    """入力は検査済み表と型情報。平坦な真偽値積型と真偽値入力だけを扱う。
    出力は回数別のRust式。全状態で一致する式や固定点が見つからなければNone。
    """
    members = fields.get(state.name)
    if not members or event.name != "bool" or any(t.name != "bool" for t in members.values()):
        return None
    # 列の各行は (入力, 初期状態) の直積。全行で同一の列だけを置換する。
    pairs = [(e, i) for e in range(len(plan.events)) for i in range(len(plan.states))]
    sources = {
        tuple(plan.states[i].field(key) for _, i in pairs): f"state.{key}"
        for key in members
    }
    sources[tuple(plan.events[e] for e, _ in pairs)] = "event"
    for value in (False, True):
        sources[(value,) * len(pairs)] = str(value).lower()

    rows = plan.layers[0]
    current = tuple(i for _, i in pairs)
    arms = []
    # 分岐の膨張を防ぐため最大8回までを展開する。隣接する反復の一致が必須。
    for n in range(9):
        result = []
        for key in members:
            column = tuple(plan.states[i].field(key) for i in current)
            if column not in sources:
                return None
            result.append(f"{key}: {sources[column]}")
        expression = "state" if n == 0 else state.name + " { " + ", ".join(result) + " }"
        following = tuple(rows[e][i] for (e, _), i in zip(pairs, current, strict=True))
        if following == current:
            if n == 0:
                return "state"
            arms.append(f"_ => {expression},")
            return "match n {\n        " + "\n        ".join(arms) + "\n    }"
        arms.append(f"{n} => {expression},")
        current = following
    return None
