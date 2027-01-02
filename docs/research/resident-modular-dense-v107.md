# V107 modular dense path

ABI9 preserves all historical native ABI sources and the exact modular
plan bytes. Raw typed dispatch uses local full-word state and adaptive
dense-vs-held decision; dense ticks no longer call the congruence span
routine or discover single-element runs repeatedly. The common contiguous
32-bit data operand and three control-bit layout is admitted only by
matching exact masks, with data-dependent case/predicate table retained.
Other layouts keep generic exact dense stepping. Full chronological
events, output projection, final state and error/capacity semantics
preserved; no code-generation assumptions changed.

Fixed-source 7 focused tests PASS (all previous modular, fallback,
session, pinned CLI, adversarial tests). Same-run exact raw 4M densely
changing variable-counter samples: ABI8 43.05ms → ABI9 18.80ms (2.29x);
ordinary optimized C++14.48, strong hand13.91, specialized compiled12.00.
Not yet competitive with strong dense baseline. Raw sparse16M ABI8 8.77
→ ABI9 8.66ms; strong hand8.61 and compiled8.88. Packed long800M ordinary
1497ms, ABI8 0.330ms, ABI9 0.434ms, strong hand0.103ms, compiled0.183ms;
packed logic unchanged, timing noisy. Raw paired samples recorded.
Next further source-exact dense structural specialization and reduce
source proof duplication. Profiling V106 fresh modular admission found
discover_semantic_vectors executed twice: once inside canonical BDD
portfolio preparation, once after copying to independent manager. The
first exact candidate is discarded only because the pulse joins its
dependency component; retain it as proof evidence in memory for new
resident modular lowering, and check byte-equivalence to original.
