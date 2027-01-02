"""Generate/reset-qualify compact synchronous Boolean RTL and mapped netlists."""
import argparse,json,sys,subprocess,time
from pathlib import Path
from .assembly_frontend import parse_compilation_model
from .compiler import GlyphError
from .verified_region import Unsupported
from .verified_sim_cli import strict_json
from .verified_rtl_encoding import prepare_dense
from .verified_rtl_reset import (
    prepare_reset,verify_reset,sat_reset,synth_reset,prepare_reset_baseline,
    MODES,TRANSITIONS,
)
from .verified_rtl import prepare_rtl
from .verified_rtl_opt import orders

DATAPATHS=('source','residual-mux')
DENSE_TRANSITIONS=('minimized','request-mux')

def _read(p):
    if p.stat().st_size>64*1024**2:raise ValueError('reset artifact size')
    return p.read_text()

def measures(r):
    return r['cells'],r['depth_proxy'] if r['depth_proxy'] is not None else 10**9,r['register_bits']

def ranking(r,objective):
    a,d,n=measures(r)
    return (a,d,n) if objective=='area' else (d,a,n) if objective=='depth' else (n,a,d)

def pareto(rows):
    values=[measures(r) for r in rows]
    return [r for i,r in enumerate(rows) if not any(
        all(a<=b for a,b in zip(v,values[i])) and v!=values[i] for v in values)]

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('--function');p.add_argument('--contracts',type=Path)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--out-dir',type=Path);group.add_argument('--verify',type=Path)
    p.add_argument('--yosys',required=True);p.add_argument('--abc')
    p.add_argument('--strategy',default='auto',help='auto: structural+shared-support; full-auto: all source renderers; or explicit renderer')
    p.add_argument('--transition',choices=(*TRANSITIONS,'auto'),default='auto')
    p.add_argument('--encoding',choices=('projection','dense','auto'),default='auto',
                   help='search original-bit projections, arbitrary dense encodings, or both')
    p.add_argument('--datapath',choices=(*DATAPATHS,'memory-array','memory-banks','memory-masked','auto'),default='auto')
    p.add_argument('--initial-data',choices=MODES,help='explicit reset data assumptions, required for generation')
    p.add_argument('--objective',choices=('area','depth','registers'),default='area')
    p.add_argument('--limit',type=int,default=32,help='maximum projections per strategy')
    a=p.parse_args(argv)
    try:
        if not 1<=a.limit<=70:raise ValueError('projection candidate budget')
        if a.source.stat().st_size>4*1024**2:raise ValueError('source size')
        model=parse_compilation_model(a.source.read_text(),str(a.source))
        if a.verify:
            if a.function or a.contracts or a.initial_data:raise ValueError('verification reads function, contracts and initial-data mode from source certificate')
            d=a.verify
            rtl,ref,raw,net=(_read(d/x) for x in ('impl.sv','ref.sv','certificate.json','netlist.v'))
            cert=strict_json(raw);verify_reset(model,cert,rtl,ref)
            mode=cert['initial_data'];sat_reset(a.yosys,rtl,ref,mode);sat_reset(a.yosys,net,ref,mode)
            base_strategy=cert['strategy']
            if (d/'baseline-strategy.json').exists():
                manifest=strict_json(_read(d/'baseline-strategy.json'))
                if type(manifest) is not dict or set(manifest)!={'strategy'} or type(manifest['strategy']) is not str:
                    raise Unsupported('baseline strategy manifest')
                base_strategy=manifest['strategy']
            baseline,base_ref=prepare_reset_baseline(model,cert['function'],cert['observation_contract'],base_strategy,mode)
            if baseline!=_read(d/'baseline.sv') or base_ref!=_read(d/'baseline-ref.sv'):
                raise Unsupported('baseline source/bytes mismatch')
            sat_reset(a.yosys,baseline,base_ref,mode)
            sat_reset(a.yosys,_read(d/'baseline-netlist.v'),base_ref,mode)
            print('Reset-qualified compact RTL, baseline and both mapped netlists PASS');return 0

        if not all((a.function,a.contracts,a.abc,a.initial_data)) or a.out_dir.exists():
            raise ValueError('new output dir, function, contracts, ABC and explicit --initial-data required')
        cfg=strict_json(_read(a.contracts))
        if type(cfg) is not dict:raise ValueError('contracts must be an object')
        spec=cfg.get('components',cfg);mode=a.initial_data
        if a.encoding=='dense' and a.transition not in (*DENSE_TRANSITIONS,'auto'):
            raise ValueError('dense encoding requires minimized or request-mux transition')
        t_start=time.perf_counter()
        _,_,source_cert=prepare_rtl(model,a.function)
        strategies=('structural','shared-support') if a.strategy=='auto' else (
            ('structural',*orders(source_cert)) if a.strategy=='full-auto' else (a.strategy,))
        baseline_candidates=[];base_artifacts=[];reject=[]
        # Establish admissibility on the uncompressed source first. Compare
        # actual source renderers with the same interface, not an arbitrary
        # slow baseline. Source synchronization failures do not proceed.
        for strategy in strategies:
            try:
                br,rf=prepare_reset_baseline(model,a.function,spec,strategy,mode)
                bp=sat_reset(a.yosys,br,rf,mode)
                bn,bs=synth_reset(a.yosys,a.abc,br,rf,mode,verify=False)
            except (GlyphError,OSError,subprocess.SubprocessError) as e:
                reject.append({'baseline_strategy':strategy,'error':str(e)});continue
            row={'strategy':strategy,'cells':bs['logic_cells'],'depth_proxy':bs['logic_depth_proxy'],
                 'register_bits':source_cert['state_width'],'rtl_proof':bp,**bs}
            baseline_candidates.append(row);base_artifacts.append((br,rf,bn))
        for bi in sorted(range(len(baseline_candidates)),key=lambda i:ranking(baseline_candidates[i],a.objective)):
            baseline,base_ref,base_net=base_artifacts[bi]
            bs=baseline_candidates[bi]
            try:bs['netlist_proof']=sat_reset(a.yosys,base_net,base_ref,mode)
            except (GlyphError,OSError,subprocess.SubprocessError) as e:
                reject.append({'baseline_strategy':bs['strategy'],'error':str(e)});continue
            break
        else:raise Unsupported('no source baseline with qualified reset contract: '+str(reject)[:1500])
        base_ms=(time.perf_counter()-t_start)*1000
        opts=[];total=0;cache={};t=time.perf_counter()
        # The datapath cache is keyed by exact source and code assignment;
        # residual minimization is shared across source renderer and
        # next-controller strategy. It is never a cross-source result cache.
        for strategy in strategies:
            for data in DATAPATHS if a.datapath=='auto' else (a.datapath,):
                if a.encoding in ('projection','auto'):
                    for tr in TRANSITIONS if a.transition=='auto' else (a.transition,):
                        try:x=prepare_reset(model,a.function,spec,strategy,tr,mode,data,cache)
                        except Unsupported as e:
                            reject.append({'strategy':strategy,'transition':tr,'encoding':'projection','datapath':data,'error':str(e)});continue
                        total+=len(x);x.sort(key=lambda z:(z[3]['decoder_cost_proxy'],z[3]['transition_cost_proxy'] or 0,z[0]))
                        opts.extend(x[:a.limit])
                        if len(opts)>512:raise Unsupported('reset portfolio exceeds 512 candidates; select a renderer/datapath or lower --limit')
                if a.encoding in ('dense','auto') and a.transition in (*DENSE_TRANSITIONS,'auto'):
                    for tr in DENSE_TRANSITIONS if a.transition=='auto' else (a.transition,):
                        try:x=prepare_dense(model,a.function,spec,strategy,'auto',mode,data,tr,cache)
                        except Unsupported as e:
                            reject.append({'strategy':strategy,'transition':tr,'encoding':'dense','datapath':data,'error':str(e)});continue
                        total+=len(x);x.sort(key=lambda z:(z[3]['decoder_cost_proxy']+(z[3]['transition_cost_proxy'] or 0),z[0]))
                        opts.extend(x[:a.limit])
                        if len(opts)>512:raise Unsupported('reset portfolio exceeds 512 candidates; select a renderer/datapath or lower --limit')
        prep_ms=(time.perf_counter()-t)*1000
        rows=[];artifacts=[];t=time.perf_counter()
        for _,rtl,ref,cert in opts:
            metadata={'bits':cert['projection_bits'],'encoding':cert.get('encoding','projection'),
                      'strategy':cert['strategy'],'transition':cert['transition_strategy'],
                      'datapath':cert.get('datapath_strategy','source'),'register_bits':cert['total_register_bits']}
            try:net,r=synth_reset(a.yosys,a.abc,rtl,ref,mode,verify=False)
            except (GlyphError,OSError,subprocess.SubprocessError) as e:
                reject.append({**metadata,'error':str(e)});continue
            row={**metadata,'cells':r['logic_cells'],'raw_cells':r['raw_cells'],'metadata_cells':r['metadata_cells'],
                 'mapped_register_cells':r['mapped_register_cells'],'depth_proxy':r['logic_depth_proxy'],
                 'stats':r['stats'],'synthesis_ms':r['synthesis_ms'],'netlist_proved':False}
            if a.objective=='depth' and row['depth_proxy'] is None:continue
            rows.append(row);artifacts.append((rtl,ref,cert,net))
        synthesis_ms=(time.perf_counter()-t)*1000
        for i in sorted(range(len(rows)),key=lambda i:ranking(rows[i],a.objective)):
            rtl,ref,cert,net=artifacts[i]
            try:
                verify_reset(model,cert,rtl,ref)
                rtl_proof=sat_reset(a.yosys,rtl,ref,mode);net_proof=sat_reset(a.yosys,net,ref,mode)
            except (GlyphError,OSError,subprocess.SubprocessError) as e:
                reject.append({'bits':rows[i]['bits'],'encoding':rows[i]['encoding'],
                               'transition':rows[i]['transition'],'error':str(e)});continue
            rows[i]['netlist_proved']=True
            break
        else:raise Unsupported('no qualified equivalent reset candidate: '+str(reject)[:1500])
        report={'domain':cert['domain'],'objective':a.objective,'encoding_selector':a.encoding,
                'datapath_selector':a.datapath,'strategy_selector':a.strategy,'candidates_total':total,'synthesized':len(rows),
                'winner':rows[i],'candidates':rows,'reject':reject,'rtl_proof':rtl_proof,'netlist_proof':net_proof,
                'baseline':bs,'baseline_candidates':baseline_candidates,
                'measured_pareto_unqualified_except_winner':pareto(rows),'baseline_wall_ms':base_ms,
                'preparation_ms':prep_ms,'synthesis_wall_ms':synthesis_ms,'end_to_end_ms':(time.perf_counter()-t_start)*1000,
                'warning':'generic mapped logic cells (scope metadata excluded; raw Yosys stat retained)/depth and code register bits, not silicon area or timing; only winner fully qualified'}
        d=a.out_dir;d.mkdir(parents=True,exist_ok=False)
        for f,v in [('impl.sv',rtl),('ref.sv',ref),('netlist.v',net),
                    ('baseline.sv',baseline),('baseline-ref.sv',base_ref),('baseline-netlist.v',base_net)]:
            (d/f).write_text(v)
        for f,v in [('certificate.json',cert),('result.json',report),('baseline-strategy.json',{'strategy':bs['strategy']})]:
            (d/f).write_text(json.dumps(v,indent=2)+'\n')
        print(f"Reset-qualified RTL + netlist PASS; root {cert['root_original_width']}→{cert['root_compact_width']} bits; "
              f"same-interface baseline {bs['cells']} → {rows[i]['cells']} generic cells")
        return 0
    except (ValueError,GlyphError,OSError,subprocess.SubprocessError) as e:
        print(f'error: {e}',file=sys.stderr);return 2

if __name__=='__main__':sys.exit(main())
