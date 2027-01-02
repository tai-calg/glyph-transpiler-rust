"""Resident wide affine-data / gated-literal-pulse source plan.
All data output roots must be canonically affine, and the pulse must be
one non-inverted literal conjunction with an input guard. Direct step
uses the proved shift/column LUT lowering. Held inputs for which that
conjunction's input condition is false have identically zero pulse;
precomputed A powers and exact affine offsets then skip safely.
"""
import struct
from .verified_region import Unsupported
from .verified_bit_trace_projection import derive
from .verified_bit_trace_step import lower
from .verified_bit_hybrid_compiled import Shard
from .verified_bit_wide_orbit import graph
from .verified_bit_trace_affine import row_mul
from array import array
from sys import byteorder
from .verified_resident_trace import digest
MAGIC=b'GLYRAF01';MAX_WORDS=131072

def plan(p,pulse,fields):
    _,pr=derive(p,pulse,fields);sw,iw=p.cert['state_width'],p.cert['input_width'];names=['.'.join(x) for x in p.cert['state_leaves']];pb=names.index(pulse);mask=(1<<sw)-1;affmask=mask^(1<<pb)
    _,step=lower(p,graph(p,Shard(tuple(range(sw)),tuple(range(iw)),'bdd-orbit')),table_lowering=True)
    return encode(sw,iw,pb,pulse,pr,step)

def encode(sw,iw,pb,pulse,pr,step):
    mask=(1<<sw)-1;affmask=mask^(1<<pb)
    preds=step['literal_predicates'];outputs=step['affine_outputs']
    if step['fallback_outputs'] or len(preds)!=1 or preds[0]['output']!=pb or preds[0]['invert'] or not preds[0]['input_mask'] or sorted(x['output'] for x in outputs)!=[j for j in range(sw) if j!=pb]:raise Unsupported('resident wide requires globally affine data and a gated literal pulse')
    pred=preds[0];col=step['column_table_lowering'];table_mode=col['mode']=='factored-dense-columns-v1'
    def groups(state,inp):return [(side,x['shift']+63,x['mask']) for side,ys in enumerate((state,inp)) for x in ys]
    shifts=groups(col['sparse_state_groups'],col['sparse_input_groups']) if table_mode else groups(step['state_shift_groups'],step['input_shift_groups'])
    chunks=[];words=[v for xs in shifts for v in xs]
    for chunk in col.get('chunks',[]) if table_mode else []:
        ix=groups(chunk['index_state_groups'],chunk['index_input_groups']);cols=[x['output_mask'] for x in chunk['columns']];values=[0]
        for a in cols:values.extend([x^a for x in values])
        words.extend((len(values),len(ix)));words.extend(v for xs in ix for v in xs);words.extend(values);chunks.append(dict(entries=len(values),index_groups=len(ix)))
    rows=[0]*sw
    for x in outputs:rows[x['output']]=sum(1<<j for j in x['source_variables'] if j<sw)
    im=0
    for r in rows:im|=r
    for chunkbits in (8,4):
        starts=[j for j in range(0,sw,chunkbits) if im&(((1<<chunkbits)-1)<<j)];count=27*len(starts)*(1<<chunkbits)
        if count*8<=512*1024:break
    else:raise Unsupported('resident wide matrix table budget')
    linear=[]
    # Work in the transposed representation throughout. Squaring the
    # column map by the same GF(2) composition yields identical A powers.
    cols=tuple(sum(((r>>k)&1)<<i for i,r in enumerate(rows)) for k in range(sw))
    for level in range(27):
        padded=cols+(0,)*((-sw)%chunkbits)
        for j in starts:
            values=[0]
            for v in padded[j:j+chunkbits]:values.extend([x^v for x in values])
            linear.extend(values)
        if level!=26:cols=tuple(row_mul(x,cols) for x in cols)
    words.extend(starts);words.extend(linear)
    if len(words)>MAX_WORDS or len(shifts)>256 or len(chunks)>16:raise Unsupported('resident wide plan budget')
    pm=sum(1<<j for j in pr['source_state_positions']);header=(sw,iw,pb,pm,step['constant_mask'],affmask,pred['state_mask'],pred['state_value'],pred['input_mask'],pred['input_value'],len(shifts),len(chunks),chunkbits,len(starts),len(linear),len(words))
    encoded=array('Q',words)
    if byteorder!='little':encoded.byteswap()
    data=struct.pack('<8s16Q',MAGIC,*header)+encoded.tobytes()
    return data,dict(mode='resident-affine-trace-v1',projection=pr,pulse=pulse,source_width=sw,source_input_width=iw,source_sample_bits=next(x for x in (8,16,32,64) if iw<=x),step_lowering=step,linear_rows=rows,linear_chunk_bits=chunkbits,linear_chunk_starts=starts,linear_table_entries=len(linear),direct_chunks=chunks,data_bytes=len(data),data_sha256=digest(data),max_ticks=100000000,scope='complete canonical source affine data roots plus gated literal pulse; exact source step and source-derived A powers; zero pulse proven by failed literal input guard; other spans exact step/cycle; native runtime verifies structural/linear data identities, source verifier independently reconstructs plan')
