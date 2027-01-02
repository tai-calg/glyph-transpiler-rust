"""Parse, semantic validation, and direct proof timing; alternate checkouts."""
import time,json,statistics,sys
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_typed_composition import plan
name='verified_mixed_crc_timer_debounce.glyph';src=Path('examples')/name;raw=src.read_text()
pulse='control.deb.pulse';fields=['crc.b15','control.timer.b31','control.deb.stable']
rows=[]
for _ in range(5):
    t=time.perf_counter_ns();m=parse_compilation_model(raw,str(src));u=time.perf_counter_ns()
    d,c=plan(m,'step',pulse,fields);v=time.perf_counter_ns()
    rows.append(dict(parse_ms=(u-t)/1e6,proof_ms=(v-u)/1e6,total_ms=(v-t)/1e6,plan_sha=c['data_sha256']))
print(json.dumps(rows))
