"""Map and formally qualify a reset RTL portfolio for virtual iCE40 fabric."""
import argparse,json,sys,subprocess,time
from pathlib import Path
from .assembly_frontend import parse_compilation_model
from .compiler import GlyphError
from .verified_region import Unsupported
from .verified_sim_cli import strict_json
from .verified_rtl import digest
from .verified_rtl_reset import _components,render_reset,verify_reset,sat_reset
from .verified_rtl_encoding import render_dense
from .verified_rtl_ice40 import synth_ice40,sat_ice40,proof_library

def read(p):
    if p.stat().st_size>64*1024**2:raise Unsupported('iCE40 artifact size')
    return p.read_text()

def rank(r,obj):
    l,f,c=r['lut4'],r['flip_flops'],r['carry']
    return (l,f,c) if obj=='lut' else (f,l,c) if obj=='ff' else (l+f+c,l,f)

def manifest(cert,rtl,ref,net,cells):
    _,lib=proof_library(cells)
    return {'mode':'glyph_ice40_functional_v1','source_certificate_sha256':digest(json.dumps(cert,sort_keys=True,separators=(',',':'),allow_nan=False)),
            'rtl_sha256':digest(rtl),'reference_sha256':digest(ref),'netlist_sha256':digest(net),
            'primitive_library':lib,'initial_data':cert['initial_data']}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path)
    p.add_argument('--yosys',required=True);p.add_argument('--cells',type=Path,required=True)
    g=p.add_mutually_exclusive_group(required=True);g.add_argument('--portfolio',type=Path);g.add_argument('--verify',type=Path)
    p.add_argument('--out-dir',type=Path);p.add_argument('--objective',choices=('lut','ff','cells'),default='lut')
    p.add_argument('--limit',type=int,default=512,help='cap number of reported source candidates to map')
    p.add_argument('--renderer',choices=('observed','structural','shared-support','auto'),default='observed',
                   help='optionally repeat real fabric mapping with a different source renderer (not generic stats)')
    a=p.parse_args(argv)
    try:
        if not 1<=a.limit<=512:raise ValueError('fabric portfolio budget')
        m=parse_compilation_model(read(a.source),str(a.source))
        if a.verify:
            if a.out_dir:raise ValueError('--out-dir not used with --verify')
            d=a.verify;rtl,ref,net=(read(d/x) for x in ('impl.sv','ref.sv','netlist.v'))
            cert=strict_json(read(d/'certificate.json'));stamp=strict_json(read(d/'ice40-certificate.json'))
            verify_reset(m,cert,rtl,ref)
            if stamp!=manifest(cert,rtl,ref,net,a.cells):raise Unsupported('iCE40 source/primitive/netlist certificate mismatch')
            sat_reset(a.yosys,rtl,ref,cert['initial_data']);sat_ice40(a.yosys,a.cells,net,ref,cert['initial_data'])
            print('Functional iCE40 mapped netlist certificate PASS');return 0
        if not a.out_dir or a.out_dir.exists():raise ValueError('new --out-dir required')
        d=a.portfolio;original=strict_json(read(d/'certificate.json'))
        verify_reset(m,original,read(d/'impl.sv'),read(d/'ref.sv'))
        report=strict_json(read(d/'result.json'))
        candidates=report.get('candidates')
        if type(candidates) is not list or not candidates or len(candidates)>512:raise Unsupported('fabric portfolio rows')
        # Source report supplies search hints only. Reconstruct each
        # implementation from the actual source and domain, then map it.
        # Under a limit, round-robin measured area, depth and register
        # ranking rather than blindly retain the first source strategy.
        if a.limit<len(candidates):
            from .verified_rtl_reset_cli import ranking
            seq=[]
            for obj in ('area','depth','registers'):
                seq.append(sorted(range(len(candidates)),key=lambda i:ranking(candidates[i],obj)))
            selected=[]
            for tup in zip(*seq):
                for i in tup:
                    if i not in selected:selected.append(i)
                    if len(selected)==a.limit:break
                if len(selected)==a.limit:break
            candidates=[candidates[i] for i in selected]
        if a.renderer!='observed':
            expanded=[]
            for row in candidates:
                for strategy in ('structural','shared-support') if a.renderer=='auto' else (a.renderer,):
                    r=dict(row)
                    if strategy!=r.get('strategy',original['strategy']):r['cells']=None
                    r['strategy']=strategy;expanded.append(r)
            candidates=expanded
            if len({(x.get('strategy'),x.get('datapath','source'),x.get('transition'),x.get('encoding','projection'),tuple(x.get('bits') or ())) for x in candidates})>512:
                raise Unsupported('expanded fabric portfolio exceeds 512 unique candidates')
        mode=original['initial_data'];spec=original['observation_contract'];function=original['function']
        plans={};cache={};seen=set();rows=[];artifacts=[];reject=[];begin=time.perf_counter()
        for row in candidates:
            strategy=row.get('strategy',original['strategy']);data=row.get('datapath','source')
            transition=row['transition'];encoding=row.get('encoding','projection');bits=row.get('bits')
            key=(strategy,data,transition,encoding,tuple(bits) if bits is not None else None)
            if key in seen:continue
            seen.add(key)
            try:
                if strategy not in plans:plans[strategy]=_components(m,function,spec,strategy,allow_nonprojective=True)
                g,dom,base,source_ref,b=plans[strategy]
                if encoding=='projection':
                    rtl,ref,c=render_reset(base,source_ref,b,dom,tuple(bits),transition=transition,initial_data=mode,
                                           datapath=data,datapath_cache=cache)
                else:
                    rtl,ref,c=render_dense(base,source_ref,b,dom,encoding,mode,data,transition,cache)
                c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function=function,strategy=strategy)
                net,z=synth_ice40(a.yosys,a.cells,rtl,ref,mode,verify=False)
            except (GlyphError,OSError,ValueError,subprocess.SubprocessError) as e:
                reject.append({'candidate':key,'error':str(e)});continue
            z.update({'strategy':strategy,'encoding':encoding,'bits':bits,'datapath':data,'transition':transition,
                      'source_register_bits':c['total_register_bits'],'generic_cells':row.get('cells'),'qualified':False})
            rows.append(z);artifacts.append((rtl,ref,c,net))
            print(f"{len(rows)} {strategy}/{encoding}/{transition}/{data}: LUT{z['lut4']} FF{z['flip_flops']} CARRY{z['carry']}",file=sys.stderr,flush=True)
        for i in sorted(range(len(rows)),key=lambda i:rank(rows[i],a.objective)):
            rtl,ref,c,net=artifacts[i]
            try:
                verify_reset(m,c,rtl,ref)
                rtl_proof=sat_reset(a.yosys,rtl,ref,mode)
                rows[i]['netlist_proof']=sat_ice40(a.yosys,a.cells,net,ref,mode)
            except (GlyphError,OSError,subprocess.SubprocessError) as e:
                reject.append({'ranked_candidate':i,'error':str(e)});continue
            rows[i]['qualified']=True
            break
        else:raise Unsupported('no functional iCE40 equivalent candidate')
        values=[(x['lut4'],x['flip_flops'],x['carry']) for x in rows]
        front=[x for j,x in enumerate(rows) if not any(v!=values[j] and all(a<=b for a,b in zip(v,values[j])) for v in values)]
        summary={'objective':a.objective,'renderer_selector':a.renderer,'mapped_candidates':len(rows),'considered_candidates':len(candidates),
                 'winner':rows[i],'rtl_proof':rtl_proof,'candidates':rows,'reject':reject,
                 'pareto_unqualified_except_winner':front,'wall_ms':(time.perf_counter()-begin)*1000,
                 'scope':'functional mapped LUT4, synchronous positive-edge FF, carry; no placement, bitstream or silicon timing'}
        a.out_dir.mkdir(parents=True,exist_ok=False)
        for name,v in [('impl.sv',rtl),('ref.sv',ref),('netlist.v',net)]: (a.out_dir/name).write_text(v)
        for name,v in [('certificate.json',c),('ice40-certificate.json',manifest(c,rtl,ref,net,a.cells)),('result.json',summary)]:
            (a.out_dir/name).write_text(json.dumps(v,indent=2)+'\n')
        w=rows[i];print(f"Functional iCE40 netlist PASS: LUT4 {w['lut4']}, FF {w['flip_flops']}, carry {w['carry']}")
        return 0
    except (ValueError,KeyError,TypeError,GlyphError,OSError,subprocess.SubprocessError) as e:
        print(f'error: {e}',file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
