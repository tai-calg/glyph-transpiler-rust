# Native source-to-result shared library (experimental, Linux)

Build the same compiler as a reusable CPU-native shared library:

```sh
glyph-native-direct-build --shared --output ./libglyph-direct.so
```

The build prints the independently recordable library SHA-256. The
public C header is `glyph/resources/glyph_native_direct_api.h`.
An example C or Rust application can load/link the shared library and
call the four versioned entry points directly. The library uses the
platform OpenSSL crypto library. Only the public ABI is exported.

The API is synchronous. It accepts original source, function name, JSON
contract or an exact pinned binary packet and sidecar in caller-owned
memory. Every call derives the proof from source anew and verifies
runtime structure, inputs, all observations, assertions and results.
There is no persistent source hash→result cache and no execution of
effects. No subprocess or file publication is needed. The original CLI
uses exactly the same internal runner and still publishes the existing
artifacts atomically.

`glyph_native_direct_run_v1` returns 0 when all assertions pass, 1 when a
well-formed completed result contains a false assertion, and 2 when the
input is rejected. The result handle owns all output bytes; get an exact
byte span with `glyph_native_direct_get_v1` and release the handle using
`glyph_native_direct_destroy_v1`. The caller must provide valid memory
regions for the duration of a call, copy any output needed after
destruction, and avoid concurrent destruction of the same handle.
Different invocation handles do not share mutable proof or scenario data.
An invalid or untrusted native library cannot be made safe by this API.

Python uses the pinned library through:

```python
from glyph.verified_native_direct_library import NativeDirectLibrary
native = NativeDirectLibrary("./libglyph-direct.so", trusted_sha256)
ok, artifacts = native.run(source_bytes, spec_bytes, "step")
```

The Python wrapper returns exact bytes for the CLI's plan, packet,
result, certificate, report, and optional original-source/auto-contract
artifacts. It copies the returned spans before destroying the native
handle. To use prepacked input, pass `packet=...` and
`packet_sha256=...` with the metadata described in
[Native pinned binary input](verified-native-packet.md). To opt into
the narrow closed-source projection, pass `pure_island=True`.

The native library removes process launch, file duplication, and CLI
publication costs. This is not a proof of the generated machine code,
and it does not remove source proof or input-dependent computation.
Measure loading/building, input preparation, warm calls and full
application latency separately.

## Example C and Rust clients

```sh
cc -std=c11 -O3 -Iglyph/resources examples/native_direct_consumer.c \
  -L. -lglyph-direct -Wl,-rpath,'$ORIGIN' -o glyph-c-consumer
rustc --edition=2024 -C opt-level=3 -L native=. -l dylib=glyph-direct \
  -C link-arg="-Wl,-rpath,\$ORIGIN" examples/native_direct_consumer.rs -o glyph-rust-consumer
```

Both clients accept `source sidecar packet trusted-sha function [island]`
and emit the exact binary result on stdout. These examples load input files
once; real applications can construct the input buffers directly in memory.
The pin must come from a trusted source, rather than trusting a packet simply
because it can hash itself.

## Explicit prepared proof handles

When an application repeatedly executes the same source and observation
contract, it can explicitly prepare the proof once and reuse the immutable
handle. This does not cache results, select by a source hash alone, or infer
input similarity.

```python
with native.prepare(source_bytes, contract_json_bytes, "step") as program:
    proof = program.artifacts()
    ok, result = program.run(sidecar_bytes, packet_bytes, trusted_packet_sha256)
```

The contract is the explicit `format` + `queries` or `components`
object, without scenarios. For an automatically resolved contract, use the
previously resolved explicit observation contract. The prepare operation
copies the source, validates it, and derives the exact proof. It exposes
the plan, proof certificate, observation contract and optional projected
source; it does not execute a scenario. The region runtime's checked
immutable native structure is also retained. The multi-control route still
validates its native plan structure during each run.

The prepared handle binds source, function, observation contract and
packet fingerprint. Every subsequent run validates the exact contract,
packet SHA-256, input values, horizon, all events, work limits, binary
result and assertions. Distinct packet scenarios and assertions are allowed
under the same contract. A different source/contract is rejected, even
when the caller repins the packet. Rejected calls do not poison the
prepared handle. The Python context manager waits for active invocations
before destroying the handle; C callers must manage that lifetime
explicitly. Separate result handles own their output independently.

The certificate marks `source_proof_reused`; plan, packet, result and
report are byte-identical to the per-invocation proof route. Reported warm
timings must include the amortized preparation cost separately. There is no
machine-code proof or guarantee of whole-program acceleration.

## Compact return mode (explicit)

For callers that already hold the prepared proof and their own packet,
`program.run_compact(sidecar, packet, trusted_sha256)` returns two artifacts:
the complete binary result and a compact audit report. The full
`program.run` mode remains available. Both evaluate the exact same
observation/shape/type checks and every named assertion before returning.

The compact report contains the route, work accounting, result and input
digests, proof fingerprint, sidecar digest, overall assertion result,
assertion count and a little-endian bitset. Assertion bit order is
scenario order, then source field order (finite roots followed by affine
children in the multi contract), then each assertion array's order.
Ordinary/periodic region assertions are in scenario/array order.
Unused bits are zero. A set bit means that assertion passed.
All original binary observations and final states are unchanged.
Detailed text rendering is deliberately not performed, nor is the
caller-supplied packet/held proof copied back to the application.
There is no result memoization, and compact mode may not improve the
runtime of a compute-bound dense workload. Its principal benefit is
lower output transfer and rendering overhead.

## Bounded structural power memo (prepared finite/affine route)

The prepared finite/affine runtime validates and retains its native plan.
For a deterministic held-input finite orbit, the program's exact affine
period transform depends on the immutable plan, root/input indices and
child transform class, not the changing data state. The prepared handle
may retain these computed transform powers across different packet
invocations (up to 64 exact keys, bounded power length). Invocation-local
references prevent repeated locks for the same key within a run. Shared
child classes are accepted only after comparing complete matrices and
actions, not merely a hash.

The memo is synchronized and stores immutable affine transforms, never
input states, final results, assertions, observation outcomes, or data
similarity. Every invocation still validates packet and result structure
and all input events, re-evaluates the exact dynamics and observations,
and **charges the same cold logical work** as the existing runtime,
including transforms already resident. Therefore the work-limit boundary
does not change because a handle is warm. Region runtimes return zero
memo statistics. The ordinary nonprepared and AOT paths do not use this
memo.

Python callers may inspect `program.memo_stats()` (entry count, cumulative
exact cache hits and extensions). C callers can use
`glyph_native_direct_prepared_memo_stats_v1`. These statistics describe
structural memo work, never a claim of reused output. Initial preparation,
first warm-up and steady-state calls must be measured separately.

## Construct the first binary packet directly from typed application data

The prepared handle exposes an ordered packet-schema artifact
(GLYPH_DIRECT_PACKET_SCHEMA in C). It is derived from the actual proved
source, not guessed names or sorted field lists. It includes the bound
fingerprint, exact observation contract, ordered state/input domains,
counter maxima and external affine bit order. Applications can construct
the first packet without executing a prior textual scenario.

```python
from glyph.verified_native_packet_encoder import NativePacketEncoder
with native.prepare(source_bytes, contract_bytes, "step") as program:
    encoder = NativePacketEncoder(program.artifacts()["packet-schema"])
    sidecar, packet, digest = encoder.encode(typed_scenarios)
    ok, result = program.run_compact(sidecar, packet, digest)
```

This producer accepts already available typed Python scenario objects,
including partial input patches, and retains all events. It validates
exact primitive types (Boolean is not integer), field names and domain
membership, horizon/event budgets and strict event order. It may memoize
only complete validated input snapshots within a schema; the receiver
still revalidates the complete packet, source fingerprint, exact
contract, all observations and assertions.

For C/Rust producers, all integer fields are little endian:

- Multi: fingerprint[32], batch_count:u64; per scenario ticks:u64,
  events:u64, root state indices as u8, affine state words as u64,
  initial snapshot; every event tick:u32, snapshot. A snapshot is
  ordered root input indices (u8) plus the indicated packed external
  Boolean byte (if present). Shared input products must produce
  consistent indices. Within a finite product, mixed-radix index
  order is the exact schema field order, leftmost field most
  significant; each enum domain is ordered as declared. Within an
  affine word, the first declared state bit is bit 0.
- Region: GLYMBAI1, fingerprint[32], batch_count:u64, followed by
  item_length:u64, item for each scenario; an item contains GLYMREG1
  (ordinary) or GLYMRPT1 (periodic), fingerprint[32], horizon:u64,
  count:u64, mode:u16, initial_input_index:u16, ordered counter words
  u64. Ordinary events are tick:u64, input_index:u16. Periodic items
  add repeats:u64 followed by duration:u64, input_index:u16 for every span.
- The sidecar exact contract/scenario names/horizons/assertions remains
  required. The caller supplies the expected packet digest; an
  application-generated digest binds its own newly constructed bytes.

An application can emit the same layout directly from native data
structures without allocating a large textual JSON input. Encoding cost
from existing JSON must still be measured. The producer schema and SHA
do not substitute for receiver proof or validation.

## Native numeric packet producer (C ABI)

For applications that already maintain indexed state and input snapshots,
the prepared handle also supports glyph_native_direct_pack_numeric_v1.
It accepts an array of glyph_native_numeric_scenario_v1 structures (see
glyph_native_direct_api.h). Multi scenarios specify the ordered root state
indices, affine state words, contiguous snapshots for initial input and
each event, and event times. Region scenarios specify mode, counter
words, initial input, event/period durations and a u16 array of region
inputs. Unused route fields are zero/null. All pointers must describe
valid caller-owned buffers for the duration of the synchronous call.

The native producer checks batch/horizon, event order, exact counts,
state/indices, the shared-root/external-bit consistency table, region
maximums, and periodic repetition before returning the packet. The
PACKET and REPORT artifacts on its result handle expose exact bytes and
their SHA-256. The caller supplies a separate sidecar for execution;
the consumer still performs the full existing validations and evaluates
every assertion and observation. The packet producer never executes a
scenario or caches a result.

The Python wrapper offers NumericScenarioV1 and pack_numeric(array)
for existing native buffers. The C and Rust examples
native_numeric_producer.c/.rs use a fixed dense finite/affine fixture;
they build numeric arrays directly, prepare, pack, and execute via the
same ABI, with no JSON event strings. Consult the prepared packet schema
for the ordered numeric domains when adapting the example to a new source.
Measure initial source preparation, application array creation, producer
packing, and receiver execution separately. Converting an existing
dictionary/JSON workload to numeric arrays is not free.

The numeric writer preflights a bounded copy of all scenario descriptors,
checks exact packet length and total budget before allocation, then writes
little-endian fields into a single sized output. Successful per-event
checks do not construct error strings. This does not change the ABI,
packet, proof, digest, validations or receiver behavior. C/Rust callers
must keep payload arrays valid and unchanged until the synchronous
producer returns.

## Prepared short structural memo (experimental)

The optional prepared runtime can reuse at most 256 immutable short-span
transforms (exact key: finite state, input index, external input bits,
length), including structural rejections. No state/output is memoized.
Every invocation retains the original local hit threshold, slot admission,
known-witness requirement, cold construction and application work charges,
and all result checks. Cache locking is independent of the long-period
power memo. The separate short_memo_stats() API reports entries, hits and
retained builds; a region handle reports zero.

Use conditional performance evidence: the observed dense 64-tick spans
improve, but 10-tick and nonprepared comparisons may regress. This is an
experimental implementation, not a blanket replacement recommendation.

### Exact shared lane execution
For the prepared shared resident engine, contiguous children with exactly
equal full matrix/action tables and width can be grouped into independent
64-bit lanes. On x86-64 with operating-system-enabled AVX2/AVX-512F, each
compact masked-shift transform is executed on 4/8 lanes together; remaining
lanes use scalar operations. Non-compact maps retain the scalar route.
No sharing is based on signatures alone. The old-state semantics, all
observations, parity witnesses, and work-budget charges are unchanged.
Prepared short blocks also store their exact logical cost; a running sum
counts unresolved parity witnesses. Neither mechanism caches result data.
Non-x86 builds and builds with GLYPH_DISABLE_SHARED_SIMD use the same
scalar model. Tests cover independent input words, shifts and masks across
widths, group tails, and the portable fallback.

### Heterogeneous affine lane planning
Prepared handles can additionally pack independent compact maps with
different masks, offsets, widths and even different sets of shift
diagonals. For a contiguous 4/8-child group, the compiler constructs the
union of the shift diagonals and places each child's mask in its own SIMD
lane; a missing diagonal has mask zero. Duplicate diagonal masks XOR.
Each child's offset is independent. Therefore this is a direct product of
the original maps, not an approximation or a claim that the maps are
equal. The grouping is admitted only for compact maps and bounded union
size and estimated costs. Unprofitable gaps use the original scalar map.
At most 1024 finite-state/external-input table contexts are prepared;
larger plans may still use lane plans for admitted bounded short transforms.
Existing contiguous exact-map groups retain their original specialized
engine rather than being displaced by this heterogeneous grouping.
A pending-child bitset limits per-tick parity witness checks to unresolved
children while preserving every first-occurrence condition. The bounded
short-transform memo may hold corresponding lane plans. The scalar fallback is unchanged on
unsupported targets, and all logical budget/observation semantics remain
identical. The packed table stores no scenario inputs or outputs.

### Compact checked event decoding
All event timestamps are bounded below 100 million, root input indices
below 65536, and external input indices below 256 before encoding into a
bounded 8-byte (or smaller) decoded event. The wire format is unchanged.
Timestamp order and every input snapshot are validated before admission.
The exact frequency histogram is accumulated while admitting decoded
events instead of rereading the event vector. Little-endian unaligned
loads/stores use memcpy only after bounds checks; other endianness uses
the original portable byte loop. This preserves the full packet checks
and logical work accounting.

### Small tuple numeric event writer
With one through four finite roots, the numeric producer specializes the
wire snapshot width at compile time, reserving its exact record region
after preflight. Every root digit, combined valid table entry, external
input and time order is still checked. Larger root tuples retain the
generic writer. Bytes and SHA-256 are the same as the independent typed
encoder. This is an implementation specialization, not a change to the
packet, proof, or execution contract.

### Caller-owned numeric destination
The optional C ABI glyph_native_direct_pack_numeric_into_v1 writes the
same packet and raw SHA-256 digest to memory supplied by the application.
No packet allocation, result object, or textual digest conversion is
required on this path. Other implementation allocations are not promised
absent (e.g. region contract decoding). Length and digest are published
only after successful full validation and hashing; on failure discard
the packet bytes. Bounds and pairwise input/output range disjointness
are checked against the preflight sizes. The caller is responsible for
valid memory ranges, lifetimes, and keeping the error buffer separate.
The original owned-result API remains supported.

### Low-latency binary observation ABI
The explicit observations-only interface accepts a prepared source proof,
immutable binary packet and its 32-byte trusted digest. It does not
accept a scenario sidecar and **does not evaluate scenario assertions**;
the existing compact API is required for those. A sizing helper checks
the packet's source identity, wire lengths and limits, not the digest or
value payloads. The execution call checks the complete input SHA, input
values, exact proof binding, logical-work constraints and complete
binary observation structure (final state, counts, first occurrences and
coverage). It returns raw binary observations, their SHA-256, and exact
work counters to distinct caller-supplied buffers. The caller must keep
the input immutable until the call completes and treat unsuccessful
output as invalid. The interface avoids packet copies, result objects,
and JSON/report construction; the resident runtime may still allocate
its bounded internal structures. All other APIs and their assertion
semantics remain unchanged.

### Immutable compiled assertion plan
A scenario sidecar may now be validated and compiled once against an
immutable prepared source/observation contract. Every existing assertion
kind is represented by a checked typed field or observation offset and
comparison in original scenario/field/array order. The plan binds the
source fingerprint, exact observation contract, batch size and horizons,
and exposes its exact source-sidecar SHA-256 for provenance. It is
independent of the preparation handle and contains no initial-state,
event or result cache. Reuse it for distinct valid packets only with that
source/contract and those horizons.
The checked caller-buffer API checks the pinned packet and complete binary
observations/work accounting exactly as before, then evaluates every
compiled assertion and returns little-endian packed bits, result digest,
and work statistics. Status 1 remains a valid result with failed
assertions, not a rejection. It omits textual JSON reporting; the existing
compact path remains the compatibility/reference route. The caller owns
the input and output buffers; on invalid status discard output bytes.
