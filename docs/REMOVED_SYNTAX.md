# Breaking syntax removal (development branch)

The new compiler rejects the following old source constructs:
- Contract declarations: World (`'@Name`), Protocol (`'>Name`), Handler (`'!Name`), Law (`'?Name`), Bundle (`'Name`).
- Contract applications (`@{...}`), including field annotations.
- All explicit capability conversions using `as`, including publish, shared clone, downgrade, link clone and resolution.

Do not simply strip Contract annotations from safety-critical programs: move required dispatch, communication, timeout, retry, compensation and recovery behavior into explicit functions, Machines or Host code. Product temporal Laws can be expressed using ordinary temporal specs (`?name(*Product)=...`). Lifecycle requirements need explicit observations.

Capability conversion has no automatic replacement. Choose a capability at the declaration/Host boundary; ordinary ownership moves, borrows, Resource state transitions and existing type syntax remain available. Resource state transition does not imply a capability conversion.

The compiler no longer constructs Contract models or emits `contracts-ir.json`, `runtime-contract-ir.json`, or the corresponding typed-design keys. Consumers must treat these as absent, not empty. Remaining IR envelopes retain their previous schema identifiers and keys. Existing historical JSON readers remain for compatibility; no legacy language input is accepted.

Machine and Machine Assembly, temporal specs, macros, functions, systems, and RTAI static analysis are outside the removal. In particular the internal RTAI effect contracts and ordinary Host boundary requirements are not the removed Contract DSL.
