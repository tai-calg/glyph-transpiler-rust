#!/usr/bin/env python3
"""Two independent finite clock domains driving one 63-bit affine bank."""
import json,statistics,subprocess,sys,tempfile
from pathlib import Path
from benchmark_verified_joint_feedback import ROOT,timed
from glyph.compilation import CompilationPipeline
from glyph.verified_multi_control import prepare_multi,run_multi,MultiControlSession
SOURCE=ROOT/'examples/verified_multi_control.glyph';CONFIG=ROOT/'examples/verified_multi_control_scenarios.json'
CPP=r'''
#include <array>
#include <bit>
#include <cstdint>
#include <iostream>
#include <string>
using U=uint64_t;constexpr U N=100000000,C=1ULL<<63,MASK=C-1;
struct Counter{U n=0;int64_t first=-1;void add(U t,U count=1){if(count){n+=count;if(first<0||t<U(first))first=t;}}void print(){std::cout<<n<<" "<<first<<" ";}};
struct Obs{
 std::array<Counter,2> a,ag,bg;std::array<Counter,3> b;
 std::array<std::array<int64_t,2>,2> q{{{{-1,-1}},{{-1,-1}}}};
 void ctrl(unsigned x,unsigned y,U t,U count=1){a[x].add(t,count);ag[x==1].add(t,count);b[y].add(t,count);bg[y==1].add(t,count);}
 void data(U z,U t){bool h[2]={bool(z&1),!(z>>62&1)};for(int j=0;j<2;++j)if(q[j][h[j]?0:1]<0)q[j][h[j]?0:1]=t;}
 void print(unsigned x,unsigned y,U z){std::cout<<x<<" "<<y<<" "<<(z&MASK)<<" ";for(auto&v:a)v.print();for(auto&v:ag)v.print();for(auto&v:b)v.print();for(auto&v:bg)v.print();for(auto&v:q)std::cout<<v[0]<<" "<<v[1]<<" ";std::cout<<"\n";}
};
U step(U z,bool en,bool inj){if(!en)return z;z&=MASK;return C|(z>>1)|(((z^(z>>31)^U(inj))&1)<<62);}
using Mat=std::array<U,64>;
U apply_gf(const Mat&m,U x){U z=0;while(x){unsigned j=std::countr_zero(x);z^=m[j];x&=x-1;}return z;}
Mat compose(const Mat&a,const Mat&b){Mat c;for(unsigned j=0;j<64;++j)c[j]=apply_gf(a,b[j]);return c;}
Mat matrix(bool en,bool inj){Mat m;U off=step(C,en,inj);for(unsigned j=0;j<63;++j)m[j]=step(C|(1ULL<<j),en,inj)^off;m[63]=off;return m;}
U jump(Mat m,U z,U n){while(n){if(n&1)z=apply_gf(m,z);n>>=1;if(n)m=compose(m,m);}return z;}
void run(int sc,bool hand){
 unsigned a=0,b=0;U z=C|1,cursor=0;bool inject=false,hold=false;Obs o;o.ctrl(a,b,0);o.data(z,0);
 auto span=[&](U end){U n=end-cursor;if(!n)return;
  auto next=[&](){if(!hold){a=(a+1)%2;b=(b+1)%3;}};
  if(!hand){for(U j=1;j<=n;++j){z=step(z,a==1,inject^(b==1));next();o.ctrl(a,b,cursor+j);o.data(z,cursor+j);}}
  else{
   unsigned L=hold?1:6;std::array<unsigned,6> pa{},pb{};std::array<Mat,6> mats;
   unsigned x=a,y=b;
   for(unsigned j=0;j<L;++j){mats[j]=matrix(x==1,inject^(y==1));if(!hold){x=(x+1)%2;y=(y+1)%3;}pa[j]=x;pb[j]=y;
    U first=j+1,count=n>=first?1+(n-first)/L:0;o.ctrl(x,y,cursor+first,count);}
   U k=std::min<U>(n,U(64)*L);
   for(U j=0;j<k;++j){z=apply_gf(mats[j%L],z);o.data(z,cursor+j+1);}
   if(n>k){Mat M;for(unsigned j=0;j<64;++j)M[j]=1ULL<<j;for(unsigned j=0;j<L;++j)M=compose(mats[j],M);
    z=jump(M,z,(n-k)/L);for(U j=0;j<(n-k)%L;++j)z=apply_gf(mats[j],z);}
   unsigned tail=n%L;if(tail){a=pa[tail-1];b=pb[tail-1];}
  }cursor=end;
 };
 if(sc){span(1003);inject=true;span(50000003);hold=true;span(N);}else span(N);
 o.print(a,b,z);
}
int main(int argc,char**argv){bool fast=argc==2&&std::string(argv[1])=="hand";for(int s=0;s<2;++s)run(s,fast);}
'''
def decode(line):
 t=iter(map(int,line.split()));a,b,z=next(t),next(t),next(t)
 state={'a':{'phase':['Even','Odd'][a],'gate':a==1},'b':{'phase':['First','Second','Third'][b],'gate':b==1},'data':{f'a{i}':bool(z>>i&1) for i in range(63)}}
 def pair():n,f=next(t),next(t);return n,None if f<0 else f
 def obs(lengths):
  rows=[[pair() for _ in range(n)] for n in lengths]
  return {'counts':[[v[0] for v in row] for row in rows],'first_tick':[[v[1] for v in row] for row in rows]}
 o={'a':obs((2,2)),'b':obs((3,2))}
 def read():x=next(t);return None if x<0 else x
 o['data']={'queries':{k:{'first_hit':read(),'first_miss':read()} for k in ('head','tail')}};assert next(t,None) is None
 return state,o
def main():
 cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text()
 with tempfile.TemporaryDirectory() as d:
  p=Path(d);cpp=p/'ref.cpp';exe=p/'ref';cpp.write_text(CPP)
  b,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],capture_output=True,check=True))
  prep,plan=timed(lambda:prepare_multi(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
  times={k:[] for k in ('cpp_tick','cpp_hand','glyph_session','glyph_cli')};want=None;diag=[];session=MultiControlSession(plan)
  for i in range(3):
   for k,args in [('cpp_tick',[]),('cpp_hand',['hand'])]:
    ms,r=timed(lambda:subprocess.run([str(exe),*args],capture_output=True,text=True,check=True));got=list(map(decode,r.stdout.splitlines()))
    if want is None:want=got
    else:assert got==want
    times[k].append(ms)
   ms,r=timed(lambda:session.run(cfg));assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want
   times['glyph_session'].append(ms);diag.append([s['diagnostic'] for s in r['scenarios']])
   out=p/f'out-{i}.json';ms,_=timed(lambda:subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--output',str(out)],cwd=ROOT,capture_output=True,check=True))
   r=json.loads(out.read_text());assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want;times['glyph_cli'].append(ms)
 session.close()
 med={k:statistics.median(v) for k,v in times.items()}
 print(json.dumps({'exact':True,'workload':'two independent 2/3-period finite roots drive 63-bit data; two 100M ticks; 11 exact observations','cpp_compile_ms':b,'glyph_prepare_ms':prep,'raw_ms':times,'median_ms':med,'speedup_vs_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_session','glyph_cli')},'speedup_vs_hand':med['cpp_hand']/med['glyph_session'],'diagnostic':diag},indent=2))
if __name__=='__main__':main()
