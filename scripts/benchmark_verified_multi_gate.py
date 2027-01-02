#!/usr/bin/env python3
"""Four periodic necessary gates; active residues solved without LCM scan.
An independent C++ reference compares full state and root observations.
"""
import json,statistics,subprocess,sys,tempfile,math
from pathlib import Path
from benchmark_verified_joint_feedback import ROOT,timed
from glyph.compilation import CompilationPipeline
from glyph.verified_multi_control import prepare_multi,MultiControlSession
PERIODS=(17,19,23,29);N=100_000_000
SOURCE=ROOT/'examples/verified_multi_gate.glyph';CONFIG=ROOT/'examples/verified_multi_gate_scenarios.json'
def make_source(periods=PERIODS,bits=63):
 s='*Ctrl(reset:B,hold:B)\n'
 for k,n in enumerate(periods):
  ty=f'Phase{k}';v=[f'P{k}X{i}' for i in range(n)]
  s+=f'+{ty}='+'|'.join(v)+'\n'+f'*C{k}(phase:{ty},gate:B)\n>ctrl{k}(s:C{k},x:Ctrl):C{k}\n'
  s+=f'  x.reset >> C{k}({v[0]},true)\n  x.hold >> s\n'
  s+=''.join(f'  s.phase=={v[i]} >> C{k}({v[i+1]},false)\n' for i in range(n-1))
  s+=f'  _ >> C{k}({v[0]},true)\n'
 s+='*Data('+','.join(f'a{i}:B' for i in range(bits))+')\n'
 s+='*Drive('+','.join(f'g{k}:B' for k in range(len(periods)))+',inject:B)\n*Ext(inject:B)\n'
 s+='>data_step(s:Data,x:Drive):Data\n  '+'&'.join(f'x.g{k}' for k in range(len(periods)))+' >> Data('+','.join(f's.a{i}' for i in range(1,bits))+f',((s.a0!=s.a{bits//2})!=x.inject))\n  _ >> s\n'
 s+='*Top('+','.join(f'c{k}:C{k}' for k in range(len(periods)))+',data:Data)\n*Input(control:Ctrl,ext:Ext)\n>step(s:Top,x:Input):Top\n  _ >> Top('+','.join(f'ctrl{k}(s.c{k},x.control)' for k in range(len(periods)))+',data_step(s.data,Drive('+','.join(f's.c{k}.gate' for k in range(len(periods)))+',x.ext.inject)))\n'
 return s
def make_config(periods=PERIODS,bits=63,n=N):
 c={'format':'glyph.verified-multi-control.scenarios.v1','components':{**{f'c{k}':{'backend':'finite','queries':[]} for k in range(len(periods))},'data':{'backend':'affine','queries':[{'name':'head','fields':['a0'],'value':True},{'name':'tail','fields':[f'a{bits-1}'],'value':False}]}},'scenarios':[]}
 for i in range(2):
  phase=[0]*len(periods) if not i else [(k+3)%p for k,p in enumerate(periods)]
  s={'name':f'gate-{i}','ticks':n,'initial_state':{**{f'c{k}':{'phase':f'P{k}X{x}','gate':x==0} for k,x in enumerate(phase)},'data':{f'a{j}':j in ((0,2) if i else (0,)) for j in range(bits)}},
     'initial_input':{'control':{'reset':False,'hold':False},'ext':{'inject':False}},'events':[],'assertions':{k:[] for k in c['components']}}
  if i and n>1003:s['events']=[{'tick':1003,'set':{'ext':{'inject':True}}}]
  c['scenarios'].append(s)
 return c
CPP=r'''
#include <array>
#include <bit>
#include <cstdint>
#include <iostream>
#include <string>
using U=uint64_t;constexpr U N=100000000,C=1ULL<<63,MASK=C-1,L=17*19*23*29;
constexpr std::array<unsigned,4> P{{17,19,23,29}};
struct Count{U n=0;int64_t first=-1;void add(U t,U c=1){if(c){n+=c;if(first<0||t<U(first))first=t;}}void print(){std::cout<<n<<" "<<first<<" ";}};
struct Obs{std::array<std::array<Count,29>,4> phase;std::array<std::array<Count,2>,4> gate;std::array<std::array<int64_t,2>,2> q{{{{-1,-1}},{{-1,-1}}}};
 void control(const std::array<unsigned,4>& s,U t){for(unsigned k=0;k<4;++k){phase[k][s[k]].add(t);gate[k][s[k]==0].add(t);}}
 void data(U z,U t){bool h[2]={bool(z&1),!(z>>62&1)};for(int j=0;j<2;++j)if(q[j][h[j]?0:1]<0)q[j][h[j]?0:1]=t;}
 void print(const std::array<unsigned,4>&s,U z){for(auto v:s)std::cout<<v<<" ";std::cout<<(z&MASK)<<" ";for(unsigned k=0;k<4;++k){for(unsigned i=0;i<P[k];++i)phase[k][i].print();for(auto&v:gate[k])v.print();}for(auto&v:q)std::cout<<v[0]<<" "<<v[1]<<" ";std::cout<<"\n";}
};
U step(U z,bool inj){return C|((z&MASK)>>1)|(((z^(z>>31)^U(inj))&1)<<62);}
using Mat=std::array<U,64>;
U apply_gf(const Mat&m,U x){U z=0;while(x){unsigned j=std::countr_zero(x);z^=m[j];x&=x-1;}return z;}
Mat compose(const Mat&a,const Mat&b){Mat c;for(unsigned j=0;j<64;++j)c[j]=apply_gf(a,b[j]);return c;}
Mat matrix(bool inj){Mat m;U off=step(C,inj);for(unsigned j=0;j<63;++j)m[j]=step(C|(1ULL<<j),inj)^off;m[63]=off;return m;}
U jump(Mat m,U z,U n){while(n){if(n&1)z=apply_gf(m,z);n>>=1;if(n)m=compose(m,m);}return z;}
void run(int sc,bool hand){
 std::array<unsigned,4> s{{0,0,0,0}};if(sc)s={{3,4,5,6}};const auto start=s;U z=C|1|(sc?4:0),cursor=0;Obs o;o.data(z,0);bool inj=false;
 U residue=0;
 if(hand){
  // Independently find the unique residue by search over one 215441-step cycle.
  for(;residue<L;++residue){bool good=true;for(unsigned k=0;k<4;++k)good&=(start[k]+residue)%P[k]==0;if(good)break;}
  if(residue==L)throw 1;
  for(unsigned k=0;k<4;++k)for(unsigned p=0;p<P[k];++p){U first=(p+P[k]-start[k])%P[k];U count=1+(N-first)/P[k];o.phase[k][p].add(first,count);o.gate[k][p==0].add(first,count);}
 }else o.control(s,0);
 auto span=[&](U end){
  if(!hand){for(U t=cursor;t<end;++t){if(!(s[0]|s[1]|s[2]|s[3]))z=step(z,inj);for(unsigned k=0;k<4;++k)s[k]=(s[k]+1)%P[k];o.control(s,t+1);o.data(z,t+1);}}
  else {
   U first=cursor+(residue+L-cursor%L)%L;
   U n=first<end?1+(end-1-first)/L:0,k=std::min<U>(n,64);
   for(U j=0;j<k;++j){z=step(z,inj);o.data(z,first+j*L+1);}
   if(n>k)z=jump(matrix(inj),z,n-k);
   for(unsigned j=0;j<4;++j)s[j]=(start[j]+end)%P[j];
  }cursor=end;
 };
 if(sc){span(1003);inj=true;span(N);}else span(N);
 o.print(s,z);
}
int main(int argc,char**argv){bool h=argc==2&&std::string(argv[1])=="hand";for(int sc=0;sc<2;++sc)run(sc,h);}
'''
def decode(line):
 t=iter(map(int,line.split()));s=[next(t) for _ in PERIODS];z=next(t)
 state={**{f'c{k}':{'phase':f'P{k}X{x}','gate':x==0} for k,x in enumerate(s)},'data':{f'a{j}':bool(z>>j&1) for j in range(63)}}
 def f():x=next(t);return None if x<0 else x
 o={}
 for k,p in enumerate(PERIODS):
  h=[[(next(t),f()) for _ in range(n)] for n in (p,2)];o[f'c{k}']={'counts':[[v[0] for v in row] for row in h],'first_tick':[[v[1] for v in row] for row in h]}
 o['data']={'queries':{k:{'first_hit':f(),'first_miss':f()} for k in ('head','tail')}};assert next(t,None) is None
 return state,o
def main():
 if '--make-example' in sys.argv:
  SOURCE.write_text(make_source());CONFIG.write_text(json.dumps(make_config(),indent=2)+'\n');return
 src=SOURCE.read_text();cfg=json.loads(CONFIG.read_text())
 with tempfile.TemporaryDirectory() as d:
  p=Path(d);f=p/'ref.cpp';f.write_text(CPP);exe=p/'sim';build,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(f),'-o',str(exe)],check=True,capture_output=True))
  prep,plan=timed(lambda:prepare_multi(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
  times={k:[] for k in ('cpp_tick','cpp_hand','glyph_prepared','glyph_session','glyph_cli')};want=None;diag=[]
  with MultiControlSession(plan) as s:
   for j in range(3):
    for k,args in [('cpp_tick',[]),('cpp_hand',['hand'])]:
     ms,r=timed(lambda:subprocess.run([str(exe),*args],check=True,capture_output=True,text=True));v=list(map(decode,r.stdout.splitlines()))
     if want is None:want=v
     else:assert v==want
     times[k].append(ms)
    for k,fn in [('glyph_prepared',lambda:MultiControlSession(plan).run(cfg)),('glyph_session',lambda:s.run(cfg))]:
     ms,r=timed(fn);assert r['all_pass'] and [(x['last_state'],x['observations']) for x in r['scenarios']]==want;times[k].append(ms)
     if k=='glyph_session':diag.append([x['diagnostic'] for x in r['scenarios']])
    out=p/f'out-{j}.json';ms,_=timed(lambda:subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--output',str(out)],cwd=ROOT,check=True,capture_output=True))
    r=json.loads(out.read_text());assert r['all_pass'] and [(x['last_state'],x['observations']) for x in r['scenarios']]==want;times['glyph_cli'].append(ms)
 med={k:statistics.median(v) for k,v in times.items()}
 print(json.dumps({'exact':True,'periods':PERIODS,'joint_period':math.prod(PERIODS),'ticks_per_scenario':N,'cpp_compile_ms':build,'glyph_prepare_ms':prep,'raw_ms':times,'median_ms':med,'speedup_vs_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_prepared','glyph_session','glyph_cli')},'speedup_vs_hand':med['cpp_hand']/med['glyph_session'],'diagnostic':diag},indent=2))
if __name__=='__main__':main()
