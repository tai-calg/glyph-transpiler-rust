# V115 research probe: direct typed modular Boolean DAG identities
Generate exact carry/borrow/hold/reset candidate expressions using a compact interned Boolean DAG (truth-preserving commutativity, associativity, XOR parity and constant simplifications). Enumerate every input control cofactor in the typed source interpreter, retain symbolic word and operand bits, match every word output to the exact candidate node; validate old-word low-prefix pulse equality by literal conjunction reconstruction. No coordinate, source name, samples or heuristic acceptance. Any nonmatching term rejects. The direct result is currently a research probe, not a production resident plan or new trust mechanism. Existing canonical BDD proof path remains unchanged.
11 paired fresh typed-source proof runs, model parsed before timing, direct probe vs full canonical BDD resident plan:
- hold16 14.47 vs 96.80ms
- reset16 14.91 vs 97.64ms
- hold negative 1-bit prefix 13.33 vs 101.02ms
- reset positive 1-bit prefix 14.92 vs 98.71ms
For each run and every input control cofactor, word/operand/key positions, operation, predicate length and target agree exactly. Negative controls reject modified OR pulse, unsupported arithmetic, old pulse state dependency. Two focused tests passed. Direct probe does NOT yet construct exact projected resident bytes/certificate; the next experiment must derive exact semantic cone of recognized operations, reconstruct and independently compare entire plan, then qualify source/runtime interface. Timing is not a qualified end-to-end gain.
