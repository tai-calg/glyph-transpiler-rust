"""32-bit saturating up/down/hold/reset timer, no operand bus.
Independent C++ -O3 sequential and hand closed-form observer, arbitrary
explicit patterns, final state and all requested observations exact.
"""
import argparse,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,_tree,pack
from glyph.verified_bit_periodic import PACKED_PERIODIC_FORMAT
BITS=(0,1,3,7,12,19,25,31)
CPP=r'''
#include <cstdint>
#include <iostream>
#include <array>
#include <vector>
#include <string>
using U=uint64_t;using X=unsigned __int128;using W=uint32_t;
constexpr std::array<unsigned,8>B{0,1,3,7,12,19,25,31};
struct Obs{U c=0;int64_t on=-1,off=-1;void mark(U t,bool b){auto&f=b?on:off;if(f<0||t<U(f))f=t;}void add(U t,bool b){c+=b;mark(t,b);}};
struct R{W s;std::array<Obs,8>o;};
W step(W s,W u){if(u&4)return 0;if(!(u&1))return s;if(u&2)return s?s-1:0;return s==UINT32_MAX?s:s+1;}
R init(W s){R r{s,{}};for(unsigned j=0;j<B.size();j++)r.o[j].add(0,(s>>B[j])&1);return r;}
void tick(R&r,U t,W u){r.s=step(r.s,u);for(unsigned j=0;j<B.size();j++)r.o[j].add(t,(r.s>>B[j])&1);}
R seq(W s,U n,const std::vector<W>&p){auto r=init(s);U q=n/p.size(),tail=n%p.size(),t=0;
 for(U k=0;k<q;k++)for(W u:p)tick(r,++t,u);
 for(U i=0;i<tail;i++)tick(r,++t,p[i]);return r;}
X floors(U n,U m,U a,U b){X sum=0;for(;;){if(a>=m){sum+=X(n)*(n-1)/2*(a/m);a%=m;}if(b>=m){sum+=X(n)*(b/m);b%=m;}X y=X(a)*n+b;if(y<m)return sum;n=U(y/m);b=U(y%m);U t=m;m=a;a=t;}}
U count(U n,W first,W d,unsigned bit){U h=U(1)<<bit,m=h*2,a=U(d)%m,b=U(first)%m;return U(floors(n,h,a,b)-2*floors(n,m,a,b));}
U firsthit(U n,W first,W d,unsigned bit,bool want){U lo=1,hi=n;while(lo<hi){U mid=(lo+hi)/2,c=count(mid,first,d,bit);if(want?c>0:c<mid)hi=mid;else lo=mid+1;}return lo-1;}
using I=int64_t;constexpr I M=UINT32_MAX;
struct Map{I d,lo,hi;};
I clip(I v,I l,I h){return v<l?l:v>h?h:v;}
Map join(Map x,Map y){return {x.d+y.d,clip(x.lo+y.d,y.lo,y.hi),clip(x.hi+y.d,y.lo,y.hi)};}
Map op(W u){return u&4?Map{0,0,0}:Map{u&1?(u&2?-1:1):0,0,M};}
void emit(R&r,U n,I start,I d,U time,U stride){if(!n)return;for(unsigned j=0;j<B.size();j++){
 U c=count(n,W(start),W(d),B[j]);auto&o=r.o[j];o.c+=c;
 if(c)o.mark(time+firsthit(n,W(start),W(d),B[j],true)*stride,true);
 if(c<n)o.mark(time+firsthit(n,W(start),W(d),B[j],false)*stride,false);}}
U cap(I x,U n){return x<=0?0:U(x)>n?n:U(x);}
I ceilpos(I a,I b){return a<=0?0:(a+b-1)/b;}
void wave(R&r,U n,I start,I d,I l,I h,U time,U stride){
 if(!n)return;
 if(!d||l==h){emit(r,n,clip(start,l,h),0,time,stride);return;}
 U a,b;I x,y;
 // Derive interval boundaries directly via integer ceiling, unlike Glyph's
 // monotone binary-search implementation.
 if(d>0){a=cap(ceilpos(l-start,d),n);b=cap(ceilpos(h+1-start,d),n);x=l;y=h;}
 else{a=cap(ceilpos(start-h,-d),n);b=cap(ceilpos(start-l+1,-d),n);x=h;y=l;}
 emit(r,a,x,0,time,stride);emit(r,b-a,start+I(a)*d,d,time+a*stride,stride);emit(r,n-b,y,0,time+b*stride,stride);
}
R hand(W s,U n,const std::vector<W>&p){R r=init(s);U L=p.size(),q=n/L,tail=n%L;std::vector<Map> pre;Map f{0,0,M};
 for(auto u:p){f=join(f,op(u));pre.push_back(f);}I x=s;
 if(q){I x1=clip(x+f.d,f.lo,f.hi);
  for(U i=0;i<L;i++){Map g=pre[i];emit(r,1,clip(x+g.d,g.lo,g.hi),0,i+1,1);
   wave(r,q-1,x1+g.d,f.d,clip(f.lo+g.d,g.lo,g.hi),clip(f.hi+g.d,g.lo,g.hi),L+i+1,L);}
  x=clip(x1+I(q-1)*f.d,f.lo,f.hi);}
 r.s=W(x);
 for(U i=0;i<tail;i++)tick(r,q*L+i+1,p[i]);return r;}
int main(int argc,char**argv){std::ios::sync_with_stdio(false);std::cin.tie(nullptr);if(argc!=2)return 2;std::string mode=argv[1];
 U s,n,L,mask,u;while(std::cin>>s>>n>>L>>mask){std::vector<W>p;for(U i=0;i<L;i++){std::cin>>u;p.push_back(u);}
 auto r=mode=="seq"?seq(s,n,p):hand(s,n,p);std::cout<<r.s;for(auto o:r.o)std::cout<<" "<<o.c<<" "<<o.on<<" "<<o.off;std::cout<<"\n";}
}
'''
def main():
    a=argparse.ArgumentParser();a.add_argument('--cases',type=int,default=64);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_saturating_timer32.glyph';p=prepare(parse_compilation_model(src.read_text()),'step');st=_tree(p.cert['state_leaves']);names=['.'.join(p.cert['state_leaves'][j]) for j in BITS];rng=random.Random(67031)
    rows=[];lines=[];mask=sum(1<<j for j in BITS)
    for i in range(args.cases):
        s=rng.choice((rng.getrandbits(32),rng.randrange(100),2**32-1-rng.randrange(100)));n=100000000-i;L=7+i%19;pat=[rng.randrange(4) for _ in range(L)]
        if i%4==0:pat[rng.randrange(L)]=rng.randrange(4,8)
        rows.append(dict(name=str(i),ticks=n,initial_state_bits=s,period=[dict(ticks=1,input_bits=u) for u in pat],assertions=[]));lines.append(' '.join(map(str,(s,n,L,mask,*pat))))
    cfg=dict(format=PACKED_PERIODIC_FORMAT,observe=names,scenarios=rows);payload='\n'.join(lines)+'\n'
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(CPP);(f/'cfg.json').write_text(json.dumps(cfg,separators=(',',':')))
        t=time.perf_counter();subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True);cb=(time.perf_counter()-t)*1000
        cold={k:[] for k in ('auto','compiled')};builds=[];ref=None
        for i in range(3):
            dest=f/f'g{i}';t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--periodic','--output',str(dest),'--optimization','size'],check=True,capture_output=True,cwd=root);builds.append((time.perf_counter()-t)*1000)
            for mode in ('auto','compiled'):
                out=f/f'{mode}-{i}.json';t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(f/'cfg.json'),'--function','step','--output',str(out),'--bit-executor',mode],check=True,capture_output=True,cwd=root)
                wall=(time.perf_counter()-t)*1000;z=json.loads(out.read_text());actual=[]
                for r in z['scenarios']:
                    line=[pack(st,r['last_state'])]
                    for k in names:
                        q=r['observations'][k];line.extend((q['count_true'],-1 if q['first_true'] is None else q['first_true'],-1 if q['first_false'] is None else q['first_false']))
                    actual.append(' '.join(map(str,line)))
                actual='\n'.join(actual)+'\n'
                if ref is None:ref=actual
                assert actual==ref;cold[mode].append(dict(wall_ms=wall,prepare_ms=z['prepare_ms'],build_ms=z['build_ms'],execution_ms=z['execution_ms']))
            print('cold',cold,flush=True)
        subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(dest),'--verify'],check=True,capture_output=True,cwd=root)
        times={k:[] for k in ('glyph','hand','seq')}
        for i in range(9):
            for mode in (('glyph','hand') if i%2==0 else ('hand','glyph')):
                cmd=[str(dest/'engine')] if mode=='glyph' else [str(f/'x'),mode];t=time.perf_counter()
                r=subprocess.run(cmd,input=payload,text=True,capture_output=True,check=True);times[mode].append((time.perf_counter()-t)*1000);assert ref==r.stdout
        print('prebuilt',times,flush=True)
        t=time.perf_counter();r=subprocess.run([str(f/'x'),'seq'],input=payload,text=True,capture_output=True,check=True);times['seq'].append((time.perf_counter()-t)*1000);assert ref==r.stdout
    med={k:statistics.median(v) for k,v in times.items()};cm={k:statistics.median(x['wall_ms'] for x in v) for k,v in cold.items()};bm=statistics.median(builds)
    result=dict(exact=True,cases=len(rows),state_bits=32,input_bits=3,observed_bits=BITS,ticks_per_case=100000000,control_cofactors=8,artifact_build_ms=builds,cpp_build_ms=cb,cold=cold,cold_medians_ms=cm,run_ms=times,run_medians_ms=med,prebuilt_vs_seq=med['seq']/med['glyph'],build_vs_seq=med['seq']/(bm+med['glyph']),cold_vs_seq={k:med['seq']/v for k,v in cm.items()},hand_vs_native=med['hand']/med['glyph'])
    args.output.write_text(json.dumps(result,indent=2)+'\n');print(result,flush=True)
if __name__=='__main__':main()
