# V127: compact exact input-dependent affine powers

For an affine group, an arbitrary held-input transition of length 2^k
is A_k*x + S_k*(c+B*u) in GF(2). For admitted nibble-LUT widths and
0–4 input bits, precompute all 2^ib values of the latter term in the
same bounded allocation previously used for geometric-sum nibble tables.
No additional context memory. More than 4 input bits and wider groups
retain the already validated generic computation. ABI18; unchanged wire
plan and full recurrence checks.

Native function timing, 21 alternated repetitions (ordinary baseline
single sample), event conversion performed outside measured region,
all event times and payloads / final state compared after each sample:

|Workload|Ordinary C++ ms|Hand C++ ms|ABI17 ms|ABI18 ms|
|---|---:|---:|---:|---:|
|800M clocks, 819 spans, 219 events|1493.930|0.1734|0.1520|0.1308|
|8M clocks, 53046 spans, 11956 events|13.3065|4.6906|5.0994|4.6509|

Prepared native execution ~1.16x and ~1.10x vs preceding engine. Sparse
~1.33x against hand; fragmented near parity, not evidence of statistically
significant superiority. Separate noisy end-to-end timing including Python
event unpacking: sparse ABI17 0.1992ms → ABI18 0.2360ms (negative);
fragmented 23.9225 → 12.9547ms, hand 9.1397ms. Both raw experiments
are provided. No universal 100x and first setup must be counted separately.
All existing 7 focused tests plus exact 0/1/4/5 input boundary test pass;
independent runtime rebuild. Full regression pending.
