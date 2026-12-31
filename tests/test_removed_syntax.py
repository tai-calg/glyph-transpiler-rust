from __future__ import annotations

import json
import unittest
from glyph import compile_outputs
from glyph.compiler import GlyphError

class RemovedSyntaxTests(unittest.TestCase):
    # 入力: 旧仕様で有効だった宣言・適用。出力: 明示的なコンパイルエラー。
    def test_contract_declarations_and_applications_rejected(self):
        for source in (
            "'@World=Worker * App",
            "'>Exchange=-> I >> <- I",
            "'!Policy='std.timeout(2s)",
            "'?Safe=@A(true)",
            "'Bundle={'World}",
            ">f(x:I):I=x @{'Bundle}",
            "*A(x:I @{'Bundle})",
            ">f(x:I):I=x @{Bundle}",
        ):
            with self.subTest(source=source), self.assertRaisesRegex(GlyphError, "Contract.*削除"):
                compile_outputs(source)

    # 入力: 5種類の旧Capability変換。出力: 各変換を拒否。
    def test_capability_conversions_rejected(self):
        for expr in ("owner as share", "&owner as share", "&owner as link",
                     "(&owner as share)?", "&owner as link", "owner as own"):
            with self.subTest(expr=expr), self.assertRaisesRegex(GlyphError, "Capability変換.*削除"):
                compile_outputs(f">f(owner:own I):I={expr}\n")

    def test_plain_core_is_preserved(self):
        output = compile_outputs("# 'Contract @{Bundle} owner as share\n>f(value:I):I=value+1\n")
        self.assertIn("pub fn f(value: i32)", output.artifacts.logic)
        design = json.loads(output.design_json)
        self.assertNotIn("contracts", design)
        self.assertNotIn("runtime_contracts", design)
        self.assertNotIn("contracts-ir.json", output.diagrams.files)

    def test_macro_expansion_cannot_restore_conversion(self):
        with self.assertRaisesRegex(GlyphError, "Capability変換.*削除"):
            compile_outputs("@CAST=x as share\n>f(x:own I):I=CAST\n")
