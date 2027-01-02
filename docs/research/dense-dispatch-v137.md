# V137: density-dependent exact raw block selection

ABI24 automatically chooses explicit raw block vs previous exact raw
run-discovery/tick path. Eligibility requires source-proved contiguous
masks and affine-block or multiple modular complements. 64 distributed
adjacent pair samples estimate density; exact bounded pulse-prefix
check avoids most high-output-density cases. This is cost-only; both
paths fully validate actual input and are exactly equivalent.
Explicit resident-raw-sequential and resident-block remain available,
sample_strategy read-only diagnostic. No global specialist engines changed.

5 focused tests pass (all native kinds, width/key edges, 256 patterns,
independent scalar event boundaries and capacity, mislabeled density).
Actual paired 8M raw ticks, 4 conditions, seven repeats, thread CPU ms:
- CRC random 190.78 sequential→67.54 auto; hand97.58, ordinary70.92.
- CRC eventful 212.96→82.33 auto; hand61.63.
- CRC no pulse 211.65→70.34 auto; ordinary37.02.
- CRC held sparse 0.686→0.894 auto (sequential selected), forced block29.85.
- Four timers random 324.71→184.51 auto; hand181.91.
- Four timers eventful 360.12→225.27 auto; hand173.70.
All complete state/event outputs match independent C++ ordinary and strong
reference. Actual timings and remaining two timer cases in raw evidence.
Dense cases choose block, held sparse cases choose original. Automatic
raw path now 1.6–3x previous on dense data but not universal 100x.
Source preparation and network transfer not included in these kernel/API
measurements. Full regression pending.
