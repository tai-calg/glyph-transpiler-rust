// Numeric producer for the same finite/affine fixture as the C example.
// No crates or JSON event conversion; each of 31 runs changes an initial word.
use std::ffi::{c_char,c_void,CStr};
use std::time::Instant;
use std::ptr::{null,null_mut};
use std::process::ExitCode;
#[repr(C)] struct NumericScenario {
    ticks:u64,repeats:u64,root_states:*const u8,root_count:usize,
    state_words:*const u64,word_count:usize,snapshots:*const u8,snapshot_bytes:usize,
    times:*const u64,event_count:usize,initial_mode:u16,initial_input:u16,
    region_inputs:*const u16,region_input_count:usize,
}
unsafe extern "C" {
    fn glyph_native_direct_abi()->u32;
    fn glyph_native_direct_prepare_v1(source:*const u8,sn:usize,contract:*const u8,cn:usize,name:*const u8,nn:usize,flags:u32,h:*mut *mut c_void,e:*mut c_char,en:usize)->i32;
    fn glyph_native_direct_prepared_destroy_v1(h:*mut c_void);
    fn glyph_native_direct_pack_numeric_v1(h:*const c_void,items:*const NumericScenario,n:usize,out:*mut *mut c_void,e:*mut c_char,en:usize)->i32;
    fn glyph_native_direct_run_prepared_compact_v1(h:*const c_void,meta:*const u8,mn:usize,packet:*const u8,pn:usize,pin:*const u8,ns:usize,out:*mut *mut c_void,e:*mut c_char,en:usize)->i32;
    fn glyph_native_direct_get_v1(h:*const c_void,which:u32,data:*mut *const u8,size:*mut usize)->i32;
    fn glyph_native_direct_destroy_v1(h:*mut c_void);
}
struct Prepared(*mut c_void);
impl Drop for Prepared{fn drop(&mut self){unsafe{glyph_native_direct_prepared_destroy_v1(self.0)}}}
struct ResultHandle(*mut c_void);
impl Drop for ResultHandle{fn drop(&mut self){unsafe{glyph_native_direct_destroy_v1(self.0)}}}
impl ResultHandle{
    fn get(&self,i:u32)->Result<&[u8],String>{
        let mut p=null();let mut n=0;
        if unsafe{glyph_native_direct_get_v1(self.0,i,&mut p,&mut n)}!=0||p.is_null(){return Err("missing artifact".into())}
        Ok(unsafe{std::slice::from_raw_parts(p,n)})
    }
}
fn err(e:&[i8])->String{unsafe{CStr::from_ptr(e.as_ptr())}.to_string_lossy().into_owned()}
fn ms(t:Instant)->f64{t.elapsed().as_secs_f64()*1000.0}
fn read(path:&str)->Result<Vec<u8>,String>{
    let b=std::fs::read(path).map_err(|e|e.to_string())?;
    if b.is_empty()||b.len()>16*1024*1024{return Err("input size".into())}Ok(b)
}
fn run()->Result<(),String>{
    let args:Vec<String>=std::env::args().collect();
    if args.len()!=6{return Err("source contract sidecar packet-out result-out".into())}
    let source=read(&args[1])?;let contract=read(&args[2])?;let meta=read(&args[3])?;
    let mut e=[0i8;1024];let mut h=Prepared(null_mut());
    let t=Instant::now();
    if unsafe{glyph_native_direct_abi()}!=1||unsafe{glyph_native_direct_prepare_v1(source.as_ptr(),source.len(),contract.as_ptr(),contract.len(),b"step".as_ptr(),4,0,&mut h.0,e.as_mut_ptr(),e.len())}!=0{return Err(err(&e))}
    let prepare=ms(t);let t=Instant::now();let n=100000usize;
    let mut times=Vec::with_capacity(n);let mut snapshots=Vec::with_capacity(3*(n+1));
    snapshots.extend([0u8,0,8]);
    for i in 0..n{
        let reset=(i%17==0)as u8;let hold=(i*3&4!=0)as u8;let inject=(i%3==0)as u8;let mix=(i%7<3)as u8;
        times.push((10*i)as u64);snapshots.extend([2*reset+hold,2*reset+hold,hold+2*reset+4*inject+8*mix]);
    }
    let fill=ms(t);let roots=[1u8,2];let mut words=[0x123456789abcdefu64,0x345678abcdefu64];
    let mut samples=Vec::new();
    for i in 0..31u64{
        words[0]=0x123456789abcdef^i;
        let item=NumericScenario{ticks:1000000,repeats:0,root_states:roots.as_ptr(),root_count:2,state_words:words.as_ptr(),word_count:2,snapshots:snapshots.as_ptr(),snapshot_bytes:snapshots.len(),times:times.as_ptr(),event_count:n,initial_mode:0,initial_input:0,region_inputs:null(),region_input_count:0};
        let mut packed=ResultHandle(null_mut());let t=Instant::now();
        if unsafe{glyph_native_direct_pack_numeric_v1(h.0,&item,1,&mut packed.0,e.as_mut_ptr(),e.len())}!=0{return Err(err(&e))}
        let pack=ms(t);let packet=packed.get(1)?;let report=packed.get(4)?;let marker=b"\"packet_sha256\":\"";
        let i0=report.windows(marker.len()).position(|w|w==marker).ok_or("missing digest")?+marker.len();
        let pin=report.get(i0..i0+64).ok_or("invalid digest")?;
        if pin.iter().any(|b|!b.is_ascii_hexdigit())||report.get(i0+64)!=Some(&b'"'){return Err("invalid digest".into())}
        let t=Instant::now();let mut result=ResultHandle(null_mut());
        if unsafe{glyph_native_direct_run_prepared_compact_v1(h.0,meta.as_ptr(),meta.len(),packet.as_ptr(),packet.len(),pin.as_ptr(),64,&mut result.0,e.as_mut_ptr(),e.len())}!=0{return Err(err(&e))}
        let dt=ms(t);samples.push((pack,dt));
        if i==30{std::fs::write(&args[4],packet).map_err(|e|e.to_string())?;std::fs::write(&args[5],result.get(2)?).map_err(|e|e.to_string())?;}
    }
    print!("{{\"prepare_ms\":{prepare:.6},\"fill_ms\":{fill:.6},\"samples\":[");
    for (i,(p,r)) in samples.iter().enumerate(){if i!=0{print!(",")}print!("[{p:.6},{r:.6}]")}
    println!("]}}");Ok(())
}
fn main()->ExitCode{match run(){Ok(())=>ExitCode::SUCCESS,Err(e)=>{eprintln!("{e}");ExitCode::from(2)}}}
