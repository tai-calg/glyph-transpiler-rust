# V126: bounded exact GF(2) affine nibble table

After native validation of every affine power and geometric sum, derive
nibble tables solely from those verified columns. 8–16-bit affine groups
can use four or fewer nibble lookups instead of scanning every set bit;
larger or capacity-limited groups retain the same exact generic path.
The 41,472-byte pool is fixed and pointer-free (context copies remain
valid); it changes ABI to 17 and no source plan format. Note extra
resident memory and initialization are not free. No source proof or
observation is removed.

Independent C++ ordinary (one sample), strong hand and ABI16/17 (seven
rotated repetitions) with identical complete event and final-state results:

|Workload|C++ tick ms|Strong hand ms|ABI16 ms|ABI17 ms|
|---|---:|---:|---:|---:|
|800M ticks, 819 spans, 219 events|1339.427|0.222|0.301|0.267|
|8M ticks, 53046 spans, 11956 events|14.905|9.013|12.855|10.055|

Fragmented path 1.28x over ABI16, within ~12% of strong hand. Sparse
path 1.13x, still slightly slower than strong hand. Independent native
runtime rebuild succeeded. Existing 6 focused tests pass. New mixed
width tests exercise multiple affine groups, finite 8/9-bit partners,
and >16-bit fallback. Initial fixture containing only 8-bit groups
correctly selected finite engine (not affine); test expectation was
fixed to include wide affine groups, original failure retained. Full
regression pending. No universal 100x claim.
