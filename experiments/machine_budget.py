"""有限状態の反復表を作る前に、列挙数と生成先の配列サイズを制限する。"""
from functools import lru_cache

from glyph.compiler import ProductDecl, SumDecl, FunctionDecl


def table_budget(model, name, bits=20):
    """入力は解析済みモデル、遷移関数名、反復回数のビット幅（1〜64）。
    戻り値は状態数・入力数・密なu16配列のバイト数。対象外はNone。
    この判定はメモリ予算のみであり、動作の等価性や純粋性は保証しない。
    """
    if type(bits) is not int or not 1 <= bits <= 64:
        return None
    declarations = model.program.declarations
    types = {d.name: d for d in declarations if isinstance(d, (ProductDecl, SumDecl))}
    fn = next((d for d in declarations if isinstance(d, FunctionDecl) and d.name == name), None)
    if fn is None or len(fn.params) != 2 or fn.return_type != fn.params[0].ty:
        return None
    limit = min(4096, (1 << 20) // (2 * bits))
    active = set()

    @lru_cache(None)
    def size(ty):
        # 値を列挙せず、直積が上限を超えた時点で候補から除外する。
        if ty.args or ty.name in active or len(active) >= 32:
            return limit + 1
        if ty.name in ("B", "bool"):
            return 2
        decl = types.get(ty.name)
        if isinstance(decl, SumDecl):
            if not decl.variants or any(v.fields or v.tuple_types for v in decl.variants):
                return limit + 1
            return len(decl.variants)
        if not isinstance(decl, ProductDecl) or not decl.fields:
            return limit + 1
        active.add(ty.name)
        try:
            count = 1
            for field in decl.fields:
                count *= size(field.ty)
                if count > limit:
                    return limit + 1
            return count
        finally:
            active.remove(ty.name)

    states, inputs = (size(p.ty) for p in fn.params)
    if states * inputs > limit:
        return None
    return states, inputs, states * inputs * bits * 2
