# Native BDD reachable orbit for wide closed nonlinear shards
A complete table is unnecessary for a closed shard when the state actually
visits a short orbit under the explicit held or periodic input. Preserve
source partition and exact canonical BDD support. Compact postorder graph
includes each reachable decision node and root; certificate includes SHA256
and exact arrays, rederived from source during verification. 16-bit table cap
remains unchanged; wider combined support uses the BDD path only if existing
native plan is unsupported. Exact canonical function is evaluated per reached
state, with hash lookup of full state (collision resolved by equality).
Period-boundary cycle detection follows all phase ticks; replay one detected
cycle to count observations and a remainder, earliest occurrences come from
the first full traversal. No approximation, no inferred future. Bounded
work/visited boundaries/allocation; reject actual long orbit on cap. Block
aggregate bound counts at most twice the bounded orbit or the true horizon,
including short direct path. Native event v4 / periodic v3 certificate new;
old formats still reconstruct original source and C. No machine-code proof.
24-bit coupled feedback register example has 4 input bits, 107 reachable BDD
nodes vs 268,435,456 Cartesian assignments. 1,000 random graph assignments,
48 mixed short expanded trajectories, long explicit blocks and long direct
event/periodic routes compared with independent reference; 18-bit long
counter rejects on cap; new standalone binaries rebuilt and tampering rejected.
