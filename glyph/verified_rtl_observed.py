"""Explicit projected hardware interface, with recovered state witness.

Only for a source-certified memory-array or memory-banks candidate. Projected ports are
not silently chosen by the compiler. Prove full-state relation and actual
observed outputs after reset; mapped proof reconstructs the hidden state
from the *actual* mapped root code and named memory/read register bits.
If the mapping removes required witness nets, qualification fails. The
proof-only ports are appended after mapping, never part of area counts.
Currently generic logic or iCE40 LUT/FF/carry (no BRAM).
"""
from pathlib import Path
import json,os,re,subprocess,tempfile,time
from .verified_region import Unsupported
from .verified_rtl import digest
from .verified_rtl_compact import concat_slice,literal
from .verified_rtl_reset import sat_reset,verify_reset
from .verified_rtl_ice40 import PRIMITIVES,proof_library,_check_bundled_library,_bundled_sha

FABRICS=('generic','ice40')


def observe_indices(cert,contract):
    if type(contract) is not dict or set(contract)!={'fields'} or type(contract['fields']) is not list:
        raise Unsupported('explicit observation field list required')
    b=cert['base_certificate'];leaves=[tuple(x) for x in b['state_leaves']]
    fields=contract['fields']
    if not fields or len(fields)>len(leaves):raise Unsupported('observation width')
    if any(type(l) is not list or not l or any(type(x) is not str for x in l) for l in fields):
        raise Unsupported('observation leaves must be exact source paths')
    paths=[tuple(l) for l in fields]
    if len(set(paths))!=len(paths) or any(l not in leaves for l in paths):raise Unsupported('duplicate or unknown observation leaf')
    return tuple(leaves.index(p) for p in paths)


def projected_rtl(cert,rtl,contract,*,proof=False):
    if cert.get('datapath_strategy') not in ('memory-array','memory-banks','memory-masked') or not cert.get('memory_witness'):
        raise Unsupported('observed target requires source-certified memory array')
    b=cert['base_certificate'];sw,iw=b['state_width'],b['input_width']
    obs=observe_indices(cert,contract);ow=len(obs)
    ports=(f', output wire [{sw-1}:0] proof_state, output wire proof_code_valid' if proof else '')
    extra=('  assign proof_state=full_state;\n  assign proof_code_valid=valid_code;\n' if proof else '')
    return rtl+f'''
module glyph_observed(input wire clk, input wire [{iw-1}:0] inputs,
                      output wire [{ow-1}:0] observed, output wire valid_code{ports});
  wire [{sw-1}:0] full_state;
  glyph_clocked_compact u(.clk(clk),.inputs(inputs),.state(full_state),.valid_code(valid_code));
  assign observed={concat_slice("full_state",obs)};
{extra}endmodule
'''


def projected_reference(cert,reference,contract):
    b=cert['base_certificate'];sw,iw=b['state_width'],b['input_width']
    leaves=[tuple(x) for x in b['state_leaves']];ileaves=[tuple(x) for x in b['input_leaves']]
    pos=tuple(leaves.index((cert['root'],f)) for f in cert['root_fields'])
    others=tuple(j for j in range(sw) if j not in pos)
    ip=tuple(ileaves.index((cert['root_input_field'],f)) for f in cert['root_input_fields'])
    obs=observe_indices(cert,contract);ow=len(obs)
    from .verified_rtl_reset import _membership
    from .verified_rtl_compact import pack
    seeds=[pack(u) for u,_ in cert['synchronizing_inputs']]
    valid=[v for _,v in cert['decoder']]
    if reference.count('module glyph_reset_miter(')!=1:raise Unsupported('source reference layout')
    source=reference[:reference.index('module glyph_reset_miter(')]
    return source+f'''
module glyph_reset_miter(input wire clk, input wire [{iw-1}:0] inputs,
                        output wire mismatch,valid_code,equal_data,sync,expected_valid);
wire [{sw-1}:0] actual,expected_next;
wire [{ow-1}:0] actual_observed;
wire actual_valid,relation_valid;
reg [{sw-1}:0] expected_state;
glyph_observed impl(.clk(clk),.inputs(inputs),.observed(actual_observed),.valid_code(actual_valid),
                    .proof_state(actual),.proof_code_valid(relation_valid));
glyph_reference spec(.current_state(expected_state),.inputs(inputs),.next_state(expected_next));
always @(posedge clk) expected_state<=expected_next;
assign mismatch=(|(actual^expected_state)) || (actual_observed!={concat_slice('expected_state',obs)})
                || (actual_valid!=relation_valid);
assign valid_code=actual_valid && relation_valid;
assign equal_data=({concat_slice('actual',others)}=={concat_slice('expected_state',others)});
wire [{len(ip)-1}:0] request={concat_slice('inputs',ip)};
assign sync={_membership('request',seeds,len(ip))};
wire [{len(pos)-1}:0] expected_control={concat_slice('expected_state',pos)};
assign expected_valid={_membership('expected_control',valid,len(pos))};
endmodule
'''


def _verify_ports(m,sw,iw,ow):
    ports=m['ports']
    if set(ports)!={'clk','inputs','observed','valid_code'}:raise Unsupported('mapped practical interface port mismatch')
    for name,width,direction in [('clk',1,'input'),('inputs',iw,'input'),('observed',ow,'output'),('valid_code',1,'output')]:
        if len(ports[name]['bits'])!=width or ports[name]['direction']!=direction:raise Unsupported('mapped port width/direction')


def _mapped_structure(yosys,netlist,fabric,cells):
    with tempfile.TemporaryDirectory(prefix='glyph-observed-structure-') as d:
        q=Path(d);(q/'mapped.v').write_text(netlist);prefix=''
        if fabric=='ice40':
            lib,stamp=proof_library(cells);_check_bundled_library(yosys,stamp)
            (q/'cells.sv').write_text(lib);prefix='read_verilog -sv -lib cells.sv; '
        cmd=prefix+'read_verilog -sv mapped.v; hierarchy -check -top glyph_observed; proc; write_json design.json'
        r=subprocess.run([str(Path(yosys).resolve()),'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,timeout=120)
        if r.returncode:raise Unsupported('projected actual mapped structure: '+r.stderr[-1500:])
        return json.loads((q/'design.json').read_text())['modules']['glyph_observed']


def _clock_and_drivers(m,fabric):
    clk=m['ports']['clk']['bits'];drivers={}
    for p in m['ports'].values():
        if p['direction']=='input':
            for i in p['bits']:
                if type(i) is int:drivers[i]=drivers.get(i,0)+1
    for name,c in m['cells'].items():
        t=c['type'];ports=c['connections']
        if fabric=='ice40':
            if t not in (*PRIMITIVES,'$scopeinfo'):raise Unsupported('nonprimitive projected iCE40 cell '+t)
            if t.startswith('SB_DFF') and ports.get('C')!=clk:raise Unsupported('projected iCE40 clock mismatch')
        else:
            # Yosys re-read of generic write_verilog maps behavioral DFF
            # expressions back to $dff/q muxes. No asynchronous/latch/
            # negative clock or other unsupported sequential state.
            seq=('$dff','$dffe','$sdff','$sdffe','$sdffce')
            comb=('$and','$or','$xor','$xnor','$not','$mux','$pos','$logic_not','$logic_and','$logic_or',
                  '$reduce_and','$reduce_or','$reduce_xor','$eq','$ne','$scopeinfo')
            if t not in (*seq,*comb):raise Unsupported('unsupported projected mapped cell '+t)
            if t in seq and (ports.get('CLK')!=clk or int(c['parameters'].get('CLK_POLARITY','1'),2)!=1):
                raise Unsupported('projected generic clock mismatch')
        for name,bits in ports.items():
            if c['port_directions'].get(name)=='output':
                for i in bits:
                    if type(i) is int:drivers[i]=drivers.get(i,0)+1
    return drivers


def instrument_mapped(yosys,netlist,cert,contract,fabric,cells=None):
    """Append only proof output ports to the exact prior mapped logic."""
    if fabric not in FABRICS or (fabric=='ice40' and cells is None):raise Unsupported('projected fabric')
    if re.findall(r'(?m)^\s*module\s+(\w+)',netlist)!=['glyph_observed']:
        raise Unsupported('actual projected mapped top only')
    if 'proof_state' in netlist or 'proof_code_valid' in netlist:raise Unsupported('proof ports already present')
    m=_mapped_structure(yosys,netlist,fabric,cells);b=cert['base_certificate'];sw,iw=b['state_width'],b['input_width']
    _verify_ports(m,sw,iw,len(observe_indices(cert,contract)));drivers=_clock_and_drivers(m,fabric)
    witness=cert['memory_witness'];k=cert['root_compact_width'];root_width=cert['root_original_width']
    leaves=[tuple(x) for x in b['state_leaves']]
    root_pos=[leaves.index((cert['root'],f)) for f in cert['root_fields']]
    # Public flattened internal signals are a relation witness only if
    # each bit is still driven by the exact netlist. No keep attribute,
    # no re-synthesis with proof ports, no guessing removed state.
    wires={}
    def require(name,width):
        v=m['netnames'].get(name)
        if not v or len(v['bits'])!=width:raise Unsupported('mapped state witness missing: '+name)
        if any((type(x) is int and drivers.get(x)!=1) or (type(x) is not int and x not in ('0','1')) for x in v['bits']):
            raise Unsupported('mapped state witness undriven or unknown: '+name)
        wires[name]={'width':width,'driver_checked':True}
        return '\\'+name+' '
    code=require('u.compact_root',k)
    mapping={}
    def bind(name,indices):
        nw=require(name,len(indices))
        for j,p in enumerate(indices):
            if p in mapping:raise Unsupported('duplicate mapped state relation')
            mapping[p]=f'{nw}[{j}]'
    if witness.get('mode') in ('qualified_single_bank_read_first_v1','qualified_lane_masked_read_first_v1'):
        for wi,word in enumerate(witness['words']):
            bind(f'u.mem_words[{wi}]',word['state_bits'])
        bind('u.mem_read',witness['read_output_bits'])
    elif witness.get('mode')=='qualified_multi_bank_read_first_v1':
        for bi,bank in enumerate(witness['banks']):
            for wi,word in enumerate(bank['words']):
                bind(f'u.bank_{bi}_words[{wi}]',word['state_bits'])
            for ri,port in enumerate(bank['read_ports']):
                bind(f'u.bank_{bi}_read_{ri}',port['read_output_bits'])
    else:raise Unsupported('mapped memory witness mode')
    for j,p in enumerate(root_pos):mapping[p]=f'witness_root[{j}]'
    if set(mapping)!=set(range(sw)) or len(mapping)!=sw:raise Unsupported('mapped state reconstruction incomplete')
    table={i:v for i,v in cert['decoder']}
    body='\n'.join(f'    {literal(k,i)}: witness_decode={literal(root_width,v)};' for i,v in sorted(table.items()))
    member=' || '.join(f'({code}=={literal(k,i)})' for i in sorted(table))
    proof=f'''
  output [{sw-1}:0] proof_state;
  output proof_code_valid;
  function automatic [{root_width-1}:0] witness_decode(input [{k-1}:0] v);
    case(v)
{body}
      default: witness_decode={root_width}'d0;
    endcase
  endfunction
  wire [{root_width-1}:0] witness_root=witness_decode({code});
  assign proof_code_valid={member};
'''+''.join(f'  assign proof_state[{j}]={mapping[j]};\n' for j in range(sw))
    # Exact append to generated top, preserving all existing mapped logic.
    pattern=r'(?m)^(module glyph_observed\([^;]*)(\);)'
    altered,n=re.subn(pattern,r'\1, proof_state, proof_code_valid\2',netlist,count=1)
    if n!=1 or altered.count('endmodule')!=1:raise Unsupported('mapped port exposure format')
    altered=altered.replace('endmodule',proof+'endmodule',1)
    return altered,{'mode':'actual_mapped_state_relation_v1','mapped_netlist_sha256':digest(netlist),
                    'proof_instrumented_sha256':digest(altered),'witness_wires':wires,
                    'source_state_bits':sw,'observed_bits':len(observe_indices(cert,contract)),
                    'all_witness_bits_driven':True,'single_source_clock':True,
                    'relation':'actual compact code decoded from source certificate + actual memory words and read register'}


def prove_projected(yosys,netlist,cert,source_reference,contract,fabric,cells=None):
    proof_rtl,relation=instrument_mapped(yosys,netlist,cert,contract,fabric,cells)
    ref=projected_reference(cert,source_reference,contract)
    stamp=None
    if fabric=='ice40':
        lib,stamp=proof_library(cells);proof_rtl=lib+'\n'+proof_rtl
    p=sat_reset(yosys,proof_rtl,ref,cert['initial_data'])
    return {**p,'relation':relation,'primitive_library':stamp,
            'scope':'actual projected output equality and reconstructed full-state relation after qualified reset; no timing'}


def synth_projected(yosys,abc,cells,cert,rtl,ref,contract,fabric):
    if fabric not in FABRICS:raise ValueError('projected fabric')
    y=str(Path(yosys).resolve())
    source=projected_rtl(cert,rtl,contract);proof_rtl=projected_rtl(cert,rtl,contract,proof=True)
    proof_ref=projected_reference(cert,ref,contract)
    rp=sat_reset(y,proof_rtl,proof_ref,cert['initial_data'])
    with tempfile.TemporaryDirectory(prefix='glyph-observed-map-') as d:
        q=Path(d);(q/'impl.sv').write_text(source)
        if fabric=='generic':
            if abc is None:raise Unsupported('ABC required for generic projection')
            a=str(Path(abc).resolve())
            if not re.fullmatch(r'[A-Za-z0-9_./+\-]+',a):raise Unsupported('ABC path')
            command=f'synth -top glyph_observed -flatten -noabc; abc -exe {a} -g simple; clean'
        else:
            if cells is None:raise Unsupported('iCE40 bundled cells required')
            _,stamp=proof_library(cells);command='synth_ice40 -top glyph_observed -nobram'
        cmd='read_verilog -sv impl.sv; '+command+'; tee -o stat.json stat -json; write_verilog -noattr netlist.v'
        env=dict(os.environ);env['PATH']=str(Path(y).parent)+os.pathsep+env.get('PATH','')
        t=time.perf_counter();r=subprocess.run([y,'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,env=env,timeout=120)
        ms=(time.perf_counter()-t)*1000
        if r.returncode:raise Unsupported('projected mapping: '+(r.stderr+r.stdout)[-1500:])
        if fabric=='ice40' and _bundled_sha(r.stdout)!=stamp['source_sha256']:raise Unsupported('projected mapping primitive library mismatch')
        stats=json.loads((q/'stat.json').read_text())['design'];net=(q/'netlist.v').read_text()
    mapped=prove_projected(y,net,cert,ref,contract,fabric,cells)
    by=stats['num_cells_by_type']
    result={'fabric':fabric,'logic_cells':sum(v for n,v in by.items() if n!='$scopeinfo'),
            'stats':stats,'mapping_ms':ms,'rtl_proof':rp,'netlist_proof':mapped,
            'source_width':cert['base_certificate']['state_width'],'observed_width':len(observe_indices(cert,contract))}
    if fabric=='ice40':result.update(lut4=by.get('SB_LUT4',0),flip_flops=sum(v for n,v in by.items() if n.startswith('SB_DFF')),carry=by.get('SB_CARRY',0))
    return source,net,proof_ref,result
