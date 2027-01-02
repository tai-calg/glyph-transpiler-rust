# V145: pinned source-independent binary and reusable private packet pipe
The CLI now requires a separately trusted SHA256 with the installed native
library, matching the earlier resident trace design. The exact verified
binary bytes are loaded from a private path; each acquisition checks the
file digest. In-process cache is only immutable digest-verified library
objects (bounded 8), not a source proof, input or result. Repeated pinned
source sessions reuse the same loaded object. Mutated bytes reject.
The packet stream has bounded little-endian u32 length then input bytes;
responses are length-framed UTF-8 JSON. One ready message identifies the
source certificate and binary pin. No network listener, no prior state
in a new packet. A well-framed invalid packet gives an error and the
next independent packet is handled; truncated/oversized framing stops.
A component-only specification supplies no assertions in this stream.
Typed commands:
- glyph-multi-runtime --output runtime.so  # reports SHA256
- glyph-multi-packet run source.glyph component-spec.json --function step --packet input.bin --runtime runtime.so --runtime-sha256 <sha> --output out.json
- glyph-multi-packet stream source.glyph component-spec.json --function step --runtime runtime.so --runtime-sha256 <sha>
- glyph-sim source.glyph scenarios.json --function step --multi-executor auto --multi-resident-runtime runtime.so --multi-resident-runtime-sha256 <sha> --output out.json
Paired 16 distinct pre-encoded packet requests vs ordinary C++ and fresh
CLI (separate typed producer encoding): 8 sparse requests median ordinary
115.291ms, typed producer0.849ms, streaming round-trip1.635ms, fresh CLI433.521ms,
native inside stream1.011ms. 8 dense ordinary5.853ms, typed producer50.856ms,
stream round-trip3.805ms, fresh CLI566.743ms, native2.615ms.
Process readiness302.906ms, source proof29.023ms, plan/runtime load4.755ms,
one-time native build3141.542ms. No 100x dense end-to-end claim.
V144 installed wheel independently used schema to generate binary packets
in C++; exact packet equality and full results vs independent ordinary
C++. Dense 40k events JSON3,854,721B vs280,069B (92.7% less);
100k events JSON9,670,030B vs700,069B (92.8% less).
Additional tests cover 2 different affine children, shared typed enum input,
partial changing patch, external Boolean root-leaf inconsistency rejection,
no external wire bits and long exact skips.
