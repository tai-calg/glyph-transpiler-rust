"""Emit/recheck a source-bound pure Boolean RTL artifact and SAT miter."""
import argparse,json,sys,subprocess
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.compiler import GlyphError
from glyph.verified_sim_cli import strict_json
from glyph.verified_rtl import prepare_rtl,verify_rtl,sat_verify,synthesize_rtl
from glyph.verified_rtl_opt import prepare_optimized,verify_optimized,candidates

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('--function')
    p.add_argument('--output',type=Path,required=True,help='generated SystemVerilog implementation')
    p.add_argument('--reference',type=Path,required=True,help='independent source ANF and miter RTL')
    p.add_argument('--certificate',type=Path);p.add_argument('--verify',type=Path,help='rebuild certificate and compare existing RTL byte for byte')
    p.add_argument('--yosys',help='optional path to Yosys executable; run SAT equivalence')
    p.add_argument('--sat-report',type=Path,help='optional JSON result/log from actual SAT run')
    p.add_argument('--netlist',type=Path,help='optional synthesize/recheck generic clocked netlist (Yosys required)')
    p.add_argument('--netlist-report',type=Path,help='JSON generic gate statistics and actual netlist SAT proof')
    p.add_argument('--abc',help='optional ABC executable for generic simple-gate mapping')
    p.add_argument('--strategy',choices=('structural','state-first','input-first','shared-support','term-frequency','input-reverse','state-reverse','modular-add','modular-alu','modular-alu-shared','modular-alu-shared-dc','partitioned-structural','partitioned-alu','partitioned-alu-shared','bdd-structural','bdd-alu','bdd-alu-shared','bdd-dag-structural','bdd-dag-alu','bdd-dag-alu-shared','bdd-alu-shared-dc','bdd-dag-alu-shared-dc','area-auto','depth-auto'),default='structural',help='proof-gated decision DAG or measured generic synthesis portfolio')
    a=p.parse_args(argv)
    try:
        if bool(a.verify)==bool(a.certificate):raise ValueError('exactly one of certificate or verify required')
        if (a.sat_report is not None or a.netlist is not None) and a.yosys is None:raise ValueError('SAT/netlist requires Yosys')
        if (a.abc or a.netlist_report) and a.netlist is None:raise ValueError('netlist options require netlist path')
        if a.verify and (a.abc or a.strategy!='structural'):raise ValueError('verification obtains strategy from certificate')
        if a.strategy in ('area-auto','depth-auto') and (not a.netlist or not a.yosys):raise ValueError('measured portfolio requires Yosys and netlist output')
        if a.source.stat().st_size>4*1024*1024:raise ValueError('RTL source size budget')
        files=[a.output,a.reference,a.verify or a.certificate]+([a.sat_report] if a.sat_report else [])+([a.netlist] if a.netlist else [])+([a.netlist_report] if a.netlist_report else [])
        if len({x.resolve() for x in [a.source,*files]})!=len(files)+1:raise ValueError('RTL paths must be distinct')
        if any(x is not None and x.exists() for x in (a.sat_report,a.netlist_report)):raise ValueError('report output exists')
        m=parse_compilation_model(a.source.read_text(),str(a.source))
        if a.verify:
            if a.function:raise ValueError('verification obtains function from certificate')
            if any(x.stat().st_size>64*1024**2 for x in files[:3]):raise ValueError('RTL artifact budget')
            rtl,ref=a.output.read_text(),a.reference.read_text()
            stored=strict_json(a.verify.read_text())
            c=verify_optimized(m,stored,rtl,ref) if type(stored) is dict and stored.get('mode') in ('glyph_boolean_rtl_decision_v1','glyph_boolean_rtl_arithmetic_v1','glyph_boolean_rtl_alu_v1','glyph_boolean_rtl_partitioned_v1','glyph_boolean_rtl_source_bdd_v1') else verify_rtl(m,stored,rtl,ref)
        else:
            if not a.function or any(x.exists() for x in files):raise ValueError('new output paths and function required')
            if a.strategy in ('area-auto','depth-auto'):
                options,rejected=candidates(m,a.function);scored={}
                for label,(v,q,k) in options.items():
                    try:n,rep=synthesize_rtl(a.yosys,v,q,abc=a.abc)
                    except (GlyphError,OSError,subprocess.SubprocessError) as e:rejected[label]=str(e);continue
                    stats=rep['stats']['design'];cells=stats['num_cells'];depth=rep.get('logic_depth_proxy')
                    if depth is None and a.strategy=='depth-auto':rejected[label]='missing logic-depth proxy';continue
                    scored[label]=(cells,depth if depth is not None else 10**9,v,q,k,n,rep)
                if not scored:raise ValueError('no equivalent synthesized candidate')
                rank=(lambda k:(scored[k][1],scored[k][0],k)) if a.strategy=='depth-auto' else (lambda k:(scored[k][0],scored[k][1],k))
                winner=min(scored,key=rank);_,_,rtl,ref,c,net,net_report=scored[winner]
                net_report['portfolio']={'objective':a.strategy,'selected':winner,'candidates':{k:{'cells':v[0],'logic_depth_proxy':v[1],'equivalent_netlist':True} for k,v in scored.items()},'rejected':rejected}
            else:rtl,ref,c=prepare_optimized(m,a.function,a.strategy)
        sat=sat_verify(a.yosys,rtl,ref) if a.yosys else None
        if a.strategy not in ('area-auto','depth-auto'):net,net_report=None,None
        if a.netlist:
            if a.verify:
                if a.netlist.stat().st_size>64*1024**2:raise ValueError('netlist artifact budget')
                net=a.netlist.read_text()
                net_report={'netlist_proof':sat_verify(a.yosys,net,ref,sequential=True,combinational=False)}
            elif a.strategy not in ('area-auto','depth-auto'):net,net_report=synthesize_rtl(a.yosys,rtl,ref,abc=a.abc)
        if not a.verify:
            # All source and optional SAT checks occur before emitting any
            # new artifact. Use exclusive creation and never overwrite.
            with a.output.open('x') as f:f.write(rtl)
            with a.reference.open('x') as f:f.write(ref)
            with a.certificate.open('x') as f:json.dump(c,f,indent=2);f.write('\n')
            if a.netlist:
                with a.netlist.open('x') as f:f.write(net)
        if a.sat_report:
            with a.sat_report.open('x') as f:json.dump(sat,f,indent=2);f.write('\n')
        if a.netlist_report:
            with a.netlist_report.open('x') as f:json.dump(net_report,f,indent=2);f.write('\n')
        print('RTL certificate OK; SAT equivalence PASS'+('; netlist equivalence PASS' if net_report else '') if sat is not None else 'RTL certificate OK; SAT not run')
        return 0
    except (ValueError,GlyphError,OSError,subprocess.SubprocessError) as e:
        print(f'error: {e}',file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
