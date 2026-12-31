from __future__ import annotations

import unittest
from glyph import compile_source

class CapabilityCodegenTests(unittest.TestCase):
    def test_read_borrow_is_checked_and_lowered(self) -> None:
        source = (
            "*Service(id:I)\n"
            ">read(value:&Service):I=value.id\n"
            ">use(value:own Service):I=read(&value)\n"
        )
        generated = compile_source(source)
        self.assertIn("pub fn read", generated)
        self.assertIn("read(value)", generated)
