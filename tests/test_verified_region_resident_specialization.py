"""Verified plan data specialization without per-source native compilation."""
import concurrent.futures
import ctypes as C
import hashlib
import itertools
import json
import random
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from glyph.verified_region_plan_cli import compile_plan
from glyph.verified_region_packet import RegionInputEncoder
from glyph.verified_region_specialized import _Plan

U=C.c_uint64; SZ=C.c_size_t; PTR=C.c_void_p
AUDIT=r'''
#include "glyph_region_resident_v1.cpp"
// Test-only introspection; no new public runtime symbol is required.
template<size_t N> bool audit(const Base* b,U* out,size_t words,U* masks,size_t groups){
 auto p=dynamic_cast<const Plan<N>*>(b);if(!p)return false;
 if(!p->maybe_fast(100000)||p->TABLE.size()*3!=words||p->FAST_AXES.size()!=groups)throw std::runtime_error("audit sizes");
 size_t expected=0;for(size_t g=0;g<groups;g++){if(p->FAST_BASE[g]!=expected)throw std::runtime_error("flat group offset");size_t n=1;for(size_t j=0;j<N;j++)if(p->FAST_AXES[g]&(1u<<j))n*=p->UPPER[j].size();expected+=n;}if(expected!=p->FAST_FLAT.size()||expected>p->TABLE.size())throw std::runtime_error("flat table size");
 for(size_t i=0;i<p->TABLE.size();i++){unsigned m=(i/p->NC)%p->NM;size_t iv=i/(p->NM*p->NC);auto c=p->decode(i%p->NC);typename Plan<N>::Values x{};for(size_t j=0;j<N;j++)x[j]=c[j]?p->UPPER[j][c[j]-1]+1:0;size_t idx=p->flat_index(iv,m,x);if(idx>=p->FAST_FLAT.size())throw std::runtime_error("flat index");const auto&f=p->FAST_FLAT[idx];const auto&a=p->TABLE[i];if(!p->equal_action(f.action,a))throw std::runtime_error("flat action mismatch");bool has_set=false;for(auto u:a.u)has_set|=u.op==1;if(f.desc.has_set!=has_set)throw std::runtime_error("flat set mismatch");out[3*i]=f.desc.axis;out[3*i+1]=f.desc.bound;out[3*i+2]=f.desc.fixed;}
 for(size_t i=0;i<groups;i++)masks[i]=p->FAST_AXES[i];return true;
}
extern "C" int glyph_probe_audit(const void* b,U* out,size_t words,U* masks,size_t groups){
 try{if(!b||!out||!masks)return 1;const auto*p=static_cast<const Base*>(b);
 return audit<1>(p,out,words,masks,groups)||audit<2>(p,out,words,masks,groups)||audit<3>(p,out,words,masks,groups)||audit<4>(p,out,words,masks,groups)?0:1;}catch(...){return 1;}
}
template<size_t N> int audit_ready(const Base* b){auto p=dynamic_cast<const Plan<N>*>(b);if(!p)return -1;return p->FAST_READY.load(std::memory_order_acquire)?1:0;}
extern "C" int glyph_probe_ready(const void* b){if(!b)return -2;const auto*p=static_cast<const Base*>(b);int n=audit_ready<1>(p);if(n>=0)return n;n=audit_ready<2>(p);if(n>=0)return n;n=audit_ready<3>(p);if(n>=0)return n;return audit_ready<4>(p);}
template<size_t N> bool identity_audit(const Base*b,U*out,size_t n){auto p=dynamic_cast<const Plan<N>*>(b);if(!p)return false;if(n!=p->IDENTITY_GROUP.size())throw std::runtime_error("identity audit shape");std::copy(p->IDENTITY_GROUP.begin(),p->IDENTITY_GROUP.end(),out);return true;}
extern "C" int glyph_probe_identity(const void*b,U*out,size_t n){try{const auto*p=static_cast<const Base*>(b);return identity_audit<0>(p,out,n)||identity_audit<1>(p,out,n)||identity_audit<2>(p,out,n)||identity_audit<3>(p,out,n)||identity_audit<4>(p,out,n)?0:1;}catch(...){return 1;}}
template<size_t N> bool constant_audit(const Base*b,U*out,size_t n){auto p=dynamic_cast<const Plan<N>*>(b);if(!p)return false;if(n!=p->NI*(N+3))throw std::runtime_error("constant audit shape");for(size_t i=0;i<p->NI;i++){auto id=p->CONSTANT_CLASS[i];out[i*(N+3)]=id;if(id){const auto&c=p->CONSTANT_CLASSES[id];out[i*(N+3)+1]=c.mode;for(size_t j=0;j<N;j++)out[i*(N+3)+2+j]=c.x[j];out[i*(N+3)+2+N]=c.queries;}}return true;}
extern "C" int glyph_probe_constant(const void*b,U*out,size_t n){try{const auto*p=static_cast<const Base*>(b);return constant_audit<0>(p,out,n)||constant_audit<1>(p,out,n)||constant_audit<2>(p,out,n)||constant_audit<3>(p,out,n)||constant_audit<4>(p,out,n)?0:1;}catch(...){return 1;}}
'''

def design(dim,width):
    fields=list('abcd')[:dim];modes=list('ABCD')[:dim]+['End'];hi=(1<<width)-1
    raw='+Mode='+'|'.join(modes)+'\n*State(mode:Mode,'+','.join(f+':u'+str(width) for f in fields)+')\n*Input(go:B,reset:B)\n>step(s:State,x:Input):State\n'
    lines=['  x.reset >> State(A,'+','.join('0' for _ in fields)+')']
    for i,f in enumerate(fields):
        m,n=modes[i:i+2];up=i%2==0;cond=f's.{f}<={hi-(i+1)}' if up else f's.{f}>={i+1}';value=f's.{f}'+('+' if up else '-')+str(i+1)
        lines.append(f'  x.go&s.mode=={m}&{cond} >> State({m},'+','.join(value if j==i else 's.'+z for j,z in enumerate(fields))+')')
        lines.append(f'  x.go&s.mode=={m} >> State({n},'+','.join('s.'+z for z in fields)+')')
    raw+='\n'.join(lines+['  _ >> s'])+'\n'
    qs=[dict(name=f'q{i}',mode=None,terms=[dict(field=fields[i%dim],op=op,value=127)])for i,op in enumerate(('>=','<=','!=','==','<','>'))]
    if dim>=3:qs.append(dict(name='complex',mode='B',terms=[dict(field='a',op='>=',value=127),dict(field='b',op='!=',value=127),dict(field='c',op='<=',value=127)]))
    return raw,qs,fields,modes,hi

@unittest.skipUnless(shutil.which('g++'),'g++ required')
class ResidentSpecializationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();d=Path(cls.tmp.name);src=d/'audit.cpp';src.write_text(AUDIT);lib=d/'audit.so';resources=Path(__file__).resolve().parents[1]/'glyph'/'resources'
        subprocess.run(['g++','-std=c++20','-O2','-shared','-fPIC','-pthread','-I',str(resources),str(src),'-o',str(lib)],check=True,capture_output=True,timeout=180)
        cls.l=C.CDLL(str(lib));cls.l.glyph_region_create.argtypes=[PTR,SZ,PTR,PTR,SZ];cls.l.glyph_region_create.restype=PTR;cls.l.glyph_region_destroy.argtypes=[PTR];cls.l.glyph_region_run_detailed.argtypes=[PTR,PTR,SZ,C.c_uint,U,PTR,SZ,C.POINTER(SZ),C.POINTER(U),C.POINTER(U),SZ,PTR,SZ];cls.l.glyph_probe_audit.argtypes=[PTR,PTR,SZ,PTR,SZ];cls.l.glyph_probe_ready.argtypes=[PTR];cls.l.glyph_probe_ready.restype=C.c_int;cls.l.glyph_probe_identity.argtypes=[PTR,PTR,SZ];cls.l.glyph_probe_constant.argtypes=[PTR,PTR,SZ]
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def create(self,plan):
        n=struct.unpack_from('<Q',plan,104)[0];w=(U*n).from_buffer_copy(plan[112:]);err=C.create_string_buffer(1024);h=self.l.glyph_region_create(w,n,plan[8:40],err,len(err));self.assertTrue(h,err.value);return h
    def run_packet(self,h,pk,eng=4,cap=200000000,capacity=65536,fail=False):
        out=C.create_string_buffer(b'X'*capacity,capacity);used=SZ(99);st=(U*7)(*([99]*7));detail=(U*7)(*([99]*7));err=C.create_string_buffer(1024)
        rc=self.l.glyph_region_run_detailed(h,pk,len(pk),eng,cap,out,len(out),C.byref(used),st,detail,7,err,len(err))
        if fail:
            self.assertNotEqual(rc,0);self.assertEqual(used.value,0);self.assertEqual(out.raw,b'X'*capacity);self.assertEqual(list(st),[0]*7);self.assertEqual(list(detail),[0]*7);return err.value
        self.assertEqual(rc,0,err.value);self.assertEqual(list(st),list(detail));return out.raw[:used.value],list(st)
    def test_descriptor_proof_and_irrelevant_axis_full_coverage(self):
        cells=0
        for n,width in ((1,8),(2,64),(3,16),(4,8)):
            raw,qs,_,_,_=design(n,width);_,plan,_=compile_plan(raw,'step',qs);p=_Plan(plan);h=self.create(plan)
            try:
                rows=len(p.table);groups=p.ni*p.nm;got=(U*(rows*3))();masks=(U*groups)();self.assertEqual(self.l.glyph_probe_audit(h,got,len(got),masks,groups),0)
                expected=[];seen=[]
                for i,d in enumerate(p.descriptors):expected.extend((d[-2],d[-1],p.fixed[i]))
                self.assertEqual(list(got),expected)
                # Independently enumerate all possible abstract values of each
                # dimension. Equality under coordinate elimination is required
                # for every cell, not merely the initial states in the tests.
                for iv,m in itertools.product(range(p.ni),range(p.nm)):
                    mask=0
                    for j in range(p.dim):
                        g={}
                        for c in p.cells:g.setdefault(c[:j]+c[j+1:],set()).add(p.leaf(iv,m,c,True))
                        if any(len(v)>1 for v in g.values()):mask|=1<<j
                    seen.append(mask)
                    for c in p.cells:
                        reduced=tuple(v if mask>>j&1 else 0 for j,v in enumerate(c));self.assertEqual(p.leaf(iv,m,c,True),p.leaf(iv,m,reduced,True));cells+=1
                self.assertEqual(list(masks),seen)
            finally:self.l.glyph_region_destroy(h)
        self.assertGreater(cells,1000)
    def test_active_equivalence_deterministic_shared_plan_and_budget(self):
        rng=random.Random(270102)
        for dim,width in ((1,8),(2,64),(3,16),(4,8)):
            raw,qs,fields,modes,maxv=design(dim,width);p,plan,_=compile_plan(raw,'step',qs);enc=RegionInputEncoder(p);h=self.create(plan)
            def inp():return dict(go=rng.randrange(4)!=0,reset=rng.randrange(9)==0)
            def packet(count):
                ticks=max(2000,count*4);x={f:rng.choice([0,1,126,127,128,maxv-1,maxv,rng.randrange(maxv+1)])for f in fields};events=[dict(tick=t,set=inp())for t in sorted(rng.sample(range(ticks),count))];return enc.encode_patches(rng.choice(modes),x,inp(),ticks,events)
            try:
                small=[packet(rng.randrange(0,10))for _ in range(8)];large=[packet(3200+rng.randrange(800))for _ in range(8)]
                before=[self.run_packet(h,t)for t in small];ref=[self.run_packet(h,t,0)[0]for t in large]
                # Cold small packet does not pay descriptor construction; a
                # first large packet may construct it concurrently, but the
                # same packet must choose the same admission regardless of
                # prior calls and must have identical work accounting.
                tasks=large+small+large+small;order=list(range(len(tasks)));rng.shuffle(order)
                with concurrent.futures.ThreadPoolExecutor(max_workers=12)as pool:
                    got=dict(pool.map(lambda i:(i,self.run_packet(h,tasks[i])),order))
                first=[got[i]for i in range(8)];self.assertEqual([v[0]for v in first],ref);self.assertEqual(first,[got[i]for i in range(16,24)])
                self.assertEqual(before,[got[i]for i in range(8,16)]);self.assertEqual(before,[got[i]for i in range(24,32)])
                self.assertEqual(before,[self.run_packet(h,t)for t in small]);self.assertTrue(any(s[1][1]<s[1][0]for s in first))
                for x in ('bad fingerprint','truncated','budget','capacity'):
                    pk=large[0];cap=200000000;capacity=65536
                    if x=='bad fingerprint':pk=pk[:8]+bytes(32)+pk[40:]
                    elif x=='truncated':pk=pk[:-1]
                    elif x=='budget':cap=1
                    else:capacity=1
                    self.run_packet(h,pk,cap=cap,capacity=capacity,fail=True)
                self.assertEqual(self.run_packet(h,large[0]),first[0])
                fresh=self.create(plan)
                try:
                    # Admission/accounting and the accepted work budget are
                    # reproducible even when the descriptor cache is cold.
                    cap=first[0][1][5]
                    self.assertEqual(self.run_packet(fresh,large[0],cap=cap),first[0])
                    self.assertEqual(self.run_packet(h,large[0],cap=cap),first[0])
                    if cap>1:
                        self.run_packet(fresh,large[0],cap=cap-1,fail=True)
                        self.run_packet(h,large[0],cap=cap-1,fail=True)
                    for e in range(4):
                        self.assertEqual(self.run_packet(fresh,small[0],e),self.run_packet(h,small[0],e))
                finally:self.l.glyph_region_destroy(fresh)
            finally:self.l.glyph_region_destroy(h)

    def test_exact_prefix_gate_defers_duplicate_and_periodic_cost(self):
        raw,qs,_,_,_=design(2,8);p,plan,_=compile_plan(raw,'step',qs);enc=RegionInputEncoder(p);h=self.create(plan);rng=random.Random(228)
        first={'go':True,'reset':False};second={'go':False,'reset':True};initial={'a':0,'b':0}
        try:
            # Thousands of raw input events, but no actual input changes.
            ticks=50000;times=sorted(rng.sample(range(1,ticks),4000));duplicate=enc.encode_patches('A',initial,first,ticks,[dict(tick=t,set=first)for t in times])
            old_duplicate=self.run_packet(h,duplicate);self.assertEqual(old_duplicate[0],self.run_packet(h,duplicate,0)[0]);self.assertEqual(self.l.glyph_probe_ready(h),0)
            # The outer exact period proof accounts for this whole expanded
            # sequence before the ordinary path would consider specializing.
            t=0;ev=[]
            for k in range(2000):
                if t:ev.append(dict(tick=t,set=first))
                t+=3;ev.append(dict(tick=t,set=second));t+=2
            periodic=enc.encode_patches('A',initial,first,t,ev);old_periodic=self.run_packet(h,periodic);self.assertEqual(old_periodic[0],self.run_packet(h,periodic,0)[0]);self.assertGreater(old_periodic[1][3],t*9//10);self.assertEqual(self.l.glyph_probe_ready(h),0)
            # A bounded exact prefix count, not a sampled estimate, admits
            # a sufficiently change-dense ordinary workload immediately.
            times=sorted(rng.sample(range(1,ticks),4000));irregular=enc.encode_patches('A',initial,first,ticks,[dict(tick=t,set=(second if k%2==0 else first))for k,t in enumerate(times)])
            self.run_packet(h,irregular[:8]+bytes(32)+irregular[40:],fail=True);self.assertEqual(self.l.glyph_probe_ready(h),0)
            got=self.run_packet(h,irregular);self.assertEqual(got[0],self.run_packet(h,irregular,0)[0]);self.assertEqual(self.l.glyph_probe_ready(h),1);self.assertEqual(got,self.run_packet(h,irregular))
            # Once ready, a duplicate or periodic packet still takes precisely
            # the same path and work budget as it did with a cold cache.
            self.assertEqual(old_duplicate,self.run_packet(h,duplicate));self.assertEqual(old_periodic,self.run_packet(h,periodic))
        finally:self.l.glyph_region_destroy(h)

    def test_identity_groups_across_irregular_input_windows(self):
        raw,qs,fields,modes,maxv=design(2,8)
        raw=raw.replace('*Input(go:B,reset:B)','*Input(go:B,reset:B,aux1:B,aux2:B)')
        model,plan,_=compile_plan(raw,'step',qs);p=_Plan(plan);enc=RegionInputEncoder(model);h=self.create(plan);rng=random.Random(229)
        try:
            # Independent endpoint evaluation of every input/mode/cell group.
            expected=[];checks=0
            for iv,m in itertools.product(range(p.ni),range(p.nm)):
                good=True
                for c in p.cells:
                    target,ops=p.get(iv,m,c);limits=[(p.up[j][i-1]+1 if i else 0,p.up[j][i])for j,i in enumerate(c)]
                    for x in itertools.product(*[tuple(set(a)) for a in limits]):
                        y=tuple(v if op==1 else xj+v if op==2 else xj-v if op==3 else xj for (op,v),xj in zip(ops,x));good&=(m==target and y==x);checks+=1
                expected.append(int(good))
            got=(U*len(expected))();self.assertEqual(self.l.glyph_probe_identity(h,got,len(got)),0);self.assertEqual(list(got),expected);self.assertGreater(checks,1000);self.assertGreater(sum(expected),0)
            def inp(reset=False,go=False):return dict(go=go,reset=reset,aux1=bool(rng.randrange(2)),aux2=bool(rng.randrange(2)))
            for count,ticks in ((17,1000),(4000,20000)):
                times=sorted(rng.sample(range(1,ticks),count));events=[dict(tick=t,set=inp())for t in times]
                for leave in (False,True):
                    if leave:events[-3]['set']=inp(reset=True);events[-2]['set']=inp(go=True)
                    packet=enc.encode_patches('End',{'a':127,'b':128},inp(),ticks,events);ref=self.run_packet(h,packet,0);actual=self.run_packet(h,packet)
                    self.assertEqual(actual[0],ref[0]);self.assertEqual(actual,self.run_packet(h,packet));self.assertEqual(actual[1][0],ticks)
                    if not leave:self.assertLess(actual[1][1],count//2)
                    self.run_packet(h,packet[:-2]+b'\xff\xff',fail=True)
                    if actual[1][5]>1:self.run_packet(h,packet,cap=actual[1][5]-1,fail=True)
            # A pure periodic packet remains on the existing recurrence path;
            # the new shortcut cannot introduce cross-cell outer envelopes.
        finally:self.l.glyph_region_destroy(h)

    def test_constant_class_proof_and_different_target_windows(self):
        raw,qs,_,_,_=design(2,8)
        raw=raw.replace('*Input(go:B,reset:B)','*Input(go:B,reset:B,aux1:B,aux2:B)')
        raw=raw.replace('  x.reset >> State(A,0,0)','  x.reset&x.go >> State(B,128,127)\n  x.reset >> State(A,0,0)')
        model,plan,_=compile_plan(raw,'step',qs);p=_Plan(plan);enc=RegionInputEncoder(model);h=self.create(plan);rng=random.Random(230)
        try:
            got=(U*(p.ni*(p.dim+3)))();self.assertEqual(self.l.glyph_probe_constant(h,got,len(got)),0);classes={};rev={};uniform=0
            for iv in range(p.ni):
                outputs=set()
                for m,c in itertools.product(range(p.nm),p.cells):
                    target,ops=p.get(iv,m,c);limits=[(p.up[j][i-1]+1 if i else 0,p.up[j][i]) for j,i in enumerate(c)]
                    for x in itertools.product(*[tuple(set(a))for a in limits]):
                        y=tuple(v if op==1 else xj+v if op==2 else xj-v if op==3 else xj for (op,v),xj in zip(ops,x));outputs.add((target,y))
                off=iv*(p.dim+3);cid=got[off];self.assertEqual(bool(cid),len(outputs)==1)
                if cid:
                    uniform+=1;m,x=next(iter(outputs));self.assertEqual((got[off+1],tuple(got[off+2:off+2+p.dim])),(m,x));mask=0
                    for q,(mode,terms) in enumerate(p.queries):
                        if mode not in (m,(1<<64)-1):continue
                        if all((x[j]==v,x[j]!=v,x[j]<v,x[j]<=v,x[j]>v,x[j]>=v)[op]for j,op,v in terms):mask|=1<<q
                    self.assertEqual(got[off+2+p.dim],mask)
                    self.assertEqual(classes.setdefault(cid,(m,x)),(m,x));self.assertEqual(rev.setdefault((m,x),cid),cid)
            self.assertGreaterEqual(len(classes),2);self.assertGreater(uniform,len(classes))
            def inp(go=False,reset=True):return dict(go=go,reset=reset,aux1=bool(rng.randrange(2)),aux2=bool(rng.randrange(2)))
            ticks=20000;times=sorted(rng.sample(range(1,ticks),4000))
            for mode in ('single image','varying images','ordinary tail'):
                events=[dict(tick=t,set=inp(go=mode=='varying images' and k//97%2==1))for k,t in enumerate(times)]
                if mode=='ordinary tail':events[-3]['set']=inp(go=True,reset=False);events[-2]['set']=inp(go=True,reset=True);events[-1]['set']=inp(go=False,reset=False)
                pk=enc.encode_patches('End',{'a':255,'b':255},inp(),ticks,events);ref=self.run_packet(h,pk,0);out=self.run_packet(h,pk);self.assertEqual(out[0],ref[0]);self.assertEqual(out,self.run_packet(h,pk));self.assertLess(out[1][1],len(events)//2)
                self.run_packet(h,pk[:-2]+b'\xff\xff',fail=True)
                if out[1][5]>1:self.run_packet(h,pk,cap=out[1][5]-1,fail=True)
        finally:self.l.glyph_region_destroy(h)

    def test_bulk_window_validates_every_wire_record(self):
        raw,qs,_,_,_=design(2,8);raw=raw.replace('*Input(go:B,reset:B)','*Input(go:B,reset:B,aux1:B,aux2:B)')
        model,plan,_=compile_plan(raw,'step',qs);enc=RegionInputEncoder(model);h=self.create(plan);rng=random.Random(230)
        try:
            # Many different input labels but one proved constant output.
            def inp(k,reset=True):return dict(go=False,reset=reset,aux1=bool(k&1),aux2=bool(k&2))
            ticks=20000;times=[0]+sorted(rng.sample(range(1,ticks),5999));ev=[dict(tick=t,set=inp(k%4))for k,t in enumerate(times)]
            # Force the first incompatible label after a long window, then
            # resume common-image inputs. Check exact horizon and first hits.
            for k in (127,2048,5998):ev[k]['set']=inp(k,False)
            pk=enc.encode_patches('End',{'a':255,'b':255},inp(3),ticks,ev);reference=self.run_packet(h,pk,0)[0];got=self.run_packet(h,pk)
            self.assertEqual(got[0],reference);self.assertEqual(got,self.run_packet(h,pk));self.assertLess(got[1][1],100)
            start=60+2*8;self.assertEqual(len(pk),start+10*len(ev))
            # Early/late, re-probe boundaries and immediately after the
            # transition out of an admitted window: no result publication.
            for k in (0,1,126,127,128,2047,2048,2049,4095,5998,5999):
                bad=bytearray(pk);struct.pack_into('<H',bad,start+10*k+8,65535);self.run_packet(h,bytes(bad),fail=True)
                bad=bytearray(pk);struct.pack_into('<Q',bad,start+10*k,ticks);self.run_packet(h,bytes(bad),fail=True)
                if k:
                    bad=bytearray(pk);struct.pack_into('<Q',bad,start+10*k,times[k-1]);self.run_packet(h,bytes(bad),fail=True)
            self.run_packet(h,pk[:-1],fail=True)
            self.run_packet(h,pk,cap=got[1][5]-1,fail=True)
            self.assertEqual(got,self.run_packet(h,pk,cap=got[1][5]))
        finally:self.l.glyph_region_destroy(h)
