# V147: explicit unsigned guarded-region pure island
Separate experimental backend on V146 structural extraction: allow only
explicit u8/u16/u32/u64, decimal literals and enumerated +,-,comparison
operators. The existing verified region backend must additionally prove
each finite guard region and simultaneous arithmetic update; the island
extractor does not make an arithmetic or overflow claim. No floating point,
payload enums, dynamic call, generic type, external effect or temporal
system is accelerated by this route. V146 Boolean-only certificate remains
unchanged when numeric mode is not selected.
Command:
glyph-island-prove full-system.glyph --function step --backend region --certificate proof.json --island-source island.glyph
glyph-island-prove full-system.glyph --function step --backend region --verify proof.json
Optional --queries region query list. Existing compiled region engine runs on
the reconstructed pure function only. Original system/host/actuator remains intact.
Tests: 1000 original vs extracted independent typed step evaluations,
including near-counter maxima; exact drift-vs-tick small runs, 100M outcome
and drift counts, certificate tampering and effect entry rejected. CLI
generation and independent re-verification passed.
Benchmark with the existing work/pause u32 state source inside an actual host
system wrapper. Exact all mode counts/first ticks and final state to ordinary
and hand-drift C++ in all 3 workloads. Source+island proof26.242ms.
100M/no events C++ tick523.065ms, hand7.790ms, native5.622ms, Python
in-process drift0.639ms (different process boundary, not fair hand claim).
100M/1000 events tick359.633ms, hand2.909ms, native3.117ms (115x warm),
Python21.788ms. 1M/100k dense tick23.587ms, hand16.738ms, native24.808ms,
Python1519.396ms. Initial source-specific native build7268.509ms; C++
build1229.726ms. Cold including proof+compile is not 100x. Next meaningful
improvement: reuse a source-independent native region runtime with proof
data, exact observed counts and same guarded arithmetic, not another
source-specific per-case build. This targets real typed software state
structures rather than only explicit Boolean state vectors.
