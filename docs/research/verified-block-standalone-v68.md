# Standalone native block compiler
`glyph-block-compile SOURCE --function step --output DIR --optimization size`
produces three source-certified C translation units and one native engine.
`--verify` reconstructs source partition, both native plan variants, generated
source hashes, exact compiler flags/identity and independent rebuilt binary.
Artifact format glyph.compiled-bit-blocks.v1. No Python runtime necessary after build;
machine-code proof is not claimed.

Protocol: decimal unsigned words, one independent scenario record:
`initial_state observed_mask word_count [kind ticks input_or_zero count data...]`.
Kind 0 is held-input event block with count pairs of relative tick/input words;
kind 1 is periodic block with zero input_or_zero and count phase words.
All scenario input is preflighted before running: width, positive block horizon,
total horizon, event time order, max words/blocks/events/phases, conservative
aggregate finite work bound across the scenario. Each record produces decimal
final state and (true count, earliest true, earliest false) for observed bits
in increasing source-bit order, -1 for absent. Shared boundaries counted once.
Independent records may follow; no cross-record state assumption.
Source-certified event/periodic dispatcher reused, including modular,
nonlinear BDD orbit, direct Shannon, constant and saturating word engines.
Tests cover mixed, constant, saturating, wider nonlinear and legacy translation
source: 12 random mixed trajectories each, all observations and final state
vs exact reference, independent rebuilt binary, manifest tamper rejection;
malformed raw stream and aggregate over-budget refusal (no output).
