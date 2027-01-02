#!/usr/bin/env python3
"""Independent hand counter + generated serial receiver, Yosys and Verilator.

Compare identical full-state outputs (onehot phase, shift byte, ready)
with arbitrary initialization, including every cycle of dynamic stream.
"""
import argparse,json,statistics,subprocess,sys,time,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_reset import prepare_reset_baseline,verify_reset,sat_reset,synth_reset
from glyph.verified_rtl_opt import orders
from glyph.verified_rtl import prepare_rtl

HAND="""module glyph_clocked_compact(input logic clk,input logic [2:0] inputs,
    output logic [16:0] state,output logic valid_code);
logic [2:0] phase;
logic [7:0] data;
logic ready;
wire [7:0] phase_onehot=8'b1 << phase;
assign state={ready,data,phase_onehot};
assign valid_code=1'b1;
always_ff @(posedge clk) begin
    if(inputs[0]) begin phase<=0;data<=0;ready<=0;end
    else if(inputs[1]) begin
        phase<=phase+3'd1;
        data<={data[6:0],inputs[2]};
        ready<=(phase==3'd7);
    end else ready<=0;
end
endmodule
"""
DRIVER=r'''
#include "Vglyph_clocked_compact.h"
#include "verilated.h"
#include <cstdint>
#include <iostream>
#include <cstdlib>
int main(int argc,char**argv){
    uint64_t ticks=argc>1?std::strtoull(argv[1],nullptr,10):500000;
    uint64_t hash=1469598103934665603ULL,clears=0,enables=0,completes=0;
    for(uint32_t seed: {0x5309a71u,0x59aa9211u}){
        VerilatedContext ctx;ctx.threads(1);
        Vglyph_clocked_compact top(&ctx);uint32_t rng=seed;
        unsigned phase=0,data=0,ready=0;
        unsigned long long local=0;
        for(uint64_t t=0;t<ticks;t++){
            rng^=rng<<13; rng^=rng>>17; rng^=rng<<5;
            bool clear=t==0 || (rng%257==0), enable=(rng&3)!=0, bit=(rng>>7)&1;
            const unsigned in=clear|(enable<<1)|(bit<<2);
            if(clear){phase=0;data=0;ready=0;clears++;}
            else if(enable){ready=(phase==7);phase=(phase+1)&7;data=((data<<1)|bit)&255;enables++;completes+=ready;}
            else ready=0;
            unsigned want=(1u<<phase)|(data<<8)|(ready<<16);
            top.clk=0;top.inputs=in;top.eval();top.clk=1;top.eval();top.clk=0;top.eval();
            if(top.state!=want || !top.valid_code){
                std::cerr<<"mismatch at "<<t<<": "<<top.state<<" != "<<want<<"\n";return 2;
            }
            local+=want;hash=(hash^want)*1099511628211ULL;
        }
        top.final();
        if(!local)return 3;
    }
    std::cout<<ticks*2<<" "<<clears<<" "<<enables<<" "<<completes<<" "<<hash<<"\n";
}
'''
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--yosys',required=True);p.add_argument('--abc',required=True);p.add_argument('--verilator',required=True)
    p.add_argument('--area',type=Path,required=True);p.add_argument('--depth',type=Path,required=True)
    p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--ticks',type=int,default=500000);p.add_argument('--reps',type=int,default=3)
    a=p.parse_args();m=parse_compilation_model((ROOT/'examples/verified_serial_receiver.glyph').read_text())
    specs=json.loads((ROOT/'examples/verified_serial_receiver_scenarios.json').read_text())['components']
    variants={};reports={}
    for lab,d in [('area',a.area),('depth',a.depth)]:
        r=(d/'impl.sv').read_text();ref=(d/'ref.sv').read_text();c=json.loads((d/'certificate.json').read_text())
        verify_reset(m,c,r,ref)
        assert c['initial_data']=='arbitrary'
        b=c['base_certificate']
        assert [tuple(v) for v in b['state_leaves']]==[('control',f'p{i}') for i in range(8)]+[('data',f'b{i}') for i in range(8)]+[('data','ready')]
        assert [tuple(v) for v in b['input_leaves']]==[('req','clear'),('req','enable'),('serial','bit')]
        rr=json.loads((d/'result.json').read_text())['winner']
        rr['rtl_proof']=sat_reset(a.yosys,r,ref,'arbitrary')
        rr['netlist_proof']=sat_reset(a.yosys,(d/'netlist.v').read_text(),ref,'arbitrary')
        rr['register_bits']=c['total_register_bits'];reports[lab]=rr;variants[lab]=r

    _,_,original=prepare_rtl(m,'step');full=[];full_art=[]
    for s in ('structural',*orders(original)):
        br,rf=prepare_reset_baseline(m,'step',specs,s,'arbitrary')
        bn,z=synth_reset(a.yosys,a.abc,br,rf,'arbitrary',verify=False)
        full.append({'strategy':s,'cells':z['stats']['num_cells'],'depth_proxy':z['logic_depth_proxy']})
        full_art.append((br,rf,bn))
    idx=min(range(len(full)),key=lambda i:(full[i]['cells'],full[i]['depth_proxy']))
    br,rf,bn=full_art[idx]
    full[idx]['rtl_proof']=sat_reset(a.yosys,br,rf,'arbitrary')
    full[idx]['netlist_proof']=sat_reset(a.yosys,bn,rf,'arbitrary')
    reports['best_full']=dict(full[idx],register_bits=17);variants['best_full']=br
    hp=sat_reset(a.yosys,HAND,ref,'arbitrary')
    hn,h=synth_reset(a.yosys,a.abc,HAND,ref,'arbitrary')
    reports['hand']={'cells':h['stats']['num_cells'],'depth_proxy':h['logic_depth_proxy'],'register_bits':12,
                    'rtl_proof':hp,'netlist_proof':h['netlist_proof']}
    variants['hand']=HAND
    results={};expected=None
    with tempfile.TemporaryDirectory() as d:
        q=Path(d);drv=q/'driver.cpp';drv.write_text(DRIVER)
        for name,rtl in variants.items():
            v=q/name;v.mkdir();f=v/'impl.sv';f.write_text(rtl)
            cmd=[a.verilator,'--cc','--exe','--build','-j','2','--Mdir',str(v/'obj'),
                 '--top-module','glyph_clocked_compact','-Wno-fatal','-CFLAGS','-std=c++20 -O3 -march=native',str(f),str(drv)]
            t=time.perf_counter();r=subprocess.run(cmd,capture_output=True,text=True,timeout=180)
            build=(time.perf_counter()-t)*1000
            if r.returncode:raise RuntimeError(r.stderr[-4000:])
            exe=v/'obj/Vglyph_clocked_compact';times=[]
            for _ in range(a.reps):
                t=time.perf_counter();r=subprocess.run([str(exe),str(a.ticks)],capture_output=True,text=True,check=True,timeout=120)
                times.append((time.perf_counter()-t)*1000)
                vals=list(map(int,r.stdout.split()))
                if expected is None:expected=vals
                else:assert vals==expected
            results[name]={'build_ms':build,'raw_ms':times,'median_ms':statistics.median(times)}
            print(name,reports[name]['cells'],reports[name]['depth_proxy'],results[name]['median_ms'],file=sys.stderr,flush=True)
    output={'exact':True,'contract':'arbitrary initialization; after explicit source sync edge; every subsequent state and valid code',
            'per_trial':[dict(zip(('ticks','clear','enable','completed_bytes','state_hash'),expected))],
            'hardware':reports,'full_portfolio':full,'simulation':results,'unit':'generic mapped cells/logic depth proxy, workstation Verilator wall time'}
    a.out_dir.mkdir(parents=True,exist_ok=False)
    for f,v in [('hand.sv',HAND),('hand-netlist.v',hn),('best-full.sv',br),('best-full-ref.sv',rf),('best-full-netlist.v',bn)]:
        (a.out_dir/f).write_text(v)
    (a.out_dir/'result.json').write_text(json.dumps(output,indent=2)+'\n')
    print(json.dumps(output,indent=2))
if __name__=='__main__':main()
