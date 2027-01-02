# Frontend latency V125

Three independent recursive expression traversal implementations are replaced by
one iterative occurrence-preserving preorder. The exact same occurrence order,
type/functional/temporal constraints and semantic call graph remain. Empty
temporal-specification lists do not construct a graph which has no consumers.
The immutable Program AST does not get deep-copied when every source line
mapping is mathematically the identity; macro/nonidentity remapping unchanged.

Compared V124 vs V125 in alternating separate Python invocations, 20 samples
each on the same CRC16 + timer + debounce source. Time excludes process
startup and file I/O:
- Parse + semantic validation: 77.184 → 40.515 ms (1.90x).
- Exact structural cofactor/plan proof: 25.392 → 23.096 ms.
- Combined: 101.578 → 65.445 ms (1.55x).
The median of total need not equal the sum of interval medians. Shared-load
variance exists; all plan digests identical.

All 81 example complete compilation models (AST, expanded source, semantic
model, architecture, preprocessing and all other dataclass fields) matched
independent old/new SHA-256 digests. 79 focused tests pass, plus two traversal
order/deep-tree and identity-remap tests. No semantics or verification removed.
Full regression pending. First runtime installation and input/output still
separate; this does not establish 100x generic end-to-end speed.
