# Typed Boolean runtime portfolio (v54)

## Goal and contract

The ordinary `glyph-sim` CLI now accepts `glyph.verified-bit.scenarios.v1`
without selecting a specialized backend: typed nested Boolean products in
`initial_state`, `initial_input` and full `events[].input`, ordered event
ticks and unique dot-separated observed Boolean leaves. A result records
the final typed state and exact count/first true/first false of each requested
leaf over **initial time 0 and every post-step time 1..N**. Optional assertions
are final, eventually, never, always. Unknown leaves, malformed values,
unused temporal assertions, unsupported source constructs and over-budget
orbits fail explicitly. No existing region/finite/affine/graph query
contract is changed; this is a new common Boolean-bit contract.

```sh
glyph-sim examples/verified_nested_alu32.glyph \
  examples/verified_bit_portfolio_alu32_scenarios.json \
  --function step --output result.json
```

## Exact engine selection

The source BDD represents the entire synchronous next relation. A union-find
on canonical semantic state support identifies closed independent shards;
the arithmetic recognizer adds full typed vector boundaries. A modular
vector is admitted only by equality at every input/control valuation and
only if its entire shard is that vector. Remaining shards perform exact
bounded orbit discovery; cycles use prefix + repeated cycle + tail for
counts and earliest hit/miss. A cross-state dependency joins the groups,
not silently ignored. The orbit step limit is explicit. The same observer
contract can mix modular vectors and arbitrary independent finite Boolean
state. Unconditional add/sub and bitwise updates are admitted by simulation
recognition, without modifying the legacy RTL recognition contract.

The default selector chooses the Python exact kernel for low lifecycle
cost; the optional native kernel is chosen for sufficiently large long
arithmetic workloads. `--bit-executor reference|native|auto` exposes the
comparison. The estimate counts only long add/sub bit observations, not
all ticks, and accounts for the cold native build. This is a measured
heuristic, not a correctness condition or universal optimality proof.
A programmatic `BitSession` retains the source proof and can retain one
native kernel, with setup time separated; it never caches scenario results.

## Exact faster internals

- Direct Shannon ITE builds an identical canonical Boolean function without
  three separate apply passes. Structural reference equality is checked
  across every canonical reachable root (exact shared tuples, not hash
  equality) on 8/32/64-bit source; all independent concrete sample points
  remain. The proof-local typed call cache is cleared before returning.
- Low-bit modular counts reduce state and stride modulo the observed bit's
  period, a multiple of the bit period leaves the bit unchanged. First-hit
  uses monotone exact prefix count; test the first step, then exponentially
  bracket the first hit and binary search. No approximation. Native unsigned
  128-bit arithmetic remains bounded; machine code is not formally verified.
- Real source mixed eight-bit modular word + independent three-bit feedback
  ring: exact all observed bits and final state against the original
  PureGlyphProgram on 100 distinct event-bearing scenarios, reference and
  native; 100M-clock mixed run checks long horizon and bounded orbit work.
- Source with a flag depending on an ALU word does not split them. Exact
  orbit fallback is bounded; no claim for arbitrary huge nonperiodic state.
- Existing dedicated ALU simulation now labels its proof scope accurately:
  source canonical semantics plus concrete diagnostic points, not mapped SAT
  or machine-code proof.

Cold benchmark compares CLI startup, input and output files, exact source
proof, native build when applicable and all scenario execution to prebuilt
optimized sequential C++ and independently hand-optimized C++; generated
raw JSON documents the actual speed and route. The benchmark is a digital
simulation workload, not a universal embedded-program speedup.

## Whole compiled engine and benchmark

`glyph-bit-compile SOURCE --function step --output NEW_DIR` emits engine.c,
a standalone native executable and source/partition certificate. The compiler
admits <=64 state/input bits, exact modular vector shards and singleton
identity or input-only shards. Multi-bit/nontrivial orbits remain in the
general exact portfolio, not falsely admitted. Stream records consist of
unsigned decimal `state input ticks event_count observed_mask` followed by
`tick input` for each event. Output is packed final state followed by the
true count, first true, first false (-1 if absent) for each observed bit in
ascending order. No Python interpreter in the compiled runtime. The
`--verify` path reconstructs the source and partition certificate, regenerates
C, verifies compiler provenance and independently rebuilds the executable;
tampered binaries even with modified stored hash are rejected. This is
reproducible native compilation, not a machine-code formal proof.
The typed CLI `--bit-executor compiled` and resident
`BitSession(plan, compiled=True)` use the same whole kernel when eligible.

64 distinct 100M-clock scenarios; six observation bits, exact final state,
counts and first true/false. Identical decimal stream and byte-for-byte stdout
for all three prebuilt programs. Pinned CPU8, nine alternating repetitions of
the compiled engine and independently written stronger hand-algorithm C++.
Sequential C++ -O3: 54,582.775 ms; generated executable median 1.750746 ms;
hand algorithm C++ median 2.915756 ms. Runtime 31,176.87x sequential and
1.665x hand including process launch and I/O (not a claim of compute-kernel
superiority). Glyph cold compile/proof 836.884 ms, C++ compile 2,152.537 ms;
Glyph first-use 65.085x vs prebuilt sequential, 67.652x with both compiles.
Generic typed fresh CLI after heuristic recalibration: median 668.086 ms
against 60,325.662 ms prebuilt sequential = 90.296x. Earlier auto used native
despite new cheap Python path: 75.7x, rejected lifecycle setting; raw initial
and recalibrated experiments retained. The generic timings predate the
additional separate partition certificate serialization; do not claim the
last exact source tree was timed for this result. Standalone runtime C code
unchanged after timing; additional independent rebuild audit was added.
All claims workload-specific; neither cold target reaches 100x yet.
