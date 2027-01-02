"""Experimental reusable native executor for bounded joint finite roots.

Source-certified local tables and affine matrices are retained. Joint
indices are merely mixed-radix coordinates over small finite roots, not
a Cartesian expansion of the affine data state. Explicit opt-in until
performance on representative workloads justifies automatic admission.
"""
from itertools import product
from math import prod
from pathlib import Path
import shutil,struct,subprocess,hashlib,tempfile,threading
from collections import OrderedDict
from .verified_region import Unsupported
from .verified_multi_native import layout,encode_scenarios,encode,decode,MAX_NATIVE_TICKS
from .verified_boolean_wires import evaluate_wire
from .verified_affine_native import shift_terms

MAX_JOINT_CELLS=65536
MAX_WORDS=2_000_000
MAX_RESIDENT_LOGICAL_TICKS=25_600_000_000
MAX_RESIDENT_EVENTS=200_000
# Cache only a small number of immutable, digest-verified library objects.
# Never cache source proof, inputs or results here. Recheck the requested
# path's bytes on every pinned acquisition before using the same binary.
_PINNED_LIBRARIES=OrderedDict()
_PINNED_LOCK=threading.Lock()

def pinned_runtime(binary,sha256):
    import ctypes as C
    if type(sha256) is not str or len(sha256)!=64 or any(c not in '0123456789abcdef' for c in sha256):raise ValueError('invalid resident runtime SHA256')
    with Path(binary).open('rb') as f:content=f.read(64*1024**2+1)
    if not 0<len(content)<=64*1024**2 or hashlib.sha256(content).hexdigest()!=sha256:raise ValueError('resident runtime SHA256 mismatch')
    with _PINNED_LOCK:
        hit=_PINNED_LIBRARIES.get(sha256)
        if hit is not None:
            _PINNED_LIBRARIES.move_to_end(sha256);return hit
        with tempfile.TemporaryDirectory(prefix='glyph-multi-pinned-') as d:
            local=Path(d)/'runtime.so';local.write_bytes(content)
            lib=C.CDLL(str(local))
        _PINNED_LIBRARIES[sha256]=lib
        if len(_PINNED_LIBRARIES)>8:_PINNED_LIBRARIES.popitem(last=False)
        return lib

def plan(l):
    root_sizes=[len(r.states) for r in l.roots]
    input_sizes=[len(r.inputs) for r in l.roots]
    ns,ni=prod(root_sizes),prod(input_sizes)
    ne=1<<len(l.ext_fields)
    if (len(l.ext_fields)>8 or max(root_sizes+input_sizes,default=1)>256 or ns>256 or
        ns*ni>MAX_JOINT_CELLS or ns*ne>MAX_JOINT_CELLS or ni*ne>MAX_JOINT_CELLS):
        raise Unsupported('bounded joint resident table budget')
    states=list(product(*(range(n) for n in root_sizes)))
    inputs=list(product(*(range(n) for n in input_sizes)))
    st={x:i for i,x in enumerate(states)}
    # Explicit root-local state indices associated with each joint row.
    obs=sum(r.observations for r in l.roots)
    if obs>2048:raise Unsupported('bounded joint resident observation budget')
    offsets=[];base=0
    for r in l.roots:offsets.append(base);base+=r.observations
    words=[len(l.roots),len(l.plan.data),ns,ni,ne,obs,l.ext_bytes,l.output_words,
           *root_sizes,*input_sizes]
    words.extend(y for x in states for y in x)
    # Each row is assembled only using the already proved root transitions.
    words.extend(st[tuple(r.table[u][s] for r,u,s in zip(l.roots,iv,x))] for iv in inputs for x in states)
    # Reject impossible wire packets: repeated roots using one typed
    # external product must agree, as must externally wired Boolean leaves.
    for iv in inputs:
        shared={};ok=True
        for r,i in zip(l.roots,iv):
            key=r.root.input_field
            val=r.inputs[i]
            if key in shared and shared[key]!=val:ok=False
            shared[key]=val
        field_vals={r.root.input_field:dict(zip((k for k,_ in r.root.plan.input.fields),shared[r.root.input_field])) for r in l.roots}
        required=[(j,field_vals[top][f]) for j,(top,f) in enumerate(l.ext_fields) if top in field_vals]
        words.extend(int(ok and all(bool(e>>j&1)==v for j,v in required)) for e in range(ne))
    for x in states:
        observed=[]
        for i,(r,s) in enumerate(zip(l.roots,x)):
            observed.extend(offsets[i]+d for d in r.digits[s])
            observed.extend(offsets[i]+r.offsets[-1]+j for j,q in enumerate(r.pairs) if q[s])
        words.extend([len(observed),*observed])
    for c in l.plan.data:
        ap=c.plan;n=len(ap.state.fields);mask=ap.state_limit-1
        # Existing affine plan includes exact state and data columns.
        matrices=[]
        for cols in ap.columns:
            cm=tuple(v&mask for v in cols[:n])
            terms=shift_terms(cm,n)
            # Uniform column fallback uses exactly the source matrix.
            matrices.append((0,cm) if terms is None else (1,tuple(x for d,m in terms for x in (d+63,m))))
        words.extend([n,len(ap.queries),len(matrices)])
        for q in ap.queries:words.extend([q.mask,int(q.value)])
        for mode,mat in matrices:words.extend([mode,len(mat),*mat])
        # Every supported old-state wire expression is evaluated directly.
        # Irrelevant external fields are absent from wires; every leaf used
        # by evaluate_wire is enumerated in layout.ext_fields.
        for x in states:
            cs={r.root.field:dict(zip((k for k,_ in r.root.plan.state.fields),r.states[s])) for r,s in zip(l.roots,x)}
            for e in range(ne):
                ext={}
                for j,(top,f) in enumerate(l.ext_fields):ext.setdefault(top,{})[f]=bool(e>>j&1)
                iv=sum(1<<i for i,w in enumerate(c.wires) if evaluate_wire(w,cs,ext))
                mode=sum(((iv>>j)&1)<<k for k,j in enumerate(ap.controls))
                cols=ap.columns[mode];off=cols[-1]&mask
                for k,b in enumerate(ap.data):
                    if iv>>b&1:off^=cols[n+k]&mask
                words.extend([mode,off])
    if len(words)>MAX_WORDS:raise Unsupported('bounded joint resident total plan size')
    return tuple(words)

def build(path):
    """Build one generic native binary, never source-specific."""
    path=Path(path);cc=shutil.which('g++')
    if not cc:raise Unsupported('g++ required for multi resident runtime')
    src=Path(__file__).with_name('resources')/'glyph_multi_resident_v1.cpp'
    subprocess.run([cc,'-std=c++20','-O3','-shared','-fPIC',str(src),'-o',str(path)],check=True,capture_output=True,timeout=120)
    return path

class MultiResidentSession:
    def __init__(self,p,binary,*,jump=True,work_budget=MAX_NATIVE_TICKS,runtime_sha256=None):
        import ctypes as C
        if type(work_budget) is not int or not 1<=work_budget<=MAX_NATIVE_TICKS:raise ValueError('resident work budget')
        self.work_budget=work_budget
        self.jump=jump;self.layout=layout(p);w=plan(self.layout);self.words=(C.c_uint64*len(w))(*w)
        self.artifact_pin=None
        if runtime_sha256 is None:
            # Programmatic callers may explicitly trust a locally built
            # runtime. Public CLI entrypoints require a separately supplied pin.
            self.runtime=C.CDLL(str(Path(binary).resolve()))
        else:
            # Load exactly the verified bytes from a private path. Reuse
            # only the same pinned library, after rechecking the file hash.
            self.runtime=pinned_runtime(binary,runtime_sha256)
            self.artifact_pin=runtime_sha256
        self.fn=self.runtime.glyph_multi_run_stats;self.last_stats=None
        self.fn.argtypes=[C.c_int,C.POINTER(C.c_uint64),C.c_size_t,C.c_void_p,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.c_uint64]
        self.fn.restype=C.c_int
        self.identity=C.create_string_buffer(self.layout.sha)
        self.encoder=FullSnapshotEncoder(self.layout,logical_ticks=MAX_RESIDENT_LOGICAL_TICKS if jump else MAX_NATIVE_TICKS)
    def run_encoded(self,packet,horizons):
        """Validated source-specific binary packet, no JSON reconstruction.

        Packet layout is the existing multi-native-tick-v1 protocol:
        32-byte certificate hash, uint64 batch, then (uint64 ticks/count,
        byte per root state, uint64 per affine data state, input snapshot,
        repeated uint32 tick and input snapshot). Each input snapshot has
        one byte per root input and compact external Boolean wire bits.
        The native validator checks identity, bounds, shared-input and
        wire consistency, strict event ordering, total horizon and lengths.
        """
        if type(packet) is not bytes or not 40<=len(packet)<=4_000_000 or type(horizons) not in (list,tuple) or not 1<=len(horizons)<=256 or any(type(t) is not int or not 0<=t<=100_000_000 for t in horizons):
            raise ValueError('multi resident packet input')
        return self._execute(packet,horizons)
    def _execute(self,packet,horizons):
        import ctypes as C
        out=C.create_string_buffer(40+8*self.layout.output_words*len(horizons))
        self.last_stats=None;stats=(C.c_uint64*4)()
        rc=self.fn(int(self.jump),self.words,len(self.words),self.identity,packet,len(packet),out,len(out),stats,self.work_budget)
        if rc==5:raise Unsupported('resident concrete work budget')
        if rc!=0:raise ValueError(f'multi resident native validation failed: {rc}')
        rows=decode(self.layout,out.raw,horizons)
        if stats[0]!=sum(horizons) or stats[1]+stats[2]!=stats[0] or stats[3]<stats[1] or stats[3]>self.work_budget:raise ValueError('resident work accounting mismatch')
        self.last_stats=dict(logical_ticks=stats[0],concrete_ticks=stats[1],skipped_ticks=stats[2],charged_work=stats[3])
        return rows,len(packet)
    def run_items(self,items):
        if not 1<=len(items)<=256:raise ValueError('resident batch budget')
        if sum(len(x[3]) for x in items)>MAX_RESIDENT_EVENTS:raise ValueError('resident event budget')
        if not self.jump:return self._execute(encode(self.layout,items),[t for _,_,t,_ in items])
        packet=self.layout.sha+struct.pack('<Q',len(items))+b''.join(encode(self.layout,[x])[40:] for x in items)
        return self._execute(packet,[t for _,_,t,_ in items])
    def run_scenarios(self,scenarios):
        return self._execute(self.encoder.encode(scenarios),[s['ticks'] for s in scenarios])

class _PartialSnapshot(Exception):
    pass

class FullSnapshotEncoder:
    """Bounded memoization of validated full input snapshots, not results.

    Each event must still have exact field names, primitive types and
    strictly increasing tick. Partial patches use the existing typed
    patch encoder. Memo keys contain every typed input field, including
    unused leaves; Boolean/int aliasing is explicitly rejected.
    """
    def __init__(self,l,*,logical_ticks=MAX_RESIDENT_LOGICAL_TICKS):
        self.layout=l;self.logical_ticks=logical_ticks
        roots={r.root.input_field:r.root.plan.input for r in l.roots}
        ext=dict(l.plan.external)
        self.tops=tuple(roots)+tuple(ext)
        self.keys=frozenset(self.tops)
        self.fields=[]
        for k,t in roots.items():self.fields.append((k,tuple((f,bool if ty.kind=='bool' else str) for f,ty in t.fields)))
        for k,leaves in ext.items():self.fields.append((k,tuple((f,bool) for f in leaves)))
        self.shape=tuple((k,items,frozenset(f for f,_ in items)) for k,items in self.fields)
        self.roots=roots
        self.cache={}
    def snapshot(self,patch):
        if type(patch) is not dict or patch.keys()!=self.keys:raise _PartialSnapshot
        key=[]
        for k,fields,keys in self.shape:
            v=patch[k]
            if type(v) is not dict or v.keys()!=keys:raise _PartialSnapshot
            for f,ty in fields:
                a=v[f]
                if type(a) is not ty:raise ValueError('invalid typed full snapshot')
                key.append(a)
        key=tuple(key)
        if key in self.cache:return self.cache[key]
        l=self.layout
        vals={k:t.value(patch[k]) for k,t in self.roots.items()}
        roots=bytes(r.inputs.index(vals[r.root.input_field]) for r in l.roots)
        bits=sum(1<<j for j,(k,f) in enumerate(l.ext_fields) if patch[k][f])
        packed=roots+bits.to_bytes(l.ext_bytes,'little')
        if len(self.cache)<4096:self.cache[key]=packed
        return packed
    def encode(self,scenarios):
        l=self.layout
        if type(scenarios) is not list or not 1<=len(scenarios)<=256:raise ValueError('multi native scenario budget')
        try:
            out=bytearray(l.sha+struct.pack('<Q',len(scenarios)));total=ticks_total=0
            tick_struct=struct.Struct('<I')
            for s in scenarios:
                if type(s) is not dict or s.keys()!={'name','ticks','initial_state','initial_input','events','assertions'}:raise ValueError('multi native scenario fields')
                events=s['events'];ticks=s['ticks']
                if type(ticks) is not int or not 0<=ticks<=100_000_000 or type(events) is not list or len(events)>100_000:raise ValueError('multi native scenario')
                total+=len(events);ticks_total+=ticks
                if total>MAX_RESIDENT_EVENTS or ticks_total>self.logical_ticks:raise ValueError('multi resident batch budget')
                # The original encoder validates typed initial state/input.
                head=encode_scenarios(l,[{**s,'events':[]}])[40:]
                out.extend(head[:8]);out.extend(struct.pack('<Q',len(events)));out.extend(head[16:])
                prev=-1
                for e in events:
                    if type(e) is not dict or e.keys()!={'tick','set'}:raise ValueError('multi event fields')
                    tick=e['tick']
                    if type(tick) is not int or not prev<tick<ticks:raise ValueError('multi event order')
                    snap=self.snapshot(e['set'])
                    out.extend(tick_struct.pack(tick));out.extend(snap);prev=tick
            return bytes(out)
        except _PartialSnapshot:
            # The original tick-only encoder has a 200M *logical* batch
            # ceiling. Validate each scenario with that encoder, preserve
            # all packet bytes, and use the resident's bounded real work.
            if any(type(s) is not dict or type(s.get('ticks')) is not int or type(s.get('events')) is not list for s in scenarios):raise ValueError('multi resident scenario')
            if sum(s['ticks'] for s in scenarios)>self.logical_ticks or sum(len(s['events']) for s in scenarios)>MAX_RESIDENT_EVENTS:raise ValueError('multi resident batch budget')
            return l.sha+struct.pack('<Q',len(scenarios))+b''.join(encode_scenarios(l,[s])[40:] for s in scenarios)


def main(argv=None):
    import argparse,tempfile,os,json,time
    a=argparse.ArgumentParser(description="Build the source-independent Glyph multi-control resident runtime")
    a.add_argument('--output',type=Path,required=True);a=a.parse_args(argv)
    if a.output.exists():a.error('output exists')
    t=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=a.output.parent) as d:
        f=Path(d)/'runtime.so';build(f)
        # Do not overwrite an existing destination, even on race.
        os.link(f,a.output)
    print(json.dumps({'runtime':'glyph-multi-resident-v2','path':str(a.output),'sha256':hashlib.sha256(a.output.read_bytes()).hexdigest(),'build_ms':(time.perf_counter()-t)*1000}))
    return 0

if __name__=='__main__':raise SystemExit(main())
