"""Pinned, in-process source-to-result API for the linked native compiler.

The shared library is a CPU-native implementation for the supported pure
contracts, not a sandbox. Callers must trust the exact library digest.
Source proof and all packet/result checks are performed for each invocation.
"""
import ctypes as C
import threading
from contextlib import contextmanager
from .verified_multi_resident import pinned_runtime

_ARTIFACTS=('plan','packet','result','certificate','report','island-source','resolved-contract','packet-schema')

class NumericScenarioV1(C.Structure):
    """C ABI producer input: caller-owned typed numeric arrays.
    Retain every backing array until the pack call returns."""
    _fields_=[
        ('ticks',C.c_uint64),('repeats',C.c_uint64),
        ('root_states',C.POINTER(C.c_uint8)),('root_count',C.c_size_t),
        ('state_words',C.POINTER(C.c_uint64)),('word_count',C.c_size_t),
        ('snapshots',C.POINTER(C.c_uint8)),('snapshot_bytes',C.c_size_t),
        ('times',C.POINTER(C.c_uint64)),('event_count',C.c_size_t),
        ('initial_mode',C.c_uint16),('initial_input',C.c_uint16),
        ('region_inputs',C.POINTER(C.c_uint16)),('region_input_count',C.c_size_t)]

class NativeDirectLibrary:
    """Run source and scenario bytes without subprocesses or disk artifacts."""
    def __init__(self,path,sha256):
        self.lib=pinned_runtime(path,sha256)
        lib=self.lib
        lib.glyph_native_direct_abi.argtypes=[]
        lib.glyph_native_direct_abi.restype=C.c_uint
        if lib.glyph_native_direct_abi()!=1:raise ValueError('unsupported native direct ABI')
        lib.glyph_native_direct_run_v1.argtypes=[
            C.c_char_p,C.c_size_t,C.c_char_p,C.c_size_t,
            C.c_char_p,C.c_size_t,C.c_uint,C.c_char_p,C.c_size_t,C.c_char_p,C.c_size_t,
            C.POINTER(C.c_void_p),C.c_void_p,C.c_size_t]
        lib.glyph_native_direct_run_v1.restype=C.c_int
        lib.glyph_native_direct_get_v1.argtypes=[C.c_void_p,C.c_uint,C.POINTER(C.c_void_p),C.POINTER(C.c_size_t)]
        lib.glyph_native_direct_get_v1.restype=C.c_int
        lib.glyph_native_direct_destroy_v1.argtypes=[C.c_void_p]
        lib.glyph_native_direct_destroy_v1.restype=None

    def run(self, source, spec, function, *, pure_island=False, packet=None, packet_sha256=None):
        """Return (assertions_pass, dict[str, bytes]).

        Invalid source/input raises ValueError. Assertion failure is a valid
        completed result. Packet input requires an independently trusted pin
        and the explicit metadata format documented for the CLI.
        """
        if type(source) is str:source=source.encode('utf-8')
        if type(spec) is str:spec=spec.encode('utf-8')
        if type(source) is not bytes or type(spec) is not bytes or type(function) is not str:
            raise TypeError('source/spec bytes or strings and function string required')
        if type(pure_island) is not bool:raise TypeError('pure_island Boolean required')
        fn=function.encode('ascii')
        binary=packet is not None
        if binary:
            if type(packet) is not bytes or type(packet_sha256) is not str:raise TypeError('packet bytes and trusted SHA256 required')
            pin=packet_sha256.encode('ascii')
        else:
            if packet_sha256 is not None:raise ValueError('packet pin without packet')
            pin=None
        flags=int(pure_island)|int(binary)*2
        handle=C.c_void_p();err=C.create_string_buffer(1024)
        status=self.lib.glyph_native_direct_run_v1(source,len(source),spec,len(spec),fn,len(fn),flags,
              packet,len(packet) if binary else 0,pin,len(pin) if binary else 0,C.byref(handle),err,len(err))
        return self._collect(status,handle,err)

    def run_source_checked_into(self,source,sidecar,function,packet,packet_sha256,buffer,bits,*,pure_island=False):
        """Fresh explicit proof and checked result; no retained full artifacts."""
        if type(source) is str:source=source.encode('utf-8')
        if type(sidecar) is str:sidecar=sidecar.encode('utf-8')
        if type(source) is not bytes or type(sidecar) is not bytes or type(function) is not str or type(pure_island) is not bool:
            raise TypeError('source, sidecar, function and Boolean island required')
        ptr,n=PreparedNativeDirect._observation_packet(packet)
        if not isinstance(buffer,C.Array) or buffer._type_ is not C.c_uint8 or not isinstance(bits,C.Array) or bits._type_ is not C.c_uint8:
            raise TypeError('uint8 ctypes output arrays required')
        if not isinstance(packet_sha256,str):raise TypeError('trusted SHA256 hex string required')
        try:raw_pin=bytes.fromhex(packet_sha256)
        except ValueError as e:raise ValueError('invalid trusted SHA256') from e
        if len(raw_pin)!=32 or len(packet_sha256)!=64:raise ValueError('invalid trusted SHA256')
        try:fn=self.lib.glyph_native_direct_source_checked_into_v1
        except AttributeError as e:raise ValueError('library lacks fresh checked observation API') from e
        fn.argtypes=[C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.c_uint,C.c_void_p,C.c_size_t,C.c_void_p,C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(C.c_size_t),C.POINTER(C.c_uint8),C.POINTER(C.c_uint64),C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(C.c_size_t),C.c_void_p,C.c_size_t];fn.restype=C.c_int
        name=function.encode('ascii');used=C.c_size_t();count=C.c_size_t();digest=(C.c_uint8*32)();stats=(C.c_uint64*7)();err=C.create_string_buffer(1024)
        status=fn(source,len(source),sidecar,len(sidecar),name,len(name),int(pure_island),ptr,n,C.c_char_p(raw_pin),buffer,len(buffer),C.byref(used),digest,stats,bits,len(bits),C.byref(count),err,len(err))
        if status not in (0,1):raise ValueError(err.value.decode('utf-8','replace') or 'fresh checked observations rejected')
        if not 0<used.value<=len(buffer) or (count.value+7)//8>len(bits):raise ValueError('invalid native result length')
        return status==0,used.value,bytes(digest).hex(),tuple(stats),count.value

    def _collect(self,status,handle,err,*,compact=False,packet_only=False):
        if status not in (0,1) or not handle.value:
            if handle.value:self.lib.glyph_native_direct_destroy_v1(handle)
            raise ValueError(err.value.decode('utf-8','replace') or 'native direct rejected')
        try:
            result={}
            for i,name in enumerate(_ARTIFACTS):
                if compact and i not in (2,4):continue
                if packet_only and i not in (1,4):continue
                data=C.c_void_p();size=C.c_size_t()
                rc=self.lib.glyph_native_direct_get_v1(handle,i,C.byref(data),C.byref(size))
                if rc:
                    if i<5:raise ValueError('missing required native artifact')
                    continue
                result[name]=C.string_at(data,size.value)
            return status==0,result
        finally:
            self.lib.glyph_native_direct_destroy_v1(handle)

    def prepare(self, source, contract, function, *, pure_island=False):
        """Prove an explicit immutable source/observation contract once.

        Reuse the returned context manager for distinct pinned packets with
        that contract. No scenario or computed result is cached.
        """
        if type(source) is str:source=source.encode('utf-8')
        if type(contract) is str:contract=contract.encode('utf-8')
        if type(source) is not bytes or type(contract) is not bytes or type(function) is not str or type(pure_island) is not bool:
            raise TypeError('source, contract, function and Boolean island required')
        fn=function.encode('ascii');lib=self.lib
        try:
            lib.glyph_native_direct_prepare_v1.argtypes=[C.c_char_p,C.c_size_t,C.c_char_p,C.c_size_t,C.c_char_p,C.c_size_t,C.c_uint,C.POINTER(C.c_void_p),C.c_void_p,C.c_size_t]
            lib.glyph_native_direct_prepare_v1.restype=C.c_int
            lib.glyph_native_direct_prepared_get_v1.argtypes=[C.c_void_p,C.c_uint,C.POINTER(C.c_void_p),C.POINTER(C.c_size_t)]
            lib.glyph_native_direct_prepared_get_v1.restype=C.c_int
            lib.glyph_native_direct_run_prepared_v1.argtypes=[C.c_void_p,C.c_char_p,C.c_size_t,C.c_char_p,C.c_size_t,C.c_char_p,C.c_size_t,C.POINTER(C.c_void_p),C.c_void_p,C.c_size_t]
            lib.glyph_native_direct_run_prepared_v1.restype=C.c_int
            lib.glyph_native_direct_prepared_destroy_v1.argtypes=[C.c_void_p]
            lib.glyph_native_direct_prepared_destroy_v1.restype=None
        except AttributeError as e:raise ValueError('library lacks prepared ABI') from e
        h=C.c_void_p();err=C.create_string_buffer(1024)
        rc=lib.glyph_native_direct_prepare_v1(source,len(source),contract,len(contract),fn,len(fn),int(pure_island),C.byref(h),err,len(err))
        if rc or not h.value:
            if h.value:lib.glyph_native_direct_prepared_destroy_v1(h)
            raise ValueError(err.value.decode('utf-8','replace') or 'native preparation rejected')
        return PreparedNativeDirect(self,h)

class PreparedNativeDirect:
    """Explicit proof handle. Close waits for active calls; no implicit reuse
    across different source or observation contracts."""
    def __init__(self,owner,handle):
        self.owner=owner;self.handle=handle;self.condition=threading.Condition();self.active=0;self.closed=False
    @contextmanager
    def _borrow(self):
        with self.condition:
            if self.closed:raise ValueError('prepared handle closed')
            self.active+=1
        try:yield self.handle
        finally:
            with self.condition:
                self.active-=1
                if not self.active:self.condition.notify_all()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
    def close(self):
        with self.condition:
            if self.closed:return
            self.closed=True
            while self.active:self.condition.wait()
            self.owner.lib.glyph_native_direct_prepared_destroy_v1(self.handle)
            self.handle=C.c_void_p()
    def __del__(self):
        try:self.close()
        except Exception:pass
    def artifacts(self):
        result={}
        with self._borrow() as handle:
            for i in (0,3,5,6,7):
                data=C.c_void_p();size=C.c_size_t()
                rc=self.owner.lib.glyph_native_direct_prepared_get_v1(handle,i,C.byref(data),C.byref(size))
                if rc:
                    if i not in (5,7):raise ValueError('missing prepared artifact')
                    continue
                result[_ARTIFACTS[i]]=C.string_at(data,size.value)
        return result
    def pack_numeric(self,scenarios):
        """Pack already typed numeric arrays, without executing a scenario.
        Return exact packet and digest report bytes. The caller supplies
        the separate sidecar when running the packet."""
        if not isinstance(scenarios,C.Array) or scenarios._type_ is not NumericScenarioV1:
            raise TypeError('NumericScenarioV1 ctypes array required')
        try:fn=self.owner.lib.glyph_native_direct_pack_numeric_v1
        except AttributeError as e:raise ValueError('library lacks numeric packet producer') from e
        fn.argtypes=[C.c_void_p,C.POINTER(NumericScenarioV1),C.c_size_t,C.POINTER(C.c_void_p),C.c_void_p,C.c_size_t];fn.restype=C.c_int
        result=C.c_void_p();err=C.create_string_buffer(1024)
        with self._borrow() as handle:
            status=fn(handle,scenarios,len(scenarios),C.byref(result),err,len(err))
        return self.owner._collect(status,result,err,packet_only=True)[1]

    def pack_numeric_into(self,scenarios,buffer):
        """Fill a caller-owned uint8 ctypes array; return (used, SHA256 hex).
        On error discard packet bytes. The buffer and all input arrays must
        be distinct valid memory ranges and remain alive for the call."""
        if not isinstance(scenarios,C.Array) or scenarios._type_ is not NumericScenarioV1:
            raise TypeError('NumericScenarioV1 ctypes array required')
        if not isinstance(buffer,C.Array) or buffer._type_ is not C.c_uint8:
            raise TypeError('uint8 ctypes output array required')
        try:fn=self.owner.lib.glyph_native_direct_pack_numeric_into_v1
        except AttributeError as e:raise ValueError('library lacks preallocated numeric producer') from e
        fn.argtypes=[C.c_void_p,C.POINTER(NumericScenarioV1),C.c_size_t,C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(C.c_size_t),C.POINTER(C.c_uint8),C.c_void_p,C.c_size_t];fn.restype=C.c_int
        used=C.c_size_t();digest=(C.c_uint8*32)();err=C.create_string_buffer(1024)
        with self._borrow() as handle:
            status=fn(handle,scenarios,len(scenarios),buffer,len(buffer),C.byref(used),digest,err,len(err))
        if status:raise ValueError(err.value.decode('utf-8','replace') or 'numeric destination rejected')
        if not 0<used.value<=len(buffer):raise ValueError('invalid native destination length')
        return used.value,bytes(digest).hex()

    @staticmethod
    def _observation_packet(packet):
        if isinstance(packet, bytes):
            return C.c_char_p(packet),len(packet)
        if isinstance(packet,C.Array) and packet._type_ is C.c_uint8:
            return packet,len(packet)
        raise TypeError('immutable bytes or stable uint8 ctypes input array required')

    def observation_size(self,packet):
        """Return required binary observation result capacity after shape checks.
        The actual run verifies the packet pin and full contents."""
        ptr,n=self._observation_packet(packet)
        try:fn=self.owner.lib.glyph_native_direct_observation_size_v1
        except AttributeError as e:raise ValueError('library lacks binary observation API') from e
        fn.argtypes=[C.c_void_p,C.c_void_p,C.c_size_t,C.POINTER(C.c_size_t),C.c_void_p,C.c_size_t];fn.restype=C.c_int
        size=C.c_size_t();err=C.create_string_buffer(1024)
        with self._borrow() as h:status=fn(h,ptr,n,C.byref(size),err,len(err))
        if status:raise ValueError(err.value.decode('utf-8','replace') or 'observation packet shape rejected')
        return size.value

    def run_observations_into(self,packet,packet_sha256,buffer):
        """Binary observations only: does NOT evaluate scenario assertions.
        Caller owns input and destination; do not mutate input during the
        call. Returns used bytes, result digest, and seven work counters.
        Use run_compact for scenario assertions and provenance text."""
        ptr,n=self._observation_packet(packet)
        if not isinstance(buffer,C.Array) or buffer._type_ is not C.c_uint8:
            raise TypeError('uint8 ctypes output array required')
        if not isinstance(packet_sha256,str):raise TypeError('trusted SHA256 hex string required')
        try:raw_pin=bytes.fromhex(packet_sha256)
        except ValueError as e:raise ValueError('invalid trusted SHA256') from e
        if len(raw_pin)!=32 or len(packet_sha256)!=64:raise ValueError('invalid trusted SHA256')
        try:fn=self.owner.lib.glyph_native_direct_observations_into_v1
        except AttributeError as e:raise ValueError('library lacks binary observation API') from e
        fn.argtypes=[C.c_void_p,C.c_void_p,C.c_size_t,C.c_void_p,C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(C.c_size_t),C.POINTER(C.c_uint8),C.POINTER(C.c_uint64),C.c_void_p,C.c_size_t];fn.restype=C.c_int
        used=C.c_size_t();digest=(C.c_uint8*32)();stats=(C.c_uint64*7)();err=C.create_string_buffer(1024)
        with self._borrow() as h:status=fn(h,ptr,n,C.c_char_p(raw_pin),buffer,len(buffer),C.byref(used),digest,stats,err,len(err))
        if status:raise ValueError(err.value.decode('utf-8','replace') or 'binary observation execution rejected')
        if not 0<used.value<=len(buffer):raise ValueError('invalid native observation length')
        return used.value,bytes(digest).hex(),tuple(stats)

    def prepare_assertions(self,sidecar):
        """Compile a fixed, validated scenario sidecar once. Independent
        immutable handle bound to this source/contract and horizons."""
        if type(sidecar) is str:sidecar=sidecar.encode('utf-8')
        if type(sidecar) is not bytes:raise TypeError('sidecar bytes or string required')
        try:
            fn=self.owner.lib.glyph_native_direct_assertions_prepare_v1
            destroy=self.owner.lib.glyph_native_direct_assertions_destroy_v1
        except AttributeError as e:raise ValueError('library lacks compiled assertion ABI') from e
        fn.argtypes=[C.c_void_p,C.c_char_p,C.c_size_t,C.POINTER(C.c_void_p),C.POINTER(C.c_size_t),C.c_void_p,C.c_size_t];fn.restype=C.c_int
        destroy.argtypes=[C.c_void_p];destroy.restype=None
        h=C.c_void_p();count=C.c_size_t();err=C.create_string_buffer(1024)
        with self._borrow() as source:status=fn(source,sidecar,len(sidecar),C.byref(h),C.byref(count),err,len(err))
        if status or not h.value:
            if h.value:destroy(h)
            raise ValueError(err.value.decode('utf-8','replace') or 'assertion preparation rejected')
        return CompiledObservationAssertions(self.owner,h,count.value)

    def run_checked_observations_into(self,assertions,packet,packet_sha256,buffer,bits):
        """All compiled assertions + binary observations; caller-owned outputs.
        Returns (all_pass, used, result_digest, seven_stats); packed assertion
        bits live in the caller buffer. Status 1 is a valid assertion failure."""
        if not isinstance(assertions,CompiledObservationAssertions) or assertions.owner is not self.owner:
            raise TypeError('assertion plan from this native library required')
        ptr,n=self._observation_packet(packet)
        if not isinstance(buffer,C.Array) or buffer._type_ is not C.c_uint8 or not isinstance(bits,C.Array) or bits._type_ is not C.c_uint8:
            raise TypeError('uint8 ctypes output arrays required')
        if len(bits)<assertions.bit_bytes:raise ValueError('insufficient assertion bit capacity')
        if not isinstance(packet_sha256,str):raise TypeError('trusted SHA256 hex string required')
        try:raw_pin=bytes.fromhex(packet_sha256)
        except ValueError as e:raise ValueError('invalid trusted SHA256') from e
        if len(raw_pin)!=32 or len(packet_sha256)!=64:raise ValueError('invalid trusted SHA256')
        try:fn=self.owner.lib.glyph_native_direct_checked_observations_into_v1
        except AttributeError as e:raise ValueError('library lacks checked observation API') from e
        fn.argtypes=[C.c_void_p,C.c_void_p,C.c_void_p,C.c_size_t,C.c_void_p,C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(C.c_size_t),C.POINTER(C.c_uint8),C.POINTER(C.c_uint64),C.POINTER(C.c_uint8),C.c_size_t,C.c_void_p,C.c_size_t];fn.restype=C.c_int
        used=C.c_size_t();digest=(C.c_uint8*32)();stats=(C.c_uint64*7)();err=C.create_string_buffer(1024)
        with self._borrow() as h,assertions._borrow() as a:
            status=fn(h,a,ptr,n,C.c_char_p(raw_pin),buffer,len(buffer),C.byref(used),digest,stats,bits,len(bits),err,len(err))
        if status not in (0,1):raise ValueError(err.value.decode('utf-8','replace') or 'checked observations rejected')
        if not 0<used.value<=len(buffer):raise ValueError('invalid native observation length')
        return status==0,used.value,bytes(digest).hex(),tuple(stats)

    def memo_stats(self):
        """Cumulative structural power cache counts, not result reuse."""
        try:fn=self.owner.lib.glyph_native_direct_prepared_memo_stats_v1
        except AttributeError as e:raise ValueError('library lacks structural memo statistics') from e
        fn.argtypes=[C.c_void_p,C.POINTER(C.c_uint64),C.c_size_t];fn.restype=C.c_int
        values=(C.c_uint64*3)()
        with self._borrow() as handle:
            if fn(handle,values,3):raise ValueError('memo stats rejected')
        return dict(entries=values[0],hits=values[1],extensions=values[2])

    def short_memo_stats(self):
        """Cumulative short-span structural memo, not data or result cache."""
        try:fn=self.owner.lib.glyph_native_direct_prepared_short_memo_stats_v1
        except AttributeError as e:raise ValueError('library lacks short structural memo statistics') from e
        fn.argtypes=[C.c_void_p,C.POINTER(C.c_uint64),C.c_size_t];fn.restype=C.c_int
        values=(C.c_uint64*3)()
        with self._borrow() as handle:
            if fn(handle,values,3):raise ValueError('short memo stats rejected')
        return dict(entries=values[0],hits=values[1],builds=values[2])

    def run(self,spec,packet,packet_sha256):
        return self._run(spec,packet,packet_sha256,compact=False)

    def run_compact(self,spec,packet,packet_sha256):
        """Return complete binary observations and compact audit/bit statuses.

        All input, output and assertion checks are identical to run().
        The separately held prepared proof and input are not returned again.
        """
        return self._run(spec,packet,packet_sha256,compact=True)

    def _run(self,spec,packet,packet_sha256,*,compact):
        if type(spec) is str:spec=spec.encode('utf-8')
        if type(spec) is not bytes or type(packet) is not bytes or type(packet_sha256) is not str:
            raise TypeError('metadata bytes, binary packet and trusted SHA256 required')
        pin=packet_sha256.encode('ascii');result=C.c_void_p();err=C.create_string_buffer(1024)
        fn=self.owner.lib.glyph_native_direct_run_prepared_v1
        if compact:
            try:fn=self.owner.lib.glyph_native_direct_run_prepared_compact_v1
            except AttributeError as e:raise ValueError('library lacks compact prepared ABI') from e
            fn.argtypes=self.owner.lib.glyph_native_direct_run_prepared_v1.argtypes
            fn.restype=C.c_int
        with self._borrow() as handle:
            status=fn(handle,spec,len(spec),packet,len(packet),pin,len(pin),C.byref(result),err,len(err))
        return self.owner._collect(status,result,err,compact=compact)

class CompiledObservationAssertions:
    """Independent metadata handle, no source handle or input/result cache."""
    def __init__(self,owner,handle,count):
        self.owner=owner;self.handle=handle;self.count=count;self.bit_bytes=(count+7)//8
        self.condition=threading.Condition();self.active=0;self.closed=False
    @contextmanager
    def _borrow(self):
        with self.condition:
            if self.closed:raise ValueError('assertion plan closed')
            self.active+=1
        try:yield self.handle
        finally:
            with self.condition:
                self.active-=1
                if not self.active:self.condition.notify_all()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
    def sidecar_sha256(self):
        fn=self.owner.lib.glyph_native_direct_assertions_pin_v1
        fn.argtypes=[C.c_void_p,C.POINTER(C.c_uint8)];fn.restype=C.c_int
        digest=(C.c_uint8*32)()
        with self._borrow() as h:
            if fn(h,digest):raise ValueError('assertion sidecar digest rejected')
        return bytes(digest).hex()
    def close(self):
        with self.condition:
            if self.closed:return
            self.closed=True
            while self.active:self.condition.wait()
            self.owner.lib.glyph_native_direct_assertions_destroy_v1(self.handle)
            self.handle=C.c_void_p()
    def __del__(self):
        try:self.close()
        except Exception:pass
