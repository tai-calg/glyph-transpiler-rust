# V150: strict mixed-radix input encoding for existing region wire
Certified finite input domains are ordered Cartesian products; validate
exact field names and types (bool is not int), compute index in mixed radix
without repeated list scans. Partial patch updates only changed input
digits; no reconstructed full dictionary per event. Initial state and
event order/limits remain validated. The binary packet is identical to
existing encoder; no source result or transition is cached. Resident CLI
uses this route; old reference/per-source native route unchanged.
Tests: all finite input domain indices match, 320 randomized full/partial
cases across Boolean and enum inputs match original packet bytes, invalid
type/field/horizon/order rejected. Four existing pinned region resident
tests including actual CLI pass.
Paired 9 repetitions 1000 events old full4.557ms->1.299ms (3.51x),
old patch materialize4.306->1.938ms (2.22x). 100k events old full285.183->
114.565ms (2.49x), old patch427.043->127.973ms (3.34x), exact packet.
Dense typed input is still slower than a preencoded native producer.
