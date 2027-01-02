"""Actual C ABI mixed product: original AST, exact subset proof and bytes."""
import copy
import json
import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary
from glyph.verified_native_mixed_product import MIXED_FORMAT,verify,canon
from glyph.verified_region import Unsupported
from glyph.compilation import CompilationPipeline
from test_verified_hybrid import SOURCE,CONFIG,whole_reference
@unittest.skipUnless(shutil.which('g++'),'g++ required')
class NativeMixedProductTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();p=Path(cls.tmp.name)/'lib.so';info=build(p,shared=True,jobs=2);cls.lib_path=p;cls.L=NativeDirectLibrary(p,info['sha256'])
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def fixture(self,ticks=None):
        c=copy.deepcopy(CONFIG);c['format']=MIXED_FORMAT
        if ticks is not None:
            for s in c['scenarios']:
                s['ticks']=ticks;s['events']=[e for e in s['events']if e['tick']<ticks]
        return c
    def execute(self,src,cfg):
        raw=canon(cfg);ok,a=self.L.run(src,raw,'step');e=verify(src,raw,'step',a);self.assertEqual(e['all_pass'],ok);self.assertTrue(e['original_reference'])
        return raw,ok,a,json.loads(a['report'])
    def test_actual_mixed_and_whole_source_short_trajectory(self):
        self.execute(SOURCE,self.fixture())
        c=self.fixture();c['scenarios']=[]
        for i,t in enumerate((0,1,3,8,21,50,113)):
            s=copy.deepcopy(CONFIG['scenarios'][0]);s['name']=str(i);s['ticks']=t;s['events']=[e for e in s['events']if e['tick']<t];c['scenarios'].append(s)
        raw,ok,a,r=self.execute(SOURCE,c);m=CompilationPipeline().compile_text(SOURCE).model
        for s,v in zip(c['scenarios'],r['scenarios']):
            ref,obs=whole_reference(m,s);self.assertEqual(ref,v['last_state']);self.assertEqual(obs,v['observations'])
        self.execute(SOURCE+'\n*GlyphMix0State(x:B)\n',c)
    def test_repeat_numeric_finite_affine_and_rootless(self):
        names=[f'num{i}'for i in range(8)]
        types='*SystemState('+','.join(f'{n}:RegionState'for n in names)+',affine:AffineState,finite:FiniteState,affine2:AffineState,finite2:FiniteState)'
        calls=','.join(f'region_step(s.{n},x.region)'for n in names)
        src=SOURCE.replace('*SystemState(region:RegionState,affine:AffineState,finite:FiniteState)',types).replace('region_step(s.region,x.region),affine_step',calls+',affine_step').replace('finite_step(s.finite,x.finite))','finite_step(s.finite,x.finite),affine_step(s.affine2,x.affine),finite_step(s.finite2,x.finite))')
        c=self.fixture(100000);reg=c['components'].pop('region');c['components'].update({n:copy.deepcopy(reg)for n in names})
        for n,o in [('affine2','affine'),('finite2','finite')]:c['components'][n]=copy.deepcopy(c['components'][o])
        for s in c['scenarios']:
            v=s['initial_state'].pop('region');a=s['assertions'].pop('region');s['initial_state'].update({n:copy.deepcopy(v)for n in names});s['assertions'].update({n:copy.deepcopy(a)for n in names})
            for i,n in enumerate(names):s['initial_state'][n]['total']+=i
            for n,o in [('affine2','affine'),('finite2','finite')]:s['initial_state'][n]=copy.deepcopy(s['initial_state'][o]);s['assertions'][n]=copy.deepcopy(s['assertions'][o])
            s['initial_state']['affine2']['a0']=not s['initial_state']['affine2']['a0'];s['initial_state']['finite2']['latched']=True
        self.execute(src,c)
        src2=SOURCE.replace(',finite:FiniteState)',')').replace(',finite:FiniteInput)',')').replace(',finite_step(s.finite,x.finite))',')')
        c2=self.fixture(100000);c2['components'].pop('finite')
        for s in c2['scenarios']:
            for k in ('initial_state','initial_input','assertions'):s[k].pop('finite')
            for e in s['events']:e['set'].pop('finite',None)
            s['events']=[e for e in s['events']if e['set']]
        self.execute(src2,c2)
    def test_reconstructible_mixed_transport_and_exact_reconstruction(self):
        from glyph.verified_native_mixed_product import MIXED_RECONSTRUCTIBLE_FORMAT,Bundle,digest
        cfg=self.fixture(12000)
        for sc in cfg['scenarios']:
            sc['events']=[dict(tick=t,set={'region':{'enable':bool(t%2)},'affine':{'inject':bool(t%3)}})for t in range(0,12000,3)]
        raw,ok,a,rep=self.execute(SOURCE,cfg)
        cfg['format']=MIXED_RECONSTRUCTIBLE_FORMAT
        compact,ok2,b,rep2=self.execute(SOURCE,cfg)
        self.assertEqual(ok,ok2)
        self.assertEqual(rep['scenarios'],rep2['scenarios'])
        self.assertLess(len(b['packet']),len(a['packet'])//10)
        source=SOURCE.encode('ascii');full=raw.encode('ascii');small=compact.encode('ascii')
        p=Bundle(a['plan'],b'GLYMXPL1',digest(source),digest(full))
        q=Bundle(b['plan'],b'GLYMXPL1',digest(source),digest(small))
        self.assertEqual(p.read(),q.read())
        for i in range(2):
            self.assertEqual(p.read(),q.read());self.assertEqual(p.read(),q.read())
            x,y=p.read(),q.read();cx,cy=p.read(),q.read()
            if i==0:self.assertEqual(x[:40]+x[72:],y[:40]+y[72:])
            else:self.assertEqual(x,y);self.assertEqual(cx,cy)
        p.end();q.end()
        block=Bundle(b['packet'],b'GLYMXPH1',digest(source),digest(small))
        for _ in range(4):
            offset=block.pos+8;v=block.read();tampered=dict(b);buf=bytearray(b['packet']);buf[offset+len(v)-1]^=1
            tampered['packet']=bytes(buf);cert=json.loads(b['certificate']);cert['packet_sha256']=hashlib.sha256(tampered['packet']).hexdigest()
            tampered['certificate']=(canon(cert)+'\n').encode()
            with self.assertRaises((ValueError,Unsupported,KeyError,TypeError)):verify(SOURCE,compact,'step',tampered)
        block.end()
    def test_typed_mixed_exact_producer_and_independent_recovery(self):
        from glyph.verified_native_mixed_product_typed import MixedTypedProductInputEncoder,encode_mixed_typed_input
        from glyph.verified_native_mixed_product import MIXED_RECONSTRUCTIBLE_FORMAT
        c=self.fixture(100)
        for k,sc in enumerate(c['scenarios']):
            sc['events']=[dict(tick=t,set={'region':{'enable':bool(t%2)},'affine':{'inject':bool(t%3)},'finite':{'clear':bool(t%7)}})for t in range(0,100,3)] if k else []
        c['format']=MIXED_RECONSTRUCTIBLE_FORMAT
        raw,ok,a,r=self.execute(SOURCE,c)
        enc=MixedTypedProductInputEncoder(SOURCE,'step',c['components'])
        m,pin,h=encode_mixed_typed_input(SOURCE,raw,'step')
        rows=[]
        for sc in c['scenarios']:
            current=copy.deepcopy(sc['initial_input']);rr=[]
            for ev in sc['events']:
                for k,v in ev['set'].items():current[k].update(v)
                routes=sorted(ev['set'],key=enc.positions.__getitem__)
                rr.append((ev['tick'],sum(1<<enc.positions[k]for k in routes),bytes(enc.route_index(k,current[k])for k in routes)))
            rows.append(rr)
        self.assertEqual(enc.encode_rows(m,rows),(m,pin,h))
        ok2,b=self.L.run(SOURCE,m,'step',packet=pin,packet_sha256=h)
        self.assertEqual(ok,ok2);self.assertEqual(r['scenarios'],json.loads(b['report'])['scenarios'])
        self.assertTrue(verify(SOURCE,m,'step',b,input_packet=pin,input_packet_sha256=h)['original_reference'])
        for bad in (pin+b'x',pin[:-1],b'X'+pin[1:],pin[:72]+b'X'+pin[73:]):
            bh=hashlib.sha256(bad).hexdigest()
            with self.assertRaises(ValueError):self.L.run(SOURCE,m,'step',packet=bad,packet_sha256=bh)
            with self.assertRaises((ValueError,Unsupported,KeyError,TypeError)):verify(SOURCE,m,'step',b,input_packet=bad,input_packet_sha256=bh)
        with self.assertRaises(ValueError):self.L.run(SOURCE,m,'step')
        with self.assertRaises(ValueError):verify(SOURCE,m,'step',b)
        with self.assertRaises(ValueError):verify(SOURCE,m,'step',b,input_packet=pin,input_packet_sha256='0'*64)
        # Root packet binding cannot be bypassed by recomputing artifact hash.
        hacked=dict(b);buf=bytearray(b['packet']);buf[88]^=1;hacked['packet']=bytes(buf)
        cert=json.loads(b['certificate']);cert['packet_sha256']=hashlib.sha256(hacked['packet']).hexdigest();hacked['certificate']=(canon(cert)+'\n').encode()
        with self.assertRaises(ValueError):verify(SOURCE,m,'step',hacked,input_packet=pin,input_packet_sha256=h)
    def test_typed_mixed_source_enum_full_domain(self):
        from glyph.verified_native_mixed_product_typed import MixedTypedProductInputEncoder
        c=self.fixture(31)
        src=SOURCE.replace('*FiniteInput(enable:B,clear:B)','+Choice=Zeta|Alpha|Gamma|Beta\n*FiniteInput(enable:B,clear:B,choice:Choice,b0:B,b1:B,b2:B,b3:B)').replace('s.phase==Off&x.enable >>','s.phase==Off&x.enable&x.choice==Beta&x.b3 >>')
        for sc in c['scenarios']:
            sc['initial_input']['finite'].update(choice='Zeta',b0=False,b1=False,b2=False,b3=False)
            sc['events']=[dict(tick=0,set={'finite':dict(enable=True,clear=True,choice='Beta',b0=True,b1=True,b2=True,b3=True)}),dict(tick=1,set={'finite':{'clear':False}})]
        enc=MixedTypedProductInputEncoder(src,'step',c['components'])
        self.assertEqual(enc.route_index('finite',c['scenarios'][0]['events'][0]['set']['finite']),255)
        _,ok,a,r=self.execute(src,c);m,p,h=enc.encode(canon(c))
        ok2,b=self.L.run(src,m,'step',packet=p,packet_sha256=h)
        self.assertEqual(ok,ok2);self.assertEqual(r['scenarios'],json.loads(b['report'])['scenarios'])
        self.assertTrue(verify(src,m,'step',b,input_packet=p,input_packet_sha256=h)['original_reference'])
    def test_typed_mixed_finite_singleton_dimensions(self):
        from glyph.verified_native_mixed_product_typed import MixedTypedProductInputEncoder
        src=SOURCE.replace('*FiniteInput(enable:B,clear:B)','+Singleton=Only\n*FiniteInput(enable:B,clear:B,'+','.join(f'u{i}:Singleton'for i in range(7))+')')
        c=self.fixture(31)
        for sc in c['scenarios']:sc['initial_input']['finite'].update({f'u{i}':'Only'for i in range(7)})
        _,ok,a,r=self.execute(src,c);enc=MixedTypedProductInputEncoder(src,'step',c['components']);m,p,h=enc.encode(canon(c))
        ok2,b=self.L.run(src,m,'step',packet=p,packet_sha256=h)
        self.assertEqual(ok,ok2);self.assertEqual(r['scenarios'],json.loads(b['report'])['scenarios'])
        self.assertTrue(verify(src,m,'step',b,input_packet=p,input_packet_sha256=h)['original_reference'])
    def test_indexed_mixed_dense_threshold_and_exact_hash_stream(self):
        from glyph.verified_native_mixed_product_typed import encode_mixed_typed_input
        for n in (127,128,129,2000):
            c=self.fixture(n+2);c['scenarios']=c['scenarios'][:1];sc=c['scenarios'][0]
            sc['name']='canonical subgroup / long metadata '+('A'*3000 if n==2000 else str(n))
            sc['events']=[dict(tick=t,set={'region':{'enable':bool(t%3)},'affine':{'inject':bool(t%2)},'finite':{'clear':bool(t%7)}})for t in range(n)]
            raw,ok,a,r=self.execute(SOURCE,c);m,p,h=encode_mixed_typed_input(SOURCE,raw,'step')
            ok2,b=self.L.run(SOURCE,m,'step',packet=p,packet_sha256=h)
            self.assertEqual(ok,ok2);self.assertEqual(r['scenarios'],json.loads(b['report'])['scenarios'])
            self.assertTrue(verify(SOURCE,m,'step',b,input_packet=p,input_packet_sha256=h)['original_reference'])
    def test_indexed_mixed_shared_external_wires(self):
        from glyph.verified_native_mixed_product_typed import encode_mixed_typed_input
        c=self.fixture(202);c['scenarios']=c['scenarios'][:1];sc=c['scenarios'][0]
        src=SOURCE.replace('x:FiniteInput','x:AffineInput').replace('x.clear','x.reset').replace(',finite:FiniteInput','').replace('finite_step(s.finite,x.finite)','finite_step(s.finite,x.affine)')
        src=src.replace('finite:FiniteState)','finite:FiniteState,finite2:FiniteState,affine2:AffineState)').replace('affine:AffineInput)','affine:AffineInput,affine2:AffineInput)').replace('finite_step(s.finite,x.affine))','finite_step(s.finite,x.affine),finite_step(s.finite2,x.affine),affine_step(s.affine2,x.affine2))')
        c['components']['finite2']=copy.deepcopy(c['components']['finite']);c['components']['affine2']=copy.deepcopy(c['components']['affine'])
        for k,v in [('finite2','finite'),('affine2','affine')]:
            sc['initial_state'][k]=copy.deepcopy(sc['initial_state'][v]);sc['assertions'][k]=copy.deepcopy(sc['assertions'][v])
        sc['initial_input']['affine2']=copy.deepcopy(sc['initial_input']['affine']);sc['initial_input'].pop('finite')
        sc['events']=[dict(tick=t,set={'region':{'enable':bool(t%2)},('affine2' if t%2 else 'affine'):{'inject':bool(t%3),'reset':bool(t%7==0)}})for t in range(200)]
        raw,ok,a,r=self.execute(src,c);m,p,h=encode_mixed_typed_input(src,raw,'step')
        ok2,b=self.L.run(src,m,'step',packet=p,packet_sha256=h)
        self.assertEqual(ok,ok2);self.assertEqual(r['scenarios'],json.loads(b['report'])['scenarios'])
        self.assertTrue(verify(src,m,'step',b,input_packet=p,input_packet_sha256=h)['original_reference'])
    def test_readme_runnable_example(self):
        import subprocess,sys,os
        root=Path(__file__).resolve().parents[1]
        lib=self.lib_path
        proof=subprocess.check_output([sys.executable,str(root/'examples/readme/run_mixed.py'),str(lib),hashlib.sha256(lib.read_bytes()).hexdigest()],env={**os.environ,'PYTHONPATH':str(root)})
        self.assertEqual(json.loads(proof),json.loads((root/'examples/readme/expected.json').read_bytes()))
    def test_automatic_wire_sections_exact_and_reject(self):
        from glyph.verified_native_auto_typed_product import PreparedAutoTypedProduct,verify_auto_typed_product
        from glyph.verified_native_region_product_typed import SCENARIO,EVENT
        c=self.fixture(31)
        c['scenarios'][0]['events']=[dict(tick=3,set={'region':{'enable':False},'affine':{'inject':True}}),dict(tick=9,set={'region':{'enable':True},'finite':{'clear':True}})]
        src=SOURCE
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
    def test_automatic_typed_mixed_producer_and_receipt(self):
        from glyph.verified_native_auto_typed_product import PreparedAutoTypedProduct,run_auto_typed_product,verify_auto_typed_product,MIXED_TYPED
        from glyph.verified_native_mixed_product_typed import encode_mixed_typed_input
        c=self.fixture(31);obs={k:dict(queries=v['queries'])for k,v in c['components'].items()};selector=PreparedAutoTypedProduct(SOURCE,'step',obs)
        self.assertEqual(selector.format,MIXED_TYPED)
        scs=[{k:v for k,v in sc.items()if k!='events'}for sc in c['scenarios']];rows=[]
        for sc in c['scenarios']:
            cur=copy.deepcopy(sc['initial_input']);rr=[]
            for e in sc['events']:
                for k,v in e['set'].items():cur[k].update(v)
                keys=sorted(e['set'],key=selector.encoder.positions.__getitem__);rr.append((e['tick'],sum(1<<selector.encoder.positions[k]for k in keys),bytes(selector.route_index(k,cur[k])for k in keys)))
            rows.append(rr)
        req,p,h,ok,a=selector.run_rows(self.L,scs,rows);m,expected,pin=encode_mixed_typed_input(SOURCE,canon(c),'step')
        self.assertEqual((p,h),(expected,pin));self.assertEqual(self.L.run(SOURCE,m,'step',packet=p,packet_sha256=h),(ok,{k:v for k,v in a.items()if k!='selection'}))
        self.assertEqual(run_auto_typed_product(self.L,SOURCE,req,'step',p,h),(ok,a))
        self.assertTrue(verify_auto_typed_product(SOURCE,req,'step',a,input_packet=p,input_packet_sha256=h)['verified'])
        with self.assertRaises(ValueError):verify_auto_typed_product(SOURCE,req+b' ','step',a,input_packet=p,input_packet_sha256=h)
        with self.assertRaises(ValueError):selector.run_packet(self.L,req,p,'0'*64)
        bad=dict(a);bad['selection']=a['selection']+b' '
        with self.assertRaises(ValueError):verify_auto_typed_product(SOURCE,req,'step',bad,input_packet=p,input_packet_sha256=h)
    def test_automatic_product_and_prepared_scenarios(self):
        from glyph.verified_native_auto_product import AUTO_FORMAT,PreparedAutoProduct,run_auto_product,verify_auto_product
        from glyph.verified_native_mixed_product import MIXED_RECONSTRUCTIBLE_FORMAT
        cfg=self.fixture(31)
        obs={k:dict(queries=v['queries'])for k,v in cfg['components'].items()}
        p=PreparedAutoProduct(SOURCE,'step',obs,'reconstructible')
        req,res=p.scenario_specs(cfg['scenarios'])
        self.assertEqual(res,canon(dict(cfg,format=MIXED_RECONSTRUCTIBLE_FORMAT)).encode('ascii'))
        q,ok,a=p.run_scenarios(self.L,cfg['scenarios'])
        self.assertEqual(q,req);self.assertEqual(run_auto_product(self.L,SOURCE,req,'step'),(ok,a))
        e=verify_auto_product(SOURCE,req,'step',a);self.assertTrue(e['verified']);self.assertEqual(e['all_pass'],ok)
        with self.assertRaises(ValueError):verify_auto_product(SOURCE,req+b' ', 'step',a)
        bad=json.loads(req);bad['observations']['region']['queries']=[{'name':'parity','fields':['mode'],'value':True}]
        with self.assertRaises(ValueError):run_auto_product(self.L,SOURCE,canon(bad),'step')
    def test_scope_and_rehashed_tampering(self):
        c=self.fixture(31);raw,_,a,_=self.execute(SOURCE,c)
        for bad in [SOURCE.replace('region_step(s.region,x.region)','region_step(s.affine,x.region)'),SOURCE.replace('  _ >> SystemState(','  x.region.start >> SystemState(')+'  _ >> s\n',SOURCE+'\n!effect(x:SystemState):SystemState\n']:
            with self.assertRaises(ValueError):self.L.run(bad,raw,'step')
        with self.assertRaises(ValueError):self.L.run(SOURCE,raw,'step',pure_island=True)
        with self.assertRaises(ValueError):self.L.run(SOURCE,raw,'step',packet=b'bad',packet_sha256=hashlib.sha256(b'bad').hexdigest())
        for k,v in [('plan',a['plan']+b'\0'),('packet',a['packet'][:-1]+bytes([a['packet'][-1]^1])),('result',a['result'][:-1]+bytes([a['result'][-1]^1])),('report',a['report'][:-1]+b' ')]:
            b=dict(a);b[k]=v;cert=json.loads(a['certificate']);cert[k+'_sha256']=hashlib.sha256(v).hexdigest();b['certificate']=(canon(cert)+'\n').encode()
            with self.assertRaises((ValueError,Unsupported,KeyError,TypeError)):verify(SOURCE,raw,'step',b)
if __name__=='__main__':unittest.main()
