"""Functional proof of virtual iCE40 LUT/FF/carry mapping.

Uses the actual Yosys bundled primitive simulation definitions. The only
change to those definitions for proofs is removal of the DFF initial
value macro: this strengthens the reset contract to arbitrary pre-edge
Boolean states rather than relying on FPGA configuration initialization.
No bitstream, placement, routing, clock timing, board or physical control.
"""
from pathlib import Path
import hashlib,json,os,re,subprocess,tempfile,time
from .verified_region import Unsupported
from .verified_rtl import digest
from .verified_rtl_reset import sat_reset

PRIMITIVES=('SB_LUT4','SB_CARRY','SB_DFF','SB_DFFE','SB_DFFSR','SB_DFFSS','SB_DFFESR','SB_DFFESS')


def proof_library(cells):
    path=Path(cells)
    if path.stat().st_size>8*1024**2:raise Unsupported('primitive library size')
    raw=path.read_bytes();text=raw.decode()
    # Match/replace one official macro, no executable logic edits.
    old='`define SB_DFF_INIT initial Q = 0;'
    if text.count(old)!=1:raise Unsupported('unexpected iCE40 DFF initialization definition')
    p=text.index('// SiliconBlue IO Cells')
    head=text[:p].replace(old,'`define SB_DFF_INIT')
    modules=[]
    for name in PRIMITIVES:
        rx=r'(?m)^module '+re.escape(name)+r'\s*\(.*?^endmodule\s*$'
        matches=list(re.finditer(rx,text,re.S|re.M))
        if len(matches)!=1:raise Unsupported(f'iCE40 primitive definition absent: {name}')
        mod=matches[0][0]
        if re.search(r'(?m)^\s*initial\b',mod):raise Unsupported('unexpected explicit primitive initialization')
        modules.append(mod)
    joined=head+'\n'.join(modules)+'\n'
    return joined,{'source_sha256':hashlib.sha256(raw).hexdigest(),'proof_library_sha256':digest(joined),
                   'allowed_primitives':list(PRIMITIVES),
                   'initialization_abstraction':'SB_DFF_INIT initial Q=0 removed; all pre-edge states arbitrary'}



def _bundled_sha(log):
    # Use the actual frontend path reported by the Yosys binary.
    matches=re.findall(r"Executing Verilog-2005 frontend: ([^\n]+/ice40/cells_sim\.v)",log)
    if not matches:raise Unsupported('Yosys bundled iCE40 library path not observed')
    return hashlib.sha256(Path(matches[0]).read_bytes()).hexdigest()

def _check_bundled_library(yosys,stamp):
    y=str(Path(yosys).resolve())
    r=subprocess.run([y,'-Q','-T','-p','read_verilog -lib +/ice40/cells_sim.v'],
                     capture_output=True,text=True,timeout=120)
    if r.returncode or _bundled_sha(r.stdout)!=stamp['source_sha256']:
        raise Unsupported('proof library differs from actual Yosys bundled iCE40 model')

def sat_ice40(yosys,cells,netlist,reference,initial_data):
    lib,stamp=proof_library(cells)
    _check_bundled_library(yosys,stamp)
    if re.findall(r'(?m)^\s*module\s+(\w+)',netlist)!=['glyph_clocked_compact']:
        raise Unsupported('iCE40 netlist must have single mapped top')
    # No sequential behavioral replacement, hidden modules or blackboxes.
    # Generated write_verilog top consists of wires, assigns and actual
    # primitive instances. SAT against the original source is independent.
    if re.search(r'\b(?:always(?:_ff|_comb|_latch)?|initial|function|task)\b',netlist):
        raise Unsupported('unexpected behavioral logic in iCE40 netlist')
    with tempfile.TemporaryDirectory(prefix='glyph-ice40-structure-') as d:
        q=Path(d);(q/'cells.sv').write_text(lib);(q/'mapped.v').write_text(netlist)
        cmd='read_verilog -sv -lib cells.sv; read_verilog -sv mapped.v; hierarchy -check -top glyph_clocked_compact; write_json design.json'
        r=subprocess.run([str(Path(yosys).resolve()),'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,timeout=120)
        if r.returncode:raise Unsupported('mapped structure validation failed: '+r.stderr[-1000:])
        m=json.loads((q/'design.json').read_text())['modules']['glyph_clocked_compact']
        clk=m['ports']['clk']['bits'];types={}
        if len(clk)!=1 or m['ports']['clk']['direction']!='input':raise Unsupported('iCE40 clock port')
        for cell in m['cells'].values():
            kind=cell['type'];types[kind]=types.get(kind,0)+1
            if kind not in (*PRIMITIVES,'$scopeinfo'):raise Unsupported('iCE40 netlist nonprimitive cell')
            if kind.startswith('SB_DFF') and cell['connections'].get('C')!=clk:
                raise Unsupported('iCE40 netlist register not driven by the source clock')
    proof=sat_reset(yosys,lib+'\n'+netlist,reference,initial_data)
    return {**proof,'actual_netlist_sha256':digest(netlist),'primitive_library':stamp,'checked_mapped_cell_types':types,'single_source_clock':True,
            'scope':'functional iCE40 LUT/positive-edge FF/carry reset and induction; no electrical timing or placement'}


def synth_ice40(yosys,cells,rtl,reference,initial_data,*,verify=True):
    y=str(Path(yosys).resolve());lib,stamp=proof_library(cells)
    with tempfile.TemporaryDirectory(prefix='glyph-ice40-') as d:
        q=Path(d);(q/'impl.sv').write_text(rtl)
        cmd=('read_verilog -sv impl.sv; synth_ice40 -top glyph_clocked_compact -nobram; '
             'tee -o stat.json stat -json; write_verilog -noattr netlist.v')
        env=dict(os.environ);env['PATH']=str(Path(y).parent)+os.pathsep+env.get('PATH','')
        t=time.perf_counter();r=subprocess.run([y,'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,env=env,timeout=120)
        elapsed=(time.perf_counter()-t)*1000
        if r.returncode:raise Unsupported('iCE40 synthesis failure: '+(r.stderr+r.stdout)[-1800:])
        if _bundled_sha(r.stdout)!=stamp['source_sha256']:raise Unsupported('synthesis and proof primitive libraries differ')
        stats=json.loads((q/'stat.json').read_text())['design'];net=(q/'netlist.v').read_text()
        by=stats['num_cells_by_type']
        if any(n not in (*PRIMITIVES,'$scopeinfo') for n in by):
            raise Unsupported('iCE40 mapping has unsupported primitive')
        result={'stats':stats,'lut4':by.get('SB_LUT4',0),'flip_flops':sum(v for n,v in by.items() if n.startswith('SB_DFF')),
                'carry':by.get('SB_CARRY',0),'raw_cells':stats['num_cells'],
                'logic_cells':sum(v for n,v in by.items() if n!='$scopeinfo'),
                'synthesis_ms':elapsed,'primitive_library':stamp,'netlist_proof':None}
        if verify:result['netlist_proof']=sat_ice40(y,cells,net,reference,initial_data)
        return net,result
