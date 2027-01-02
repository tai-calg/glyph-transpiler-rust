# Glyph verified acceleration prototype — usage and proof boundaries

The normal Glyph language, design generator, Studio, and Rust transpiler
remain unchanged. These optional commands evaluate a **pure typed virtual
next-state function** over many ticks with explicit observations. They do not
speed up arbitrary programs, control real equipment, or prove x86 machine
code. An independently checked source/IR transformation is the authorization
for skipping operations; empirical cost estimates only choose a route among
exact observers.

## Run from the checkout

Python 3.12 and a C++20 compiler are sufficient for the commands below.
The interpreted route needs no compiler. Rust is only needed to run the
original project's Rust integration tests.

```sh
# Mixed graph: two finite clocks, data path, numeric region, affine feedback.
python -m glyph.verified_sim_cli examples/verified_mixed_partition.glyph \
  examples/verified_mixed_partition_scenarios.json \
  --function step --output mixed-result.json --multi-executor auto

# A joint clock period of 215441, compressed to one active phase.
python -m glyph.verified_sim_cli examples/verified_multi_gate.glyph \
  examples/verified_multi_gate_scenarios.json \
  --function step --output prime-result.json --multi-executor auto
```

After installing the package in a private virtual environment, the same
commands are `glyph-sim`. Output must not exist already. The format field in
the JSON selects the backend. `--multi-executor reference` is the default;
`auto` permits exact native tick fallback for a proved multi-control
plan when the cost model favors it or the periodic method exceeds its
admitted proof budget. `native-tick` requests the fallback explicitly.
Only multi-control parts of a mixed graph are affected by this option.

For an offline certificate, extract the component observation contract:

```sh
python -c 'import json; from pathlib import Path; p=Path("mixed-contract.json"); p.write_text(json.dumps(json.load(open("examples/verified_mixed_partition_scenarios.json"))["components"]))'
python -m glyph.verified_build_cli examples/verified_mixed_partition.glyph \
  --backend graph --function step --queries mixed-contract.json \
  --certificate mixed-certificate.json
python -m glyph.verified_build_cli examples/verified_mixed_partition.glyph \
  --backend graph --verify mixed-certificate.json
```

The graph verifier reconstructs the certificate from the source, type
structure, raw dependency graph, and observation contract. Mixed components
are derived only from closed weak components of the original AST and
explicitly re-parsed projected wrappers. Actual child proofs are separately
reconstructed. Runtime active gate identities are established from the
source-certified affine columns, not names, visual patterns, or observed
sample trajectories. CRT residue calculations, active counts and the
rank/select observation time map preserve the physical tick index.
Runtime Krylov invariant-span conditions are checked by exact GF(2)
arithmetic. The certificate does **not** authenticate a particular scenario
result or formally verify the native compiler.

## Observation and result contracts

- Time zero is included. Input events are applied at PRE-state tick t,
  and the next state is observed at t+1.
- Finite and numeric region paths report exact counts and first occurrence
  for their supported typed predicates. Affine paths report first hit and
  first miss of explicit parity queries; no arbitrary parity counts.
- Mixed graph observations remain per declared child. Cross-component
  dependencies are not ignored. No arbitrary cross-child temporal formula.
- `all_pass` covers the explicit assertions, not whether a user-defined
  scenario happens to validate all properties of interest.
- Result metadata distinguishes source preparation, reference execution,
  native build and execution, packet bytes, cost estimate, selected executor,
  and mixed part backends. Warm session measurements are not cold CLI
  performance.
- Native code does not silently substitute a different observation rule.
  It validates bounded packets and returns the same exact observation
  structure. Unsupported or over-budget fragments return explicit errors.

## Reproduce the independent benchmarks

```sh
python scripts/benchmark_verified_mixed_partition.py
python scripts/benchmark_verified_active_waveform.py
python scripts/benchmark_verified_multi_gate.py
python scripts/benchmark_verified_multi_dense.py
python scripts/benchmark_verified_multi_portfolio.py
```

Each benchmark executes an independently written optimized C++ tick
baseline, checks state and all observations, and compares hand-optimized
algorithms where present. Raw data under this directory include all
replicate timings and preparation/build times. Long synthetic held-time
workloads deliberately expose asymptotic opportunity. Dense, changing
inputs are separately measured and can be slower than optimized C++.
Warm Glyph vs cold hand C++ is not a like-for-like superiority claim.

Regression command:
```sh
python -m unittest discover -s tests
```

Concrete data-integrity example (standard reflected CRC-32, known message
and two long run-length bitstreams):
```sh
python -m glyph.verified_sim_cli examples/verified_crc32.glyph \
  examples/verified_crc32_scenarios.json --function step --output crc-result.json
python scripts/benchmark_verified_crc32.py
python scripts/benchmark_verified_multi_gate_lifecycle.py
```
The latter lifecycle benchmark compares against persistent hand-written C++
with 24 distinct scenario inputs and precomputed CRT/matrix powers.
