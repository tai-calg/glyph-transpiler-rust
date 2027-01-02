# Semantic vector control recognition and genuine state-dependent transitions

The prior bit observer required top-level guards to depend only on a small
set of input bits and assumed that set was shared by every arithmetic
vector. This rejected valid hidden helper controls and state-dependent
finite controllers even when the entire Boolean transition was representable.

The new source proof admits state-dependent guards within the same bounded
canonical BDD semantics. Small external guard sets guide variable order
and concrete diagnostic coverage, not admissibility of an arithmetic
vector. For each possible full typed state word / typed input word pair,
compute the exact semantic BDD output support. The additional inputs
beyond the two operands are independently identified control bits (<=2).
Any additional *old-state* bit rejects arithmetic specialization.
For each resulting control assignment, exact canonical cofactor equality
to full modular operations is required, not a syntax match or a sample.
Independent closed state shards are inferred by full state dependency
support, and coupled or otherwise arbitrary shards are routed to bounded
exact orbits. No arbitrary state guard is assumed independent. Original
hardware and v54/v56 certificate verification modes remain available.

Tests: state-dependent two-bit request/latched FSM, hidden controls inside
a helper, counterexample with arithmetic operation depending on the other
old state bit (not admitted), two independent word engines with distinct
controls (total four control bits), exact source scalar trajectories and
actual compiled results. A pure software-like transaction queue and
service handshake (saturating 2-bit occupancy, completion, accepted/drop,
busy, phase) has no modular vector and uses exact boundary orbit
observations; all state bits checked against original pure scalar evaluator.
No actual hardware/physical I/O.

The source proof is complete within supported bounded Boolean products,
not general arbitrary Glyph programs or formal machine code. Long
nonperiodic orbits beyond explicit work budget still reject. Existing
v56 source certificate and compiled binary independently replayed.

## Independent non-arithmetic software workload
The transaction queue example has seven Boolean state outputs, dependent
on current occupancy and service phase, and three input bits. The
whole canonical state support is coupled; no ALU vector is recognized.
64 independent periodic 7–19-phase request/service streams, ~100M
logical ticks each, all seven final/count/first observations equal the
independent C++ queue implementation. Sequential -O3 84,397.742ms,
Glyph fresh typed CLI median250.166ms (3), 337.367x. Actual proof
prepare 10–19ms, execution 17–22ms, 3,192 exact orbit steps total.
Independent hand-written orbit C++ 3.718ms prebuilt, so cold CLI still
does not compete with hand specialization. Raw recovered-transaction-queue-v58.json.

The new standalone native complete finite-period backend admits up to
16 combined state/input bits, evaluates the canonical source BDD for
every assignment to emit one exact transition table, then computes
bounded period-boundary orbits with prefix counts and original-tick first
occurrences. It is distinct from the modular floor-sum backend and can
be selected when arithmetic specialization is unavailable. For small
mixed modes with nontranslation operations this table also avoids an
unnecessary rejection. Prior certificate routes unchanged.
The queue's actual generated native table was tested exhaustively for
all 128 × 8 state/input assignments against the original pure scalar
interpreter, including all initial/post observations. 70 distinct
periodic trajectories (including 100M) native/reference exact, actual
standalone rebuild verified. Same stream native vs handwritten/tick
benchmark underway; no claim until complete. Native table budget is
explicit; next scale by independent closed semantic shards and their
actual input supports instead of global Cartesian state/input table.

Native complete finite table result (same packed decimal stream; all seven
observations byte-for-byte equal independent sequential and hand orbit):
64 distinct ~100M-clock queue cases, prebuilt sequential 78,755.072ms,
Glyph median1.616583ms, hand median2.396232ms (9 alternating runs).
Prebuilt Glyph 48,716.999x vs sequential and 1.482x hand incl I/O;
three fresh source-proof and size-optimized native builds
348.340/261.750/306.361ms, median306.361ms. Cold generation plus execution
255.717x vs prebuilt sequential. This is an independently defined pure
software-like state workload, not a real deployed application or broad
claim. Raw recovered-transaction-queue-compiled-v58.json. User notified
19:18. Full v58 regression underway.
