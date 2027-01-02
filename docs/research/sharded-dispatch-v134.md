# V134: measured cost selection for exact resident run strategies

ABI21 automatically selects sequential or independent shard scan for
resident run input, based on 64 distributed adjacent pairs and the exact
pulse automaton on a bounded first 32 spans. Choose sharded when sampled
local input coalescing >=60%, with dense observed-pulse prefix fallback.
This is only a performance estimate; both algorithms independently
validate complete inputs and preserve complete final state/events.
Adversarial samples hiding changes cannot skip validation/observations.
Explicit resident-sequential and resident-sharded retained for paired
calibration and test; Program.run_strategy gives read-only diagnostic.
Global specialist contexts and small workloads continue sequential.

5 focused tests pass, including 7 source/projection combinations,
packed/ordinary, direct auto/forced comparisons, adversarial samples,
invalid horizon and capacity. 48 scenario auto choices from randomized
and locally correlated cases all chose expected strategy; every output
equal to independently written C++ reference. 15 paired wall and
thread CPU samples per case, CPU milliseconds including event unpack:
| source/input | old sequential | auto | strong hand |
|---|---:|---:|---:|
| CRC/random |6.221|6.228|6.228|
| CRC/local no pulse |3.978|1.722|4.076|
| CRC/local eventful |4.763|2.794|4.692|
| four timers/random |5.562|6.011|3.458|
| four timers/local no pulse |2.498|1.414|0.757|
| four timers/local eventful |3.321|2.466|1.495|
Wire paths equivalent, separate real wall measurements retained;
shared-load noise notably in random four timers, so report CPU and wall
rather than overstate. Automatic on correlated input is 1.35–2.31x previous
sequential. Random four-timer auto can still be slightly slower even
when fallback selected, and strong hand wins. No universal speedup.
Full regression pending.
