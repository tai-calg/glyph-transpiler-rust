# Verified native region product (V248)
Explicit JSON format: glyph.verified-native-region-product.scenarios.v1.
Top-level Glyph must be a pure unconditional product constructor, with
one direct child function per state field. A child consumes exactly its
own old state field and one declared external input product field, with
matching types. Shared external input is allowed. Cross-state reads,
recursive or conditional top calls, effect declarations and unproved
component coupling are rejected. Only numeric-region children supported.
Ordinary DSL and existing native direct formats/ABI are unchanged.
An exact group is the same original raw source, child function name and
canonical query contract. A group has one immutable source proof (native
island, bound to original raw source) and one resident plan; different
scenarios are independently evaluated in batches of at most 256. The
prepared contract is compared on every batch. The total projected event
limit is 200,000 and charged runtime work is bounded by 200,000,000 across
all groups, not reset for each child. Every result and assertion is
checked; rejection produces no partial artifact output. No binary or
prepared product API yet; existing C run/CLI support JSON opt-in.

## Wire format
All three binary bundles start with eight ASCII magic bytes, SHA256 of
original source, SHA256 of exact raw spec, and u64 LE count. Each following
field is a u64 LE length and exact bytes. Plan GLYPRPL1 count=proof groups,
first field canonical component mapping+function, then (projected island
source, native child complete plan, child certificate) per group. Packet
GLYPRPK1 and result GLYPRRS1 count=execution batches; each packet record
(child canonical projected JSON spec, binary child packet), each result
record (binary child result, child report). Child order is lexically sorted
(function, canonical queries); scenarios within each group are in original
scenario-major / source component order. Artifact budget 64MiB each. The
composed report/certificate bind all original bytes and map, exact plan,
packet, result and report hashes. Identical proof groups share the plan even
across chunk boundaries. Not a machine-code proof or physical deployment.

## Independent verifier
glyph-native-region-product-verify --source source.glyph --spec spec.json
--function step --artifact-dir output
(or python -m glyph.verified_native_region_product). Reconstructs original
full AST typed product structure, every projected input including event
order, native child complete plan via independent island verifier, exact
packet bytes with bound fingerprint, all child outputs via independent
source region observation, assertions and composed output. It does not just
trust the outer SHA or result claims. Native work accounting is checked for
consistency/bounds, not independently replayed as a speed claim.


## Immutable projection view (V250 candidate)

The top-level parsed event object owns its patches for the entire synchronous
run. A projected stream contains a tick and immutable reference to its
source patch, shared by every component reading that external input. The
projection cap still counts the expanded logical events, not stored pointers.
The child metadata contains an empty events array internally; the canonical
child JSON writer emits the exact full event sequence and the region packet
encoder consumes the same view, retaining existing validation of event
order, patch keys, typed values, horizon and work limits. The view never
escapes the synchronous call. Existing standalone region and multi paths
retain their original input handling. Independent validation continues to
reconstruct the canonical child JSON and wire packet from the original full
source and scenario, without sharing implementation with this optimization.


## Explicit reconstructible packet transport (V252 prototype)

Choose `glyph.verified-native-region-product.reconstructible.scenarios.v1`
only when the verifier has the exact original source and input spec. The
engine still builds the type-checked binary packet for each child batch and
executes it. The packet artifact uses GLYPRPH1 (source/spec binding and batch
count), one length-framed 32-byte SHA-256 digest per child batch instead of
the duplicated canonical child JSON and binary packet. The independent
verifier reconstructs the *exact intended* packet from the original source
and scenario, checks the digest of the executed packet and then verifies the
decoded observations and assertions. It also checks full source-bound plan
and result proof artifacts and the outer certificate. This uses the
collision-resistance assumption of SHA-256; it is not a machine-code proof
nor proof from the digest alone. No intermediate observations are omitted.
The original format and mixed product format retain their ordinary full
packet artifacts. The optional compact format requires original inputs
at verification, just as the ordinary independent verifier does.


## Reused canonical event arrays (V253 integrated candidate)

The ordinary full packet format retains the byte-identical JSON and packet
artifacts, but canonical event array text is constructed once for shared
external routes with at least 32 events, and reused within this call.
The cache is bounded at 64 MiB; on exhaustion it simply streams the
unchanged representation. No global state, hash-only aliasing or guarantee
of speed across all inputs. The reconstructible format bypasses the
canonical-array cache because projected child JSON is redundant there.


## Typed root input (V254 prototype)

Select `glyph.verified-native-region-product.typed.scenarios.v1` with the
existing binary packet and trusted SHA-256 ABI. Metadata contains no event
arrays. GLYPRTI1 binds original source bytes, exact metadata bytes and the
function name (three SHA-256 pins), scenario count, then each horizon and
event count. Each event is a little-endian u64 tick, u16 non-empty route
mask and one u8 full snapshot index per set route bit. Routes are lexical
original external field names. The Cartesian domain, field order and enum
ordering are derived from the original source, not caller-controlled
schema; the existing region proof validates the projected full values and
the same child execution packet is generated. Strict type, source/function,
horizon, range, order, size, expanded event and work constraints remain.
The independent verifier requires original source+metadata and the caller's
trusted root packet and pin, expands snapshots independently and checks
the original root digest, every reconstructed child packet digest and all
semantic observations/assertions. The packet artifact is GLYPRTH1. The
prototype conversion helper `encode_typed_input` converts existing JSON
patches to this format. Conversion cost is measured separately; native
typed input speed is not a claim of conversion-inclusive acceleration.
No existing JSON or mixed product route is changed.


## Reusable typed input codec (V255 prototype)

Structural source routing discovery is shared with the original hybrid
preparation routine, but returns `HybridStructure`, deliberately not a
proof or certificate. The original preparation still proves all backend
transitions. The input converter uses only structural codec information
and validates original event fields/types/order and global budgets without
materializing all child projections; `TypedProductInputEncoder` caches
the source's finite type mappings and exact observation contract. Native
execution and the independent verifier remain responsible for source
transition, initial state, queries and observation proofs. A codec may
encode an input whose transitions or queries later fail native proof;
it does not claim that conversion implies admission.


## Direct typed stream reuse (V256 candidate)

For the explicit typed packet route, immutable (tick, snapshot-index)
vectors are shared by all children using the same source input. Each
actual independently prepared child verifies the *entire* source-derived
finite snapshot domain (up to 256 entries) against its own type order and
mixed-radix index, exactly, once per domain within a batch. Each event
still has its horizon/order/index and expanded work bounds checked.
The child packet uses the same old bytes, but repeated per-event JSON
patch conversion and temporary event vector allocation are avoided. The
original full JSON, reconstructible JSON and mixed formats remain unchanged.


## Direct producer row interface (V259 candidate)

A source-aware producer may use the existing GLYPRTI1 transport without
round-tripping through JSON patches. `TypedProductInputEncoder.route_index`
maps one full route snapshot using the source finite types;
`encode_rows(metadata, rows)` accepts per-scenario iterable rows
`(tick, lexical_route_mask, index_bytes)`. The bit order is the encoder's
source-derived lexical route order; exactly one index byte per set bit,
ascending, including repeated input snapshots. The builder validates
metadata, source-domain snapshots, horizon, monotone time, masks, lengths,
root and expanded event budgets, and exact packet identity. Native admission
and independent verification are unchanged. The old JSON converter remains
available; direct producer timing must include its input production, and
must not be confused with conversion from an existing JSON document.


## Flat event parsing for large reconstructible JSON (V260 candidate)

When the existing reconstructible region format has at least 128 KiB
of JSON, a conservative root-format probe may dispatch to its specialized
strict parser. This skips allocation of the per-event and per-set maps:
tick, route and original validated patch object are stored in a flat vector.
The original JSON bytes are still hashed and the exact previous child packet
is executed. The probe alone is not validation. Full parsing enforces
duplicate-key, lexical, depth, node and shape constraints; timed route
projection enforces ordering, source fields, event and expanded-work bounds.
All child proofs and independent reconstruction remain unchanged. Other
formats and small JSON are on the original path. This changes neither the
public input format nor the artifact format.
