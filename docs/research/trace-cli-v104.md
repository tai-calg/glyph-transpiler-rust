# V104 unified trace CLI, authenticated installed runtime, grouped selection

Use the installed wheel command glyph-trace-run to execute a manifest of
source-proved trace cases in one session, with one source proof and one
native initialization. Example manifest:

```json
{"cases":[{"mode":"runs","state":123,"event_capacity":0,"values":[[100000000,0]]}]}
```

```sh
glyph-trace-run examples/verified_gated_crc32_byte.glyph --function step \
  --pulse p --project-field b0 --batch cases.json
```

Modes are runs, samples, periodic (values/repeats/tail), raw-file (native
sample bytes inside the manifest directory, file key). Cases specify
initial state and event capacity. JSON output is machine-readable;
diagnostics go to stderr. --output creates a new file atomically; failed
workflows do not overwrite output. CLI resource limits: manifest16MiB,
256 cases, 512MiB total raw/packed input, 2M events total. Native API
continues to expose caller-controlled limits. Invalid/capacity errors fail
closed, no partial output publication.

Reuse an already independently verified ABI7 runtime across processes:
```sh
glyph-resident-runtime --output runtime
glyph-resident-runtime --output runtime --verify
sha256sum runtime/resident.so    # retain known authenticated digest separately
glyph-trace-run examples/verified_gated_crc32_byte.glyph --function step \
  --pulse p --project-field b0 --batch cases.json \
  --runtime runtime --runtime-sha256 <separately-trusted-digest>
```

A caller-supplied trusted SHA-256 binds the binary, the manifest must also
match shipped source hashes, flags, ABI. A private snapshot is loaded only
after validation, rather than trusting a mutable manifest/path. This is
prior artifact authentication, not a proof of machine-code correctness or
fresh independent recompilation. A fresh source proof remains mandatory
for each distinct Program. Initial runtime build and audit are separate
from reuse. Never calculate a new pin from an untrusted binary just to
make verification pass.

--engine dual --calibrate builds both exact engines once and measures
small groups sharing workload signatures, verifies full state and all
events, selects compiled only after >10% measured median improvement.
Cold compilation and break-even groups/calls reported; unknown inputs
prefer resident. This is measured routing, not a semantics proof or
guaranteed future speed.

Tests: prior 3 unified session tests pass; new CLI flow includes runtime
independent rebuild, pinned loading, refusal of wrong binary/source
manifest before CDLL, grouped calibration, all four input encodings,
exact outputs, overwrite refusal, traversal and duplicate JSON rejected.

## End-to-end CLI benchmark

16 independently randomized packed CRC trajectories, 1.6B total ticks,
all 16 events and full final states match. Ordinary optimized C++ prepared
buffer median4006.87ms, strong handwritten0.424ms. Actual subprocess wall
(includes Python launch/import, input JSON, source proof, native init,
execution, output JSON): pinned runtime285.50ms (14.0x), fresh runtime
3258.32ms (1.23x). Prior runtime build3811.62ms and independent verification
3445.20ms separate. Pinned runtime loading1.00–1.33ms and fresh source proof
32–33ms, execution sum0.55–0.77ms; majority of CLI wall is process startup
and import overhead. This is an honest end-to-end limit even though
in-process proof+execution can exceed100x at this horizon. Strong hand is
still much faster when comparing prepared execution. Next: separately
authenticated source-specific proof cache and lazy headless runner, without
treating unauthenticated artifacts as proof.
