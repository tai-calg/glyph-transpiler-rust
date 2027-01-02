# V108 reuse a canonical-proved semantic vector candidate

Source portfolio preparation already discovers every semantic vector
candidate by exact canonical BDD cofactor comparison. A pulse dependency
can join such a vector into a larger orbit shard, so the prior portfolio
retained only chosen independent ALU vectors and recomputed the same
candidate during modular trace lowering. V108 keeps this exact in-memory
evidence separate from the historical partition certificate. Resident
modular lowering may reuse it, and copies/validates the pulse BDD root
independently; ordinary compiled historical routes still perform their
original independent reconstruction. Verification always rebuilds fresh
canonical source and its candidates. No untrusted cache or omitted
source-semantic condition. New test directly compares all output
certificates of old independent discovery and reused candidate on the
wide runtime-variable source; exact. Full random/long modular constant,
variable and reset source comparisons passed (2 focused tests).

11 samples per mode, same source plan hash exactly identical
514948aebb521c9d29b0823a9f047ec13e361dde2f20f712112557b6075c280b.
V107 prepare247.626ms / verify238.598ms vs V108 prepare256.653ms /
verify184.033ms (~23% verification time reduction, preparation did not
improve in this contended grouped measurement). Do not claim a cold
speed win from this test. Profiling data show redundant vector discovery
removed, but the full typed parser, canonical BDD and diagnostics remain
the major preparation overhead. Need controlled paired timing and choose
modular proof before affine lowering only when exact source candidate
supports it. Raw data and diagnostic profile included.
