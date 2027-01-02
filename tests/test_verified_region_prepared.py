"""AOT runner: original source compiler + explicit pinned artifact boundary."""
import hashlib,json,shutil,subprocess,sys,tempfile,unittest,struct
from pathlib import Path
from glyph.verified_region_plan_cli import compile_plan,PLAN_HEADER,build_runner,build_static_kit,link_prepared
from glyph.verified_region_resident import RegionResidentSession,build
from glyph.verified_region_packet_cli import config_packets
from glyph.verified_region_packet import RegionInputEncoder
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
@unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('g++') and Path('/usr/include/openssl/sha.h').is_file(),'POSIX g++ OpenSSL runner required')
class PreparedRegionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.d=Path(cls.tmp.name)
        cls.runner=cls.d/'runner';build_runner(cls.runner)
        cls.runtime=cls.d/'native.so';build(cls.runtime);cls.runtime_sha=sha(cls.runtime)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def test_compiler_and_runner_exact_queries(self):
        root=Path(__file__).resolve().parents[1]
        x1=dict(reset=False,start=True,enable=True);x2=dict(reset=False,start=False,enable=False)
        prod=dict(produce=True,consume=False,reset=False);cons=dict(produce=False,consume=True,reset=False)
        specs=[
          (root/'examples/verified_drift_work_pause.glyph','step',
           dict(mode='Idle',total=0,phase=0),[(5,x1),(4,x2)],10000,'total',5000),
          (root/'examples/verified_relational_backlog.glyph','step',
           dict(mode='Equal',produced=0,consumed=10),[(5,prod),(4,cons)],10000,'produced',5000)]
        for i,(sf,fn,initial,spans,reps,field,limit) in enumerate(specs):
            d=self.d/str(i);d.mkdir()
            qs=[dict(name='cross',mode=None,terms=[dict(field=field,op='>=',value=limit)])]
            cfg=dict(format='glyph.verified-region.periodic.v1',queries=qs,scenarios=[
                dict(name='first',initial_state=initial,spans=[dict(duration=x,input=y) for x,y in spans],repeats=reps,assertions=[]),
                dict(name='second',initial_state=initial,spans=[dict(duration=x,input=y) for x,y in spans],repeats=1,assertions=[])])
            cf=d/'cfg.json';cf.write_text(json.dumps(cfg));qf=d/'qs.json';qf.write_text(json.dumps(qs))
            plan=d/'prepared.plan';meta=d/'certificate.json';packet=d/'input.bin';output=d/'output.bin'
            base=[sys.executable,'-m','glyph.verified_region_plan_cli']
            subprocess.run(base+['compile',str(sf),'--function',fn,'--pure-island','--scenarios',str(cf),'--packet-output',str(packet),'--output',str(plan),'--certificate',str(meta)],check=True,capture_output=True)
            info=json.loads(meta.read_text());pin=sha(plan);self.assertEqual(info['plan_sha256'],pin)
            subprocess.run(base+['verify',str(sf),'--function',fn,'--pure-island','--queries',str(qf),'--plan',str(plan),'--plan-sha256',pin],check=True,capture_output=True)
            p,encoded,_=compile_plan(sf.read_text(),fn,qs,pure_island=True);self.assertEqual(encoded,plan.read_bytes())
            self.assertEqual(packet.read_bytes(),config_packets(p,cfg,RegionInputEncoder(p)))
            cmd=[str(self.runner),'--plan',str(plan),'--plan-sha256',pin,'--runtime',str(self.runtime),'--runtime-sha256',self.runtime_sha,'--input',str(packet),'--output',str(output)]
            done=subprocess.run(cmd,check=True,capture_output=True);result=json.loads(done.stdout)
            self.assertEqual(result['route'],'relational' if p.relations else 'ordinary')
            with RegionResidentSession(p,self.runtime,runtime_sha256=self.runtime_sha) as session:
                expected,_=session.run_bytes(packet.read_bytes(),detailed=True)
                self.assertEqual(output.read_bytes(),expected)
                self.assertEqual(result['stats'],list(session.last_stats.values()))
                self.assertEqual(result['details'],[list(z.values()) for z in session.last_details])
            self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)
            self.assertEqual(output.read_bytes(),expected)
            # Independent artifact and runtime digest rejection.
            for flag in ('--plan-sha256','--runtime-sha256'):
                bad=cmd.copy();bad[bad.index(flag)+1]='0'*64;bad[bad.index('--output')+1]=str(d/'must-not-exist')
                self.assertNotEqual(subprocess.run(bad,capture_output=True).returncode,0);self.assertFalse((d/'must-not-exist').exists())
            # Correct hash is not permission to bypass native structural check.
            data=bytearray(plan.read_bytes());struct.pack_into('<Q',data,PLAN_HEADER.size,999)
            badfile=d/'tampered.plan';badfile.write_bytes(data);bad=cmd.copy();bad[bad.index('--plan')+1]=str(badfile)
            bad[bad.index('--plan-sha256')+1]=sha(badfile);bad[bad.index('--output')+1]=str(d/'bad-output')
            self.assertNotEqual(subprocess.run(bad,capture_output=True).returncode,0);self.assertFalse((d/'bad-output').exists())
            wrong=bytearray(packet.read_bytes());wrong[8]^=1;wrongfile=d/'wrong.bin';wrongfile.write_bytes(wrong)
            bad=cmd.copy();bad[bad.index('--input')+1]=str(wrongfile);bad[bad.index('--output')+1]=str(d/'bad-packet-out')
            self.assertNotEqual(subprocess.run(bad,capture_output=True).returncode,0);self.assertFalse((d/'bad-packet-out').exists())
            # Source verification must reject even a correctly pinned artifact
            # from a different observation contract.
            wrong_q=d/'wrong-queries.json';wrong_q.write_text('[]')
            self.assertNotEqual(subprocess.run(base+['verify',str(sf),'--function',fn,'--pure-island','--queries',str(wrong_q),'--plan',str(plan),'--plan-sha256',pin],capture_output=True).returncode,0)

    def test_static_kit_link_and_structural_validation(self):
        root=Path(__file__).resolve().parents[1];d=self.d/'static';d.mkdir()
        kit=d/'kit';km=build_static_kit(kit);manifest=kit/'kit.json'
        self.assertEqual(km['kit_sha256'],sha(manifest))
        # Ordinary and relational compiled plans linked to the same
        # reusable objects, independently checked before publication.
        for i,(source,initial,spans) in enumerate([
            (root/'examples/verified_drift_work_pause.glyph',dict(mode='Idle',total=0,phase=0),[(5,dict(reset=False,start=True,enable=True)),(4,dict(reset=False,start=False,enable=False))]),
            (root/'examples/verified_relational_deadline.glyph',dict(mode='Waiting',now=2**64-6,deadline=2**64-1),[(1,dict(tick=True,extend=False))])]):
            p,data,meta=compile_plan(source.read_text(),'step',pure_island=True)
            plan=d/('plan'+str(i));plan.write_bytes(data);exe=d/('exe'+str(i))
            link=link_prepared(plan,sha(plan),manifest,sha(manifest),exe)
            self.assertEqual(link['sha256'],sha(exe))
            checked=json.loads(subprocess.run([str(exe),'--verify-plan'],check=True,capture_output=True).stdout)
            self.assertTrue(checked['verified_native_structure']);self.assertEqual(checked['plan_sha256'],sha(plan))
            mode=initial[p.mode_name];counters={k:initial[k] for k in p.counter_names}
            packet_data=RegionInputEncoder(p).encode_periodic(mode,counters,spans,100)
            ip=d/('input'+str(i));ip.write_bytes(packet_data);out=d/('out'+str(i))
            result=json.loads(subprocess.run([str(exe),'--input',str(ip),'--output',str(out)],check=True,capture_output=True).stdout)
            self.assertEqual(result['runtime_kind'],'linked-object');self.assertEqual(result['plan_sha256'],sha(plan))
            with RegionResidentSession(p,self.runtime,runtime_sha256=self.runtime_sha) as session:
                raw,_=session.run_bytes(packet_data,detailed=True)
                self.assertEqual(out.read_bytes(),raw);self.assertEqual(result['stats'],list(session.last_stats.values()))
            self.assertNotEqual(subprocess.run([str(exe),'--plan',str(plan),'--input',str(ip),'--output',str(d/'invalid')],capture_output=True).returncode,0)
            self.assertFalse((d/'invalid').exists())
            bad=bytearray(data);struct.pack_into('<Q',bad,PLAN_HEADER.size,999);badfile=d/('bad'+str(i));badfile.write_bytes(bad)
            badexe=d/('badexe'+str(i))
            with self.assertRaises(subprocess.CalledProcessError):link_prepared(badfile,sha(badfile),manifest,sha(manifest),badexe)
            self.assertFalse(badexe.exists())
            with self.assertRaises(ValueError):link_prepared(plan,sha(plan),manifest,'0'*64,d/'bad-kit')
