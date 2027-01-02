# V148: source-independent checked native unsigned region execution
Explicit optional CLI path, default source-specific region backend unchanged.
The original typed source proof still independently constructs every active
guard/action cell and proves arithmetic range. A native immutable plan handle
validates dimensions 0..4 counters, mode/input/cell budgets, strict inclusive
cut upper bounds including u64 endpoint, every region action bound, and
truth-constant query refinements (including interior equality). It cannot
by itself certify source guard choice; public CLI always reconstructs the
source proof and does not ingest an arbitrary external plan.
The same exact region, cycle and drift algorithm as existing native source
renderer is reused, with checked wide arithmetic, finite history and
maximum 200M charged work per direct batch. Concrete region jumps and
region/exact/drift-skipped logical clocks account exactly for logical total;
errors return no result. Portable GLYMREG1/GLYMRES1 and batch packets unchanged.
The generic .so is built once, separately pinned SHA256, in-process plan
handle is reused. Ordinary source proof and optional explicit V147 pure
island both supported; the original host/effect/temporal semantics are NOT
simulated, skipped or certified by a pure island. No default auto-adoption.
Commands:
glyph-region-runtime --output runtime.so
glyph-sim source.glyph scenarios.json --function step --region-resident-runtime runtime.so --region-resident-runtime-sha256 <sha> --output result.json
For original mixed system source add --region-pure-island explicitly. The
output includes original source hash + pure island cert; no host actions.
Four focused tests pass: every dimension 0..4, u64 endpoints, malformed packet,
unsafe action/cut/query plan rejection, budget/no partial result, wrong pin,
all 5 engine modes and 72 source trajectories, large drift/query exact bytes
vs source-specific compiled runtime, actual pinned CLI and original host
assertions. Early invalid test attempted to reject a semantically altered
but range-safe action (not a native safety violation); corrected it to an
unsafe subtraction from zero. Source proof, not native range validation,
establishes exact equality to original source. No universal speed claim.
