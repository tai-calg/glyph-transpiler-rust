# Saturating embedded timer: composed clamp-translation proof
All semantic input cofactors (<=8 actual input bits) must equal a full-width
saturating signed constant increment/decrement, hold or reset to a constant.
Proof uses fresh canonical BDDs, carry/borrow checked exactly and outer clamp
at zero/max. Constant modular proof remains first; neither proof may rely on
sample coincidence. Unsupported candidates use the earlier bounded wide orbit.

A saturating phase is the map F(x)=clamp(x+d,l,h). Composition
G(F(x))=clamp(x+d+e,clamp(l+e,u,v),clamp(h+e,u,v)). The whole explicit period
is therefore one clamp translation. After the first boundary (possibly
clamped), subsequent boundary states are a clipped monotone progression.
Composing any phase with that progression remains clipped monotone; split at
the exact lower/upper thresholds into at most three progressions, then use
modular floor-sum counts on each progression. Map first observation times back
through the period stride. First period, tail, holds and resets included.
No cap on reachable orbit because no orbit enumeration; signed native
__int128 intermediate avoids overflow for 64-bit word x 100M ticks x 4096
phases. Bounded controls, explicit input, and horizon preserved. Event v7 and
periodic v6 certificates record new plan; previous artifacts remain unchanged.
No machine-code proof.
Tests: 1,500 independent scalar random short clamp compositions; 48 actual
32bit source mixed trajectories independently scalar; 100M long near bounds,
reset and mixed directions; 24bit arbitrary +37/-19/reset45, full 64bit
boundary bit63; Python/native exact all 32/64 observations, independent
standalone artifact rebuild and tamper rejection.

Measured 64 scenarios x~100M ticks, 7–25 phases, deliberately near saturation
bounds and resets, 8 observed bits + final identical to independently written
C++ -O3 sequential and hand clamp-composition using integer ceiling thresholds.
Sequential83.955s; auto cold605.875ms (138.57x), compiled cold931.375ms (90.14x);
standalone build682.342ms+4.271ms=686.613ms (122.27x), prebuilt4.271ms
(19,656.6x), hand7.639ms (1.79x). Raw actual timings retained. Not a universal
application-speed claim.
