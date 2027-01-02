# Native block composition and resident runtime
Source-qualified event and period emitters are linked unchanged in separate
translation units plus a small dispatcher. The legacy internal symbol is
namespaced to avoid duplicate entry points. One FFI call per scenario replaces
one call per block. Validation and aggregate bound remain in Python, and native
dispatcher checks stream lengths, horizons, widths, counts and returned
observation consistency. No foreign executable/cache loading, no machine-code
proof. Resident session is tied to the specific prepared model and built kinds,
supports repeated independent runs with a fresh aggregate budget.
Same-input old per-block ABI vs new dispatcher, exact all 20 observations/final
against independent optimized C++ hand: 64 long blocks median 6.678->4.724ms,
1.41x; 1,024 short blocks 44.933->11.464ms, 3.92x. Hand respectively 5.021 and
8.402ms (dense still 1.36x slower). Warm timings include all parsing and result
formatting, old and new both source-prepared and compiled. No 100x claim for
dense. Raw repeated timings in recovered-block-resident-v63.json.
