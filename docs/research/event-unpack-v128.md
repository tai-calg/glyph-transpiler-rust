# V128: exact event output, without per-event ctypes proxies

Decode the native observation buffer in one struct.iter_unpack pass
with explicitly checked native offsets and stride. Return the same tuple
of integer pairs in the same order; do not transmit native struct
padding, and preserve the separate packed portable format. Validate
reported event count against capacity before either binary copy. Unusual
layouts retain the previous ctypes route.

Paired synthetic event unpacking (same event values, 5 medians): 11,956
events 5.207→1.602ms; 100k 129.587→19.540ms; 1M 1382.542→329.479ms.
All outputs exact, native execution not included. Additional actual
8M-clock mixed affine/timer/finite resident replay compared same engine
and old/new event unpack paths, all state/events equal (raw results
in evidence package). Ordinary and strong hand C++ native times are
not directly comparable with Python tuple conversion alone.
