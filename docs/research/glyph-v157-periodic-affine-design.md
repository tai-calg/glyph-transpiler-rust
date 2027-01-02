# V157 research design: affine repeated-input block acceleration
V155/V156 only skip exact full-state period-start cycles; if one counter
monotonically drifts, a repeating input block still falls back until the
counter saturates. This is a real limitation for timed workload simulation,
counters and resource accumulation. Preserve V156 package and implement
separate candidate.
1. Reuse existing typed source-certified guards/query cells (do not add
   speculative similarity). For periodic() only, evaluate each positive
   input span with region-only engine and collect a bounded exact Jump
   trace containing cell, start, count, action for *all* jumps across
   complete period boundaries. Do not use internal skip with incomplete
   trace. Alternative record trace lazily only for blocks with repeats>4.
2. Record each boundary full-state key and region key, cursor, observation
   counts, values, history position. At repeated exact state boundary
   reuse existing exact skip. At repeating mode+region infer difference
   d between counter values (not assuming validity).
3. Accept drift only if Plan::prove(history,pos,d,limit,work) independently
   verifies every recorded jump's translated pre-cell interval and query
   post cell; reject any nonzero-drift counter assigned constant within
   block. This proof already exists for fixed input; it is independent
   of actual input if action identities come from a source-proved table and
   full input sequence repeats exactly. Confirm elapsed cursor integer
   multiple of full input period and unchanged input phase. Counts and first
   ticks from previous full period cycle used; first already observed.
4. Apply skip for q certified full cycles; update exact logical accounting
   and clear both trace/maps; fallback when bound exhausted, no silently
   dropped events. Cap history and clear associated snapshots when capped.
   Same source, all final state, modes/query count and first timestamps.
   No external effects/complete waveforms. No drift in cycle-only engine.
5. Test monotonic u32 work-time accumulation with two distinct inputs
   start/enable vs hold, no reset, guard threshold and query equality,
   saturated transition crossing, arbitrary initial counter, mixed spans,
   both positive/negative drift, zero drift exact, nonperiodic raw mismatch,
   all engines including tick; compare independent reference and direct raw
   bytes. Benchmark 99M clocks and 99k input interval cases, compact+raw,
   ordinary C++/Rust and independent hand same algorithm, setup/warm,
   irregular fallbacks. Regressions should reject automatic adoption.
6. Consider short exact existing cycle performance: retaining trace may slow
   common reset blocks. Only store bounded history until cycle established;
   measure independent V156 vs V157, separate engine selection if worse.
