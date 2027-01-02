# Explicit finite-horizon mixed schedules
A schedule is a sequence of positive-length blocks, each periodic or irregular
held input. Periodic repetition is explicit and stops at each block boundary.
Packed fields validated against source layout, cumulative horizon, event,
period, and block budgets. Entire configuration validated before execution.
Each block emits an initial-inclusive observation. At a shared boundary the
composition subtracts the common initial bit, offsets first occurrence times,
and passes the exact final state into the next block. This preserves all
initial and post-transition observations. Empty schedules retain time zero.
Reference mode uses one cumulative finite-orbit budget across all scenarios;
compiled mode reuses one native session per block kind and a conservative
aggregate finite-work bound, which can reject otherwise admissible workloads.
No approximation or fallback after runtime refusal. Auto remains reference
until lifecycle crossover is independently calibrated. Compiled v3 event /
v2 period artifacts remain unchanged. Not a proof of machine instructions.
