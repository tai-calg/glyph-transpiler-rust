"""Unified exact trace session, with a reusable native runtime.

This module admits source-specific resident data only through the existing
source proof engines. Unsupported is the only permitted eligibility
fallback. Compiled alternatives use the same source and projection; no
unchecked import of a native library or untrusted source plan.
"""
from __future__ import annotations
import ctypes as C
from array import array
from dataclasses import dataclass
from functools import cached_property
import json
from pathlib import Path
import statistics
import tempfile
import time
from .verified_cli_json import strict_json
from .verified_resident_contract import ABI,RUNTIME_FORMAT,COMPILE_FLAGS,digest,proof_snapshot
import os,struct

# Lazy wrappers preserve the normal source proof path, but a caller who
# explicitly authenticates previously verified artifacts need not import
# the heavy DSL front end or source-specific code generator.
def parse_compilation_model(*a,**kw):
    from .assembly_frontend import parse_compilation_model as f
    return f(*a,**kw)
def bdd_prepare(*a,**kw):
    from .verified_bit_portfolio import prepare as f
    return f(*a,**kw)
def compiled_render(*a,**kw):
    from .verified_bit_trace_auto import render as f
    return f(*a,**kw)
def compiled_build(*a,**kw):
    from .verified_bit_trace_composed_cli import build as f
    return f(*a,**kw)
def runtime_main(*a,**kw):
    from .verified_resident_trace_cli import runtime_main as f
    return f(*a,**kw)
def cross_check_roots(*a,**kw):
    from .verified_resident_symbolic import cross_check_roots as f
    return f(*a,**kw)
def pinned_digest(value):
    if type(value) is not str or len(value)!=64 or any(c not in '0123456789abcdef' for c in value):raise ValueError('separately trusted lowercase SHA-256 required')
    return value

MAX_TICKS=100_000_000
WIDTHS={8:'B',16:'H',32:'I',64:'Q'}

class Run(C.Structure):
    _fields_=[('ticks',C.c_uint32),('input',C.c_uint64)]
class Event(C.Structure):
    _fields_=[('tick',C.c_uint32),('state',C.c_uint64)]
class TraceCapacityError(ValueError):pass

def checked_int(v,hi,name):
    if type(v) is not int or not 0<=v<=hi:raise ValueError(name)
    return v

@dataclass(frozen=True)
class TraceOutcome:
    final_state:int
    written:int
    engine:str

class EventBuffer:
    """Reusable native scratch; visible results are invalidated on each call."""
    def __init__(self,capacity):
        self._data=(Event*checked_int(capacity,MAX_TICKS,'event capacity'))()
        self._written=None
    @property
    def capacity(self):return len(self._data)
    def events(self):
        if self._written is None:raise ValueError('no successful trace in buffer')
        checked_int(self._written,self.capacity,'successful event count')
        # Native ABI padding is explicitly derived; unpack in C rather
        # than creating one ctypes Structure proxy per event. '=' uses
        # native byte order with standard fixed-width sizes. Fallback
        # retains the old exact semantics on unusual native layouts.
        stride=C.sizeof(Event);tick=Event.tick.offset;state=Event.state.offset
        if tick==0 and state>=4 and stride>=state+8:
            fmt='=I'+str(state-4)+'xQ'+str(stride-state-8)+'x'
            if struct.calcsize(fmt)==stride:
                return tuple(struct.iter_unpack(fmt,C.string_at(self._data,self._written*stride)))
        return tuple((v.tick,v.state) for v in self._data[:self._written])

    def packed_events(self):
        """Portable little-endian tick:u32,state:u64 records, no padding.
        Read only successful event count, never emit native struct padding.
        """
        if self._written is None:raise ValueError('no successful trace in buffer')
        checked_int(self._written,self.capacity,'successful event count')
        import sys
        n=self._written;stride=C.sizeof(Event);raw=C.string_at(self._data,n*stride)
        out=bytearray(n*12)
        for field,offset,width in ((Event.tick,0,4),(Event.state,4,8)):
            for i in range(width):
                j=field.offset+(i if sys.byteorder=='little' else width-1-i)
                out[offset+i::12]=raw[j::stride]
        return bytes(out)

@dataclass(frozen=True)
class Batch:
    """Opaque immutable input. Raw and periodic hold native-endian bytes.
    Only the native proof-gated runtime decides whether an algorithmic skip
    is valid. This Python descriptor is not proof evidence."""
    mode:str
    bits:int
    data:bytes
    n:int
    ticks:int
    reps:int=0
    tail:int=0
    @classmethod
    def raw(cls,bits,data):
        if bits not in WIDTHS or type(data) is not bytes:raise ValueError('native-endian immutable sample bytes required')
        width=bits//8
        if len(data)%width:raise ValueError('incomplete sample')
        n=checked_int(len(data)//width,MAX_TICKS,'sample count')
        return cls('samples',bits,data,n,n)
    @classmethod
    def samples(cls,bits,values):
        if bits not in WIDTHS:raise ValueError('sample width')
        data=array(WIDTHS[bits],(checked_int(v,(1<<bits)-1,'sample value') for v in values))
        if data.itemsize!=bits//8:raise RuntimeError('unsupported native integer layout')
        return cls.raw(bits,data.tobytes())
    @classmethod
    def runs(cls,bits,values):
        if bits not in WIDTHS:raise ValueError('sample width')
        runs=[];total=0
        for count,value in values:
            checked_int(count,MAX_TICKS,'run length')
            if count==0:raise ValueError('zero run length')
            checked_int(value,(1<<bits)-1,'run value');total+=count
            if total>MAX_TICKS:raise ValueError('tick limit')
            runs.append((count,value))
        # bytes are immutable and cannot be changed between validation and invocation.
        data=(Run*len(runs))(*(Run(*r) for r in runs))
        return cls('runs',bits,bytes(data),len(runs),total)
    @classmethod
    def packed_wire_runs(cls,bits,data):
        """Validate immutable portable 12-byte runs without native repacking."""
        import sys
        if bits not in WIDTHS or type(data) is not bytes or len(data)%12:raise ValueError('portable packed run bytes')
        n=checked_int(len(data)//12,MAX_TICKS,'run count')
        counts=bytearray(4*n)
        for i in range(4):counts[i::4]=data[i::12]
        lengths=array('I');lengths.frombytes(counts)
        if lengths.itemsize!=4:raise RuntimeError('unsupported native integer layout')
        if sys.byteorder!='little':lengths.byteswap()
        if n and min(lengths)==0:raise ValueError('zero run length')
        total=checked_int(sum(lengths),MAX_TICKS,'tick limit')
        if bits<64 and any(any(data[4+i::12]) for i in range(bits//8,8)):raise ValueError('run value')
        return cls('packed_runs',bits,data,n,total)
    @classmethod
    def packed_runs(cls,bits,data):
        """Compatibility path returning native padded immutable run records."""
        import sys
        wire=cls.packed_wire_runs(bits,data);n,total=wire.n,wire.ticks
        stride=C.sizeof(Run);out=bytearray(stride*n)
        for field,offset,width in ((Run.ticks,0,4),(Run.input,4,8)):
            for i in range(width):
                j=field.offset+(i if sys.byteorder=='little' else width-1-i)
                out[j::stride]=data[offset+i::12]
        return cls('runs',bits,bytes(out),n,total)
    @classmethod
    def periodic(cls,bits,data,repeats,tail=0):
        b=cls.raw(bits,data)
        checked_int(repeats,MAX_TICKS,'repeat count');checked_int(tail,MAX_TICKS,'tail')
        if (b.n and tail>=b.n) or (not b.n and (repeats or tail)):raise ValueError('period tail')
        total=checked_int(b.n*repeats+tail,MAX_TICKS,'tick limit')
        return cls('periodic',bits,data,b.n,total,repeats,tail)
    def validate(self,bits):
        if self.bits!=bits or type(self.data) is not bytes:raise ValueError('sample ABI mismatch')
        checked_int(self.n,MAX_TICKS,'input count');checked_int(self.ticks,MAX_TICKS,'tick count')
        if self.mode=='runs':
            if len(self.data)!=self.n*C.sizeof(Run):raise ValueError('packed run bytes')
        elif self.mode=='packed_runs':
            if len(self.data)!=self.n*12:raise ValueError('portable packed run bytes')
        elif self.mode in ('samples','periodic'):
            if len(self.data)!=self.n*(bits//8):raise ValueError('packed sample bytes')
            if self.mode=='samples' and self.ticks!=self.n:raise ValueError('sample count')
            if self.mode=='periodic':
                checked_int(self.reps,MAX_TICKS,'repeat count');checked_int(self.tail,MAX_TICKS,'tail')
                if (self.n and self.tail>=self.n) or (not self.n and (self.reps or self.tail)) or self.ticks!=self.n*self.reps+self.tail:raise ValueError('period count')
        else:raise ValueError('input mode')
    def signature(self):return self._signature
    @cached_property
    def _signature(self):
        # Cost hint only: fixed-size sampling across the full immutable input.
        # No effect on result correctness. Avoid scanning or hashing raw input.
        bucket=self.ticks.bit_length()
        if self.mode=='samples' and self.n>1:
            width=self.bits//8;m=min(64,self.n-1);changes=0
            for j in range(m):
                i=j*(self.n-1)//m*width
                changes+=self.data[i:i+width]!=self.data[i+width:i+2*width]
            density=min(4,changes*5//m)
        elif self.mode in ('runs','packed_runs'):
            density=min(4,self.n*5//max(1,self.ticks))
        else:density=0
        return self.mode,bucket,density

def _resident(model,raw,function,pulse,fields,get_bdd):
    from .verified_region import Unsupported
    from .verified_resident_dispatch import plan_bdd
    from .verified_resident_symbolic import prepare as symbolic_prepare
    from .verified_resident_trace_cli import mark_dual
    # Exact canonical root proof for syntactically promising mixed
    # independent products. The hint is not a proof; unsupported domains
    # fall through to the unchanged specialist/full portfolio. A root
    # diagnostic or invariant mismatch is fatal rather than ignored.
    from .verified_root_plan import mixed_source_hint,prepare as root_prepare
    if mixed_source_hint(model,function,pulse):
        try:data,proof,sc,pc=root_prepare(model,raw,function,pulse,fields)
        except Unsupported:pass
        else:
            if proof['mode'] in ('resident-mixed-trace-v1','resident-affine-mixed-trace-v1'):
                return data,proof,sc,pc
    try:
        data,proof,sc,pc=symbolic_prepare(model,function,pulse,fields,raw)
    except Unsupported:
        p=get_bdd()
        data,proof=plan_bdd(p,pulse,fields)
        return data,proof,p.cert,p.partition_certificate()
    # A mismatch is fatal, not a reason to silently choose a different engine.
    cross_check_roots(model,function,sc)
    mark_dual(sc,proof,True)
    return data,proof,sc,pc

def _bind(lib,name,args):
    f=getattr(lib,name);f.argtypes=args;f.restype=C.c_int;return f

class Runtime:
    """One native runtime build per process/session, shared by many programs.
    Build from shipped source in a private temporary directory; never load a
    unpinned external native binary. The compiler and native ABI remain trusted."""
    def __init__(self,cc='cc'):
        self.cc=cc;self._dir=tempfile.TemporaryDirectory(prefix='glyph-session-runtime-')
        self._lib=None;self.build_ms=0.0;self.load_ms=0.0;self.closed=False
        self.artifact_pin=None
    @staticmethod
    def _load_native(path):
        lib=C.CDLL(str(path));lib.glyph_resident_abi.restype=C.c_uint
        lib.glyph_resident_context_size.restype=C.c_size_t
        if lib.glyph_resident_abi()!=ABI:raise RuntimeError('resident ABI mismatch')
        return lib
    @classmethod
    def from_pinned(cls,directory,sha256,cc='cc'):
        """Reuse a previously verified installation. The caller supplies a
        separately trusted SHA-256 of the exact native binary; the directory
        manifest alone is NOT an authority. Pin and shipped-source identity
        are validated before loading a private byte snapshot. This is
        artifact authentication, not an independent machine-code proof."""
        pinned_digest(sha256)
        directory=Path(directory);t=time.perf_counter_ns()
        manifest=directory/'runtime.json';artifact=directory/'resident.so'
        if manifest.stat().st_size>64*1024 or artifact.stat().st_size>64*1024**2:raise ValueError('runtime artifact size')
        meta=strict_json(manifest.read_text());data=artifact.read_bytes()
        if len(data)>64*1024**2 or digest(data)!=sha256:raise ValueError('runtime binary pin mismatch')
        resources=Path(__file__).resolve().parent/'resources'
        source={k:digest((resources/k.replace('trace.', f'trace_v{ABI}.')).read_bytes()) for k in ('glyph_resident_trace.c','glyph_resident_trace.h')}
        source['glyph_resident_affine.c']=digest((resources/f'glyph_resident_affine_v{ABI}.c').read_bytes())
        if ABI>=8:source['glyph_resident_modular.c']=digest((resources/f'glyph_resident_modular_v{ABI}.c').read_bytes())
        if type(meta) is not dict or meta.get('format')!=RUNTIME_FORMAT or meta.get('binary_sha256')!=sha256 or meta.get('flags')!=COMPILE_FLAGS or meta.get('source_hashes')!=source:raise ValueError('runtime manifest does not match shipped ABI source and pin')
        rt=cls(cc)
        try:
            private=Path(rt._dir.name)/'resident.so';private.write_bytes(data)
            rt._lib=rt._load_native(private);rt.artifact_pin=sha256;rt.load_ms=(time.perf_counter_ns()-t)/1e6
            return rt
        except BaseException:
            rt.close();raise
    def load(self):
        if self.closed:raise ValueError('runtime closed')
        if self._lib is None:
            t=time.perf_counter_ns();out=Path(self._dir.name)/'runtime'
            if runtime_main(['--cc',self.cc,'--output',str(out)])!=0:raise RuntimeError('resident build failed')
            u=time.perf_counter_ns();self._lib=self._load_native(out/'resident.so');self.load_ms=(time.perf_counter_ns()-u)/1e6
            self.artifact_pin=digest((out/'resident.so').read_bytes());self.build_ms=(time.perf_counter_ns()-t)/1e6
        return self._lib
    def close(self):
        self.closed=True;self._dir.cleanup()
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()

class Program:
    """One source snapshot, one projection, multiple exact engines.

    mode=auto prefers the installed resident runtime; an Unsupported proof
    domain switches to the compiled source portfolio. mode=dual prepares
    both and enables optional paired calibration. No compile on each input.
    The API is synchronous; do not close or calibrate concurrently.
    """
    def _common(self,runtime,source,function,pulse,fields):
        if runtime.closed:raise ValueError('runtime closed')
        if type(fields) not in (tuple,list):raise ValueError('explicit projected payload required')
        self.runtime=runtime;self._dir=tempfile.TemporaryDirectory(prefix='glyph-session-source-');self.closed=False
        self._engines={};self._profiles={};self._bdd=None;self._model=None;self.resident_rejection=None;self.proof_ms=0.0;self.compiled_ms=0.0;self.pinned_load_ms=0.0
        self._function,self._pulse,self._fields=function,pulse,list(fields)
        self._source_name=str(source);self._plan_bytes=None;self.plan_pin=None
    def _read_source(self):
        path=Path(self._source_name)
        if path.stat().st_size>4*1024**2:raise ValueError('source size')
        self._raw=path.read_bytes()
        if len(self._raw)>4*1024**2:raise ValueError('source size')
    def _source_model(self):
        if self._model is None:self._model=parse_compilation_model(self._raw.decode(),self._source_name)
        return self._model
    def _admit_resident(self,data,proof,sc,pc):
        # Never trust a caller-visible metadata width for native buffer sizing.
        if data.startswith((b'GLYRES01',b'GLYRES02',b'GLYRES03',b'GLYRES04')) and len(data)>=24:
            _,sw,iw,pulse,_,pm,_=struct.unpack_from('<8sBBBBQI',data)
        elif (data.startswith(b'GLYRAF01') and len(data)>=136) or (data.startswith(b'GLYMOD01') and len(data)>=88):
            sw,iw,pulse,pm=struct.unpack_from('<4Q',data,8)
        else:raise ValueError('resident plan header')
        if not 1<=sw<=64 or not 1<=iw<=64 or pulse>=sw:raise ValueError('resident plan header widths')
        bits=next(v for v in (8,16,32,64) if iw<=v);pr=proof['projection']
        positions=pr['source_state_positions']
        if (type(positions) is not list or any(type(j) is not int or not 0<=j<sw for j in positions) or len(set(positions))!=len(positions) or positions!=sorted(positions) or sum(1<<j for j in positions)!=pm or (proof['source_width'],proof['source_input_width'],proof['source_sample_bits'])!=(sw,iw,bits) or (pr['source_state_width'],pr['source_input_width'])!=(sw,iw)):
            raise ValueError('resident plan metadata/binary contract mismatch')
        if proof['data_sha256']!=digest(data) or proof['data_bytes']!=len(data):raise ValueError('resident plan byte contract mismatch')
        self._set_contract(proof)
        lib=self.runtime.load();blob=C.create_string_buffer(data)
        ctx=(C.c_uint64*((lib.glyph_resident_context_size()+7)//8))()
        init=_bind(lib,'glyph_resident_init',[C.c_void_p,C.c_void_p,C.c_size_t])
        u=time.perf_counter_ns()
        if init(ctx,blob,len(data)):raise RuntimeError('resident plan rejected by native runtime')
        self.init_ms=(time.perf_counter_ns()-u)/1e6
        self._engines['resident']=(lib,ctx,blob)
        self._plan_bytes=data;self.source_proof_mode=sc.get('mode');self._resident_proof_json=json.dumps(dict(source=sc,partition=pc,plan=proof),sort_keys=True)
    @property
    def resident_proof(self):return json.loads(self._resident_proof_json)
    def __init__(self,runtime,source,function,pulse,fields,mode='auto'):
        from .verified_region import Unsupported
        if mode not in ('auto','resident','compiled','dual'):raise ValueError('session mode')
        self._common(runtime,source,function,pulse,fields)
        try:
            t=time.perf_counter_ns();self._read_source();model=self._source_model()
            if mode!='compiled':
                try:data,proof,sc,pc=_resident(model,self._raw,function,pulse,self._fields,self._get_bdd)
                except Unsupported as e:
                    self.resident_rejection=str(e)
                    if mode in ('resident','dual'):raise
                else:
                    self.proof_ms=(time.perf_counter_ns()-t)/1e6;self._admit_resident(data,proof,sc,pc)
            if not self._engines or mode=='dual':self.prepare_compiled()
            self.preferred='resident' if 'resident' in self._engines else 'compiled'
        except BaseException:
            self.close();raise
    @classmethod
    def from_dag_modular(cls,runtime,source,function,pulse,fields,*,cross_check=True):
        """Explicit experimental direct typed modular proof route.
        Default cross-check independently reconstructs canonical BDD plan.
        A false cross_check uses exact structural proof only, not cache or
        heuristic acceptance; the caller must explicitly request it.
        """
        from .verified_modular_dag_plan import plan,cross_check as verify
        self=cls.__new__(cls);self._common(runtime,source,function,pulse,fields)
        try:
            t=time.perf_counter_ns();self._read_source();m=self._source_model()
            data,proof=plan(m,function,pulse,self._fields)
            if cross_check:verify(m,function,pulse,self._fields,data,proof)
            sc=dict(mode='glyph.typed-modular-dag-source-v1',function=function,source_sha256=digest(self._raw),
                    preprocessed_sha256=digest(m.preprocess.source.encode()),cross_checked=bool(cross_check),
                    scope='exact typed DAG cofactor identities; optional independent canonical BDD plan equality')
            pc=dict(mode='complete-modular-word-pulse',word_positions=proof['word_positions'],pulse=pulse)
            self.proof_ms=(time.perf_counter_ns()-t)/1e6
            self._admit_resident(data,proof,sc,pc);self.preferred='resident';return self
        except BaseException:
            self.close();raise
    @classmethod
    def from_typed_composition(cls,runtime,source,function,pulse,fields,*,cross_check=True):
        """Experimental source-composition exact proof. Default independently checks canonical plan."""
        from .verified_typed_composition import plan,cross_check as verify
        self=cls.__new__(cls);self._common(runtime,source,function,pulse,fields)
        try:
            t=time.perf_counter_ns();self._read_source();m=self._source_model()
            data,proof=plan(m,function,pulse,self._fields)
            if cross_check:verify(m,function,pulse,self._fields,data,proof)
            sc=dict(mode='glyph.typed-composition-source-v1',function=function,source_sha256=digest(self._raw),
                    preprocessed_sha256=digest(m.preprocess.source.encode()),cross_checked=bool(cross_check),
                    scope='exact typed independent composition; optional independent canonical BDD plan equality')
            pc=dict(mode='typed-independent-shards',groups=[g['state_bits'] for g in proof['groups']],pulse=pulse)
            self.proof_ms=(time.perf_counter_ns()-t)/1e6
            self._admit_resident(data,proof,sc,pc);self.preferred='resident';return self
        except BaseException:
            self.close();raise
    @classmethod
    def from_root_components(cls,runtime,source,function,pulse,fields,*,cross_check=True):
        """Experimental exact canonical source-root components without full portfolio."""
        from .verified_root_plan import prepare
        self=cls.__new__(cls);self._common(runtime,source,function,pulse,fields)
        try:
            t=time.perf_counter_ns();self._read_source();m=self._source_model()
            data,proof,sc,pc=prepare(m,self._raw,function,pulse,self._fields,cross_check=cross_check)
            self.proof_ms=(time.perf_counter_ns()-t)/1e6
            self._admit_resident(data,proof,sc,pc);self.preferred='resident';return self
        except BaseException:
            self.close();raise
    def _get_bdd(self):
        if self._bdd is None:self._bdd=bdd_prepare(self._source_model(),self._function)
        return self._bdd
    def export_pinned_plan(self,directory):
        """Export an already admitted resident source plan, including exact
        raw-source identity, complete source proof metadata, current compiler
        snapshot, and plan-byte digest. Store the returned manifest digest
        in a trusted channel separate from the directory."""
        self._check()
        if self._plan_bytes is None:raise ValueError('no resident proof to export')
        directory=Path(directory)
        # A loaded pinned package was already authenticated with a prior pin;
        # re-exporting yields the same trust level, not a new proof.
        meta=dict(format='glyph.trace-session-pinned-plan.v1',compiler_snapshot=proof_snapshot(),
                  raw_source_sha256=digest(self._raw),function=self._function,pulse=self._pulse,fields=self._fields,
                  proof=self.resident_proof,plan_sha256=digest(self._plan_bytes),plan_size=len(self._plan_bytes))
        text=(json.dumps(meta,sort_keys=True,indent=2)+'\n').encode()
        directory.mkdir()
        try:
            (directory/'plan.bin').write_bytes(self._plan_bytes);(directory/'manifest.json').write_bytes(text)
        except BaseException:
            (directory/'plan.bin').unlink(missing_ok=True);(directory/'manifest.json').unlink(missing_ok=True);directory.rmdir();raise
        return digest(text)
    @classmethod
    def from_pinned_plan(cls,runtime,source,function,pulse,fields,directory,sha256):
        """Reuse a previously proved plan when an externally trusted manifest
        digest, exact original source, compiler sources and raw plan bytes
        all match. No re-proof is claimed. Reject before native execution on
        any mismatch; no unverified auto-cache. Native init still checks the
        complete plan's internal recurrences/structure."""
        pinned_digest(sha256);self=cls.__new__(cls);self._common(runtime,source,function,pulse,fields)
        try:
            t=time.perf_counter_ns();self._read_source();directory=Path(directory)
            mf=directory/'manifest.json';pf=directory/'plan.bin'
            if mf.stat().st_size>8*1024**2 or pf.stat().st_size>8*1024**2:raise ValueError('pinned plan size')
            raw=mf.read_bytes();data=pf.read_bytes()
            if len(raw)>8*1024**2 or len(data)>8*1024**2 or digest(raw)!=sha256:raise ValueError('source plan manifest pin mismatch')
            meta=strict_json(raw.decode())
            required={'format','compiler_snapshot','raw_source_sha256','function','pulse','fields','proof','plan_sha256','plan_size'}
            if type(meta) is not dict or set(meta)!=required or meta['format']!='glyph.trace-session-pinned-plan.v1':raise ValueError('source plan manifest shape')
            if meta['raw_source_sha256']!=digest(self._raw) or meta['function']!=function or meta['pulse']!=pulse or meta['fields']!=self._fields:raise ValueError('source plan source/projection mismatch')
            if meta['compiler_snapshot']!=proof_snapshot():raise ValueError('source plan proof compiler snapshot mismatch')
            if meta['plan_sha256']!=digest(data) or meta['plan_size']!=len(data):raise ValueError('source plan bytes mismatch')
            proof=meta['proof']
            if type(proof) is not dict or set(proof)!={'source','partition','plan'} or proof['plan']['data_sha256']!=digest(data) or proof['plan']['pulse']!=pulse or proof['plan']['projection']['requested_fields']!=self._fields:raise ValueError('source plan proof metadata mismatch')
            self._admit_resident(data,proof['plan'],proof['source'],proof['partition']);self.plan_pin=sha256
            self.pinned_load_ms=(time.perf_counter_ns()-t)/1e6;self.preferred='resident';return self
        except BaseException:
            self.close();raise
    def _set_contract(self,proof):
        projection=proof.get('projection',proof.get('trace',{}).get('projection'))
        contract=(proof['source_width'],proof['source_input_width'],proof['source_sample_bits'],json.dumps(projection,sort_keys=True))
        if hasattr(self,'_contract') and self._contract!=contract:raise AssertionError('engine projection/width mismatch')
        self._contract=contract
    @property
    def state_bits(self):return self._contract[0]
    @property
    def input_bits(self):return self._contract[1]
    @property
    def sample_bits(self):return self._contract[2]
    @property
    def projection(self):return json.loads(self._contract[3])
    def prepare_compiled(self):
        self._check()
        if 'compiled' in self._engines:return
        t=time.perf_counter_ns()
        p=self._get_bdd();sources,proof=compiled_render(p,self._pulse,self._fields,version=11)
        self._set_contract(proof)
        root=Path(self._dir.name)/'compiled';root.mkdir()
        compiled_build(self.runtime.cc,root,sources)
        lib=C.CDLL(str(root/'trace.so'));self._engines['compiled']=(lib,None,None)
        self.compiled_proof=proof;self.compiled_ms=(time.perf_counter_ns()-t)/1e6
    def _check(self):
        if self.closed or self.runtime.closed:raise ValueError('trace session closed')
    def _invoke(self,state,batch,buf,engine):
        self._check()
        if type(buf) is not EventBuffer or type(batch) is not Batch:raise ValueError('trace input/buffer type')
        buf._written=None;checked_int(state,(1<<self.state_bits)-1,'initial state')
        batch.validate(self.sample_bits)
        variant=engine.split('-',1)[1] if engine in ('resident-sharded','resident-sequential','resident-block','resident-raw-sequential') else None
        prepared='resident' if variant else engine
        if prepared not in self._engines:raise ValueError('engine not prepared')
        if variant in ('block','raw-sequential') and batch.mode!='samples':raise ValueError('explicit sample engine requires raw samples')
        if variant in ('sharded','sequential') and batch.mode not in ('runs','packed_runs'):raise ValueError('explicit run variant requires run input')
        lib,ctx,_=self._engines[prepared]
        if batch.mode=='packed_runs' and ctx is None:
            native=Batch.packed_runs(batch.bits,batch.data)
            if native.ticks!=batch.ticks:raise ValueError('packed run horizon mismatch')
            batch=native
        prefix='glyph_resident_' if ctx is not None else 'glyph_wide_trace_'
        # Both ABIs take disjoint buffers. A pointer into immutable bytes
        # avoids a whole raw-input copy; reject unsupported alignment.
        inp=C.c_char_p(batch.data)
        if batch.data and batch.mode!='packed_runs' and C.cast(inp,C.c_void_p).value%max(1, C.alignment(Run) if batch.mode=='runs' else batch.bits//8):raise ValueError('unaligned native input')
        args=[C.c_uint64,C.c_void_p,C.c_size_t];vals=[state,inp,batch.n]
        if ctx is not None:args.insert(0,C.c_void_p);vals.insert(0,ctx)
        if batch.mode=='packed_runs':
            vals[-1]=len(batch.data);args.append(C.c_uint32);vals.append(batch.ticks)
        if batch.mode=='periodic':args += [C.c_uint32,C.c_uint32];vals += [batch.reps,batch.tail]
        f=_bind(lib,prefix+batch.mode+('_'+('sequential' if variant=='raw-sequential' else variant) if variant else ''),args+[C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)])
        final=C.c_uint64();written=C.c_size_t();rc=f(*vals,buf._data,buf.capacity,C.byref(final),C.byref(written))
        if rc==2:raise TraceCapacityError('insufficient event capacity')
        if rc:raise ValueError(f'native trace rejected input: {rc}')
        if written.value>buf.capacity:raise RuntimeError('native event count invalid')
        buf._written=written.value
        return TraceOutcome(final.value,written.value,engine)
    def sample_strategy(self,state,batch):
        """Diagnostic resident raw execution cost estimate, not proof."""
        self._check()
        if type(batch) is not Batch or batch.mode!='samples':raise ValueError('raw samples required')
        batch.validate(self.sample_bits);checked_int(state,(1<<self.state_bits)-1,'initial state')
        if 'resident' not in self._engines:raise ValueError('resident engine not prepared')
        lib,ctx,_=self._engines['resident']
        f=_bind(lib,'glyph_resident_sample_strategy',[C.c_void_p,C.c_uint64,C.c_void_p,C.c_size_t])
        value=f(ctx,state,C.c_char_p(batch.data),batch.n)
        if value not in (0,1):raise ValueError('resident sample strategy shape')
        return 'block' if value else 'sequential'
    def run_strategy(self,state,batch):
        """Diagnostic resident strategy estimate; not proof or validation."""
        self._check()
        if type(batch) is not Batch or batch.mode not in ('runs','packed_runs'):raise ValueError('run input required')
        batch.validate(self.sample_bits);checked_int(state,(1<<self.state_bits)-1,'initial state')
        if 'resident' not in self._engines:raise ValueError('resident engine not prepared')
        lib,ctx,_=self._engines['resident'];packed=batch.mode=='packed_runs'
        f=_bind(lib,'glyph_resident_run_strategy',[C.c_void_p,C.c_uint64,C.c_void_p,C.c_size_t,C.c_uint])
        value=f(ctx,state,C.c_char_p(batch.data),len(batch.data) if packed else batch.n,int(packed))
        if value not in (0,1):raise ValueError('resident run strategy shape')
        return 'sharded' if value else 'sequential'
    def selected(self,batch):
        if len(self._engines)==1 or not self._profiles:return self.preferred
        # Measured profiles apply only to comparable input shapes; unmeasured
        # workloads retain the resident choice. This is a performance heuristic.
        return self._profiles.get(batch.signature(),self.preferred)
    def execute_into(self,state,batch,buffer,engine=None):
        if type(buffer) is not EventBuffer:raise ValueError('trace buffer type')
        buffer._written=None
        if type(batch) is not Batch:raise ValueError('trace input type')
        return self._invoke(state,batch,buffer,engine or self.selected(batch))
    def calibrate(self,state,batch,capacity,repetitions=5):
        return self.calibrate_group([(state,batch,capacity)],repetitions)
    def calibrate_group(self,cases,repetitions=5):
        """Paired profile of multiple comparable inputs. Both engines must
        already be prepared. Rotate order and check all full outputs outside
        the measured interval. Select compiled if the group median shows
        >10% improvement. Break-even is per measured group, not a promise."""
        self._check()
        if set(self._engines)!={'resident','compiled'}:raise ValueError('prepare both engines before calibration')
        if type(repetitions) is not int or not 3<=repetitions<=31:raise ValueError('calibration repetitions')
        if type(cases) not in (list,tuple) or not 1<=len(cases)<=32:raise ValueError('calibration group size')
        if any(type(batch) is not Batch for _,batch,_ in cases):raise ValueError('calibration batch type')
        signature=cases[0][1].signature()
        if any(batch.signature()!=signature for _,batch,_ in cases):raise ValueError('calibration group must share a workload signature')
        buffers=[EventBuffer(capacity) for _,_,capacity in cases]
        samples={e:[] for e in self._engines};expected=None
        for i in range(repetitions):
            for e in (('resident','compiled') if i%2==0 else ('compiled','resident')):
                t=time.perf_counter_ns();finals=[]
                for (state,batch,_),buf in zip(cases,buffers):finals.append(self._invoke(state,batch,buf,e).final_state)
                samples[e].append((time.perf_counter_ns()-t)/1e6)
                observed=tuple((f,b.events()) for f,b in zip(finals,buffers))
                if expected is None:expected=observed
                elif observed!=expected:raise AssertionError('engine calibration output mismatch')
        med={e:statistics.median(v) for e,v in samples.items()}
        chosen='compiled' if med['compiled']<med['resident']*.9 else 'resident'
        self._profiles[signature]=chosen;saving=med['resident']-med['compiled']
        return dict(signature=signature,group_cases=len(cases),selected=chosen,samples_ms=samples,median_ms=med,
                    compiled_prepare_ms=self.compiled_ms,break_even_calls=(self.compiled_ms/saving*len(cases) if saving>0 else None),
                    break_even_groups=(self.compiled_ms/saving if saving>0 else None))
    def close(self):
        self.closed=True;self._dir.cleanup()
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()
