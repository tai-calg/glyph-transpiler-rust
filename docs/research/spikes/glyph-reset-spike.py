"""Research-only reset interface specialization; exact SAT qualification."""
from pathlib import Path
import json,re,sys,tempfile,subprocess,time
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'glyph-verified-optimizer'))
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_compact import prepare_compact,concat_slice,decoder_expr,pack,literal
repo=root/'glyph-verified-optimizer';y=root/'hdl-tools/extracted/usr/bin/yosys';a=y.with_name('yosys-abc')
model=parse_compilation_model((repo/'examples/verified_fifo.glyph').read_text())
spec=json.loads((repo/'examples/verified_fifo_scenarios.json').read_text())['components']
def derive(rtl,ref,c):
    # Only this explicit, known generated layout is accepted in the spike.
    b=c['base_certificate'];sw,iw=b['state_width'],b['input_width'];k=c['root_compact_width'];fields=c['root_fields'];n=len(fields);bits=c['projection_bits']
    pos=tuple(b['state_leaves'].index((c['root'],f)) for f in fields);other=tuple(j for j in range(sw) if j not in pos)
    # FIFO request ordering is explicitly checked, not guessed from reset signal name.
    inp=tuple(b['input_leaves'].index(('req',f)) for f in ('reset','push','pop'))
    sync={pack(u):pack(tuple(v[j] for j in bits)) for u,v in c['synchronizing_inputs']}
    assert set(sync)=={1,3,5,7} and len(set(sync.values()))==1
    cond=f'inputs[{inp[0]}]';seed=next(iter(sync.values()))
    start=rtl.index('module glyph_clocked_compact(')
    end=rtl.index('endmodule',start)
    body=rtl[start:end]
    header=f'module glyph_clocked_compact(input logic clk, input logic [{iw-1}:0] inputs, output logic [{sw-1}:0] state, output logic valid_code);'
    body=header+body[body.index('logic [',body.index(');')+2):]
    for line in body.splitlines():
        if line.startswith(('wire [')) and ('initial_code=' in line or 'initial_root=' in line):body=body.replace(line+'\n','')
        if line.startswith('assign load_valid='):body=body.replace(line+'\n','')
    next_expr=re.search(r'compact_root<=([^;]+);\n    other_state<=',body).group(1) # first is load
    exprs=re.findall(r'compact_root<=([^;]+);',body);assert len(exprs)==2
    body=body[:body.index('always_ff @(posedge clk) begin')]+f'always_ff @(posedge clk) begin\n  compact_root<=({cond}) ? {literal(k,seed)} : {exprs[1]};\n  other_state<={concat_slice("next_state",other)};\nend\n'
    rtl=rtl[:start]+body+'endmodule\n'
    ref=ref[:ref.index('module glyph_compact_miter')]+f'''
module glyph_compact_miter(input wire clk, input wire [{iw-1}:0] inputs, output wire mismatch, valid_code, equal_data, sync);
wire [{sw-1}:0] actual,expected_next;
reg [{sw-1}:0] expected_state;
glyph_clocked_compact impl(.clk(clk),.inputs(inputs),.state(actual),.valid_code(valid_code));
glyph_reference spec(.current_state(expected_state),.inputs(inputs),.next_state(expected_next));
always @(posedge clk) expected_state<=expected_next;
assign mismatch=|(actual^expected_state);
assign equal_data=({concat_slice('actual',other)}=={concat_slice('expected_state',other)});
assign sync={cond};
endmodule
'''
    return rtl,ref
def run(rtl,ref,out):
    out.mkdir(exist_ok=True);(out/'impl.sv').write_text(rtl);(out/'ref.sv').write_text(ref)
    def call(cmd):
        r=subprocess.run([str(y),'-Q','-T','-p',cmd],cwd=out,capture_output=True,text=True,timeout=120)
        if r.returncode:raise RuntimeError((r.stdout+r.stderr)[-2500:])
        return r.stdout
    def sat(impl):
        pre=f'read_verilog -sv {impl} ref.sv; hierarchy -check -top glyph_compact_miter; proc; memory_map; flatten; opt; '
        for con in ['-set-at 1 sync 1 -set-at 1 equal_data 1','-set-at 1 mismatch 0 -set-at 1 valid_code 1']:
            s=call(pre+f'sat -verify -seq 2 {con} -prove-skip 1 -prove mismatch 0 -prove valid_code 1')
            assert 'SAT proof finished - no model found: SUCCESS!' in s
    sat('impl.sv')
    log=call(f'read_verilog -sv impl.sv; synth -top glyph_clocked_compact -flatten -noabc; abc -exe {a} -g simple; clean; tee -o stat.json stat -json; ltp -noff; write_verilog -noattr netlist.v')
    sat('netlist.v')
    print(json.loads((out/'stat.json').read_text())['design'],re.search(r'length=(\d+)',log).group(1),flush=True)
for mode,bits in [('project',(0,1,2,3,4)),('minimized',(0,3,4,6,7))]:
    for b,r,f,c in prepare_compact(model,'step',spec,transition=mode):
        if b==bits:
            print(mode,b,flush=True);run(*derive(r,f,c),root/('glyph-reset-spike-'+mode))
