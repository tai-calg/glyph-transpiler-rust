#!/usr/bin/env python3
"""Exact 32-bit digital ALU: same event, bit counts/first, independent C++
-O3 sequential loop and independently written closed-form floor-sum.
Persistent sessions; build, source proof preparation and query separated.
"""
import argparse,json,random,statistics,subprocess,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_alu_sim import prepare,run
from glyph.verified_alu_native import NativeStats
BITS=(0,7,15,23,31,32)
CPP=r'''
#include <array>
#include <cstdint>
#include <iostream>
#include <chrono>
#include <string>
using U=uint64_t;using W=uint32_t;using X=unsigned __int128;
constexpr std::array<int,6> B{0,7,15,23,31,32};
struct Obs {U count=0;int64_t on=-1,off=-1;void add(U n,int b){count+=b;if(b && on<0)on=n;if(!b && off<0)off=n;}};
struct Out {U state;std::array<Obs,6> o;};
struct Case {U state,in,n,event,next;};
Out seq(Case c) {
 Out r{c.state,{}};for(int j=0;j<6;j++)r.o[j].add(0,(r.state>>B[j])&1);
 W s=W(c.state);U mark=c.state>>32&1;
 auto span=[&](U l,U h,U in){W a=W(in),d=(in>>33&1)?0:((in>>32&1)?W(-a):a);mark=in>>34&1;
  for(U t=l;t<h;t++){s+=d;U state=U(s)|(mark<<32);for(int j=0;j<6;j++)r.o[j].add(t+1,(state>>B[j])&1);}
 };
 span(0,c.event,c.in);span(c.event,c.n,c.next);r.state=U(s)|(mark<<32);return r;
}
X floor_sum(X n,X m,X a,X b){X z=0;while(true){if(a>=m){z+=(n-1)*n*(a/m)/2;a%=m;}if(b>=m){z+=n*(b/m);b%=m;}X y=a*n+b;if(y<m)return z;n=y/m;b=y%m;X tmp=m;m=a;a=tmp;}}
U bitcount(U n,W s,W d,int j){if(!n)return 0;X a=X(s)+d;return U(floor_sum(n,X(1)<<j,d,a)-2*floor_sum(n,X(1)<<(j+1),d,a));}
Out hand(Case c) {
 Out r{c.state,{}};for(int j=0;j<6;j++)r.o[j].add(0,(r.state>>B[j])&1);
 W s=W(c.state);U mark=c.state>>32&1;
 auto span=[&](U l,U h,U in){U n=h-l;W a=W(in),d=(in>>33&1)?0:((in>>32&1)?W(-a):a);mark=in>>34&1;
  for(int j=0;j<6;j++){auto& o=r.o[j];int bit=B[j];if(bit==32){o.count+=n*mark;if(mark&&o.on<0)o.on=l+1;if(!mark&&o.off<0)o.off=l+1;continue;}
    U z=bitcount(n,s,d,bit);o.count+=z;
    auto first=[&](bool want)->int64_t{if(want?z==0:z==n)return -1;U lo=1,hi=n;while(lo<hi){U mid=(lo+hi)/2,k=bitcount(mid,s,d,bit);if(want?k>0:k<mid)hi=mid;else lo=mid+1;}return l+lo;};
    if(o.on<0)o.on=first(true);
    if(o.off<0)o.off=first(false);
  }s+=W(n*U(d));
 };span(0,c.event,c.in);span(c.event,c.n,c.next);r.state=U(s)|(mark<<32);return r;
}
int main(){std::string mode;Case c;while(std::cin>>mode>>c.state>>c.in>>c.n>>c.event>>c.next){auto t=std::chrono::steady_clock::now();auto r=mode=="seq"?seq(c):hand(c);auto e=std::chrono::steady_clock::now();std::cout<<r.state;for(auto o:r.o)std::cout<<" "<<o.count<<" "<<o.on<<" "<<o.off;std::cout<<" "<<std::chrono::duration<double,std::milli>(e-t).count()<<std::endl;}}
'''
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--cases',type=int,default=6);args=parser.parse_args()
    if not 1<=args.cases<=128:raise ValueError('cases')
    root=Path(__file__).resolve().parents[1];m=parse_compilation_model((root/'examples/verified_nested_alu32.glyph').read_text())
    t=time.perf_counter();plan=prepare(m,'step');prep=(time.perf_counter()-t)*1000
    rng=random.Random(715);rows=[]
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);(p/'x.cpp').write_text(CPP);t=time.perf_counter();subprocess.run(['g++','-O3','-std=c++20',str(p/'x.cpp'),'-o',str(p/'x')],check=True);build=(time.perf_counter()-t)*1000
        proc=subprocess.Popen([str(p/'x')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1)
        t=time.perf_counter();native=NativeStats().__enter__();native_build=(time.perf_counter()-t)*1000
        try:
            for i in range(args.cases):
                s=rng.getrandbits(33);x=rng.getrandbits(32)|(i%2<<34);y=rng.getrandbits(32)|(1<<32)|((1-i%2)<<34);n=100_000_000;e=rng.randrange(10_000_000,90_000_000)
                t=time.perf_counter();z=run(plan,s,x,n,[(e,y)],BITS);glyph=(time.perf_counter()-t)*1000
                t=time.perf_counter();nz=run(plan,s,x,n,[(e,y)],BITS,stats_engine=native.stats,batch_stats_engine=native.batch);native_ms=(time.perf_counter()-t)*1000
                assert (nz['last_state_bits'],nz['observations'])==(z['last_state_bits'],z['observations'])
                flat=[z['last_state_bits']]
                for j in BITS:
                    a=z['observations'][j];flat.extend([a['count_true'],-1 if a['first_true'] is None else a['first_true'],-1 if a['first_false'] is None else a['first_false']])
                row={'glyph_ms':glyph,'native_ms':native_ms,'ticks':n,'event':e}
                for mode in ('seq','hand') if i%2==0 else ('hand','seq'):
                    t=time.perf_counter();proc.stdin.write(f'{mode} {s} {x} {n} {e} {y}\n');proc.stdin.flush();out=proc.stdout.readline().split();wall=(time.perf_counter()-t)*1000
                    if list(map(int,out[:-1]))!=flat:raise RuntimeError('source/independent C++ mismatch')
                    row[mode+'_wall_ms']=wall;row[mode+'_kernel_ms']=float(out[-1])
                rows.append(row);print('case',i,row,flush=True)
        finally:
            proc.stdin.close();proc.wait(timeout=10);native.__exit__(None,None,None)
    med={k:statistics.median(r[k] for r in rows) for k in rows[0] if k.endswith('_ms')}
    result={'exact':True,'independent_cases':len(rows),'observed_bits':BITS,'source_proof_prepare_ms':prep,'cpp_compile_ms':build,'native_kernel_build_ms':native_build,'rows':rows,'medians':med,'sequential_wall_speedup':med['seq_wall_ms']/med['glyph_ms'],'hand_wall_ratio':med['hand_wall_ms']/med['glyph_ms'],'native_vs_sequential':med['seq_wall_ms']/med['native_ms'],'native_vs_hand':med['hand_wall_ms']/med['native_ms'],'cold_batch_including_glyph_proof_and_native_build_vs_sequential_prebuilt':sum(r['seq_wall_ms'] for r in rows)/(prep+native_build+sum(r['native_ms'] for r in rows)),'scope':'prepared source-certified bit observer; initial+all post-steps, arbitrary held input changes; not whole app'}
    (Path.cwd()/'alu_sim_benchmark.json').write_text(json.dumps(result,indent=2)+'\n');print(result)
if __name__=='__main__':main()
