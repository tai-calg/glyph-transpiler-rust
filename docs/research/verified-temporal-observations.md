# Verified temporal observations — 2027-01-01
## Scope
The recovered specialized Glyph virtual verification backend now observes named conjunctions of a mode and literal unsigned counter comparisons, and named pairs of finite typed field equalities. The ordinary Glyph syntax and Rust compilation pathway are unchanged. The explicit verification tool is opt-in and has no host effects; arbitrary temporal logic, observable intermediate side effects, physical control and non-admitted transitions are outside the proof.

## Numeric conjunctions
Input JSON may contain a top-level `queries` array (up to 32):
```json
{"name":"warm_work","mode":"Work","terms":[{"field":"total","op":">=","value":16666666},{"field":"phase","op":"!=","value":0}]}
```
A query is a conjunction over an optional mode (null for any), and typed comparisons of named counters to unsigned literals. With a mode, the list may be empty; otherwise at least one comparison is required. Output reports an exact count over inclusive tick indices 0..N and the earliest tick or null. Scenario assertions `query_never` and `query_eventually` refer to the query name. No score/heuristic estimate is used.

Proof sketch for the compiled fragment:
1. Refine each transition region by every comparison boundary (v, v+1 as appropriate), so both ordered guards and the atomic query truth values are constant on a cell.
2. A multi-tick region jump is admitted only for an unchanged mode and per-coordinate identity, translation, or a constant assignment already equal to that coordinate. Every PRE-state of the jump lies in its certified cell. Therefore the first n−1 POST-states lie in that cell too. The last POST-state may cross a region boundary; count it separately. The initial state at tick zero is counted separately.
3. Exact-state replay preserves all states and observations. Affine replay requires a recurring mode/cell key, no assignment to a nonzero-drift coordinate, and every repeated PRE-state extremum to remain in its original region. Additionally every queried counter's last POST-state must remain in its original refined cell. The new proof bound is the intersection of those integer inequalities and remaining horizon. If the proof cannot authorize a repeat, execution continues without that repeat. This preserves every recorded query truth sequence, including first/last crossing and skipped repetitions. Zero-drift coordinates replay exactly even if reset.
4. The generated native code, ordinary source interpreter diagnostic, checked C++/UBSan, and independent analytic long-horizon cases validate the restricted IR. The certificate is independently reconstructed from the source plus query definitions. The binary input/output fingerprint binds the validated query definitions. No claim of machine-code formal verification is made.

## Finite typed pair equalities
The finite backend accepts a top-level `queries` array (up to 16):
```json
{"name":"phase_overlap","terms":[{"field":"c0b3","value":true},{"field":"c3b4","value":true}]}
```
Both distinct fields must have valid typed finite values. They may belong to the same or different proven closed factors. Each query maintains its own pair of local states and local input snapshots, advancing only when either factor's input dependency changes. A shared input or simultaneous update is handled as a single boundary. Query states do not modify the simulated source state.

For each constant-input interval, each finite local trajectory has a certified prefix and cycle; equality gives a Boolean sequence. For the two sequences:
- enumerate indices 1..max(mu1,mu2)−1 directly;
- on the periodic suffix, identify matching residues x mod a and y mod b; if gcd(a,b) does not divide y−x their intersection is empty; otherwise generalized CRT gives one residue mod lcm(a,b);
- each distinct residue contributes an arithmetic count and earliest hit in the bounded interval. No Cartesian product or global-period simulation is required. Two residues pairs cannot yield the same CRT residue because its two projections identify the pair.
- for short intervals use direct orbit evaluation to avoid unnecessary CRT overhead. The independent native tick engine performs the actual table transition each tick. First hit includes tick 0.

The same query definitions bind certificate and binary protocol fingerprint; a changed valid query is an independently checked different request, not a reuse of a prior certificate identity.

## Experimental comparison (native, same input/observations)
All execution timings include process launch and input/output. Compilation/verification costs are reported separately. G++ -O3 -march=native, five interleaved repetitions pinned to a CPU. The two benchmark scripts also contain independent handwritten C++ reference implementations, with both sequential and specialized versions; they do not call the Glyph transition compiler. Exact output bytes and Python reference observations agreed for every measured path.

### Multi-counter work/pause virtual controller with 6 queries
100M constant: Glyph auto 3.943ms, drift 3.665ms, independent C++ tick 849.324ms (215× auto, 232× drift); strong hand-drift 4.231ms. 100M/1000 events: Glyph drift 3.054ms, tick 763.611ms (250×), hand 5.946ms. Dense 1M/100k events: Glyph auto 21.634ms vs tick 19.940ms and hand 13.840ms (slower). Prep 58.986ms, native build 3987.517ms. 768 refined cells; 2048 independent ordinary-source diagnostic cases. Drift engine skipped 99,999,950 ticks in constant case, 34 region jumps. Source and full results: `scripts/benchmark_verified_region_queries.py`, `docs/research/recovered-region-query-benchmark.json`.

### Phase overlap monitors across 8 clock domains
40 state bits and 16 input bits, periods 13,17,19,23,29,31,4,6; combined period 1,041,872,676 ticks. A 2^56 state/input product factors into 1,024 local transitions. Five pair overlap queries, including same factor, coprime and non-coprime periods.
- 100M constant: Glyph sparse 4.596ms vs C++ tick 5745.421ms (1,250×), independently written hand periodic 5.547ms.
- 100M/1000 sparse input events: Glyph sparse 5.169ms vs C++ tick 5262.438ms (1,018×), hand 5.523ms. Full representation 3.657ms in this run; startup noise and read size are not interchangeable.
- Dense 1M/100k: Glyph sparse 74.199ms vs C++ tick 110.877ms (1.49×), hand 58.080ms (Glyph slower), full format 100.744ms. No blanket advantage.
- Prepare 718.055ms, build 7727.619ms, binary 137,840B. C++ build 1301.789ms, binary 27,104B. Amortization matters.

The hand pair baseline enumerates only each pair period (LCM), not the full coupled period; those near-equal low-millisecond timings may largely reflect startup and are not evidence of superiority over the best hand algorithm. Exact CRT identity removes the need for a global joint cycle, but the specialized handwritten baseline does not need one either. Raw timings, input sizes, exact observations and SHA256: `docs/research/recovered-joint-query-benchmark.json`; reproduction `scripts/benchmark_verified_joint_queries.py`.

## Verification and limitations
Independent reference tests include 100 ordinary source interpreter region trajectories, 60 native query trajectories through five engines with UBSan, analytic 100M query boundaries, u64 max and stride>1, certificate change tests, CLI; finite 500 random CRT/orbit intersections, 100 independent phase arithmetic trajectories, 40 native trajectories full/sparse × tick/routed with UBSan, and analytic 100M overlaps. Numeric queries are conjunctions only; finite queries are pairs only; no general CTL/LTL model checking, cross-resource arbitrary effects, cross-factor numeric queries, or system application performance claim. The old research branch remains partially reconstructed, main is unchanged, and no remote push has been made.

### Independent mature HDL simulator comparison
Recovered Verilator 5.032-1+b2 from an official Debian trixie package. Local extraction only, no global installation. Checked the Debian archive keyring signature on InRelease using sqv, SHA256 for the Packages.xz index, and the package SHA256 238ab4ca84cddd371f113cd549f16f2d65c43e7b4962a763bea1d259158dd3b2. SystemVerilog module independently implements eight synchronous phase counters, with explicit reset and enable channels. A lightweight Verilator C++ testbench (one thread, no trace) collects exactly the same per-field and pair temporal observations. Same input byte stream and output SHA256 as the native C++ comparison; all five interleaved repetitions pinned CPU0 yielded identical observations.
- Constant 100M: Verilator15,450.429ms → Glyph5.068ms (~3,049x).
- 100M/1000 inputs: Verilator11,075.030ms → Glyph5.343ms (~2,073x).
- Dense 1M/100k: Verilator157.532ms → Glyph51.900ms (3.04x).
- Source verification 651.824ms, Glyph build6570.008ms, Verilator build13817.321ms, binaries137840B vs274976B. Standard Verilator cycle evaluation and explicit host observation, not a comparison to a separately hand-specialized HDL model checker. No claim about arbitrary RTL or full applications.
Reproduction script: `scripts/benchmark_verilator_joint_queries.py`; exact raw observations, outputs, and timing: `docs/research/recovered-verilator-joint-query-benchmark.json`.

### Exact bit-parallel finite observation reduction
A local orbit segment's prefix and cycle each fit in a 64-bit word when their lengths are ≤64. Compile typed equality truth bits from the independently checked orbit; verify each path position and per-field digit partition. For 1..64 post-state samples, construct the exact word using prefix slice and rotated periodic pattern repeated by shift/doubling. Popcount gives the number of true states, CTZ gives first hit; for longer intervals count whole cycles and the tail. Pair queries intersect words directly when the interval or common period fits 64 bits. Unadmitted or larger orbits use the prior exact periodic path. No approximate pruning. Negative shifting and shift-by-64 avoided, tested 64-cycle and 64-transient cases in UBSan, native mask and non-mask result bytes equal independent reference. The complete mask summary budget is 16,384 entries. Initially stored each mask pair directly; deduplicated equal pairs into a shared pool with uint16 IDs to reduce memory/size.

A/B benchmark (same source, inputs, oracle, nine interleaved repetitions, pinned CPU). Uncompressed mask source243,752B/binary309,872B; pooled source95,980B/binary186,992B (old unmasked source38,160B/binary146,032B in this build). Pooled dense1M 45.978→41.177ms (10.4% reduction), medium density12.203→10.047ms (17.7% reduction); sparse100M3.421→3.561ms and constant100M2.836→4.438ms (slower). Pool reduced binary 39.7% vs initial uncompressed implementation, but still 28.0% larger than unmasked. Timing varies; retain both raw A/B files. No default silent increase in sparse standalone builds: standalone builder requires explicit `--mask-summaries`; simulation CLI `--mask-summaries auto|on|off` enables codegen only for ≥4096 input events in the batch or explicit on. The event threshold is a practical first heuristic, not a proved universal crossover; all modes have identical semantics. The user may select off to favor code size.

### Shared-state controller: verified overlapping ancestor projections
The previous undirected dependency grouping merges an entire system when every local state reads one shared stateful clock. This rejects the large connected component even if the reverse dependency is absent. New fallback computes each state's directed transitive read closure; maximal closures cover all state fields and are individually checked closed. If the original disjoint grouping is within budget it is unchanged. Otherwise each admitted maximal projection is fully enumerated over its local state/input domain, and compared against the ordinary source interpreter. A state can occur in multiple projections but has exactly one deterministic observation owner. The certificate contains the ownership where not equal to the projection fields.

Proof: let F be the deterministic full transition map and pi_C projection to a closed set C. Structural dependency closure establishes pi_C(F(s,u)) = F_C(pi_C(s),pi_I(u)) for every state/input. For a shared ancestor belonging to multiple closures, each projection therefore equals its corresponding restriction of the same global sequence, by induction from identical initial inputs. Copies need not be independently synchronized at unrelated events; input routing still includes every dependency of the closure, so all shared fields agree at each logical tick. Native and Python final consistency checks compare every copy. Unique ownership prevents double counting. Pair-query residues are taken from each field's owner; the earlier CRT proof remains exact as the sequences are coherent restrictions of the same source. No arbitrary coupled/cyclic component is decomposed without closure; a 12-bit irreducible ring is correctly rejected by the local budget.

Independent shared-clock workload: 8 different phase periods and one root bit; 41 state bits, 17 input bits (2^58 state/input combinations), one undirected component → eight closed projections, 4,096 local transitions, root copied 8 times but owned exactly once. The full-state period with continuously enabled clock is 2,083,745,352 logical ticks. Five temporal overlap queries including shared root and leaves.
- Constant100M: Glyph sparse4.411ms vs independent optimized C++ sequential6288.908ms (~1426x); independent hand-routed4.476ms.
- 100M/1000 input events: Glyph4.579ms vs sequential5300.261ms (~1157x); hand3.728ms (Glyph slower).
- Dense1M/100k: Glyph56.187ms vs sequential87.313ms (1.55x), hand47.371ms (Glyph slower).
- Source preparation2383.196ms, native build28494.571ms, binary449136B. This uncached compile cost is an important weakness, not a free speedup. All output bytes equal including five queries; raw reproducible `scripts/benchmark_verified_shared_clock.py` and `docs/research/recovered-shared-clock-benchmark.json`.
- Verification: 80 independent 16-leaf phase trajectories plus 100M analytic counts, native 30 random 8-leaf trajectories × sparse/full × masked/unmasked × tick/routed with UBSan, ownership tampering rejected, irreducible ring rejected. Full base+recovered suite before package CLI additions: 850 tests,847 success/3 pre-existing skips.

### Native table representation and end-to-end command
Replaced per-orbit dynamically initialized vectors with bounded, immutable uint8 state/field/table data, interned canonical cycle and prefix bytes, and fixed-width orbit descriptors containing offsets, sizes and rotations; read-only spans reference static arrays. Mask summaries remain optional. The renderer checks canonical path reconstruction and field widths explicitly, independently of Python assertion mode. No transition or observation semantics changed.
A/B on the shared-clock 41-bit model, same plan and exact output SHA for all workloads, three interleaved native builds and nine execution repetitions pinned CPU: vector median build30,278.239ms → packed3,008.722ms (10.06x); binary449,136B →125,536B (72.05% reduction), generated source114,020→111,915B. Constant100M4.136→3.810ms; sparse100M4.440→3.269ms; dense1M56.980→57.780ms (slightly worse). The source renderer proof and both native layouts preserve all observations. Reproduction `scripts/benchmark_verified_packed_storage.py` loads exact prior renderer bytes from project history (checks SHA256; handles checkpoint replay changing commit identity); raw `docs/research/recovered-packed-storage-benchmark.json`.

Packaged `glyph-sim` and `glyph-verify-compile` as independent commands, preserving the ordinary Glyph Studio/compiler routes. Scenario format explicitly selects verified backend when auto; mismatches rejected. Optional private content-addressed native executable cache binds generated source and compiler driver/version/target/flags; validates binary SHA, metadata, ownership and permissions, publishes atomically, rejects corruption rather than using it. This is a trusted local cache, not a malicious-binary sandbox. Verification preparation still runs on each call. Demonstrated two 100M-tick shared-clock scenarios with exact matching cold/warm output: prepare330.978→354.036ms, native build2319.011→7.773ms, native execution10.734→6.294ms; actual warm end-to-end still includes source verification, so no 100x app claim. Fresh wheel locally built and installed (no global install) and the actual installed glyph-sim command returned PASS; glyph-verify-compile help worked. New example `examples/verified_shared_clock_bank.glyph` plus `examples/verified_shared_clock_scenarios.json`. Full regression 852 cases,849 passed/3 previous skips; targeted packed, directed-closure, mask and query tests confirmed.

### Finite native batch and source proof preparation
The finite backend now admits a bounded multi-scenario native batch (≤256 per request, 64MiB input budget, strict item fingerprint/length), preserving the same single scenario binary format internally. CLI chunks only at this byte cap; batch results are verified against individual observations and are published atomically on successful completion. 32 shared-clock scenarios ×100M ticks (3.2 billion logical ticks) with varied initial states and 0–7 events: nine interleaved repetitions, separate native processes81.561ms → one batch8.016ms (10.17x reduction), exact aggregate SHA256. Input bytes7072→7376 (small container overhead), verification prep2540.466ms and native build3406.245ms separate; no claim of 8ms total cold workflow. Native batch vs single, tick/routed and UBSan, malformed trailing input rejection, and 12-scenario CLI one-process verification exercised. Raw `recovered-finite-batch-benchmark.json`.

Profiled the shared-clock proof preparation: 4096 ordinary interpreter invocations consumed 7.494 of 8.144s under cProfile (92% cumulative). Optimized the *ordinary* independent reference evaluator only for overlapping projections: conservative raw AST read-key memoization at original output constructor children and guard expressions, independent of the optimized IR. All ordinary invocations/output arguments still evaluate; repeated deterministic pure expressions may reuse their exact value for equal typed read inputs. Unknown/nonlocal AST forms bypass memo; cap65536 entries. Cache keys reused within a single invocation and field access map retains ordinary first occurrence semantics. No shortcut based on optimized transition result. Full vs memo certificate bytes identical and 200 ordinary runtime output comparisons + ordered guards verified. A/B five interleaved pinned runs: 41-bit shared-clock full1810.976 → memo850.238ms (53.1% reduction), independent348.296→232.105ms; earlier unoptimized memo variant regressed independent380.921→655.193ms, retained raw negative result. Production choice conservatively enables memo only for overlapping layouts, otherwise full ordinary reference; explicit internal comparison `memo_reference=False|True` remains. Raw `recovered-source-reference-benchmark.json` and previous `recovered-source-reference-v1.json`.

Verification status at 13:48: prior clean full regression852 tests/849 passed/3 existing skips. Batch-inclusive full run854 tests had one failure solely due generated glyph_rust.egg-info from wheel packaging, 850 passed/3 skips/1 residue assertion; removed only generated metadata and reran exact failing test successfully. Batch/CLI/cache focused tests6/6; latest memo-reference tests2/2 including forced memo guard case, identical complete certificates on both benchmark models. A clean full regression including the final memo refinement is still to be executed on next wake, rather than treating the partial rerun as a clean full suite.

### Shared-clock HDL comparison and clean regression (13:56)
Current packed native executor was compared to a separate synchronous SystemVerilog realization of the shared-root 41-state-bit, 17-input-bit phase model. The root bit is toggled by a control input; on the same clock edge, each leaf uses the *pre-state* root enable and its own reset/enable. Verilator 5.032, five interleaved repetitions pinned CPU0, one thread, no tracing, identical encoded input streams and the exact same output SHA256 for all three workloads as the independent C++ shared-clock benchmark.
- Constant 100M: Verilator15,496.144ms → Glyph3.768ms (~4,113x).
- 100M/1000 events: Verilator11,494.986ms → Glyph7.928ms (~1,450x).
- Dense 1M/100k: Verilator131.532ms → Glyph57.275ms (2.30x).
- Source verification/preparation1089.199ms, Build Glyph4049.162ms vs Verilator14264.461ms, executable137904B vs274976B. This is one admitted virtual model and explicit observation semantics, not an arbitrary RTL/full-system speedup. Raw `recovered-verilator-shared-clock-benchmark.json`; reproduce with `scripts/benchmark_verilator_joint_queries.py --shared-clock --verilator ...`.
- Clean full regression after v6 (no packaging residue) completed 856 tests, 853 passed, 3 original skips.

## GF(2) affine verifier (initial fixed-input specialization)
New separate verified-affine backend accepts pure flat Boolean transition products (≤63 state and ≤6 external input bits initially). For each external input vector, structural affine Boolean rules prove every state output of the form A·x xor c; nonlinear products are refused. Augment x with a constant 1, and represent the map as packed GF(2) matrix columns. Composition/squaring gives binary powers; the next state after a span of n equal-input ticks is obtained by O(log n) matrix applications. There is no finite state enumeration or assumed cycle length. Typed lowering is checked with ordinary independent AST invocation on zero, each state basis vector, all ones and additional fixed random vectors for each input; these samples diagnose translation errors, not prove affineness (the structural rules do). Certificate recomputes from source, input matrices, and query definitions.

New parity observation semantics: `first_hit` and `first_miss` over inclusive ticks for any XOR of distinct Boolean state fields and a Boolean target; CLI supports `query_always`, `query_never`, `query_eventually`, and final Boolean fields. Under fixed input, augment dimension d=n+1. By Cayley-Hamilton the sequence l·M^k·z satisfies a recurrence of order ≤d. The target mismatch/hit indicators are linear functionals of augmented z, so if either indicator is zero for d consecutive samples it is zero thereafter for that input segment. Simulate at most d post-state samples to find the exact first hit/miss, or all when segment shorter; jump remaining state by powers. Reapply at each input event. **No exact arbitrary parity hit counts are promised**: this is a different explicit scenario format, with no approximate or silent substitution.

Independent dual 31-bit shift-register plus parity flag (63 state bits, coupled via flag), reset/enable/data injection, 3 parity queries:
- Constant100M: Glyph7.415ms vs optimized C++ sequential891.939ms (120x), independent hand GF(2)4.066ms (Glyph slower), Verilator5725.822ms (772x).
- Sparse100M: Glyph7.711ms vs C++698.233ms (90.55x), hand5.435ms, Verilator5658.406ms (734x).
- Dense1M/100k: Glyph40.782ms vs C++19.198ms (slower), hand19.146ms, Verilator61.747ms (1.51x).
- Source prep90.376ms, native build2370.606ms, binary60080B; all exact output bytes matched the independent hand, sequential, and independently written Verilator HDL testbench on five interleaved repetitions. No full-application claims. Native batch vs independent tick, 100 ordinary AST trajectories, 64-dimensional boundary/long invariant, certificate tampering, nonlinear rejection, nonzero state guard affine example, UBSan and CLI PASS/FAIL/certificate verification. Raw `recovered-affine-benchmark-v1.json` (initial version); reproduction of its original backend retained in commit history. Next: separate nonlinear control bits from linear data bits automatically; widen packed dimension without exponential external input enumeration.

### GF(2) v2: canonical ANF and automatic control/data partition
The first implementation enumerated every external input, limited to six bits. V2 proves canonical multilinear algebraic normal forms (ANF) over all state and input variables: XOR is symmetric difference, AND multiplies monomials with Boolean idempotence x²=x, and OR/NOT/ordered guard selection use exact Boolean identities. Bounded intermediate terms/work reject unhandled expression explosion rather than approximating. This admits cancellation of disguised nonlinear expressions (e.g. XOR written using AND/OR).
- A surviving monomial with two or more state variables is rejected: its nonzero ANF coefficient as a function of input cannot vanish for every input. A monomial with one state variable forces every input variable in that monomial into the control set. Remaining input-only monomials impose graph constraints: at most one unfixed data variable may remain per monomial. A bounded deterministic exact vertex-cover search chooses the smallest extra control set, with total control bits ≤6.
- Fix only those controls. Each residual polynomial has degree ≤1 over state and remaining data. A homogeneous lift (x, data, 1) gives a linear matrix, with held data and constant dimensions exactly invariant between events. Change them only at input boundaries. Supported up to 63 state and 63 input bits, augmented width ≤127. Purely linear data has no control enumeration. The proof certificate contains canonical ANF rows, control/data positions, matrix columns, and query recurrence witnesses; recomputation and ordinary full source basis+random diagnostics independent of the matrix.
- For parity query row l, find exact first linear dependence of l, lA, ..., using GF(2) elimination with polynomial coefficients and recheck the relation on raw Krylov rows. If polynomial q annihilates this row on the state block, q(t)(t+1) annihilates its homogeneous lifted functional with held data/constant. Thus degree(q)+1 consecutive samples suffice to prove absence of an opposite parity until the next input event. This reduces the enabled-mode bank bounds to 32/33/32 and reset/hold to 2; maximum bound n+1 regardless of data width. A late first hit at tick62 with 63-bit state is verified. Counts remain outside this backend's semantics.
- Native separated powers: for x'=Ax xor b (b computed by control-mode data affine map), use A_k=A^(2^k), S_k=I xor A xor ... xor A^(2^k-1). Double A and S and verify every state/offset column against the full homogeneous square. Then apply x <- A_k x xor S_k b for each set bit in the requested span. This keeps hot execution in 64-bit state registers, rather than 128-bit homogeneous vectors, and handles zero/identity A exactly. Alternative `--affine-layout augmented` preserves independently tested original layout.
- Native one-step and input offset lower to exact shift-mask groups by bit displacement d=i-j. For every column, reconstruct its output bits from the masks before emission. Generate XOR of masked shifts; use generic matrix columns if >12 groups, an efficiency choice only. The 63-bit wide example's enabled state map has six shift groups and input map four. C++ emits native ISA through ordinary compiler, not a verified full machine-code backend yet.

Independent 63-state/63-input-bit two-lane shift bank with all 61 linear data bits used, shared two control bits, 4 matrix modes rather than enumerating 2^63 input vectors, 125-dimensional homogeneous proof. Five pinned repeated runs compare independent C++ direct bitwise tick, hand matrix jump and separate Verilator HDL; identical output SHA including all three parity queries.
- Constant100M: augmented4.464ms, separated3.579ms, C++ tick828.382ms (~231x vs separated), hand5.813ms, Verilator6616.998ms (~1849x).
- Sparse100M/1000 events: augmented7.309ms, separated4.455ms, C++611.304ms (~137x), hand3.224ms (hand faster), Verilator6300.503ms (~1414x).
- Dense1M/100k: augmented110.973ms, separated41.639ms, C++23.754ms, hand22.840ms, Verilator78.071ms. No blanket advantage.
- Separation source105620→60136B, native88752→68272B, build3823.044→2760.780ms, source proof prep178.749ms. Raw `recovered-affine-wide-benchmark.json`.
- Same-plan A/B of generic separated vs verified shift-mask groups, nine pinned interleaved repetitions: constant2.431→2.522ms (slightly slower), sparse4.187→3.626ms (13.4% reduction), dense42.127→22.068ms (47.6% reduction), exact SHA agreement and independent prior HDL output. Binary68272→64176B. Raw `recovered-affine-bitwise-benchmark.json`; don't compare absolute times across two CPUs as if matched measurements.
- Tests cover ANF cancellation/cover optimality, nonlinear and >6-control rejection, 40-bit all-linear input, 63×63 wide mode with ordinary AST diagnostics/trajectories, certificate and recurrence tamper rejection, all three native layouts tick/jump with UBSan, maximum homogeneous 127-bit boundary, late witness, full CLI 3-scenario PASS in both layouts. Current focused 14 tests pass. Full regression before final two boundary tests/CLI layout additions 867/864/3 original skips. New examples `verified_affine_wide_bank.glyph` and `verified_affine_wide_scenarios.json`; explicit affine scenario format.

## Restricted direct x86-64 machine-byte translation validation
For a certified affine control mode, extract either the state linear block A or the linear input-offset block B. Constant bias is separately recorded; the machine kernel implements only the selected linear block. Lower the exact shift-displacement groups to direct x86-64 bytes (System V AMD64: RDI input, RAX return, RCX/R8 scratch). Allowed operations are only fixed-register moves, immediate masks, fixed logical shifts, XOR and terminal RET. No branch, call, callee-saved register write, or data memory load/store (ordinary RET stack semantics assumed). Candidate emitter tries mask-first vs shift-first encodings, immediate widths, and direct accumulator/first-term choices; each selected byte stream must independently decode to the exact certified linear map. This is an initial deterministic code-size candidate search, not AI search or runtime autotuning yet.

Independent decoder validates actual opcodes and immediate widths/counts, rejects unknown/truncated/trailing bytes and undefined scratch reads, and computes each register's 64 GF(2) basis columns. All accepted operations are linear with fixed masks/shifts, so equality on **all 64 basis vectors** proves equality for every possible 64-bit input, including unused high bits. A source-bound machine certificate includes original affine-plan SHA, control mode, kernel kind, constant bias (not in kernel), symbol and byte SHA. `glyph-verify-x86` emits .S containing exact .byte directives plus certificate and can check a linked ELF64 x86-64 symbol by reading its exact bytes through the executable PT_LOAD mapping. Thus validates final linked kernel bytes, not merely assembler source. This depends on the explicitly modeled narrow x86 semantics, ABI/RET convention and source proof; **not** a verified whole binary, compiler or hardware execution model. The production simulator still uses verified C++ generated kernels; direct linked ASM is a separate research artifact pending stable advantage/integration.

Independent generated C++ shift-mask and manually written bitwise functions, all noinline/same ABI. On the 63-bit wide-bank enabled mode, direct state and data kernels verified from actual linked executable, and 5,065 runtime input vectors (all basis plus 5000 independent random and zero) exactly matched mathematical reference, compiled C++, hand. Candidate search shrank emitted state125→122B and offset92→77B; compiled C++ sizes95/55B, hand118/31B. Seven interleaved pinned trials of 100M updates in one executable:
- State-only compact direct401.922ms, generated C++433.444ms (7.3% time reduction), hand616.690ms.
- Mixed state+random-data compact direct510.550ms, C++461.029ms (10.7% slower), hand558.928ms.
- Earlier baseline emitter run: direct state325.665 vs C++297.478ms; mixed623.010 vs592.245ms. Absolute timings across runs vary; no stable speedup or claim of hand superiority, and not comparable to full simulation jumps. Raw `recovered-x86-shift-v1.json` and `recovered-x86-shift-benchmark.json`.
- Targeted proof tests: small random matrices, tampering, actual linked machine bytes and 1065 runtime vectors, source-bound CLI linked verification/tamper rejection. All 3 pass. Proof-focused full 870 tests completed 867 passed/3 original skips *before* the new x86 tests; next clean all-suite run expected 873.

## Heterogeneous typed product observer (v9, 2027-01-01)

`glyph.verified_hybrid` recognizes a top-level pure constructor whose
arguments are calls to certified child next-state functions. Each child receives
only the component of the original pre-state whose next state it returns, and
one declared input product. The state and result types and exact field paths
are checked against the original compiler AST. The proof is pointwise:
for each component p, projection p(F(s,x)) = F_p(p(s),q_p(x)).
Applied inductively at every tick, including each piecewise-held input
interval, this proves preservation of each child trajectory and its admitted
observation semantics. Shared top-level input fields are allowed, and event
patches fan out to every proven consumer. Cross-state coupling, conditional
top-level dispatch, arbitrary calls, unused inputs, and cross-component
temporal predicates are not admitted by this version. The ordinary Glyph
language/compiler and its existing unsupported paths are unchanged.

A hybrid observation contract explicitly selects region, finite, or affine
for every field (rather than silently changing observation semantics).
Region and finite counts are exact including tick 0; GF(2) provides exact
first-hit and first-miss and not counts. A combined certificate records each
child's full re-derivable certificate and the source-bound field routing;
`glyph-verify-compile --backend hybrid --function step --queries components.json
--certificate hybrid.json` / `--verify hybrid.json` regenerates and compares
the full certificate. Example:
`python -m glyph.verified_sim_cli examples/verified_hybrid_system.glyph
examples/verified_hybrid_scenarios.json --function step --output result.json`.
The example combines a numeric region schedule, 63-bit affine bank and
three-mode finite logic, with nested event routing.

An independent packed C++ -O3 tick implementation and the integrated native
backend agreed on every final state and all 14 observation families in two
100M-step scenarios. The initial full CLI trial (raw
`recovered-hybrid-benchmark.json`, script `benchmark_verified_hybrid.py`)
was 3.30x warm median, not 100x; cold including ordinary C++ build was 0.19x.
Native execution alone was 6.1--14.9ms. Full workflow timing matters:
Python startup, source proof, compilation and process launches dominate the
already accelerated loops. This trial overlapped a regression run for some
warm measurements; repeat without competing work before claiming stable speed.
The independent C++ baseline is a manually packed tick loop, not a hand-coded
closed-form algorithm.

The `HybridSession` API then retains exactly one immutable source and
observation contract in a private in-process compiled snapshot. New scenario
values, input events and assertions undergo validation on every run. New
source or queries require a new session; no persistent external service or
secretly stale source cache. A validated cache binary is copied into the
private session directory so eviction of the external cache does not mutate
the session. Child compilation may use bounded parallel jobs (1--4).

### Session and no-build execution measurements

The immutable in-process native session removed per-batch source verification
and child rebuild/re-cache checks (dynamic scenarios still validated). A
first isolated run yielded 126.46--131.90x median versus the independent
packed C++ tick executable, warm run ~11ms for two 100M scenarios. Parallel
private build reduced 10.72s to 4.35s. A repeat yielded 80.89--93.46x, so
the native session's >100x claim is not stable.

A second executor uses exactly the same verified child plans through their
Python reference observers; it shares input encoding/validation and assertion
handling with the native route rather than using separate logic. No C++
build, process, or external service is needed. Select
`--hybrid-executor reference` on the CLI or
`HybridSession(..., executor='reference')` in an existing Python process.
It admits only the automatic exact observation algorithms, not a mislabeled
tick engine. Every run still validates the scenario and observation contract.

Raw repeated measurement: `recovered-hybrid-executors-benchmark.json`.
All final states and 14 observation families matched the same independent
packed C++ implementation. C++ process median 1324.83ms; interpreted IR
session run median 6.01ms = 220.46x, setup 70.93ms, no build, zero native
processes. Cold in-process setup+first run vs C++ compile+first run:
24.45x. A fresh command-line invocation including Python process startup
was median 379.81ms = 3.49x (no claim of 100x whole new-process workflow).
This is a fixed two-scenario sparse-input workload; the hand-coded optimal
closed-form baseline and dense-event crossover remain to be measured.
For this workload exact algorithmic reduction dominates instruction-level
optimization. The next structural milestone, not yet implemented, is
finite-controller→affine-data periodic coupling (see
`hybrid-periodic-dependency-plan.md`).

## Coupled finite controller → affine data path (v10, 2027-01-01)

The earlier independent-product limitation is removed for one narrow,
explicitly typed pattern. The top-level source constructs exactly two
next-state children. The controller has a closed finite next function whose
input is external. The affine child receives its own previous state and a
product whose Boolean fields are direct old-state controller outputs or
direct held external input fields. The source verifier rejects any data→
controller feedback, arbitrary expression in a wire, new-controller-state
call, conditional top-level construction, unproved field route, unused
external leaf, other effects, or full controller domain >256. The child AST
proofs, direct wiring and observation contracts are bound into a re-derivable
certificate; no approximate semantics are introduced.

For each held external input segment, derive and verify the controller's
bounded reachable orbit. Specialize the affine child's certified augmented
columns to state+homogeneous constant for each input phase. If the controller
orbit has transient mu and period lambda, compose prefix maps P_k and whole
period M. The data state after j periods + k phases is P_k M^j z. This gives
exact final state via binary powering. To prove absence of an unresolved
parity hit/miss, construct the actual Krylov **state span** of z,Mz,... until
the first checked linear dependence. Its coefficient witness is independently
recomputed; the span is invariant under M. For each phase the pullback of
the required Boolean indicator must annihilate every span generator.
Chronological sampling plus this invariant proves earliest occurrence or
absence, including partial final periods, transient, initial sample, and
input changes. This is stronger/more economical than constructing a separate
annihilator for every phase/row. Finite controller counts and query results
are independently recomputed by the existing finite observer and required
to agree with the exact driving-orbit final state. Affine hit/miss counts
are not invented. Within-segment cache and cross-segment caches are bounded;
short intervals execute their specialized matrices directly instead of
building period powers.

Example: `examples/verified_coupled_periodic.glyph`, events/queries
`examples/verified_coupled_periodic_scenarios.json`. Use
`python -m glyph.verified_sim_cli <source> <scenarios> --function step --output result.json`.
Certificate through `glyph-verify-compile --backend coupled --function step --queries components.json --certificate coupled.json`,
and standalone `--verify coupled.json`. The default is the exact interpreted
period observer. For very dense events an explicit `--coupled-executor native-tick`
(optionally private cache) uses generated controller table, exact affine
columns verified as grouped shifts or fallback generic columns, and identical
observation assertions. It is a real tick fallback, not a periodic-jump claim.

Results:
- Arithmetic core tested on 120 random eventually periodic input schedules,
  late witness at tick 60, no-witness and 100M final partial period; whole
  original source AST tested on 80 randomized controller/data trajectories,
  including inconsistent initial phase/gate, zero/short horizons, event
  changes, incorrect wiring and changed certificate/source rejection. Native
  fallback checked against 30 random 63-bit coupled scenarios, malformed
  packed binary/trailing data and direct patch byte equality.
- Two fixed 100M scenarios: independent C++ -O3 packed tick and separately
  hand-coded alternating-controller phase/power algorithm both agreed with
  all **9 observation families and full final state**. Initial Glyph
  session 16.72ms vs C++ tick1647.35ms=98.51x, hand6.66ms; after state-span
  optimization, session8.30ms vs tick1348.92ms=162.48x, hand3.18ms (hand
  still 2.61x faster). Full fresh CLI310.22ms=4.35x, first in-process
  setup/run vs C++ compile/run30.90x. Different trials and timing noise;
  no claim of stable 100x against a hand-designed algorithm.
- Dense stress: 100,000 ticks and 9,999 external events. Exact against a
  distinct independent packed C++ implementation. Initial periodic-reference
  session median2132.69ms; short-span/cache revision ~1.19s. Native fallback
  originally ~88--98ms incl JSON/event conversion. Packed event format
  changed from 24 bytes to 6 bytes in this workload (timestamp32,
  controller input index8, external leaves8), 60,082-byte batch instead of
  ~240,064 bytes. The exact compressed input delta encoder updates validated
  mixed-radix controller input indices and external input bitset in place,
  avoiding rebuilding and revalidating all unchanged leaf fields.
  Full native batch with new inputs median28.73ms vs independent C++7.90ms
  (still ~3.63x slower). Prepared immutable packet execution median4.26ms
  vs C++7.90ms, but excludes packet preparation27.12ms and build1131.78ms;
  no stable generic win. This separates source proof, transfer, preparation,
  native execution and end-to-end costs.
- Raw `recovered-coupled-benchmark[-v1].json` and
  `recovered-coupled-dense-v1..v4.json`; reproducible benchmark scripts.
  Final full regression initiated after all code modifications. Next
  milestone: generalize one finite controller→multiple affine children,
  derive shared orbit once, then broaden to typed acyclic dependencies and
  test actual representative virtual design workloads; preserve strict
  rejection of arbitrary feedback until a sound method exists.

### Identity-phase collapse and data-bank topology
An additional exact simplification detects whether all nonidentity
specialized phase matrices are *the same matrix*, by comparing the columns.
The period then reduces to an effective update count; identity phases
cannot create a new first occurrence. Map the j-th active update back to
its original phase completion tick, and certify unresolved indicators with
the same closed Krylov state span. This is automatic, not a hardcoded
enable field or a hand-written clock rule. Repeated sparse two-child
measurement yielded 191.54x vs packed C++ tick, 8.49ms session vs hand6.76ms;
timings varied and no stable gain over prior 8.30ms is claimed.

The bank extension glyph.verified_coupled_bank generalizes the typed
source tree to one finite control root and 1..16 affine children, arbitrary
direct held Boolean leaf routes and shared external fields, any child
ordering, with one controller orbit derived per event segment. Identical
function/query source proof, specialized columns and exact squared matrix
powers are shared across children even when their initial data states
differ. No data feedback or cross-child temporal predicates are admitted;
bank native dense execution is not implemented (single-child native tick
fallback remains available). The optional source shape remains ordinary
Glyph; source certificate re-derivable via --backend coupled-bank.
Example: examples/verified_coupled_bank.glyph and corresponding scenario
file; glyph-sim --function step --output result.json.

40 randomized whole original source trajectories with three affine
children, shared-input routing and tampered/invalid topology rejection;
long-horizon eight-child 504-bit data case; CLI and certificate tests.
Two independent packed C++/hand-optimized benchmarks of 8 distinct
63-bit affine states with shared finite controller, two 100M-tick scenarios,
all 30 observation families and every final state matched. Before shared
matrix power cache: median Glyph41.74ms vs tick7775.49ms186.29x,
hand6.64ms; after power-cache: median39.72ms vs tick8502.66ms214.05x,
hand13.90ms. Whole fresh CLI 454.94/530.71ms =17.09/16.02x.
The platform timing is noisy; the method reduces duplicate work (two
shared power keys across eight data paths in each scenario) but numerical
speedup from cache alone is not established. Hand algorithm remains faster.
Raw both trials recovered-coupled-bank-benchmark[-v1|-v2].json and
reproducible script. Further work should derive an explicit typed dependency
graph and SCCs rather than accumulate top-level topology special cases:
see typed-dependency-graph-next.md.

Regressions: v9 final877 tests (874 pass +3 skips), pre-bank v10 full885
(882 pass +3 skips). Final bank/collapse/cache regression is a separate
run after latest edits. The entire body of research remains on an isolated
branch, no remote push.

## Joint affine feedback, semantic partition and cross-block observations (v12, 2027-01-01)

The original conservative dependency graph rejected all data feedback.
The new joint-affine proof admits genuine mutual dependencies only when
the original source equations are globally affine under the explicit
held external controls. Each child is normalized into canonical Boolean
ANF by the ordinary pure source AST. Direct old-state and external Boolean
leaf wiring is verified, then substituted into the local ANF: monomial
multiplication uses set union (x²=x) and GF(2) terms cancel. No child control
wire pointing to another child's state is treated as a fixed external
input. Partitioning into held nonlinear control inputs and linear data
inputs is performed on the **joint** global ANF. Any surviving product
of two state variables is rejected. The existing homogeneous affine
matrix builder is shared with the ordinary affine backend. An independent
callback invokes the whole original nested Glyph source over fixed-control
basis/all-ones/random cases and flattens the actual results; this is an
independent diagnostic in addition to structural ANF equivalence.
Source SHA, old-state leaf routes, local/global ANFs, control/data and
matrix/query certificate are re-derivable. The source language is unchanged.

Closed weak components can be proved jointly in separate blocks when
the original conservative graph has no edges crossing them; e.g. two
62-bit feedback SCCs (124 total state bits). A zero-external-input block
is admitted internally, with no fabricated held inputs. The public ordinary
affine function still requires its existing flat product interface.
The graph dispatcher chooses joint-affine / joint-partitioned for such
all-affine dependency topologies rather than incorrectly rejecting all
cycles or treating them independent.

Semantic partition is stronger: compute the actual global canonical ANF,
derive nonzero state dependencies at **leaf** level, and partition exact
closed groups using union/find. Raw syntactic graph may be connected
(even one large SCC) but alias cancellation can remove dependency edges.
A 128-bit raw SCC with cross-lane wires that cancel reduces to four
independent 32-bit blocks; a single 96-bit child product can likewise
partition to three32 blocks. Raw local normalization may inspect 128
state/input fields, global variable budget4096 and aggregate term
budget32768; each generated matrix block remains ≤63 state and ≤63
input bits. No approximate or heuristic independence. Every rewritten
global ANF is bound into the source certificate; each block matrix is
validated against the original full source with unrelated leaves set to
a fixed zero diagnostic (irrelevance follows from canonical support, not
from these samples). A genuinely non-affine or over-width connected
dependency block is still rejected. Query co-location is attempted by
incremental exact state/input budgets.

A parity query spanning blocks too large to co-locate no longer forces
false rejection. It is evaluated as an indicator row on the concatenated
block-diagonal homogeneous held-input state. The cross observer checks
the first Krylov dependence of the actual vector sequence, establishes
invariant span closure, and verifies the unresolved indicator annihilates
all basis generators. This proves first hit/miss or absence across the
remaining segment, even if the joint dimension exceeds an affine matrix
block. Explicit D≤4096 bound, chronological inclusive sampling and event
boundaries. No dense joint matrix or state Cartesian enumeration.
No query counts invented. This implementation exposes cross-block parity
within one declared child observation contract; arbitrary global queries
across separate child contracts are not a public interface yet.

Native execution: exact independent affine block observers can be linked
in separate private C++ namespaces into **one process**, with ordered
outer certificate fingerprint and preserved nested binary batch identity.
Corrupt/truncated/trailing outer payloads reject without a completed result.
Proof-source snapshots, exact squared powers and native binary reuse are
available in JointSession/PartitionedSession; new scenario values, times,
patches and assertions still validated. This is not a proof of arbitrary
compiled machine-code instructions; the earlier restricted x86 byte
validator remains a separate narrow experiment. Standalone native affine
rendering remains compatible.

CLI examples: verified_joint_feedback.glyph, verified_semantic_cancelled_graph.glyph,
verified_cross_parity.glyph and respective *_scenarios.json. Backends:
joint-affine, joint-partitioned, semantic-affine, or graph automatic
dispatch; glyph-verify-compile --backend <name> --function step --queries
components.json --certificate proof.json / --verify proof.json. Optional
--joint-executor native selects native exact affine (single combined
process for up to16 partition blocks); larger block counts retain
individual native paths on explicit native selection or interpreted default.

### Measured evidence and limitations

- Graph-inclusive previous full regression 892 tests/889 pass+3 existing
  skips; subsequent joint, semantic, multi-native, cross observer focused
  tests 12/12. Two original feedback child ANFs can alias-cancel otherwise
  nonlinear terms; deliberately genuine nonlinear state feedback rejects.
  80 randomized full original source feedback trajectories, wide 62-bit
  native/reference exact, 124-bit two-component validation, 100 randomized
  wire substitutions exhaustively evaluated, semantic SCC/leaf/query
  tests including wide single child and corrupt combined binary envelope.
- 62-bit mutual feedback, 2×100M ticks, all 4 parity observations and final
  state match independent packed C++ -O3 tick AND hand matrix powers.
  Initial interpreted proof session99.73x vs tick (17.14ms/1709.72ms),
  hand8.53ms faster. Reused powers/native executable: reference8.84ms
  (157.75x), native5.62ms (248.01x), baseline1393.75ms, hand4.63ms
  still faster. First source prep260.96ms, native build2533.21ms in repeat.
- 128-bit raw SCC cancellation to four32 blocks, 2×100M ticks, all8
  observations exact. First semantic session7.25ms vs packed C++2733.72ms
  =376.93x, hand3.55ms; fresh CLI407.95ms6.70x. Repeat reference7.42ms
  =368.08x, single native multi-process (one process, all blocks)7.84ms
  =348.51x, payload1040 bytes. Hand10.20ms in repeat was slower than
  Glyph, unlike first trial, so no stable hand superiority claimed.
- Independent Verilator5.032 clocked SystemVerilog (no hardware I/O):
  actual 2×100M clock cycles; feedback and cancellation both exact
  full state and observations. Feedback median13348.89ms vs Glyph native
  session21.81ms612.06x, cancellation12632.31ms vs20.19ms625.67x, two
  replications each. HDL builds9.33/9.29s, Glyph proof262.80/160.74ms
  and native build2643.67/4233.93ms. No VCD/waveform output (matching
  observation semantics); no broad simulator replacement claim.
- 128-bit single child with four32 semantic blocks and an across-block
  parity query, 2×100M ticks, exact 9 observations including absence
  proof and event-induced hit. Independent packed C++ tick1438.76ms,
  hand9.18ms, Glyph reference12.13ms118.64x, one native process+
  exact cross proof9.27ms155.25x. Cross proof requires ~1.2–2.2ms
  in trials; direct-sum augmented dimension136, verified absence rows.
  Native/hand similar within timing noise, not stable win. Initial
  proof166.57ms and native build5290.35ms separately.
- Raw benchmark JSON and scripts under docs/research and scripts.
  Full regression after all v12 changes initiated separately. No remote
  push, no arbitrary general application 100x, nor arbitrary nonlinear
  cycles claimed.

Next structural challenge: typed graph clusters with multiple closed
finite controller roots driving affine children, numeric guarded region
under periodic finite control, exact fallback/cost-driven portfolio.
Only admit proven block structure and budget; mixed feedback involving
nonlinear state requires a different exact proof. Use held-out
representative virtual design workloads and strong hand baselines, no
claim from extrapolated kernel timing. AI candidate exploration behind
proof and empirical selection remains future work.
