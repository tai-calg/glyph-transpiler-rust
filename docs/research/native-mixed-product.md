# V249 native mixed independent product research candidate
Explicit format glyph.verified-native-mixed-product.scenarios.v1 accepts
a pure unconditional typed independent product containing numeric region
and affine GF(2) (optional finite) components. No dummy roots. The original
component map is validated by the same closed pure source and own old state
path proof as V248. A deterministic fresh-name wrapper extends the original
source for each disjoint subset, preserving every original declaration
byte and exact child function/state/input binding. The region subset runs
the V248 native product; the nonnumeric subset runs native multi-control
with no coupled wire invented. Aggregate projected event budget and
charged work budget are shared across the two engines. Final observations
and assertions are reconstructed by original scenario/component identity.
All other formats and ABI remain unchanged. This is not arbitrary DAG
lowering, finite-only numeric mixes without affine child, cross-product
temporal predicates or physical execution.

Independent verification reconstructs the original full compiler AST, the
exact two deterministic augmentations and projections, checks child
complete native proofs with the existing independent region/multi verifiers,
exact input and decoded result wire, complete original hybrid reference
observations and checks all original return coverage, original/spec hashes
and outer artifact identity. Operational work counters are checked for
consistency/bounds but not claimed as a machine-code proof.

Binary bundles GLYMXPL1, GLYMXPK1, GLYMXRS1 use the same fixed header
(magic[8], source SHA256, raw spec SHA256, u64 LE count=2) and length-prefixed
fields as V248. Plan first field is original canonical map/function.
For numeric then nonnumeric: plan fields deterministic augmented source,
optional island source, child plan and certificate; packet fields canonical
subset spec and child packet; result fields child result and report.
The public native direct run/CLI produces these 5 artifacts.
glyph-native-mixed-product-verify independently validates them.


## Reconstructible mixed transport (V262 candidate)

The opt-in `glyph.verified-native-mixed-product.reconstructible.scenarios.v1`
format keeps the deterministic subgroup source and all state/observation
proofs, but omits repeated subgroup JSON and dense input packet data.
The outer GLYMXPH1 bundle stores each exact subgroup spec digest; the
numeric subgroup uses the established reconstructible region transport,
while the Boolean finite/GF(2) subgroup stores its exact executable
packet digest. The independent verifier reconstructs both subgroup specs
and all executable packets from the original source and scenarios,
including all child and whole-original observations and assertions.
It checks full source proofs rather than relying on the digest alone.
Original full mixed format remains byte-identical. Compact verification
requires the original input, with SHA-256 collision resistance as before.


## Automatic independent numeric product selection (V263)

The optional Python `PreparedAutoProduct` interface derives region/finite/
affine selection from exact typed own-state routes, source state shapes
and explicit observation families, without user-authored backend labels.
Unsupported proof or observation shape fails closed. The prepared selector
reuses only structure, not a proof; native proof still executes each time.
It serializes each generated scenario array once into the exact canonical
requested and resolved specs, and returns a selection receipt bound to
both spec identities and all native artifacts. `verify_auto_product`
re-resolves the original requested spec and independently verifies the
resolved native artifacts. The unprepared convenience interface is not
a claim of faster execution; its resolution/serialization cost is
measured separately. Finite/affine-only existing native auto routes
are unchanged; numeric plus finite-only structures are not admitted.

## Experimental direct typed mixed input

A producer that already has source-typed event snapshots can opt in to
`glyph.verified-native-mixed-product.typed.scenarios.v1`. This is not the
default format and does not silently change JSON contracts. Construct metadata
and the binary stream using `MixedTypedProductInputEncoder.encode_rows`; an
explicit JSON converter is also available as `encode_mixed_typed_input`.
The producer's structural result is **not** a transition proof.

The packet begins with `GLYPMTI1`, SHA-256 digests of the exact original
source, metadata, and function, and a little-endian u64 scenario count.
Each scenario carries a u64 horizon and u64 event count. Each event has a
u64 tick, u16 nonempty route mask, and one byte per selected route in
ascending lexical route order. Each byte selects a complete input snapshot
in the original source type's Cartesian order. This permits at most 256
snapshots per route; route count is at most 16. All time, ordering, scope,
event, expanded event and size budgets remain checked. An independent
trusted packet SHA is required, not supplied by the artifact itself.

The native implementation projects immutable original snapshots into
numeric and finite/GF(2) subgroups. A large mixed reconstructible JSON
contract can also use the same borrowed flat event projection without
changing its format or any artifact byte. Source closure, all subgroup
transition proof, observation, assertion and source binding checks remain.

The typed mixed result and certificate retain the trusted input digest; the
`GLYMXTH1` bundle carries the root input digest and exact subgroup digests.
The independent verifier reconstructs full snapshots from the **original**
hybrid typed plan, validates each subgroup packet and source, and compares
the complete original reference observations. Supply the original typed
metadata, packet, trusted SHA, source and artifacts. The Python verifier's
CLI supports `--input-packet` and `--input-packet-sha256`. This is a proof of
admitted source-domain behavior, not general machine-code equivalence.

Do not claim that preformatted inputs are free: measure direct producer,
existing JSON conversion and already-loaded typed execution separately.

A source-proved finite-only route may contain up to 128 scalar fields when
singleton enum dimensions keep the complete Cartesian domain at most 256.
Region/affine routes retain their existing bounds. Field count is not used
as a substitute for the actual input domain size.

### Automatic typed input portfolio

`PreparedAutoTypedProduct(source, function, observations)` chooses the
supported product backend from original source types and observation
semantics. The producer provides scenario metadata without events and
ordered rows `(tick, route_mask, bytes_of_snapshot_indices)`. The
selector exposes the lexical `routes` and source-bound `route_index`.
`run_rows` returns requested metadata, original input packet, trusted SHA,
assertion result, and artifacts (including a selection receipt).
The metadata has no backend hints; the native resolved contract is exact
and independent verification recomputes the deterministic selection,
rechecks the packet pin, and verifies the complete original source and
actual observations. Unsupported source or observation families reject;
no semantics-changing fallback is performed. This reuses structural
selection, not native transition proof or computed results.

```python
selector = PreparedAutoTypedProduct(source, "step", observations)
requested, packet, trusted_sha, passed, artifacts = selector.run_rows(
    library, scenario_metadata, rows)
verify_auto_typed_product(source, requested, "step", artifacts,
    input_packet=packet, input_packet_sha256=trusted_sha)
```

### Application-owned event wire sections (V277)

When the application already produces the existing exact typed event section bytes,
use the optional run_wire_sections(library, scenario_metadata, sections) interface
on PreparedAutoTypedProduct. Each immutable bytes section starts with the existing
little-endian u64 horizon and u64 event count, followed by ordered (u64 tick,
u16 route mask, one byte per selected route) records. It returns the same
requested metadata, full packet, pin, assertion status and artifacts as run_rows.
The native path still checks every field, input domain, event order, count,
budget, proof and assertion. Do not use this path to establish trust in received
third-party content: use run_packet with an independently obtained trusted pin.
No format or old path changed. Producer-side conversion from rows may be slower;
only already packed application-owned data avoids the Python repacking work.
