"""Actual full-state load-qualified iCE40 technology portfolio.

Every admitted implementation is checked against independent source ANF,
then its actual mapped primitive netlist is checked under arbitrary initial
registers and the synchronous load/induction contract. No physical timing.
"""
import json,os,re,subprocess,tempfile,time
from pathlib import Path
from .verified_region import Unsupported
from .verified_rtl import digest,sat_verify
from .verified_rtl_ice40 import PRIMITIVES,proof_library,_bundled_sha,_check_bundled_library
from .verified_rtl_opt import candidates

MODE='glyph_ice40_load_portfolio_v1'
OBJECTIVES=('lut','ff','carry')
MAX_ARTIFACT=64*1024**2

def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)

def source_proof(yosys,rtl,ref,cert):
    if cert.get('mode')=='glyph_boolean_rtl_source_bdd_v1':
        from .verified_rtl_bdd_equiv import prove
        return prove(yosys,rtl,cert)
    return sat_verify(yosys,rtl,ref)

def verify_mapped(yosys,cells,net,ref,cert):
    y=str(Path(yosys).resolve());lib,stamp=proof_library(cells)
    _check_bundled_library(y,stamp)
    if re.findall(r'(?m)^\s*module\s+(\w+)',net)!=['glyph_clocked']:
        raise Unsupported('full-load mapping must have single mapped top')
    if re.search(r'\b(?:always(?:_ff|_comb|_latch)?|initial|function|task)\b',net):
        raise Unsupported('unexpected behavioral logic in mapped RTL')
    with tempfile.TemporaryDirectory(prefix='glyph-load-map-proof-') as d:
        q=Path(d);(q/'cells.sv').write_text(lib);(q/'mapped.v').write_text(net)
        cmd='read_verilog -sv -lib cells.sv; read_verilog -sv mapped.v; hierarchy -check -top glyph_clocked; write_json design.json'
        r=subprocess.run([y,'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,timeout=120)
        if r.returncode:raise Unsupported('full-load mapped structure: '+r.stderr[-1200:])
        m=json.loads((q/'design.json').read_text())['modules']['glyph_clocked']
    sw,iw=cert['state_width'],cert['input_width']
    expected={'clk':('input',1),'load':('input',1),'initial_state':('input',sw),'inputs':('input',iw),'state':('output',sw)}
    actual={k:(v['direction'],len(v['bits'])) for k,v in m['ports'].items()}
    if actual!=expected:raise Unsupported('mapped interface differs from source')
    clk=m['ports']['clk']['bits'];counts={}
    for cell in m['cells'].values():
        k=cell['type'];counts[k]=counts.get(k,0)+1
        if k not in (*PRIMITIVES,'$scopeinfo'):raise Unsupported('nonprimitive mapped cell')
        if k.startswith('SB_DFF') and cell['connections'].get('C')!=clk:
            raise Unsupported('register uses a non-source clock')
    if cert.get('mode')=='glyph_boolean_rtl_source_bdd_v1':
        from .verified_rtl_bdd_equiv import prove
        proof=prove(y,lib+'\n'+net,cert)
    else:proof=sat_verify(y,lib+'\n'+net,ref,combinational=False)
    return {'lut4':counts.get('SB_LUT4',0),'flip_flops':sum(v for k,v in counts.items() if k.startswith('SB_DFF')),
            'carry':counts.get('SB_CARRY',0),'actual_netlist_sha256':digest(net),
            'primitive_library':stamp,'mapped_cell_types':counts,'netlist_proof':proof}

def synth(yosys,cells,rtl,ref,cert):
    y=str(Path(yosys).resolve());_,stamp=proof_library(cells)
    proof=source_proof(y,rtl,ref,cert)
    with tempfile.TemporaryDirectory(prefix='glyph-load-map-') as d:
        q=Path(d);(q/'impl.sv').write_text(rtl)
        cmd='read_verilog -sv impl.sv; synth_ice40 -top glyph_clocked -nobram; write_verilog -noattr netlist.v'
        t=time.perf_counter()
        r=subprocess.run([y,'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,timeout=120,
                         env={**os.environ,'PATH':str(Path(y).parent)+os.pathsep+os.environ['PATH']})
        elapsed=(time.perf_counter()-t)*1000
        if r.returncode:raise Unsupported('full-load actual synthesis: '+(r.stderr+r.stdout)[-1200:])
        if _bundled_sha(r.stdout)!=stamp['source_sha256']:raise Unsupported('synthesis and proof library mismatch')
        net=(q/'netlist.v').read_text()
    result=verify_mapped(y,cells,net,ref,cert)
    result.update(synthesis_ms=elapsed,source_proof=proof,source_certificate_sha256=digest(canonical(cert)))
    return net,result

def entry(label,z):
    return {'strategy':label,**{k:z[k] for k in ('lut4','flip_flops','carry','actual_netlist_sha256','source_certificate_sha256')},
            'source_and_mapped_proof':True}

def rank(row,objective):
    orders={'lut':('lut4','flip_flops','carry'),'ff':('flip_flops','lut4','carry'),'carry':('carry','lut4','flip_flops')}
    if objective not in orders:raise ValueError('load fabric resource objective')
    return (*(row[k] for k in orders[objective]),row['strategy'])

def manifest(rows,rejected,objective):
    return {'mode':MODE,'objective':objective,'source_precluded':rejected,
            'accepted':rows,'selected':min(rows,key=lambda row:rank(row,objective))['strategy'],
            'scope':'actual mapped LUT/FF/carry counts; no physical timing, area or power guarantee'}

def write_json(path,x):
    path.write_text(json.dumps(x,indent=2,allow_nan=False)+'\n')

def run(model,function,yosys,cells,objective,out):
    # No silent map failure; abort before exposing any completed portfolio.
    opts,rejected=candidates(model,function)
    if not opts:raise Unsupported('no source candidates')
    rows=[]
    for label,(rtl,ref,cert) in opts.items():
        net,z=synth(yosys,cells,rtl,ref,cert)
        d=out/label;d.mkdir()
        for name,data in [('impl.sv',rtl),('ref.sv',ref),('netlist.v',net)]: (d/name).write_text(data)
        write_json(d/'certificate.json',cert);write_json(d/'result.json',z);rows.append(entry(label,z))
    report={**manifest(rows,rejected,objective),'function':function}
    write_json(out/'portfolio.json',report)
    return report

def read(path):
    if path.stat().st_size>MAX_ARTIFACT:raise Unsupported('load fabric artifact size')
    return path.read_text()

def verify(model,yosys,cells,out):
    from .verified_sim_cli import strict_json
    stored=strict_json(read(out/'portfolio.json'))
    if type(stored)!=dict or stored.get('mode')!=MODE or type(stored.get('function'))!=str:
        raise Unsupported('load fabric manifest format')
    opts,rejected=candidates(model,stored['function']);rows=[]
    # Require every deterministic source candidate, never trust an omitted
    # candidate or a stored counter, netlist hash, proof flag, or ranking.
    for label,(rtl,ref,cert) in opts.items():
        d=out/label
        if read(d/'impl.sv')!=rtl or read(d/'ref.sv')!=ref or canonical(strict_json(read(d/'certificate.json')))!=canonical(cert):
            raise Unsupported('load fabric regenerated source mismatch')
        net=read(d/'netlist.v')
        source_proof(yosys,rtl,ref,cert)
        z=verify_mapped(yosys,cells,net,ref,cert)
        z['source_certificate_sha256']=digest(canonical(cert))
        rows.append(entry(label,z))
    expected={**manifest(rows,rejected,stored.get('objective')),'function':stored['function']}
    if canonical(stored)!=canonical(expected):raise Unsupported('load fabric actual proof/count/rank mismatch')
    return expected
