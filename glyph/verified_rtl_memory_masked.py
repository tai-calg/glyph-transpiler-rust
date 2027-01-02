"""Source-qualified lane-masked writes with shared address and old-word read.

Read dependency signatures determine canonical word ordering across lanes.
A write may enable any subset of lanes, but every active lane must target
one common logical address. Distinct simultaneous write addresses reject.
"""
from collections import defaultdict
from .verified_rtl_memory import validated_rows,_fail,_keys
from .verified_rtl_compact import concat_slice,decoder_expr


def detect_masked(witness,sw,iw,others,ip,total):
    cb,universe,data_bits,input_bits,rows=validated_rows(witness,sw,iw,others,ip,total)
    store={};reads={}
    for j,g in rows.items():
        h=[m for m,v in g if v==j];w=[(m,v-sw) for m,v in g if v is not None and v>=sw and v-sw in input_bits]
        if len(g)==2 and len(h)==1 and len(w)==1:store[j]=w[0]
        else:reads[j]=g
    lanes=[];covered=set()
    for j,g in reads.items():
        hold=[m for m,v in g if v==j];select=[(m,v) for m,v in g if v in store]
        if len(hold)!=1 or len(select)!=len(g)-1 or not 2<=len(select)<=64:_fail('masked old-data read lane')
        select.sort();wl=tuple(q for _,q in select);rm=tuple(m for m,_ in select)
        if len(set(wl))!=len(wl) or set(wl)&covered:_fail('masked overlapping lane or multi-read unsupported')
        covered.update(wl);writes=tuple(store[q][0] for q in wl);payload={store[q][1] for q in wl}
        if len(payload)!=1:_fail('masked lane payload mismatch')
        lanes.append((hold[0],rm,next(iter(payload)),wl,writes,j))
    if covered!=set(store) or not 2<=len(lanes)<=128:_fail('masked complete storage lanes required')
    if len({(l[0],l[1]) for l in lanes})!=1:_fail('masked read selectors disagree')
    lanes.sort(key=lambda l:(l[2],l[3]));hold,read_masks=lanes[0][:2];depth=len(read_masks);width=len(lanes)
    # Shared write address exists iff union of lane writes for distinct
    # word positions are disjoint over all qualified controller rows.
    write_masks=[]
    for i in range(depth):
        m=0
        for l in lanes:m|=l[4][i]
        if any(m&old for old in write_masks):_fail('masked simultaneous writes target different words')
        write_masks.append(m)
    lane_masks=[]
    for l in lanes:
        v=0
        for m in l[4]:v|=m
        lane_masks.append(v)
    if len(set(lane_masks))==1:_fail('no partial write mask; ordinary memory-array preferred')
    return {'mode':'qualified_lane_masked_read_first_v1','control_bits':cb,'qualified_control_rows':hex(universe),
            'depth':depth,'width':width,'payload_input_bits':[l[2] for l in lanes],
            'words':[{'state_bits':[l[3][i] for l in lanes],'write_enable_qualified_mask':hex(write_masks[i])} for i in range(depth)],
            'lane_enable_qualified_masks':[hex(x) for x in lane_masks],
            'lane_per_word_masks':[[hex(m) for m in l[4]] for l in lanes],
            'reads':[{'word_index':i,'read_enable_qualified_mask':hex(m)} for i,m in enumerate(read_masks)],
            'read_hold_qualified_mask':hex(hold),'read_output_bits':[l[5] for l in lanes],
            'read_during_write':'old-word; independent lane mask; common write address; registered read',
            'observation':'all original state bits retained'}


def lower_masked(cert,dom,k,others,witness):
    sw,iw=cert['state_width'],cert['input_width'];ip=tuple(cert['input_leaves'].index((dom.input_field,f)) for f in dom.input_fields)
    p=detect_masked(witness,sw,iw,others,ip,k+len(ip));cb=p['control_bits'];d,w=p['depth'],p['width'];u=set(_keys(int(p['qualified_control_rows'],16)));aw=max(1,(d-1).bit_length());selectors={}
    decl=f'logic [{w-1}:0] mem_words [0:{d-1}];\nlogic [{w-1}:0] mem_read;\nwire [{cb-1}:0] mem_control={{{concat_slice("inputs",ip)},compact_root}};\nwire [{w-1}:0] mem_payload={concat_slice("inputs",p["payload_input_bits"])};\n'
    def expr(on,off):e,_=decoder_expr(on,off,cb);return e.replace('v[','mem_control[')
    def bus(name,masks):
        masks=[set(_keys(int(x,16))) for x in masks];active=set().union(*masks);e=expr(active,u-active);address=[]
        for bit in range(aw):
            on=set().union(*(m for i,m in enumerate(masks) if i>>bit&1));address.append(expr(on,active-on))
        selectors[name]={'enable':e,'address_lsb_first':address};return f'wire {name}_enable={e};\nwire [{aw-1}:0] {name}_address={{'+','.join(reversed(address))+'};\n'
    decl+=bus('mem_write',[z['write_enable_qualified_mask'] for z in p['words']])+bus('mem_read_port',[z['read_enable_qualified_mask'] for z in p['reads']])
    mask=[]
    active=set().union(*(set(_keys(int(z['write_enable_qualified_mask'],16))) for z in p['words']))
    for i,x in enumerate(p['lane_enable_qualified_masks']):
        on=set(_keys(int(x,16)));e=expr(on,active-on);mask.append(e)
    decl+=f'wire [{w-1}:0] mem_lane_enable={{'+','.join(reversed(mask))+'};\n';selectors['lanes']=mask
    mapping={}
    for i,z in enumerate(p['words']):
        for j,b in enumerate(z['state_bits']):mapping[b]=f'mem_words[{i}][{j}]'
    for j,b in enumerate(p['read_output_bits']):mapping[b]=f'mem_read[{j}]'
    assign=''.join(f'assign state[{j}]={mapping[j]};\n' for j in others)
    seq='\n'.join(f'  if(mem_write_enable && mem_lane_enable[{j}]) mem_words[mem_write_address][{j}]<=mem_payload[{j}];' for j in range(w))+'\n  if(mem_read_port_enable) mem_read<=mem_words[mem_read_port_address];'
    return decl,assign,seq,{**p,'address_width':aw,'selectors':selectors}
