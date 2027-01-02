# V123: exact native GF(2) execution refinement

ABI16 uses native width-safe count-trailing-zero, population count and little-endian loads with portable fallbacks. Same verified plan, input and complete events were paired against ABI15 and independent C++ tick and hand-coded GF(2)/span implementations. No proof or output fields were omitted.

| Workload | Ordinary C++ single (ms) | Hand optimized median (ms) | ABI15 median (ms) | ABI16 median (ms) |
|---|---:|---:|---:|---:|
| 800M ticks, 819 spans, 219 events | 1960.743 | 0.303 | 1.317 | 0.390 |
| 8M ticks, 53046 spans, 11956 events | 16.870 | 9.420 | 33.756 | 12.518 |

All state and event outputs matched. Initial native build 5846ms and fresh source proof 140.633ms are separate; ordinary baseline one sample, other timings seven. Concurrent regression noise is visible in raw samples. No universal 100x claim nor superiority over strongest hand implementation. Focused 8 tests passed; full suite and independent package qualification pending.
