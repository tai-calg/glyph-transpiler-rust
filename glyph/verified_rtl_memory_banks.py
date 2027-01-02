"""Infer independent single-write banks with one or more old-data read ports.

The read dependency sets identify physical storage lanes, not source names or
adjacency. Each lane must expose the same complete set of words on every
read port. Only equivalent control signatures are merged into wider words.
Storage is never aliased, dropped, or duplicated by a presumed port protocol.
"""
from collections import defaultdict
from dataclasses import dataclass
from .verified_rtl_memory import validated_rows,_fail,_keys
from .verified_rtl_compact import concat_slice,decoder_expr

@dataclass(frozen=True)
class Bank:
    payload:tuple
    words:tuple
    writes:tuple
    read_outputs:tuple
    reads:tuple
    holds:tuple
    def certificate(self):
        return {'payload_input_bits':list(self.payload),'depth':len(self.words),'width':len(self.payload),
                'words':[{'state_bits':list(w),'write_enable_qualified_mask':hex(s)} for w,s in zip(self.words,self.writes)],
                'read_ports':[{'read_output_bits':list(out),'read_hold_qualified_mask':hex(h),
                               'reads':[{'word_index':i,'read_enable_qualified_mask':hex(m)} for i,m in enumerate(sel)]}
                              for out,sel,h in zip(self.read_outputs,self.reads,self.holds)]}

@dataclass(frozen=True)
class BankPlan:
    control_bits:int
    universe:int
    banks:tuple
    def certificate(self):
        return {'mode':'qualified_multi_bank_read_first_v1','control_bits':self.control_bits,
                'qualified_control_rows':hex(self.universe),'banks':[b.certificate() for b in self.banks],
                'read_during_write':'old-word; synchronous registered reads; hold when disabled',
                'observation':'all original state bits retained'}


def detect_banks(witness,sw,iw,others,request_positions,expected_control_bits):
    cb,universe,data_bits,input_bits,rows=validated_rows(witness,sw,iw,others,request_positions,expected_control_bits)
    storage={};readers={}
    for j,groups in rows.items():
        holds=[m for m,v in groups if v==j]
        writes=[(m,v-sw) for m,v in groups if v is not None and v>=sw and v-sw in input_bits]
        if len(groups)==2 and len(holds)==1 and len(writes)==1:
            storage[j]=writes[0]
        else:readers[j]=groups
    if not storage or not readers:_fail('no complete storage and read state')
    lanes=defaultdict(list)
    for j,groups in readers.items():
        hold=[m for m,v in groups if v==j]
        sels={v:m for m,v in groups if v in storage}
        if len(hold)!=1 or len(sels)!=len(groups)-1 or not 2<=len(sels)<=64:
            _fail('read port does not select complete old storage lane or hold')
        words=tuple(sorted(sels,key=lambda q:(storage[q][0],q)))
        writes=tuple(storage[q][0] for q in words)
        payloads={storage[q][1] for q in words}
        if len(payloads)!=1 or any(m&n for i,m in enumerate(writes) for n in writes[:i]):
            _fail('lane has inconsistent write payload or overlapping word writes')
        lanes[words].append((hold[0],tuple(sels[q] for q in words),j))
    # A physical bit may belong to only one lane. Every physical bit must
    # have a source read relation; unrelated retained state is not inferred.
    all_words=[q for lane in lanes for q in lane]
    if len(all_words)!=len(set(all_words)) or set(all_words)!=set(storage):
        _fail('ambiguous overlapping/incomplete read dependencies')
    groups=defaultdict(list)
    for lane,ports in lanes.items():
        if not 1<=len(ports)<=4:_fail('read port count budget')
        ports=tuple(sorted(ports))
        writes=tuple(storage[q][0] for q in lane)
        pattern=tuple((h,s) for h,s,_ in ports)
        # Identical selector signatures may be represented by one wider
        # array, even with shared payload bits, because state remains distinct.
        groups[(writes,pattern)].append((storage[lane[0]][1],lane,ports))
    if not 1<=len(groups)<=8:_fail('bank count budget')
    banks=[]
    for (writes,pattern),group in sorted(groups.items()):
        group=tuple(sorted(group))
        if not 1<=len(group)<=128:_fail('bank width budget')
        payload=tuple(p for p,_,_ in group)
        words=tuple(tuple(lane[i] for _,lane,_ in group) for i in range(len(writes)))
        outputs=tuple(tuple(ports[i][2] for _,_,ports in group) for i in range(len(pattern)))
        banks.append(Bank(payload,words,writes,outputs,tuple(s for _,s in pattern),tuple(h for h,_ in pattern)))
    bound=[q for b in banks for word in (*b.words,*b.read_outputs) for q in word]
    if len(bound)!=len(set(bound)) or set(bound)!=data_bits:_fail('bank reconstruction is not a state partition')
    return BankPlan(cb,universe,tuple(banks))


def lower_banks(cert,dom,k,others,witness):
    sw,iw=cert['state_width'],cert['input_width']
    ip=tuple(cert['input_leaves'].index((dom.input_field,f)) for f in dom.input_fields)
    plan=detect_banks(witness,sw,iw,others,ip,k+len(ip))
    cb=plan.control_bits;universe=set(_keys(plan.universe));selectors={};assignment={};seq=[]
    decl=f'wire [{cb-1}:0] bank_control={{{concat_slice("inputs",ip)},compact_root}};\n'
    def bus(prefix,masks,aw):
        active=set().union(*(set(_keys(m)) for m in masks))
        enable,_=decoder_expr(active,universe-active,cb)
        address=[]
        for bit in range(aw):
            on=set().union(*(set(_keys(m)) for j,m in enumerate(masks) if j>>bit&1))
            expr,_=decoder_expr(on,active-on,cb);address.append(expr)
        selectors[prefix]={'enable':enable,'address_lsb_first':address,'active_rows':hex(sum(masks))}
        return (f'wire {prefix}_enable={enable.replace("v[","bank_control[")};\n'
                f'wire [{aw-1}:0] {prefix}_address={{'+','.join(e.replace('v[','bank_control[') for e in reversed(address))+'};\n')
    for bi,b in enumerate(plan.banks):
        name=f'bank_{bi}';w=len(b.payload);d=len(b.words);aw=max(1,(d-1).bit_length())
        decl+=f'logic [{w-1}:0] {name}_words [0:{d-1}];\n'
        decl+=f'wire [{w-1}:0] {name}_payload={concat_slice("inputs",b.payload)};\n'
        decl+=bus(name+'_write',b.writes,aw)
        seq.append(f'  if({name}_write_enable) {name}_words[{name}_write_address]<={name}_payload;')
        for i,word in enumerate(b.words):
            for lane,j in enumerate(word):assignment[j]=f'{name}_words[{i}][{lane}]'
        for ri,(out,reads) in enumerate(zip(b.read_outputs,b.reads)):
            port=f'{name}_read_{ri}';decl+=f'logic [{w-1}:0] {port};\n'+bus(port+'_port',reads,aw)
            seq.append(f'  if({port}_port_enable) {port}<={name}_words[{port}_port_address];')
            for lane,j in enumerate(out):assignment[j]=f'{port}[{lane}]'
    assigns=''.join(f'assign state[{j}]={assignment[j]};\n' for j in others)
    return decl,assigns,'\n'.join(seq),{**plan.certificate(),'selectors':selectors}
