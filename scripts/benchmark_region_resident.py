#!/usr/bin/env python3
"""Same byte packet direct C++/Rust ordinary and hand drift references.
The complete cold Glyph path includes reading original system and typed
input, proving the pure island, pinned native load, encoding and output.
No external effect is simulated or skipped. No machine-code proof.
"""
import ctypes as C
import hashlib,json,random,statistics,subprocess,tempfile,time
from pathlib import Path
from benchmark_verified_region import CPP
from benchmark_verified_joint_feedback import timed
from glyph.verified_pure_island import prepare_region_island
from glyph.verified_region_native import encode,encode_batch,decode_batch,fingerprint,render
from glyph.verified_region_resident import RegionResidentSession,build
from glyph.verified_region_packet import RegionInputEncoder
def cpp_code(fp):
    # Keep independent hand/ordinary work-pause state machine from prior
    # benchmark. Replace only filesystem transport with same C ABI packet.
    s=CPP.replace('@FP@',','.join(map(str,fp))).replace('#include <algorithm>','#include <algorithm>\n#include <sstream>')
    s=s.replace('std::ifstream&','std::istream&').replace('std::ofstream&','std::ostream&')
    a=s.index('int main(int argc,char**argv)')
    b=s.index(' char magic[8];',a)
    s=s[:a]+'''int simulate(std::istream& in,std::ostream& out,unsigned engine){
 bool jump=engine!=0,drift=engine==2;
'''+s[b:]
    s+='''
extern "C" size_t ref_run(const char* data,size_t n,unsigned engine,char* out,size_t cap){
 try{
  std::istringstream in(std::string(data,n),std::ios::binary|std::ios::in);
  std::ostringstream result(std::ios::binary|std::ios::out);
  char magic[8];uint8_t fp[32];in.read(magic,8);in.read((char*)fp,32);
  if(!in||std::string(magic,8)!="GLYMBAI1"||memcmp(fp,FP,32))return 0;
  U count=read<U>(in);result.write("GLYMBAO1",8);result.write((char*)FP,32);write(result,count);
  for(U j=0;j<count;j++){U len=read<U>(in);std::string item(size_t(len),'\\0');in.read(item.data(),len);
   std::istringstream one(item,std::ios::binary|std::ios::in);std::ostringstream r(std::ios::binary|std::ios::out);
   if(simulate(one,r,engine))return 0;auto v=r.str();write(result,U(v.size()));result.write(v.data(),v.size());}
  if(in.peek()!=EOF)return 0;auto v=result.str();if(v.size()>cap)return 0;memcpy(out,v.data(),v.size());return v.size();
 }catch(...){return 0;}
}
'''
    return s
def rust_code(fp):
    return '''const FP:[u8;32]=['''+','.join(map(str,fp))+'''];
fn read<const N:usize>(p:&[u8],i:&mut usize)->[u8;N]{let b=p[*i..*i+N].try_into().unwrap();*i+=N;b}
fn u64read(p:&[u8],i:&mut usize)->u64{u64::from_le_bytes(read::<8>(p,i))}
fn u16read(p:&[u8],i:&mut usize)->u16{u16::from_le_bytes(read::<2>(p,i))}
fn put(o:&mut Vec<u8>,v:u64){o.extend(v.to_le_bytes());}
fn simulate(p:&[u8])->Vec<u8>{
 let mut i=0;assert_eq!(&read::<8>(p,&mut i),b"GLYMREG1");assert_eq!(read::<32>(p,&mut i),FP);
 let ticks=u64read(p,&mut i);let events=u64read(p,&mut i);
 let mut m=u16read(p,&mut i) as usize;let mut iv=u16read(p,&mut i);
 let mut total=u64read(p,&mut i);let mut phase=u64read(p,&mut i);
 let mut counts=[0u64;4];let mut first=[u64::MAX;4];counts[m]=1;first[m]=0;
 let mut cursor=0;
 let mut advance=|end:u64,iv:u16|{
  let reset=iv&4!=0;let start=iv&2!=0;let en=iv&1!=0;
  while cursor<end{
   if reset{m=0;total=0;phase=0;}
   else if m==0&&start{m=1;total=0;phase=0;}
   else if m==1&&total>=50_000_000{m=3;}
   else if m==1&&phase>=5{m=2;phase=0;}
   else if m==1&&en&&total<50_000_000&&phase<5{total+=1;phase+=1;}
   else if m==2&&phase>=3{m=1;phase=0;}
   else if m==2&&en&&phase<3{phase+=1;}
   cursor+=1;counts[m]+=1;first[m]=first[m].min(cursor);
  }
 };
 for _ in 0..events{let t=u64read(p,&mut i);let v=u16read(p,&mut i);if v!=iv{advance(t,iv);iv=v;}}
 advance(ticks,iv);assert_eq!(i,p.len());
 let mut o=Vec::new();o.extend(b"GLYMRES1");o.extend(FP);put(&mut o,ticks);put(&mut o,4);
 for j in 0..4{put(&mut o,counts[j]);put(&mut o,first[j]);}
 o.extend((m as u16).to_le_bytes());put(&mut o,total);put(&mut o,phase);o
}
#[no_mangle]pub unsafe extern "C" fn ref_run(data:*const u8,n:usize,_engine:u32,out:*mut u8,cap:usize)->usize{
 let p=std::slice::from_raw_parts(data,n);let mut i=0;
 assert_eq!(&read::<8>(p,&mut i),b"GLYMBAI1");assert_eq!(read::<32>(p,&mut i),FP);let count=u64read(p,&mut i);
 let mut o=Vec::new();o.extend(b"GLYMBAO1");o.extend(FP);put(&mut o,count);
 for _ in 0..count{let len=u64read(p,&mut i) as usize;let v=simulate(&p[i..i+len]);i+=len;put(&mut o,v.len() as u64);o.extend(v);}
 assert_eq!(i,p.len());if o.len()>cap{return 0;}std::ptr::copy_nonoverlapping(o.as_ptr(),out,o.len());o.len()
}
'''
def reference(path):
    l=C.CDLL(str(path));f=l.ref_run;f.argtypes=[C.c_void_p,C.c_size_t,C.c_uint,C.c_void_p,C.c_size_t];f.restype=C.c_size_t
    def call(packet,engine):
        out=C.create_string_buffer(65536);n=f(packet,len(packet),engine,out,len(out))
        if not n:raise AssertionError('reference failed')
        return out.raw[:n]
    return call
def cases(n,ticks,event_count,seed):
    rng=random.Random(seed);rows=[]
    def iv():return dict(reset=rng.randrange(50)==0,start=bool(rng.getrandbits(1)),enable=bool(rng.getrandbits(1)))
    for j in range(n):
        # Distinct initial states, held pattern; many long active spans,
        # including reset/hold/start changes and arbitrary phase/total.
        x={'total':rng.randrange(50_000_000),'phase':rng.randrange(15)}
        mode=rng.choice(('Idle','Work','Pause','Done'))
        if j%4==0:mode='Idle';x={'total':0,'phase':0}
        u=iv() if j%4 else {'reset':False,'start':True,'enable':True}
        ev=[(k*ticks//event_count,iv()) for k in range(event_count)]
        rows.append([mode,x,u,ticks,ev])
    return rows
def wire(p,r):
    e=RegionInputEncoder(p);return encode_batch(p,[e.encode_full(*x) for x in r])
def main():
    root=Path(__file__).resolve().parents[1];src=(root/'examples/verified_drift_work_pause.glyph').read_text()
    raw='system CounterService\n  entry cycle\n  sink actuate\n\n'+src+'''
*Receipt(state:State)
!actuate(s:State):Receipt
>cycle(s:State,x:Input):Receipt=actuate(step(s,x))
*Monitor(ready:B)
?ready(*Monitor)=@A ready
'''
    with tempfile.TemporaryDirectory() as temp:
        d=Path(temp);sf=d/'system.glyph';sf.write_text(raw);lib=d/'region.so'
        prep,(_,p,_)=timed(lambda:prepare_region_island(raw,'step'))
        bb,_=timed(lambda:build(lib));pin=hashlib.sha256(lib.read_bytes()).hexdigest()
        cf=d/'ref.cpp';cf.write_text(cpp_code(fingerprint(p)));rf=d/'ref.rs';rf.write_text(rust_code(fingerprint(p)))
        cl=d/'cpp.so';rl=d/'rust.so'
        cb,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3','-shared','-fPIC',str(cf),'-o',str(cl)],check=True,capture_output=True))
        rb,_=timed(lambda:subprocess.run(['rustc','-O','--edition=2021','--crate-type','cdylib','-C','panic=abort',str(rf),'-o',str(rl)],check=True,capture_output=True))
        c=reference(cl);r=reference(rl);result=[]
        with RegionResidentSession(p,lib,runtime_sha256=pin) as s:
            for label,n,ticks,ev in [('constant',16,100_000_000,0),('mixed',16,100_000_000,12),('dense',1,1_000_000,100_000)]:
                rows=cases(n,ticks,ev,148+ev);cfg=d/'cases.json';cfg.write_text(json.dumps(rows,separators=(',',':')))
                packet=wire(p,rows);h=[ticks]*n
                times={k:[] for k in ('cpp_tick','rust_tick','cpp_hand','glyph_cold_full','glyph_warm','glyph_cold_prepare','glyph_cold_load','glyph_cold_encode')}
                expected=None
                for rep in range(3):
                    for k,call in [('cpp_tick',lambda:c(packet,0)),('rust_tick',lambda:r(packet,0)),('cpp_hand',lambda:c(packet,2)),('glyph_warm',lambda:s.run_bytes(packet)[0])]:
                        ms,out=timed(call)
                        if expected is None:expected=out
                        else:assert out==expected,(label,k)
                        times[k].append(ms);print(label,k,ms,flush=True)
                    start=time.perf_counter()
                    t=time.perf_counter();raw2=sf.read_text();_,p2,_=prepare_region_island(raw2,'step');times['glyph_cold_prepare'].append((time.perf_counter()-t)*1000)
                    t=time.perf_counter()
                    with RegionResidentSession(p2,lib,runtime_sha256=pin) as ss:
                        times['glyph_cold_load'].append((time.perf_counter()-t)*1000)
                        t=time.perf_counter();read_rows=json.loads(cfg.read_text());packet2=wire(p2,read_rows);times['glyph_cold_encode'].append((time.perf_counter()-t)*1000)
                        assert packet2==packet;out,values=ss.run_bytes(packet2);assert out==expected
                        user_output=json.dumps({'scope':'pure step only','results':values,'stats':ss.last_stats},separators=(',',':'))
                        times['glyph_cold_full'].append((time.perf_counter()-start)*1000)
                        stats=ss.last_stats
                    assert decode_batch(p,expected,h)
                med={k:statistics.median(v) for k,v in times.items()}
                result.append(dict(label=label,scenarios=n,ticks=n*ticks,event_count=n*ev,packet_bytes=len(packet),json_input_bytes=cfg.stat().st_size,output_bytes=len(expected),json_output_bytes=len(user_output.encode()),stats=stats,median_ms=med,raw_ms=times,cold_vs_cpp=med['cpp_tick']/med['glyph_cold_full'],cold_vs_rust=med['rust_tick']/med['glyph_cold_full']))
                print(json.dumps(result[-1]),flush=True)
        print(json.dumps(dict(exact=True,scope='pure explicit unsigned region state, no system/actuator effects; same byte packets and outputs for all direct native reference calls',proof_ms=prep,initial_resident_build_ms=bb,cpp_reference_build_ms=cb,rust_reference_build_ms=rb,results=result),indent=2))
if __name__=='__main__':main()
