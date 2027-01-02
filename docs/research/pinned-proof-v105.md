# V105 authenticated previously verified source plan reuse

Normal source admission remains mandatory by default. A Program that has
already proved its resident plan can export a bundle using --export-plan
or export_pinned_plan(). The manifest binds precise raw source bytes,
function/pulse/projected fields, complete source proof metadata, exact
plan bytes, and a conservative fingerprint of all installed Glyph Python
source modules plus Python minor version. Retain the returned SHA-256 in
a trusted channel separately from the bundle. The plan directory itself
is not an authority.

For subsequent invocations --plan PLAN --plan-sha256 TRUSTED_PIN (plus
optional independently pinned runtime) authenticates the exact previous
proof rather than redoing it. Changed code, source, fields, manifest or plan
reject. Metadata width/projection are also compared to the actual native
plan header before sizing input buffers, even for a malformed pinned
manifest. Native init independently validates structural/recurrence/linear
identities. Default fresh mode still runs the full proof. No untrusted disk
cache, no fallback on a failed pin, no new machine-code proof. Pinned
execution is deliberately a previous-proof reuse path.

Lazy imports allow pinned execution without loading the Glyph DSL
front end. The function and source snapshot remain fixed; adding compiled
alternative triggers the original source proof from the preserved bytes.
5 focused tests pass including old API/CLI plus pin/modified source,
projection, compiler snapshot, plan bytes, mismatched metadata/binary width,
no parse on cached path and immutable proof metadata. Full old and new
cases exact.

Same-run lifecycle benchmark 16 trajectories, 1.6B total ticks and 16
events, all final states/events exact. Prepared ordinary C++3846.94ms,
strong hand0.576ms. Full process wall: fresh CLI3090.74ms; runtime-only
pin288.19ms; runtime+source plan pin101.35ms (2.84x vs runtime-only, ~38x
vs ordinary prepared C++); no-site Python invocation95.83ms (~40x).
In-process source/runtime authentication+init ~12.4ms, input JSON
conversion2.07ms, execution0.675ms. Those components combine to about
15.1ms (~254x) but do not equal actual new-process wall time. Plan export
10.88ms plus earlier source preparation and independent runtime
build/audit. Actual one-shot CLI 100x not achieved. This isolates
remaining interpreter/process start cost. The pinned reuse route is
not a fresh source proof. Raw results in recovered-trace-cli-pinned-plan-v105.json.
