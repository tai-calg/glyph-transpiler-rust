"""Direct modular plan construction, independently cross-checked in research.
The production dispatcher is unchanged until full source/runtime validation.
"""
import struct
from .verified_rtl import Lower
from .verified_modular_dag_probe import probe
from .verified_region import Unsupported
from .verified_resident_trace import digest,MAX_TICKS
from .verified_resident_modular import MAGIC

def changed(table,j):
    return any(a!=table[k^(1<<j)] for k,a in enumerate(table))

def shrink(table,ids):
    return [table[sum((k>>i&1)<<j for i,j in enumerate(ids))] for k in range(1<<len(ids))]

def plan(model,function,pulse,fields):
    d=probe(model,function,pulse);l=Lower(model);f=l.functions[function];st,it=(l.ty(q.ty) for q in f.params)
    sw,iw=st.width,it.width;sl,il=st.leaves(),it.leaves();names=['.'.join(x) for x in sl]
    if type(fields) not in (list,tuple) or any(type(v) is not str or v not in names for v in fields) or len(set(fields))!=len(fields):raise ValueError('projected pulse/payload leaves')
    word,operand,keys,pb=(d[k] for k in ('word_positions','operand_positions','key_positions','pulse_position'))
    # Each cofactor was proved to be one of the exact arithmetic operations.
    # Derive semantic support using those functions, not syntax appearances.
    cs=d['input_cases'];ops=[c['vector_operation'] for c in cs]
    opids=[j for j in range(len(keys)) if changed(ops,j)]
    if len(opids)>2:raise Unsupported('direct modular controls exceed established canonical vector domain')
    # Canonical variable profile requires input and old word both essential
    # across vector operations; a genuine add/sub ensures this.
    word_proof=dict(state_offset=word[0],input_offset=operand[0],width=len(word),controls=tuple(keys[j] for j in opids),operations=tuple(shrink(ops,opids)))
    if not any(c['predicate']=='equal' for c in cs):raise Unsupported('direct modular pulse does not connect word')
    pulse_sigs=[(c['predicate'],c['equality_bits'],c['target']) for c in cs]
    pulseids=[j for j in range(len(keys)) if changed(pulse_sigs,j)]
    ids=sorted(set(opids)|set(pulseids))
    if not ids:raise Unsupported('direct modular dummy control not yet supported')
    kk=[keys[j] for j in ids];cs2=shrink(cs,ids)
    support={}
    for j,w in enumerate(word):
        s=set()
        for op in set(ops):
            if op in ('add','sub'):
                s.update(word[:j+1]);s.update(sw+i for i in operand[:j+1])
            elif op=='hold':s.add(w)
            elif op=='input':s.add(sw+operand[j])
        # At bit zero, add and sub are identical XOR; for j>=1
        # all five admitted vector operations have distinct bit functions.
        sigs=['xor' if j==0 and op in ('add','sub') else op for op in ops]
        s.update(sw+keys[k] for k in range(len(keys)) if changed(sigs,k))
        support[w]=s
    s=set()
    for c in cs:
        if c['predicate']=='equal':s.update(word[:c['equality_bits']])
    s.update(sw+keys[k] for k in pulseids);support[pb]=s
    states={names.index(v) for v in fields}|{pb}
    while True:
        deps=set().union(*(support[j] for j in states));closed=states|{j for j in deps if j<sw}
        if closed==states:break
        states=closed
    sp=sorted(states);ip=sorted(j-sw for j in deps if j>=sw) or [0]
    pr=dict(mode='closed-source-observation-projection-v1',requested_fields=list(fields),source_state_width=sw,source_input_width=iw,
            source_state_positions=sp,source_input_positions=ip,state_leaves=[names[j] for j in sp],source_input_leaves=['.'.join(il[j]) for j in ip],
            complete_source_support=sorted(deps),scope='pulse and projected post-state trace only; unselected source state is not returned')
    cases=[]
    for c in cs2:
        op=c['vector_operation'];b=c['equality_bits']
        cases.append(dict(operation='set' if op in ('input','zero') else 'add',argument=0,predicate=c['predicate'],equality_bits=b,target=c['target'],
                          low_mask=(1<<b)-1,divisor_shift=0,period=1,inverse=0,vector_operation=op,coefficient={'hold':0,'add':1,'sub':-1,'input':1,'zero':0}[op]))
    mask=lambda xs:sum(1<<j for j in xs)
    header=[sw,iw,pb,mask(sp),mask(word),mask(kk),mask(operand),1,len(cases),0]
    words=[]
    for c in cases:words.extend([int(c['operation']=='set'),{'never':0,'always':1,'equal':2}[c['predicate']],c['equality_bits'],c['target'],0,c['coefficient']+1])
    data=struct.pack('<8s10Q',MAGIC,*header)+struct.pack('<'+'Q'*len(words),*words)
    cert=dict(mode='resident-modular-trace-v1',projection=pr,pulse=pulse,source_width=sw,source_input_width=iw,
              source_sample_bits=next(w for w in (8,16,32,64) if iw<=w),word_positions=word,key_positions=kk,operand_positions=operand,variable=True,word_proof=word_proof,input_cases=cases,
              data_bytes=len(data),data_sha256=digest(data),max_ticks=MAX_TICKS,
              scope='exact direct typed modular DAG identities, exact operation-derived dependency cone; no machine-code proof')
    return data,cert

def cross_check(model,function,pulse,fields,data,proof):
    """Independent source BDD and exact plan byte verification; do not cache."""
    from .verified_bit_portfolio import prepare
    from .verified_resident_modular import plan as canonical
    b,c=canonical(prepare(model,function),pulse,fields)
    comparable=lambda x:{k:v for k,v in x.items() if k!='scope'}
    if b!=data or comparable(c)!=comparable(proof):raise ValueError('direct modular DAG vs independent canonical BDD plan mismatch')
    return True
