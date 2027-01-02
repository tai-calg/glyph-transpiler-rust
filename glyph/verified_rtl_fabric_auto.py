"""Explicit resource-budgeted technology portfolio, not an area/timing claim.

Every measured candidate has passed source equivalence and actual mapped
functional-cell proof. In auto mode a BRAM candidate additionally must
prove physical row collision freedom. Distinct technologies are not
collapsed into one fabricated 'gate equivalent' score.
"""
import subprocess,time
from .verified_region import Unsupported
from .verified_rtl_observed import synth_projected
from .verified_rtl_bram import synth_bram,versioned_packing_bit
from .verified_rtl import digest
from . import verified_rtl_bram_replicated as replicated

OBJECTIVES=('lut','ff')


def eligible(cert,budget):
    w=cert.get('memory_witness') or {};rejected={};attempts=['ice40']
    if not budget:return attempts,{'block':'BRAM budget is zero'}
    if w.get('mode')=='qualified_multi_bank_read_first_v1':
        try:
            _,total=replicated.admit(cert);fabric=replicated.FABRIC
        except Unsupported as e:
            rejected[replicated.FABRIC]=str(e)
            try:_,total=replicated.admit(cert,versioned=True);fabric=replicated.FABRIC_VERSIONED
            except Unsupported as second:
                rejected[replicated.FABRIC_VERSIONED]=str(second);return attempts,rejected
        if total>budget:return attempts,{'block':'replicated BRAM source port count exceeds budget'}
        return attempts+[fabric],rejected
    if w.get('mode') not in ('qualified_single_bank_read_first_v1','qualified_lane_masked_read_first_v1') or w.get('width')!=8:
        return attempts,{'block':'requires qualified single 8-bit memory bank'}
    depth=w['depth'];same=any(int(x['write_enable_qualified_mask'],16)&int(y['read_enable_qualified_mask'],16) for x,y in zip(w['words'],w['reads']))
    if w.get('mode')=='qualified_lane_masked_read_first_v1':
        if same:return attempts,{'block':'masked same-word collision; versioned whole-word layout not admitted'}
        if depth<=256:attempts+=['ice40-bram-masked-packed','ice40-bram-masked-row']
        else:rejected['block']='capacity'
        return attempts,rejected
    if not same:
        if depth<=256:attempts+=['ice40-bram','ice40-bram-row']
        else:rejected['block']='capacity'
    else:
        if depth<=256:
            try:versioned_packing_bit(w)
            except Unsupported as e:rejected['ice40-bram-versioned-packed']=str(e)
            else:attempts.append('ice40-bram-versioned-packed')
        else:rejected['ice40-bram-versioned-packed']='capacity'
        if depth<=128:attempts.append('ice40-bram-versioned-row')
        else:rejected['ice40-bram-versioned-row']='capacity'
    return attempts,rejected


def metrics(result):
    proof=result.get('netlist_proof',{});bram=int(result.get('bram',0))
    # Rows used by the measured mapping, not unused physical capacity.
    relation=proof.get('relation',{})
    rows=(sum(len({q[0] for q in r['locations']}) for r in relation['replicas']) if 'replicas' in relation else len({q[0] for q in relation.get('locations',[])})) if bram else 0
    return {'lut4':int(result['lut4']),'flip_flops':int(result['flip_flops']),
            'carry':int(result.get('carry',0)),'bram':bram,'physical_rows_used':rows}


def rank(row,objective):
    if objective not in OBJECTIVES:raise ValueError('explicit LUT or FF objective required')
    m=row['metrics'];a,b=m['lut4'],m['flip_flops'];order=(a,b) if objective=='lut' else (b,a)
    return (*order,m['carry'],m['bram'],m['physical_rows_used'],row['fabric'])


def synth_auto(yosys,abc,cells,cert,rtl,ref,contract,*,budget,objective):
    if type(budget) is not int or not 0<=budget<=256 or objective not in OBJECTIVES:
        raise ValueError('explicit BRAM budget (0..256) and objective lut/ff required')
    attempts,pre=eligible(cert,budget);accepted=[];rejected=[];artifacts={}
    for fabric in attempts:
        t=time.perf_counter()
        try:
            if fabric=='ice40':out=synth_projected(yosys,abc,cells,cert,rtl,ref,contract,fabric)
            elif fabric in (replicated.FABRIC,replicated.FABRIC_VERSIONED):out=replicated.synth(yosys,cells,cert,rtl,ref,contract,versioned=fabric==replicated.FABRIC_VERSIONED)
            else:
                layout={'ice40-bram':'packed','ice40-bram-row':'row','ice40-bram-versioned-row':'versioned-row','ice40-bram-versioned-packed':'versioned-packed','ice40-bram-masked-packed':'masked-packed','ice40-bram-masked-row':'masked-row'}[fabric]
                out=synth_bram(yosys,cells,cert,rtl,ref,contract,layout=layout)
            r,net,f,result=out;p=result['netlist_proof'];m=metrics(result)
            if result['fabric']!=fabric or not p['proved'] or not result['rtl_proof']['proved']:
                raise Unsupported('candidate proof incomplete')
            if m['bram']>budget:raise Unsupported('mapped BRAM budget exceeded')
            if m['bram'] and not p.get('physical_row_collision_free'):
                raise Unsupported('actual physical-row collision counterexample; not auto-admitted')
            expected=replicated.admit(cert,versioned=fabric==replicated.FABRIC_VERSIONED)[1] if fabric in (replicated.FABRIC,replicated.FABRIC_VERSIONED) else 1
            if fabric!='ice40' and m['bram']!=expected:raise Unsupported('expected qualified actual BRAM count')
        except (Unsupported,OSError,subprocess.SubprocessError) as e:
            rejected.append({'fabric':fabric,'reason':str(e),'elapsed_ms':(time.perf_counter()-t)*1000});continue
        accepted.append({'fabric':fabric,'metrics':m,'elapsed_ms':(time.perf_counter()-t)*1000,
                         'source_and_mapped_proof':True,'actual_netlist_sha256':digest(net)})
        artifacts[fabric]=out
    if not accepted:raise Unsupported('no proof-qualified target candidate: '+str(rejected)[:1500])
    winner=min(accepted,key=lambda row:rank(row,objective))
    portfolio={'mode':'qualified_ice40_resource_portfolio_v1','objective':objective,'bram_budget':budget,
               'selected':winner['fabric'],'accepted':accepted,'rejected':rejected,'source_precluded':pre,
               'scope':'actual functional mapping; selected objective among measured qualified candidates only; no timing/placement/area claim'}
    return artifacts[winner['fabric']],portfolio,artifacts
