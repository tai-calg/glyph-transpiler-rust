#ifndef GLYPH_RESIDENT_TRACE_H
#define GLYPH_RESIDENT_TRACE_H
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#ifdef __cplusplus
extern "C" {
#endif
#define GLYPH_RESIDENT_MAX_TICKS 100000000u
#define GLYPH_RESIDENT_MAX_GROUPS 64u
#define GLYPH_GF_LUT_WORDS (24u*54u*16u)
#define GLYPH_GF_BLOCK_WORDS (8u*8u*16u)
#define GLYPH_GF_JOINT_WORDS (8u*256u)
#define GLYPH_RESIDENT_ABI 24u
/* Plan blob must remain immutable, readable and alive until all calls end.
 * The source proof checker must establish plan provenance independently.
 * Native init checks structural limits and exact internal recurrences,
 * not equality to a source file. Context may be shared read-only.
 */
typedef struct {uint64_t sm,im,wm,operand;const uint8_t *data;uint32_t rows,levels;uint16_t mask,lut_offset,block_offset,joint_offset;uint8_t lut_chunks,block_ready,joint_ready,sb,ib,ss,is,sc,ic,modular,os,oc;} glyph_resident_group;
typedef struct {uint64_t mask;int8_t shift;uint8_t side;} glyph_aff_shift;
typedef struct {const uint8_t *table;uint16_t entries,first,count;} glyph_aff_chunk;
typedef struct {uint64_t sm,im,projection,constant,affmask,psm,psv,pim,piv;uint8_t sw,iw,pulse,sample_bytes,projection_shift,projection_contiguous,lin_bits,lin_count;uint16_t shift_count,index_count;uint8_t chunk_count,fast_crc,fast_state,shift_left[8],shift_right[8],native_shape,feedback_bit;uint64_t tap_mask;glyph_aff_shift shift[256],index[128];glyph_aff_chunk chunks[16];uint8_t lin_pos[16];const uint8_t *linear;uint32_t crc32_table[256],crc32_slice[8][256],crc32_c8;uint8_t crc_slice;} glyph_aff_ctx;
typedef struct {uint64_t arg,target,mask;uint8_t op,mode,bits,coefficient;} glyph_mod_case;
typedef struct {uint64_t sm,im,projection,word_mask,wm,key_mask,operand_mask;uint8_t sw,iw,pulse,sample_bytes,variable,word_shift,key_shift,operand_shift,word_contig,key_contig,operand_contig,proj_shift,proj_contig;uint16_t count;glyph_mod_case cases[256];} glyph_mod_ctx;
typedef struct {uint64_t sm,im,projection;uint32_t magic,ng,pulse_group;uint8_t kind;uint8_t pulse,pulse_local,sample_bytes,projection_shift,projection_contiguous,all_contiguous;glyph_resident_group group[GLYPH_RESIDENT_MAX_GROUPS];glyph_aff_ctx affine;glyph_mod_ctx modular;uint16_t gf_lut[GLYPH_GF_LUT_WORDS],gf_block[GLYPH_GF_BLOCK_WORDS],gf_joint[GLYPH_GF_JOINT_WORDS];} glyph_resident_ctx;
typedef struct {uint32_t ticks;uint64_t input;} glyph_resident_run;
typedef struct {uint32_t tick;uint64_t state;} glyph_resident_event;
/* Portable packed wire layout: little-endian uint32 ticks followed
 * immediately by uint64 input, never read native padding. */
static inline uint32_t glyph_wire_ticks(const uint8_t*p){
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__==__ORDER_LITTLE_ENDIAN__
 uint32_t v;memcpy(&v,p,4);return v;
#else
 return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24;
#endif
}
static inline uint64_t glyph_wire_input(const uint8_t*p){
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__==__ORDER_LITTLE_ENDIAN__
 uint64_t v;memcpy(&v,p+4,8);return v;
#else
 uint64_t v=0;for(unsigned j=0;j<8;j++)v|=(uint64_t)p[4+j]<<(8*j);return v;
#endif
}
unsigned glyph_resident_abi(void);
size_t glyph_resident_context_size(void);
int glyph_resident_init(glyph_resident_ctx *ctx,const void *blob,size_t bytes);
/* samples/pattern are native unsigned elements of width ctx->sample_bytes.
 * Input, ctx, plan, scratch, outputs disjoint. Errors leave final/written
 * unchanged; scratch can be partial and must be discarded. */
int glyph_resident_samples(const glyph_resident_ctx*,uint64_t,const void*,size_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_resident_samples_sequential(const glyph_resident_ctx*,uint64_t,const void*,size_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_resident_sample_strategy(const glyph_resident_ctx*,uint64_t,const void*,size_t);
int glyph_resident_samples_block(const glyph_resident_ctx*,uint64_t,const void*,size_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_resident_runs(const glyph_resident_ctx*,uint64_t,const glyph_resident_run*,size_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_resident_packed_runs(const glyph_resident_ctx*,uint64_t,const void*,size_t,uint32_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
/* Experimental equivalent group-local scan. Global affine/modular
 * contexts use their original run implementation. */
/* Cost hint only: 0 sequential, 1 shard-local, -1 invalid shape.
 * units=count for native, bytes for portable packed. Full input validation
 * remains mandatory during the selected execution. */
int glyph_resident_run_strategy(const glyph_resident_ctx*,uint64_t,const void*,size_t,unsigned);
int glyph_resident_runs_sequential(const glyph_resident_ctx*,uint64_t,const glyph_resident_run*,size_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_resident_packed_runs_sequential(const glyph_resident_ctx*,uint64_t,const void*,size_t,uint32_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_resident_runs_sharded(const glyph_resident_ctx*,uint64_t,const glyph_resident_run*,size_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_resident_packed_runs_sharded(const glyph_resident_ctx*,uint64_t,const void*,size_t,uint32_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_resident_periodic(const glyph_resident_ctx*,uint64_t,const void*,size_t,uint32_t,uint32_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
/* Internal modular word backend, exact full-state and event protocol. */
int glyph_mod_init(glyph_mod_ctx*,const void*,size_t);
int glyph_mod_samples(const glyph_mod_ctx*,uint64_t,const void*,size_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_mod_runs(const glyph_mod_ctx*,uint64_t,const glyph_resident_run*,size_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_mod_packed_runs(const glyph_mod_ctx*,uint64_t,const uint8_t*,size_t,uint32_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_mod_periodic(const glyph_mod_ctx*,uint64_t,const void*,size_t,uint32_t,uint32_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
/* Internal source-affine backend, dispatched through common resident ABI. */
int glyph_affine_init(glyph_aff_ctx*,const void*,size_t);
int glyph_affine_samples(const glyph_aff_ctx*,uint64_t,const void*,size_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_affine_runs(const glyph_aff_ctx*,uint64_t,const glyph_resident_run*,size_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_affine_packed_runs(const glyph_aff_ctx*,uint64_t,const uint8_t*,size_t,uint32_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
int glyph_affine_periodic(const glyph_aff_ctx*,uint64_t,const void*,size_t,uint32_t,uint32_t,glyph_resident_event*,size_t,uint64_t*,size_t*);
#ifdef __cplusplus
}
#endif
#endif
