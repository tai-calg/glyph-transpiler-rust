# V101 Unified trace session

The user-facing opt-in Python API is glyph.verified_trace_session. A Runtime builds one generic native library in a private directory and reuses it for multiple source snapshots. Program auto admits the source using exact direct typed affine/cube algebra plus independent BDD-root checking, or canonical BDD finite/affine plan, then initializes the trusted data-runtime. Unsupported proof domains alone fall back to the source-compiled v11 portfolio (same source snapshot, pulse and projection). Runtime/compiled library build failure, proof mismatch, bad input, and capacity errors are never hidden as fallback. No external native binary is loaded; compiler and native runtime remain trusted. This adds no new Glyph syntax.

```python
from glyph.verified_trace_session import Runtime, Program, Batch, EventBuffer
with Runtime() as runtime:
    with Program(runtime, "examples/verified_gated_crc32_byte.glyph",
                 "step", "p", ["b0"]) as p:
        b = Batch.runs(p.sample_bits, [(100_000_000, 0)])
        out = p.execute_into(123, b, EventBuffer(0))
        print(out.final_state, out.engine)
```

All calls expose full final state and chronological projected event records. Raw and periodic data are immutable native-endian bytes, no full Python-side input copy. Callers allocate reusable EventBuffer explicitly; invalid input or overflow invalidates scratch. For streaming callers, result acquisition does not copy event records until events() is called. No unsupported or arbitrary Python monkeypatch safety claim.

Optional p.prepare_compiled() builds an alternative once; p.calibrate compares both engines on a caller-supplied workload, alternates timing order, checks every final state and every event, then chooses by median with a 10% improvement threshold. Selection profiles are approximate performance hints, never proof conditions. Unknown profiles prefer resident, no automatic expensive build for dense input. Compilation cost and estimated break-even calls are reported; calibration is opt-in and its cost is separately included. Timing does not replace semantic verification.

## Evidence

3 focused tests pass: shared runtime + source snapshot, all input encodings, exact finite and affine outputs, calibrated dispatch, wide variable compiled fallback, invalid projection and mismatched BDD fail closed, capacity/masks and immutable input/buffer shape. Raw benchmark in benchmark-trace-session-v101.json: 8 scenarios per workload, independent optimized C++ tick and strong hand GF(2) table approach, same immutable bytes, every output exact. Timing rotates all five choices, excludes input generation and output checking equally; resident and compiled prepared. Runtime build 2441.9ms, fresh direct dual proof+native init and session construction 34.41ms, extra compiled build 552.38ms. Long 800M ticks ordinary C++1950.39ms, session resident0.467ms, compiled0.228ms, calibrated auto0.217ms, strong hand0.278ms. Fresh proof+resident execution with preinstalled runtime ~56x, not 100x at this horizon. Dense 8M ordinary33.64ms, resident45.43ms, compiled22.63ms, auto22.65ms, strong hand33.87ms. Sparse/mixed small differences; calibration single case can misestimate cross-case workloads, so next improve paired group profiling. Dense compiled break-even ~193 calls of 1M dense samples based on single-case estimates, actual 8-case average similar. Packed long compilation cost does not amortize for occasional execution: do not claim 100x cold dual engine. CPU contention possible in this run; repeat under controlled conditions. No whole application or machine-code proof claim.
