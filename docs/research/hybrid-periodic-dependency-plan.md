# Next research milestone: periodic finite-control → affine-data dependencies

The first hybrid engine proves independent component projections, including
shared external inputs. Its major limitation is that one component cannot
read another component's state. Many virtual logic designs instead use a
finite control sequencer whose outputs drive a wide affine data path. A
naive split is wrong, while treating the cartesian product as one state
space loses the computational advantage.

## Admitted source shape (proposed, not implemented)

A pure top-level product next function calls a finite controller using its
own pre-state and external held input. It calls an affine data child with its
own pre-state and a product constructed from (a) direct Boolean fields of
the controller pre-state and (b) held external Boolean inputs. Both calls in
a tick see the old state. Require one-way controller→data dependency, not
feedback; require exact typed field paths and pure certified child AST.
No arbitrary cross-state predicate, external effect or dynamic field lookup.

## Proof strategy

For each piecewise-held external input event span, the controller's next
function is finite and deterministic. Enumerate its reachable orbit until
repeat (bounded proof budget); validate each edge using the original
interpreter and retain prefix length mu and period lambda. For each
controller phase derive the certified affine update A_phase, c_phase from
the existing ANF plan. In homogeneous coordinates including held external
data, the prefix map of k ticks is P_k, and a whole period is M.

For the data trajectory after the transient, state at time j*lambda+k is
P_k M^j z. This equality follows by induction on the controller orbit and
matrix composition; no assumption about the affine state repeating is
needed. Final state uses binary powering of M. For each parity observation,
row r P_k applied to M^j z is a scalar linear recurrence. Reuse the exact
row-annihilator derivation (including the constant coordinate), with a
bounded proof per phase, to determine first hit and first miss within the
available periods. Choose the earliest absolute tick across phases,
including the initial state and transient. Handle final partial period
explicitly rather than rounding or dropping observations. Finite controller
counts/first-hit remain independently exact. No affine count guarantee.
Preserve event ordering and old state semantics at input boundaries.

## Experiments and gates

1. Small exhaustive/random source-interpreter trajectories, controller
   transients, zero steps, period one, late witness, partial last period,
   multiple events, shared input, changed source/certificate; compare all
   primitive observations and final state.
2. Reject cross-feedback, unsupported couplings, states/input widths beyond
   proof budget, and a deliberately swapped old/new control edge.
3. Wide affine data (63 state bits) driven by a 2--8-state control sequence,
   against independent packed C++ tick and a hand-coded phase-composition
   algorithm under the same observation semantics. Compare cold/warm,
   proof/build/transfer, dense events, and periodic horizons. Do not claim
   100x against equivalent hand algorithm until actually measured.
4. If the proof/measurement wins, integrate as an additional optional
   hybrid layout, without modifying ordinary Glyph language semantics.
   Later explore finite→numeric periodic drift and richer acyclic graphs.

This is a design hypothesis, not an implemented optimization or measured
speedup. It attacks a structural limitation of the current implementation
rather than adding another isolated case.
