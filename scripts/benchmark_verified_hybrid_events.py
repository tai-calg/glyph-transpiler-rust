#!/usr/bin/env python3
"""Arbitrary timestamped mixed input events, sparse and dense profiles.

Independent optimized C++ fused and split tick simulation vs strongest
manual span-specialized C++; native and C++ use identical decimal streams.
"""
import argparse,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,_tree,pack,unpack,FORMAT
from scripts.benchmark_verified_hybrid_periodic import cpp_source,BITS

def cpp():
    # Reuse independently written queue + ALU namespace definitions,
    # not any generated Glyph code.
    base=cpp_source().split('using U=uint64_t;using W=uint32_t;\nconstexpr std::array<int,20> OBS')[0]
    return base+r'''
using U=uint64_t;using W=uint32_t;
constexpr std::array<int,20> OBS{0,7,15,23,31,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46};
constexpr U MASK=@MASK@;
struct Mixed {U state=0;std::array<alu::Obs,20> o;};
struct Event{U t,u;};
W delta(U u){W a=W(u);return (u>>33&1)?0:((u>>32&1)?W(-a):a);}
Mixed start(U s){Mixed r{s,{}};for(int j=0;j<20;j++)r.o[j].add(0,s>>OBS[j]&1);return r;}
Mixed fused(U initial,U input,U n,const std::vector<Event>&es){
 Mixed r=start(initial);W a=W(initial);U marker=initial>>32&1;unsigned x=initial>>33&127,y=initial>>40&127;U t=0;
 auto span=[&](U end,U u){W d=delta(u);U flag=u>>34&1;unsigned p=u>>35&7,q=u>>38&7;
 for(;t<end;){a+=d;marker=flag;x=queue::step(x,p);y=queue::step(y,q);U s=U(a)|(marker<<32)|(U(x)<<33)|(U(y)<<40);++t;
 for(int j=0;j<20;j++)r.o[j].add(t,s>>OBS[j]&1);}};
 for(auto e:es){span(e.t,input);input=e.u;}span(n,input);
 r.state=U(a)|(marker<<32)|(U(x)<<33)|(U(y)<<40);return r;
}
void append(alu::Obs&o,U origin,U initial_bit,U count,int64_t on,int64_t off){
 o.count+=count-initial_bit;
 if(on>=0&&o.on<0)o.on=origin+on;
 if(off>=0&&o.off<0)o.off=origin+off;
}
Mixed split(U initial,U input,U n,const std::vector<Event>&es,bool fast){
 Mixed r=start(initial);W a=W(initial);unsigned x=initial>>33&127,y=initial>>40&127;U marker=initial>>32&1;
 U start=0;W d=delta(input);
 auto word=[&](U end){U span=end-start;if(!span)return;
 std::vector<alu::Phase> p{{d,0}};auto z=fast?alu::hand(a,span,p):alu::seq(a,span,p);
 for(int j=0;j<5;j++){auto o=z.o[j];append(r.o[j],start,a>>OBS[j]&1,o.count,o.on,o.off);}
 a=W(z.state);start=end;};
 for(auto e:es){W v=delta(e.u);if(v==d)continue;word(e.t);d=v;}word(n);
 start=0;unsigned m=input>>34&1;
 auto mark=[&](U end){U len=end-start;if(!len)return;auto&o=r.o[5];o.count+=len*m;if(m&&o.on<0)o.on=start+1;if(!m&&o.off<0)o.off=start+1;marker=m;start=end;};
 for(auto e:es){unsigned v=e.u>>34&1;if(v==m)continue;mark(e.t);m=v;}mark(n);
 auto queue_run=[&](unsigned &state,unsigned shift,int slot){U qstart=0;unsigned u=input>>shift&7;
 auto span=[&](U end){U len=end-qstart;if(!len)return;std::vector<unsigned> p{u};auto z=fast?queue::hand(state,len,p):queue::seq(state,len,p);
 for(int j=0;j<7;j++){auto o=z.o[j];append(r.o[slot+j],qstart,state>>j&1,o.count,o.on,o.off);}state=z.state;qstart=end;};
 for(auto e:es){unsigned v=e.u>>shift&7;if(v==u)continue;span(e.t);u=v;}span(n);};
 queue_run(x,35,6);queue_run(y,38,13);r.state=U(a)|(marker<<32)|(U(x)<<33)|(U(y)<<40);return r;
}
int main(int argc,char**argv){std::ios::sync_with_stdio(false);std::cin.tie(nullptr);if(argc!=2)return 2;std::string mode=argv[1];U s,u,n,k,mask;
 while(std::cin>>s>>u>>n>>k>>mask){if(k>100000||mask!=MASK)return 2;std::vector<Event> es;
 for(U i=0;i<k;i++){Event e;std::cin>>e.t>>e.u;es.push_back(e);}
 auto r=mode=="fused"?fused(s,u,n,es):split(s,u,n,es,mode=="hand");std::cout<<r.state;for(auto o:r.o)std::cout<<" "<<o.count<<" "<<o.on<<" "<<o.off;std::cout<<std::endl;}}
'''.replace('@MASK@',str(sum(1<<j for j in BITS))+'ULL')
def main():
    a=argparse.ArgumentParser();a.add_argument('--profile',choices=('sparse','dense'),required=True);a.add_argument('--cases',type=int,default=64);a.add_argument('--output',type=Path,required=True);a.add_argument('--packed',action='store_true');args=a.parse_args()
    if not 1<=args.cases<=128 or args.profile=='dense' and args.cases>40:raise ValueError('cases')
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_mixed_alu_queue.glyph';p=prepare(parse_compilation_model(src.read_text()),'step')
    st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);paths=['.'.join(p.cert['state_leaves'][j]) for j in BITS];mask=sum(1<<j for j in BITS)
    rng=random.Random(5901 if args.profile=='sparse' else 912);rows=[];ss=[];event_count=0
    for i in range(args.cases):
        s=rng.getrandbits(47);u=rng.getrandbits(41);n=100000000-i if args.profile=='sparse' else 10000+i
        ne=31+i%17 if args.profile=='sparse' else 5000
        ticks=sorted(rng.sample(range(1,n),ne));es=[];cur=u
        for k,t in enumerate(ticks):
            # Only one independent subsystem changes at each irregular event.
            if k%3==0:cur=(cur&~((1<<35)-1))|rng.getrandbits(35)
            elif k%3==1:cur=(cur&~(7<<35))|(rng.getrandbits(3)<<35)
            else:cur=(cur&~(7<<38))|(rng.getrandbits(3)<<38)
            es.append((t,cur))
        rows.append((s,u,n,len(es),mask,*(v for e in es for v in e)));event_count+=len(es)
        ss.append({'name':str(i),'ticks':n,'initial_state_bits':s,'initial_input_bits':u,'events':[list(e) for e in es],'assertions':[]} if args.packed else {'name':str(i),'ticks':n,'initial_state':unpack(st,s),'initial_input':unpack(it,u),'events':[{'tick':t,'input':unpack(it,v)} for t,v in es],'assertions':[]})
    cfg={'format':'glyph.verified-bit-packed.scenarios.v1' if args.packed else FORMAT,'observe':paths,'scenarios':ss};payload=''.join(' '.join(map(str,r))+'\n' for r in rows)
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(cpp());(f/'config.json').write_text(json.dumps(cfg,separators=(',',':')));t=time.perf_counter()
        subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True);cpp_build=(time.perf_counter()-t)*1000
        builds=[];bin=None;times={k:[] for k in ('glyph','hand','split','fused')};typed={k:[] for k in ('auto','compiled')};ref=None;diag=None
        for i in range(3):
            dest=f/f'g-{i}';t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(dest),'--optimization','size'],check=True,capture_output=True,cwd=root);builds.append((time.perf_counter()-t)*1000);bin=dest/'engine'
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
                if actual!=ref:raise RuntimeError('typed event mismatch')
                typed[mode].append({'wall_ms':wall,'prepare_ms':z['prepare_ms'],'build_ms':z['build_ms'],'execution_ms':z['execution_ms'],'execution_plan':z['execution_plan']['mode'],'native_stats':z['execution_diagnostics']})
                if mode=='compiled':diag=z['execution_diagnostics']
            print('builds',builds,'typed',typed,flush=True)
        subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(bin.parent),'--verify'],check=True,capture_output=True,cwd=root)
        modes=('glyph','hand') if args.profile=='sparse' else ('glyph','hand','split','fused')
        for i in range(9):
            for mode in modes[i%len(modes):]+modes[:i%len(modes)]:
                cmd=[str(bin)] if mode=='glyph' else [str(f/'x'),mode]
                t=time.perf_counter();r=subprocess.run(cmd,input=payload,text=True,capture_output=True,check=True);times[mode].append((time.perf_counter()-t)*1000)
                if r.stdout!=ref:raise RuntimeError('event standalone/hand mismatch '+mode)
        print('prebuilt',times,flush=True)
        if args.profile=='sparse':
            for mode in ('split','fused'):
                t=time.perf_counter();r=subprocess.run([str(f/'x'),mode],input=payload,text=True,capture_output=True,check=True);times[mode].append((time.perf_counter()-t)*1000)
                if r.stdout!=ref:raise RuntimeError('event sequential mismatch '+mode)
                print(mode,times[mode],flush=True)
        bytes_json=(f/'config.json').stat().st_size
    med={k:statistics.median(v) for k,v in times.items()};b=statistics.median(builds);gmed={k:statistics.median(x['wall_ms'] for x in v) for k,v in typed.items()};seq=min(med['split'],med['fused'])
    out={'exact':True,'profile':args.profile,'cases':len(rows),'events':event_count,'ticks_range':[min(r[2] for r in rows),max(r[2] for r in rows)],'observed_bits':BITS,'scenario_format':cfg['format'],'scenario_json_bytes':bytes_json,'packed_input_bytes':len(payload),'glyph_compile_ms':builds,'glyph_compile_median_ms':b,'cpp_compile_ms':cpp_build,'runtime_ms':times,'runtime_median_ms':med,'typed_cold_ms':typed,'typed_cold_median_ms':gmed,'seq_baseline_ms':seq,'typed_cold_vs_fastest_prebuilt_seq':{k:seq/v for k,v in gmed.items()},'compiled_cold_vs_fastest_prebuilt_seq':seq/(b+med['glyph']),'prebuilt_vs_fastest_seq':seq/med['glyph'],'prebuilt_vs_hand':med['hand']/med['glyph'],'measured_coalescing':diag,'scope':'arbitrary held input events, mixed 47 state bits, 41 input bits; exact all 20 observations/final; independent fused/split -O3 and strong closed-form/orbit C++; dense short workload deliberately retained even if slower'}
    args.output.write_text(json.dumps(out,indent=2)+'\n');print(out,flush=True)
if __name__=='__main__':main()
