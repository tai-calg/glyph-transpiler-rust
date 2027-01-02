#!/usr/bin/env python3
"""Map exact inferred arithmetic and structural alternatives to real iCE40 cells.
No place/route or board execution. Each actual mapped net is independently
checked for the load base and the equal-prior-state induction obligation.
"""
import argparse,json,os,re,subprocess,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl_opt import prepare_optimized
from glyph.verified_rtl import sat_verify,digest,synthesize_rtl
from glyph.verified_rtl_ice40 import proof_library,_bundled_sha,PRIMITIVES

def map_full(y,cells,rtl,ref,d):
    lib,stamp=proof_library(cells)
    (d/'impl.sv').write_text(rtl);(d/'ref.sv').write_text(ref)
    t=time.perf_counter();r=subprocess.run([y,'-Q','-T','-p','read_verilog -sv impl.sv; synth_ice40 -top glyph_clocked -nobram; tee -o stat.json stat -json; write_verilog -noattr netlist.v; write_json netlist.json'],cwd=d,capture_output=True,text=True,timeout=120,env={**os.environ,'PATH':str(Path(y).parent)+os.pathsep+os.environ['PATH']},check=True)
    elapsed=(time.perf_counter()-t)*1000
    if _bundled_sha(r.stdout)!=stamp['source_sha256']:raise RuntimeError('bundled cell fingerprint')
    net=(d/'netlist.v').read_text();m=json.loads((d/'netlist.json').read_text())['modules']['glyph_clocked'];clk=m['ports']['clk']['bits']
    by={}
    for c in m['cells'].values():
        k=c['type'];by[k]=by.get(k,0)+1
        if k not in (*PRIMITIVES,'$scopeinfo'):raise RuntimeError('nonprimitive cell '+k)
        if k.startswith('SB_DFF') and c['connections'].get('C')!=clk:raise RuntimeError('non-source clock')
    if re.search(r'\b(?:always(?:_ff|_comb|_latch)?|initial|function|task)\b',net):raise RuntimeError('unexpected behavioral net')
    proof=sat_verify(y,lib+'\n'+net,ref,combinational=False)
    (d/'mapping.log').write_text(r.stdout+r.stderr);(d/'proof.json').write_text(json.dumps(proof,indent=2))
    return {'lut4':by.get('SB_LUT4',0),'ff':sum(v for k,v in by.items() if k.startswith('SB_DFF')),'carry':by.get('SB_CARRY',0),'net_sha256':digest(net),'primitive_library':stamp,'source_and_mapped_sat':True,'mapping_ms':elapsed}

def main():
    p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('output',type=Path);p.add_argument('--yosys',required=True);p.add_argument('--cells',required=True);p.add_argument('--abc',required=True);a=p.parse_args()
    a.output.mkdir();m=parse_compilation_model(a.source.read_text());results={}
    for strategy in ('structural','modular-add','shared-support','manual-native'):
        if strategy!='manual-native':rtl,ref,cert=prepare_optimized(m,'step',strategy)
        else:
            # Hand-written native operator using the identical fixture
            # interface, output and load timing; no compiler discovery.
            rtl="""module glyph_next(input logic [8:0] current_state,input logic [9:0] inputs,output logic [8:0] next_state);
assign next_state[7:0] = inputs[8] ? current_state[7:0] + inputs[7:0] : current_state[7:0];
assign next_state[8] = inputs[9];
endmodule
module glyph_clocked(input logic clk,load,input logic [8:0] initial_state,input logic [9:0] inputs,output logic [8:0] state);
logic [8:0] next_state;
glyph_next x(state,inputs,next_state);
always_ff @(posedge clk) if(load) state<=initial_state; else state<=next_state;
endmodule
"""
            _,ref,cert=prepare_optimized(m,'step','structural')
        proof=sat_verify(a.yosys,rtl,ref)
        d=a.output/strategy;d.mkdir();(d/'source-proof.json').write_text(json.dumps(proof,indent=2))
        (d/('source-reference-certificate.json' if strategy=='manual-native' else 'source-certificate.json')).write_text(json.dumps(cert,indent=2))
        _,r=synthesize_rtl(a.yosys,rtl,ref,abc=a.abc)
        result=map_full(a.yosys,a.cells,rtl,ref,d)
        result.update(generic_cells=r['stats']['design']['num_cells'],generic_depth_proxy=r['logic_depth_proxy'])
        results[strategy]=result;print(strategy,result['lut4'],result['ff'],result['carry'],result['generic_cells'],result['generic_depth_proxy'],flush=True)
    (a.output/'result.json').write_text(json.dumps(results,indent=2))
if __name__=='__main__':main()
