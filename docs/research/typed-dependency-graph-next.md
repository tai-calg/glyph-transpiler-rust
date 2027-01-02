# Next research milestone: automatically derive a typed state dependency graph

Current verified implementations: independent product (finite/region/affine),
one finite-control→one affine data, and one finite controller→many affine
children. The last shares one controller orbit, source proof for identical
child/observation contracts, and exact matrix powers across different state
vectors. It supports direct shared held Boolean input leaves. It deliberately
does not accept arbitrary cyclic component coupling.

## Research hypothesis

A general design/template language can stay general while selecting
proof-specialized algorithms for subgraphs whose semantics admit them.
Rather than hardcode one more top-level composition pattern, derive a graph
from the *ordinary typed source AST*:

- vertices are state fields/products, edges are direct read dependencies in
  simultaneous old-state next-function expressions;
- strongly connected components (SCCs) form atomic candidate state blocks;
  condensation graph is acyclic;
- finite bounded SCCs admit exact local enumeration; numeric guard/stride
  SCCs admit region and drift proofs; Boolean-affine SCCs under proved
  finite/held controls admit GF(2) matrix composition/powers;
- an external waveform or downstream driver may have a certified finite
  transient/period, shared across multiple consumers. A downstream affine
  block consumes exactly that waveform, without replaying every tick;
- an affine-only cross-component SCC can be lowered to one joint affine
  map only after proving the whole source ANF and input classification.
  Block-triangular/sparse decomposition is an optimization opportunity,
  not an assumption; no artificial independence;
- where proof budgets or assumptions fail, retain exact conventional
  execution (or reject the optional specialized observer if no equivalent
  conventional implementation exists). Normal Glyph remains unchanged.

## Evidence gates

Hold out topologies, not just inputs: e.g. multiple shared controls,
independent controller clock domains, affine cross-lane dependencies,
bounded mixed numeric/Boolean graph, and irregular dense events.
Check complete original source trajectories with independent C++/HDL
and hand-specialized algorithms, including observation contracts. Compare
compile/proof cost, transfer, cold CLI, prepared session and repeated
workload, not only kernel. Reject a wrong old/new state edge, false
independence, effect/observation loss, unsupported arithmetic, and graph
cycle accidentally treated as DAG.

Next engineering step: unify existing independent/coupled/bank source
validators into a graph IR backed by exact child proof certificates and
preserve the existing implementations as tested backends. Implement the
first graph-derived subset only after an explicit equivalence rule.
Then explore CPU SIMD/assembly candidates if kernel performance is actually
the bottleneck, and AI-generated rewrites only behind equivalence and
empirical gates. Do not resurrect user-facing Contract.

## First implementation, 2027-01-01 14:47 JST

A conservative typed top-level dependency extractor and dispatcher now
exists in glyph.verified_dependency_graph. It discovers syntactic
old-state leaf paths, external leaf paths, directed state read edges and
deterministic strongly connected components via transitive closure.
It rejects unknown calls/aliases, wrong own-state projections, effects,
and conditional top constructor. A graph is **not** an equivalence
certificate by itself. The dispatcher selects among the existing
independent, two-child coupled, or coupled-bank proof backends, each of
which rechecks the original source and exact observation contract. A
cyclic component or unsupported field expression is rejected, even
if the graph alone appears tractable. This is not yet an implementation of
arbitrary SCC lowering or arbitrary acyclic DAG acceleration.

The graph certificate contains the discovered graph, explicit observation
contract, selected backend and original child evidence. Re-derivation
rejects tampering. Use scenario format glyph.verified-graph.scenarios.v1
with the same components/scenarios as the selected backend; glyph-sim
returns the selected backend and graph. Use glyph-verify-compile
--backend graph for standalone proof certificate and verify. Tested
dispatch across all three existing topologies, wrong feedback SCC,
unsupported nonlinear wire, certificate tampering, exact current
long-horizon scenarios and CLI. No benchmark claim beyond the already
tested selected backend. Next, implement real graph-level block
decomposition before accepting arbitrary dependencies.

## Joint affine SCC design and substitution core

For a graph of affine children with cross-lane old-state wires (including
feedback SCCs), exact joint Boolean-affine lowering is possible under a
proof condition. Do not treat those children as independent. Each child
already has source-certified canonical ANF rows over its local state bits
and input bits. Assign global indices to every state leaf in the SCC and
each external Boolean input leaf, then substitute the direct wire mappings
into every child ANF row. A child input wired to another child's old state
becomes a global state variable, not an external held input. Aliases
multiply using bit-mask union and XOR terms cancel; this preserves the
Boolean polynomial for all assignments.

A first tested primitive exists: glyph.verified_joint_affine.substitute_anf.
It handles repeated wires, idempotence, constants and quadratic-term
cancellation with explicit variable/term budgets. Two focused tests pass,
including exhaustive assignments for 100 random alias patterns. It is
NOT yet a source-level SCC proof or integrated execution backend.

Next:
1. Extract the exact typed affine child calls and direct leaf route from
   original AST, with own old-state, no effect, no hidden arbitrary call.
   Reject non-Boolean state/input leaves, missing fields, partial input
   coverage and widths beyond stated budget. All local child ANF proofs
   must be retained; no generated source substituted for original.
2. For each candidate joint affine SCC <=63 total state bits and <=63
   external input bits, flatten names internally as child.field and
   external.field. Compose original child polynomials via the tested
   substitution. Apply existing partition_inputs to **global state and
   global input** indices; if state-nonlinear terms survive (including a
   child control wired to another state), reject rather than treating
   feedback as a constant. Alias cancellation may make a graph affine.
3. Reuse the existing affine matrix proof pipeline by extracting the
   already-tested polynomial-to-homogeneous-map builder from
   prepare_affine. Supply whole original PureGlyphProgram.invoke as
   independent verification callback: map flat state/input into nested
   products, flatten full result, verify actual basis/all-ones/random for
   every fixed control mode. Child ANF + structural substitution are the
   universal proof; basis diagnostics are independent checks, not the
   sole proof of arbitrary nonlinearity.
4. Lift each child parity query to global state mask; namespace names and
   preserve first-hit/miss semantics, no invented counts. Bind original
   source SHA, exact leaf mapping, SCC graph, child proof, rewritten ANF,
   whole matrix and observation contracts in a re-derivable certificate.
   Flatten/unflatten scenario inputs/results, reuse native/interpreted
   affine observers with full validation. A cyclic graph may be admitted
   ONLY after this joint proof, not under the existing DAG dispatcher.
5. Test two-way affine XOR feedback, swapped state paths, repeated alias,
   nonlinear feedback which must reject, shared external control,
   late witness, dynamic event boundaries. Compare independent source
   interpreter and hand C++/HDL; then genuine block sparsity / SCC
   scaling beyond a single 63-bit joint block.
