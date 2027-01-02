"""100M clocks: exact periodic mixed no-pulse skip vs older ABI13."""
import ctypes as C,json,statistics,tempfile,time
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,digest
from glyph.verified_resident_trace_cli import runtime_main

ROOT=Path(__file__).resolve().parents[1]
def run():
 out={}
 with tempfile.TemporaryDirectory() as tmp,Runtime() as r:
    d=Path(tmp);old=d/'old';assert runtime_main(['--output',str(old),'--version','13'])==0;assert runtime_main(['--output',str(old),'--verify'])==0
    lib=C.CDLL(str(old/'resident.so'));lib.glyph_resident_context_size.restype=C.c_size_t
    lib.glyph_resident_init.argtypes=[C.c_void_p,C.c_void_p,C.c_size_t];lib.glyph_resident_init.restype=C.c_int
    f=lib.glyph_resident_periodic;f.argtypes=[C.c_void_p,C.c_uint64,C.c_void_p,C.c_size_t,C.c_uint32,C.c_uint32,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)];f.restype=C.c_int
    src=ROOT/'examples/verified_debounce_timer_composite.glyph'
    with Program(r,src,'step','deb.pulse',['deb.stable','timer.b31']) as p:
        data=p._plan_bytes;blob=C.create_string_buffer(data);ctx=(C.c_uint64*((lib.glyph_resident_context_size()+7)//8))()
        assert lib.glyph_resident_init(ctx,blob,len(data))==0
        for name,pattern,reps,tail,expected,events in [
            ('no_pulse',bytes([1,9,9,9]),25000000,0,100000123|(3<<33),()),
            ('transient_one_event',bytes([9]),100000000,0,100000123|(1<<32),((31,155|(1<<32)|(1<<38)),)),
            ('tail',bytes([1,9,9,9]),24999999,3,100000122|(2<<33),()),
        ]:
            b=Batch.periodic(8,pattern,reps,tail);buf=EventBuffer(100);rows={'abi13':[],'abi14':[]}
            for mode in ('abi14','abi13'):
                for i in range(1 if mode=='abi13' else 9):
                    t=time.perf_counter_ns()
                    if mode=='abi14':
                        z=p.execute_into(123,b,buf);actual=(z.final_state,buf.events())
                    else:
                        final=C.c_uint64();n=C.c_size_t();assert f(ctx,123,C.c_char_p(pattern),len(pattern),reps,tail,buf._data,buf.capacity,C.byref(final),C.byref(n))==0;buf._written=n.value;actual=(final.value,buf.events())
                    rows[mode].append((time.perf_counter_ns()-t)/1e6)
                    assert actual==(expected,events),(mode,name,actual)
            out[name]=dict(ticks=b.ticks,events=len(events),median_ms={k:statistics.median(v) for k,v in rows.items()},samples_ms=rows)
            print(name,out[name]['median_ms'],flush=True)
 print(json.dumps(dict(exact=True,scope='same immutable periodic input and complete output; ABI13 one sample vs ABI14 nine; excludes both runtime build and source proof, independent analytical reference for each pattern; no C++ comparison here',workloads=out),indent=2))
if __name__=='__main__':run()
