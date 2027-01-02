"""Research-only source-certified residual pattern analysis, no RTL emission."""
from pathlib import Path
from collections import defaultdict
import json,sys
root=Path.cwd()
sys.path.insert(0,str(root/'glyph-verified-optimizer'))
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import verify_reset

def detect(c):
    sw=c['base_certificate']['state_width'];n=c['base_certificate']['input_width'];w=c['datapath_witness']
    universe=int(w['qualified_control_rows'],16)
    def single(poly):
        if len(poly)!=1 or poly[0]<=0 or poly[0]&(poly[0]-1):return None
        return poly[0].bit_length()-1
    candidates=defaultdict(list);others=[]
    for o in w['outputs']:
        j=o['source_bit'];groups={int(k,16):single(p) for k,p in o['groups']}
        if len(groups)==2 and j in groups.values():
            other=[(k,v) for k,v in groups.items() if v!=j]
            if len(other)==1 and other[0][1] is not None and sw<=other[0][1]<sw+n:
                sel,p=other[0];candidates[sel].append((p-sw,j));continue
        others.append(o)
    if len(candidates)<2:return None
    # All words have the same unique payload bit vector, separate enables
    # and complete matched bit lanes. Derive layout, don't assume names.
    writes=[]
    for sel,lanes in sorted(candidates.items()):
        lanes=sorted(lanes)
        if len({p for p,_ in lanes})!=len(lanes):return None
        writes.append((sel,lanes))
    payload=[p for p,_ in writes[0][1]]
    if len(payload)<2 or any([p for p,_ in lanes]!=payload for _,lanes in writes):return None
    if any(s&t for i,(s,_) in enumerate(writes) for t,_ in writes[:i]):return None
    words=[{j:lane for lane,(_,j) in enumerate(lanes)} for _,lanes in writes]
    read_groups=defaultdict(list)
    for o in others:
        j=o['source_bit'];mapping=[]
        for sel,poly in o['groups']:
            v=single(poly)
            if v==j: mapping.append((int(sel,16),-1,-1));continue
            match=[(i,word[v]) for i,word in enumerate(words) if v in word]
            if len(match)!=1:break
            i,lane=match[0];mapping.append((int(sel,16),i,lane))
        else:
            if len(mapping)!=len(words)+1 or {i for _,i,_ in mapping}!=set(range(len(words)))|{-1}:continue
            lanes={lane for _,i,lane in mapping if i>=0}
            if len(lanes)!=1:continue
            lane=next(iter(lanes));pattern=tuple(sorted((sel,i) for sel,i,_ in mapping))
            read_groups[pattern].append((lane,j))
    valid=[(p,sorted(v)) for p,v in read_groups.items() if sorted(lane for lane,_ in v)==list(range(len(payload)))]
    if len(valid)!=1:return None
    pattern,outputs=valid[0]
    if any(s&t for i,(s,_) in enumerate(pattern) for t,_ in pattern[:i]):return None
    if sum(s for s,_ in pattern)!=universe:return None
    return {'depth':len(words),'width':len(payload),'payload_input_bits':payload,
            'words':[{'write_enable_qualified_mask':hex(sel),'state_bits':[j for _,j in lanes]} for sel,lanes in writes],
            'read_select':[(hex(sel),i) for sel,i in pattern],'read_output_bits':[j for _,j in outputs],
            'scope':'symbolic source-certified old-state read/write pattern only; no RAM emission, no output projection or FPGA proof'}
d=root/'glyph-fifo-ice40-auto';c=json.loads((d/'certificate.json').read_text())
m=parse_compilation_model((root/'glyph-verified-optimizer/examples/verified_fifo.glyph').read_text())
verify_reset(m,c,(d/'impl.sv').read_text(),(d/'ref.sv').read_text())
out=detect(c);print(json.dumps(out,indent=2));assert out and out['depth']==4 and out['width']==8
# Changing read lane or overlapping word enable must not be accepted.
import copy
bad=copy.deepcopy(c)
for o in bad['datapath_witness']['outputs']:
 if o['source_bit']==out['read_output_bits'][0]:
  for g in o['groups']:
   if g[1]!=[1<<o['source_bit']]:g[1]=[1<<0];break
  break
assert detect(bad) is None
