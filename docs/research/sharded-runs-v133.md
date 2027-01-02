# V133: independent local run scans, complete projected event trace

ABI20 experimental resident-sharded engine:
1. Validate original complete run input and horizon.
2. Finite pulse group discovers the complete chronological timeline
   independently, coalescing adjacent spans with the same exact input support.
3. Advance each independent complement at every relevant local input change
   and required event boundary. Merge only that group's projected bits into
   the already recorded event; unobserved groups still compute final state.
4. Publish the complete final state/events only after success.
Supports native/portable packed run input, variable operand masks, finite,
constant modular and affine groups. Global specialized engines fall back to
their original run path. Default dispatch unchanged.

Tests: two focused, seven source/projection combinations, empty/random/long,
packed/native, malformed horizons, eventful boundary independent scalar,
capacity failure, 100M held runs. Existing packed compatibility two tests pass.

Same native run buffer and all output bytes (8M ticks, 8 scenarios,
15 randomized repeats, C++ ordinary single). Reference is independently
written scalar and strong hand arithmetic/GF2:
| source/input | C++ tick ms | Hand ms | old native ms | sharded native ms |
|---|---:|---:|---:|---:|
| CRC mixed/random |15.049|8.423|6.278|6.363|
| CRC mixed/local no pulse |20.267|5.154|4.408|2.219|
| CRC mixed/local eventful |23.228|7.012|6.047|3.317|
| four timers/random |30.848|3.098|5.779|6.940|
| four timers/local no pulse |39.131|0.808|2.651|1.473|
| four timers/local eventful |24.454|1.348|3.041|2.290|

CRC local no-pulse 1.99x over prior path, 2.32x vs strong hand, local
eventful 1.82x over prior and 2.11x vs strong hand. Four timer workloads
improve over prior but still slower than strong hand. Random input is
negative, hence forced/experimental only at this stage. Packed path
also exact. Complete input/output and source prep are separate; no universal
100x claim. Next: data-driven selection with sequential fallback and exact
same semantics.
