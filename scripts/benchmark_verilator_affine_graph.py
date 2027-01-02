#!/usr/bin/env python3
"""Independent clocked SystemVerilog versus proved virtual affine graphs.
No hardware I/O. Compare same two 100M scenarios, inclusive observations.
"""
import argparse,json,statistics,subprocess,sys,tempfile
from pathlib import Path
from benchmark_verified_joint_feedback import CPP as FEEDBACK_CPP,decode as feedback_decode,SOURCE as FEEDBACK_SOURCE,CONFIG as FEEDBACK_CONFIG,timed,ROOT
from benchmark_verified_semantic_graph import CPP as SEMANTIC_CPP,decode as semantic_decode,SOURCE as SEMANTIC_SOURCE,CONFIG as SEMANTIC_CONFIG
from glyph.compilation import CompilationPipeline
from glyph.verified_joint_affine import prepare_joint,prepare_semantic,JointSession,PartitionedSession
FEEDBACK_SV="""module Feedback(input logic clk,load,input logic [61:0] initial_state,input logic [5:0] control,output logic [61:0] state);
wire [30:0] a=state[30:0],b=state[61:31];
always_ff @(posedge clk) begin
 if(load) state<=initial_state;
 else begin
   if(control[0]) state[30:0]<='0;
   else if(control[1]) state[30:0]<={a[0]^a[15]^b[0]^control[2],a[30:1]};
   if(control[3]) state[61:31]<='0;
   else if(control[4]) state[61:31]<={b[0]^b[15]^a[0]^control[5],b[30:1]};
 end
end
endmodule
"""
FEEDBACK_DRIVER='#include "VFeedback.h"\n#include "verilated.h"\n'+FEEDBACK_CPP[:FEEDBACK_CPP.index('void run(')]+r'''
int main(){for(int sc=0;sc<2;++sc){
 VerilatedContext ctx;ctx.threads(1);VFeedback top(&ctx);top.clk=0;top.load=1;top.initial_state=1ULL|(1ULL<<34);top.control=18;top.eval();top.clk=1;top.eval();top.clk=0;top.eval();top.load=0;
 Obs o;o.sample(U(top.state)|C,0);U cursor=0;
 auto span=[&](U end){while(cursor<end){top.clk=1;top.eval();top.clk=0;top.eval();o.sample(U(top.state)|C,++cursor);}};
 if(sc){span(1003);top.control=22;span(50000003);top.control=6;span(N);}else span(N);
 o.print(U(top.state)|C);top.final();
}}
'''
SEMANTIC_SV="""module Cancellation(input logic clk,load,input logic [127:0] initial_state,input logic [1:0] inject,output logic [127:0] state);
genvar g;
generate for(g=0;g<4;g=g+1) begin
 wire [31:0] a=state[g*32 +: 32];
 wire cross_wire=state[((g+1)%4)*32];
 always_ff @(posedge clk) begin
   if(load) state[g*32 +: 32]<=initial_state[g*32 +:32];
   else state[g*32 +:32]<={a[0]^a[16]^cross_wire^cross_wire^inject[g%2],a[31:1]};
 end
end endgenerate
endmodule
"""
SEMANTIC_DRIVER='#include "VCancellation.h"\n#include "verilated.h"\n'+SEMANTIC_CPP[:SEMANTIC_CPP.index('void run(')]+r'''
int main(){for(int sc=0;sc<2;++sc){
 VerilatedContext ctx;ctx.threads(1);VCancellation top(&ctx);top.clk=0;top.load=1;for(unsigned j=0;j<4;++j)top.initial_state[j]=1U<<j;top.inject=2;top.eval();top.clk=1;top.eval();top.clk=0;top.eval();top.load=0;
 std::array<Obs,4> o;for(unsigned j=0;j<4;++j)o[j].sample(U(top.state[j])|C,0);U cursor=0;
 auto span=[&](U end){while(cursor<end){top.clk=1;top.eval();top.clk=0;top.eval();++cursor;for(unsigned j=0;j<4;++j)o[j].sample(U(top.state[j])|C,cursor);}};
 if(sc){span(1003);top.inject=1;span(50000003);top.inject=3;span(N);}else span(N);
 for(unsigned j=0;j<4;++j)o[j].print(U(top.state[j])|C);top.final();
}}
'''
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--verilator',required=True);ap.add_argument('--reps',type=int,default=3);a=ap.parse_args()
 result={'verilator':subprocess.check_output([a.verilator,'--version'],text=True).strip(),'runs':{}}
 for name,sv,driver,src,sc,prepare,session_type,dec in (
     ('Feedback',FEEDBACK_SV,FEEDBACK_DRIVER,FEEDBACK_SOURCE,FEEDBACK_CONFIG,prepare_joint,JointSession,lambda raw:[feedback_decode(x) for x in raw.splitlines()]),
     ('Cancellation',SEMANTIC_SV,SEMANTIC_DRIVER,SEMANTIC_SOURCE,SEMANTIC_CONFIG,prepare_semantic,PartitionedSession,semantic_decode)):
  cfg=json.loads(sc.read_text());prep,plan=timed(lambda:prepare(CompilationPipeline().compile_text(src.read_text()).model,'step',cfg['components']))
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);hdl=p/f'{name}.sv';cpp=p/'driver.cpp';hdl.write_text(sv);cpp.write_text(driver)
   cmd=[a.verilator,'--cc','--exe','--build','-j','2','--Mdir',str(p/'obj'),'--top-module',name,'-CFLAGS','-std=c++20 -O3 -march=native',str(hdl),str(cpp)]
   built,r=timed(lambda:subprocess.run(cmd,capture_output=True,text=True,timeout=180))
   if r.returncode:print(r.stdout,r.stderr,file=sys.stderr);r.check_returncode()
   exe=p/'obj'/f'V{name}'
   v=[];g=[]
   with session_type(plan,executor='native') as sess:
    for i in range(a.reps):
     ms,r=timed(lambda:subprocess.run([str(exe)],capture_output=True,text=True,check=True,timeout=120));want=dec(r.stdout);v.append(ms)
     ms,got=timed(lambda:sess.run(cfg));g.append(ms)
     assert got['all_pass'] and [(s['last_state'],s['observations']) for s in got['scenarios']]==want
    gb=sess.build_ms
   result['runs'][name]={'exact':True,'verilator_build_ms':built,'glyph_prepare_ms':prep,'glyph_build_ms':gb,'verilator_ms':v,'glyph_native_session_ms':g,'speedup':statistics.median(v)/statistics.median(g)}
 print(json.dumps(result,indent=2))
if __name__=='__main__':main()
