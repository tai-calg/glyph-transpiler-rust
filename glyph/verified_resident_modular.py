"""Data-only resident plan for a complete modular word and one pulse.
Uses canonical source proof, not a guessed arithmetic expression. The
runtime implements exact power-of-two congruence for all held inputs.
"""
import struct
from .verified_region import Unsupported
from .verified_bit_trace_wide import prove_wide
from .verified_bit_trace_wide_variable import prove_variable
from .verified_resident_trace import digest,MAX_TICKS
MAGIC=b'GLYMOD01'

def plan(p,pulse,fields):
    variable=False
    try:
        pr,word,pb,keys,proof,cases=prove_wide(p,pulse,fields,allow_sat=False)
        operand=()
    except Unsupported:
        pr,calc,word,pb,keys,operand,proof,cases=prove_variable(p,pulse,fields,reuse_proved=True)
        variable=True
    sw,iw=p.cert['state_width'],p.cert['input_width']
    if sorted((*word,pb))!=list(range(sw)):raise Unsupported('resident modular complete word+pulse only')
    if not 1<=len(word)<=63 or len(keys)>8 or len(cases)!=1<<len(keys):raise Unsupported('resident modular dimensions')
    if variable and len(operand)!=len(word):raise Unsupported('resident modular operand width')
    mask=lambda xs:sum(1<<j for j in xs)
    wm=(1<<len(word))-1;pm=mask(pr['source_state_positions'])
    header=[sw,iw,pb,pm,mask(word),mask(keys),mask(operand),int(variable),len(cases),0]
    words=[]
    for c in cases:
        if c['operation'] not in ('add','set'):raise Unsupported('resident modular operation')
        words += [int(c['operation']=='set'),{'never':0,'always':1,'equal':2}[c['predicate']],c['equality_bits'],c['target'],c['argument']&wm,(c['coefficient']+1 if variable else 1)]
    data=struct.pack('<8s10Q',MAGIC,*header)+struct.pack('<'+'Q'*len(words),*words)
    cert=dict(mode='resident-modular-trace-v1',projection=pr,pulse=pulse,source_width=sw,source_input_width=iw,
              source_sample_bits=next(w for w in (8,16,32,64) if iw<=w),word_positions=list(word),key_positions=list(keys),operand_positions=list(operand),variable=variable,word_proof=proof,input_cases=cases,
              data_bytes=len(data),data_sha256=digest(data),max_ticks=MAX_TICKS,
              scope='canonical exact modular word and low-prefix old-word pulse; held input exact power-of-two congruence, raw/periodic exact full-state and all chronological events; native verifier checks structure, not machine-code proof')
    return data,cert
