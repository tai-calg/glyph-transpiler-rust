"""Pack source-proved plans into prelinked native templates, without linker."""
import hashlib,json,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.verified_aot_template_cli import build_template,pack,FOOTER,compile_run
from glyph.verified_region_plan_cli import compile_plan as region_plan,PLAN_HEADER
from glyph.verified_region_packet_cli import config_packets
from glyph.verified_region_packet import RegionInputEncoder
from glyph.verified_region_resident import RegionResidentSession,build as region_build
from glyph.verified_multi_plan_cli import compile_plan as multi_plan,HEADER as MULTI_HEADER
from glyph.verified_multi_resident import FullSnapshotEncoder
from glyph.verified_multi_native import MultiNativeSession,decode
from glyph.verified_multi_packet_cli import horizons

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
@unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('g++') and Path('/usr/include/openssl/sha.h').is_file(),'Linux GNU OpenSSL required')
class TemplateTests(unittest.TestCase):
    def test_packed_both_families_and_integrity(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as d:
            q=Path(d);templates={}
            for kind in ('region','multi'):
                template=q/(kind+'-template');info=build_template(kind,template);self.assertEqual(sha(template),info['sha256']);templates[kind]=template
                self.assertNotEqual(subprocess.run([str(template),'--verify-plan'],capture_output=True).returncode,0)
            region_runtime=region_build(q/'region.so')
            for i,(fn,initial,spans) in enumerate([
                ('verified_drift_work_pause.glyph',dict(mode='Idle',total=0,phase=0),[(5,dict(reset=False,start=True,enable=True)),(4,dict(reset=False,start=False,enable=False))]),
                ('verified_relational_deadline.glyph',dict(mode='Waiting',now=2**64-10,deadline=2**64-1),[(1,dict(tick=True,extend=False))])]):
                p,data,meta=region_plan((root/'examples'/fn).read_text(),'step',pure_island=True)
                mode=initial[p.mode_name];ctr={k:initial[k] for k in p.counter_names}
                packet=RegionInputEncoder(p).encode_periodic(mode,ctr,spans,20000)
                with RegionResidentSession(p,region_runtime,runtime_sha256=sha(region_runtime)) as s:expected,_=s.run_bytes(packet,detailed=True)
                self.check(q,'region',i,templates,packet,data,expected,PLAN_HEADER.size)
            cfg=json.loads((root/'examples/verified_multi_control_scenarios.json').read_text())
            # Lower tick count for independent plain native oracle.
            for sc in cfg['scenarios']:
                sc['ticks']=100000;sc['events']=[e for e in sc['events'] if e['tick']<100000]
                sc['assertions']={k:[] for k in cfg['components']}
            l,data,meta=multi_plan((root/'examples/verified_multi_control.glyph').read_text(),'step',cfg['components'])
            packet=FullSnapshotEncoder(l).encode(cfg['scenarios']);h=horizons(l,packet)
            with MultiNativeSession(l.plan) as s:want,_=s.run_scenarios(cfg['scenarios'])
            actual=self.check(q,'multi',0,templates,packet,data,None,MULTI_HEADER.size)
            self.assertEqual(decode(l,actual,h),want)
            keys=('program','plan','certificate','packet','result','report')
            def outputs(name):
                folder=q/name;folder.mkdir();return {k:folder/k for k in keys}
            cfgfile=q/'multi.json';cfgfile.write_text(json.dumps(cfg))
            outs=outputs('compile-multi');info=compile_run('multi',root/'examples/verified_multi_control.glyph',cfgfile,'step',templates['multi'],sha(templates['multi']),outs)
            self.assertTrue(info['all_pass']);self.assertEqual(outs['result'].read_bytes(),actual)
            self.assertTrue(json.loads(outs['report'].read_text())['assertions_evaluated'])
            # A false assertion is checked, reported, and returns failure.
            # The output is still an exact observation of the trial.
            rs=root/'examples/verified_relational_deadline.glyph'
            rcfg=dict(format='glyph.verified-region.periodic.v1',queries=[],scenarios=[dict(name='wide',initial_state=dict(mode='Waiting',now=0,deadline=2**64-1),spans=[dict(duration=1,input=dict(tick=True,extend=False))],repeats=1000,assertions=[dict(name='wrong',kind='final',field='now',value=1001)])])
            cfile=q/'region.json';cfile.write_text(json.dumps(rcfg));outs=outputs('compile-region')
            cli=[sys.executable,'-m','glyph.verified_aot_template_cli','compile-run','--kind','region',str(rs),str(cfile),'--function','step','--pure-island','--template',str(templates['region']),'--template-sha256',sha(templates['region'])]
            args=[z for k,v in outs.items() for z in ('--'+k+'-output',str(v))]
            done=subprocess.run(cli+args,capture_output=True);self.assertEqual(done.returncode,1,done.stderr)
            self.assertFalse(json.loads(outs['report'].read_text())['all_pass'])
            self.assertFalse(json.loads(done.stdout)['all_pass'])
            original=outs['result'].read_bytes();self.assertEqual(subprocess.run(cli+args,capture_output=True).returncode,2);self.assertEqual(outs['result'].read_bytes(),original)
            rcfg['scenarios'][0]['assertions'][0]['field']='nonexistent';cfile.write_text(json.dumps(rcfg))
            bad=outputs('bad-assertion');args=[z for k,v in bad.items() for z in ('--'+k+'-output',str(v))]
            self.assertEqual(subprocess.run(cli+args,capture_output=True).returncode,2);self.assertTrue(all(not v.exists() for v in bad.values()))
    def check(self,q,kind,i,templates,packet,data,expected,offset):
        q=q/(kind+str(i));q.mkdir();template=templates[kind];plan=q/'plan';plan.write_bytes(data);ip=q/'input.bin';ip.write_bytes(packet);exe=q/'program'
        info=pack(kind,plan,sha(plan),template,sha(template),exe);self.assertEqual(sha(exe),info['sha256'])
        self.assertEqual(exe.read_bytes(),template.read_bytes()+data+FOOTER.pack(b'GLYMAOT1',len(data),bytes.fromhex(sha(plan)),bytes.fromhex(sha(template))))
        result=q/'output.bin';cmd=[str(exe),'--input',str(ip),'--output',str(result)]
        checked=json.loads(subprocess.run([str(exe),'--verify-plan'],check=True,capture_output=True).stdout);self.assertEqual(checked['plan_sha256'],sha(plan))
        got=json.loads(subprocess.run(cmd,check=True,capture_output=True).stdout);self.assertTrue(got['runtime_kind'].startswith('packed-'));actual=result.read_bytes()
        if expected is not None:self.assertEqual(actual,expected)
        self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0);self.assertEqual(actual,result.read_bytes())
        # A changed plan no longer matches the authenticated footer.
        broken=bytearray(exe.read_bytes());broken[len(template.read_bytes())+offset]^=1
        bad=q/'changed';bad.write_bytes(broken);bad.chmod(0o700)
        self.assertNotEqual(subprocess.run([str(bad),'--verify-plan'],capture_output=True).returncode,0)
        self.assertNotEqual(subprocess.run([str(bad),'--input',str(ip),'--output',str(q/'bad-output')],capture_output=True).returncode,0);self.assertFalse((q/'bad-output').exists())
        # Independent plan-structure rejection even if caller pins modified data.
        wrong=bytearray(data);struct.pack_into('<Q',wrong,offset,999);plan2=q/'wrong.plan';plan2.write_bytes(wrong)
        with self.assertRaises(subprocess.CalledProcessError):pack(kind,plan2,sha(plan2),template,sha(template),q/'badexe')
        self.assertFalse((q/'badexe').exists())
        with self.assertRaises(ValueError):pack(kind,plan,'0'*64,template,sha(template),q/'badexe')
        with self.assertRaises(ValueError):pack(kind,plan,sha(plan),template,'0'*64,q/'badexe')
        with self.assertRaises(ValueError):pack(kind,plan,sha(plan),exe,sha(exe),q/'badexe')
        other=templates['multi' if kind=='region' else 'region']
        with self.assertRaises(subprocess.CalledProcessError):pack(kind,plan,sha(plan),other,sha(other),q/'badexe')
        return actual
