#!/usr/bin/env python3
"""16 distinct initial states and 192 held-input changes; same source.
All outputs compared to ordinary C++/Rust and independent hand jump.
Measure cold source proof, validation, warm native, and initial build.
"""
import json,statistics,subprocess,tempfile,shutil,time
from pathlib import Path
from benchmark_verified_multi_control import CPP,decode,SOURCE,CONFIG
from benchmark_multi_resident_cold import RUST
from benchmark_verified_joint_feedback import timed
from glyph.verified_multi_resident import build
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_multi_control import prepare_multi,MultiAutoSession
CONST=0x9e3779b97f4a7c15;MASK=(1<<63)-1
def input_(i,j):return {'control':{'reset':(i+j)%17==0,'hold':(i*3+j)%7==0},'ext':{'inject':bool((i+j)&1),'mix':bool(((i^(j*3))>>1)&1)}}
def cases(n):
    c=json.loads(CONFIG.read_text());sc=[]
    for i in range(n):
        a,b=i%2,i%3;z=((i+1)*CONST)&MASK
        s={'a':{'phase':('Even','Odd')[a],'gate':a==1},'b':{'phase':('First','Second','Third')[b],'gate':b==1},'data':{f'a{j}':bool((z>>j)&1) for j in range(63)}}
        events=[{'tick':j*7_777_777+i*1009,'set':input_(i,j)} for j in range(1,13)]
        sc.append({'name':f'case-{i}','ticks':100_000_000,'initial_state':s,'initial_input':input_(i,0),'events':events,'assertions':{k:[] for k in s}})
    c['scenarios']=sc;return c
CP=CPP[:CPP.index('void run(int')]+r'''
#include <unordered_map>
#include <vector>
struct In{bool reset,hold,inject,mix;};
In input_(unsigned i,unsigned j){return {(i+j)%17==0,(i*3+j)%7==0,bool((i+j)&1),bool(((i^(j*3))>>1)&1)};}
std::unordered_map<unsigned,std::vector<Mat>> cache;
void run(unsigned i,bool hand){
 unsigned a=i%2,b=i%3;U z=C|((U(i+1)*0x9e3779b97f4a7c15ULL)&MASK),t=0;Obs o;o.ctrl(a,b,t);o.data(z,t);
 auto span=[&](U end,In u){
  auto next=[&](){if(u.reset)a=b=0;else if(!u.hold){a=(a+1)%2;b=(b+1)%3;}};
  auto one=[&](){z=step(z,a==1,u.inject^u.mix^(b==1));next();o.ctrl(a,b,++t);o.data(z,t);};
  if(!hand){while(t<end)one();return;}
  if(t<end&&u.reset)one();if(t==end)return;
  unsigned L=(u.reset||u.hold)?1:6;U n=end-t;
  unsigned aa=a,bb=b;unsigned key=((a*3+b)*16)+(u.reset*8+u.hold*4+u.inject*2+u.mix);
  // Explicit hand-designed phase arithmetic, independent of Glyph source.
  std::array<unsigned,6> pa{},pb{};
  for(unsigned j=0;j<L;j++){if(!u.reset&&!u.hold){aa=(aa+1)%2;bb=(bb+1)%3;}pa[j]=aa;pb[j]=bb;}
  auto unresolved=[&](){for(auto q:o.q)if(q[0]<0||q[1]<0)return true;return false;};
  unsigned rounds=0;while(n>=L&&(rounds==0||unresolved())&&rounds<64){for(unsigned j=0;j<L;j++)one();n-=L;++rounds;}
  U k=n/L;if(k){
   auto& mats=cache[key];
   if(mats.empty()){Mat m;for(unsigned j=0;j<64;j++)m[j]=1ULL<<j;unsigned x=a,y=b;for(unsigned j=0;j<L;j++){m=compose(matrix(x==1,u.inject^u.mix^(y==1)),m);if(!u.reset&&!u.hold){x=(x+1)%2;y=(y+1)%3;}}mats.push_back(m);}
   for(unsigned j=0;j<L;j++)o.ctrl(pa[j],pb[j],t+j+1,k);
   U v=k;unsigned j=0;while(v){if(j>=mats.size())mats.push_back(compose(mats.back(),mats.back()));if(v&1)z=apply_gf(mats[j],z);v>>=1;++j;}t+=k*L;n-=k*L;
  }
  while(n){one();--n;}
 };
 In u=input_(i,0);for(unsigned j=1;j<=12;j++){span(U(j)*7777777+i*1009,u);u=input_(i,j);}span(N,u);o.print(a,b,z);
}
int main(int argc,char** argv){bool hand=argc==3;unsigned n=std::stoul(argv[1]);for(unsigned i=0;i<n;i++)run(i,hand);}
'''
RS=RUST[:RUST.index('fn run(sc:')]+r'''
fn input(i:u64,j:u64)->(bool,bool,bool,bool){((i+j)%17==0,(i*3+j)%7==0,(i+j)&1!=0,((i^(j*3))>>1)&1!=0)}
fn run(i:u64){
 let(mut a,mut b,mut z)=(i as usize%2,i as usize%3,(i+1).wrapping_mul(0x9e3779b97f4a7c15)&MASK);
 let mut o=Obs::new();o.sample(a,b,z,0);let mut t=0;let mut u=input(i,0);
 for j in 1..=13{
 let end=if j==13{100_000_000}else{j*7_777_777+i*1009};
 while t<end{if a==1{z=(z>>1)|(((z^(z>>31)^((u.2^u.3^(b==1)) as u64))&1)<<62)&MASK;}if u.0{a=0;b=0;}else if !u.1{a=(a+1)%2;b=(b+1)%3;}t+=1;o.sample(a,b,z,t);}
 u=input(i,j);
 }o.print(a,b,z)
}
fn main(){let n:u64=std::env::args().nth(1).unwrap().parse().unwrap();for i in 0..n{run(i)}}
'''
def main():
    n=16;cfg=cases(n);raw_json=json.dumps(cfg,separators=(',',':')).encode()
    with tempfile.TemporaryDirectory() as d:
        q=Path(d);cf=q/'ref.cpp';rf=q/'ref.rs';cf.write_text(CP);rf.write_text(RS);ce=q/'cpp';re=q/'rust';so=q/'resident.so';casefile=q/'cases.json';casefile.write_bytes(raw_json)
        cb,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cf),'-o',str(ce)],check=True,capture_output=True))
        rb,_=timed(lambda:subprocess.run(['rustc','-O',str(rf),'-o',str(re)],check=True,capture_output=True))
        bb,_=timed(lambda:build(so));raw={k:[] for k in ('cpp','rust','hand_cpp','glyph_full','glyph_source_proof','glyph_load','glyph_execute','glyph_warm')};expected=None;work=None
        for _ in range(3):
            for k,args in [('cpp',[str(ce),str(n)]),('rust',[str(re),str(n)]),('hand_cpp',[str(ce),str(n),'hand'])]:
                v,r=timed(lambda:subprocess.run(args,check=True,capture_output=True,text=True));got=list(map(decode,r.stdout.splitlines()))
                if expected is None:expected=got
                else:assert got==expected,k
                raw[k].append(v);print(k,v,flush=True)
            begin=time.perf_counter();local=json.loads(casefile.read_bytes());p=prepare_multi(parse_compilation_model(SOURCE.read_text()),'step',local['components'],diagnostics='lanes');raw['glyph_source_proof'].append((time.perf_counter()-begin)*1000)
            with MultiAutoSession(p,executor='auto',resident_binary=so) as s:
                r=s.run(local);assert r['selected_executor']=='resident-cycle' and r['all_pass']
                assert [(x['last_state'],x['observations']) for x in r['scenarios']]==expected
                out=json.dumps(r,separators=(',',':')).encode();raw['glyph_full'].append((time.perf_counter()-begin)*1000);raw['glyph_load'].append(r['resident_plan_load_ms']);raw['glyph_execute'].append(r['native_execution_ms']);work=r['resident_work']
                v,w=timed(lambda:s.run(local));assert [(x['last_state'],x['observations']) for x in w['scenarios']]==expected;raw['glyph_warm'].append(v)
        med={k:statistics.median(v) for k,v in raw.items()}
        print(json.dumps(dict(exact=True,scenarios=n,ticks=n*100_000_000,input_events=n*12,input_json_bytes=len(raw_json),packed_wire_bytes=r['packet_bytes'],output_bytes=len(out),work=work,build_ms=dict(cpp=cb,rust=rb,preinstalled_generic=bb),median_ms=med,raw_ms=raw,speedup_full_cpp=med['cpp']/med['glyph_full'],speedup_full_rust=med['rust']/med['glyph_full']),indent=2))
if __name__=='__main__':main()
