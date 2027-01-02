# Native mixed arithmetic/finite state portfolio (v59)

The previous native finite table required the *whole* state/input packed
width to be <=16. This made an independent combination of 32-bit word
operations and small nonlinear queues ineligible despite semantic closure.
New native partitioned periodic v2 combines exact modular translation
and complete local finite tables in one generated binary.

- Source BDD roots prove each closed state shard: every read of old state
  must lie within that shard. Determine its actual input support from
  the canonical roots, not declaration width or sampled observations.
  Project the local state and external input bits, preserving arbitrary
  noncontiguous global bit positions. The bit-sliced Shannon identity
  evaluates each complete local truth table. Each row is represented,
  hashed, and reconstructed on independent source/certificate verification.
- Translation words use proved input-control cofactors and arithmetic
  progressions over the period. Finite tables use exact bounded
  boundary-state orbit, prefix counts and first time at original clocks.
  Only the shard's state changes; its input comes from the shared pattern.
  Merge disjoint output observations/final state in original bit order.
- Local combined state+input <=16, global table cap 262144 rows,
  packed state and input <=64 each, finite per-scenario work <=2M,
  boundary limit32768, at most 8MiB temporary per finite shard. Reject
  unsupported/over-budget work, never return approximation. Nontranslation
  modular controls use complete local finite table when it fits; otherwise
  only explicitly admitted translation phases are supported.
- Old source and periodic v1 compiled artifact reconstruction stays
  byte-compatible. New v2 certificate adds source-derived native_plan
  including table row hashes and strategy; altered plan is rejected.
  Typed result reports execution_plan separately from source-pattern
  candidate metadata and uses null for unavailable compiled orbit step count.

Actual mixed source model: 47 state bits, 41 input bits; 32-bit modular
word, singleton marker, two independently evolving nonlinear 7-bit
transaction/service queues. Global enumeration would require 2^88
assignments; compiled plan uses one arithmetic word plus tables 4+1024+1024
=2052 rows. Every local table row checked against direct independent BDD
evaluation; 25 short scenarios all 47 observations against original
scalar PureGlyphProgram, 30 arbitrary long ~100M trajectories all
observations reference/native exact, dynamic selected bits, zero horizon,
noncontiguous fields and unused input support, scope budget rejection,
real standalone compile and byte-for-byte independent binary rebuild,
forged table digest rejected. Focused4/4.

Benchmark same model with 64 long periodic scenarios, 20 named output
observations, independent optimized C++ split/fused sequential comparators
and independent hand closed-form/orbit. Prebuilt/native and typed CLI
already match strong hand outputs; full sequential timing in progress.
Raw recovered-hybrid-periodic-v59.json when complete. No general app
speed or formal machine-code proof claim.
