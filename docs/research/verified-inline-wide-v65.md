# Direct native Shannon evaluation for a wide canonical BDD
For a source-closed wide graph of at most 4096 compact reachable nodes, emit
each node as exact conditional on its source state/input bit and previously
evaluated low/high child. Root values are scattered into the original state
positions. This is the same graph and exact semantics as interpreter, not a
new sampled approximation. Larger graphs use interpreter to bound C source
size. The versioned plan records the per-shard step mode; wide interpreter
artifact versions retain old source bytes and recheck. New event certificate
v5 / periodic v4. All exact reachable-orbit and work bounds remain unchanged.
Same input benchmark 8x128k sparse and 8x20k dense irregular updates, 7
alternating measurements including packed stream I/O and processes; old
interpreter vs direct native and independent C++ sequential/hand. Sparse:
2.007->1.470ms (1.37x), C++ seq17.257ms (11.74x), hand2.898ms (1.97x).
Dense:30.397->10.659ms (2.85x), C++ seq12.315ms (1.16x), hand12.342ms (1.16x).
All 8 observations and final state exact; no 100x claim for dense. Source
size and compilation time in raw JSON. Previous V64 periodic long test 32
x~1e8: auto215.259ms vs C++ seq33.462s (155.45x), prebuilt2.572ms
(13,008x), hand2.553ms. Build+run395.233ms only 84.66x. No machine code proof.
