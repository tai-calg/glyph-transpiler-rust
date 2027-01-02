"""Infer a single synchronous old-word-read memory from exact residuals.

Conservative initial target: all noncontroller state consists of one
single-write/single-read bank and its registered output. Every transition
in the qualified domain must be either retention or a whole-word write,
and the registered read must select the *old* word or retain its value.
No names, FIFO protocol, pointer semantics, power-up initialization,
output projection, or physical memory inference are assumed.
"""
from collections import defaultdict
from dataclasses import dataclass
import re
from .verified_region import Unsupported
from .verified_rtl_compact import concat_slice,decoder_expr


def _fail(reason):
    raise Unsupported('memory array: '+reason)


def _integer(value,lo,hi,what):
    if type(value) is not int or not lo<=value<=hi:_fail(what)
    return value


def _mask(text,bits):
    if type(text) is not str or not re.fullmatch(r'0x[0-9a-f]+',text):_fail('invalid qualified-row mask')
    if len(text)>2+(bits+3)//4:_fail('qualified-row mask budget')
    m=int(text,16)
    if m<=0 or m.bit_length()>bits or text!=hex(m):_fail('invalid qualified-row mask')
    return m


def _keys(mask):
    while mask:
        low=mask&-mask;yield low.bit_length()-1;mask^=low


def _single(poly):
    if len(poly)!=1:return None
    m=poly[0]
    return m.bit_length()-1 if m>0 and m&(m-1)==0 else None


@dataclass(frozen=True)
class MemoryPlan:
    control_bits:int
    universe:int
    payload:tuple[int,...]
    words:tuple[tuple[int,...],...]
    writes:tuple[int,...]
    read_output:tuple[int,...]
    reads:tuple[int,...]
    read_hold:int

    @property
    def depth(self):return len(self.words)
    @property
    def width(self):return len(self.payload)

    def certificate(self):
        return {'mode':'qualified_single_bank_read_first_v1','control_bits':self.control_bits,
                'qualified_control_rows':hex(self.universe),'payload_input_bits':list(self.payload),
                'depth':self.depth,'width':self.width,
                'words':[{'state_bits':list(w),'write_enable_qualified_mask':hex(s)} for w,s in zip(self.words,self.writes)],
                'reads':[{'word_index':i,'read_enable_qualified_mask':hex(s)} for i,s in enumerate(self.reads)],
                'read_hold_qualified_mask':hex(self.read_hold),'read_output_bits':list(self.read_output),
                'read_during_write':'old-word; synchronous registered read; hold when disabled',
                'observation':'all original state bits retained'}


def validated_rows(witness,sw,iw,others,request_positions,expected_control_bits):
    """Validate complete, disjoint, canonical source residual rows."""
    if type(witness) is not dict or witness.get('mode') not in ('reachable_residual_mux_v1','reachable_residual_partition_v1'):_fail('residual witness format')
    sw=_integer(sw,1,4096,'state width');iw=_integer(iw,1,4096,'input width')
    cb=_integer(witness.get('control_bits'),1,10,'control width')
    if cb!=expected_control_bits:_fail('control width mismatch')
    cap=1<<cb;universe=_mask(witness.get('qualified_control_rows'),cap)
    others=tuple(others);request_positions=tuple(request_positions)
    if (not others or len(set(others))!=len(others) or any(type(j) is not int or j<0 or j>=sw for j in others)
        or len(set(request_positions))!=len(request_positions)
        or any(type(j) is not int or j<0 or j>=iw for j in request_positions)):
        _fail('invalid datapath bit layout')
    data_bits=set(others);input_bits=set(range(iw))-set(request_positions)
    allowed=sum(1<<j for j in data_bits)+sum(1<<(sw+j) for j in input_bits)
    outputs=witness.get('outputs')
    if type(outputs) is not list or len(outputs)!=len(others):_fail('incomplete output partition')
    rows={}
    for o in outputs:
        if type(o) is not dict:_fail('output partition format')
        j=o.get('source_bit')
        if type(j) is not int or j not in data_bits or j in rows:_fail('duplicate or non-data source bit')
        groups=o.get('groups')
        if type(groups) is not list or not groups or len(groups)>cap:_fail('residual groups format')
        seen=0;polys=set();decoded=[]
        for entry in groups:
            if type(entry) not in (list,tuple) or len(entry)!=2:_fail('residual group format')
            raw,p=entry;m=_mask(raw,cap)
            if m&~universe or m&seen:_fail('overlapping/out-of-domain residual masks')
            if (type(p) not in (list,tuple) or any(type(x) is not int or x<0 or x&~allowed for x in p)
                or tuple(p)!=tuple(sorted(set(p))) or tuple(p) in polys):_fail('noncanonical residual polynomial')
            seen|=m;polys.add(tuple(p));decoded.append((m,_single(p)))
        if seen!=universe:_fail('incomplete residual coverage')
        rows[j]=tuple(decoded)
    if set(rows)!=data_bits:_fail('missing source data bit')

    return cb,universe,data_bits,input_bits,rows


def detect_memory(witness,sw,iw,others,request_positions,expected_control_bits):
    """Reconstruct the legacy single bank; caller source-binds the witness."""
    cb,universe,data_bits,input_bits,rows=validated_rows(witness,sw,iw,others,request_positions,expected_control_bits)

    candidates=defaultdict(list);remaining=[]
    for j,groups in rows.items():
        holds=[m for m,v in groups if v==j]
        writes=[(m,v) for m,v in groups if v is not None and v>=sw and v-sw in input_bits]
        if len(groups)==2 and len(holds)==1 and len(writes)==1:
            sel,p=writes[0];candidates[sel].append((p-sw,j))
        else:remaining.append(j)
    if not 2<=len(candidates)<=64:_fail('not one bounded multiword bank')
    lanes=tuple((m,tuple(sorted(v))) for m,v in sorted(candidates.items()))
    payload=tuple(p for p,_ in lanes[0][1])
    if not 2<=len(payload)<=128 or len(set(payload))!=len(payload):_fail('payload width/alias')
    for i,(m,v) in enumerate(lanes):
        if tuple(p for p,_ in v)!=payload:_fail('inconsistent word payload lanes')
        if any(m&prev for prev,_ in lanes[:i]):_fail('simultaneous writes to different words')
    words=tuple(tuple(j for _,j in v) for _,v in lanes)
    index={j:(i,lane) for i,w in enumerate(words) for lane,j in enumerate(w)}
    if len(index)!=len(words)*len(payload):_fail('aliased memory state')
    by_pattern=defaultdict(list)
    for j in remaining:
        groups=rows[j];hold=[];sels={};bitlane=None
        for m,v in groups:
            if v==j:hold.append(m);continue
            if v not in index:break
            wi,lane=index[v]
            if wi in sels or (bitlane is not None and lane!=bitlane):break
            sels[wi]=m;bitlane=lane
        else:
            if len(hold)==1 and set(sels)==set(range(len(words))) and bitlane is not None:
                pattern=(hold[0],tuple(sels[i] for i in range(len(words))))
                by_pattern[pattern].append((bitlane,j))
    valid=[(pat,tuple(j for _,j in sorted(v))) for pat,v in by_pattern.items()
           if tuple(lane for lane,_ in sorted(v))==tuple(range(len(payload)))]
    if len(valid)!=1:_fail('not a complete registered old-word read')
    (hold,reads),read_output=valid[0]
    if len(remaining)!=len(read_output) or set(read_output)!=set(remaining):_fail('unrecognized remaining datapath state')
    if set(index)|set(read_output)!=data_bits or set(index)&set(read_output):_fail('incomplete bank state')
    mask=hold
    for m in reads:
        if mask&m:_fail('overlapping read selectors')
        mask|=m
    if mask!=universe:_fail('read coverage')
    return MemoryPlan(cb,universe,payload,words,tuple(m for m,_ in lanes),read_output,reads,hold)


def lower_memory(cert,dom,k,others,witness):
    """Actual synthesizable synchronous array; all source state observable."""
    sw,iw=cert['state_width'],cert['input_width']
    ip=tuple(cert['input_leaves'].index((dom.input_field,f)) for f in dom.input_fields)
    plan=detect_memory(witness,sw,iw,others,ip,k+len(ip))
    cb=plan.control_bits;universe=set(_keys(plan.universe));aw=max(1,(plan.depth-1).bit_length())
    selectors={}
    def bus(prefix,masks):
        active=set().union(*(set(_keys(m)) for m in masks))
        enable,_=decoder_expr(active,universe-active,cb)
        e=[enable.replace('v[','mem_control[')]
        for bit in range(aw):
            on=set().union(*(set(_keys(m)) for j,m in enumerate(masks) if j>>bit&1))
            off=active-on
            expr,_=decoder_expr(on,off,cb);e.append(expr.replace('v[','mem_control['))
        selectors[prefix]={'enable':enable,'address_lsb_first':e[1:],
                           'active_rows':hex(sum(masks))}
        return (f'wire {prefix}_enable={e[0]};\n'
                f'wire [{aw-1}:0] {prefix}_address={{'+','.join(reversed(e[1:]))+'};\n')
    declarations=(f'logic [{plan.width-1}:0] mem_words [0:{plan.depth-1}];\n'
                  f'logic [{plan.width-1}:0] mem_read;\n'
                  f'wire [{cb-1}:0] mem_control={{{concat_slice("inputs",ip)},compact_root}};\n'
                  f'wire [{plan.width-1}:0] mem_payload={concat_slice("inputs",plan.payload)};\n')
    declarations+=bus('mem_write',plan.writes)+bus('mem_read_port',plan.reads)
    assignment={}
    for wi,word in enumerate(plan.words):
        for lane,j in enumerate(word):assignment[j]=f'mem_words[{wi}][{lane}]'
    for lane,j in enumerate(plan.read_output):assignment[j]=f'mem_read[{lane}]'
    assigns=''.join(f'assign state[{j}]={assignment[j]};\n' for j in others)
    sequential=('  if(mem_write_enable) mem_words[mem_write_address]<=mem_payload;\n'
                '  if(mem_read_port_enable) mem_read<=mem_words[mem_read_port_address];')
    return declarations,assigns,sequential,{**plan.certificate(),'address_width':aw,'selectors':selectors}
