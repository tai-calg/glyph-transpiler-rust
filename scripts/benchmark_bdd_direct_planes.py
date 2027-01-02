import json,statistics,time
from pathlib import Path
from unittest.mock import patch
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare
from glyph.verified_rtl_source_bdd import compare_packed_diagnostics,bdd_planes
from glyph.verified_boolean_diagnostics import ConcreteLanes

def transpose(model,function,sw,iw,man,roots,assignments,used):
    scalar=ConcreteLanes(model,assignments).results(function,sw,iw)
    wanted=[0]*sw
    for i,z in enumerate(scalar):
        lane=1<<i
        while z:
            bit=z&-z;wanted[bit.bit_length()-1]|=lane;z^=bit
    assert bdd_planes(man,roots,assignments,used)==tuple(wanted)
    return tuple(wanted)
root=Path(__file__).resolve().parents[1];out={}
for name in ('verified_wide_variable_pulse32.glyph','verified_gated_crc32_byte.glyph','verified_debounce_queue_composite.glyph'):
    src=root/'examples'/name;m=parse_compilation_model(src.read_text(),str(src));rows={'transpose':[],'direct':[]};base=None
    for i in range(11):
        for tag,fn in (('transpose',transpose),('direct',compare_packed_diagnostics)) if i%2==0 else (('direct',compare_packed_diagnostics),('transpose',transpose)):
            with patch('glyph.verified_rtl_source_bdd.compare_packed_diagnostics',fn):
                t=time.perf_counter_ns();p=prepare(m,'step');ms=(time.perf_counter_ns()-t)/1e6
                v=(p.cert,p.partition_certificate(),p.semantic_vectors)
                if base is None:base=v
                assert v==base
                rows[tag].append(ms)
    out[name]=dict(exact_certificates=True,samples_ms=rows,median_ms={k:statistics.median(v) for k,v in rows.items()})
print(json.dumps(out,indent=2))
