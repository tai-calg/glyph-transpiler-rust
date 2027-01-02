"""Run a pure virtual controller, not physical hardware."""
import json
import sys
from pathlib import Path
from glyph.verified_native_direct_library import NativeDirectLibrary
from glyph.verified_native_auto_typed_product import (
    PreparedAutoTypedProduct, verify_auto_typed_product,
)
source = Path(__file__).with_name("mixed_control.glyph").read_bytes()
path = Path(sys.argv[1])
# Pin the trusted release binary. For a self-built binary, compute its hash
# only after verifying the build/source; never trust an arbitrary received DLL.
library = NativeDirectLibrary(path, sys.argv[2])
observations = {
    "timer": {"queries": [{"name": "done", "mode": "Done", "terms": []}]},
    "reg": {"queries": [{"name": "head", "fields": ["b0"], "value": True}]},
    "latch": {"queries": [{"name": "held", "terms": [{"field": "phase", "value": "Held"}, {"field": "latched", "value": True}]}]},
}
selector = PreparedAutoTypedProduct(source, "step", observations)
scenarios = [{
    "name": "one-hundred-million",
    "ticks": 100_000_000,
    "initial_state": {
        "timer": {"mode": "Running", "count": 0},
        "reg": {"b0": True, "b1": False, "b2": False, "b3": False},
        "latch": {"phase": "Idle", "latched": False},
    },
    "initial_input": {
        "timer": {"enable": True, "reset": False},
        "reg": {"enable": True},
        "latch": {"enable": True, "clear": False},
    },
    "assertions": {
        "timer": [{"name": "limit", "kind": "final", "field": "count", "value": 1_000_000},
                  {"name": "finish", "kind": "eventually", "mode": "Done"}],
        "reg": [{"name": "final head", "kind": "final", "field": "b0", "value": True}],
        "latch": [{"name": "held", "kind": "query_eventually", "query": "held"}],
    },
}]
# No input changes: a single held input spans all logical ticks.
requested, packet, pin, passed, artifacts = selector.run_rows(library, scenarios, [[]])
check = verify_auto_typed_product(source, requested, "step", artifacts,
                                  input_packet=packet, input_packet_sha256=pin)
report = json.loads(artifacts["report"])
result = report["scenarios"][0]
assert check["verified"] and passed
print(json.dumps({"component_map": report["component_map"],
                  "last_state": result["last_state"],
                  "observations": result["observations"],
                  "assertions": result["assertions"],
                  "verified": check["verified"], "all_pass": passed,
                  "charged_work": report["charged_work"]}, ensure_ascii=False, indent=2))
