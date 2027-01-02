# V149: direct little-endian resident packet reader
Replace the generic region runtime's per-packet string/iostream copies with
a checked pointer-span reader (bounds before every read/subspan) and
little-endian fixed-width memcpy on little-endian hosts, explicit portable
fallback otherwise. Validate event count/length exactly. Same GLYM packet
formats, source proof, query/region/drift engine and diagnostics. No packet
contents or plan assumptions changed. Four focused tests pass including
independent old compiled byte comparison and pinned actual CLI.
11 paired samples, exact bytes and work stats across all cases:
sparse 16x100M,192 changes old0.2605ms -> direct0.1649ms (1.58x);
medium 4x100M/4000 changes2.6304->2.1634ms (1.22x);
dense1M/100k changes19.8976->8.9719ms (2.22x).
Source-independent initial library build ~17.5/18.8s separately.
Typed JSON encoding remains the major dense bottleneck; next optimize
only typed input validation/materialization without changing byte semantics.
V148 direct same-wire C++/Rust ordinary cold full benchmark from actual host
pure island: constant 16x100M C++3913.59ms/Rust5515.62ms vs cold Glyph24.18ms
(161.8x/228.1x). Mixed 16 distinct initial states and192 changes C++4110.59/
Rust5207.82 vs cold Glyph32.26ms (127.4x/161.4x). Strong direct handwritten
C++0.1005ms and Glyph warm0.4407ms; hand faster. 820 executed jumps,
1,048,741,250 within-region skipped, 551,257,930 drift-skipped clocks,
charged1174; full observable bytes equal. Dense ordinary10.789/5.573ms,
Glyph warm16.822 and cold520.606 incl encode461.278ms. Negative dense.
Common initial build18.0815s, prior C++ build1.664s Rust0.539s.
