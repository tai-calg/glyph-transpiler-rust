# Source-proved constant-word transition for real timers/counters
For wide closed state groups, examine every actual input-support valuation
(up to eight input bits). In a fresh canonical BDD proof workspace, each
cofactor must match either a constant reset or a ripple modular addition by
a constant derived from its value at zero. Whole-vector canonical equality
is the acceptance criterion. No inference from a sampled trajectory.
If any cofactor differs or proof exhausts its bounded resources, preserve the
previous exact BDD orbit path. Sparse bit positions are kept in the source
order; width wrap and reset priority are explicit. The selected plan records
all controls, operations and constant operands; event v6 / periodic v5 adds
the new plan while old artifacts independently reconstruct.

Native events coalesce equal operation and operand and use exact modular
floor-sum counts, first-hit times and final values. For periodic addition,
each phase is an arithmetic progression across the periods. When a period
contains a constant reset, its boundary state is independent of initial state:
execute one first period and one stationary repeated period, multiply counts,
then remaining tail. Python reference uses independent arithmetic routines
and the same complete proof, enabling automatic no-compiler acceleration.
No orbit cap is needed on proved constant words, but syntax/input/horizon
limits remain. Not a machine-code proof.

Verified: 32-bit up/down/hold/reset with all eight control assignments;
64 small mixed schedules against an independently written scalar loop;
long 100M events and periodic reset/no-reset exact against both generated C
and Python; 24-bit sparse group with separate marker and arbitrary add 37 /
reset45, 64-bit width; non-modular feedback and non-power-of-two counter
still reject constant proof; standalone independent rebuild and tampered
operand rejected. Test result and benchmark raw kept separately.

Measured on 64 scenarios ×~100M ticks, 7–25 explicit period phases, one
quarter containing resets, 8 observed bits + final exact versus independent
C++ -O3 per-tick and hand closed-form. Sequential 85.764s, auto cold
433.694ms (197.75x), compiled cold480.870ms (178.35x), standalone build
449.497ms+4.453ms (188.93x); prebuilt4.453ms (19,260.76x) vs hand7.999ms
(1.80x). All times include identical process input/output where applicable.
Raw repeated build/cold/prebuilt and sequential in recovered-constant-timer-v66.json.
