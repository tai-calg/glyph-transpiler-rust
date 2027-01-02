"""Alternating measurement on fresh source proof per lowering."""
import json,statistics,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare
from glyph.verified_resident_trace import plan as finite
from glyph.verified_resident_affine import plan as affine
from glyph.verified_resident_modular import plan as modular
from glyph.verified_resident_dispatch import plan_bdd
from glyph.verified_region import Unsupported

def old(p,pulse,fields):
    for f in (finite,affine,modular):
        try:return f(p,pulse,fields)
        except Unsupported:pass
    raise Unsupported('none')

root=Path(__file__).resolve().parents[1]
out={}
for name,pulse,fields in [('verified_wide_variable_pulse32.glyph','pulse',['word.p0.q0']),
                          ('verified_debounce_queue_composite.glyph','deb.pulse',['deb.stable'])]:
    src=root/'examples'/name;rows={k:[] for k in ('old','new')};base=None
    for i in range(10):
        for lab,fun in ([('old',old),('new',plan_bdd)] if i%2==0 else [('new',plan_bdd),('old',old)]):
            t=time.perf_counter_ns();p=prepare(parse_compilation_model(src.read_text(),str(src)),'step');m=time.perf_counter_ns();value=fun(p,pulse,fields);et=time.perf_counter_ns()
            if base is None:base=value
            assert value==base
            rows[lab].append(dict(source_ms=(m-t)/1e6,lower_ms=(et-m)/1e6,total_ms=(et-t)/1e6))
    out[name]=dict(exact=True,mode=base[1]['mode'],samples=rows,medians={k:{f:statistics.median(r[f] for r in v) for f in v[0]} for k,v in rows.items()})
print(json.dumps(out,indent=2))
