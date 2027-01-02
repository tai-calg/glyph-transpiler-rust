#!/usr/bin/env python3
"""Mixed arithmetic + two independent queue engines, same exact stream.

Measure both independently written -O3 sequential loop shapes (fused and
split) and the independent strong closed-form/orbit C++ implementation.
"""
import argparse,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,_tree,pack,unpack
from glyph.verified_bit_periodic import PERIODIC_FORMAT
from scripts.benchmark_verified_bit_periodic import CPP as ALU
from scripts.benchmark_verified_transaction_queue import CPP as QUEUE

BITS=(0,7,15,23,31,32,*range(33,47))
def cpp_source():
    a=ALU.split('int main(')[0]
    a=a.replace('U lo=1,hi=n-1;while(lo<hi)', 'U lo=1,hi=n>1?1:0;while(hi<n-1){U k=ones(hi+1,s,d,j);if(want?k>0:k<hi+1)break;lo=hi+1;hi=hi*2+1<n?hi*2+1:n-1;}while(lo<hi)')
    a=a.replace('auto a=first(q,s+offset,D,bit,c,true),b=first(q,s+offset,D,bit,c,false);','auto a=o.on<0||U(o.on)>i+1?first(q,s+offset,D,bit,c,true):-1,b=o.off<0||U(o.off)>i+1?first(q,s+offset,D,bit,c,false):-1;')
    q=QUEUE.split('int main(')[0]
    def body(s):return '\n'.join(x for x in s.splitlines() if not x.startswith('#include'))
    head='#include <array>\n#include <vector>\n#include <cstdint>\n#include <iostream>\n#include <string>\n'
    tail=r'''
using U=uint64_t;using W=uint32_t;
constexpr std::array<int,20> OBS{0,7,15,23,31,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46};
constexpr U MASK=@MASK@;
struct Mixed {U state=0;std::array<alu::Obs,20> o;};
struct Phase {alu::Phase a;unsigned q0,q1;};
Mixed fused(U initial,U n,const std::vector<Phase>&p){
 Mixed r{initial,{}};for(int j=0;j<20;j++)r.o[j].add(0,initial>>OBS[j]&1);
 W a=W(initial);U marker=initial>>32&1;unsigned x=initial>>33&127,y=initial>>40&127;
 U L=p.size(),q=n/L,tail=n%L,t=0;
 auto tick=[&](const Phase &z){a+=z.a.d;marker=z.a.flag;x=queue::step(x,z.q0);y=queue::step(y,z.q1);
 U s=U(a)|(marker<<32)|(U(x)<<33)|(U(y)<<40);++t;
 for(int j=0;j<20;j++)r.o[j].add(t,s>>OBS[j]&1);};
 for(U k=0;k<q;k++)for(auto&z:p)tick(z);
 for(U i=0;i<tail;i++)tick(p[i]);r.state=U(a)|(marker<<32)|(U(x)<<33)|(U(y)<<40);return r;
}
Mixed split(U initial,U n,const std::vector<Phase>&p,bool fast){
 std::vector<alu::Phase>a;std::vector<unsigned>x,y;for(auto z:p){a.push_back(z.a);x.push_back(z.q0);y.push_back(z.q1);}
 auto A=fast?alu::hand(initial&((U(1)<<33)-1),n,a):alu::seq(initial&((U(1)<<33)-1),n,a);
 auto X=fast?queue::hand(initial>>33&127,n,x):queue::seq(initial>>33&127,n,x);
 auto Y=fast?queue::hand(initial>>40&127,n,y):queue::seq(initial>>40&127,n,y);
 Mixed r{A.state|(U(X.state)<<33)|(U(Y.state)<<40),{}};
 for(int j=0;j<6;j++)r.o[j]=A.o[j];
 for(int j=0;j<7;j++){auto a=X.o[j],b=Y.o[j];r.o[j+6]={a.count,a.on,a.off};r.o[j+13]={b.count,b.on,b.off};}return r;
}
int main(int argc,char**argv){std::ios::sync_with_stdio(false);std::cin.tie(nullptr);if(argc!=2)return 2;std::string mode=argv[1];U s,n,k,mask,u;
 while(std::cin>>s>>n>>k>>mask){if(!k||k>4096||mask!=MASK)return 2;std::vector<Phase>p;
 for(U i=0;i<k;i++){std::cin>>u;W a=W(u);W d=(u>>33&1)?0:((u>>32&1)?W(-a):a);p.push_back({{d,u>>34&1},unsigned(u>>35&7),unsigned(u>>38&7)});}
 auto r=mode=="fused"?fused(s,n,p):split(s,n,p,mode=="hand");std::cout<<r.state;for(auto o:r.o)std::cout<<" "<<o.count<<" "<<o.on<<" "<<o.off;std::cout<<std::endl;}}
'''
    return head+'namespace alu {\n'+body(a)+'\n}\nnamespace queue {\n'+body(q)+'\n}\n'+tail.replace('@MASK@',str(sum(1<<j for j in BITS))+'ULL')

def main():
    a=argparse.ArgumentParser();a.add_argument('--cases',type=int,default=64);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    if not 1<=args.cases<=128:raise ValueError('cases')
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_mixed_alu_queue.glyph';p=prepare(parse_compilation_model(src.read_text()),'step')
    st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);paths=['.'.join(p.cert['state_leaves'][j]) for j in BITS]
    rng=random.Random(3396);rows=[];ss=[];mask=sum(1<<j for j in BITS)
    for i in range(args.cases):
        s=rng.getrandbits(47);n=100000000-i;L=7+i%13
        pat=[]
        for j in range(L):
            u=rng.getrandbits(35)|(rng.randrange(4)<<35)|(rng.randrange(4)<<38)
            if i%5==0 and j==3:u|=4<<35
            if i%7==0 and j==5:u|=4<<38
            pat.append(u)
        rows.append((s,n,L,mask,*pat));ss.append({'name':str(i),'ticks':n,'initial_state':unpack(st,s),'period':[{'ticks':1,'input':unpack(it,u)} for u in pat],'assertions':[]})
    cfg={'format':PERIODIC_FORMAT,'observe':paths,'scenarios':ss};payload=''.join(' '.join(map(str,r))+'\n' for r in rows)
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(cpp_source());(f/'config.json').write_text(json.dumps(cfg));t=time.perf_counter()
        subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True);cpp_build=(time.perf_counter()-t)*1000
        builds={k:[] for k in ('size','speed')};bins={};run_times={k:[] for k in ('size','speed','hand','split','fused')};generic={k:[] for k in ('auto','compiled')};ref=None
        for i in range(3):
            for k in ('size','speed') if i%2==0 else ('speed','size'):
                dest=f/f'{k}-{i}';t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(dest),'--periodic','--optimization',k],check=True,capture_output=True,cwd=root)
                builds[k].append((time.perf_counter()-t)*1000);bins[k]=dest/'engine'
            for mode in ('auto','compiled'):
                out=f/f'cli-{mode}-{i}.json';t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(f/'config.json'),'--function','step','--output',str(out),'--bit-executor',mode],check=True,capture_output=True,cwd=root)
                wall=(time.perf_counter()-t)*1000;z=json.loads(out.read_text());actual=[]
                for r in z['scenarios']:
                    line=[pack(st,r['last_state'])]
                    for k in paths:
                        o=r['observations'][k];line.extend((o['count_true'],-1 if o['first_true'] is None else o['first_true'],-1 if o['first_false'] is None else o['first_false']))
                    actual.append(' '.join(map(str,line)))
                actual='\n'.join(actual)+'\n'
                if ref is None:ref=actual
                if actual!=ref:raise RuntimeError('typed hybrid mismatch')
                generic[mode].append({'wall_ms':wall,'prepare_ms':z['prepare_ms'],'build_ms':z['build_ms'],'execution_ms':z['execution_ms'],'execution_plan':z['execution_plan']['mode']})
        print('builds',builds,'typed',generic,flush=True)
        for k in bins:subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(bins[k].parent),'--verify'],check=True,capture_output=True,cwd=root)
        modes=('size','speed','hand')
        for i in range(9):
            for mode in modes[i%3:]+modes[:i%3]:
                cmd=[str(bins[mode])] if mode!='hand' else [str(f/'x'),'hand']
                t=time.perf_counter();r=subprocess.run(cmd,input=payload,text=True,capture_output=True,check=True);run_times[mode].append((time.perf_counter()-t)*1000)
                if r.stdout!=ref:raise RuntimeError('hybrid standalone/hand mismatch '+mode)
        print('prebuilt',run_times,flush=True)
        for mode in ('split','fused'):
            t=time.perf_counter();r=subprocess.run([str(f/'x'),mode],input=payload,text=True,capture_output=True,check=True);run_times[mode].append((time.perf_counter()-t)*1000)
            if r.stdout!=ref:raise RuntimeError('hybrid sequential mismatch '+mode)
            print(mode,run_times[mode],flush=True)
        native_plan=json.loads((bins['size'].parent/'certificate.json').read_text())['native_plan']
    med={k:statistics.median(v) for k,v in run_times.items()};bmed={k:statistics.median(v) for k,v in builds.items()};gmed={k:statistics.median(x['wall_ms'] for x in v) for k,v in generic.items()};seq=min(med['split'],med['fused'])
    out={'exact':True,'cases':len(rows),'ticks_range':[min(r[1] for r in rows),max(r[1] for r in rows)],'period_range':[min(r[2] for r in rows),max(r[2] for r in rows)],'state_bits':47,'input_bits':41,'observed_bits':BITS,'native_plan':native_plan,'glyph_compile_ms':builds,'glyph_compile_median_ms':bmed,'cpp_compile_ms':cpp_build,'runtime_ms':run_times,'runtime_median_ms':med,'typed_cold_ms':generic,'typed_cold_median_ms':gmed,'seq_baseline_ms':seq,'typed_cold_vs_fastest_prebuilt_seq':{k:seq/v for k,v in gmed.items()},'compiled_cold_vs_fastest_prebuilt_seq':{k:seq/(v+med[k]) for k,v in bmed.items()},'prebuilt_vs_fastest_seq':{k:seq/med[k] for k in builds},'prebuilt_vs_hand':{k:med['hand']/med[k] for k in builds},'scope':'47-bit mixed independent modular + two nonlinear queue states, identical all 20 observations/final, 3 builds/typed cold, 9 repeated prebuilt, both optimized fused/split sequential baselines; not general software or machine code proof'}
    args.output.write_text(json.dumps(out,indent=2)+'\n');print(out,flush=True)
if __name__=='__main__':main()
