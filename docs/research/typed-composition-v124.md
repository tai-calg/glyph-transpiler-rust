# V124: exact structural composition of source proofs

An independent typed product constructor may be split only if each child
call consumes its own unchanged state field and an explicit external input
field of the exact declared types. The child proof is exhaustive Boolean
lanes, exact affine forms, or exact modular cofactor identity. State and
input dependencies and projection closure are computed from exact Boolean
sensitivity or arithmetic identity. No heuristic or observed-only proof
is accepted. Default experimental entry point independently reconstructs
the canonical BDD plan and checks exact bytes/projection; explicit
direct-only is opt-in, default production dispatch is unchanged.

The initial direct proof rewalked the source for each control cofactor and
was not reliably faster. Profile attributed most of the time to repeated
AST walks. Revised proof lowers once into a Boolean DAG, substitutes every
control cofactor with memoized simplification, and checks structurally
identical arithmetic roots. For preinstalled ABI16, fresh source
preparation (7 randomized paired runs, noisy concurrent regressions):

| Source | Canonical ms | Initial direct ms | Revised direct ms | Revised dual ms |
|---|---:|---:|---:|---:|
| timer/debounce | 129.24 | 130.37 | 93.19 | 184.24 |
| CRC/timer/debounce | 179.18 | 150.35 | 144.52 | 163.93 |

Initial and revised experiments are separate runs; comparing their
absolute timings is not a controlled paired comparison. Revised direct is
1.39x and 1.24x versus paired canonical respectively. Complete event and
final state outputs and plan bytes match. Focused tests 3/3, seven
projection cases, dependent-child rejection, random and 100M periodic
native comparison, pinned proof reload. Full regression pending.
Remaining fresh-preparation cost includes generic source parsing,
semantic validation and architecture construction. No claim of 100x
including first compile, nor general-purpose superiority.
