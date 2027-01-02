# ABI6: generic proved word/byte XOR lookup with compact dense state

Same source-derived plan and execution semantics, no source-specific compile.
The verified native shape is a 32-bit data word shifted by 8, XOR table indexed
by low state byte XOR low input byte, and one separate pulse bit. Runtime
recognizes it only from exact plan structure and verified table entries. For
dense raw spans it keeps the data state as uint32_t and the pulse separately
(only if the predicate excludes old pulse), copies already checked 32-bit
table entries into a 1KiB native lookup, and separates full-word comparison
from partial predicate mask. Nonmatching old-pulse predicates retain v5
exact path. No named CRC polynomial or source file is hardcoded. Input
validation, output chronology and capacity behavior retained. ABI1–5 remain
reconstructible. New contexts are ABI6, plan format unchanged.

Same-run independent tick C++ / strong hand GF2 C++ / ABI5 / ABI6, exact full
finals and all events. CRC raw dense 8M steps 46.073→22.603 ms (2.04x vs prior
resident), ordinary C++36.865ms (1.63x), strong hand39.523ms (1.75x). Sparse
2.995→2.870ms (small), mixed3.715→3.819ms (2.8% regression/noise). Prepared
packed long1.6B steps ordinary3892.86ms, strong hand0.275ms, ABI5 0.419ms,
ABI6 0.259ms (small timing/noise; no new packed algorithm). No cold claim.
Raw benchmark includes repetitions, no behavior difference. Focused 6
tests passed, plus direct test for frequent pulse, partial mask, old pulse
dependency, inverted input guard, late invalid input and insufficient
capacity across three independent source variants. Standard runtime proof
is source/table-level; native compiler remains trusted. Next improve
gate-free varying input via multi-byte affine block composition.
