# V109: exact admitted modular dense arithmetic
ABI10 preserves historical ABI files. For the already source-proved contiguous 32-bit word and 3 input controls, match every cofactor of the operation and old-state pulse table before selecting the direct hold or reset arithmetic. Otherwise retain generic table dispatch. Keep per-sample range validation and chronological projected events. On short/sparse spans retain the existing congruence path; no machine-code proof is claimed.

First prototype inlined both kernels: dense 18.59→8.89 ms but sparse 8.05→17.08 ms; rejected. Isolate dense kernels from sparse discovery with noinline. Paired same input (8 scenarios) medians in companion JSON:
- 4M dense samples: ABI9 17.263 ms, ABI10 6.924, ordinary C++ -O3 13.718, strong handwritten C++ 13.970, source-compiled 13.094. ABI10 2.49x prior runtime, 2.02x strong comparator.
- 16M sparse samples: ABI9 10.074 ms, ABI10 9.892, strong C++ 10.064, source-compiled 9.788.
- 800M packed ticks: ordinary C++ 1535.406 ms, ABI9 0.347, ABI10 0.441, strong C++ 0.104, source-compiled 0.178. Packed result is a small absolute timing difference; hand and compiled still win.
All benchmark final states and complete chronological event outputs match. Preparation/build cost is separate. Dense test independently checks hold, reset, different pulse cofactors (generic fallback), 16008 inputs with frequent events, range failure and capacity refusal. This is a structural optimization of a proved plan, not a hardcoded example or a universal 100x claim.
