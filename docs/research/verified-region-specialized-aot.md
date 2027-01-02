# Source-verified specialized region AOT

This is an opt-in link route for the **pure unsigned region executor**, not a
change to Glyph's ordinary software-design semantics or a machine-code proof.

The existing `glyph-region-plan link` continues to use the reusable resident
objects. Use `link-specialized` when the same verified region source and query
contract will be evaluated repeatedly enough to justify additional compilation:

```sh
glyph-region-plan compile controller.glyph --function step --queries queries.json \
  --output controller.plan --certificate controller.proof.json
glyph-region-plan build-static-kit --specialized --output kit
glyph-region-plan link-specialized controller.glyph --function step \
  --queries queries.json --plan controller.plan \
  --plan-sha256 "$(sha256sum controller.plan | cut -d' ' -f1)" \
  --kit kit/kit.json --kit-sha256 "$(sha256sum kit/kit.json | cut -d' ' -f1)" \
  --output controller
./controller --verify-plan
./controller --input scenario.packet --output observation.result
```

`--specialized` creates a version-2 kit with one additional, explicitly SHA-256-pinned reusable entry object. The version-1/default kit remains supported and ordinary linking uses the same runtime and entry objects. Version-2 kits avoid compiling the common specialized entry for every source-specific link. Each object is path-confined and hash-verified; source-specific generation, native plan/identity checks and atomic executable publication are unchanged. The specialized link JSON reports `reused_specialized_entry`.

When a plan was produced by the native region frontend, the independent native
plan verification path also reconstructs the full compiler's semantic words,
verifies the native source/proof fingerprint, and rejects any mismatch. The full compiler proof is computed exactly once and reused internally for the native-format word comparison; no caller-supplied reference is accepted. The
query list and source must match the original contract. The specialized linker
does not take a user-provided C++ code string.

## Admission and exactness

* Supports the proven relationless Cartesian region plans with one moving
  coordinate in each self-mode action (1–4 unsigned counters). Non-self
  transitions can update several coordinates. Unsupported verified plans are
  linked with the ordinary generic kit and the link report states the reason.
  Every held input must additionally be proved constant-map or acyclic with
  one-directional self updates, so an omitted cycle/drift search cannot be
  asymptotically better. The number of emitted action leaves and generated source size are bounded to
  avoid excessive host compilation work.
* Adjacent cells are coalesced only when their complete action is identical.
  Bounds are precomputed in linear passes, and every abstract source cell is
  compared with the generated decision tree. A single-coordinate monotone
  action maintains the proven unsigned range and constant other coordinates.
* Observation counts and first ticks use intersections of integer post-state
  intervals, including all six comparators and distinct excluded equality
  points. Single `>=` predicates have an equivalent specialized formula.
* For each non-self transition, the full Cartesian post-image is intersected
  with successor cells. Only a uniformly fixed post-image permits dropping
  the repeated fixedpoint check; mixed or proof-budget-limited images retain
  an exact runtime check.
* The generated source, source plan and query contract have fixed digests.
  The linked artifact is trusted at execution, just as the existing prepared
  executable. The native plan structure and specialization identity are
  checked before publishing; the plan pin and specialization identity are
  checked again at invocation. Because the embedded artifact is trusted, the
  specialized route does not reconstruct the resident plan at every invocation.
  Generic fallback still constructs and validates that plan. No claim of mathematical
  verification of C++ compiler transformations or machine code is made.

## Runtime selection and compatibility

The same executable retains the ordinary region runtime and prepared runner.
Only `--engine auto` and ordinary uncompressed packets select the specialized
object. Explicit `tick`, `region`, `cycle`, `drift` and any batch containing a
compact periodic item use the generic exact engine for the whole packet.
Ordinary expanded inputs that have a possible periodic prefix at any of the
resident engine’s bounded probe positions also fall back; this preserves its
outer exact-cycle/affine drift acceleration, including later periodic regimes. An
invalid packet fails rather than being retried with a different semantic
interpretation. Single and batch packet/result formats and observation
coverage checks are unchanged. The specialized detailed work accounting
counts actual intervals, charges each interval, preserves the global work
budget and publishes the result only after exact output validation.

On a specialized linked executable the JSON result adds
`"execution_engine":"specialized"` or `"generic"`. The seven work statistics
and per-item rows retain their meaning. The link JSON reports source proof and
generation time, link time, generated source digest and specialization proof.
For non-specialized links the previous runner and result contract remain
unchanged.

## Performance interpretation

Source-specific generation can reduce runtime dispatch and observation costs,
but increases link/compile time and executable size. Compare one-shot full
source+build+run, prepared process start/read/write, and warmed execution
separately. Prefer the existing reusable kit for short or one-off jobs; no
universal speedup is claimed. Source-specific AOT is currently CPU/Linux
software simulation, not a physical embedded controller deployment.
