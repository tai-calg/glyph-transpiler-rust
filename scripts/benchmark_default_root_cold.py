"""A real source-to-complete-output batch, common wire input/output, Rust and C++.
Prepared shared native runtime is not counted as per-source compilation;
its independent first installation and baseline build costs are measured separately.
"""
import base64,ctypes as C,json,random,statistics,struct,subprocess,tempfile,time,os
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,digest
from glyph.verified_resident_trace_cli import runtime_main
from glyph.verified_trace_session_cli import parse_case
from benchmark_resident_affine_key_native import CPP

RUST=r'''
use std::sync::OnceLock;
#[repr(C)]
pub struct Run {ticks:u32,input:u64}
#[repr(C)]
pub struct Event {tick:u32,state:u64}
static COLS:OnceLock<[[[u32;17];27];2]>=OnceLock::new();
#[inline]fn crc(x:u32,u:u32)->u32{(x>>1)^if (x^u)&1!=0{0xa001}else{0}}
#[inline]fn apply(c:&[u32;17],mut x:u32)->u32{let mut y=0;while x!=0{let j=x.trailing_zeros() as usize;x&=x-1;y^=c[j];}y}
fn cols()->&'static [[[u32;17];27];2] {
 COLS.get_or_init(||{let mut a=[[[0;17];27];2];for u in 0..2{
  for j in 0..16{a[u][0][j]=crc(1<<j,0);}a[u][0][16]=65536|crc(0,u as u32);
  for k in 1..27{for j in 0..17{a[u][k][j]=apply(&a[u][k-1],a[u][k-1][j]);}}
 }a})
}
#[no_mangle]pub extern "C" fn init(){let _=cols();}
#[inline]fn span_crc(c:&[[[u32;17];27];2],mut x:u32,u:u32,mut n:u32)->u32 {
 x|=65536;let mut k=0;while n!=0 {if n&1!=0{x=apply(&c[u as usize][k],x);}n>>=1;k+=1;}x&65535
}
#[inline]fn full(c:u32,timer:u32,s:u32,k:u32,p:u32)->u64 {
 c as u64|((timer as u64)<<16)|((s as u64)<<48)|((k as u64)<<49)|((p as u64)<<54)
}
#[inline]fn timer_next(t:u32,a:u32,n:u32)->u32 {
 if a&4!=0 {0} else if a&1!=0 {if a&2!=0{t.wrapping_sub(n)}else{t.wrapping_add(n)}} else{t}
}
#[no_mangle]pub unsafe extern "C" fn execute(initial:u64,r:*const Run,n:usize,ev:*mut Event,cap:usize,f:*mut u64,w:*mut usize,fast:i32)->i32{
 let rs=std::slice::from_raw_parts(r,n);let mut c=initial as u32&65535;let mut timer=(initial>>16) as u32;
 let mut s=(initial>>48) as u32&1;let mut k=(initial>>49) as u32&31;let mut p=(initial>>54) as u32&1;let mut t=0u32;let mut got=0usize;
 let table=if fast!=0{Some(cols())}else{None};
 for row in rs{let u=row.input as u32;let a=u>>1&7;let b=u>>4&3;let count=row.ticks;
  if let Some(table)=table{let mut event=0;p=0;
   if b&2!=0{s=0;k=0;}else if b==s{k=0;}else if count>=32-k{event=32-k;s=b;k=0;p=(event==count) as u32;}else{k+=count;}
   if event!=0{if got==cap{return 2;}let c1=span_crc(table,c,u&1,event);let t1=timer_next(timer,a,event);
    ev.add(got).write(Event{tick:t+event-1,state:full(c1,t1,s,0,1)});got+=1;}
   c=span_crc(table,c,u&1,count);timer=timer_next(timer,a,count);t+=count;
  }else{
   for _ in 0..count{c=crc(c,u&1);timer=timer_next(timer,a,1);p=0;
    if b&2!=0{s=0;k=0;}else if b==s{k=0;}else{k+=1;if k==32{s=b;k=0;p=1;if got==cap{return 2;}
     ev.add(got).write(Event{tick:t,state:full(c,timer,s,k,p)});got+=1;}}
    t+=1;
   }
  }
 }
 *f=full(c,timer,s,k,p);*w=got;0
}
'''
def ms(t):return (time.perf_counter_ns()-t)/1e6
def prepare_reference(root,language):
    source=root/('ref.cpp' if language=='cpp' else 'ref.rs')
    source.write_text(CPP if language=='cpp' else RUST);dest=root/(language+'.so')
    args=['c++','-O3','-std=c++17','-shared','-fPIC',str(source),'-o',str(dest)] if language=='cpp' else ['rustc','-O','--crate-type','cdylib',str(source),'-o',str(dest)]
    t=time.perf_counter_ns();subprocess.run(args,check=True);return dest,ms(t)
def load_ref(path):
    lib=C.CDLL(str(path));lib.execute.argtypes=[C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t),C.c_int];lib.execute.restype=C.c_int
    return lib
def make_manifest(rng,horizon,count,fragmented):
    cases=[]
    for j in range(count):
        st=rng.getrandbits(55);left=horizon;rr=[]
        while left:
            span=min(left,rng.randrange(1,301) if fragmented else rng.randrange(1,2000001));u=rng.randrange(64);rr.append((span,u));left-=span
        packed=b''.join(struct.pack('<IQ',a,b) for a,b in rr)
        cases.append(dict(mode='packed-runs-base64',state=st,event_capacity=len(rr)+1,data=base64.b64encode(packed).decode()))
    return json.dumps({'cases':cases},separators=(',',':')).encode()
def inputs(manifest,folder,direct=False):
    return [parse_case(c,8,folder,direct_wire=direct) for c in json.loads(manifest)['cases']]
def run_ref(lib,manifest,folder,fast):
    t=time.perf_counter_ns();rows=inputs(manifest,folder);read=ms(t);t=time.perf_counter_ns()
    result=[]
    for st,b,cap in rows:
        buf=EventBuffer(cap);f=C.c_uint64();w=C.c_size_t()
        assert lib.execute(st,C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w),int(fast))==0
        buf._written=w.value;result.append((f.value,buf.events()))
    execution=ms(t);t=time.perf_counter_ns();payload=json.dumps(result,separators=(',',':')).encode();encode=ms(t)
    return dict(input_ms=read,execute_output_ms=execution,serialize_ms=encode,total_ms=read+execution+encode),payload,rows
def run_glyph(p,manifest,folder):
    t=time.perf_counter_ns();rows=inputs(manifest,folder,True);read=ms(t);t=time.perf_counter_ns()
    result=[]
    for st,b,cap in rows:
        buf=EventBuffer(cap);r=p.execute_into(st,b,buf);result.append((r.final_state,buf.events()))
    execution=ms(t);t=time.perf_counter_ns();payload=json.dumps(result,separators=(',',':')).encode();encode=ms(t)
    return dict(input_ms=read,execute_output_ms=execution,serialize_ms=encode,total_ms=read+execution+encode),payload,rows
def run():
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_mixed_crc_timer_debounce.glyph'
    pulse='control.deb.pulse';fields=['crc.b15','control.timer.b31','control.deb.stable'];rng=random.Random(130130)
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp);rtfolder=folder/'runtime';t=time.perf_counter_ns();assert runtime_main(['--output',str(rtfolder)])==0;install=ms(t);assert runtime_main(['--output',str(rtfolder),'--verify'])==0;pin=digest((rtfolder/'resident.so').read_bytes())
        paths={};build={}
        for language in ['cpp','rust']:paths[language],build[language]=prepare_reference(folder,language)
        ref={k:load_ref(v) for k,v in paths.items()};init={}
        for k,lib in ref.items():t=time.perf_counter_ns();lib.init();init[k]=ms(t)
        t=time.perf_counter_ns()
        with Runtime.from_pinned(rtfolder,pin) as rt:
            load=ms(t)
            def program(mode):
                if mode=='default':return Program(rt,src,'step',pulse,fields,'resident')
                if mode=='full':
                    import glyph.verified_root_plan as rp
                    old=rp.mixed_source_hint;rp.mixed_source_hint=lambda *a:False
                    try:return Program(rt,src,'step',pulse,fields,'resident')
                    finally:rp.mixed_source_hint=old
                if mode=='typed':return Program.from_typed_composition(rt,src,'step',pulse,fields,cross_check=False)
                return Program.from_root_components(rt,src,'step',pulse,fields,cross_check=False)
            out={}
            for name,horizon,count,frag in [('sparse64',100000000,64,False),('fragmented8',1000000,8,True)]:
                manifest=make_manifest(rng,horizon,count,frag);(folder/(name+'.json')).write_bytes(manifest)
                times={k:[] for k in ('cpp_tick','rust_tick','cpp_hand','rust_hand','glyph_default_cold','glyph_full_cold','glyph_typed_cold','glyph_roots_cold','glyph_warm')}
                gold=None
                for language in ('cpp','rust'):
                    for i in range(2 if not frag else 5):
                        sample,z,rows=run_ref(ref[language],manifest,folder,False)
                        if gold is None:gold=z
                        assert z==gold
                        times[language+'_tick'].append(sample)
                    print(name,language+'_tick',times[language+'_tick'][-1]['total_ms'],flush=True)
                with program('default') as warm:
                    assert warm.source_proof_mode=='glyph.canonical-root-components-v1'
                    for i in range(7):
                        modes=['cpp_hand','rust_hand','glyph_default_cold','glyph_full_cold','glyph_typed_cold','glyph_roots_cold','glyph_warm'];rng.shuffle(modes)
                        for mode in modes:
                            if '_hand' in mode:sample,z,_=run_ref(ref[mode.split('_')[0]],manifest,folder,True)
                            elif mode=='glyph_warm':sample,z,_=run_glyph(warm,manifest,folder)
                            else:
                                t=time.perf_counter_ns()
                                with program(mode.split('_')[1]) as p:
                                    prep=ms(t);sample,z,_=run_glyph(p,manifest,folder);sample['source_prepare_ms']=prep;sample['total_ms']+=prep
                            assert z==gold,(name,mode);times[mode].append(sample)
                out[name]=dict(total_ticks=horizon*count,cases=count,spans=sum(b.n for _,b,_ in rows),events=sum(len(x[1]) for x in json.loads(gold)),input_bytes=len(manifest),output_bytes=len(gold),median={k:{f:statistics.median(v[f] for v in vals) for f in vals[0]} for k,vals in times.items()},samples=times,exact=True)
                print(name,{k:v['total_ms'] for k,v in out[name]['median'].items()},flush=True)
        print(json.dumps(dict(runtime_install_ms=install,preinstalled_runtime_load_ms=load,baseline_build_ms=build,hand_table_init_ms=init,workloads=out,conditions='same packed manifest, exact JSON output bytes, source preparation counted in cold modes, direct packed wire Glyph, native padded C++/Rust common input manifest, initial native install and baseline compilation separate; full branch disabled hint only in reference benchmark'),indent=2))
if __name__=='__main__':run()
