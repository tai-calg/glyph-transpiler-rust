# V132: optional lossless compressed observation output

CLI --event-format packed-zlib-base64 publishes zlib level-1 compressed
portable 12-byte little-endian tick:u32/state:u64 records, base64 encoding,
explicit event_encoding little-endian-u32-u64-zlib-v1. Written count
gives exact original byte count (12*written). Default JSON and previous
packed-base64 unchanged. All original states, event contents/order
and ticks retained; dependent clients must explicitly request the format.

Actual same replay, same compressed input, server serialization plus
client deserialization/independent event comparison (15 paired runs):
- Sparse64 6.4B ticks: JSON 53,046B / 6.046ms; packed 35,931B /
  5.004ms; zlib-packed 31,378B / 7.126ms (40.8% smaller than JSON,
  12.7% smaller than packed, slight CPU cost).
- Fragmented8 8M ticks: JSON 322,037B / 27.038ms; packed 192,431B /
  17.240ms; zlib-packed 119,250B / 20.954ms (63.0% smaller than JSON,
  38.0% smaller than packed). All event tuples and final state exactly
  independently decoded and matched, no dropped observations.
CPU timing excludes network propagation; size is actual serialized JSON.
Two focused tests pass including empty event streams; full regression
pending. Use uncompressed packed when low latency matters more than
transfer size. No lossy compression.
