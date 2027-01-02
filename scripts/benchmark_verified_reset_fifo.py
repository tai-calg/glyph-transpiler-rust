#!/usr/bin/env python3
"""Compare reset-qualified generated FIFO with same-interface hand RTL.

The hand implementation independently uses modulo pointer difference and
full flag. All original source-visible state and valid_code ports match.
No load mux, equal pre-reset data; source/RTL and mapped netlist proofs.
"""
import argparse,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import (
    prepare_reset_baseline,sat_reset,synth_reset,verify_reset,
)
from glyph.verified_rtl_opt import orders
from glyph.verified_rtl import prepare_rtl
from glyph.verified_region import Unsupported

HAND="""module glyph_clocked_compact(input logic clk,
    input logic [10:0] inputs, output logic [47:0] state, output logic valid_code);
logic [1:0] wptr,rptr;
logic all_full;
logic [7:0] m0,m1,m2,m3,out_word;
wire [1:0] delta=wptr-rptr;
wire empty=(delta==0) && !all_full;
wire reset=inputs[0],push=inputs[1],pop=inputs[2];
wire do_pop=!reset && pop && !empty;
wire do_push=!reset && push && (!all_full || do_pop);
wire [7:0] in_word=inputs[10:3];
// Original Glyph state exposed exactly on the reachable domain.
assign state={out_word,m3,m2,m1,m0,delta,all_full,empty,rptr,wptr};
assign valid_code=(!all_full)||(delta==0);
always_ff @(posedge clk) begin
    if(reset) begin
        wptr<=0; rptr<=0; all_full<=0;
    end else begin
        if(do_push) wptr<=wptr+2'd1;
        if(do_pop) rptr<=rptr+2'd1;
        if(do_push && !do_pop) all_full<=(delta==2'd3);
        else if(do_pop && !do_push) all_full<=0;
    end
    if(do_push) case(wptr)
        2'd0: m0<=in_word;
        2'd1: m1<=in_word;
        2'd2: m2<=in_word;
        2'd3: m3<=in_word;
    endcase
    if(do_pop) case(rptr)
        2'd0: out_word<=m0;
        2'd1: out_word<=m1;
        2'd2: out_word<=m2;
        2'd3: out_word<=m3;
    endcase
end
endmodule
"""

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--yosys',required=True);p.add_argument('--abc',required=True)
    p.add_argument('--candidate',type=Path,required=True);p.add_argument('--out-dir',type=Path,required=True)
    a=p.parse_args()
    source=ROOT/'examples/verified_fifo.glyph';cfg=json.loads((ROOT/'examples/verified_fifo_scenarios.json').read_text())['components']
    model=parse_compilation_model(source.read_text());d=a.candidate
    cert=json.loads((d/'certificate.json').read_text());rtl=(d/'impl.sv').read_text();ref=(d/'ref.sv').read_text();net=(d/'netlist.v').read_text()
    verify_reset(model,cert,rtl,ref)
    assert cert['initial_data']=='equal-data'
    # Check exact bit layout before admitting an independent hand baseline.
    b=cert['base_certificate']
    assert b['state_width']==48 and b['input_width']==11
    assert [tuple(v) for v in b['state_leaves'][:8]]==[('control',x) for x in ('w0','w1','r0','r1','empty','full','mid0','mid1')]
    assert [tuple(v) for v in b['state_leaves'][8:]]==[('data',f'm{w}b{i}') for w in range(4) for i in range(8)]+[('data',f'out{i}') for i in range(8)]
    assert [tuple(v) for v in b['input_leaves']]==[('req',x) for x in ('reset','push','pop')]+[('payload',f'b{i}') for i in range(8)]
    rows=[];artifacts=[]
    _,_,original=prepare_rtl(model,'step')
    for s in ('structural',*orders(original)):
        try:
            br,rf=prepare_reset_baseline(model,'step',cfg,s)
            bn,r=synth_reset(a.yosys,a.abc,br,rf,verify=False)
        except Unsupported as e:
            print(s,'rejected',str(e),file=sys.stderr,flush=True);continue
        row={'strategy':s,'cells':r['stats']['num_cells'],'depth_proxy':r['logic_depth_proxy'],'stats':r['stats']}
        rows.append(row);artifacts.append((br,rf,bn));print('full',s,row['cells'],row['depth_proxy'],file=sys.stderr,flush=True)
    idx=min(range(len(rows)),key=lambda i:(rows[i]['cells'],rows[i]['depth_proxy'] or 10**9))
    br,rf,bn=artifacts[idx]
    rows[idx]['rtl_proof']=sat_reset(a.yosys,br,rf)
    rows[idx]['netlist_proof']=sat_reset(a.yosys,bn,rf)
    hand_proof=sat_reset(a.yosys,HAND,ref)
    hn,h=synth_reset(a.yosys,a.abc,HAND,ref)
    hand={'cells':h['stats']['num_cells'],'depth_proxy':h['logic_depth_proxy'],'stats':h['stats'],'rtl_proof':hand_proof,'netlist_proof':h['netlist_proof']}
    print('hand',hand['cells'],hand['depth_proxy'],file=sys.stderr,flush=True)
    candidate=json.loads((d/'result.json').read_text())['winner'].copy()
    candidate['rtl_proof']=sat_reset(a.yosys,rtl,ref);candidate['netlist_proof']=sat_reset(a.yosys,net,ref)
    result={'full_baselines':rows,'full_winner':rows[idx],'hand':hand,'candidate':candidate,
            'contract':cert['domain'],'unit':'generic mapped cells and longest topological logic path (not silicon area/timing)'}
    a.out_dir.mkdir(parents=True,exist_ok=False)
    for f,v in [('hand.sv',HAND),('hand-netlist.v',hn),('best-full.sv',br),('best-full-ref.sv',rf),('best-full-netlist.v',bn)]:
        (a.out_dir/f).write_text(v)
    (a.out_dir/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
