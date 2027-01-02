# V111: guarded slicing density routing
ABI11 admits the existing 8-step GF(2) slicing loop when the 16-sample prefix has at most two non-data bits, instead of no non-data bit. This only changes the performance selection; each 8-step block still checks all sample high bytes before applying slicing, otherwise performs every sample, guard, validation and event. Runtime checks continue to validate range and capacity.
Paired 8M samples, all final states and chronological event lists match independent C++ tick reference:
- Guard-free 5.606→5.803ms (+3.5%)
- 0.1% markers 6.709→6.779ms (+1.0%)
- 1% markers 9.739→7.453ms (1.31x)
- 10% markers 21.981→19.321ms (1.14x)
- 50% markers 25.316→25.519ms (+0.8%)
Strong same-algorithm C++ remains faster at marker 0–10% (5.05,5.87,6.43,15.76ms); ABI11 is faster at 50% (strong 35.19ms). All measurements are warm native runtime timings. No universal 100x claim. Full input distributions in raw JSON. Test extends prefix marker counts 0–3, all length boundaries, arbitrary affine constant, late invalid sample; native C error semantics preserved.
