# V151: published typed unsigned packet schema, independent direct producer
Expose explicit glyph-region-packet describe/encode/run/stream; same existing
GLYM packet. Schema states mode order, typed input field domain/stride, exact
counter order/width maxima, query contract and source fingerprint. Pure
island optional and original raw source certificate is distinct; no system
or lifecycle effects. Runtime pin mandatory separately. No untrusted plan
in packet. Component queries are independently source-verified.
Encode validates typed config and exact partial patches; assertions are
not part of binary input. Run with supplied JSON scenarios requires exact
byte match before checking the original assertions; raw/stream reports
assertions_supplied=false. Stream is bounded length-framed private local
stdin/stdout, repeated independent inputs, no network listener. Malformed
frame error followed by valid same result; wrong pin and mismatched typed
input reject without result. Actual original host-system pure island with
query/assertions/2x100M, descriptor, typed encode, direct raw+checked and
valid/error/valid stream focused test passes.
