#!/usr/bin/env python3
"""Compare source-inferred synchronous arrays with independent hand RTL."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import verify_reset,sat_reset,synth_reset,prepare_reset_baseline
from glyph.verified_rtl_ice40 import synth_ice40,sat_ice40
from benchmark_verified_reset_fifo import HAND as FIFO_HAND

STORE_HAND="""module glyph_clocked_compact(input logic clk,input logic [7:0] inputs,
    output logic [18:0] state,output logic valid_code);
logic [1:0] addr;
logic [3:0] store [0:2];
logic [3:0] result;
wire reset=inputs[4],advance=inputs[5],write_enable=inputs[6],read_enable=inputs[7];
assign valid_code=addr!=2'd3;
assign state[16]=(addr==0);
assign state[17]=(addr==1);
assign state[18]=(addr==2);
genvar i,j;
generate
  for(j=0;j<4;j=j+1) begin
    for(i=0;i<3;i=i+1) begin
      assign state[j*3+i]=store[i][j];
    end
    assign state[12+j]=result[j];
  end
endgenerate
always_ff @(posedge clk) begin
  if(reset) addr<=0;
  else if(advance) addr<=(addr==2)?0:addr+2'd1;
  if(!reset && valid_code && write_enable) store[addr]<=inputs[3:0];
  if(!reset && valid_code && read_enable) result<=store[addr];
end
endmodule
"""

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--candidate',type=Path,required=True);p.add_argument('--fabric',type=Path,required=True)
    p.add_argument('--source',choices=('verified_fifo','verified_circular_store'),required=True)
    p.add_argument('--yosys',required=True);p.add_argument('--abc',required=True);p.add_argument('--cells',type=Path,required=True)
    p.add_argument('--out-dir',type=Path,required=True);a=p.parse_args()
    source=ROOT/'examples'/f'{a.source}.glyph';model=parse_compilation_model(source.read_text())
    d=a.candidate;c=json.loads((d/'certificate.json').read_text());rtl=(d/'impl.sv').read_text();ref=(d/'ref.sv').read_text()
    verify_reset(model,c,rtl,ref);mode=c['initial_data'];assert mode=='equal-data'
    b=c['base_certificate']
    if a.source=='verified_fifo':
        assert b['state_width']==48 and b['input_width']==11
        assert [tuple(v) for v in b['state_leaves'][:8]]==[('control',x) for x in ('w0','w1','r0','r1','empty','full','mid0','mid1')]
        assert [tuple(v) for v in b['state_leaves'][8:]]==[('data',f'm{w}b{i}') for w in range(4) for i in range(8)]+[('data',f'out{i}') for i in range(8)]
        assert [tuple(v) for v in b['input_leaves']]==[('req',x) for x in ('reset','push','pop')]+[('payload',f'b{i}') for i in range(8)]
        hand=FIFO_HAND
    else:
        assert b['state_width']==19 and b['input_width']==8
        assert [tuple(v) for v in b['state_leaves']]==[('data',f'm{i}b{j}') for j in range(4) for i in range(3)]+[('data',f'z{j}') for j in range(4)]+[('control',k) for k in ('a','b','c')]
        assert [tuple(v) for v in b['input_leaves']]==[('payload',f'p{j}') for j in range(4)]+[('req',k) for k in ('reset','advance','write','read')]
        hand=STORE_HAND
    baseline,base_ref=prepare_reset_baseline(model,c['function'],c['observation_contract'],'structural',mode)
    variants={'array':(rtl,ref),'hand':(hand,ref),'full_structural':(baseline,base_ref)}
    out={}
    a.out_dir.mkdir(parents=True,exist_ok=False)
    for name,(r,f) in variants.items():
        rp=sat_reset(a.yosys,r,f,mode)
        gn,g=synth_reset(a.yosys,a.abc,r,f,mode)
        fn,z=synth_ice40(a.yosys,a.cells,r,f,mode)
        out[name]={'rtl_proof':rp,'generic':g,'fabric':z}
        for suffix,v in [('rtl.sv',r),('generic.v',gn),('ice40.v',fn)]: (a.out_dir/(name+'-'+suffix)).write_text(v)
        print(name,g['logic_cells'],g['logic_depth_proxy'],z['lut4'],z['flip_flops'],z['carry'],file=sys.stderr,flush=True)
    d=a.fabric;c2=json.loads((d/'certificate.json').read_text());r=(d/'impl.sv').read_text();f=(d/'ref.sv').read_text();net=(d/'netlist.v').read_text()
    verify_reset(model,c2,r,f);w=json.loads((d/'result.json').read_text())['winner'].copy()
    w['rtl_proof']=sat_reset(a.yosys,r,f,mode);w['netlist_proof']=sat_ice40(a.yosys,a.cells,net,f,mode)
    print('fabric array winner',w['lut4'],w['flip_flops'],w['carry'],file=sys.stderr,flush=True)
    out['fabric_array_winner']=w
    result={'source':a.source,'variants':out,'scope':'complete source-state interface, qualified reset, read-before-write; generic logic and iCE40 functional mapping only'}
    (a.out_dir/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
