"""純粋な関数の最終値問い合わせ専用。通常の Machine 実行経路には介入しない。"""
from dataclasses import dataclass

from experiments.machine_budget import table_budget
from glyph.compiler import (
    BinaryExpr, BoolExpr, CallExpr, ExternDecl, FieldExpr, FunctionDecl,
    GlyphError, NameExpr, ProductDecl, SumDecl, UnaryExpr,
)
from glyph.transition_analysis.concrete import ConcreteInterpreter, ConcreteExecutionError
from glyph.transition_analysis.finite_domain import finite_values
from glyph.transition_analysis.reference import ReferenceInterpreter


@dataclass(frozen=True)
class Plan:
    """各層は入力番号、次に状態番号の順で並べた次状態番号の列。"""
    states: tuple
    events: tuple
    layers: tuple


def _pure(expr, names, products):
    """入力は型検査済みの式。未実行の枝も含めて許可した演算だけを通す。"""
    def ok(child):
        return _pure(child, names, products)

    if isinstance(expr, BoolExpr):
        return True
    if isinstance(expr, NameExpr):
        return expr.name in names
    if isinstance(expr, FieldExpr):
        return ok(expr.base)
    if isinstance(expr, UnaryExpr):
        return expr.op == "!" and ok(expr.expr)
    if isinstance(expr, BinaryExpr):
        return expr.op in ("==", "!=", "&", "|") and ok(expr.left) and ok(expr.right)
    if isinstance(expr, CallExpr) and isinstance(expr.callee, NameExpr):
        return expr.callee.name in products and all(map(ok, expr.args))
    return False


def _domain(model, name, bits):
    """モデルから有限領域を列挙する。副作用・観測・予算超過の疑いがあれば除外する。"""
    budget = table_budget(model, name, bits)
    if (budget is None or model.specs or getattr(model, "assemblies", ())
            or model.blocks or model.opaques or model.inline_effects
            or model.capabilities.functions or model.capabilities.aggregates
            or any(m.action_selector is not None for m in model.machines)):
        return None
    decls = model.program.declarations
    if any(isinstance(d, ExternDecl) for d in decls):
        return None
    fn = next(d for d in decls if isinstance(d, FunctionDecl) and d.name == name)
    products = {d.name for d in decls if isinstance(d, ProductDecl)}
    if any(isinstance(d, FunctionDecl) and d.name in products for d in decls):
        return None
    names = {p.name for p in fn.params}
    names.update(v.name for d in decls if isinstance(d, SumDecl) for v in d.variants)
    if fn.expression is not None:
        expressions = [fn.expression]
    elif fn.guards and fn.guards[-1].condition is None:
        expressions = [x for g in fn.guards for x in (g.condition, g.value) if x is not None]
    else:
        return None
    if not all(_pure(x, names, products) for x in expressions):
        return None
    states, events = (finite_values(model, p.ty) for p in fn.params)
    if (len(set(states)), len(set(events))) != budget[:2]:
        return None
    return states, events


def _generate(model, name, states, events, bits):
    """TEIRで1段目を生成し、同じ入力について2回ずつ合成する。"""
    engine = ConcreteInterpreter(model)
    ids = {state: i for i, state in enumerate(states)}
    rows = []
    for event in events:
        row = []
        for state in states:
            result = engine.run(name, (state, event))
            if result.completion != "returned" or result.effect_trace or result.error is not None:
                raise ValueError("遷移を省略できない")
            row.append(ids[result.return_value])
        rows.append(tuple(row))
    layers = [tuple(rows)]
    for _ in range(1, bits):
        layers.append(tuple(tuple(row[x] for x in row) for row in layers[-1]))
    return Plan(states, events, tuple(layers))


def _verify(model, name, plan, bits):
    """生成器の出力を信用せず、ASTで全組合せと全層の合成関係を検査する。"""
    domain = _domain(model, name, bits)
    if domain != (plan.states, plan.events) or len(plan.layers) != bits:
        return False
    states, events = domain
    engine = ReferenceInterpreter(model)
    for level, rows in enumerate(plan.layers):
        if len(rows) != len(events):
            return False
        for e, row in enumerate(rows):
            if len(row) != len(states):
                return False
            for i, target in enumerate(row):
                if type(target) is not int or not 0 <= target < len(states):
                    return False
                if level == 0:
                    result = engine.run(name, (states[i], events[e]))
                    if (result.completion != "returned" or result.error is not None
                            or result.effect_trace or result.return_value != states[target]):
                        return False
                else:
                    previous = plan.layers[level - 1][e]
                    if target != previous[previous[i]]:
                        return False
    return True


def prepare(model, name, bits=20):
    """型検査済みの関数から検査済みの表を返す。対象外なら逐次処理を示すNone。"""
    try:
        domain = _domain(model, name, bits)
        if domain is not None:
            plan = _generate(model, name, *domain, bits)
            if _verify(model, name, plan, bits):
                return plan
    except (ConcreteExecutionError, GlyphError, ValueError, KeyError, RecursionError):
        return None
    return None


def run(plan, state, event, count, sequential, *, final_only=False):
    """同じ入力と非負整数回数から最終値を返す。未指定時は観測・停止を元の処理に委ねる。
    sequential は元の区間全体を実行する引数なし関数。例外は再試行しない。
    """
    if (final_only is not True or plan is None or type(count) is not int
            or not 0 <= count < 1 << len(plan.layers)):
        return sequential()
    try:
        i = plan.states.index(state)
        e = plan.events.index(event)
    except ValueError:
        return sequential()
    while count:
        bit = count.bit_length() - 1
        i = plan.layers[bit][e][i]
        count ^= 1 << bit
    return plan.states[i]
