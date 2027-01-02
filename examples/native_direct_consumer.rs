// Rust consumer for the exact same C ABI (Linux). No Rust crate dependencies.
use std::ffi::{c_char, c_void};
use std::io::{Read, Write};
use std::ptr::null_mut;
use std::process::ExitCode;

unsafe extern "C" {
    fn glyph_native_direct_abi() -> u32;
    fn glyph_native_direct_run_v1(
        source: *const u8, source_size: usize, spec: *const u8, spec_size: usize,
        function_name: *const u8, function_size: usize, flags: u32,
        packet: *const u8, packet_size: usize, pin: *const u8, pin_size: usize,
        result: *mut *mut c_void, error: *mut c_char, error_size: usize,
    ) -> i32;
    fn glyph_native_direct_get_v1(result: *const c_void, artifact: u32, data: *mut *const u8, size: *mut usize) -> i32;
    fn glyph_native_direct_destroy_v1(result: *mut c_void);
}
struct Handle(*mut c_void);
impl Drop for Handle {
    fn drop(&mut self) { unsafe { glyph_native_direct_destroy_v1(self.0) } }
}
fn read_bounded(path: &str, limit: u64) -> Result<Vec<u8>, String> {
    let f=std::fs::File::open(path).map_err(|e|e.to_string())?;
    let mut data=Vec::new();f.take(limit+1).read_to_end(&mut data).map_err(|e|e.to_string())?;
    if data.is_empty() || data.len() as u64>limit {return Err("input budget".into())} Ok(data)
}
fn run() -> Result<u8,String> {
    let args:Vec<String>=std::env::args().collect();
    if args.len()!=6 && args.len()!=7 { return Err("source sidecar packet trusted-sha function [island]".into()) }
    let flags=if args.len()==7 {
        if args[6]!="island" {return Err("unknown option".into())} 3
    } else {2};
    let source=read_bounded(&args[1],512*1024)?;
    let spec=read_bounded(&args[2],64*1024*1024)?;
    let packet=read_bounded(&args[3],64*1024*1024+4096)?;
    let pin=args[4].as_bytes();let name=args[5].as_bytes();
    let mut result=Handle(null_mut());let mut err=[0i8;1024];
    let rc=unsafe{
        if glyph_native_direct_abi()!=1{return Err("unsupported ABI".into())}
        glyph_native_direct_run_v1(source.as_ptr(),source.len(),spec.as_ptr(),spec.len(),name.as_ptr(),name.len(),flags,
          packet.as_ptr(),packet.len(),pin.as_ptr(),pin.len(),&mut result.0,err.as_mut_ptr(),err.len())
    };
    if !matches!(rc,0|1)||result.0.is_null() {
        return Err(unsafe{std::ffi::CStr::from_ptr(err.as_ptr())}.to_string_lossy().into_owned());
    }
    let mut data=std::ptr::null();let mut size=0;
    if unsafe{glyph_native_direct_get_v1(result.0,2,&mut data,&mut size)}!=0||data.is_null() {
        return Err("missing native result".into());
    }
    // The result handle remains alive until after stdout consumes the bytes.
    let mut stdout=std::io::stdout().lock();
    stdout.write_all(unsafe{std::slice::from_raw_parts(data,size)}).map_err(|e|e.to_string())?;
    stdout.flush().map_err(|e|e.to_string())?;Ok(rc as u8)
}
fn main()->ExitCode{match run(){Ok(rc)=>ExitCode::from(rc),Err(e)=>{eprintln!("{e}");ExitCode::from(2)}}}
