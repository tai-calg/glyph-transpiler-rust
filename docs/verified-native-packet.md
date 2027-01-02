# Native pinned binary input (experimental)

The result-only compiler accepts the same proved pure region and
finite/affine contracts as the JSON input route. It can also read compact
binary input already produced by a typed application or a preceding
compiler run. It does not execute external effects.

```
glyph-native-direct-build --output ./compiler
./compiler --source source.glyph --function step --spec scenarios.json --output-dir first
./compiler --source source.glyph --function step --spec metadata.json \
  --packet first/packet --packet-sha256 <trusted-lowercase-sha256> --output-dir next
```

The binary route's metadata is a small JSON object with exactly these fields:

- `format`: `glyph.verified-native-packet.scenarios.v1`
- `contract`: the existing explicit scenario format and observation contract
  (`components` for `glyph.verified-multi-control.scenarios.v1`;
  optional `queries` for `glyph.verified-region.scenarios.v1` or
  `glyph.verified-region.periodic.v1`).
- `scenarios`: one entry per packet record, in the same order. Each contains
  `name` (unique nonempty), `ticks` (exact logical horizon, including periodic
  repeats), and `assertions` in the original contract's type.

The existing little-endian packet formats are unchanged; the source-derived
fingerprint must match the newly proved plan, including the original source
binding when `--pure-island yes` is used. A native packet is not a proof
of equivalence to any *other* external data: it is itself the exact input.
The caller supplies the expected SHA-256 independently. Sidecar names and
assertions are bound by a separate certificate digest; names are positional
metadata, not fields contained in the older binary packet.

Every record length, horizon, batch limit, input value, event order and work
limit is checked. The result, packet, plan and report are emitted exactly as
for the equivalent JSON route. No output directory is published on invalid
input; a well-formed scenario whose assertion evaluates false is a valid
completed result (exit 1). SHA-256 is not a substitute for source proof.

This removes repeated JSON event decoding when the upstream application
already sends binary input. Converting an existing JSON workload to the
packet initially has a cost. It also does not remove the computation
needed for actually dense and irregular input or claim an automatic
compression of user data.
