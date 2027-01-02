# V146: explicit closed pure-function proof in a whole Glyph system
The original language describes general software, including effect boundaries,
systems and temporal contracts. These must not disappear to enable a fast
kernel. V146 extracts a deliberately restricted, closed Boolean/nullary-enum
pure function graph, preserving the original source and the exact selected
AST. All type/call/name dependencies must be resolved; reachable effect,
recursive/dynamic call, unresolved names, generic/payload/numeric types or
unsupported expressions reject. Reparse a canonical island source and
compare every selected AST node ignoring line metadata. Certificate binds
raw original source, expanded source, selected AST, selected declarations
and reconstructed island source. The original system, actuator and temporal
contract remain outside this pure simulation; no system-level speed/proof.
Original controller.glyph and system_controller.glyph numerical/effect
entrypoints are rejected explicitly; they need further separate formal
semantics. Not integrated with automatic general source admission.
Commands:
glyph-island-prove system.glyph --function step --components components.json --certificate proof.json --island-source island.glyph
glyph-island-prove system.glyph --function step --components components.json --verify proof.json
Then use the exact existing multi-control proof runtime on the island only.
Retain proof.json and original source together; a packet bound to an island
does not by itself certify the original system or its effects.
Validation: actual system declaration with a cycle entry and actuator sink,
a temporal spec and effectful external function; selected step's exact AST
roundtrip. Independent original-source PureGlyphProgram across 30 trajectories,
3,072 exhaustive one-step assignments on the small instance, certified native
output equals original source and tampered certificate or modified source
reject. Inactive guard that contains a host effect is rejected (the host
sink is explicitly declared so the source passes the normal compiler).
4 focused tests pass.
Benchmark: actual system declaration and temporal spec present, but only
the pure step is simulated, 16 conditions 1.6B logical clocks. Ordinary
C++ -O3 15.582s, Rust -O 17.453s, hand C++ 7.556ms, cold original-source
island extraction+proof+preinstalled native+input/output75.117ms
(207.43x,232.34x), warm8.064ms. No physical execution or external effect
is skipped. User's general design-language identity preserved; not a
universal acceleration claim and not 100x including first runtime build.
