"""削除済み構文の診断。旧ソースを黙って異なる意味に解釈しない。"""
from __future__ import annotations

import re

from .compiler import GlyphError

# 入力: 前処理済み Glyph ソース。文字列とコメントの内容は構文ではない。
# 出力: なし。削除済み構文があれば元の行に対応する GlyphError を返す。
_NON_CODE = re.compile(r'"(?:\\.|[^"\\])*"|#[^\n]*')
_CONTRACT = re.compile(r"'[@>!?]?[A-Za-z_]|@\s*\{")
_CONVERSION = re.compile(r"(?<=[\w)\]])\s+as\s+[A-Za-z_]")

def reject_removed_syntax(source: str) -> None:
    code = _NON_CODE.sub(lambda match: "".join("\n" if ch == "\n" else " " for ch in match.group()), source)
    for pattern, feature in ((_CONTRACT, "Contract"), (_CONVERSION, "Capability変換 (as)")):
        match = pattern.search(code)
        if match:
            line = code.count("\n", 0, match.start()) + 1
            raise GlyphError(f"{line}行目: {feature} は削除された構文です")
