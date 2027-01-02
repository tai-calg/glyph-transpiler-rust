#!/usr/bin/env python3
"""Handwritten direct Verilog comparison, NOT an admitted compiler strategy.
Use the exact same source-reference certificate, actual mapping and proof.
"""
import argparse,json,shutil
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_opt import prepare_optimized
from glyph.verified_rtl_load_fabric import synth,entry,write_json

def manual(w,fused):
    sw,iw=w+1,w+3
    expr=f"current_state[{w-1}:0] + (inputs[{w-1}:0] ^ {{{w}{{inputs[{w}]}}}}) + {w}'(inputs[{w}])" if fused else f"inputs[{w}] ? current_state[{w-1}:0] - inputs[{w-1}:0] : current_state[{w-1}:0] + inputs[{w-1}:0]"
    return f"""module glyph_next(input logic [{sw-1}:0] current_state,input logic [{iw-1}:0] inputs,output logic [{sw-1}:0] next_state);
wire [{w-1}:0] result = {expr};
assign next_state[{w-1}:0] = inputs[{w+1}] ? current_state[{w-1}:0] : result;
assign next_state[{w}] = inputs[{w+2}];
endmodule
module glyph_clocked(input logic clk,load,input logic [{sw-1}:0] initial_state,input logic [{iw-1}:0] inputs,output logic [{sw-1}:0] state);
logic [{sw-1}:0] next_state;
glyph_next u(state, inputs, next_state);
always_ff @(posedge clk) if (load) state <= initial_state; else state <= next_state;
endmodule
"""
def main():
    p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('portfolio',type=Path);p.add_argument('output',type=Path);p.add_argument('--width',type=int,required=True);p.add_argument('--yosys',required=True);p.add_argument('--cells',required=True);a=p.parse_args()
    a.output.mkdir();m=parse_compilation_model(a.source.read_text());orig=json.loads((a.portfolio/'portfolio.json').read_text());rows=list(orig['accepted'])
    _,ref,c=prepare_optimized(m,'step',orig['selected'])
    for row in rows:
        label=row['strategy'];d=a.output/label;d.mkdir()
        for n in ('impl.sv','ref.sv','netlist.v','certificate.json','result.json'):shutil.copy2(a.portfolio/label/n,d/n)
    for label,fused in [('hand-native-separate',False),('hand-native-shared',True)]:
        rtl=manual(a.width,fused);net,z=synth(a.yosys,a.cells,rtl,ref,c);d=a.output/label;d.mkdir()
        for k,v in [('impl.sv',rtl),('ref.sv',ref),('netlist.v',net)]: (d/k).write_text(v)
        write_json(d/'source-reference-certificate.json',c);write_json(d/'result.json',z)
        rows.append({**entry(label,z),'external_manual_baseline':True})
    # Keep all candidates, and the chosen *compiler* strategy as the second
    # virtual pin origin; comparison baseline is not production candidate.
    write_json(a.output/'portfolio.json',{'mode':'comparison_only_handwritten_and_compiler','accepted':rows,'selected':orig['selected'],'function':orig['function'],'source_portfolio':str(a.portfolio.name)})
if __name__=='__main__':main()
