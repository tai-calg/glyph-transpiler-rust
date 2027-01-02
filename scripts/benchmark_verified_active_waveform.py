#!/usr/bin/env python3
"""Active-time compression: 53 and 59 clocks, 63-bit data.
Independent optimized C++ tick and hand active-event/matrix observer.
"""
import json,statistics,subprocess,sys,tempfile
from pathlib import Path
from benchmark_verified_joint_feedback import ROOT,timed
from glyph.compilation import CompilationPipeline
from glyph.verified_multi_control import prepare_multi,MultiControlSession
A,B,N=53,59,100_000_000
SOURCE=ROOT/'examples/verified_active_waveform.glyph'
CONFIG=ROOT/'examples/verified_active_waveform_scenarios.json'
def make_source():
 src='*Ctrl(reset:B,hold:B)\n'
 for k,n in [('A',A),('BPhase',B)]:
  v=[f'{k}P{i}' for i in range(n)]
  src+=f'+{k}='+'|'.join(v)+'\n'
  src+=f'*C{k}(phase:{k},gate:B)\n>ctrl_{k}(s:C{k},x:Ctrl):C{k}\n'
  src+=f'  x.reset >> C{k}({v[0]},true)\n  x.hold >> s\n'
  src+=''.join(f'  s.phase=={v[i]} >> C{k}({v[i+1]},false)\n' for i in range(n-1))
  src+=f'  _ >> C{k}({v[0]},true)\n'
 src+='*Data('+','.join(f'a{i}:B' for i in range(63))+')\n'
 src+='''*Drive(enable:B,gate2:B,inject:B,mix:B)
*Ext(inject:B,mix:B)
>data_step(s:Data,x:Drive):Data
  x.enable >> Data('''+','.join(f's.a{i}' for i in range(1,63))+',((((s.a0!=s.a31)!=x.inject)!=x.mix)!=x.gate2))\n'+'''  _ >> s
*Top(a:CA,b:CBPhase,data:Data)
*Input(control:Ctrl,ext:Ext)
>step(s:Top,x:Input):Top
  _ >> Top(ctrl_A(s.a,x.control),ctrl_BPhase(s.b,x.control),data_step(s.data,Drive(s.a.gate,s.b.gate,x.ext.inject,x.ext.mix)))
'''
 return src
def make_config():
 c={'format':'glyph.verified-multi-control.scenarios.v1','components':{'a':{'backend':'finite','queries':[]},'b':{'backend':'finite','queries':[]},'data':{'backend':'affine','queries':[{'name':'head','fields':['a0'],'value':True},{'name':'tail','fields':['a62'],'value':False}]}},'scenarios':[]}
 for i in range(2):
  a=18 if i else 0;b=7 if i else 0
  s={'name':f'prime-{i}','ticks':N,'initial_state':{'a':{'phase':f'AP{a}','gate':a==0},'b':{'phase':f'BPhaseP{b}','gate':b==0},'data':{f'a{j}':j in ((0,15) if i else (0,)) for j in range(63)}},
      'initial_input':{'control':{'reset':False,'hold':False},'ext':{'inject':False,'mix':False}},'events':[],'assertions':{k:[] for k in ('a','b','data')}}
  if i:s['events']=[{'tick':1003,'set':{'ext':{'inject':True}}},{'tick':50000003,'set':{'ext':{'mix':True}}}]
  c['scenarios'].append(s)
 return c
CPP=r'''
#include <array>
#include <bit>
#include <cstdint>
#include <iostream>
#include <string>
using U=uint64_t;constexpr unsigned A=53,B=59;constexpr U N=100000000,C=1ULL<<63,MASK=C-1;
struct Count{U n=0;int64_t first=-1;void add(U t,U count=1){if(count){n+=count;if(first<0||t<U(first))first=t;}}void print(){std::cout<<n<<" "<<first<<" ";}};
struct Obs{
 std::array<Count,A> a;std::array<Count,B> b;std::array<Count,2> ag,bg;
 std::array<std::array<int64_t,2>,2> q{{{{-1,-1}},{{-1,-1}}}};
 void ctrl(unsigned x,unsigned y,U t){a[x].add(t);ag[x==0].add(t);b[y].add(t);bg[y==0].add(t);}
 void data(U z,U t){bool h[2]={bool(z&1),!(z>>62&1)};for(int j=0;j<2;++j)if(q[j][h[j]?0:1]<0)q[j][h[j]?0:1]=t;}
 void print(unsigned x,unsigned y,U z){std::cout<<x<<" "<<y<<" "<<(z&MASK)<<" ";for(auto&v:a)v.print();for(auto&v:ag)v.print();for(auto&v:b)v.print();for(auto&v:bg)v.print();for(auto&v:q)std::cout<<v[0]<<" "<<v[1]<<" ";std::cout<<"\n";}
};
U step(U z,bool inject){return C|((z&MASK)>>1)|(((z^(z>>31)^U(inject))&1)<<62);}
using Mat=std::array<U,64>;
U apply_gf(const Mat&m,U x){U z=0;while(x){unsigned j=std::countr_zero(x);z^=m[j];x&=x-1;}return z;}
Mat compose(const Mat&a,const Mat&b){Mat c;for(unsigned j=0;j<64;++j)c[j]=apply_gf(a,b[j]);return c;}
Mat matrix(bool inj){Mat m;U off=step(C,inj);for(unsigned j=0;j<63;++j)m[j]=step(C|(1ULL<<j),inj)^off;m[63]=off;return m;}
U jump(Mat m,U z,U n){while(n){if(n&1)z=apply_gf(m,z);n>>=1;if(n)m=compose(m,m);}return z;}
template<unsigned P> void clock_obs(std::array<Count,P>& q,std::array<Count,2>& gate,unsigned phase) {
 for(unsigned p=0;p<P;++p){U f=(p+P-phase)%P;if(f<=N){U count=1+(N-f)/P;q[p].add(f,count);gate[p==0].add(f,count);}}
}
void run(int sc,bool hand){
 const unsigned a0=sc?18:0,b0=sc?7:0;
 unsigned a=a0,b=b0;U z=C|1|(sc?1ULL<<15:0),cursor=0;bool inject=false,mix=false;Obs o;o.data(z,0);
 if(hand){clock_obs<A>(o.a,o.ag,a0);clock_obs<B>(o.b,o.bg,b0);}else o.ctrl(a,b,0);
 auto span=[&](U end){
  if(!hand){for(U t=cursor;t<end;++t){if(a==0)z=step(z,inject^mix^(b==0));a=(a+1)%A;b=(b+1)%B;o.ctrl(a,b,t+1);o.data(z,t+1);}}
  else{
   U first=cursor+((A-(a0+cursor)%A)%A);
   U n=first<end?1+(end-1-first)/A:0;
   if(n){
    std::array<Mat,B> mats;
    for(unsigned j=0;j<B;++j)mats[j]=matrix(inject^mix^((b0+first+U(j)*A)%B==0));
    U k=std::min<U>(n,64*B);
    for(U j=0;j<k;++j){z=apply_gf(mats[j%B],z);o.data(z,first+j*A+1);}
    if(n>k){Mat M;for(unsigned j=0;j<64;++j)M[j]=1ULL<<j;for(unsigned j=0;j<B;++j)M=compose(mats[j],M);z=jump(M,z,(n-k)/B);for(unsigned j=0;j<(n-k)%B;++j)z=apply_gf(mats[j],z);}
   }
   a=(a0+end)%A;b=(b0+end)%B;
  }
  cursor=end;
 };
 if(sc){span(1003);inject=true;span(50000003);mix=true;span(N);}else span(N);
 o.print(a,b,z);
}
int main(int argc,char**argv){bool f=argc==2&&std::string(argv[1])=="hand";for(int i=0;i<2;++i)run(i,f);}
'''
def decode(line):
 t=iter(map(int,line.split()));a,b,z=next(t),next(t),next(t)
 state={'a':{'phase':f'AP{a}','gate':a==0},'b':{'phase':f'BPhaseP{b}','gate':b==0},'data':{f'a{i}':bool(z>>i&1) for i in range(63)}}
 def f():x=next(t);return None if x<0 else x
 def obs(sizes):
  values=[[(next(t),f()) for _ in range(n)] for n in sizes]
  return {'counts':[[v[0] for v in h] for h in values],'first_tick':[[v[1] for v in h] for h in values]}
 o={'a':obs((A,2)),'b':obs((B,2)),'data':{'queries':{k:{'first_hit':f(),'first_miss':f()} for k in ('head','tail')}}}
 assert next(t,None) is None;return state,o
def main():
 if '--make-example' in sys.argv:
  SOURCE.write_text(make_source());CONFIG.write_text(json.dumps(make_config(),indent=2)+'\n');return
 src=SOURCE.read_text();cfg=json.loads(CONFIG.read_text())
 with tempfile.TemporaryDirectory() as d:
  p=Path(d);f=p/'ref.cpp';f.write_text(CPP);exe=p/'ref'
  build,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(f),'-o',str(exe)],check=True,capture_output=True))
  prep,plan=timed(lambda:prepare_multi(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
  times={k:[] for k in ('cpp_tick','cpp_hand','glyph_prepared','glyph_session','glyph_cli')};want=None;diag=[]
  with MultiControlSession(plan) as session:
   for j in range(5):
    for k,args in [('cpp_tick',[]),('cpp_hand',['hand'])]:
     ms,r=timed(lambda:subprocess.run([str(exe),*args],check=True,capture_output=True,text=True));v=list(map(decode,r.stdout.splitlines()))
     if want is None:want=v
     else:assert want==v
     times[k].append(ms)
    for k,fn in [('glyph_prepared',lambda:MultiControlSession(plan).run(cfg)),('glyph_session',lambda:session.run(cfg))]:
     ms,r=timed(fn);assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want
     times[k].append(ms)
     if k=='glyph_session':diag.append([s['diagnostic'] for s in r['scenarios']])
    out=p/f'out-{j}.json';ms,_=timed(lambda:subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--output',str(out)],cwd=ROOT,check=True,capture_output=True))
    r=json.loads(out.read_text());assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want;times['glyph_cli'].append(ms)
 med={k:statistics.median(v) for k,v in times.items()}
 print(json.dumps({'exact':True,'workload':'53/59 clocks joint 3127, active period 59, 63-bit state, two 100M scenarios','cpp_compile_ms':build,'glyph_prepare_ms':prep,'raw_ms':times,'median_ms':med,'speedup_vs_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_prepared','glyph_session','glyph_cli')},'speedup_vs_hand':med['cpp_hand']/med['glyph_session'],'diagnostic':diag},indent=2))
if __name__=='__main__':main()
