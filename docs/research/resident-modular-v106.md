# V106: resident modular arithmetic beyond Boolean/GF2

ABI8 admits a single complete 1–63bit modular word plus a separate pulse.
The source proof uses the existing canonical BDD constant modular or
runtime variable-vector recognizer, with exact input-control cofactors
and old-word low-prefix equality. No complement or saturating word
claimed by this resident backend; unsupported profiles still use the
compiled exact portfolio. New GLYMOD01 plan contains masks, controls,
operand positions and exact operation/predicate cases. Native init
checks all dimensions, masks, cases and artifact length. For each held
span with increment d, event positions solve d*j = target-old mod 2^k
via power-of-two divisibility and odd inverse, preserving every timestamp,
post-state payload, full final and capacity contract. Set/reset/hold,
zero increment, always/never pulse and full-state periodic fallback
also exact. No enumeration of wide word state space. Historical ABI1–7
and plan formats preserved.

New 6 focused API/CLI tests passed, including resident-vs-compiled-vs
independent reference constant +3 word, runtime variable add/sub/hold,
reset-to-input/zero, 100M intervals, raw/packed/periodic and randomized
states/inputs, source regeneration and tamper. Additional native header,
case and coefficient tamper, 100M events with zero capacity, invalid
last sample rejection passed. The first negative test accidentally
wrote an already equal byte; corrected to actual mutation and reran.
The general nonlinear BDD fallback remains tested, replacing prior
variable-modular fallback test now that this case is handled natively.

V106 same-run 16x100M variable-word ticks (exact): ordinary optimized C++
3084.53ms packed long, resident0.788ms, source-compiled0.295ms, strong
hand0.212ms; packed changing3329.88ms vs resident0.744ms,
compiled0.299, hand0.177. Fresh canonical source proof/session253.63ms,
compiled additional417.59ms, shared native build3183.60ms. Therefore only
~12x fresh resident including source proof on this workload, not100x;
prepared resident runtime alone >3900x ordinary but slower than strong
hand. Raw sparse9.59ms vs compiled11.20/hand9.45; dense44.93ms vs
compiled12.28/hand14.21 is a serious negative result. Next address
dense typed dispatch and proof-preparation overhead separately.

Packaging defect discovered: explicit wheel resource filenames had not
included new ABI6–8 source files. Replaced with focused native resource
glob covering all resident C/H versions, to be verified in independently
installed wheel. No claim that prior V102–105 source-only prototypes
were distributable before this fix.
