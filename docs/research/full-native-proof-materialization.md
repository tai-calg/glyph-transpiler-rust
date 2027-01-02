# Complete source proof artifacts without duplicate serialization

The complete native certificate path returns canonical binary plan words
plus fingerprint, source identity, schema and certificate. Previously it
materialized the identity byte stream and then encoded all plan words a
second time into the exported plan. The checked route already streamed
the canonical little-endian word representation. The complete route now
uses that identical stream for its fingerprint, reserves the exact plan
header and word/descriptor extent, and copies contiguous words on the
little-endian target. For other byte orders, or an explicit test override,
the original per-word little-endian encoding is retained.

The proof semantics, validation of action rows, source pinning, wire
format and plan words are unchanged. No hash-only replacement of
independent structural validation is introduced. Tests compare exact
full native and portable bytes against an independent explicit encoder,
including empty, odd-sized and large vectors and separate descriptor
words. Functional product comparisons also include island source binding,
complete source plan/certificate/schema, result bytes, all assertions,
counters, and rejected changed-source pins. Performance comparisons
separate complete preparation from checked execution and cold process
startup, full file I/O and output.
