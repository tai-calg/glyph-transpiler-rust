"""A source-proved bank of affine-only independent components, no dummy FSM."""
import copy
import json
import hashlib
import struct
from pathlib import Path
import test_verified_native_held_affine as held
from test_verified_native_held_affine import make,auto
from glyph.verified_multi_plan_cli import compile_plan,build_kit,link_prepared
from glyph.verified_native_multi_verify import split_artifact,canonical_words
import subprocess

def rootless(width,empty=False,constructor=False):
    raw,cfg=make(width,empty=empty,constructor=constructor)
    raw=raw[raw.index('*D('):]
    raw=raw.replace('*Top(r:RA,k:RB,d:D,e:D)','*Top(d:D,e:D)').replace('*In(control:CI,drive:DI)','*In(drive:DI)')
    raw=raw.replace('fa(s.r,x.control),fb(s.k,x.control),','')
    for k in ('r','k'):cfg['components'].pop(k)
    for s in cfg['scenarios']:
        for k in ('r','k'):s['initial_state'].pop(k);s['assertions'].pop(k)
        s['initial_input'].pop('control')
        es=[]
        for e in s['events']:
            e['set'].pop('control',None)
            if e['set']:es.append(e)
        s['events']=es
    return raw,cfg

class RootlessAffineTests(held.HeldAffineTests):
    # Do not re-run inherited unrelated cases.
    test_independent_direct_and_auto_across_widths=None
    test_mixed_and_rejection=None
    def test_zero_root_across_widths(self):
        for w in (3,9,31,63):
            raw,cfg=rootless(w,empty=w==31)
            a=self.call(raw,cfg,f'rootless-{w}')
            b=self.call(raw,auto(cfg),f'auto-rootless-{w}')
            self.check_reference(raw,cfg,a)
            for k in ('plan','packet','result','report'):self.assertEqual((a/k).read_bytes(),(b/k).read_bytes())
            _,_,_,words,desc=split_artifact((a/'plan').read_bytes())
            self.assertEqual((words[0],words[2],words[3],words[5],len(desc)),(0,1,1,0,0))
            bad=list(words);bad[5]=1
            with self.assertRaises(ValueError):canonical_words(bad)
            expanded,_=rootless(w,empty=w==31,constructor=True)
            x=self.call(expanded,cfg,f'expand-rootless-{w}')
            self.check_reference(expanded,cfg,x)
            self.assertEqual((a/'result').read_bytes()[32:],(x/'result').read_bytes()[32:])
    def test_resident_and_generated_tick(self):
        from glyph.assembly_frontend import parse_compilation_model
        from glyph.verified_multi_control import prepare_multi,run_multi
        from glyph.verified_multi_native import MultiNativeSession
        from glyph.verified_multi_resident import MultiResidentSession,build
        lib=build(self.root/'resident-rootless.so')
        for w in (3,9,31,63):
            raw,cfg=rootless(w,empty=w==31)
            p=prepare_multi(parse_compilation_model(raw,'<rootless>'),'step',cfg['components'])
            ref=run_multi(p,cfg)
            with MultiNativeSession(p) as native:
                tick,_=native.run_scenarios(cfg['scenarios'])
            jump,_=MultiResidentSession(p,lib).run_scenarios(cfg['scenarios'])
            slow,_=MultiResidentSession(p,lib,jump=False).run_scenarios(cfg['scenarios'])
            for x,y,z,t in zip(ref['scenarios'],tick,jump,slow):
                for k in ('last_state','observations'):
                    self.assertEqual(x[k],y[k]);self.assertEqual(y[k],z[k]);self.assertEqual(z[k],t[k])

    def test_semantic_input_quotient(self):
        from glyph.assembly_frontend import parse_compilation_model
        from glyph.verified_multi_control import prepare_multi
        from glyph.verified_multi_resident import MultiResidentSession,build
        raw,cfg=rootless(13)
        base=copy.deepcopy(cfg['scenarios'][0])
        base['initial_input']={'drive':{'enable':False,'inject':False,'mix':False}}
        base['ticks']=1025000
        base['assertions']={'d':[],'e':[]}
        base['events']=[{'tick':1000*i,'set':{'drive':{'enable':False,'inject':bool(i&1),'mix':bool(i&2)}}} for i in range(1,1025)]
        changed=copy.deepcopy(base);changed['name']='changed'
        changed['events'][-1]['set']['drive']['enable']=True
        case=copy.deepcopy(cfg);case['scenarios']=[base,changed]
        p=prepare_multi(parse_compilation_model(raw,'<quotient>'),'step',case['components'])
        lib=build(self.root/'quotient-resident.so')
        tick=MultiResidentSession(p,lib,jump=False)
        fast=MultiResidentSession(p,lib)
        bounded=MultiResidentSession(p,lib,work_budget=5000000)
        q,_=tick.run_scenarios(case['scenarios'])
        z,_=fast.run_scenarios(case['scenarios'])
        old,_=bounded.run_scenarios(case['scenarios'])
        self.assertEqual(q,z);self.assertEqual(q,old)
        self.assertGreater(fast.last_stats['skipped_ticks'],2000000)
        self.assertEqual(bounded.last_stats['skipped_ticks'],0)
        a=self.call(raw,case,'quotient-source')
        self.check_reference(raw,case,a)
        report=json.loads((a/'report').read_text())
        self.assertGreater(report['diagnostics']['stats'][2],2000000)

    def test_cost_admitted_medium_spans(self):
        import random
        from glyph.assembly_frontend import parse_compilation_model
        from glyph.verified_multi_control import prepare_multi
        from glyph.verified_multi_resident import MultiResidentSession,build
        raw,cfg=rootless(63)
        base=copy.deepcopy(cfg['scenarios'][0]);base['assertions']={'d':[],'e':[]}
        base['ticks']=1025000
        base['initial_input']={'drive':{'enable':False,'inject':False,'mix':False}}
        gen=random.Random(219)
        base['events']=[]
        for i in range(1,1025):
            v=gen.randrange(8)
            base['events'].append({'tick':i*1000,'set':{'drive':{'enable':bool(v&1),'inject':bool(v&2),'mix':bool(v&4)}}})
        rare=copy.deepcopy(base);rare['name']='rare'
        for row in rare['events']:row['set']['drive']['enable']=False
        rare['events'][-1]['set']['drive']['enable']=True
        case=copy.deepcopy(cfg);case['scenarios']=[base,rare]
        p=prepare_multi(parse_compilation_model(raw,'<medium>'),'step',case['components'])
        library=build(self.root/'medium-resident.so')
        tick=MultiResidentSession(p,library,jump=False)
        fast=MultiResidentSession(p,library)
        limited=MultiResidentSession(p,library,work_budget=5000000)
        a,_=tick.run_scenarios([base]);b,_=fast.run_scenarios([base]);c,_=limited.run_scenarios([base])
        self.assertEqual(a,b);self.assertEqual(a,c)
        self.assertGreater(fast.last_stats['skipped_ticks'],base['ticks']-5000)
        # Sparse rare active symbol should not pay for its own power table.
        a,_=tick.run_scenarios([rare]);b,_=fast.run_scenarios([rare]);self.assertEqual(a,b)
        self.assertGreaterEqual(fast.last_stats['concrete_ticks'],1000)
        self.assertLess(fast.last_stats['concrete_ticks'],1200)
        a=self.call(raw,case,'medium-source');self.check_reference(raw,case,a)

    def test_exact_identity_without_missing_witness_search(self):
        from glyph.assembly_frontend import parse_compilation_model
        from glyph.verified_multi_control import prepare_multi
        from glyph.verified_multi_resident import MultiResidentSession,build
        raw,cfg=rootless(63)
        base=copy.deepcopy(cfg['scenarios'][0]);base['assertions']={'d':[],'e':[]}
        base['ticks']=100000
        base['initial_input']={'drive':{'enable':False,'inject':False,'mix':False}}
        base['events']=[{'tick':1000,'set':{'drive':{'enable':False,'inject':True,'mix':True}}}]
        changed=copy.deepcopy(base);changed['name']='changed';changed['events'][-1]['set']['drive']['enable']=True
        case=copy.deepcopy(cfg);case['scenarios']=[base,changed]
        p=prepare_multi(parse_compilation_model(raw,'<identity>'),'step',case['components'])
        library=build(self.root/'identity-resident.so')
        tick=MultiResidentSession(p,library,jump=False);fast=MultiResidentSession(p,library)
        a,_=tick.run_scenarios([base]);b,_=fast.run_scenarios([base])
        self.assertEqual(a,b);self.assertEqual(fast.last_stats['concrete_ticks'],0)
        self.assertEqual(fast.last_stats['skipped_ticks'],base['ticks'])
        self.assertEqual(fast.last_stats['charged_work'],2)
        a,_=tick.run_scenarios([changed]);b,_=fast.run_scenarios([changed]);self.assertEqual(a,b)
        self.assertGreater(fast.last_stats['concrete_ticks'],0)
        a=self.call(raw,case,'identity-source');self.check_reference(raw,case,a)

    def test_multiple_full_span_tables(self):
        from glyph.assembly_frontend import parse_compilation_model
        from glyph.verified_multi_control import prepare_multi
        from glyph.verified_multi_resident import MultiResidentSession,build
        raw,cfg=rootless(63)
        base=copy.deepcopy(cfg['scenarios'][0]);base['assertions']={'d':[],'e':[]}
        base['initial_input']={'drive':{'enable':True,'inject':False,'mix':False}}
        base['events']=[];t=0
        for i in range(1,2049):
            t+=(1000,1400,3000)[i%3]
            base['events'].append({'tick':t,'set':{'drive':{'enable':True,'inject':bool(i&1),'mix':False}}})
        base['ticks']=t+3000
        changed=copy.deepcopy(base);changed['name']='changed';changed['events'][-1]['set']['drive']['enable']=False
        case=copy.deepcopy(cfg);case['scenarios']=[base,changed]
        p=prepare_multi(parse_compilation_model(raw,'<full span tables>'),'step',case['components'])
        library=build(self.root/'full-span-resident.so')
        tick=MultiResidentSession(p,library,jump=False);fast=MultiResidentSession(p,library)
        a,_=tick.run_scenarios(case['scenarios']);b,_=fast.run_scenarios(case['scenarios'])
        self.assertEqual(a,b)
        self.assertGreater(fast.last_stats['skipped_ticks'],2*base['ticks']-10000)
        self.assertLess(fast.last_stats['concrete_ticks'],2000)
        a=self.call(raw,case,'full-span-source');self.check_reference(raw,case,a)

    def test_dense_compact_action_plane(self):
        import random
        from glyph.assembly_frontend import parse_compilation_model
        from glyph.verified_multi_control import prepare_multi
        from glyph.verified_multi_resident import MultiResidentSession,build
        library=build(self.root/'dense-plane.so')
        for width in (3,9,31,63):
            raw,cfg=rootless(width)
            base=copy.deepcopy(cfg['scenarios'][0]);base['assertions']={'d':[],'e':[]}
            base['ticks']=4096;base['initial_input']={'drive':{'enable':True,'inject':False,'mix':False}}
            rng=random.Random(223+width);base['events']=[]
            for i in range(1,4096):
                x=rng.randrange(8);base['events'].append({'tick':i,'set':{'drive':{'enable':bool(x&1),'inject':bool(x&2),'mix':bool(x&4)}}})
            case=copy.deepcopy(cfg);case['scenarios']=[base]
            p=prepare_multi(parse_compilation_model(raw,'<dense plane>'),'step',case['components'])
            tick=MultiResidentSession(p,library,jump=False);fast=MultiResidentSession(p,library)
            bounded=MultiResidentSession(p,library,work_budget=5000000)
            a,_=tick.run_scenarios([base]);b,_=fast.run_scenarios([base]);c,_=bounded.run_scenarios([base])
            self.assertEqual(a,b);self.assertEqual(a,c)
            self.assertGreater(fast.last_stats['skipped_ticks'],1000)
            self.assertEqual(bounded.last_stats['concrete_ticks'],base['ticks'])
            a=self.call(raw,case,f'dense-plane-{width}');self.check_reference(raw,case,a)

    def test_prepared_and_tamper(self):
        raw,cfg=rootless(13);a=self.call(raw,cfg,'rootless-prepared')
        artifact=(a/'plan').read_bytes()
        # A nonempty descriptor must be rejected for a zero-root plan.
        malformed=bytearray(artifact);struct.pack_into('<Q',malformed,112,1);malformed+=b'\0'*8
        with self.assertRaises(ValueError):split_artifact(bytes(malformed))
        kit=self.root/'kit.o';build_kit(kit)
        # The standalone artifact has the native source fingerprint.
        target=self.root/'prepared-runner';link_prepared(a/'plan',hashlib.sha256(artifact).hexdigest(),kit,hashlib.sha256(kit.read_bytes()).hexdigest(),target)
        out=self.root/'prepared-result'
        proc=subprocess.run([target,'--input',a/'packet','--output',out],capture_output=True,text=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.assertEqual(out.read_bytes(),(a/'result').read_bytes())
        # The full frontend produces its own valid source proof, same semantics.
        l,p,m=compile_plan(raw,'step',cfg['components'])
        self.assertEqual(split_artifact(p)[4],())
