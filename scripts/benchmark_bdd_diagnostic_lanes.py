import json,statistics,time
from pathlib import Path
from unittest.mock import patch
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare
from glyph.verified_rtl_source_bdd import diagnostic_lanes
from glyph.verified_region import Unsupported

def scalar(man,roots,assignments,expected,used):
    for z,v in zip(assignments,expected):
        if sum(man.evaluate(n,z)<<j for j,n in enumerate(roots))!=v:
            raise Unsupported('source BDD concrete diagnostic mismatch')
root=Path(__file__).resolve().parents[1]
out={}
for name in ('verified_wide_variable_pulse32.glyph','verified_gated_crc32_byte.glyph','verified_debounce_queue_composite.glyph'):
    src=root/'examples'/name;m=parse_compilation_model(src.read_text(),str(src));rows={'scalar':[],'lanes':[]};base=None
    for i in range(11):
        for tag,fn in (('scalar',scalar),('lanes',diagnostic_lanes)) if i%2==0 else (('lanes',diagnostic_lanes),('scalar',scalar)):
            with patch('glyph.verified_rtl_source_bdd.diagnostic_lanes',fn):
                t=time.perf_counter_ns();p=prepare(m,'step');ms=(time.perf_counter_ns()-t)/1e6
                v=(p.cert,p.partition_certificate(),p.semantic_vectors)
                if base is None:base=v
                assert v==base
                rows[tag].append(ms)
    out[name]=dict(exact_certificates=True,samples_ms=rows,median_ms={k:statistics.median(v) for k,v in rows.items()})
print(json.dumps(out,indent=2))
