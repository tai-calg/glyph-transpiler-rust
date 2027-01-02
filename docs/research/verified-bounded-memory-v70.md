# Bounded-memory native block profile (opt-in)

`glyph-block-compile ... --bounded-period 32` creates a separately versioned
v3 certificate. Default v2 and earlier v1 remain byte-reproducible. The linked
C API has no heap allocation in its reachable library functions; the optional
decimal-process front end may allocate its input buffer. Period arrays are
compiled at the selected logical phase bound and invalid inputs reject before
starting. Output state and observations are committed only on complete success.
Orbit kernels use full-state exact doubling-cycle detection; the first
traversal observes every tick, then a detected cycle is replayed with
multiplicity and final remainder. No hash collision or approximate cycle.
The traversal is stopped at the existing 32,768 boundary cap and total work
cap, so profiles may reject a valid trajectory that another strategy accepts.
No physical microcontroller tests yet; `__int128` compatibility remains.

## Evidence
Paired direct checked-C-ABI measurements on identical source and input; each
mode 11 runs. 32x~100M ticks, all 47 or 24 observations plus final state exact
against reference. Allocator wrapper measures live requested bytes (not
allocator overhead); caller input buffer excluded. GCC -fstack-usage reports
maximum frame per translation unit, not whole-call-chain stack bound.
- Mixed source: requested peak heap 7,994 -> 0 bytes; median kernel
  15.686 -> 15.456 ms, process wall 18.339 -> 18.019 ms.
  Periodic maximum reported function frame 32,992 -> 480 bytes at cap32.
- Wide nonlinear source: peak heap 786,440 -> 0 bytes, median kernel
  0.797128 -> 0.137657 ms (5.79x); entire process and symbol audit in raw JSON.
- No undefined malloc/calloc/realloc/free in any bounded library object.
- Six source families, 18 short + one long schedule each, all observations,
  standalone artifact independent rebuild, exact malformed/tamper refusal.
- 17-bit LFSR independently verified period 131071, runtime orbit cap rejects
  at 32768 and leaves both final and observation output untouched.
