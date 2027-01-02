"""Proof-qualified virtual timing portfolio, optional compiler selection.

Re-verify every source/mapped candidate before routing; measure real virtual
router timings with common fixed pin plans/seeds. Select robust or median
Fmax only among qualified candidates. Independent reverify repeats all
proofs and routes and checks selected implementation. No bitstream.
"""
import argparse,json,shutil,subprocess,sys,tempfile
from pathlib import Path
from .assembly_frontend import parse_compilation_model
from .compiler import GlyphError
from .verified_region import Unsupported
from .verified_rtl_load_fabric import verify as proof_verify,canonical,read
from .verified_rtl_virtual_timing import benchmark,sha
from .verified_sim_cli import strict_json

MODE='glyph_verified_virtual_timing_portfolio_v1'
OBJECTIVES=('robust-fmax','median-fmax')
SELECTED_FILES=('impl.sv','ref.sv','netlist.v','certificate.json')

def selection(qualified,report,objective,seeds):
    if objective not in OBJECTIVES:raise ValueError('timing selection objective')
    stats=report['summary'];rows=qualified['accepted']
    if set(stats)!={r['strategy'] for r in rows}:raise Unsupported('timing and qualified candidate sets differ')
    def rank(r):
        z=stats[r['strategy']]
        first,second=(z['min_mhz'],z['median_mhz']) if objective=='robust-fmax' else (z['median_mhz'],z['min_mhz'])
        return (-first,-second,r['lut4'],r['flip_flops'],r['carry'],r['strategy'])
    winner=min(rows,key=rank)
    return {'mode':MODE,'objective':objective,'source_portfolio_sha256':report['source_portfolio_sha256'],
            'timing_result_sha256':__import__('hashlib').sha256(canonical(report).encode()).hexdigest(),
            'seeds_per_pin_plan':seeds,'clock_constraint_mhz':report['timing_constraint_mhz'],
            'selected':winner['strategy'],'selected_netlist_sha256':winner['actual_netlist_sha256'],
            'summary':stats,'scope':'measured virtual routed estimates on fixed HX8K package and pin plans, not physical silicon or guaranteed Fmax'}

def stage(a,model,qualified,d):
    from types import SimpleNamespace
    ns=SimpleNamespace(**{**vars(a),'output':d/'timing'})
    report=benchmark(ns);z=selection(qualified,report,a.objective,a.seeds)
    (d/'selection.json').write_text(json.dumps(z,indent=2)+'\n')
    out=d/'selected';out.mkdir()
    for n in SELECTED_FILES:shutil.copy2(a.portfolio/z['selected']/n,out/n)
    return z

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('portfolio',type=Path)
    p.add_argument('--yosys',type=Path,required=True);p.add_argument('--cells',type=Path,required=True)
    p.add_argument('--nextpnr',type=Path,required=True);p.add_argument('--nextpnr-cwd',type=Path,required=True);p.add_argument('--chipdb',type=Path,required=True)
    g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out-dir',type=Path);g.add_argument('--verify',type=Path)
    p.add_argument('--seeds',type=int,default=5);p.add_argument('--objective',choices=OBJECTIVES,default='robust-fmax')
    a=p.parse_args(argv)
    try:
        for k in ('source','portfolio','yosys','cells','nextpnr','nextpnr_cwd','chipdb','out_dir','verify'):
            v=getattr(a,k)
            if v is not None:setattr(a,k,v.resolve())
        if not 1<=a.seeds<=20:raise ValueError('seed budget')
        if a.source.stat().st_size>4*1024**2:raise ValueError('source size budget')
        model=parse_compilation_model(a.source.read_text(),str(a.source))
        # This reruns actual source and mapped proof (never trusts report flags).
        qualified=proof_verify(model,str(a.yosys),a.cells,a.portfolio)
        if a.verify:
            stored=strict_json(read(a.verify/'selection.json'))
            raw=strict_json(read(a.verify/'timing/result.json'))
            if type(stored)!=dict or stored.get('mode')!=MODE:raise Unsupported('timing selection format')
            a.seeds=stored['seeds_per_pin_plan'];a.objective=stored['objective']
            if type(a.seeds)!=int or not 1<=a.seeds<=20:raise ValueError('stored seed budget')
            if canonical(stored)!=canonical(selection(qualified,raw,a.objective,a.seeds)):raise Unsupported('stored timing selection mismatch')
            with tempfile.TemporaryDirectory(prefix='.glyph-timing-audit-',dir=a.verify.parent) as d:
                q=Path(d)/'bundle';q.mkdir();z=stage(a,model,qualified,q)
                if canonical(stored)!=canonical(z) or canonical(raw)!=canonical(strict_json(read(q/'timing/result.json'))):raise Unsupported('rerouted timing/resource/rank mismatch')
                for n in SELECTED_FILES:
                    if (a.verify/'selected'/n).read_bytes()!=(q/'selected'/n).read_bytes():raise Unsupported('selected implementation differs from qualified candidate')
        else:
            if a.out_dir.exists():raise ValueError('new timing output directory required')
            with tempfile.TemporaryDirectory(prefix='.glyph-timing-stage-',dir=a.out_dir.parent) as d:
                q=Path(d)/'bundle';q.mkdir();z=stage(a,model,qualified,q)
                if a.out_dir.exists():raise ValueError('timing output exists')
                q.rename(a.out_dir)
        print('Actual mapped proof + fixed-pin virtual timing selection PASS: '+z['selected'])
        return 0
    except (ValueError,GlyphError,OSError,subprocess.SubprocessError,RuntimeError,KeyError,TypeError) as e:
        print('error: '+str(e),file=sys.stderr);return 2

if __name__=='__main__':sys.exit(main())
