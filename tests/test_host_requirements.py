from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from glyph import compile_outputs


ROOT = Path(__file__).resolve().parents[1]


class HostRequirementTests(unittest.TestCase):
    def test_complete_system_emits_all_semantic_host_axes(self) -> None:
        source = (ROOT / "examples" / "acceptance" / "glyph04_system.glyph").read_text(
            encoding="utf-8"
        )
        outputs = compile_outputs(source, "glyph04_system.glyph")
        payload = json.loads(outputs.diagrams.files["host-requirements-ir.json"])
        kinds = {item["kind"] for item in payload["operations"]}

        self.assertEqual(payload["schema"], "glyph.host-requirements")
        self.assertEqual(payload["version"], 1)
        self.assertIn("resource_transition", kinds)
        self.assertTrue(kinds <= {"resource_transition", "resource_preserve"})
        self.assertTrue(all(item["world"] is None for item in payload["representations"]))
        self.assertIn("host_requirements", json.loads(outputs.design_json))

    def test_unused_aggregate_members_do_not_leak_host_slots(self) -> None:
        outputs = compile_outputs("*Stored(value:share Service)\n")
        payload = json.loads(outputs.diagrams.files["host-requirements-ir.json"])

        self.assertEqual(payload["representations"], [])
        self.assertEqual(payload["operations"], [])

    def test_generated_binding_is_representation_neutral_and_compiles(self) -> None:
        source = (ROOT / "examples" / "acceptance" / "glyph04_system.glyph").read_text(
            encoding="utf-8"
        )
        outputs = compile_outputs(source)
        generated = outputs.diagrams.files["host-binding.generated.rs"]
        requirements = json.loads(
            outputs.diagrams.files["host-requirements-ir.json"]
        )

        for forbidden in (
            "Rc<",
            "Arc<",
            "Weak<",
            "Mutex<",
            "tokio::",
            "cuda",
            "type OpaqueValue",
            "pub id:",
            "pub kind:",
            "pub subject:",
            "pub contract:",
        ):
            self.assertNotIn(forbidden, generated)
        self.assertIn("pub trait GlyphHostBinding", generated)
        self.assertIn("pub const fn id(&self)", generated)
        self.assertIn("type Repr", generated)
        for operation in requirements["operations"]:
            for port in (*operation["inputs"], *operation["outputs"]):
                self.assertIsNotNone(port["representation"])

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "host_binding.rs"
            path.write_text(generated, encoding="utf-8")
            subprocess.run(
                ["rustc", "--edition", "2021", "--crate-type", "lib", str(path)],
                check=True,
                capture_output=True,
                text=True,
            )

    def test_plain_source_emits_no_host_binding_artifacts(self) -> None:
        outputs = compile_outputs(">double(x:I):I=x*2\n")
        design = json.loads(outputs.design_json)

        self.assertNotIn("host_requirements", design)
        self.assertNotIn("host-requirements-ir.json", outputs.diagrams.files)
        self.assertNotIn("host-binding.generated.rs", outputs.diagrams.files)


if __name__ == "__main__":
    unittest.main()
