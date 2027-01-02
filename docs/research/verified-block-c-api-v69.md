# Checked C API with optional main
Versioned standalone block artifact v2 adds a source-derived C header
`glyph_blocks.h` and `glyph_compiled_blocks_checked` ABI. Build events.c,
periodic.c and dispatch.c with -DEVENT -DPERIOD and link into the caller with
no Python or process wrapper. GLYPH_BLOCK_MAIN adds the decimal stream
executable. The checked API validates output capacity and pointers, complete
packed block structure, horizon and finite-work bound before entering the
native state execution. Return 0 only with exact results; discard outputs on
nonzero return. No persistent runtime state. Header includes source bit widths
and required output word count. Independent rebuild includes header hash,
source plans and generated C. Original v1 standalone artifact verified
unchanged by v2 compiler.

Validation: 5 independent source families, standalone 60 short schedules,
malformed streams and aggregate budget refusal, certificate tamper rejection,
independent rebuild; separate C caller linked without main macro invokes
100M-step saturating timer, exact final 100M, observed bit0 true count50M,
first true1, first false0. Invalid output space and invalid horizon rejected
before modifying final. No physical MCU validation; current generated
algorithms require compatible C compiler with unsigned/signed __int128 and
bounded dynamic allocations for nonlinear orbit paths; no claim of
bare-metal portability yet.
