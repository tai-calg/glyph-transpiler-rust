# Glyph synthesizable Boolean RTL prototype

The new optional command translates a **pure Boolean product** next-state
function into synthesizable SystemVerilog. Nested products are encoded as
packed vectors, first declared leaf least significant. Ordered guards and
acyclic function calls are preserved. There are two output modules:
`glyph_next` (combinational transition) and `glyph_clocked` (synchronous
load and next-state register). For now enum, numerical, effects, recursive
calls and physical timing are explicitly outside the admitted fragment.
This is an isolated design and verification path, not a replacement for
the general Glyph compiler.

## Emit and formally verify the actual FIFO

Yosys 0.52 and ABC 1.01 used for this research; tools need not be globally
installed. Substitute actual local executable paths.

```sh
python -m glyph.verified_rtl_cli examples/verified_fifo.glyph \
  --function step --output fifo.sv --reference fifo-reference.sv \
  --certificate fifo-certificate.json --yosys /path/to/yosys \
  --sat-report fifo-sat.json --abc /path/to/yosys-abc \
  --netlist fifo-netlist.v --netlist-report fifo-netlist.json
```

The source-bound certificate records the exact typed leaf order, canonical
source ANF polynomials, generated implementation/reference SHA-256 and
diagnostic points. The independent symbolic evaluator does not use the
SystemVerilog renderer's expression tree. Ordinary source interpreter
diagnostics independently check Boolean basis and random concrete inputs.
Yosys SAT verifies the actual emitted RTL rather than trusting a render
receipt: combinational mismatch is unsatisfiable, a load establishes equal
registers, and equal pre-state plus arbitrary Boolean input preserves
equality at the next step. Those latter two obligations give an induction
proof for synchronous transitions after load. The generic clocked netlist
is also independently checked after synthesis. No analog clock timing,
metastability, CDC, setup/hold, placement, routing or silicon timing proof.

If Yosys is omitted, the command generates and source-checks a reference
and certificate, but explicitly reports **SAT not run**. Unsupported
semantics, failed proof or synthesis are errors rather than approximate
outputs. Existing output file names are rejected.

## Proof-gated gate count / logic depth candidates

```sh
python -m glyph.verified_rtl_cli examples/verified_fifo.glyph \
  --function step --output fifo-opt.sv --reference fifo-opt-ref.sv \
  --certificate fifo-opt-cert.json --yosys /path/to/yosys \
  --abc /path/to/yosys-abc --netlist fifo-opt-netlist.v \
  --netlist-report fifo-opt-report.json --strategy area-auto
```

`area-auto` compares structural and shared Boolean decision DAG candidates
with several deterministic variable orders using actual Yosys/ABC generic
gate mapping, not node count alone; every eligible netlist must pass
equivalence, and winner RTL is proven again. `depth-auto` prioritizes
longest combinational topological path depth proxy. Specific strategies
(e.g. `shared-support`) can be selected without portfolio synthesis.
Generic cell counts and topological depth are not technology-mapped
area or measured clock frequency. Decision DAG Shannon cofactor witnesses
are exact GF(2) identities, bounded by explicit resource limits.

Recheck a saved artifact independently:

```sh
python -m glyph.verified_rtl_cli examples/verified_fifo.glyph \
  --verify fifo-opt-cert.json --output fifo-opt.sv \
  --reference fifo-opt-ref.sv --yosys /path/to/yosys \
  --netlist fifo-opt-netlist.v
```

## Reproduce

```sh
python scripts/benchmark_verified_fifo.py --verilator /path/to/verilator
python scripts/benchmark_generated_fifo.py --verilator /path/to/verilator
python scripts/benchmark_verified_rtl_optimization.py \
  --yosys /path/to/yosys --abc /path/to/yosys-abc
```

The FIFO is a real four-entry, eight-bit synchronous FIFO model with
memory, read/write pointers, full/empty, reset, and read-before-write at
full concurrent push/pop. The proof of source-to-RTL is distinct from the
accelerated virtual observer. Long held input spans can skip most ticks;
dense varying input workloads explicitly compare exact native fallback,
actual generated RTL and independently written C++. The proof is over the
specified source model, not a guarantee that it meets every system-level
design requirement.

## Reachability-aware compact RTL (qualified load interface)

```sh
python -m glyph.verified_rtl_compact_cli examples/verified_fifo.glyph \
  --function step --contracts examples/verified_fifo_scenarios.json \
  --out-dir fifo-compact --yosys /path/to/yosys --abc /path/to/yosys-abc \
  --transition auto --objective area
python -m glyph.verified_rtl_compact_cli examples/verified_fifo.glyph \
  --verify fifo-compact --yosys /path/to/yosys
```

This opt-in path discovers reachable controller states under synchronizing
inputs and searches injective bit projections. The `load_valid` output
qualifies initial loads; invalid loads hold the existing state. Full
original state is decoded on the reachable domain. Selected RTL and
netlist must pass exact load-validation, initialization, induction
and invalid-load hold SAT obligations. `--transition project|minimized|auto`
selects source projection, direct Boolean minimization or both;
`--objective area|depth` selects the measured generic mapping proxy.
`--limit` bounds projections per transition strategy. No arbitrary invalid
initial state equivalence and no silicon timing claim.

```sh
python scripts/benchmark_verified_compact_fifo.py --help
```

## Reset-only qualification (no arbitrary state load)

```sh
glyph-rtl-reset examples/verified_fifo.glyph --function step \
  --contracts examples/verified_fifo_scenarios.json --out-dir fifo-reset \
  --yosys /path/to/yosys --abc /path/to/yosys-abc \
  --initial-data equal-data --transition auto --objective area
glyph-rtl-reset examples/verified_fifo.glyph --verify fifo-reset \
  --yosys /path/to/yosys
```

Use `equal-data` explicitly if corresponding data registers are assumed
equal before the synchronizing edge (FIFO memories are NOT initialized
by the reset); `arbitrary` only when independently arbitrary complete
states can be proven to converge. The uncompressed source itself must
first pass the reset contract. A nonvacuity witness and independent
reset-base/induction obligations cover actual generated and mapped RTL.
The certificate and reference are reconstructed from source at verification.
Both full-state and compact designs have identical clock, input, full
state and validity output ports. `project-sync` adds a derived sync
override and `minimized` constrains all invalid codes under synchronization.
No electrical timing or arbitrary pre-reset behavior guarantee.

### Arbitrary controller encoding

`--encoding auto` searches both original-bit projections and dense binary
or Gray assignments derived from the reachable transition graph.
`--encoding dense` searches the dense assignments exclusively, using
direct minimized transitions. `--encoding projection` retains the
original-bit-only approach. All selected outputs remain independently
SAT-qualified; a minimum register count is not necessarily the best
mapped cell count. Try the independent serial receiver:

```sh
glyph-rtl-reset examples/verified_serial_receiver.glyph --function step \
  --contracts examples/verified_serial_receiver_scenarios.json \
  --initial-data arbitrary --encoding auto --objective depth \
  --out-dir serial-depth --yosys /path/to/yosys --abc /path/to/yosys-abc
```

The serial receiver reset initializes all state, unlike the FIFO.

### Semantic control and datapath optimization

The reset compiler now supports `--transition request-mux`: classify
the exact source request-conditioned code table as constant, hold,
XOR, modulo add/subtract or general Boolean transform, and encode a
proof-checked request selector tree. `--datapath residual-mux` specializes
the source Boolean polynomial over reachable controller/request valuations
without enumerating payload assignments; equal symbolic residuals share
selectors. Default `auto` explores these together with previous paths.
`--strategy auto` compares structural and shared-support source renderers;
`full-auto` additionally compares all existing source decision orders
(subject to 512 candidate cap and --limit). `--objective registers`
prioritizes code register bits; area and depth choose measured mapped
statistics. Report includes both raw Yosys cells and logic cells excluding
scope metadata, measured Pareto frontier, compile and mapping costs.
Only selected candidate is fully SAT-qualified.

## Actual iCE40 technology mapping (virtual functional qualification)

```sh
glyph-rtl-ice40 examples/verified_fifo.glyph \
  --yosys /path/to/yosys --cells /path/to/yosys/share/yosys/ice40/cells_sim.v \
  --portfolio fifo-reset --out-dir fifo-ice40 --objective lut
glyph-rtl-ice40 examples/verified_fifo.glyph \
  --yosys /path/to/yosys --cells /path/to/yosys/share/yosys/ice40/cells_sim.v \
  --verify fifo-ice40
```

Map the source-certified reset portfolio into actual iCE40 LUT4, FF and
carry cells; select by measured LUT/FF/cell count. `--renderer structural`
or `--renderer auto` optionally re-renders source candidates before
actual target mapping, without using generic logic results as a target
metric. Every selected primitive netlist receives SAT proof after
source certificate reconstruction. Uses actual bundled Yosys primitive
definitions, with only DFF configuration initialization removed for
stronger arbitrary-state reset qualification. Every mapped FF clock
must connect to the original source clock. No placement/routing, silicon
area, device clock frequency, bitstream or physical board operation.

### Source-certified memory array extraction

```sh
glyph-rtl-reset examples/verified_fifo.glyph --function step \
  --contracts examples/verified_fifo_scenarios.json --out-dir fifo-array \
  --yosys /path/to/yosys --abc /path/to/yosys-abc \
  --initial-data equal-data --datapath memory-array
```

Explicit memory-array target detects a complete single-write/single-read
bank and registered read-out from exact source residual polynomials,
including mutually exclusive write selectors, common payload bit lanes,
old-value read and hold. Emits an actual synchronous HDL array, preserves
every original state output, and independently proves actual RTL and
mapped netlist. No default change, no silent reduction of observable
state or arbitrary memory initialization. The independent 3x4 example
`verified_circular_store.glyph` exercises non-power-of-two and interleaved
source layout. Full source state remains visible; internal block RAM
mapping is not implied.

### Explicit practical observation ports

```sh
glyph-rtl-observed examples/verified_fifo.glyph --candidate fifo-array \
  --observe examples/verified_fifo_observation.json \
  --out-dir fifo-practical --yosys /path/to/yosys --fabric ice40 \
  --cells /path/to/share/yosys/ice40/cells_sim.v
glyph-rtl-observed examples/verified_fifo.glyph --verify fifo-practical \
  --yosys /path/to/yosys --cells /path/to/share/yosys/ice40/cells_sim.v
```

This separate opt-in target requires an explicit ordered list of source
leaf paths; it does not change the default full-state interface. Mapping
does not include proof-only output ports. Actual mapped hidden compact
code, bank storage and read register are recovered as a complete
source-state relation; exact observed output trace and relation are
proved after the qualified reset edge. If mapping removed required
witness signals, generation is rejected. The initial target supports
generic or iCE40 LUT/FF/carry, not BRAM. No physical device or timing claim.

### Larger RTL-only memory and actual BRAM mapping

For a wider data component, the separate explicit contract
`{"backend":"rtl","queries":[]}` permits Boolean RTL verification rather
than imposing affine simulation limits. The closed finite controller
must still agree with every root transition in the independent canonical
whole-source ANF. It is not a temporal simulation backend.

```sh
glyph-rtl-reset examples/verified_large_store.glyph --function step \
  --contracts examples/verified_large_store_scenarios.json \
  --out-dir large-array --yosys /path/to/yosys --abc /path/to/yosys-abc \
  --initial-data equal-data --strategy structural --encoding projection \
  --transition request-mux --datapath memory-array
glyph-rtl-observed examples/verified_large_store.glyph \
  --candidate large-array --observe examples/verified_large_store_observation.json \
  --out-dir large-block --yosys /path/to/yosys --fabric ice40-bram \
  --cells /path/to/share/yosys/ice40/cells_sim.v
glyph-rtl-observed examples/verified_large_store.glyph --verify large-block \
  --yosys /path/to/yosys --cells /path/to/share/yosys/ice40/cells_sim.v
```

The block target is bounded to a single 8-bit mode1 SB_RAM40_4K and
source-proven no same logical word collision. Actual mapped functional
model proof recovers corresponding physical storage cells and checks
the complete internal state relation and observable outputs. Physical
row collision freedom is checked separately and explicitly reported;
the one-word-ahead example fails that stronger property. The
`verified_block_store` two-word offset example proves it. Still no
device timing, physical safety guarantee or bitstream generation.
