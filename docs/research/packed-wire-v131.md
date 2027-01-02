# V131: portable packed input consumed natively, no padded repack

ABI19 consumes immutable 12-byte little-endian run records directly via
bounded byte loads; all three resident engines validate full input masks,
nonzero run lengths, and exact declared total tick horizon before publishing
results. No unaligned native struct cast; big-endian portable fallback.
Malformed byte count, incorrect total, capacity errors never publish
final/written. Existing Batch.packed_runs and parse_case defaults keep
native-padded ABI compatibility; CLI execution uses direct wire path.
If compiled-only engine is selected, exact native repack and horizon
comparison are used. Source proof bytes and runtime event semantics unchanged.

Two focused tests cover all resident kinds (finite, mixed affine, global
modular, global affine), packed and zlib-packed parse, empty/random/full
outputs, invalid horizon, invalid native byte count with unchanged outputs,
and compiled engine fallback. All pass.
Paired full parse+execute+JSON output timing (15 shuffled repetitions),
same outputs:
- Sparse64 6.4B ticks: raw repack4.698→direct4.110ms; compressed
  repack5.162→direct4.543ms. Internal input bytes102752→77064.
  Wire raw108284→zlib55620 bytes, 48.6% smaller; compression adds a
  modest decode cost.
- Fragmented8 8M ticks: raw repack19.772→direct18.982ms; compressed
  repack19.346→direct18.360ms. Internal input bytes850528→637896.
  Wire raw851239→zlib239779 bytes, 71.8% smaller.
All end-to-end outputs identical. Transfer volume and native allocation
are improved; no general100x speedup claim. Full regression pending.
