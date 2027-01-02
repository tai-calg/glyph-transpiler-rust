# Periodic input runtime, exact dense control sequences

Previous long-horizon engine skipped only constant-input intervals, so
changing inputs at every step required an impractical event list.
This extension represents a bounded period of typed input spans and a
long logical horizon without listing the repetitive timeline.

For a source-proved modular translation shard, let the held input
increment at phase i be d_i and prefix P_i = sum(d_j, j<=i). The cycle
increment is D=P_L. After phase i of cycle k, the word is
s_0 + k D + P_i mod 2^w. Exact bit counts and first occurrence are obtained
from one arithmetic progression for each phase, using the existing floor
sum formula, and earliest logical ticks are (k L + i). No assumptions
about the period of the internal state. A shorter last period is handled
exactly. Mixed independent nontranslational state uses bounded *boundary
orbit* detection with complete phase observations; rejection on budget
rather than approximation. Same original source closure proof.

`glyph-sim` format `glyph.verified-bit-periodic.scenarios.v1` accepts typed
period spans and full named observations/assertions; all initial and
post-step times are preserved, with a maximum one-period duration 4096.
Example `examples/verified_bit_periodic_alu32_scenarios.json`. This is a
new explicit compact input schedule, not inference of an unknown future
period. Native standalone `glyph-bit-compile ... --periodic` admits
translation plus singleton hold/input-only shards and <=64 state/input bits.
It rejects nontranslation control operations at runtime. Packed decimal
stream: state, ticks, period length, observation mask, then one packed
input value per phase. Output format identical to the ordinary bit
engine. Generic mixed boundary orbit route remains exact; no silent
native fallback if explicitly requested. Standalone source/C/independent
binary rebuild audit preserved; no machine-code formal proof.

## Independent experiment
64 distinct 99,999,937–100,000,000 ticks each, period length7–19 with
arbitrary add/sub/hold and marker inputs changed every logical step.
Final and six counts/first true/false exactly match independent C++ -O3
tick baseline and hand floor-sum implementation. Sequential full batch
70,241.795 ms; generic fresh CLI auto median497.813 ms => 141.101x
(includes source proof, import, input/output). Explicit reference
458.649 ms=153.149x; explicit native floor-sum 475.914ms=147.593x.
Hand-specialized prebuilt22.407ms still faster than full fresh CLI.
Native whole-period preliminary comparison is separate; no result claim
until same stream sequential comparator finishes. Raw
recovered-bit-periodic-v57.json (before adding whole-compiled option,
same reference/native source implementation).
Focused 5 tests passed: 80 trajectories vs original scalar PureGlyphProgram
all bits, reference/native exact, long analytical known phase, nontranslation
orbit fallback, strict input/observers, compiled whole-period 90 scenarios
and exact uint64 boundary, actual standalone source/C/binary audit.

Whole-compiled actual standalone result: 64 same dense scenarios,
identical decimal stream and byte-for-byte all outputs against optimized
sequential and strengthened independent hand closed-form. Sequential
68,852.785ms, Glyph native prebuilt median3.075757ms, hand median4.666029ms
(9 alternating executions); prebuilt 22,385.64x sequential, 1.517x hand
including launch and I/O. Three fresh size-optimized compiler durations
563.48/633.02/569.66ms, median569.66ms; including generation/proof and run
120.2166x vs prebuilt sequential. Source/C/binary audit passed.
Raw recovered-bit-periodic-compiled-v57.json.
