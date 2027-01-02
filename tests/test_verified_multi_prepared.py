"""AOT proof, native output checks, and malformed artifact/packet rejection."""
import copy,hashlib,json,random,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.verified_multi_plan_cli import compile_plan,build_kit,link_prepared,HEADER
from glyph.verified_multi_resident import FullSnapshotEncoder,MultiResidentSession,build
from glyph.verified_multi_native import decode,MultiNativeSession
from glyph.verified_multi_packet_cli import horizons
from test_verified_multi_control import source,specs,reference

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
@unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('g++'),'Linux GNU toolchain required')
class MultiPreparedTests(unittest.TestCase):
    def test_compiled_multi_observations_and_rejection(self):
        rng=random.Random(171)
        with tempfile.TemporaryDirectory() as d:
            q=Path(d);kit=q/'kit.o';km=build_kit(kit);self.assertEqual(km['sha256'],sha(kit))
            runtime=build(q/'runtime.so')
            for i,n in enumerate((3,13,63)):
                raw=source(n);sp=specs(n)
                if i==1:
                    raw=raw.replace('x.ext.inject,x.ext.mix','x.ext.inject|s.b.gate,x.ext.mix!=x.control.reset')
                    sp['a']['queries']=[{'name':'g','terms':[{'field':'phase','value':'Odd'},{'field':'gate','value':True}]}]
                if i==2:raw=raw.replace('*Input(control:Ctrl,ext:Ext)','*Input(control:Ctrl)').replace('x.ext.inject,x.ext.mix','false,true')
                root=q/str(i);root.mkdir();sf=root/'source.glyph';sf.write_text(raw)
                def inp():
                    x={'control':{k:bool(rng.getrandbits(1)) for k in ('reset','hold')}}
                    if i!=2:x['ext']={k:bool(rng.getrandbits(1)) for k in ('inject','mix')}
                    return x
                scenarios=[]
                for j,t in enumerate((0,1,29,1000,8192,100000)):
                    s={'a':{'phase':rng.choice(('Even','Odd')),'gate':bool(rng.getrandbits(1))},'b':{'phase':rng.choice(('First','Second','Third')),'gate':bool(rng.getrandbits(1))},'data':{f'a{k}':bool(rng.getrandbits(1)) for k in range(n)}}
                    events=[dict(tick=k,set=inp()) for k in sorted(rng.sample(range(t),min(t,5)))]
                    scenarios.append(dict(name=str(j),ticks=t,initial_state=s,initial_input=inp(),events=events,assertions={k:[] for k in s}))
                cfg=dict(format='glyph.verified-multi-control.scenarios.v1',components=sp,scenarios=scenarios)
                cf=root/'cfg.json';cf.write_text(json.dumps(cfg));co=root/'component.json';co.write_text(json.dumps(dict(components=sp)))
                plan=root/'plan';cert=root/'meta.json';packet=root/'input.bin';exe=root/'program'
                cli=[sys.executable,'-m','glyph.verified_multi_plan_cli']
                subprocess.run(cli+['compile',str(sf),str(cf),'--function','step','--output',str(plan),'--certificate',str(cert),'--packet-output',str(packet)],check=True,capture_output=True)
                l,data,meta=compile_plan(raw,'step',sp);self.assertEqual(data,plan.read_bytes());self.assertEqual(sha(plan),meta['plan_sha256'])
                subprocess.run(cli+['verify',str(sf),str(co),'--function','step','--plan',str(plan),'--plan-sha256',sha(plan)],check=True,capture_output=True)
                built=link_prepared(plan,sha(plan),kit,sha(kit),exe);self.assertEqual(built['sha256'],sha(exe))
                h=horizons(l,packet.read_bytes());self.assertEqual(packet.read_bytes(),FullSnapshotEncoder(l).encode(scenarios))
                base=[str(exe),'--input',str(packet),'--output']
                fast=root/'fast.bin';slow=root/'slow.bin'
                stats=json.loads(subprocess.run(base+[str(fast)],check=True,capture_output=True).stdout)['stats']
                subprocess.run(base+[str(slow),'--engine','tick'],check=True,capture_output=True)
                self.assertEqual(fast.read_bytes(),slow.read_bytes())
                with MultiNativeSession(l.plan) as oracle:want,_=oracle.run_scenarios(scenarios)
                self.assertEqual(decode(l,fast.read_bytes(),h),want)
                resident=MultiResidentSession(l.plan,runtime,runtime_sha256=sha(runtime))
                actual,_=resident.run_encoded(packet.read_bytes(),h)
                self.assertEqual(actual,want);self.assertEqual(stats,list(resident.last_stats.values()))
                self.assertNotEqual(subprocess.run(base+[str(fast)],capture_output=True).returncode,0)
                self.assertEqual(fast.read_bytes(),slow.read_bytes())
                for k,content in enumerate((packet.read_bytes()[:-1],b'X'+packet.read_bytes()[1:],packet.read_bytes()+b'X',packet.read_bytes()[:56]+bytes([255])+packet.read_bytes()[57:])):
                    invalid=root/f'bad{k}';invalid.write_bytes(content);dest=root/f'badout{k}'
                    self.assertNotEqual(subprocess.run([str(exe),'--input',str(invalid),'--output',str(dest)],capture_output=True).returncode,0);self.assertFalse(dest.exists())
                # Correctly pinned corrupted native structure still cannot link.
                broken=bytearray(data);struct.pack_into('<Q',broken,HEADER.size,999);badplan=root/'badplan';badplan.write_bytes(broken)
                with self.assertRaises(subprocess.CalledProcessError):link_prepared(badplan,sha(badplan),kit,sha(kit),root/'badexe')
                self.assertFalse((root/'badexe').exists())
                broken=bytearray(data);struct.pack_into('<Q',broken,HEADER.size+8*HEADER.unpack_from(data)[4],0);badplan.write_bytes(broken)
                with self.assertRaises(subprocess.CalledProcessError):link_prepared(badplan,sha(badplan),kit,sha(kit),root/'badexe')
                with self.assertRaises(ValueError):link_prepared(plan,sha(plan),kit,'0'*64,root/'badexe')
                with self.assertRaises(ValueError):link_prepared(plan,'0'*64,kit,sha(kit),root/'badexe')
                other=copy.deepcopy(sp);other['data']['queries']=[];co.write_text(json.dumps(dict(components=other)))
                self.assertNotEqual(subprocess.run(cli+['verify',str(sf),str(co),'--function','step','--plan',str(plan),'--plan-sha256',sha(plan)],capture_output=True).returncode,0)
