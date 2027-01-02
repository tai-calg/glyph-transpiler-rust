# Cold-start optimisation and compatibility correction (v56)

## Work
- Public package facade lazy-loads each exported feature; owning modules still
  install diagram-tooling and editor patches before use. The single
  authoritative Studio HTML is composed in studio_ui and imported by Studio.
  Original v54 exports and all Studio/editor HTML/JS hashes exactly match
  across seven fresh-process import orders. Pure verified compiler no longer
  imports Studio, diagram pipeline, editor or live-reload implementation.
- Canonical primitive BDD XOR/OR reduces intermediate nodes, preserving exact
  canonical root identity; old certificates still replay with their original
  engine modes. Concrete diagnostic bit lanes evaluate every original
  assignment over 8/32/64-bit Boolean-product source; original scalar
  interpreter still checks 4 sentinels per control valuation (16/408 on
  32-bit, 16/664 on 64-bit) and independent regression compares all
  selected assignments, canonical references and scalar/packed outcomes.
  This is not removal of diagnostic points. The complete BDD equality remains
  the source proof, not the diagnostic sample.
- Compiled C removes unused floor-sum ABI exports in new mode, keeps old
  v54 rendering exactly for reproducible replay; supports explicit native
  compiler optimization speed (-O3), balanced (-O2), size (-Os).
  Source, partition, compiler ID, flags, exact regenerated C and independently
  rebuilt binary bind the certificate. Machine code is not formally proved.
- v55 first lazy candidate failed existing authoritative Studio source import
  regression (test_compilation_pipeline): it used a private base HTML name.
  v56 moves the composition into owning studio_ui, preserving the public
  authoritative import and identical object identity; no test weakened.
  Targeted pipeline 3/3 and lazy compatibility 5/5 pass.
- Earlier v55 lazy-only benchmark failed to improve cold native runtime
  (65.39x) despite import improvements; kept as negative evidence.

## Exact measured result
One independent C++ -O3 sequential batch (same 64 distinct 100M-clock
trajectories, six bit observation counts and earliest true/false, final state):
59,472.425 ms. All native and typed CLI outputs match.

| Route | Cold build/prepare+runtime or full CLI ms | Ratio vs prebuilt sequential | Prebuilt median ms |
|---|---:|---:|---:|
| typed CLI | 421.574 | 141.072x | n/a |
| C -O3 | 613.022+2.051 | 96.692x | 2.051 |
| C -O2 | 544.098+2.081 | 108.888x | 2.081 |
| C -Os | 496.483+1.998 | 119.308x | 1.998 |
| C++ strong handwritten | prebuilt | n/a | 3.318 |

Three fresh compiler/CLI runs and nine alternating prebuilt runs; sequential
baseline run once. C -Os prebuilt vs sequential 29,772.997x; vs independent
hand closed-form 1.661x including process startup and I/O, not machine
kernel superiority. This is workload-specific, no general application
claim. The benchmark used the v55 headless implementation before the
Studio-only composition correction; v56 headless code is identical.
Raw: recovered-bit-cold-final-v55.json. Whole regression v56 running.
