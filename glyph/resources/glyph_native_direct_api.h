#ifndef GLYPH_NATIVE_DIRECT_API_H
#define GLYPH_NATIVE_DIRECT_API_H
#include <stddef.h>
#include <stdint.h>
#if defined(__GNUC__)
#define GLYPH_DIRECT_API __attribute__((visibility("default")))
#else
#define GLYPH_DIRECT_API
#endif
#ifdef __cplusplus
extern "C" {
#endif
/* ABI v1: synchronous source proof and result. No filesystem access.
   Buffers are borrowed until run returns; the result owns all output bytes.
   Return 0 = all assertions pass, 1 = valid result with failed assertion,
   2 = rejected (no result). Other system failures may kill the process;
   this API does not sandbox arbitrary callers or prove machine code. */
typedef struct glyph_native_direct_result glyph_native_direct_result;
typedef struct glyph_native_direct_prepared glyph_native_direct_prepared;
enum glyph_native_direct_flags {
    GLYPH_DIRECT_PURE_ISLAND = 1,
    GLYPH_DIRECT_BINARY_INPUT = 2
};
enum glyph_native_direct_artifact {
    GLYPH_DIRECT_PLAN = 0, GLYPH_DIRECT_PACKET = 1, GLYPH_DIRECT_RESULT = 2,
    GLYPH_DIRECT_CERTIFICATE = 3, GLYPH_DIRECT_REPORT = 4,
    GLYPH_DIRECT_ISLAND_SOURCE = 5, GLYPH_DIRECT_RESOLVED_CONTRACT = 6,
    GLYPH_DIRECT_PACKET_SCHEMA = 7
};
GLYPH_DIRECT_API unsigned glyph_native_direct_abi(void);
GLYPH_DIRECT_API int glyph_native_direct_run_v1(
    const char* source, size_t source_size, const char* spec, size_t spec_size,
    const char* function_name, size_t function_size, unsigned flags,
    const uint8_t* packet, size_t packet_size,
    const char* packet_sha256, size_t pin_size,
    glyph_native_direct_result** result, char* error, size_t error_size);
/* Accessor returns 0 on success, 2 for wrong argument or absent optional
   artifact. Returned bytes remain valid until destroy. They are not
   necessarily NUL terminated; use the returned byte length. */
GLYPH_DIRECT_API int glyph_native_direct_get_v1(
    const glyph_native_direct_result* result, unsigned artifact,
    const uint8_t** data, size_t* size);
GLYPH_DIRECT_API void glyph_native_direct_destroy_v1(glyph_native_direct_result* result);
/* Explicit prepared source and observation contract. The handle owns its
   immutable proof, not a cache keyed by untrusted caller hashes. Contract
   is the explicit format/queries or format/components object, no scenarios.
   Preparation returns 0 or 2. Separate handles are independent, and
   concurrent runs on one live handle use invocation-local state. Destroy
   only after all its calls return. */
GLYPH_DIRECT_API int glyph_native_direct_prepare_v1(
    const char* source, size_t source_size, const char* contract, size_t contract_size,
    const char* function_name, size_t function_size, unsigned flags,
    glyph_native_direct_prepared** result, char* error, size_t error_size);
GLYPH_DIRECT_API int glyph_native_direct_prepared_get_v1(
    const glyph_native_direct_prepared* prepared, unsigned artifact,
    const uint8_t** data, size_t* size);
GLYPH_DIRECT_API int glyph_native_direct_run_prepared_v1(
    const glyph_native_direct_prepared* prepared, const char* sidecar, size_t sidecar_size,
    const uint8_t* packet, size_t packet_size, const char* packet_sha256, size_t pin_size,
    glyph_native_direct_result** result, char* error, size_t error_size);
/* Compact mode returns only RESULT and compact REPORT. It evaluates every
   assertion and returns its bit in scenario/field/array order. No
   repeated plan, packet or full textual certificate/report copies. */
GLYPH_DIRECT_API int glyph_native_direct_run_prepared_compact_v1(
    const glyph_native_direct_prepared* prepared, const char* sidecar, size_t sidecar_size,
    const uint8_t* packet, size_t packet_size, const char* packet_sha256, size_t pin_size,
    glyph_native_direct_result** result, char* error, size_t error_size);
/* Numeric producer: already typed/domain-indexed application buffers.
   No source reparse or JSON event conversion. The receiver still verifies
   all packet bytes. All pointer/length pairs must describe valid memory.
   Multi: root states and affine words, snapshot bytes for initial plus
   each event; region: mode/counters and input indices; times are ticks
   or periodic span durations. Unused route fields must be zero/null. */
typedef struct glyph_native_numeric_scenario_v1 {
    uint64_t ticks, repeats;
    const uint8_t* root_states; size_t root_count;
    const uint64_t* state_words; size_t word_count;
    const uint8_t* snapshots; size_t snapshot_bytes;
    const uint64_t* times; size_t event_count;
    uint16_t initial_mode, initial_input;
    const uint16_t* region_inputs; size_t region_input_count;
} glyph_native_numeric_scenario_v1;
GLYPH_DIRECT_API int glyph_native_direct_pack_numeric_v1(
    const glyph_native_direct_prepared* prepared,
    const glyph_native_numeric_scenario_v1* scenarios,size_t count,
    glyph_native_direct_result** result,char* error,size_t error_size);
/* Caller-owned packet destination after preparation. No packet allocation
   or result object; other implementation allocations may occur. Provide capacity
   for the full wire packet; written and raw SHA-256 digest are set only
   on success. Packet bytes may be partially overwritten on error and
   must be discarded. Output ranges must not overlap any input range,
   each other, or the error buffer. Callers own all buffers. */
GLYPH_DIRECT_API int glyph_native_direct_pack_numeric_into_v1(
    const glyph_native_direct_prepared* prepared,
    const glyph_native_numeric_scenario_v1* scenarios,size_t count,
    uint8_t* packet,size_t capacity,size_t* written,uint8_t digest[32],
    char* error,size_t error_size);
/* Explicit binary-observation-only mode (no scenario assertion checks).
   Caller-owned immutable packet + trusted raw SHA256 bytes; no output
   allocation by this interface. The sizing helper validates packet shape,
   not content/digest; the run validates both and all observations.
   On error discard output bytes; written/digest/stats set only on success.
   Input buffers must remain unchanged during the call. Output ranges
   must be valid, disjoint from input and each other; error buffer separate.
   Stats: region seven values, multi four values followed by three zeros.
   Use run_prepared_compact_v1 where scenario assertions are required. */
GLYPH_DIRECT_API int glyph_native_direct_observation_size_v1(
    const glyph_native_direct_prepared* prepared,const uint8_t* packet,size_t packet_size,
    size_t* needed,char* error,size_t error_size);
GLYPH_DIRECT_API int glyph_native_direct_observations_into_v1(
    const glyph_native_direct_prepared* prepared,const uint8_t* packet,size_t packet_size,
    const uint8_t packet_sha256[32],uint8_t* out,size_t capacity,size_t* written,
    uint8_t result_sha256[32],uint64_t stats[7],char* error,size_t error_size);
/* Immutable validated scenario sidecar plan. It owns its metadata and
   binds to the exact prepared source/observation contract, batch size and
   horizons, not to input state or events. Reuse across distinct packets.
   Return 0 or 2 at preparation. Checked binary run evaluates every same
   scenario assertion in compact order, writes its little-endian packed bit,
   full observations, SHA and stats to caller-owned buffers; no text report.
   Return 0 all pass, 1 valid assertion failure, 2 invalid; discard outputs
   on 2. bit_capacity must cover ceil(count/8); null allowed if count zero.
   All buffer/lifetime/disjointness rules of observations_into apply. */
typedef struct glyph_native_direct_assertions glyph_native_direct_assertions;
GLYPH_DIRECT_API int glyph_native_direct_assertions_prepare_v1(
    const glyph_native_direct_prepared* prepared,const char* sidecar,size_t sidecar_size,
    glyph_native_direct_assertions** result,size_t* assertion_count,char* error,size_t error_size);
GLYPH_DIRECT_API void glyph_native_direct_assertions_destroy_v1(glyph_native_direct_assertions* plan);
GLYPH_DIRECT_API int glyph_native_direct_assertions_pin_v1(const glyph_native_direct_assertions* plan,uint8_t sidecar_sha256[32]);
GLYPH_DIRECT_API int glyph_native_direct_checked_observations_into_v1(
    const glyph_native_direct_prepared* prepared,const glyph_native_direct_assertions* plan,
    const uint8_t* packet,size_t packet_size,const uint8_t packet_sha256[32],
    uint8_t* out,size_t capacity,size_t* written,uint8_t result_sha256[32],
    uint64_t stats[7],uint8_t* assertion_bits,size_t bit_capacity,char* error,size_t error_size);
/* Fresh explicit source proof and checked observations. No full artifact
   result object or packet copy. All declared input/output ranges must be
   valid, stable and disjoint from outputs and error. On status 2 discard
   output bytes; scalar metadata committed only on valid result (0/1). */
GLYPH_DIRECT_API int glyph_native_direct_source_checked_into_v1(
    const char* source,size_t source_size,const char* sidecar,size_t sidecar_size,
    const char* function_name,size_t function_size,unsigned flags,
    const uint8_t* packet,size_t packet_size,const uint8_t packet_sha256[32],
    uint8_t* out,size_t capacity,size_t* written,uint8_t result_sha256[32],
    uint64_t stats[7],uint8_t* assertion_bits,size_t bit_capacity,
    size_t* assertion_count,char* error,size_t error_size);
/* Cumulative structural-only memo statistics: entries, hits, extensions.
   Exactly three uint64_t values. No result/state cache. */
GLYPH_DIRECT_API int glyph_native_direct_prepared_memo_stats_v1(
    const glyph_native_direct_prepared* prepared, uint64_t* stats, size_t count);
/* Prepared short-span structural memo: entries (<=256), hits, retains.
   Work accounting and deterministic admission remain invocation-local. */
GLYPH_DIRECT_API int glyph_native_direct_prepared_short_memo_stats_v1(
    const glyph_native_direct_prepared* prepared,uint64_t* stats,size_t count);
GLYPH_DIRECT_API void glyph_native_direct_prepared_destroy_v1(glyph_native_direct_prepared* prepared);
#ifdef __cplusplus
}
#endif
#endif
