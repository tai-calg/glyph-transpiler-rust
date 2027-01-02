# V103 / ABI7: eight-step affine data composition for varying input

Runtime recognizes the exact word-byte lookup shape, positive input marker
guard (bit 8, nine-bit sample), and no old-pulse predicate dependence.
A(x) = (x >> 8) XOR LUT[x & 255], B(b) = LUT[b], and constant c are already
source-proved. Eight-step result equals A^8 x XOR sum_{j=0..7} A^(7-j) B(u_j)
XOR c8. For j=0..3, A^8(byte << 8j) = A^(7-j) B(byte). Runtime derives the
eight byte tables from the verified LUT and checks the last identity for
each byte/value, computes affine offset, and selects this path only for
the exact recognized masks. No polynomial-specific constants. On every
block, two native 64-bit reads establish all high bytes zero: each sample
is valid and its pulse gate fails. Thus no event is omitted, and the
eight input steps can be folded into eight independent table lookups.
If any high byte is nonzero, replay exact ticks and validate original
input values; marker events and errors remain chronological. Dense raw
uses a conservative guard-free prefix hint solely for performance;
confirmed gate is checked for each skipped block. Old ABI versions preserved.

V102 focused and new tests under fixed source: V103 8/8 PASS, 0 failures.
Test of standard and nonzero affine constant source, irregular independent
inputs, lengths 0 to 8195, markers across blocks and final tails, partial
state predicate, late invalid sample, old-pulse/gate inversions; exact
state/chronological events. A prior run failed an independent runtime
rebuild because a source file was edited during its build/verify; discarded
and reran under fixed source (8/8). The test failure was not a semantic
regression.

Same paired 8M inputs per density, ABI6->ABI7 median:
guard-free 23.651->5.565ms (4.25x), 0.1% marker 23.224->5.865ms (3.96x),
1% 22.842->9.732ms (2.35x), 10% 22.799->22.250ms, 50%23.174->23.135ms.
Ordinary optimized C++ tick guard-free19.56ms (3.52x vs ABI7);
strong same-algorithm handwritten C++ slicing-by-eight4.806ms (ABI7 16%
slower). Marker50% ABI7 23.135ms vs tick34.878 and strong slicing33.442.
All exact outputs across all cases; no cold 100x claim. Raw data included.
Source proof and runtime init separately measured. Next improve prefix
selection threshold for moderately sparse markers and preinstalled
runtime interface to avoid per-process rebuild.
