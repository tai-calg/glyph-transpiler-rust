#!/usr/bin/env python3
"""Dense periodic control input workload, identical complete observation contract."""
import argparse,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,_tree,unpack,pack
from glyph.verified_bit_periodic import PERIODIC_FORMAT
from scripts.benchmark_verified_alu_sim import BITS

CPP=r'''
#include <array>
#include <vector>
#include <cstdint>
#include <iostream>
#include <string>
using U=uint64_t;using W=uint32_t;using X=unsigned __int128;
constexpr std::array<int,6> B{0,7,15,23,31,32};
struct Obs {U count=0;int64_t on=-1,off=-1;void add(U t,int b){count+=b;if(b&&on<0)on=t;if(!b&&off<0)off=t;}void merge(U c,int64_t a,int64_t b){count+=c;if(a>=0&&(on<0||a<on))on=a;if(b>=0&&(off<0||b<off))off=b;}};
struct Out {U state=0;std::array<Obs,6> o;};
struct Phase {W d;U flag;};
Out seq(U initial,U n,const std::vector<Phase>&p){
 Out r{initial,{}};for(int j=0;j<6;j++)r.o[j].add(0,(initial>>B[j])&1);
 W s=W(initial);U l=p.size(),q=n/l,tail=n%l,t=0,flag=initial>>32&1;
 for(U k=0;k<q;k++)for(auto z:p){s+=z.d;flag=z.flag;U state=U(s)|(flag<<32);++t;for(int j=0;j<6;j++)r.o[j].add(t,state>>B[j]&1);}
 for(U k=0;k<tail;k++){auto z=p[k];s+=z.d;flag=z.flag;U state=U(s)|(flag<<32);++t;for(int j=0;j<6;j++)r.o[j].add(t,state>>B[j]&1);}
 r.state=U(s)|(flag<<32);return r;
}
X fs(X n,X m,X a,X b){X z=0;while(true){if(a>=m){z+=(n-1)*n*(a/m)/2;a%=m;}if(b>=m){z+=n*(b/m);b%=m;}X y=a*n+b;if(y<m)return z;n=y/m;b=y%m;X tmp=m;m=a;a=tmp;}}
U ones(U n,W s,W d,int j){if(!n)return 0;X a=s;return U(fs(n,X(1)<<j,d,a)-2*fs(n,X(1)<<(j+1),d,a));}
int64_t first(U n,W s,W d,int j,U c,bool want){
 if(want?c==0:c==n)return -1;if(((s>>j)&1)==want)return 0;
 U lo=1,hi=n-1;while(lo<hi){U mid=(lo+hi)/2,k=ones(mid+1,s,d,j);if(want?k>0:k<mid+1)hi=mid;else lo=mid+1;}
 return lo;
}
Out hand(U initial,U n,const std::vector<Phase>&p){
 Out r{initial,{}};for(int j=0;j<6;j++)r.o[j].add(0,(initial>>B[j])&1);
 W s=W(initial),D=0;U l=p.size(),q=n/l,tail=n%l;for(auto z:p)D+=z.d;
 W offset=0;U flag=initial>>32&1;
 for(U i=0;i<l;i++){offset+=p[i].d;
 if(q)for(int j=0;j<6;j++){auto& o=r.o[j];int bit=B[j];
 if(bit==32){auto b=p[i].flag;o.merge(q*b,b?i+1:-1,b?-1:i+1);continue;}
 U c=ones(q,s+offset,D,bit);auto a=first(q,s+offset,D,bit,c,true),b=first(q,s+offset,D,bit,c,false);
 o.merge(c,a<0?-1:a*l+i+1,b<0?-1:b*l+i+1);
 }}
 s+=W(q*U(D));if(q)flag=p.back().flag;
 for(U i=0;i<tail;i++){s+=p[i].d;flag=p[i].flag;U t=q*l+i+1,state=U(s)|(flag<<32);for(int j=0;j<6;j++)r.o[j].add(t,state>>B[j]&1);}
 r.state=U(s)|(flag<<32);return r;
}
int main(int argc,char**argv){std::ios::sync_with_stdio(false);std::cin.tie(nullptr);if(argc!=2)return 2;bool sequential=std::string(argv[1])=="seq";U s,n,k,u;
 while(std::cin>>s>>n>>k){if(!k||k>4096)return 2;std::vector<Phase>p;
 for(U i=0;i<k;i++){std::cin>>u;W a=W(u);W d=(u>>33&1)?0:((u>>32&1)?W(-a):a);p.push_back({d,u>>34&1});}
 auto r=sequential?seq(s,n,p):hand(s,n,p);std::cout<<r.state;for(auto o:r.o)std::cout<<" "<<o.count<<" "<<o.on<<" "<<o.off;std::cout<<std::endl;}}
'''
def main():
    a=argparse.ArgumentParser();a.add_argument('--cases',type=int,default=64);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    if not 1<=args.cases<=128:raise ValueError('cases')
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_nested_alu32.glyph';p=prepare(parse_compilation_model(src.read_text()),'step')
    st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);paths=['.'.join(p.cert['state_leaves'][j]) for j in BITS]
    rng=random.Random(781);rows=[];ss=[]
    for i in range(args.cases):
        s=rng.getrandbits(33);n=100_000_000-i;length=7+i%13;pattern=[rng.getrandbits(35) for _ in range(length)];rows.append((s,n,length,*pattern))
        ss.append({'name':str(i),'ticks':n,'initial_state':unpack(st,s),'period':[{'ticks':1,'input':unpack(it,u)} for u in pattern],'assertions':[]})
    cfg={'format':PERIODIC_FORMAT,'observe':paths,'scenarios':ss};payload=''.join(' '.join(map(str,r))+'\n' for r in rows)
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(CPP);(f/'scenarios.json').write_text(json.dumps(cfg))
        t=time.perf_counter();subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True);cpp_build=(time.perf_counter()-t)*1000
        times={};reference=None
        for mode in ('reference','native','auto'):
            ms=[]
            for rep in range(3):
                dest=f/f'{mode}-{rep}.json';t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(f/'scenarios.json'),'--function','step','--output',str(dest),'--bit-executor',mode],check=True,capture_output=True,cwd=root)
                wall=(time.perf_counter()-t)*1000;z=json.loads(dest.read_text());actual=[]
                for r in z['scenarios']:
                    l=[pack(st,r['last_state'])]
                    for k in paths:
                        a=r['observations'][k];l.extend((a['count_true'],-1 if a['first_true'] is None else a['first_true'],-1 if a['first_false'] is None else a['first_false']))
                    actual.append(' '.join(map(str,l)))
                actual='\n'.join(actual)+'\n'
                if reference is None:reference=actual
                if actual!=reference:raise RuntimeError('Glyph periodic mismatch')
                ms.append({'wall_ms':wall,'prepare_ms':z['prepare_ms'],'build_ms':z['build_ms'],'execution_ms':z['execution_ms'],'orbit_steps':z['boundary_orbit_steps'],'native':z['native_modular']})
            times[mode]=ms;print(mode,ms,flush=True)
        for mode in ('hand','seq'):
            t=time.perf_counter();r=subprocess.run([str(f/'x'),mode],input=payload,text=True,capture_output=True,check=True);wall=(time.perf_counter()-t)*1000
            if r.stdout!=reference:
                for i,(a,b) in enumerate(zip(r.stdout.splitlines(),reference.splitlines())):
                    if a!=b:print('mismatch',mode,i,a,b,flush=True);break
                raise RuntimeError('periodic C++ mismatch')
            times[mode]=wall;print(mode,wall,flush=True)
    med={k:statistics.median(x['wall_ms'] for x in times[k]) for k in ('reference','native','auto')}
    out={'exact':True,'cases':len(rows),'ticks_range':[min(r[1] for r in rows),max(r[1] for r in rows)],'period_range':[min(r[2] for r in rows),max(r[2] for r in rows)],'observe_bits':BITS,'cold_ms':times,'glyph_cold_median_ms':med,'cpp_compile_ms':cpp_build,'cold_vs_prebuilt_seq':{k:times['seq']/v for k,v in med.items()},'cold_vs_prebuilt_hand':{k:times['hand']/v for k,v in med.items()},'scope':'dense periodic held inputs, exact all selected counts/earliest and final, full CLI including source proof/input/output; no general application or machine-code proof claim'}
    args.output.write_text(json.dumps(out,indent=2)+'\n');print(out,flush=True)
if __name__=='__main__':main()
