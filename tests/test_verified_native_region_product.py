"""Actual public core library product path and independent original proof."""
import copy
import hashlib
import json
import random
import shutil
import struct
import tempfile
import unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary
from glyph.verified_native_region_product import FORMAT, RECONSTRUCTIBLE_FORMAT, verify, canon, Bundle
from glyph.verified_region import Unsupported
from glyph.verified_hybrid_native import run_hybrid
from glyph.verified_hybrid import prepare_hybrid
from glyph.compilation import CompilationPipeline

BASE="""+Mode=Idle|Work|Pause|Done
*RegionState(mode:Mode,total:u32,phase:u32)
*RegionInput(reset:B,start:B,enable:B)
>region_step(s:RegionState,x:RegionInput):RegionState
  x.reset >> RegionState(Idle,0,0)
  s.mode==Idle&x.start >> RegionState(Work,0,0)
  s.mode==Work&s.total>=50000000 >> RegionState(Done,s.total,s.phase)
  s.mode==Work&s.phase>=5 >> RegionState(Pause,s.total,0)
  s.mode==Work&x.enable&s.total<50000000&s.phase<5 >> RegionState(Work,s.total+1,s.phase+1)
  s.mode==Pause&s.phase>=3 >> RegionState(Work,s.total,0)
  s.mode==Pause&x.enable&s.phase<3 >> RegionState(Pause,s.total,s.phase+1)
  _ >> s
>other_step(s:RegionState,x:RegionInput):RegionState
  x.reset >> RegionState(Idle,0,0)
  x.enable&s.total<50000000 >> RegionState(Work,s.total+1,s.phase)
  _ >> s
"""
def source(n,distinct=False):
    names=[f'c{i}'for i in range(n)]
    return BASE+'*Top('+','.join(f'{k}:RegionState'for k in names)+')\n*Input(shared:RegionInput,other:RegionInput)\n>step(s:Top,x:Input):Top\n  _ >> Top('+','.join(f'{"other_step" if distinct and i%2 else "region_step"}(s.{k},x.{"shared"if i%2 else"other"})'for i,k in enumerate(names))+')\n'
def fixture(n,ns,ticks,distinct=False,seed=248):
    rng=random.Random(seed);names=[f'c{i}'for i in range(n)]
    src=source(n,distinct);components={k:dict(backend='region',queries=([]if distinct and i%3==0 else [dict(name='total',mode=None,terms=[dict(field='total',op='>=',value=10+(i if distinct else 0))])]))for i,k in enumerate(names)}
    rows=[]
    for i in range(ns):
        t=ticks+i%3
        states={k:dict(mode=rng.choice(['Idle','Work','Pause','Done']),total=rng.randrange(100),phase=rng.randrange(5))for k in names}
        init={k:dict(reset=False,start=True,enable=True)for k in ('shared','other')}
        events=[dict(tick=j,set={rng.choice(['shared','other']):{'enable':bool(rng.randrange(2))}})for j in sorted(rng.sample(range(t),min(t,6)))]
        assertions={k:([dict(name='hit',kind='query_eventually',query='total')]if i%2 and components[k]['queries'] else[])for k in names}
        rows.append(dict(name=f's{i}',ticks=t,initial_state=states,initial_input=init,events=events,assertions=assertions))
    return src,dict(format=FORMAT,components=components,scenarios=rows)

@unittest.skipUnless(shutil.which('g++'),'g++ required')
class NativeProductTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.path=Path(cls.temp.name)/'lib.so'
        info=build(cls.path,shared=True,jobs=2);cls.L=NativeDirectLibrary(cls.path,info['sha256'])
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def execute(self,src,cfg):
        raw=canon(cfg);ok,a=self.L.run(src,raw,'step');rep=json.loads(a['report'])
        evidence=verify(src,raw,'step',a);self.assertEqual(ok,evidence['all_pass']);self.assertTrue(evidence['reference_observations_checked'])
        return raw,ok,a,rep,evidence
    def test_real_native_product_proofs_batches_and_assertions(self):
        for n,ns,t,distinct,groups,batches in [(2,3,0,False,1,1),(16,17,20,False,1,2),(4,3,5000000,True,4,4),(16,2,1000000,False,1,1)]:
            with self.subTest(n=n,ns=ns,distinct=distinct):
                src,cfg=fixture(n,ns,t,distinct)
                raw,ok,a,rep,e=self.execute(src,cfg)
                self.assertEqual((e['proof_groups'],e['child_batches']),(groups,batches))
                self.assertEqual(struct.unpack_from('<Q',a['plan'],72)[0],groups)
                self.assertEqual(struct.unpack_from('<Q',a['packet'],72)[0],batches)
                # Rebuild independent full original Python hybrid projections.
                model=CompilationPipeline().compile_text(src).model
                p=prepare_hybrid(model,'step',cfg['components']);orig=copy.deepcopy(cfg);orig['format']='glyph.verified-hybrid.scenarios.v1'
                with tempfile.TemporaryDirectory()as d:ref=run_hybrid(p,orig,Path(d),executor='reference')
                # Product report consistently provides empty query objects.
                for row in ref['scenarios']:
                    for obs in row['observations'].values():obs.setdefault('queries',{})
                self.assertEqual((ref['all_pass'],ref['scenarios']),(ok,rep['scenarios']))
                if batches>groups:
                    self.assertEqual(len(set(z['plan_sha256']for z in rep['child_plans'])),1)
        src,cfg=fixture(2,3,6,False);cfg['scenarios'][0]['assertions']['c0']=[dict(name='guaranteed_false',kind='final',field='total',value=4294967295)]
        _,ok,_,_,_=self.execute(src,cfg);self.assertFalse(ok)
    def test_typed_shared_dense_wire_tail_and_zero_events(self):
        from glyph.verified_native_region_product_typed import encode_typed_input
        src,c=fixture(16,3,901,True)
        for i,sc in enumerate(c['scenarios']):
            sc['events']=[dict(tick=t,set={'shared':{'enable':bool(t%2)},'other':{'reset':bool((t+i)%7==0)}})for t in range(800)] if i else []
        raw,ok,a,rep,_=self.execute(src,c);m,p,h=encode_typed_input(src,raw,'step')
        ok2,b=self.L.run(src,m,'step',packet=p,packet_sha256=h)
        self.assertEqual(ok,ok2);self.assertEqual(rep['scenarios'],json.loads(b['report'])['scenarios'])
        self.assertTrue(verify(src,m,'step',b,input_packet=p,input_packet_sha256=h)['verified'])
    def test_automatic_wire_sections_exact_and_reject(self):
        from glyph.verified_native_auto_typed_product import PreparedAutoTypedProduct,verify_auto_typed_product
        from glyph.verified_native_region_product_typed import SCENARIO,EVENT
        src,c=fixture(4,3,20,True)
        obs={k:dict(queries=v['queries']) for k,v in c['components'].items()}
        selector=PreparedAutoTypedProduct(src,'step',obs)
        meta=[{k:v for k,v in sc.items() if k!='events'} for sc in c['scenarios']]
        rows=[];sections=[]
        for sc in c['scenarios']:
            cur=copy.deepcopy(sc['initial_input']);rr=[]
            for e in sc['events']:
                for k,v in e['set'].items():cur[k].update(v)
                keys=sorted(e['set'],key=selector.encoder.positions.__getitem__)
                rr.append((e['tick'],sum(1<<selector.encoder.positions[k] for k in keys),bytes(selector.route_index(k,cur[k]) for k in keys)))
            rows.append(rr)
            sections.append(b''.join((SCENARIO.pack(sc['ticks'],len(rr)),*(EVENT.pack(t,mask)+ix for t,mask,ix in rr))))
        ordinary=selector.run_rows(self.L,meta,rows)
        self.assertEqual(selector.run_wire_sections(self.L,meta,sections),ordinary)
        req,p,h,ok,art=ordinary
        self.assertTrue(verify_auto_typed_product(src,req,'step',art,input_packet=p,input_packet_sha256=h)['verified'])
        i=next(i for i,r in enumerate(rows) if r);b=sections[i]
        bad=[b[:-1],b+b'x',bytearray(b),SCENARIO.pack(meta[i]['ticks']+1,len(rows[i]))+b[16:],
             SCENARIO.pack(meta[i]['ticks'],len(rows[i])+1)+b[16:],b[:24]+b'\x00\x00'+b[26:],
             b[:26]+b'\xff'+b[27:]]
        for v in bad:
            q=list(sections);q[i]=v
            with self.assertRaises((ValueError,TypeError)):selector.run_wire_sections(self.L,meta,q)
        with self.assertRaises(ValueError):selector.run_wire_sections(self.L,meta,sections[:-1])
    def test_automatic_typed_region_portfolio(self):
        from glyph.verified_native_auto_typed_product import PreparedAutoTypedProduct,run_auto_typed_product,verify_auto_typed_product,REGION_TYPED
        from glyph.verified_native_region_product_typed import encode_typed_input
        src,c=fixture(4,3,20,True);obs={k:dict(queries=v['queries'])for k,v in c['components'].items()};selector=PreparedAutoTypedProduct(src,'step',obs)
        self.assertEqual(selector.format,REGION_TYPED)
        scs=[{k:v for k,v in sc.items()if k!='events'}for sc in c['scenarios']];rows=[]
        for sc in c['scenarios']:
            cur=copy.deepcopy(sc['initial_input']);rr=[]
            for ev in sc['events']:
                for k,v in ev['set'].items():cur[k].update(v)
                keys=sorted(ev['set'],key=selector.encoder.positions.__getitem__);rr.append((ev['tick'],sum(1<<selector.encoder.positions[k]for k in keys),bytes(selector.route_index(k,cur[k])for k in keys)))
            rows.append(rr)
        req,p,h,ok,a=selector.run_rows(self.L,scs,rows);m,expected,pin=encode_typed_input(src,canon(c),'step')
        self.assertEqual((p,h),(expected,pin));self.assertEqual(self.L.run(src,m,'step',packet=p,packet_sha256=h),(ok,{k:v for k,v in a.items()if k!='selection'}))
        self.assertEqual(run_auto_typed_product(self.L,src,req,'step',p,h),(ok,a))
        self.assertTrue(verify_auto_typed_product(src,req,'step',a,input_packet=p,input_packet_sha256=h)['verified'])
        bad=json.loads(req);bad['scenarios'][0]['ticks']+=1
        with self.assertRaises(ValueError):selector.run_packet(self.L,canon(bad),p,h)
    def test_reject_invalid_scope_and_input(self):
        src,cfg=fixture(4,3,20)
        for text in [src.replace('region_step(s.c1,','region_step(s.c0,'),src.replace('  _ >> Top(','  x.shared.start >> Top(')+'  _ >> s\n',
            src.replace('region_step(s.c1,','unknown(s.c1,'),src.replace('  _ >> Top(','  _ >> step(s,x)\n>other(s:Top,x:Input):Top\n  _ >> Top('),
            src+'\n!effect(x:Top):Top\n']:
            with self.assertRaises(ValueError):self.L.run(text,canon(cfg),'step')
        for change in [lambda x:x['scenarios'][1].update(name=x['scenarios'][0]['name']),
            lambda x:x['scenarios'][0]['initial_input'].update(extra={}),lambda x:x['scenarios'][0]['assertions'].pop('c1'),
            lambda x:x['components']['c1']['queries'][0]['terms'][0].update(value=True),
            lambda x:x['scenarios'][0]['events'].append(dict(tick=100000000,set={'shared':{'enable':True}})),
            lambda x:x['components']['c1'].update(backend='affine')]:
            bad=copy.deepcopy(cfg);change(bad)
            with self.assertRaises(ValueError):self.L.run(src,canon(bad),'step')
        # A valid source-level input binding swap is not an error.
        swapped=src.replace('region_step(s.c1,x.shared)','region_step(s.c1,x.other)').replace('region_step(s.c0,x.other)','region_step(s.c0,x.shared)')
        self.execute(swapped,cfg)
        with self.assertRaises(ValueError):self.L.run(src,canon(cfg),'step',pure_island=True)
        with self.assertRaises(ValueError):self.L.run(src,canon(cfg),'step',packet=b'junk',packet_sha256=hashlib.sha256(b'junk').hexdigest())
        with self.assertRaises(ValueError):self.L.prepare(src,canon(dict(format=FORMAT,components=cfg['components'])),'step')
        # Each event affects 16 independent projections; 12,501 raw
        # events are legal top input but exceed the explicit expanded cap.
        large,lc=fixture(16,1,13000)
        lc['scenarios'][0]['events']=[dict(tick=i,set={'shared':{'enable':True},'other':{'enable':False}})for i in range(12501)]
        with self.assertRaisesRegex(ValueError,'expanded event budget'):
            self.L.run(large,canon(lc),'step')
    def test_multifield_multiroute_projected_event_views(self):
        rng=random.Random(250)
        for n,distinct in [(2,False),(8,True),(16,False)]:
            src,cfg=fixture(n,3,20,distinct)
            for sc in cfg['scenarios']:
                sc['events']=[]
                for tick in range(sc['ticks']):
                    patch={}
                    for key in ('shared','other'):
                        values={f:bool(rng.randrange(2)) for f in ('enable','reset','start') if rng.randrange(2)}
                        if values:patch[key]=values
                    if patch:sc['events'].append(dict(tick=tick,set=patch))
            self.execute(src,cfg)
            for patch in [{'shared':{'enable':3}},{'shared':{}},{'shared':{'absent':True}},{'absent':{'enable':True}}]:
                bad=copy.deepcopy(cfg);bad['scenarios'][0]['events']=[dict(tick=0,set=patch)]
                with self.assertRaises(ValueError):self.L.run(src,canon(bad),'step')
    def test_dense_shared_canonical_event_arrays(self):
        src,cfg=fixture(8,2,80,True)
        for i,sc in enumerate(cfg['scenarios']):
            sc['events']=[dict(tick=t,set={'shared':{'start':bool(t%3),'enable':bool(t%2)},'other':{'reset':bool((t+i)%7==0)}})for t in range(65)]
        self.execute(src,cfg)
        cfg['format']=RECONSTRUCTIBLE_FORMAT
        spec=canon(cfg);ok,a=self.L.run(src,spec,'step')
        self.assertEqual(ok,verify(src,spec,'step',a)['all_pass'])
    def test_reconstructible_product_original_packet_proofs_and_tamper(self):
        for n,ns,t,distinct in [(2,3,0,False),(16,17,20,False),(4,3,100,True)]:
            with self.subTest(n=n,ns=ns,t=t,distinct=distinct):
                src,cfg=fixture(n,ns,t,distinct)
                spec=canon(cfg);ok,a=self.L.run(src,spec,'step')
                cfg['format']=RECONSTRUCTIBLE_FORMAT;compact=canon(cfg);other,b=self.L.run(src,compact,'step')
                self.assertEqual(ok,other);self.assertTrue(verify(src,compact,'step',b)['verified'])
                for key in ('plan','result'):
                    self.assertEqual(a[key][:40]+a[key][72:],b[key][:40]+b[key][72:])
                ra,rb=json.loads(a['report']),json.loads(b['report'])
                for k in ('format','spec_sha256'):ra.pop(k);rb.pop(k)
                self.assertEqual(ra,rb)
                pin=hashlib.sha256(src.encode()).digest()
                full=Bundle(a['packet'],b'GLYPRPK1',pin,hashlib.sha256(spec.encode()).digest())
                small=Bundle(b['packet'],b'GLYPRPH1',pin,hashlib.sha256(compact.encode()).digest())
                self.assertEqual(full.n,small.n);self.assertEqual(len(b['packet']),80+40*small.n)
                for _ in range(full.n):
                    full.read();packet=full.read()
                    self.assertEqual(hashlib.sha256(packet).digest(),small.read())
                full.end();small.end()
                for k,ix in [('packet',88),('plan',100),('result',100),('report',100)]:
                    v=bytearray(b[k]);v[ix]^=1;c=dict(b);c[k]=bytes(v)
                    cert=json.loads(b['certificate']);cert[k+'_sha256']=hashlib.sha256(c[k]).hexdigest();c['certificate']=(canon(cert)+'\n').encode()
                    with self.assertRaises((ValueError,Unsupported,KeyError,TypeError)):verify(src,compact,'step',c)
                with self.assertRaises(ValueError):verify(src,spec,'step',b)
                with self.assertRaises(ValueError):verify(src,compact+' ','step',b)
        src,cfg=fixture(4,1,20);cfg['format']=RECONSTRUCTIBLE_FORMAT
        for patch in [{'shared':{'enable':3}},{'shared':{}},{'shared':{'absent':True}},{'absent':{'enable':True}}]:
            bad=copy.deepcopy(cfg);bad['scenarios'][0]['events']=[dict(tick=0,set=patch)]
            with self.assertRaises(ValueError):self.L.run(src,canon(bad),'step')
    def test_typed_input_source_bound_snapshot_and_tamper(self):
        from glyph.verified_native_region_product_typed import encode_typed_input
        for n,ns,t,distinct in [(2,3,0,False),(16,17,20,False),(4,3,100,True)]:
            src,cfg=fixture(n,ns,t,distinct);raw=canon(cfg)
            ok,a=self.L.run(src,raw,'step')
            meta,packet,pin=encode_typed_input(src,raw,'step')
            other,b=self.L.run(src,meta,'step',packet=packet,packet_sha256=pin)
            self.assertEqual(ok,other);self.assertTrue(verify(src,meta,'step',b,input_packet=packet,input_packet_sha256=pin)['verified'])
            ra,rb=json.loads(a['report']),json.loads(b['report'])
            for k in ('format','spec_sha256','original_input_packet_sha256'):ra.pop(k,None);rb.pop(k,None)
            self.assertEqual(ra,rb)
            for k in ('plan','result'):self.assertEqual(a[k][:40]+a[k][72:],b[k][:40]+b[k][72:])
            original=Bundle(a['packet'],b'GLYPRPK1',hashlib.sha256(src.encode()).digest(),hashlib.sha256(raw.encode()).digest())
            typed=Bundle(b['packet'],b'GLYPRTH1',hashlib.sha256(src.encode()).digest(),hashlib.sha256(meta).digest())
            self.assertEqual(typed.read(),hashlib.sha256(packet).digest())
            for _ in range(original.n):
                original.read();self.assertEqual(typed.read(),hashlib.sha256(original.read()).digest())
            original.end();typed.end()
            for corrupt in (packet[:-1],packet+b'\0',b'BADMAGIC'+packet[8:],packet[:72]+bytes(32)+packet[104:]):
                with self.assertRaises(ValueError):self.L.run(src,meta,'step',packet=corrupt,packet_sha256=hashlib.sha256(corrupt).hexdigest())
            with self.assertRaises(ValueError):self.L.run(src,meta,'step',packet=packet,packet_sha256='0'*64)
            with self.assertRaises(ValueError):self.L.run(src,meta,'step')
            with self.assertRaises(ValueError):verify(src,meta,'step',b)
            with self.assertRaises(ValueError):verify(src,meta,'step',b,input_packet=packet,input_packet_sha256='0'*64)
            for key,ix in [('packet',88),('packet',128),('plan',100),('result',100),('report',100)]:
                v=bytearray(b[key]);v[ix]^=1;c=dict(b);c[key]=bytes(v)
                cert=json.loads(b['certificate']);cert[key+'_sha256']=hashlib.sha256(c[key]).hexdigest();c['certificate']=(canon(cert)+'\n').encode()
                with self.assertRaises((ValueError,Unsupported,KeyError,TypeError)):verify(src,meta,'step',c,input_packet=packet,input_packet_sha256=pin)
    def test_reusable_typed_codec_contract_and_proof_separation(self):
        from glyph.verified_native_region_product_typed import encode_typed_input,TypedProductInputEncoder
        src,cfg=fixture(8,2,40,True)
        codec=TypedProductInputEncoder(src,'step',cfg['components'])
        for i in range(3):
            if i:
                cfg['scenarios'][0]['events']=[dict(tick=t,set={'shared':{'enable':bool(t%2),'start':bool(t%3)},'other':{'reset':False}})for t in range(30)]
            raw=canon(cfg);a=encode_typed_input(src,raw,'step')
            self.assertEqual(a,codec.encode(raw));m,p,pin=a
            ok,art=self.L.run(src,m,'step',packet=p,packet_sha256=pin)
            expected,_=self.L.run(src,raw,'step');self.assertEqual(ok,expected)
            self.assertTrue(verify(src,m,'step',art,input_packet=p,input_packet_sha256=pin)['verified'])
        bad=copy.deepcopy(cfg);bad['components']['c0']['queries']=[dict(name='invalid',mode=None,terms=[dict(field='total',op='bad',value=0)])]
        with self.assertRaises(ValueError):codec.encode(canon(bad))
        # Structural conversion is not a region proof: an unsupported query is
        # still rejected by the actual native source proof before execution.
        m,p,pin=encode_typed_input(src,canon(bad),'step')
        with self.assertRaises(ValueError):self.L.run(src,m,'step',packet=p,packet_sha256=pin)
    def test_typed_shared_route_enum_and_maximum_snapshot(self):
        from glyph.verified_native_region_product_typed import encode_typed_input
        src="""+Mode=Idle|Active
+Sel=Low|High|Off
*State(mode:Mode,total:u32)
*EnumIn(reset:B,select:Sel)
*WideIn(a:B,b:B,c:B,d:B,e:B,f:B,g:B,h:B)
>enum_step(s:State,x:EnumIn):State
  x.reset >> State(Idle,0)
  x.select==High&s.total<100 >> State(Active,s.total+1)
  _ >> s
>wide_step(s:State,x:WideIn):State
  x.a&x.h&s.total<100 >> State(Active,s.total+1)
  _ >> s
*Top(z:State,a:State,b:State)
*Input(zenum:EnumIn,awide:WideIn)
>step(s:Top,x:Input):Top
  _ >> Top(enum_step(s.z,x.zenum),wide_step(s.a,x.awide),enum_step(s.b,x.zenum))
"""
        cfg=dict(format=FORMAT,components={k:dict(backend='region',queries=[])for k in ['z','a','b']},scenarios=[dict(name='heterogeneous',ticks=9,initial_state={k:dict(mode='Idle',total=0)for k in ['z','a','b']},initial_input={'zenum':dict(reset=False,select='Low'),'awide':{k:False for k in 'abcdefgh'}},events=[dict(tick=0,set={'zenum':{'select':'High'},'awide':{k:True for k in 'abcdefgh'}}),dict(tick=2,set={'zenum':{'reset':True}}),dict(tick=4,set={'zenum':{'reset':False,'select':'Off'},'awide':{'h':False}}),dict(tick=8,set={'zenum':{'select':'High'}})],assertions={k:[]for k in ['z','a','b']})])
        raw=canon(cfg);old,a=self.L.run(src,raw,'step')
        m,p,pin=encode_typed_input(src,raw,'step')
        new,b=self.L.run(src,m,'step',packet=p,packet_sha256=pin)
        self.assertEqual(old,new);self.assertTrue(verify(src,m,'step',b,input_packet=p,input_packet_sha256=pin)['verified'])
        ra,rb=json.loads(a['report']),json.loads(b['report'])
        for k in ('format','spec_sha256','original_input_packet_sha256'):ra.pop(k,None);rb.pop(k,None)
        self.assertEqual(ra,rb)
        for k in ('plan','result'):self.assertEqual(a[k][:40]+a[k][72:],b[k][:40]+b[k][72:])
    def test_direct_typed_producer_exact_rows_and_rejection(self):
        from glyph.verified_native_region_product_typed import TypedProductInputEncoder,HEADER,SCENARIO,EVENT
        src,cfg=fixture(8,2,60,False)
        codec=TypedProductInputEncoder(src,'step',cfg['components'])
        m,p,pin=codec.encode(canon(cfg));pos=HEADER.size;rows=[]
        for _ in cfg['scenarios']:
            h,n=SCENARIO.unpack_from(p,pos);pos+=SCENARIO.size;events=[]
            for _ in range(n):
                tick,mask=EVENT.unpack_from(p,pos);pos+=EVENT.size
                length=mask.bit_count();ix=p[pos:pos+length];pos+=length
                events.append((tick,mask,ix))
            rows.append(events)
        self.assertEqual(pos,len(p))
        self.assertEqual(codec.encode_rows(m,tuple(iter(x) for x in rows)),(m,p,pin))
        self.assertEqual(codec.encode_rows(json.loads(m),rows),(m,p,pin))
        ok,a=self.L.run(src,m,'step',packet=p,packet_sha256=pin)
        v=verify(src,m,'step',a,input_packet=p,input_packet_sha256=pin)
        self.assertTrue(v['verified']);self.assertEqual(v['all_pass'],ok)
        for row in [(-1,1,b'\0'),(True,1,b'\0'),(0,0,b''),(0,1,b'\xff'),(0,3,b'\0'),(0,1,bytearray(b'\0'))]:
            with self.assertRaises(ValueError):codec.encode_rows(m,[[row],rows[1]])
        with self.assertRaises(ValueError):codec.encode_rows(m,rows[:1])
        with self.assertRaises(ValueError):codec.route_index('shared',{'reset':1,'start':True,'enable':True})
    def test_large_compact_flat_parser_exact_and_strict(self):
        src,cfg=fixture(8,1,4000,False)
        sc=cfg['scenarios'][0]
        sc['events']=[dict(tick=t,set={'shared':{'enable':bool(t%2)},'other':{'reset':t%101==0}}) for t in range(4000)]
        normal=canon(cfg);ok,a=self.L.run(src,normal,'step')
        self.assertTrue(verify(src,normal,'step',a)['verified'])
        cfg['format']=RECONSTRUCTIBLE_FORMAT;raw=canon(cfg)
        self.assertGreaterEqual(len(raw),128*1024)
        ok2,b=self.L.run(src,raw,'step')
        self.assertEqual(ok,ok2);self.assertTrue(verify(src,raw,'step',b)['verified'])
        ra,rb=json.loads(a['report']),json.loads(b['report'])
        for k in ('format','spec_sha256'):ra.pop(k,None);rb.pop(k,None)
        self.assertEqual(ra,rb)
        for k in ('plan','result'):self.assertEqual(a[k][:40]+a[k][72:],b[k][:40]+b[k][72:])
        # Valid root and event field order need not be canonical.
        sc['events']=[{'set':e['set'],'tick':e['tick']} for e in sc['events']]
        variant=json.dumps({'scenarios':cfg['scenarios'],'components':cfg['components'],'format':cfg['format']},separators=(',',':'))
        ok3,c=self.L.run(src,variant,'step')
        self.assertEqual(ok,ok3);self.assertTrue(verify(src,variant,'step',c)['verified'])
        rc=json.loads(c['report']);rc.pop('format');rc.pop('spec_sha256');self.assertEqual(rc,ra)
        for bad in [raw.replace('"tick":0','"tick":0,"tick":0',1),
                    raw.replace('"tick":0','"tick":00',1),
                    raw.replace('"enable":false','"enable":false,"enable":true',1),
                    raw.replace('"events":[','"events":[],"events":[',1),
                    raw+'x']:
            self.assertNotEqual(bad,raw)
            with self.assertRaises((ValueError,TypeError,Unsupported,KeyError)):self.L.run(src,bad,'step')
    def test_full_independent_verifier_rejects_rehashed_tampering(self):
        src,cfg=fixture(2,3,12);raw,_,a,_,_=self.execute(src,cfg)
        def modified(k,v):
            b=dict(a);b[k]=v
            c=json.loads(a['certificate']);c[k+'_sha256']=hashlib.sha256(v).hexdigest();b['certificate']=(canon(c)+'\n').encode()
            return b
        # Attacker can recompute outer hashes; exact inner proof/mapping,
        # packet projection and observations still must be reconstructed.
        for k,v in [('plan',a['plan'].replace(b'"input_field":"other"',b'"input_field":"share"',1)),
                    ('packet',a['packet'][:-1]+bytes([a['packet'][-1]^1])),
                    ('result',a['result'][:-10]+bytes([a['result'][-10]^1])+a['result'][-9:]),
                    ('report',a['report'].replace(b'"native_proof_batches":1',b'"native_proof_batches":2')),
                    ('plan',a['plan']+b'\0')]:
            self.assertNotEqual(v,a[k])
            with self.assertRaises((ValueError,Unsupported,KeyError,TypeError)):verify(src,raw,'step',modified(k,v))
        # Change one wire-plan word and retain outer proof hashing.
        bundle=Bundle(a['plan'],b'GLYPRPL1',hashlib.sha256(src.encode()).digest(),hashlib.sha256(raw.encode()).digest())
        bundle.read();bundle.read();start=bundle.pos+8;inner=bundle.read();pos=start+len(inner)-8
        b=bytearray(a['plan']);b[pos]^=1
        with self.assertRaises((ValueError,Unsupported)):verify(src,raw,'step',modified('plan',bytes(b)))
        for source_,raw_ in [(src+'\n',raw),(src,raw+' ')]:
            with self.assertRaises((ValueError,Unsupported)):verify(source_,raw_,'step',a)
if __name__=='__main__':unittest.main()
