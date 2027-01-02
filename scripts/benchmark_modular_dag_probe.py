import json,statistics,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_modular_dag_probe import probe
from glyph.verified_bit_portfolio import prepare
from glyph.verified_resident_modular import plan
raw=(Path(__file__).resolve().parents[1]/'examples/verified_wide_variable_pulse32.glyph').read_text()
pred='&'.join('s.word.p0.q'+str(i) for i in range(16));part='Part('+','.join('false' for _ in range(16))+')'
reset=raw.replace(f'x.keep >> State(s.word,(x.marker&({pred})))',f'(x.keep&x.sel) >> State(x.arg,(x.marker&({pred})))\n  x.keep >> State(Word({part},{part}),(x.marker&({pred})))')
out={}
for name,src in [('hold16',raw),('reset16',reset),('hold_negative1',raw.replace(pred,'!s.word.p0.q0')),('reset_positive1',reset.replace(pred,'s.word.p0.q0'))]:
    m=parse_compilation_model(src,'probe.glyph');rows={'dag':[],'bdd':[]};cases=0
    for i in range(11):
        for mode in ('dag','bdd') if i%2==0 else ('bdd','dag'):
            t=time.perf_counter_ns()
            if mode=='dag':d=probe(m,'step','pulse')
            else:_,p=plan(prepare(m,'step'),'pulse',['word.p0.q0'])
            rows[mode].append((time.perf_counter_ns()-t)/1e6)
        for k in ('word_positions','operand_positions','key_positions'):assert d[k]==p[k]
        for a,b in zip(d['input_cases'],p['input_cases']):assert a=={k:b[k] for k in a}
        cases=len(d['input_cases'])
    out[name]=dict(exact_case_identity=True,cases=cases,dag_nodes=d['dag_nodes'],median_ms={k:statistics.median(v) for k,v in rows.items()},samples_ms=rows,scope='direct DAG cofactor probe only; BDD full resident plan; not a qualified faster runtime plan')
print(json.dumps(out,indent=2))
