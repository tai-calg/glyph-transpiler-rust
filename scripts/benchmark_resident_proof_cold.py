import sys,time,tempfile,contextlib,io,statistics,json,hashlib
from pathlib import Path
from glyph.verified_resident_trace_cli import main
root=Path(sys.argv[1]).resolve(); result={}
for name in ('verified_gated_crc32_byte.glyph','verified_gated_lfsr32.glyph'):
    src=root/'examples'/name; row={}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp); a=[str(src),'--function','step','--pulse','p','--project-field','b0']
        modes={'dual': ['--cross-check'],'plain': [],'bdd':['--bdd-source'],'verify':['--verify'],'full':['--verify','--full-bdd-rebuild']}
        with contextlib.redirect_stdout(io.StringIO()):
            for mode,extra in modes.items():
                ts=[]
                for i in range(9):
                    out=d/(f'{mode}-{i}' if mode not in ('verify','full') else f'dual-{i}')
                    t=time.perf_counter_ns();rc=main(a+extra+['--output',str(out)]);ts.append((time.perf_counter_ns()-t)/1e6)
                    assert rc==0,(src,mode)
                row[mode]={'samples':ts,'median_ms':statistics.median(ts)}
            row['plan_sha256']=hashlib.sha256((d/'dual-0'/'plan.bin').read_bytes()).hexdigest()
    result[name]=row
print(json.dumps(result,indent=2))
