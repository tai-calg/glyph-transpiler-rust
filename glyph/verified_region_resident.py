"""Source-independent resident executor for verified unsigned region plans.

This is an explicit experimental alternative to per-source C++ compilation.
The Python source proof constructs the exact typed guarded table; the
native constructor independently checks its structure, every action bound,
and query refinements. The native safety checks are not a replacement for
the source proof. No externally supplied plan is accepted by public APIs.
"""
from math import prod
from pathlib import Path
from dataclasses import dataclass
import hashlib
import shutil,struct,subprocess,weakref
from .verified_region import MAX_TICKS,MAX_EVENTS,MAX_CELLS,Unsupported
from .verified_region_native import fingerprint,HEADER,BATCH,IN,OUT,encode,decode,encode_batch,decode_batch
from .verified_multi_resident import pinned_runtime
from .verified_region_packet import RegionInputEncoder

MAX_WORK=200_000_000
MAX_PACKET=64*1024*1024+4096
from .verified_aot_wire import REGION_MAX_WORDS as MAX_WORDS
OPS={'keep':0,'set':1,'add':2,'sub':3}
CMPS={'=':0,'==':0,'!=':1,'<':2,'<=':3,'>':4,'>=':5}
ENGINES={'tick':0,'region':1,'cycle':2,'drift':3,'auto':4}
UNSET=(1<<64)-1

def plan_words(p):
    n=len(p.maxima);nm=len(p.modes);ni=len(p.inputs);nq=len(p.queries)
    if not 0<=n<=4 or not 1<=nm<=32 or not 1<=ni<=256 or nq>32:raise ValueError('resident region dimensions')
    if len(p.cuts)!=n:raise ValueError('resident cut dimension')
    nc=prod(len(c)-1 for c in p.cuts)*3**len(p.relations)
    if not nc or nc*nm*ni>MAX_CELLS:raise ValueError('resident cell budget')
    if len(p.table)!=ni or any(len(rows)!=nm or any(len(row)!=nc for row in rows) for rows in p.table):raise ValueError('resident action shape')
    if len(p.relations)>6 or len(set(p.relations))!=len(p.relations) or any(not 0<=a<b<n for a,b in p.relations):raise ValueError('resident relation dimensions')
    words=[n+(256 if p.relations else 0),nm,ni,nq,nc]
    if p.relations:words.extend((len(p.relations),*(j for pair in p.relations for j in pair)))
    words.extend(p.maxima)
    for j,c in enumerate(p.cuts):
        if not c or c[0]!=0 or c[-1]!=p.maxima[j]+1 or any(a>=b for a,b in zip(c,c[1:])):raise ValueError('resident cut shape')
        words.extend((len(c)-1,*(v-1 for v in c[1:])))
    for iv in p.table:
        for row in iv:
            for a in row:
                if len(a.updates)!=n:raise ValueError('resident action dimension')
                words.append(a.mode)
                for op,arg in a.updates:words.extend((OPS[op],arg))
    for q in p.queries:
        words.extend((UNSET if q.mode is None else q.mode,len(q.terms)))
        for j,op,v in q.terms:words.extend((j,CMPS[op],v))
    if len(words)>MAX_WORDS or any(type(w) is not int or not 0<=w<=UNSET for w in words):raise ValueError('resident plan word bounds')
    return tuple(words)

def build(path):
    """Build one generic native binary; never specialize by source."""
    cc=shutil.which('g++')
    if not cc:raise Unsupported('g++ required for region resident')
    path=Path(path);src=Path(__file__).with_name('resources')/'glyph_region_resident_v1.cpp'
    subprocess.run([cc,'-std=c++20','-O3','-shared','-fPIC',str(src),'-o',str(path)],check=True,capture_output=True,timeout=180)
    return path

def packet_horizons(p,packet):
    return _packet_horizons(fingerprint(p),len(p.maxima),packet)

def _packet_horizons(fp,n,packet):
    if type(packet) is not bytes or not HEADER.size<=len(packet)<=MAX_PACKET:raise ValueError('resident packet size')
    def item(pos,length):
        if length<HEADER.size+4+8*n or pos+length>len(packet):raise ValueError('resident packet item length')
        magic,d,t,e=HEADER.unpack_from(packet,pos)
        periodic=magic==b'GLYMRPT1'
        if magic not in (IN,b'GLYMRPT1') or d!=fp or t>MAX_TICKS or e>(64 if periodic else MAX_EVENTS) or length!=HEADER.size+4+8*n+10*e+(8 if periodic else 0):raise ValueError('resident packet item header')
        return t
    if packet[:8]!=b'GLYMBAI1':return False,[item(0,len(packet))]
    magic,d,count=BATCH.unpack_from(packet)
    if d!=fp or not 1<=count<=256:raise ValueError('resident batch header')
    pos=BATCH.size;total=0;h=[]
    for _ in range(count):
        if pos+8>len(packet):raise ValueError('resident batch length')
        length=struct.unpack_from('<Q',packet,pos)[0];pos+=8
        total+=length
        if length>1001000 or total>64*1024*1024:raise ValueError('resident batch bytes')
        h.append(item(pos,length));pos+=length
    if pos!=len(packet):raise ValueError('resident batch trailing')
    return True,h

def encode_resident_batch(p,items):
    if type(items) not in (tuple,list) or not 1<=len(items)<=256:raise ValueError('batch count')
    fp=fingerprint(p);n=len(p.maxima)
    out=bytearray(BATCH.pack(b'GLYMBAI1',fp,len(items)));total=0
    for item in items:
        is_batch,_=_packet_horizons(fp,n,item)
        if is_batch:raise ValueError('nested resident batch')
        total+=len(item)
        if len(item)>1001000 or total>64*1024*1024:raise ValueError('batch bytes')
        out.extend(struct.pack('<Q',len(item)));out.extend(item)
    return bytes(out)

class RegionResultCodec:
    """Checked per-immutable-plan layout; no per-item hashes or byte slicing.

    Native output still undergoes independent identity, observation and typed
    state validation. The cached metadata binds to the immutable proven plan.
    """
    def __init__(self,p):
        self.fp=fingerprint(p);self.modes=p.modes;self.names=p.counter_names
        self.mode_name=p.mode_name;self.maxima=p.maxima
        self.queries=tuple(q.name for q in p.queries);self.obs=len(p.modes)+len(p.queries)
        self.record=struct.Struct('<8s32sQQ'+'QQ'*self.obs+'H'+'Q'*len(p.maxima))
        self.nm=len(p.modes);self.size=self.record.size
    def item(self,data,pos,ticks):
        v=self.record.unpack_from(data,pos)
        if v[:4]!=(OUT,self.fp,ticks,self.obs):raise ValueError('result identity')
        counts={};first={};total=0
        for j,name in enumerate(self.modes):
            c,f=v[4+2*j:6+2*j]
            if c>ticks+1 or (c==0)!=(f==UNSET) or c and (f>ticks or c>ticks-f+1):raise ValueError('bad mode coverage')
            counts[name]=c;first[name]=None if f==UNSET else f;total+=c
        queries={}
        for j,name in enumerate(self.queries,self.nm):
            c,f=v[4+2*j:6+2*j]
            if c>ticks+1 or (c==0)!=(f==UNSET) or c and (f>ticks or c>ticks-f+1):raise ValueError('bad query coverage')
            queries[name]={'count':c,'first_tick':None if f==UNSET else f}
        m=v[4+2*self.obs];x=v[5+2*self.obs:]
        if m>=self.nm or total!=ticks+1 or counts[self.modes[m]]==0 or any(a>b for a,b in zip(x,self.maxima)):
            raise ValueError('invalid coverage')
        result={'counts':counts,'first_tick':first,'last_state':{self.mode_name:self.modes[m],**dict(zip(self.names,x))}}
        if self.queries:result['queries']=queries
        return result
    def single(self,data,ticks):
        if len(data)!=self.size:raise ValueError('bad output length')
        return self.item(data,0,ticks)
    def batch(self,data,horizons):
        if len(data)!=BATCH.size+len(horizons)*(8+self.size):raise ValueError('bad batch result length')
        if BATCH.unpack_from(data)!=(b'GLYMBAO1',self.fp,len(horizons)):raise ValueError('batch result identity')
        pos=BATCH.size;out=[]
        for ticks in horizons:
            if struct.unpack_from('<Q',data,pos)[0]!=self.size:raise ValueError('bad batch item length')
            pos+=8;out.append(self.item(data,pos,ticks));pos+=self.size
        return out

@dataclass(frozen=True)
class RuntimeChoice:
    path:Path
    sha256:str
    kind:str
    portfolio_sha256:str|None=None

def _sha256_pin(value):
    if type(value) is not str or len(value)!=64 or any(c not in '0123456789abcdef' for c in value):
        raise ValueError('invalid region runtime SHA256')
    return value

def select_region_runtime(p,*,binary=None,runtime_sha256=None,portfolio=None,portfolio_sha256=None):
    """Explicit trust boundary; source-derived Plan, not packet metadata,
    selects one preinstalled native implementation. Both manifest entries
    are schema-checked, only the selected file is resolved and hash-loaded.
    A rejected artifact never silently falls back to another executable.
    """
    if portfolio is None:
        if portfolio_sha256 is not None or binary is None or runtime_sha256 is None:
            raise ValueError('pinned region runtime or portfolio required')
        return RuntimeChoice(Path(binary),_sha256_pin(runtime_sha256),'explicit')
    if binary is not None or runtime_sha256 is not None or portfolio_sha256 is None:
        raise ValueError('portfolio conflicts with explicit runtime or lacks pin')
    pin=_sha256_pin(portfolio_sha256);path=Path(portfolio)
    with path.open('rb') as f:data=f.read(16385)
    if not 0<len(data)<=16384 or hashlib.sha256(data).hexdigest()!=pin:
        raise ValueError('region runtime portfolio SHA256 mismatch/size')
    from .verified_cli_json import strict_json
    manifest=strict_json(data.decode('utf-8'))
    if type(manifest) is not dict or set(manifest)!={'format','ordinary','relational'} or manifest['format']!='glyph.region-runtime-portfolio.v1':
        raise ValueError('region runtime portfolio schema')
    choices={}
    for name in ('ordinary','relational'):
        item=manifest[name]
        if type(item) is not dict or set(item)!={'path','sha256'} or type(item['path']) is not str or not item['path'] or '\x00' in item['path']:
            raise ValueError('region runtime portfolio entry')
        rel=Path(item['path'])
        if rel.is_absolute() or '..' in rel.parts or not rel.parts:
            raise ValueError('region runtime portfolio path must be relative within manifest directory')
        choices[name]=(rel,_sha256_pin(item['sha256']))
    kind='relational' if p.relations else 'ordinary'
    rel,digest=choices[kind];root=path.resolve().parent
    selected=(root/rel).resolve(strict=True)
    if not selected.is_relative_to(root) or not selected.is_file():
        raise ValueError('region runtime portfolio artifact outside manifest directory')
    return RuntimeChoice(selected,digest,kind,pin)

def open_region_session(p,*,binary=None,runtime_sha256=None,portfolio=None,portfolio_sha256=None,work_budget=MAX_WORK):
    choice=select_region_runtime(p,binary=binary,runtime_sha256=runtime_sha256,portfolio=portfolio,portfolio_sha256=portfolio_sha256)
    s=RegionResidentSession(p,choice.path,runtime_sha256=choice.sha256,work_budget=work_budget)
    s.runtime_kind=choice.kind;s.portfolio_pin=choice.portfolio_sha256
    return s

class RegionResidentSession:
    def __init__(self,p,binary,*,runtime_sha256=None,work_budget=MAX_WORK):
        import ctypes as C
        if type(work_budget) is not int or not 1<=work_budget<=MAX_WORK:raise ValueError('resident region work budget')
        self.p=p;self.work_budget=work_budget;self.last_stats=None;self.artifact_pin=runtime_sha256;self.runtime_kind="explicit";self.portfolio_pin=None;self.encoder=RegionInputEncoder(p);self._result_codec=RegionResultCodec(p)
        self.runtime=C.CDLL(str(Path(binary).resolve())) if runtime_sha256 is None else pinned_runtime(binary,runtime_sha256)
        abi=self.runtime.glyph_region_resident_abi;abi.argtypes=[];abi.restype=C.c_uint
        if abi()!=1:raise ValueError('region runtime ABI')
        create=self.runtime.glyph_region_create
        create.argtypes=[C.POINTER(C.c_uint64),C.c_size_t,C.c_void_p,C.c_void_p,C.c_size_t];create.restype=C.c_void_p
        destroy=self.runtime.glyph_region_destroy;destroy.argtypes=[C.c_void_p];destroy.restype=None
        self.fn=self.runtime.glyph_region_run
        self.fn.argtypes=[C.c_void_p,C.c_void_p,C.c_size_t,C.c_uint,C.c_uint64,C.c_void_p,C.c_size_t,C.POINTER(C.c_size_t),C.POINTER(C.c_uint64),C.c_void_p,C.c_size_t]
        self.fn.restype=C.c_int
        self._detail_fn=getattr(self.runtime,'glyph_region_run_detailed',None)
        if self._detail_fn is not None:
            self._detail_fn.argtypes=self.fn.argtypes[:-2]+[C.POINTER(C.c_uint64),C.c_size_t]+self.fn.argtypes[-2:]
            self._detail_fn.restype=C.c_int
        self.last_details=None
        w=plan_words(p);words=(C.c_uint64*len(w))(*w);error=C.create_string_buffer(256)
        h=create(words,len(w),self._result_codec.fp,error,len(error))
        if not h:raise ValueError('native region plan: '+error.value.decode('utf-8','replace'))
        self.handle=h;self._finalizer=weakref.finalize(self,destroy,h)
    def close(self):
        if self._finalizer.alive:self._finalizer()
        self.handle=None
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
    def run_bytes(self,packet,*,engine='auto',detailed=False):
        import ctypes as C
        self.last_stats=None;self.last_details=None
        if self.handle is None:raise ValueError('closed region resident session')
        if engine not in ENGINES:raise ValueError('unknown region resident engine')
        batch,h=_packet_horizons(self._result_codec.fp,len(self._result_codec.maxima),packet)
        size=self._result_codec.size
        cap=BATCH.size+len(h)*(8+size) if batch else size
        out=C.create_string_buffer(cap);used=C.c_size_t();stats=(C.c_uint64*7)();error=C.create_string_buffer(256)
        if type(detailed) is not bool:raise ValueError('detailed flag')
        arguments=(self.handle,packet,len(packet),ENGINES[engine],self.work_budget,out,cap,C.byref(used),stats)
        if detailed:
            if self._detail_fn is None:raise Unsupported('resident runtime lacks detailed batch ABI')
            details=(C.c_uint64*(len(h)*7))()
            rc=self._detail_fn(*arguments,details,len(details),error,len(error))
        else:rc=self.fn(*arguments,error,len(error))
        if rc or used.value!=cap:
            msg=error.value.decode('utf-8','replace')
            if 'work budget' in msg:raise Unsupported('resident region work budget exceeded')
            raise ValueError('native region run: '+msg)
        keys=('logical','jumps','region_skipped','exact_skipped','drift_skipped','charged','drift_rejections')
        d=dict(zip(keys,stats))
        if d['logical']!=sum(h) or d['logical']!=sum(d[k] for k in keys[1:5]) or d['charged']>self.work_budget:raise ValueError('resident work accounting')
        result=out.raw
        value=self._result_codec.batch(result,h) if batch else self._result_codec.single(result,h[0])
        if detailed:
            rows=[dict(zip(keys,details[7*i:7*(i+1)])) for i in range(len(h))]
            if any(r['logical']!=n or r['logical']!=sum(r[k] for k in keys[1:5]) for r,n in zip(rows,h)) or any(sum(r[k] for r in rows)!=d[k] for k in keys):
                raise ValueError('resident detailed work accounting')
            self.last_details=rows
        self.last_stats=d
        return result,value
    def run_encoded(self,packet,*,engine='auto'):
        return self.run_bytes(packet,engine=engine)[1]
    def run(self,mode,counters,input_,ticks,events=(),*,engine='auto'):
        return self.run_encoded(self.encoder.encode_full(mode,counters,input_,ticks,events),engine=engine)
    def run_batch(self,items,*,engine='auto',detailed=False):
        if detailed:return self.run_bytes(encode_resident_batch(self.p,items),engine=engine,detailed=True)[1]
        return self.run_encoded(encode_resident_batch(self.p,items),engine=engine)

def main(argv=None):
    import argparse,json,hashlib,os,tempfile,time
    a=argparse.ArgumentParser(description='Build the source-independent checked region runtime')
    a.add_argument('--output',type=Path,required=True);x=a.parse_args(argv)
    if x.output.exists():a.error('output exists')
    t=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=x.output.parent) as d:
        f=Path(d)/'runtime.so';build(f);os.link(f,x.output)
    print(json.dumps({'runtime':'glyph-region-resident-v1','path':str(x.output),'sha256':hashlib.sha256(x.output.read_bytes()).hexdigest(),'build_ms':(time.perf_counter()-t)*1000}))
    return 0

if __name__=='__main__':raise SystemExit(main())
