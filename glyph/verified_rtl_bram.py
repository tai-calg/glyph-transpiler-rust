"""Proof-qualified *virtual* iCE40 block memory, bounded 8-bit mode.

A block hint and no-rw-check attribute are admitted only when the exact
qualified source residuals rule out simultaneous read/write to the same
logical word. The actual mapped SB_RAM40_4K address/data aliases determine
the memory relation, not a guessed primitive layout. Independent SAT uses
the actual bundled functional model with initialization removed and
proof-only visibility of the used physical storage bits.
"""
from pathlib import Path
import json,os,re,subprocess,tempfile,time
from .verified_region import Unsupported
from .verified_rtl import digest
from .verified_rtl_compact import literal
from .verified_rtl_reset import sat_reset
from .verified_rtl_observed import projected_rtl,projected_reference,observe_indices,_verify_ports
from .verified_rtl_ice40 import PRIMITIVES,proof_library,_check_bundled_library,_bundled_sha


def versioned_packing_bit(w):
    """Choose source-qualified nonconflicting word pairs for mode1 rows.

    Two slots of the same logical word must remain on separate physical
    rows; any two *different* words that may read/write concurrently are
    conservatively treated as conflicting for every version combination.
    Pack word pairs differing in precisely one address bit only when
    the corresponding directed write/read masks never overlap. The actual
    primitive collision proof still gates acceptance after mapping.
    """
    depth=w['depth'];aw=w['address_width']
    writes=[int(x['write_enable_qualified_mask'],16) for x in w['words']]
    reads=[int(x['read_enable_qualified_mask'],16) for x in w['reads']]
    if len(writes)!=depth or len(reads)!=depth:raise Unsupported('versioned conflict mask shape')
    for k in range(aw):
        bit=1<<k
        if all(not (writes[i]&reads[i^bit]) for i in range(depth) if i^bit<depth):return k
    raise Unsupported('no source-qualified versioned packing bit')


def _swap_slot_bit(index,k):
    # canonical index = logical word*2+version; exchange bit0 with word bit k.
    bit=k+1
    return index ^ (((index^(index>>bit))&1)*((1<<bit)|1))


def block_rtl(cert,rtl,contract,*,proof=False,layout="packed"):
    if layout not in ("packed","row","versioned-row","versioned-packed","masked-packed","masked-row"):raise Unsupported("unknown block storage layout")
    w=cert.get('memory_witness')
    masked=layout in ('masked-packed','masked-row')
    expected_mode='qualified_lane_masked_read_first_v1' if masked else 'qualified_single_bank_read_first_v1'
    if not w or w.get('mode')!=expected_mode or w['width']!=8 or not 2<=w['depth']<=256:
        raise Unsupported('block memory proof supports one 8-bit bank, 2..256 words')
    versioned=layout in ('versioned-row','versioned-packed')
    if layout=='versioned-row' and w['depth']>128:raise Unsupported('versioned block memory capacity')
    if not versioned and any(int(x['write_enable_qualified_mask'],16)&int(y['read_enable_qualified_mask'],16)
           for x,y in zip(w['words'],w['reads'])):
        raise Unsupported('block memory no-rw-check rejected: source same-word collision possible')
    source=projected_rtl(cert,rtl,contract,proof=proof)
    if layout in ('row','masked-row'):
        # Place logical word i at physical-array index 2*i. This is only
        # a candidate layout: synthesis may compress it, so derive and
        # verify the actual primitive mapping afterwards.
        source,n=re.subn(r'(?m)^(logic \[7:0\] mem_words \[0:)'+str(w['depth']-1)+r'(\];)',
                          lambda m:m[1]+str(2*w['depth']-1)+m[2],source)
        if n!=1:raise Unsupported('row-spaced memory declaration layout')
        source,n=re.subn(r'mem_words\[(\d+)\]',lambda m:'mem_words['+str(2*int(m[1]))+']',source)
        if n!=w['depth']*w['width']:raise Unsupported('row-spaced full-state binding layout')
        for port in ('mem_write_address','mem_read_port_address'):
            needle='mem_words['+port+']'
            if source.count(needle)!=(w['width'] if masked and port=='mem_write_address' else 1):raise Unsupported('row-spaced memory address layout')
            source=source.replace(needle,'mem_words[{'+port+",1'b0}]")
    if versioned:
        # Two rows (or pairwise nonconflicting packed slots) per logical word. The active version bit defines the
        # logical storage; write the inactive slot and flip that word's
        # bit simultaneously. No initialization of active or inactive
        # slots/versions is required by the equal-logical-data contract.
        depth=w['depth'];aw=w['address_width'];packing=versioned_packing_bit(w) if layout=='versioned-packed' else None
        # For non-power-of-two words, allow encoded holes if swapping
        # bits creates gaps. The real mapped relation still covers used slots.
        address_limit=(1<<(aw+1))-1 if packing is not None else 4*depth-1
        index=lambda i,v:_swap_slot_bit(2*i+v,packing) if packing is not None else 4*i+2*v
        source,n=re.subn(r'(?m)^(logic \[7:0\] mem_words \[0:)'+str(depth-1)+r'(\];)',
                          lambda m:m[1]+str(address_limit)+m[2]+f'\nlogic [{depth-1}:0] mem_version;',source)
        if n!=1:raise Unsupported('versioned memory declaration layout')
        source,n=re.subn(r'mem_words\[(\d+)\]\[(\d+)\]',
                          lambda m:f'(mem_version[{m[1]}] ? mem_words[{index(int(m[1]),1)}][{m[2]}] : mem_words[{index(int(m[1]),0)}][{m[2]}])',source)
        if n!=depth*w['width']:raise Unsupported('versioned full-state binding layout')
        write='if(mem_write_enable) mem_words[mem_write_address]<=mem_payload;'
        read='if(mem_read_port_enable) mem_read<=mem_words[mem_read_port_address];'
        if source.count(write)!=1 or source.count(read)!=1:raise Unsupported('versioned memory port layout')
        def address(name):
            if packing is None:return '{'+name+",1'b0}"
            order=list(range(aw+1));order[0],order[packing+1]=order[packing+1],order[0]
            return '{'+','.join(f'{name}[{i}]' for i in reversed(order))+'}'
        source=source.replace(write,f"if(mem_write_enable) begin\n    mem_words[{address('mem_versioned_write_address')}]<=mem_payload;\n    mem_version[mem_write_address]<=!mem_version[mem_write_address];\n  end")
        source=source.replace(read,f"if(mem_read_port_enable) mem_read<=mem_words[{address('mem_versioned_read_address')}];")
        marker='always_ff @(posedge clk) begin\n  compact_root<='
        if source.count(marker)!=1:raise Unsupported('versioned clock process layout')
        source=source.replace(marker,f'wire [{aw}:0] mem_versioned_write_address={{mem_write_address,!mem_version[mem_write_address]}};\n'
                              f'wire [{aw}:0] mem_versioned_read_address={{mem_read_port_address,mem_version[mem_read_port_address]}};\n'+marker)
    out,n=re.subn(r'(?m)^(logic \[7:0\] mem_words \[0:\d+\];)',
                  r'(* ram_style = "block", no_rw_check *) \1',source)
    if n!=1:raise Unsupported('block memory declaration layout')
    return out


def _structure(yosys,cells,netlist):
    _,stamp=proof_library(cells);_check_bundled_library(yosys,stamp)
    y=str(Path(yosys).resolve())
    with tempfile.TemporaryDirectory(prefix='glyph-bram-structure-') as d:
        q=Path(d);(q/'mapped.v').write_text(netlist)
        cmd='read_verilog -lib +/ice40/cells_sim.v; read_verilog -sv mapped.v; hierarchy -check -top glyph_observed; proc; write_json design.json'
        r=subprocess.run([y,'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,timeout=120)
        if r.returncode or _bundled_sha(r.stdout)!=stamp['source_sha256']:raise Unsupported('block memory structural parse/library mismatch')
        return json.loads((q/'design.json').read_text())['modules']['glyph_observed']


def derive_relation(yosys,cells,netlist,cert,contract,*,layout="packed"):
    versioned=layout in ("versioned-row","versioned-packed")
    masked=layout in ("masked-packed","masked-row")
    if re.findall(r'(?m)^\s*module\s+(\w+)',netlist)!=['glyph_observed']:
        raise Unsupported('actual block netlist top only')
    b=cert['base_certificate'];sw,iw=b['state_width'],b['input_width'];w=cert['memory_witness'];depth=w['depth'];width=w['width'];k=cert['root_compact_width']
    if width!=8 or not 2<=depth<=(128 if layout=="versioned-row" else 256):raise Unsupported('block memory bound')
    if masked and (w.get('mode')!='qualified_lane_masked_read_first_v1' or any(int(x['write_enable_qualified_mask'],16)&int(y['read_enable_qualified_mask'],16) for x,y in zip(w['words'],w['reads']))):
        raise Unsupported('masked block memory requires source logical collision freedom')
    logical_depth=depth
    if versioned:depth*=2
    m=_structure(yosys,cells,netlist);_verify_ports(m,sw,iw,len(observe_indices(cert,contract)))
    clk=m['ports']['clk']['bits'];drivers={};banks=[]
    for p in m['ports'].values():
        if p['direction']=='input':
            for i in p['bits']:
                if type(i) is int:drivers[i]=drivers.get(i,0)+1
    for name,c in m['cells'].items():
        t=c['type'];ports=c['connections']
        if t not in (*PRIMITIVES,'SB_RAM40_4K','$scopeinfo'):raise Unsupported('unqualified block netlist primitive '+t)
        if t.startswith('SB_DFF') and ports.get('C')!=clk:raise Unsupported('block netlist FF clock mismatch')
        if t=='SB_RAM40_4K':
            if ports.get('RCLK')!=clk or ports.get('WCLK')!=clk:raise Unsupported('block ports must share source positive-edge clock')
            banks.append((name,c))
        for name,bits in ports.items():
            if c['port_directions'].get(name)=='output':
                for i in bits:
                    if type(i) is int:drivers[i]=drivers.get(i,0)+1
    if len(banks)!=1:raise Unsupported('one actual SB_RAM40_4K required')
    bank,c=banks[0];p=c['parameters'];conn=c['connections']
    allowed_modes=(p.get('READ_MODE') in ('00','01') and p.get('WRITE_MODE')=='00') if masked else (p.get('READ_MODE')=='01' and p.get('WRITE_MODE')=='01')
    if not allowed_modes or p.get('INIT_FILE','') not in ('','0',' '):
        raise Unsupported('block memory requires qualified mode pair and no init file')
    def driven(name,width,distinct=False):
        v=m['netnames'].get(name)
        if v is None or len(v['bits'])!=width:raise Unsupported('block relation signal missing '+name)
        bits=v['bits']
        if any(type(x) is int and drivers.get(x)!=1 or type(x) is not int and x not in ('0','1') for x in bits):
            raise Unsupported('block relation signal unknown '+name)
        if distinct and (any(type(x) is not int for x in bits) or len(set(bits))!=len(bits)):
            raise Unsupported('block relation signal not independent aliases '+name)
        return bits
    driven('u.compact_root',k);driven('u.mem_read',width)
    if masked:
        # Mode0 writes use dynamic lane MASK; the logical write address
        # may disappear into mask decoding. Derive storage from actual
        # read-address/read-data aliases instead, prove all write effects
        # against source with actual primitive's dynamic MASK behavior.
        addr=driven('u.mem_read_port_address',w['address_width'],True)
        payload=driven('u.mem_read',width,True)
        wa=conn['RADDR'];wd=conn['RDATA']
        readmode=int(p['READ_MODE'],2)
        if len(conn.get('MASK',[]))!=16 or any(type(x) is int and drivers.get(x)!=1 or type(x) is not int and x not in ('0','1') for x in conn['MASK']):
            raise Unsupported('masked primitive MASK not fully driven')
    else:
        addr=driven('u.mem_write_address',w['address_width'],True)
        payload=driven('u.mem_payload',width,True)
        wa=conn['WADDR'];wd=conn['WDATA'];readmode=1
    if versioned:
        driven('u.mem_version',logical_depth,True)
        # ABC may absorb the version selector into an enabled address
        # LUT and leave the pre-map named wire undriven. Derive the two
        # slot coordinates from the ONE actual additional driven write
        # address bit, never from the dead alias. Its correspondence to
        # the active version bit must be proved by actual transition SAT.
        extra={x for x in wa if type(x) is int and x not in addr}
        if len(extra)!=1 or any(drivers.get(x)!=1 for x in extra):
            raise Unsupported('actual version slot address is not a uniquely driven alias')
        slot=next(iter(extra));addr=[slot,*addr]
    if len(wa)!=11 or len(wd)!=16:raise Unsupported('block primitive port width')
    if any(x not in ('0','1') and x not in addr for x in wa):raise Unsupported('block write address not a direct logical alias encoding')
    lanes=[]
    for bit in payload:
        choices=[j for j in range(0,16,2 if readmode==1 else 1) if wd[j]==bit]
        if len(choices)!=1:raise Unsupported('block write data lane not unique')
        lanes.append(choices[0])
    locations=[]
    for wi in range(depth):
        a=sum((int(x) if x in ('0','1') else (wi>>addr.index(x))&1)<<j for j,x in enumerate(wa))
        if a>=(512 if readmode==1 else 256):raise Unsupported('block address outside mode range')
        row=a&255;sub=((a>>8)&1) if readmode==1 else 0
        locations.extend((row,j+sub) for j in lanes)
    if len(set(locations))!=depth*width:raise Unsupported('logical memory aliases physical storage bits')
    # A relation derived from actual aliases is still a hypothesis until
    # the actual model + mapped netlist source induction succeeds.
    result={'mode':'actual_bram_masked_read_derived_relation_v1' if masked else ('actual_bram_mode1_versioned_storage_relation_v1' if versioned else 'actual_bram_mode1_storage_relation_v1'),
            'bank':bank,'depth':depth,'width':width,'locations':locations,
            'write_address_bits':[str(x) for x in wa],'payload_lane_ports':lanes,
            'same_source_clock':True,'mapped_netlist_sha256':digest(netlist)}
    if masked:
        result.pop('write_address_bits');result.pop('payload_lane_ports')
        result.update(read_address_bits=[str(x) for x in wa],read_data_lane_ports=lanes,read_mode=readmode,write_mode=0,actual_mask_bits=[str(x) for x in conn['MASK']])
    if versioned:result.update(logical_depth=logical_depth,version_signal='u.mem_version',slot_order='logical_index*2+version',actual_slot_address_bit=str(slot))
    return result


def _instrument(cells,netlist,cert,relation):
    lib,stamp=proof_library(cells)
    text=Path(cells).read_text()
    match=re.search(r'(?ms)^module SB_RAM40_4K\s*\(.*?^endmodule\s*$',text)
    if not match:raise Unsupported('actual block primitive model absent')
    orig=match[0];q=orig.index('\tinitial begin');end=orig.index('\n\n\talways @(posedge WCLK)',q)
    if orig[q:end].count('$readmemh')!=1:raise Unsupported('unexpected block initialization structure')
    ram=orig[:q]+orig[end:]
    if re.search(r'(?m)^\s*initial\b',ram):raise Unsupported('other block initialization')
    width=len(relation['locations']);end=ram.index('\n);')
    ram=ram[:end]+f',\n  output [{width-1}:0] proof_storage, output proof_collision, output proof_row_collision'+ram[end:]
    add='\n'.join(f'assign proof_storage[{i}]=memory[{a}][{b}];' for i,(a,b) in enumerate(relation['locations']))
    if relation['mode']=='actual_bram_masked_read_derived_relation_v1':
        add+='\nassign proof_collision=WE && WCLKE && RE && RCLKE && (WADDR[7:0]==RADDR[7:0]) && (|(~(WMASK_I | RMASK_I)));\n'
    else:add+='\nassign proof_collision=WE && WCLKE && RE && RCLKE && (WADDR[8:0]==RADDR[8:0]);\n'
    add+='assign proof_row_collision=WE && WCLKE && RE && RCLKE && (WADDR[7:0]==RADDR[7:0]);\n'
    ram=ram.replace('endmodule',add+'endmodule',1)
    bank=relation['bank'];identifier='\\'+bank if '.' in bank else bank
    expression=r'(?ms)(^\s*SB_RAM40_4K\s*#\s*\(.*?\)\s+'+re.escape(identifier)+r'\s*\()(.*?)(\n\s*\);)'
    def append(m):
        return m[1]+m[2]+',\n    .proof_storage(bram_storage),\n    .proof_collision(proof_collision),\n    .proof_row_collision(proof_row_collision)'+m[3]
    altered,n=re.subn(expression,append,netlist,count=1)
    if n!=1 or altered.count('endmodule')!=1:raise Unsupported('block actual instance instrumentation failed')
    b=cert['base_certificate'];sw=b['state_width'];w=cert['memory_witness'];k=cert['root_compact_width'];nw=cert['root_original_width']
    pos=[tuple(x) for x in b['state_leaves']];root_pos=[pos.index((cert['root'],f)) for f in cert['root_fields']]
    mapping={}
    versioned=relation['mode']=='actual_bram_mode1_versioned_storage_relation_v1'
    for wi,word in enumerate(w['words']):
        for lane,j in enumerate(word['state_bits']):
            if versioned:
                first=(2*wi)*w['width']+lane;second=first+w['width']
                mapping[j]=f'(\\u.mem_version [{wi}] ? bram_storage[{second}] : bram_storage[{first}])'
            else:mapping[j]=f'bram_storage[{wi*w["width"]+lane}]'
    for lane,j in enumerate(w['read_output_bits']):mapping[j]=f'\\u.mem_read [{lane}]'
    for lane,j in enumerate(root_pos):mapping[j]=f'witness_root[{lane}]'
    if set(mapping)!=set(range(sw)):raise Unsupported('block full relation coverage')
    table=dict(cert['decoder']);body='\n'.join(f'    {literal(k,i)}: witness_decode={literal(nw,v)};' for i,v in sorted(table.items()))
    member=' || '.join(f'(\\u.compact_root =={literal(k,i)})' for i in sorted(table))
    proof=f'''
  output [{sw-1}:0] proof_state;
  output proof_code_valid,proof_collision,proof_row_collision;
  wire [{width-1}:0] bram_storage;
  function automatic [{nw-1}:0] witness_decode(input [{k-1}:0] v);
    case(v)
{body}
      default: witness_decode={nw}'d0;
    endcase
  endfunction
  wire [{nw-1}:0] witness_root=witness_decode(\\u.compact_root );
  assign proof_code_valid={member};
'''+''.join(f'  assign proof_state[{j}]={mapping[j]};\n' for j in range(sw))
    altered,n=re.subn(r'(?m)^(module glyph_observed\([^;]*)(\);)',
                       r'\1, proof_state, proof_code_valid, proof_collision, proof_row_collision\2',altered,count=1)
    if n!=1:raise Unsupported('block proof top ports')
    altered=altered.replace('endmodule',proof+'endmodule',1)
    return lib+'\n'+ram+'\n'+altered,{**stamp,'block_model_sha256':digest(orig),'instrumented_block_model_sha256':digest(ram),
        'initialization_abstraction':'only DFF power-up and BRAM initial block removed; arbitrary prior Boolean storage relation'}


def bram_reference(cert,source_ref,contract):
    ref=projected_reference(cert,source_ref,contract)
    ref=ref.replace('output wire mismatch,valid_code,equal_data,sync,expected_valid);',
                    'output wire mismatch,valid_code,equal_data,sync,expected_valid,collision,row_collision);')
    ref=ref.replace('.proof_state(actual),.proof_code_valid(relation_valid));',
                    '.proof_state(actual),.proof_code_valid(relation_valid),.proof_collision(collision),.proof_row_collision(row_collision));')
    return ref


def prove_bram(yosys,cells,netlist,cert,source_ref,contract,*,layout="packed"):
    versioned=layout in ("versioned-row","versioned-packed")
    masked=layout in ("masked-packed","masked-row")
    relation=derive_relation(yosys,cells,netlist,cert,contract,layout=layout)
    instr,stamp=_instrument(cells,netlist,cert,relation)
    ref=bram_reference(cert,source_ref,contract);mode=cert['initial_data']
    # Flatten/constant-propagate before memory_map to avoid expanding all
    # 4096 physical storage bits and unneeded high-address logic. Prepare
    # exact proof miter once, then independent SAT obligations.
    y=str(Path(yosys).resolve())
    with tempfile.TemporaryDirectory(prefix='glyph-bram-proof-') as d:
        q=Path(d);(q/'impl.sv').write_text(instr);(q/'ref.sv').write_text(ref)
        cmd='read_verilog -sv impl.sv ref.sv; hierarchy -check -top glyph_reset_miter; proc; flatten; opt -keepdc; memory_map -keepdc; opt -keepdc; opt_clean -purge; write_rtlil proof.il'
        t=time.perf_counter();r=subprocess.run([y,'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,timeout=120)
        prep=(time.perf_counter()-t)*1000
        if r.returncode:raise Unsupported('block proof preparation: '+(r.stderr+r.stdout)[-2000:])
        proofhash=digest((q/'proof.il').read_text());results=[]
        base='-set-at 1 sync 1'+(' -set-at 1 equal_data 1' if mode=='equal-data' else '')
        prior='-set-at 1 mismatch 0 -set-at 1 valid_code 1 -set-at 1 expected_valid 1'
        def run(name,opts,expected='SAT proof finished - no model found: SUCCESS!',allow_counterexample=False):
            t=time.perf_counter()
            r=subprocess.run([y,'-Q','-T','-p','read_rtlil proof.il; sat '+opts+' -show-inputs -show-outputs'],
                             cwd=d,capture_output=True,text=True,timeout=120)
            elapsed=(time.perf_counter()-t)*1000
            if r.returncode==0 and expected in r.stdout:
                return {'case':name,'proved':True,'elapsed_ms':elapsed}
            if allow_counterexample and ('model found: FAIL!' in r.stdout or 'SAT proof finished - model found: FAIL' in r.stdout):
                return {'case':name,'proved':False,'counterexample':True,'elapsed_ms':elapsed}
            raise Unsupported('block proof '+name+' failed: '+(r.stderr+r.stdout)[-2000:])
        results.append(run('base_witness','-seq 1 '+base,'SAT solving finished - model found:'))
        results.append(run('base','-verify -seq 2 '+base+' -prove-skip 1 -prove mismatch 0 -prove valid_code 1 -prove expected_valid 1'))
        results.append(run('induction','-verify -seq 2 '+prior+' -prove-skip 1 -prove mismatch 0 -prove valid_code 1 -prove expected_valid 1'))
        # Crucially collision predicates are NOT in mismatch or assumed
        # in the induction hypotheses. Prove them for arbitrary requests
        # from all equal qualified states, and all qualifying reset edges.
        results.append(run('physical_bit_collision_reset' if masked else ('physical_slot_collision_reset' if versioned else 'logical_collision_reset'),'-verify -seq 1 '+base+' -prove collision 0'))
        results.append(run('physical_bit_collision_qualified' if masked else ('physical_slot_collision_qualified' if versioned else 'logical_collision_qualified'),'-verify -seq 1 '+prior+' -prove collision 0'))
        results.append(run('physical_row_collision_reset','-seq 1 '+base+' -prove row_collision 0',allow_counterexample=True))
        results.append(run('physical_row_collision_qualified','-seq 1 '+prior+' -prove row_collision 0',allow_counterexample=True))
    collision={'physical_slot_collision_free':True,'source_logical_collision_possible':any(
        int(x['write_enable_qualified_mask'],16)&int(y['read_enable_qualified_mask'],16)
        for x,y in zip(cert['memory_witness']['words'],cert['memory_witness']['reads']))} if versioned else {'logical_same_word_collision_free':True}
    if masked:collision={'physical_bit_collision_free':True,'logical_same_word_collision_free':True}
    return {'proved':True,**collision,
            'physical_row_collision_free':all(x['proved'] for x in results if x['case'].startswith('physical_row')),
            'cases':results,'preparation_ms':prep,'proof_miter_sha256':proofhash,
            'instrumented_model_sha256':digest(instr),'reference_sha256':digest(ref),'relation':relation,
            'primitive_library':stamp,'scope':'functional actual block primitive model; complete internal relation and observed outputs; no silicon behavior or timing claim'}


def require_row_layout(proof):
    r=proof['relation'];depth,width=r['depth'],r['width'];locations=r['locations']
    if len(locations)!=depth*width:raise Unsupported('row-spaced storage relation width')
    rows=[{x[0] for x in locations[i*width:(i+1)*width]} for i in range(depth)]
    if any(len(q)!=1 for q in rows) or len(set.union(*rows))!=depth or not proof['physical_row_collision_free']:
        raise Unsupported('actual row-spaced primitive placement/collision proof failed')


def require_versioned_packed(proof,cert):
    # Source graph chooses a conservative candidate; actual mapping need
    # not put all proposed pairs in one row, but must be conflict-free.
    versioned_packing_bit(cert['memory_witness'])
    if not (proof.get('physical_slot_collision_free') and proof.get('physical_row_collision_free')):
        raise Unsupported('actual versioned packed collision proof failed')
    r=proof['relation'];depth=r['depth'];width=r['width'];rows=[{x[0] for x in r['locations'][i*width:(i+1)*width]} for i in range(depth)]
    if any(len(q)!=1 for q in rows) or len(set.union(*rows))>=depth:
        raise Unsupported('versioned packed layout did not retain actual row sharing')


def synth_bram(yosys,cells,cert,rtl,ref,contract,*,layout='packed'):
    y=str(Path(yosys).resolve());_,stamp=proof_library(cells)
    source=block_rtl(cert,rtl,contract,layout=layout);proof=block_rtl(cert,rtl,contract,proof=True,layout=layout)
    rp=sat_reset(y,proof,projected_reference(cert,ref,contract),cert['initial_data'])
    with tempfile.TemporaryDirectory(prefix='glyph-bram-map-') as d:
        q=Path(d);(q/'impl.sv').write_text(source)
        cmd='read_verilog -sv impl.sv; synth_ice40 -top glyph_observed; tee -o stat.json stat -json; write_verilog -noattr netlist.v'
        env=dict(os.environ);env['PATH']=str(Path(y).parent)+os.pathsep+env.get('PATH','')
        t=time.perf_counter();r=subprocess.run([y,'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,env=env,timeout=120)
        ms=(time.perf_counter()-t)*1000
        if r.returncode or _bundled_sha(r.stdout)!=stamp['source_sha256']:raise Unsupported('actual block map failure/library mismatch: '+r.stderr[-1500:])
        stats=json.loads((q/'stat.json').read_text())['design'];net=(q/'netlist.v').read_text()
    p=prove_bram(y,cells,net,cert,ref,contract,layout=layout);by=stats['num_cells_by_type']
    if layout in ('row','versioned-row','masked-row'):require_row_layout(p)
    if layout=='versioned-packed':require_versioned_packed(p,cert)
    fabric={'packed':'ice40-bram','row':'ice40-bram-row','versioned-row':'ice40-bram-versioned-row','versioned-packed':'ice40-bram-versioned-packed','masked-packed':'ice40-bram-masked-packed','masked-row':'ice40-bram-masked-row'}[layout]
    return source,net,bram_reference(cert,ref,contract),{'fabric':fabric,'stats':stats,'mapping_ms':ms,'rtl_proof':rp,'netlist_proof':p,
        'lut4':by.get('SB_LUT4',0),'flip_flops':sum(v for n,v in by.items() if n.startswith('SB_DFF')),
        'carry':by.get('SB_CARRY',0),'bram':by.get('SB_RAM40_4K',0)}
