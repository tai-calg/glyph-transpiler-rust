# V113: exact bit-plane diagnostic execution
For the existing packed concrete diagnostics of canonical BDD proofs, replace each scalar root/assignment walk with exact bit-sliced Shannon mux evaluation of the existing reachable graph. Distinct lane per original assignment; all original assignments and all output bits checked against independent concrete source evaluator. All original scalar sentinel source checks retained. No source construction change, no sampling reduction, no skipped proof or candidate equality. Canonical certificates and discovered vectors unchanged. Historical nonpacked scalar route retained unchanged.
Alternating 11 fresh canonical preparations each, identical source and partition certificate and vector proofs between scalar diagnostic reference and new bit planes:
- variable modular32 133.725→104.716ms (1.28x)
- gated CRC32 17.140→14.903ms (1.15x)
- finite queue 4.625→4.007ms (1.15x)
Random proof diagnostic test spans variable order, widths1–12, BDD ops, lane count0–257, last-lane mismatch, malformed expected width. Raw times include complete BDD preparation, not only diagnostic kernel; no claim of new formal proof scope.
