from pathlib import Path
import subprocess,re,json
p=Path(__file__).resolve().parent
d=p/'glyph-reset-spike-project';o=p/'glyph-reset-full-baseline';o.mkdir(exist_ok=True)
r=(d/'impl.sv').read_text();ref=(d/'ref.sv').read_text()
r=r[:r.index('module glyph_clocked_compact(')]
# same no-load full source-visible port interface; independently enumerate
# validity in source-visible control bits exactly as for compact design.
# required values are from the already checked compact certificate.
cert=json.loads((p/'glyph-fifo-compact-direct/certificate.json').read_text());b=cert['base_certificate'];sw=b['state_width'];iw=b['input_width']
pos=[b['state_leaves'].index([cert['root'],f]) for f in cert['root_fields']]
assert pos==list(range(8)),pos
values=[sum(int(x)<<j for j,x in enumerate(row)) for row in cert['reachable_states']]
r+=f'''
module glyph_clocked_compact(input logic clk,input logic [{iw-1}:0] inputs,output logic [{sw-1}:0] state,output logic valid_code);
wire [{sw-1}:0] next_state;
glyph_next transition(.current_state(state),.inputs(inputs),.next_state(next_state));
always_ff @(posedge clk) state<=next_state;
assign valid_code={' | '.join(f"(state[7:0]==8'h{v:02x})" for v in values)};
endmodule
'''
(o/'impl.sv').write_text(r);(o/'ref.sv').write_text(ref)
y=p/'hdl-tools/extracted/usr/bin/yosys';a=y.with_name('yosys-abc')
def call(c):
 t=subprocess.run([str(y),'-Q','-T','-p',c],cwd=o,capture_output=True,text=True,timeout=120)
 if t.returncode:raise RuntimeError((t.stdout+t.stderr)[-2000:])
 return t.stdout
log=call(f'read_verilog -sv impl.sv; synth -top glyph_clocked_compact -flatten -noabc; abc -exe {a} -g simple; clean; tee -o stat.json stat -json; ltp -noff; write_verilog -noattr netlist.v')
for impl in ['impl.sv','netlist.v']:
 for con in ['-set-at 1 sync 1 -set-at 1 equal_data 1','-set-at 1 mismatch 0 -set-at 1 valid_code 1']:
    s=call(f'read_verilog -sv {impl} ref.sv; hierarchy -check -top glyph_compact_miter; proc; memory_map; flatten; opt; sat -verify -seq 2 {con} -prove-skip 1 -prove mismatch 0 -prove valid_code 1')
    assert 'SAT proof finished - no model found: SUCCESS!' in s
print(json.loads((o/'stat.json').read_text())['design'],re.search(r'length=(\d+)',log).group(1))
