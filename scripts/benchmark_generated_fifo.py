#!/usr/bin/env python3
"""Generated clocked RTL and netlist independent simulation qualification.
A dense dynamic stream exercises reset, full/empty, simultaneous push/pop,
arbitrary payloads and wrap. No physical controller or hardware.
"""
import argparse,json,random,subprocess,sys,tempfile,time,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from benchmark_verified_fifo import COMMON,CPP,config,inp,inputs,decode
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_rtl import prepare_rtl
from glyph.verified_dependency_graph import prepare_graph,run_graph
from glyph.verified_multi_control import MultiAutoSession
DRIVER='#include "Vglyph_clocked.h"\n#include "verilated.h"\n'+COMMON+r'''
U pack(const State&s){
 U z=s.w|(s.r<<2)|((s.n==0)<<4)|((s.n==4)<<5);
 if(s.n>0&&s.n<4)z|=U(s.n)<<6;
 for(unsigned k=0;k<4;++k)z|=U(s.mem[k])<<(8+8*k);
 return z|(U(s.out)<<40);
}
State unpack(U z){
 State s{};s.w=z&3;s.r=(z>>2)&3;bool e=(z>>4)&1,f=(z>>5)&1;unsigned mid=(z>>6)&3;
 if(e&&f||((e||f)&&mid)||(!e&&!f&&!mid))throw std::runtime_error("invalid occupancy flags");
 s.n=e?0:f?4:mid;for(unsigned k=0;k<4;++k)s.mem[k]=(z>>(8+8*k))&255;s.out=(z>>40)&255;return s;
}
U iv(Input x){return x.reset|(x.push<<1)|(x.pop<<2)|(x.payload<<3);}
int main(){unsigned cases;std::cin>>cases;for(unsigned sc=0;sc<cases;++sc){
 auto c=readcase();VerilatedContext ctx;ctx.threads(1);Vglyph_clocked top(&ctx);
 top.clk=0;top.load=1;top.initial_state=pack(c.s);top.inputs=iv(c.u);top.eval();top.clk=1;top.eval();top.clk=0;top.eval();top.load=0;
 Obs o;o.sample(unpack(top.state),0);size_t j=0;
 for(U t=0;t<c.ticks;++t){if(j<c.ev.size()&&c.ev[j].tick==t)c.u=c.ev[j++].input;top.inputs=iv(c.u);
  top.clk=1;top.eval();top.clk=0;top.eval();o.sample(unpack(top.state),t+1);}
 o.print(unpack(top.state));top.final();
}}
'''
def timed(fn):t=time.perf_counter();r=fn();return (time.perf_counter()-t)*1000,r
def main():
 p=argparse.ArgumentParser();p.add_argument('--verilator',required=True);p.add_argument('--rtl',type=Path);p.add_argument('--reps',type=int,default=3);a=p.parse_args()
 src=(ROOT/'examples/verified_fifo.glyph').read_text();m=parse_compilation_model(src)
 cfg=config();rng=random.Random(31991)
 for j,s in enumerate(cfg['scenarios']):
  s['ticks']=500000;s['events']=[{'tick':t,'set':inp(bool(rng.getrandbits(1)),bool(rng.getrandbits(1)),rng.randrange(97)==0,rng.randrange(256))} for t in range(0,s['ticks'],10)]
 packet=inputs(cfg);child={**cfg,'format':'glyph.verified-multi-control.scenarios.v1'}
 prep,g=timed(lambda:prepare_graph(m,'step',cfg['components']))
 rtl=a.rtl.read_text() if a.rtl else prepare_rtl(m,'step')[0]
 with tempfile.TemporaryDirectory() as d:
  q=Path(d);f=q/'impl.sv';f.write_text(rtl);drv=q/'driver.cpp';drv.write_text(DRIVER);ref=q/'ref.cpp';ref.write_text(CPP);exe=q/'ref'
  cb,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(ref),'-o',str(exe)],check=True,capture_output=True))
  cmd=[a.verilator,'--cc','--exe','--build','-j','2','--Mdir',str(q/'obj'),'--top-module','glyph_clocked','-Wno-fatal','-CFLAGS','-std=c++20 -O3 -march=native',str(f),str(drv)]
  vb,r=timed(lambda:subprocess.run(cmd,capture_output=True,text=True,timeout=180))
  if r.returncode:print(r.stdout,r.stderr,file=sys.stderr);r.check_returncode()
  vexe=q/'obj/Vglyph_clocked';times={k:[] for k in ('cpp_tick','generated_rtl','glyph_auto','glyph_native')};want=None;builds=[];packet_bytes=[]
  with MultiAutoSession(g.plan) as auto,MultiAutoSession(g.plan,executor='native-tick') as native:
   for i in range(a.reps):
    for k,x in [('cpp_tick',exe),('generated_rtl',vexe)]:
     ms,r=timed(lambda:subprocess.run([str(x)],input=packet,text=True,capture_output=True,check=True,timeout=120));v=list(map(decode,r.stdout.splitlines()))
     if want is None:want=v
     else:assert v==want
     times[k].append(ms)
    for k,s in [('glyph_auto',auto),('glyph_native',native)]:
     ms,r=timed(lambda:s.run(child));assert r['all_pass'] and [(x['last_state'],x['observations']) for x in r['scenarios']]==want
     times[k].append(ms-r['build_ms']);builds.append({'executor':k,'build_ms':r['build_ms'],'selected':r['selected_executor']});packet_bytes.append(r.get('packet_bytes'))
 print(json.dumps({'exact':True,'generated_rtl_file':a.rtl.name if a.rtl else 'structural','ticks_per_scenario':500000,'input_events_per_scenario':50000,'source_prepare_ms':prep,'cpp_compile_ms':cb,'verilator_build_ms':vb,
                   'raw_ms':times,'median_ms':{k:statistics.median(v) for k,v in times.items()},'glyph_native_builds':builds,'packet_bytes':packet_bytes},indent=2))
if __name__=='__main__':main()
