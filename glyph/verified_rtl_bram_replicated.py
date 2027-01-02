"""Actual row-spaced BRAM replicas for qualified multi-read/multi-bank stores.

Each logical array is encoded in all real copies feeding its read ports.
Equal logical data at the synchronizing edge explicitly requires coherent
copies, not a hidden initialization assumption. Induction proves coherence
and full source state, registered read outputs, and actual observations
along every qualified step. All physical primitive row collisions are
checked independently of that relation and never assumed away.
"""
from pathlib import Path
import json,os,re,subprocess,tempfile,time
from .verified_region import Unsupported
from .verified_rtl import digest
from .verified_rtl_compact import literal
from .verified_rtl_reset import sat_reset
from .verified_rtl_observed import projected_rtl,projected_reference,observe_indices,_verify_ports
from .verified_rtl_ice40 import PRIMITIVES,proof_library,_bundled_sha
from .verified_rtl_bram import _structure

FABRIC='ice40-bram-replicated-row'
FABRIC_VERSIONED='ice40-bram-replicated-versioned-row'


def admit(cert,*,versioned=False):
    w=cert.get('memory_witness') or {}
    if w.get('mode')!='qualified_multi_bank_read_first_v1' or cert.get('initial_data')!='equal-data':
        raise Unsupported('replicated BRAM requires admitted multi-bank source and explicit equal-data relation')
    banks=w['banks'];total=0
    if not 1<=len(banks)<=8:raise Unsupported('replicated BRAM source bank count')
    for bank in banks:
        if bank['width']!=8 or not 2<=bank['depth']<=(128 if versioned else 256) or not 1<=len(bank['read_ports'])<=4:
            raise Unsupported('replicated BRAM bank dimensions')
        if len(bank['words'])!=bank['depth']:raise Unsupported('replicated source word count')
        total+=len(bank['read_ports'])
        for rp in bank['read_ports']:
            if len(rp['reads'])!=bank['depth'] or (not versioned and any(int(x['write_enable_qualified_mask'],16)&int(y['read_enable_qualified_mask'],16) for x,y in zip(bank['words'],rp['reads']))):
                raise Unsupported('replicated BRAM same-word write/read overlap')
    if not 2<=total<=8:raise Unsupported('replicated BRAM actual primitive count budget')
    return banks,total


def replicated_rtl(cert,rtl,contract,*,proof=False,versioned=False):
    banks,total=admit(cert,versioned=versioned);s=projected_rtl(cert,rtl,contract,proof=proof)
    for bi,b in enumerate(banks):
        name=f'bank_{bi}_words';depth=b['depth']
        if versioned:
            prefix=f'bank_{bi}';aw=max(1,(depth-1).bit_length());version=prefix+'_version'
            s,n=re.subn(r'(?m)^(logic \[7:0\] '+name+r' \[0:)'+str(depth-1)+r'(\];)',lambda m:'(* ram_style = "block", no_rw_check *) '+m[1]+str(4*depth-1)+m[2]+f'\nlogic [{depth-1}:0] {version};',s)
            if n!=1:raise Unsupported('versioned replica memory declaration layout')
            s,n=re.subn(name+r'\[(\d+)\]\[(\d+)\]',lambda m:f'({version}[{m[1]}] ? {name}[{4*int(m[1])+2}][{m[2]}] : {name}[{4*int(m[1])}][{m[2]}])',s)
            if n!=8*depth:raise Unsupported('versioned replica full-state layout')
            write=f'if({prefix}_write_enable) {name}[{prefix}_write_address]<={prefix}_payload;'
            if s.count(write)!=1:raise Unsupported('versioned replica write port layout')
            s=s.replace(write,f"if({prefix}_write_enable) begin\n    {name}[{{{prefix}_vwrite_address,1'b0}}]<={prefix}_payload;\n    {version}[{prefix}_write_address]<=!{version}[{prefix}_write_address];\n  end")
            declarations=f'wire [{aw}:0] {prefix}_vwrite_address={{{prefix}_write_address,!{version}[{prefix}_write_address]}};\n'
            for ri in range(len(b['read_ports'])):
                port=f'{prefix}_read_{ri}';a=port+'_port_address';vaddr=port+'_vaddress';needle=f'{name}[{a}]'
                if s.count(needle)!=1:raise Unsupported('versioned replica read port layout')
                s=s.replace(needle,name+'[{'+vaddr+",1'b0}]")
                declarations+=f'wire [{aw}:0] {vaddr}={{{a},{version}[{a}]}};\n'
            marker='always_ff @(posedge clk) begin\n  compact_root<='
            if s.count(marker)!=1:raise Unsupported('versioned replica clock layout')
            s=s.replace(marker,declarations+marker)
        else:
            s,n=re.subn(r'(?m)^(logic \[7:0\] '+name+r' \[0:)'+str(depth-1)+r'(\];)',lambda m:'(* ram_style = "block", no_rw_check *) '+m[1]+str(2*depth-1)+m[2],s)
            if n!=1:raise Unsupported('replicated row memory declaration layout')
            s,n=re.subn(name+r'\[(\d+)\]',lambda m:name+'['+str(2*int(m[1]))+']',s)
            if n!=8*depth:raise Unsupported('replicated source state binding layout')
            ports=[f'bank_{bi}_write_address']+[f'bank_{bi}_read_{ri}_port_address' for ri in range(len(b['read_ports']))]
            for address in ports:
                needle=name+'['+address+']'
                if s.count(needle)!=1:raise Unsupported('replicated row memory port layout')
                s=s.replace(needle,name+'[{'+address+",1'b0}]")
    return s


def derive(yosys,cells,netlist,cert,contract,*,versioned=False):
    banks,total=admit(cert,versioned=versioned);b=cert['base_certificate'];sw,iw=b['state_width'],b['input_width'];k=cert['root_compact_width']
    if re.findall(r'(?m)^\s*module\s+(\w+)',netlist)!=['glyph_observed']:raise Unsupported('replicated mapped top only')
    m=_structure(yosys,cells,netlist);_verify_ports(m,sw,iw,len(observe_indices(cert,contract)));clk=m['ports']['clk']['bits'];drivers={};ram=[]
    for p in m['ports'].values():
        if p['direction']=='input':
            for i in p['bits']:
                if type(i) is int:drivers[i]=drivers.get(i,0)+1
    for name,c in m['cells'].items():
        t=c['type'];p=c['connections']
        if t not in (*PRIMITIVES,'SB_RAM40_4K','$scopeinfo'):raise Unsupported('replicated unqualified primitive '+t)
        if t.startswith('SB_DFF') and p.get('C')!=clk:raise Unsupported('replicated FF clock mismatch')
        if t=='SB_RAM40_4K':
            if p.get('RCLK')!=clk or p.get('WCLK')!=clk:raise Unsupported('replicated BRAM clock mismatch')
            if c['parameters'].get('READ_MODE')!='01' or c['parameters'].get('WRITE_MODE')!='01' or c['parameters'].get('INIT_FILE','') not in ('','0',' '):raise Unsupported('replicated BRAM mode')
            ram.append((name,c))
        for port,bits in p.items():
            if c['port_directions'].get(port)=='output':
                for i in bits:
                    if type(i) is int:drivers[i]=drivers.get(i,0)+1
    if len(ram)!=total:raise Unsupported('expected one actual BRAM per qualified read port')
    def driven(name,width):
        v=m['netnames'].get(name)
        if v is None or len(v['bits'])!=width:raise Unsupported('replicated missing alias '+name)
        bits=v['bits']
        if any(type(x) is not int or drivers.get(x)!=1 for x in bits) or len(set(bits))!=len(bits):raise Unsupported('replicated alias not independently driven '+name)
        return bits
    driven('u.compact_root',k);replicas=[];used=set()
    for bi,bank in enumerate(banks):
        t=f'u.bank_{bi}';logical_depth=bank['depth'];depth=logical_depth*(2 if versioned else 1);aw=max(1,(logical_depth-1).bit_length());logical_addr=driven(t+'_write_address',aw);data=driven(t+'_payload',8)
        if versioned:driven(t+'_version',logical_depth)
        for ri,_ in enumerate(bank['read_ports']):
            # Actual port association is determined by RDATA aliases, not
            # Yosys cell suffix/read-address names (which ABC may eliminate).
            out=driven(t+f'_read_{ri}',8);matches=[]
            for name,c in ram:
                rd=c['connections']['RDATA'];lanes=tuple(next((j for j in range(0,16,2) if rd[j]==x),-1) for x in out) if len(rd)==16 else ()
                if len(lanes)==8 and -1 not in lanes and len(set(lanes))==8:matches.append((name,c,lanes))
            if len(matches)!=1 or matches[0][0] in used:raise Unsupported('replicated read output association is not bijective')
            name,c,read_lanes=matches[0];used.add(name);p=c['connections'];wa=p['WADDR'];wd=p['WDATA'];addr=logical_addr
            if versioned:
                extra={x for x in wa if type(x) is int and x not in logical_addr}
                if len(extra)!=1 or any(drivers.get(x)!=1 for x in extra):raise Unsupported('replica version slot address not a uniquely driven alias')
                addr=[next(iter(extra)),*logical_addr]
            if len(wa)!=11 or len(wd)!=16 or any(x not in ('0','1') and x not in addr for x in wa):raise Unsupported('replicated write address alias')
            lanes=[]
            for x in data:
                ix=[j for j in range(0,16,2) if wd[j]==x]
                if len(ix)!=1:raise Unsupported('replicated write lane alias')
                lanes.append(ix[0])
            locations=[]
            for i in range(depth):
                a=sum((int(x) if x in ('0','1') else (i>>addr.index(x))&1)<<j for j,x in enumerate(wa))
                if a>=512:raise Unsupported('replicated address bound')
                row=a&255;sub=(a>>8)&1;locations.extend((row,j+sub) for j in lanes)
            if len(set(locations))!=8*depth or len({x[0] for x in locations})!=depth:raise Unsupported('replicated actual row layout not distinct')
            replicas.append({'bank_index':bi,'read_port':ri,'cell':name,'depth':depth,'width':8,'locations':locations,'actual_write_lanes':lanes,'actual_read_lanes':read_lanes,'actual_write_address_bits':[str(x) for x in wa],**({'logical_depth':logical_depth,'actual_slot_bit':str(addr[0])} if versioned else {})})
    if len(used)!=total:raise Unsupported('replicated unused physical copy')
    return {'mode':'actual_bram_versioned_replica_relation_v1' if versioned else 'actual_bram_replica_relation_v1','replicas':replicas,'mapped_netlist_sha256':digest(netlist),'same_source_clock':True,'initial_data_scope':('equal source data and active slots coherent at synchronization; inactive slots arbitrary and independent' if versioned else 'equal logical source data and all physical replicas coherent at synchronization; actual coherence proved inductively')}


def instrument(cells,netlist,cert,relation):
    lib,stamp=proof_library(cells);text=Path(cells).read_text();match=re.search(r'(?ms)^module SB_RAM40_4K\s*\(.*?^endmodule\s*$',text)
    if not match:raise Unsupported('replicated actual primitive model missing')
    orig=match[0];q=orig.index('\tinitial begin');end=orig.index('\n\n\talways @(posedge WCLK)',q)
    if orig[q:end].count('$readmemh')!=1:raise Unsupported('replicated block initialization structure')
    stripped=orig[:q]+orig[end:]
    if re.search(r'(?m)^\s*initial\b',stripped):raise Unsupported('replicated other initialization')
    reps=relation['replicas'];models=[];bycell={};wires=[]
    for i,rep in enumerate(reps):
        typename=f'glyph_proof_ram_{i}';model=stripped.replace('module SB_RAM40_4K (','module '+typename+' (',1);end=model.index('\n);');width=len(rep['locations'])
        model=model[:end]+f',\n  output [{width-1}:0] proof_storage, output proof_collision, output proof_row_collision'+model[end:]
        add='\n'.join(f'assign proof_storage[{j}]=memory[{a}][{b}];' for j,(a,b) in enumerate(rep['locations']))
        add+='\nassign proof_collision=WE && WCLKE && RE && RCLKE && (WADDR[8:0]==RADDR[8:0]);\nassign proof_row_collision=WE && WCLKE && RE && RCLKE && (WADDR[7:0]==RADDR[7:0]);\n';model=model.replace('endmodule',add+'endmodule',1)
        models.append(model);bycell[rep['cell']]=(i,typename);wires.append(f'wire [{width-1}:0] replica_{i};\nwire collision_{i},row_collision_{i};\n')
    used=set();pattern=r'(?ms)^(\s*)SB_RAM40_4K(\s*#\s*\(.*?\)\s+)(\\?[^\s(]+)(\s*\()(.*?)(\n\s*\);)'
    def repl(m):
        name=m[3].lstrip('\\')
        if name not in bycell or name in used:raise Unsupported('replicated actual instance binding')
        used.add(name);i,typename=bycell[name]
        return m[1]+typename+m[2]+m[3]+m[4]+m[5]+f',\n    .proof_storage(replica_{i}),.proof_collision(collision_{i}),.proof_row_collision(row_collision_{i})'+m[6]
    altered,n=re.subn(pattern,repl,netlist)
    if n!=len(reps) or len(used)!=len(reps) or altered.count('endmodule')!=1:raise Unsupported('replicated instance proof exposure')
    b=cert['base_certificate'];sw=b['state_width'];w=cert['memory_witness'];k=cert['root_compact_width'];nw=cert['root_original_width'];pos=[tuple(x) for x in b['state_leaves']];root_pos=[pos.index((cert['root'],f)) for f in cert['root_fields']];mapping={};coherence=[];inactive=[];versioned=relation['mode']=='actual_bram_versioned_replica_relation_v1'
    for bi,bank in enumerate(w['banks']):
        ix=[i for i,rep in enumerate(reps) if rep['bank_index']==bi];first=ix[0]
        if not versioned:coherence.extend(f'(replica_{j}==replica_{first})' for j in ix[1:])
        for wi,word in enumerate(bank['words']):
            for lane,j in enumerate(word['state_bits']):
                if versioned:
                    z=wi*16+lane;one=z+8;v=f'\\u.bank_{bi}_version [{wi}]'
                    def active(i):return f'({v} ? replica_{i}[{one}] : replica_{i}[{z}])'
                    def other(i):return f'({v} ? replica_{i}[{z}] : replica_{i}[{one}])'
                    mapping[j]=active(first);coherence.extend(f'({active(i)}=={active(first)})' for i in ix[1:]);inactive.extend(f'({other(i)}!={other(first)})' for i in ix[1:])
                else:mapping[j]=f'replica_{first}[{wi*8+lane}]'
        for ri,port in enumerate(bank['read_ports']):
            for lane,j in enumerate(port['read_output_bits']):mapping[j]=f'\\u.bank_{bi}_read_{ri} [{lane}]'
    for lane,j in enumerate(root_pos):mapping[j]=f'witness_root[{lane}]'
    if set(mapping)!=set(range(sw)):raise Unsupported('replicated complete source relation')
    table=dict(cert['decoder']);body='\n'.join(f'    {literal(k,i)}: witness_decode={literal(nw,v)};' for i,v in sorted(table.items()));member=' || '.join(f'(\\u.compact_root =={literal(k,i)})' for i in sorted(table))
    proof=f'''\n  output [{sw-1}:0] proof_state;
  output proof_code_valid,proof_collision,proof_row_collision,proof_coherent,proof_inactive_diff;
  {''.join(wires)}
  assign proof_collision={' || '.join(f'collision_{i}' for i in range(len(reps)))};
  assign proof_row_collision={' || '.join(f'row_collision_{i}' for i in range(len(reps)))};
  assign proof_coherent={' && '.join(coherence) or "1'b1"};
  assign proof_inactive_diff={' || '.join(inactive) or "1'b0"};
  function automatic [{nw-1}:0] witness_decode(input [{k-1}:0] v);
    case(v)
{body}
      default: witness_decode={nw}'d0;
    endcase
  endfunction
  wire [{nw-1}:0] witness_root=witness_decode(\\u.compact_root );
  assign proof_code_valid={member};
'''+''.join(f'  assign proof_state[{j}]={mapping[j]};\n' for j in range(sw))
    altered,n=re.subn(r'(?m)^(module glyph_observed\([^;]*)(\);)',r'\1, proof_state, proof_code_valid, proof_collision, proof_row_collision, proof_coherent, proof_inactive_diff\2',altered,count=1)
    if n!=1:raise Unsupported('replicated proof top port format')
    altered=altered.replace('endmodule',proof+'endmodule',1)
    return lib+'\n'+'\n'.join(models)+'\n'+altered,{**stamp,'block_model_sha256':digest(orig),'instrumented_block_models_sha256':[digest(x) for x in models]}


def reference(cert,source_ref,contract,*,versioned=False):
    r=projected_reference(cert,source_ref,contract)
    r=r.replace('output wire mismatch,valid_code,equal_data,sync,expected_valid);','output wire mismatch,valid_code,equal_data,sync,expected_valid,collision,row_collision,coherent,inactive_diff);')
    r=r.replace('.proof_state(actual),.proof_code_valid(relation_valid));','.proof_state(actual),.proof_code_valid(relation_valid),.proof_collision(collision),.proof_row_collision(row_collision),.proof_coherent(coherent),.proof_inactive_diff(inactive_diff));')
    r=r.replace('assign mismatch=','assign mismatch=(!coherent) || ')
    r=r.replace('assign equal_data=','assign equal_data=coherent && ')
    if not versioned:r=r.replace(',inactive_diff);',');').replace(',.proof_inactive_diff(inactive_diff)','')
    return r


def prove(yosys,cells,netlist,cert,source_ref,contract,*,versioned=False):
    relation=derive(yosys,cells,netlist,cert,contract,versioned=versioned);instr,stamp=instrument(cells,netlist,cert,relation);ref=reference(cert,source_ref,contract,versioned=versioned);y=str(Path(yosys).resolve())
    with tempfile.TemporaryDirectory(prefix='glyph-bram-replica-proof-') as d:
        q=Path(d);(q/'impl.sv').write_text(instr);(q/'ref.sv').write_text(ref)
        t=time.perf_counter();r=subprocess.run([y,'-Q','-T','-p','read_verilog -sv impl.sv ref.sv; hierarchy -check -top glyph_reset_miter; proc; flatten; opt -keepdc; memory_map -keepdc; opt -keepdc; opt_clean -purge; write_rtlil proof.il'],cwd=d,capture_output=True,text=True,timeout=120);prep=(time.perf_counter()-t)*1000
        if r.returncode:raise Unsupported('replicated proof preparation: '+(r.stderr+r.stdout)[-2000:])
        ph=digest((q/'proof.il').read_text());results=[]
        base='-set-at 1 sync 1 -set-at 1 equal_data 1';prior='-set-at 1 mismatch 0 -set-at 1 valid_code 1 -set-at 1 expected_valid 1'
        def run(name,opts,expected='SAT proof finished - no model found: SUCCESS!'):
            t=time.perf_counter();r=subprocess.run([y,'-Q','-T','-p','read_rtlil proof.il; sat '+opts+' -show-inputs -show-outputs'],cwd=d,capture_output=True,text=True,timeout=120)
            if r.returncode or expected not in r.stdout:raise Unsupported('replicated proof '+name+' failed: '+(r.stderr+r.stdout)[-1800:])
            results.append({'case':name,'proved':True,'elapsed_ms':(time.perf_counter()-t)*1000})
        run('base_witness','-seq 1 '+base,'SAT solving finished - model found:')
        if any(len(b['read_ports'])>1 for b in cert['memory_witness']['banks']):run('arbitrary_incoherent_prior_witness','-seq 1 -set-at 1 coherent 0','SAT solving finished - model found:')
        if versioned and any(len(b['read_ports'])>1 for b in cert['memory_witness']['banks']):run('coherent_active_incoherent_inactive_prior_witness','-seq 1 '+base+' -set-at 1 inactive_diff 1','SAT solving finished - model found:')
        run('base','-verify -seq 2 '+base+' -prove-skip 1 -prove mismatch 0 -prove valid_code 1 -prove expected_valid 1 -prove coherent 1')
        run('induction','-verify -seq 2 '+prior+' -prove-skip 1 -prove mismatch 0 -prove valid_code 1 -prove expected_valid 1 -prove coherent 1')
        for predicate in ('collision','row_collision'):
            for case,assume in [('reset',base),('qualified',prior)]:run(predicate+'_'+case,'-verify -seq 1 '+assume+' -prove '+predicate+' 0')
    return {'proved':True,'physical_slot_collision_free':True,'physical_row_collision_free':True,'replica_coherence_inductively_proved':True,'active_slots_only':versioned,'relation':relation,'cases':results,'preparation_ms':prep,'proof_miter_sha256':ph,'instrumented_model_sha256':digest(instr),'reference_sha256':digest(ref),'primitive_library':stamp,'scope':'actual functional model and complete source state/coherent replicas after qualified equal logical data reset; no physical timing claim'}


def synth(yosys,cells,cert,rtl,ref,contract,*,versioned=False):
    y=str(Path(yosys).resolve());_,stamp=proof_library(cells);source=replicated_rtl(cert,rtl,contract,versioned=versioned);proof=replicated_rtl(cert,rtl,contract,proof=True,versioned=versioned);rp=sat_reset(y,proof,projected_reference(cert,ref,contract),cert['initial_data'])
    with tempfile.TemporaryDirectory(prefix='glyph-bram-replica-map-') as d:
        q=Path(d);(q/'impl.sv').write_text(source);env=dict(os.environ);env['PATH']=str(Path(y).parent)+os.pathsep+env.get('PATH','');t=time.perf_counter();r=subprocess.run([y,'-Q','-T','-p','read_verilog -sv impl.sv; synth_ice40 -top glyph_observed; tee -o stat.json stat -json; write_verilog -noattr netlist.v'],cwd=d,capture_output=True,text=True,env=env,timeout=120);ms=(time.perf_counter()-t)*1000
        if r.returncode or _bundled_sha(r.stdout)!=stamp['source_sha256']:raise Unsupported('actual replica map failure/library mismatch: '+r.stderr[-1500:])
        stats=json.loads((q/'stat.json').read_text())['design'];net=(q/'netlist.v').read_text()
    p=prove(y,cells,net,cert,ref,contract,versioned=versioned);by=stats['num_cells_by_type']
    return source,net,reference(cert,ref,contract,versioned=versioned),{'fabric':FABRIC_VERSIONED if versioned else FABRIC,'stats':stats,'mapping_ms':ms,'rtl_proof':rp,'netlist_proof':p,'lut4':by.get('SB_LUT4',0),'flip_flops':sum(v for n,v in by.items() if n.startswith('SB_DFF')),'carry':by.get('SB_CARRY',0),'bram':by.get('SB_RAM40_4K',0)}
