"""Explicit source-selected observations, proof-qualified actual mapped outputs."""
import argparse,json,sys,subprocess
from pathlib import Path
from .assembly_frontend import parse_compilation_model
from .compiler import GlyphError
from .verified_region import Unsupported
from .verified_rtl import digest
from .verified_sim_cli import strict_json
from .verified_rtl_reset import verify_reset,sat_reset
from .verified_rtl_observed import FABRICS,observe_indices,projected_rtl,projected_reference,synth_projected,prove_projected
from .verified_rtl_ice40 import proof_library
from .verified_rtl_bram import block_rtl,bram_reference,synth_bram,prove_bram,require_row_layout,require_versioned_packed
BRAM_LAYOUTS={'ice40-bram':'packed','ice40-bram-row':'row','ice40-bram-versioned-row':'versioned-row','ice40-bram-versioned-packed':'versioned-packed','ice40-bram-masked-packed':'masked-packed','ice40-bram-masked-row':'masked-row'}
from . import verified_rtl_bram_replicated as replicated
REPLICATED_FABRICS=(replicated.FABRIC,replicated.FABRIC_VERSIONED)
BRAM_FABRICS=(*BRAM_LAYOUTS,*REPLICATED_FABRICS)
ALL_FABRICS=(*FABRICS,*BRAM_FABRICS)
from .verified_rtl_fabric_auto import synth_auto,OBJECTIVES

def read(p):
    if p.stat().st_size>64*1024**2:raise Unsupported('observed artifact size')
    return p.read_text()

def canonical(v):return json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False)

def manifest(cert,full,full_ref,contract,rtl,ref,net,fabric,cells):
    return {'mode':'glyph_projected_memory_interface_v1','fabric':fabric,'source_certificate_sha256':digest(canonical(cert)),
            'source_rtl_sha256':digest(full),'source_reference_sha256':digest(full_ref),
            'observation_contract':contract,'observation_positions':list(observe_indices(cert,contract)),
            'projected_rtl_sha256':digest(rtl),'projected_reference_sha256':digest(ref),
            'actual_mapped_netlist_sha256':digest(net),'primitive_library':proof_library(cells)[1] if fabric in ('ice40',*BRAM_FABRICS) else None,
            'initial_data':cert['initial_data'],'scope':'only explicit source fields and valid_code at practical output; full internal-state relation proved after reset'}

def verify_artifact(model,d,yosys,cells,expected_fabric=None):
    c=strict_json(read(d/'source-certificate.json'));stamp=strict_json(read(d/'certificate.json'))
    full,full_ref,rtl,ref,net=(read(d/n) for n in ('full.sv','full-ref.sv','impl.sv','ref.sv','netlist.v'))
    contract=strict_json(read(d/'observation.json'));fabric=stamp['fabric']
    if fabric not in ALL_FABRICS or (expected_fabric is not None and expected_fabric!=fabric):raise Unsupported('projected fabric mismatch')
    if fabric in ('ice40',*BRAM_FABRICS) and not cells:raise Unsupported('bundled iCE40 cells required')
    verify_reset(model,c,full,full_ref)
    layout=BRAM_LAYOUTS.get(fabric,'packed')
    if fabric in REPLICATED_FABRICS:
        versioned=fabric==replicated.FABRIC_VERSIONED
        actual=replicated.replicated_rtl(c,full,contract,versioned=versioned);reference=replicated.reference(c,full_ref,contract,versioned=versioned)
    else:
        actual=block_rtl(c,full,contract,layout=layout) if fabric in BRAM_FABRICS else projected_rtl(c,full,contract)
        reference=bram_reference(c,full_ref,contract) if fabric in BRAM_FABRICS else projected_reference(c,full_ref,contract)
    if rtl!=actual or ref!=reference or stamp!=manifest(c,full,full_ref,contract,rtl,ref,net,fabric,cells):
        raise Unsupported('projected source/observation/netlist artifact mismatch')
    if fabric in REPLICATED_FABRICS:
        sat_reset(yosys,replicated.replicated_rtl(c,full,contract,proof=True,versioned=versioned),projected_reference(c,full_ref,contract),c['initial_data'])
        p=replicated.prove(yosys,cells,net,c,full_ref,contract,versioned=versioned)
    elif fabric in BRAM_FABRICS:
        sat_reset(yosys,block_rtl(c,full,contract,proof=True,layout=layout),projected_reference(c,full_ref,contract),c['initial_data'])
        p=prove_bram(yosys,cells,net,c,full_ref,contract,layout=layout)
        if layout in ('row','versioned-row','masked-row'):require_row_layout(p)
        if layout=='versioned-packed':require_versioned_packed(p,c)
    else:
        sat_reset(yosys,projected_rtl(c,full,contract,proof=True),ref,c['initial_data'])
        p=prove_projected(yosys,net,c,full_ref,contract,fabric,cells)
    return {'certificate':c,'stamp':stamp,'contract':contract,'full':full,'full_ref':full_ref,'rtl':rtl,'ref':ref,'net':net,'proof':p,'fabric':fabric}


def audited_metrics(checked,yosys,cells):
    # Parse actual serialized netlist after independent functional proof;
    # the candidate's cached stats/result JSON is not a source of counts.
    from collections import Counter
    from .verified_rtl_bram import _structure
    from .verified_rtl_observed import _mapped_structure
    from .verified_rtl_fabric_auto import metrics
    fabric=checked['fabric'];net=checked['net'];p=checked['proof']
    if fabric in BRAM_FABRICS:m=_structure(yosys,cells,net)
    elif fabric=='ice40':m=_mapped_structure(yosys,net,fabric,cells)
    else:raise Unsupported('non-FPGA portfolio artifact')
    by=Counter(c['type'] for c in m['cells'].values())
    return metrics({'lut4':by['SB_LUT4'],'flip_flops':sum(v for k,v in by.items() if k.startswith('SB_DFF')),
                    'carry':by['SB_CARRY'],'bram':by['SB_RAM40_4K'],'netlist_proof':p})


def verify_portfolio(model,d,yosys,cells,top):
    from .verified_rtl_fabric_auto import eligible,rank
    report=strict_json(read(d/'portfolio.json'))
    if type(report) is not dict or set(report)!={'mode','objective','bram_budget','selected','accepted','rejected','source_precluded','scope'} or report['mode']!='qualified_ice40_resource_portfolio_v1':raise Unsupported('portfolio report format')
    budget=report['bram_budget'];objective=report['objective'];c=top['certificate']
    if type(budget) is not int or not 0<=budget<=256 or objective not in OBJECTIVES:raise Unsupported('portfolio objective or budget')
    attempts,excluded=eligible(c,budget)
    if report['source_precluded']!=excluded:raise Unsupported('portfolio source-admission report mismatch')
    accepted=report['accepted'];rejected=report['rejected']
    if type(accepted) is not list or type(rejected) is not list or not accepted:raise Unsupported('portfolio candidate list')
    names=[]
    for x in (*accepted,*rejected):
        if type(x) is not dict or x.get('fabric') not in attempts:raise Unsupported('portfolio candidate not source-admitted')
        names.append(x['fabric'])
    if len(names)!=len(set(names)) or set(names)!=set(attempts):raise Unsupported('incomplete or duplicate portfolio candidate')
    actual=[]
    for listed in accepted:
        fabric=listed['fabric'];q=d/'portfolio'/fabric
        if fabric==top['fabric']:
            # Reuse the freshly verified selected netlist only for exact
            # duplicate artifact bytes (not report/claimed hash equality).
            for n in ('source-certificate.json','certificate.json','observation.json','full.sv','full-ref.sv','impl.sv','ref.sv','netlist.v'):
                if read(q/n)!=read(d/n):raise Unsupported('selected portfolio artifact differs from delivered winner')
            checked=top
        else:checked=verify_artifact(model,q,yosys,cells,fabric)
        if canonical(checked['certificate'])!=canonical(c) or checked['contract']!=top['contract'] or checked['full']!=top['full'] or checked['full_ref']!=top['full_ref']:
            raise Unsupported('portfolio candidate source/contract mismatch')
        mm=audited_metrics(checked,yosys,cells)
        if canonical(mm)!=canonical(listed.get('metrics')) or digest(checked['net'])!=listed.get('actual_netlist_sha256') or listed.get('source_and_mapped_proof') is not True:
            raise Unsupported('portfolio actual resource/hash mismatch')
        if mm['bram']>budget or (mm['bram'] and not checked['proof'].get('physical_row_collision_free')):
            raise Unsupported('portfolio budget or physical row gate failure')
        actual.append({'fabric':fabric,'metrics':mm})
    winner=min(actual,key=lambda x:rank(x,objective))['fabric']
    if winner!=report['selected'] or winner!=top['fabric']:raise Unsupported('portfolio objective selection mismatch')
    return {'selected':winner,'objective':objective,'budget':budget,'accepted':actual,'scope':'all accepted artifacts and actual counts independently rechecked; rejected mapping reasons and elapsed times not rerun'}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('--yosys',required=True)
    p.add_argument('--abc');p.add_argument('--cells',type=Path);p.add_argument('--fabric',choices=(*ALL_FABRICS,'ice40-auto'));p.add_argument('--bram-budget',type=int);p.add_argument('--objective',choices=OBJECTIVES)
    mode=p.add_mutually_exclusive_group(required=True);mode.add_argument('--candidate',type=Path);mode.add_argument('--verify',type=Path)
    p.add_argument('--observe',type=Path);p.add_argument('--out-dir',type=Path);p.add_argument('--verify-portfolio',action='store_true',help='re-prove all accepted candidates and independently recount actual resources')
    a=p.parse_args(argv)
    try:
        m=parse_compilation_model(read(a.source),str(a.source))
        if a.verify:
            if a.observe or a.out_dir or a.bram_budget is not None or a.objective or a.fabric=='ice40-auto':raise ValueError('verify reads selected fabric and observation contract from artifact; do not rerank')
            checked=verify_artifact(m,a.verify,a.yosys,a.cells,a.fabric)
            if a.verify_portfolio:
                audit=verify_portfolio(m,a.verify,a.yosys,a.cells,checked)
                print('Portfolio actual accepted proofs/counts/rank PASS:',audit['selected'])
            if checked['fabric'] in BRAM_FABRICS:print('Block model trace certificate PASS; physical-row collision freedom:',checked['proof']['physical_row_collision_free'])
            print('Projected mapped trace + full internal relation certificate PASS');return 0
        if a.verify_portfolio:raise ValueError('--verify-portfolio requires --verify')
        if not (a.observe and a.out_dir and not a.out_dir.exists()):raise ValueError('new --out-dir and explicit --observe required')
        d=a.candidate;c=strict_json(read(d/'certificate.json'));full,full_ref=(read(d/n) for n in ('impl.sv','ref.sv'))
        verify_reset(m,c,full,full_ref);contract=strict_json(read(a.observe));fabric=a.fabric or 'generic'
        portfolio=None;artifacts={}
        if fabric=='ice40-auto':
            if not a.cells or a.bram_budget is None or a.objective is None:
                raise ValueError('ice40-auto requires cells, explicit --bram-budget and --objective')
            (rtl,net,ref,result),portfolio,artifacts=synth_auto(a.yosys,a.abc,a.cells,c,full,full_ref,contract,budget=a.bram_budget,objective=a.objective)
            fabric=portfolio['selected']
        elif a.bram_budget is not None or a.objective is not None:
            raise ValueError('BRAM budget and objective are only for ice40-auto')
        elif fabric in BRAM_FABRICS:
            if not a.cells:raise Unsupported('bundled iCE40 cells required')
            if fabric in REPLICATED_FABRICS:rtl,net,ref,result=replicated.synth(a.yosys,a.cells,c,full,full_ref,contract,versioned=fabric==replicated.FABRIC_VERSIONED)
            else:rtl,net,ref,result=synth_bram(a.yosys,a.cells,c,full,full_ref,contract,layout=BRAM_LAYOUTS[fabric])
        else:rtl,net,ref,result=synth_projected(a.yosys,a.abc,a.cells,c,full,full_ref,contract,fabric)
        if fabric in BRAM_FABRICS:result.update(source_width=c['base_certificate']['state_width'],observed_width=len(observe_indices(c,contract)))
        stamp=manifest(c,full,full_ref,contract,rtl,ref,net,fabric,a.cells)
        a.out_dir.mkdir(parents=True,exist_ok=False)
        for n,v in [('full.sv',full),('full-ref.sv',full_ref),('impl.sv',rtl),('ref.sv',ref),('netlist.v',net)]:
            (a.out_dir/n).write_text(v)
        for n,v in [('source-certificate.json',c),('certificate.json',stamp),('observation.json',contract),('result.json',result)]:
            (a.out_dir/n).write_text(json.dumps(v,indent=2)+'\n')
        if portfolio is not None:
            (a.out_dir/'portfolio.json').write_text(json.dumps(portfolio,indent=2)+'\n')
            for candidate,(ir,nn,rf,rp) in artifacts.items():
                d=a.out_dir/'portfolio'/candidate;d.mkdir(parents=True,exist_ok=False)
                for n,z in [('full.sv',full),('full-ref.sv',full_ref),('impl.sv',ir),('ref.sv',rf),('netlist.v',nn)]: (d/n).write_text(z)
                for n,z in [('source-certificate.json',c),('certificate.json',manifest(c,full,full_ref,contract,ir,rf,nn,candidate,a.cells)),('observation.json',contract),('result.json',rp)]: (d/n).write_text(json.dumps(z,indent=2)+'\n')
            print('Proof-qualified resource portfolio selected:',fabric)
        if fabric in BRAM_FABRICS:print('Block model trace PASS; physical-row collision freedom:',result['netlist_proof']['physical_row_collision_free'])
        print(f"Projected trace + state relation PASS: {result['source_width']} source bits -> {result['observed_width']} observed bits (+valid_code)")
        return 0
    except (ValueError,KeyError,TypeError,GlyphError,OSError,subprocess.SubprocessError) as e:
        print(f'error: {e}',file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
