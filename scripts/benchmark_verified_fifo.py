#!/usr/bin/env python3
"""Four-entry synchronous FIFO: actual memory, pointers, flags, old-word
read on full simultaneous push/pop. Independent conventional C++ model,
and optional genuinely clocked SystemVerilog through Verilator.
"""
import argparse,copy,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_dependency_graph import prepare_graph,run_graph
from glyph.verified_multi_control import MultiAutoSession,MultiControlSession,run_multi
SOURCE=ROOT/'examples/verified_fifo.glyph';CONFIG=ROOT/'examples/verified_fifo_scenarios.json'
FIELDS=('w0','w1','r0','r1','empty','full','mid0','mid1')
WIDTH=8
QUERIES=[{'name':'outbit0','fields':['out0'],'value':True},{'name':'memory_parity','fields':['m0b0','m1b0','m2b0','m3b0'],'value':True},{'name':'out_parity','fields':[f'out{i}' for i in range(WIDTH)],'value':True}]
ROOT_QUERIES=[{'name':'impossible_flags','terms':[{'field':'empty','value':True},{'field':'full','value':True}]}]
def b(v):return 'true' if v else 'false'
def flags(count):return [count==0,count==4,bool(count&1) if 0<count<4 else False,bool(count&2) if 0<count<4 else False]
def source():
    s='*Ctrl('+','.join(f'{k}:B' for k in FIELDS)+')\n*Request(reset:B,push:B,pop:B)\n'
    dfields=[f'm{k}b{i}' for k in range(4) for i in range(WIDTH)]+[f'out{i}' for i in range(WIDTH)]
    s+='*Data('+','.join(f'{k}:B' for k in dfields)+')\n*Payload('+','.join(f'b{i}:B' for i in range(WIDTH))+')\n'
    s+='*Drive(w0:B,w1:B,r0:B,r1:B,we:B,re:B,'+','.join(f'b{i}:B' for i in range(WIDTH))+')\n'
    read='(x.pop&!s.empty)';write=f'(x.push&(!s.full|{read}))'
    pointer=[f'(s.w0!={write})',f'(s.w1!=(s.w0&{write}))',f'(s.r0!={read})',f'(s.r1!=(s.r0&{read}))']
    def out(count):return 'Ctrl('+','.join(pointer+[b(v) for v in flags(count)])+')'
    def cond(count):
        if count==0:return 's.empty'
        if count==4:return 's.full'
        return f'(!s.empty&!s.full&'+('s.mid0' if count&1 else '!s.mid0')+'&'+('s.mid1' if count&2 else '!s.mid1')+')'
    s+='>ctrl_step(s:Ctrl,x:Request):Ctrl\n  x.reset >> Ctrl(false,false,false,false,true,false,false,false)\n'
    for c in range(4):s+=f'  {write}&!{read}&{cond(c)} >> {out(c+1)}\n'
    for c in range(1,5):s+=f'  {read}&!{write}&{cond(c)} >> {out(c-1)}\n'
    s+='  _ >> Ctrl('+','.join(pointer+[f's.{k}' for k in FIELDS[4:]])+')\n'
    def select(p,k):return '('+('x.'+p+'0' if k&1 else '!x.'+p+'0')+'&'+('x.'+p+'1' if k&2 else '!x.'+p+'1')+')'
    values=[]
    for k in range(4):
        gate=f'(x.we&{select("w",k)})'
        for i in range(WIDTH):values.append(f'(({gate}&x.b{i})|(!{gate}&s.m{k}b{i}))')
    for i in range(WIDTH):
        mux='('+'|'.join(f'({select("r",k)}&s.m{k}b{i})' for k in range(4))+')'
        values.append(f'((!x.re&s.out{i})|(x.re&{mux}))')
    s+='>data_step(s:Data,x:Drive):Data\n  _ >> Data('+','.join(values)+')\n'
    s+='*Top(control:Ctrl,data:Data)\n*Input(req:Request,payload:Payload)\n'
    re='(!x.req.reset&x.req.pop&!s.control.empty)'
    we=f'(!x.req.reset&x.req.push&(!s.control.full|(x.req.pop&!s.control.empty)))'
    s+='>step(s:Top,x:Input):Top\n  _ >> Top(ctrl_step(s.control,x.req),data_step(s.data,Drive(s.control.w0,s.control.w1,s.control.r0,s.control.r1,'+we+','+re+','+','.join(f'x.payload.b{i}' for i in range(WIDTH))+')))\n'
    return s
def state(w=0,r=0,n=0,mem=(0,0,0,0),out=0):
    return {'control':dict(zip(FIELDS,[bool(w&1),bool(w&2),bool(r&1),bool(r&2),*flags(n)])),
            'data':{**{f'm{k}b{i}':bool(v>>i&1) for k,v in enumerate(mem) for i in range(WIDTH)},**{f'out{i}':bool(out>>i&1) for i in range(WIDTH)}}}
def inp(push=False,pop=False,reset=False,payload=0):
    return {'req':{'reset':reset,'push':push,'pop':pop},'payload':{f'b{i}':bool(payload>>i&1) for i in range(WIDTH)}}
def config():
    c={'format':'glyph.verified-graph.scenarios.v1','components':{'control':{'backend':'finite','queries':ROOT_QUERIES},'data':{'backend':'affine','queries':QUERIES}},'scenarios':[]}
    def scenario(name,ticks,initial,iv,ev):
        return {'name':name,'ticks':ticks,'initial_state':initial,'initial_input':iv,'events':[{'tick':t,'set':v} for t,v in ev],
                'assertions':{'control':[{'name':'flags_never_both','kind':'query_never','query':'impossible_flags'}],'data':[]}}
    c['scenarios'].append(scenario('fill-stall-transfer-drain',100000000,state(),inp(push=True,payload=0xA5),[(1003,inp(push=True,pop=True,payload=0x37)),(50000003,inp(pop=True)),(80000000,inp())]))
    c['scenarios'].append(scenario('wrap-reset-and-full-duplex',100000000,state(2,2,4,(0x11,0x22,0x33,0x44),0x88),inp(push=True,pop=True,payload=0xFE),[(98765,inp(push=True,payload=0xA9)),(29000000,inp(reset=True,push=True,pop=True)),(29000001,inp(push=True,payload=0x5A)),(30000007,inp(push=True,pop=True,payload=0xC3))]))
    return c

def inputs(c):
    def to_int(v):return sum(1<<i for i,b in enumerate(v) if b)
    rows=[str(len(c['scenarios']))]
    for s in c['scenarios']:
        st=s['initial_state'];v=st['control'];count=0 if v['empty'] else 4 if v['full'] else int(v['mid0'])+2*int(v['mid1'])
        w=int(v['w0'])+2*int(v['w1']);r=int(v['r0'])+2*int(v['r1'])
        mem=[to_int(st['data'][f'm{k}b{i}'] for i in range(WIDTH)) for k in range(4)]
        out=to_int(st['data'][f'out{i}'] for i in range(WIDTH))
        def pack(iv):return [int(iv['req']['reset']),int(iv['req']['push']),int(iv['req']['pop']),to_int(iv['payload'][f'b{i}'] for i in range(WIDTH))]
        rows.append(' '.join(map(str,[s['ticks'],len(s['events']),w,r,count,*mem,out,*pack(s['initial_input'])])))
        current=copy.deepcopy(s['initial_input'])
        for e in s['events']:
            for k,v in e['set'].items():current[k].update(v)
            rows.append(' '.join(map(str,[e['tick'],*pack(current)])))
    return '\n'.join(rows)+'\n'
COMMON=r'''
#include <array>
#include <bit>
#include <cstdint>
#include <iostream>
#include <vector>
using U=uint64_t;
struct Input{unsigned reset,push,pop,payload;};
struct State{unsigned w,r,n;std::array<unsigned,4> mem;unsigned out;};
struct Event{U tick;Input input;};
struct Case{U ticks;State s;Input u;std::vector<Event> ev;};
Input readinput(){Input v;std::cin>>v.reset>>v.push>>v.pop>>v.payload;return v;}
Case readcase(){Case c;U n;std::cin>>c.ticks>>n>>c.s.w>>c.s.r>>c.s.n;for(auto&v:c.s.mem)std::cin>>v;std::cin>>c.s.out;c.u=readinput();for(U j=0;j<n;++j){Event e;std::cin>>e.tick;e.input=readinput();c.ev.push_back(e);}return c;}
struct Count{U n=0;int64_t first=-1;void add(U t){++n;if(first<0)first=t;}void print(){std::cout<<n<<" "<<first<<" ";}};
struct Obs{
 std::array<std::array<Count,2>,8> root;Count invalid;
 std::array<std::array<int64_t,2>,3> query{{{{-1,-1}},{{-1,-1}},{{-1,-1}}}};
 void sample(const State&s,U t){bool f[8]={bool(s.w&1),bool(s.w&2),bool(s.r&1),bool(s.r&2),s.n==0,s.n==4,s.n>0&&s.n<4&&bool(s.n&1),s.n>0&&s.n<4&&bool(s.n&2)};
 for(unsigned j=0;j<8;++j)root[j][f[j]].add(t);if(f[4]&&f[5])invalid.add(t);
 bool q[3]={bool(s.out&1),bool((s.mem[0]^s.mem[1]^s.mem[2]^s.mem[3])&1),bool(std::popcount(s.out)&1)};
 for(unsigned j=0;j<3;++j)if(query[j][q[j]?0:1]<0)query[j][q[j]?0:1]=t;}
 void print(const State&s){std::cout<<s.w<<" "<<s.r<<" "<<s.n<<" ";for(auto v:s.mem)std::cout<<v<<" ";std::cout<<s.out<<" ";for(auto&row:root)for(auto&v:row)v.print();invalid.print();for(auto&row:query)for(auto v:row)std::cout<<v<<" ";std::cout<<"\n";}
};
'''
CPP=COMMON+r'''
void step(State&s,Input u){
 if(u.reset){s.w=s.r=s.n=0;return;}
 bool rd=u.pop&&s.n>0,wr=u.push&&(s.n<4||rd);
 unsigned old=s.mem[s.r];if(wr)s.mem[s.w]=u.payload;if(rd)s.out=old;
 if(rd)s.r=(s.r+1)&3;if(wr)s.w=(s.w+1)&3;s.n+=wr-rd;
}
int main(){unsigned cases;std::cin>>cases;for(unsigned sc=0;sc<cases;++sc){auto c=readcase();Obs o;o.sample(c.s,0);size_t j=0;for(U t=0;t<c.ticks;++t){if(j<c.ev.size()&&c.ev[j].tick==t)c.u=c.ev[j++].input;step(c.s,c.u);o.sample(c.s,t+1);}o.print(c.s);}}
'''
SV=r'''
module Fifo(input logic clk,load,reset,push,pop,
 input logic [7:0] payload,
 input logic [1:0] init_w,init_r,
 input logic [2:0] init_count,input logic [31:0] init_mem,input logic [7:0] init_out,
 output logic [1:0] wptr,rptr,output logic [2:0] count,output logic [31:0] memory,output logic [7:0] data_out);
 logic rd,wr;
 assign rd=pop&&(count!=0);
 assign wr=push&&((count!=4)||rd);
 always_ff @(posedge clk) begin
  if(load) begin wptr<=init_w;rptr<=init_r;count<=init_count;memory<=init_mem;data_out<=init_out;end
  else if(reset) begin wptr<=0;rptr<=0;count<=0;end
  else begin
   if(rd) begin data_out<=memory[8*rptr +: 8];rptr<=rptr+2'd1;end
   if(wr) begin memory[8*wptr +: 8]<=payload;wptr<=wptr+2'd1;end
   case({wr,rd})
    2'b10: count<=count+3'd1;
    2'b01: count<=count-3'd1;
    default: count<=count;
   endcase
  end
 end
endmodule
'''
DRIVER='#include "VFifo.h"\n#include "verilated.h"\n'+COMMON+r'''
int main(){unsigned cases;std::cin>>cases;for(unsigned sc=0;sc<cases;++sc){
 auto c=readcase();VerilatedContext ctx;ctx.threads(1);VFifo top(&ctx);
 top.clk=0;top.load=1;top.reset=0;top.push=0;top.pop=0;top.payload=0;top.init_w=c.s.w;top.init_r=c.s.r;top.init_count=c.s.n;
 top.init_mem=0;for(unsigned k=0;k<4;++k)top.init_mem|=c.s.mem[k]<<(8*k);top.init_out=c.s.out;
 top.eval();top.clk=1;top.eval();top.clk=0;top.eval();top.load=0;
 auto unpack=[&](){State s{top.wptr,top.rptr,top.count,{},top.data_out};for(unsigned k=0;k<4;++k)s.mem[k]=(top.memory>>(8*k))&255;return s;};
 Obs o;o.sample(unpack(),0);size_t j=0;
 for(U t=0;t<c.ticks;++t){if(j<c.ev.size()&&c.ev[j].tick==t)c.u=c.ev[j++].input;top.reset=c.u.reset;top.push=c.u.push;top.pop=c.u.pop;top.payload=c.u.payload;
  top.clk=1;top.eval();top.clk=0;top.eval();o.sample(unpack(),t+1);}
 o.print(unpack());top.final();
}}
'''
def decode(line):
    t=iter(map(int,line.split()));w,r,n=next(t),next(t),next(t);mem=[next(t) for _ in range(4)];out=next(t)
    def f():x=next(t);return None if x<0 else x
    counts=[[(next(t),f()) for _ in range(2)] for _ in FIELDS]
    obs={'control':{'counts':[[z[0] for z in row] for row in counts],'first_tick':[[z[1] for z in row] for row in counts],'queries':{'impossible_flags':{'count':next(t),'first_tick':f()}}},
         'data':{'queries':{q['name']:{'first_hit':f(),'first_miss':f()} for q in QUERIES}}}
    assert next(t,None) is None
    return state(w,r,n,mem,out),obs
def timed(fn):t=time.perf_counter();r=fn();return (time.perf_counter()-t)*1000,r
def main():
    a=argparse.ArgumentParser();a.add_argument('--make-example',action='store_true');a.add_argument('--verilator');a.add_argument('--reps',type=int,default=3);args=a.parse_args()
    if args.make_example:SOURCE.write_text(source());CONFIG.write_text(json.dumps(config(),indent=2)+'\n');return
    cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text();packet=inputs(cfg)
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);cpp=p/'ref.cpp';cpp.write_text(CPP);exe=p/'ref'
        cb,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],check=True,capture_output=True))
        prep,g=timed(lambda:prepare_graph(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
        assert g.backend=='multi-control'
        child={**cfg,'format':'glyph.verified-multi-control.scenarios.v1'}
        times={k:[] for k in ('cpp_tick','glyph_prepared','glyph_session','glyph_cli')};want=None;vbuild=None;vexe=None
        if args.verilator:
            h=p/'Fifo.sv';h.write_text(SV);drv=p/'driver.cpp';drv.write_text(DRIVER)
            cmd=[args.verilator,'--cc','--exe','--build','-j','2','--Mdir',str(p/'obj'),'--top-module','Fifo','-CFLAGS','-std=c++20 -O3 -march=native',str(h),str(drv)]
            vbuild,r=timed(lambda:subprocess.run(cmd,capture_output=True,text=True,timeout=180))
            if r.returncode:print(r.stdout,r.stderr,file=sys.stderr);r.check_returncode()
            vexe=p/'obj/VFifo';times['verilator']=[]
        with MultiControlSession(g.plan) as s:
            for i in range(args.reps):
                for k,f in [('cpp_tick',exe)]+([('verilator',vexe)] if vexe else []):
                    ms,r=timed(lambda:subprocess.run([str(f)],input=packet,text=True,capture_output=True,check=True,timeout=120));v=list(map(decode,r.stdout.splitlines()))
                    if want is None:want=v
                    else:assert v==want,(k,v,want)
                    times[k].append(ms)
                for k,f in [('glyph_prepared',lambda:run_graph(g,cfg)),('glyph_session',lambda:s.run(child))]:
                    ms,r=timed(f);assert r['all_pass'] and [(x['last_state'],x['observations']) for x in r['scenarios']]==want;times[k].append(ms)
                out=p/f'out-{i}.json';ms,_=timed(lambda:subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--output',str(out)],cwd=ROOT,capture_output=True,check=True))
                r=json.loads(out.read_text());assert r['all_pass'] and [(x['last_state'],x['observations']) for x in r['scenarios']]==want;times['glyph_cli'].append(ms)
        med={k:statistics.median(v) for k,v in times.items()}
        print(json.dumps({'exact':True,'workload':'four entries x eight-bit data synchronous FIFO, full-duplex old-word read, reset, wrap, fill and drain; 2 x 100M actual ticks','cpp_compile_ms':cb,'verilator_build_ms':vbuild,'verilator_version':subprocess.check_output([args.verilator,'--version'],text=True).strip() if vexe else None,'glyph_prepare_ms':prep,'raw_ms':times,'median_ms':med,'speedup_vs_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_prepared','glyph_session','glyph_cli')},'speedup_vs_verilator':med['verilator']/med['glyph_session'] if vexe else None},indent=2))
if __name__=='__main__':main()
