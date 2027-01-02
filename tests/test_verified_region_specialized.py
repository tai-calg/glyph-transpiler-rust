"""Specialized AOT is source checked, exact, and explicitly opt in."""
import ctypes as C
import hashlib
import json
from pathlib import Path
import random
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from glyph.verified_region_native import encode_batch
from glyph.verified_region_resident import encode_resident_batch
from glyph.verified_region_packet import RegionInputEncoder
from glyph.verified_region_plan_cli import build_static_kit, compile_plan, link_prepared, link_specialized
from glyph.verified_region_specialized import render_specialized

SOURCE = """+Mode=Jump|Hold
*State(mode:Mode,a:u8,b:u8)
*Input(go:B)
>step(s:State,x:Input):State
  s.mode==Jump&x.go&s.a<255 >> State(Hold,s.a+1,s.b)
  s.mode==Jump&x.go >> State(Hold,s.a,s.b)
  s.mode==Hold&s.a<10 >> State(Hold,s.a+1,s.b)
  _ >> s
"""
QUERIES = [
    dict(name='five', mode=None, terms=[dict(field='a', op='>=', value=5)]),
    dict(name='not7', mode='Hold', terms=[dict(field='a', op='!=', value=7)]),
    dict(name='above20', mode=None, terms=[dict(field='a', op='>', value=20)]),
    dict(name='lt40', mode='Hold', terms=[dict(field='a', op='<', value=40)]),
    dict(name='le30', mode='Jump', terms=[dict(field='a', op='<=', value=30)]),
    dict(name='eq50', mode=None, terms=[dict(field='a', op='==', value=50)]),
    dict(name='pair', mode=None, terms=[dict(field='a', op='>=', value=4), dict(field='b', op='!=', value=3)]),
]
MULTI = """+Mode=Run|Done
*State(mode:Mode,a:u8,b:u8)
*Input(go:B)
>step(s:State,x:Input):State
  x.go&s.mode==Run&s.a<255&s.b<255 >> State(Run,s.a+1,s.b+1)
  x.go&s.mode==Run >> State(Done,s.a,s.b)
  _ >> s
"""
REL = """+Mode=Run|Done
*State(mode:Mode,a:u8,b:u8)
*Input(go:B)
>step(s:State,x:Input):State
  x.go&s.mode==Run&s.a<s.b >> State(Run,s.a+1,s.b)
  x.go&s.mode==Run >> State(Done,s.a,s.b)
  _ >> s
"""
CYCLE = """+Mode=Run|Done
*State(mode:Mode,a:u8,b:u8)
*Input(go:B)
>step(s:State,x:Input):State
  x.go&s.mode==Run >> State(Done,s.a,s.b)
  x.go&s.mode==Done >> State(Run,s.a,s.b)
  _ >> s
"""
OPPOSITE = """+Mode=Run|Done
*State(mode:Mode,a:u8,b:u8)
*Input(go:B)
>step(s:State,x:Input):State
  x.go&s.mode==Run&s.a<3 >> State(Run,s.a+1,s.b)
  x.go&s.mode==Run&s.a>=3 >> State(Run,s.a-1,s.b)
  _ >> s
"""
WIDE = """+Mode=Rise|Fall|Done
*State(mode:Mode,a:u64,b:u64)
*Input(go:B)
>step(s:State,x:Input):State
  s.mode==Rise&x.go&s.a<=18446744073709551612 >> State(Rise,s.a+3,s.b)
  s.mode==Rise&x.go >> State(Fall,s.a,s.b)
  s.mode==Fall&x.go&s.b>=18446744073709551320 >> State(Fall,s.a,s.b-5)
  s.mode==Fall&x.go >> State(Done,s.a,s.b)
  _ >> s
"""
WIDE_QUERIES = [
    dict(name=f'q{i}', mode=None, terms=[dict(field='a' if i % 2 else 'b', op=op, value=(1 << 64) - 200 + i * 11)])
    for i, op in enumerate(('==', '!=', '<', '<=', '>', '>='))
]
WIDE_QUERIES += [
    dict(name='complex', mode='Fall', terms=[
        dict(field='b', op='>=', value=(1 << 64) - 250),
        dict(field='b', op='!=', value=(1 << 64) - 205),
        dict(field='b', op='!=', value=(1 << 64) - 190),
    ]),
]


def sha(data):
    return hashlib.sha256(data).hexdigest()


@unittest.skipUnless(shutil.which('g++'), 'g++ required')
class SpecializedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.kit = cls.root / 'kit'
        k = build_static_kit(cls.kit)
        cls.kitpin = k['kit_sha256']
        cls.p, cls.data, _ = compile_plan(SOURCE, 'step', QUERIES)
        cls.plan = cls.root / 'plan'
        cls.plan.write_bytes(cls.data)
        cls.pin = sha(cls.data)
        cls.enc = RegionInputEncoder(cls.p)
        cls.exe = cls.root / 'specialized'
        cls.meta = link_specialized(SOURCE, 'step', QUERIES, cls.plan, cls.pin, cls.kit / 'kit.json', cls.kitpin, cls.exe)
        cls.generic = cls.root / 'generic'
        link_prepared(cls.plan, cls.pin, cls.kit / 'kit.json', cls.kitpin, cls.generic)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_packet(self, exe, packet, engine='auto'):
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            d = Path(tmp)
            inp, out = d / 'input', d / 'output'
            inp.write_bytes(packet)
            proc = subprocess.run([str(exe), '--input', str(inp), '--output', str(out), '--engine', engine],
                                  check=True, capture_output=True, text=True, timeout=30)
            return out.read_bytes(), json.loads(proc.stdout)

    def assert_accounting(self, report):
        rows = report['details']
        self.assertEqual(report['stats'], [sum(r[i] for r in rows) for i in range(7)])
        for r in rows:
            self.assertEqual(r[0], sum(r[1:5]))

    def test_single_batch_and_fallback_engines(self):
        self.assertTrue(self.meta['specialized'])
        self.assertGreater(self.meta['specialization']['fixedpoint_nonself_rows']['mixed'], 0)
        self.assertEqual(self.meta['specialization']['checked_abstract_cells'],
                         self.meta['specialization']['cells'] * self.meta['specialization']['mode_input_groups'])
        checked = subprocess.run([str(self.exe), '--verify-plan'], check=True, capture_output=True, text=True)
        identity=json.loads(checked.stdout)
        self.assertEqual(identity['plan_sha256'], self.pin)
        self.assertTrue(identity['verified_specialized_identity'])
        items = []
        for mode in ('Jump', 'Hold'):
            for a in (0, 4, 7, 8, 9, 10, 49, 254, 255):
                for horizon in (0, 1, 100):
                    events = [dict(tick=30, set={'go': False}), dict(tick=50, set={'go': True})] if horizon > 50 else []
                    items.append(self.enc.encode_patches(mode, {'a': a, 'b': 3}, {'go': True}, horizon, events))
        for packet in (items[0], items[14], encode_batch(self.p, items)):
            expected, _ = self.run_packet(self.generic, packet, 'tick')
            got, report = self.run_packet(self.exe, packet)
            self.assertEqual(got, expected)
            self.assertEqual(report['execution_engine'], 'specialized')
            self.assert_accounting(report)
            for engine in ('tick', 'region', 'cycle', 'drift'):
                got, report = self.run_packet(self.exe, packet, engine)
                self.assertEqual(got, expected)
                self.assertEqual(report['execution_engine'], 'generic')
                self.assert_accounting(report)

    def test_periodic_and_mixed_batch_generic(self):
        normal = self.enc.encode_patches('Jump', {'a': 8, 'b': 2}, {'go': True}, 100, [])
        periodic = self.enc.encode_periodic('Jump', {'a': 8, 'b': 2}, [(3, {'go': True}), (2, {'go': False})], 20)
        # The ordinary expanded form can also use the generic exact
        # periodic proof. Check both an initial pattern and a later regime
        # at the resident's first exponentially spaced re-probe.
        def expanded(prefix):
            t, events, value = 0, [], True
            for k in range(prefix):
                t += 11 + k
                value = not value
                events.append(dict(tick=t, set={'go': value}))
            for k in range(400):
                t += 3 if k % 2 == 0 else 2
                value = not value
                events.append(dict(tick=t, set={'go': value}))
            t += 3
            return self.enc.encode_patches('Jump', {'a': 8, 'b': 2}, {'go': True}, t, events)
        ordinary_periodic = expanded(0)
        later_periodic = expanded(128)
        for packet in (periodic, encode_resident_batch(self.p, [normal, periodic]), encode_resident_batch(self.p, [periodic, normal]),
                       ordinary_periodic, later_periodic, encode_resident_batch(self.p, [normal, ordinary_periodic])):
            expected, ref = self.run_packet(self.generic, packet)
            got, report = self.run_packet(self.exe, packet)
            self.assertEqual(got, expected)
            self.assertEqual(report['execution_engine'], 'generic')
            self.assertEqual(report['stats'], ref['stats'])
            self.assertEqual(report['details'], ref['details'])
        # Irregular duplicate input records must not create one jump per
        # event when the held map is stationary.
        t=0
        events=[]
        for k in range(200):
            t += 10+k
            events.append(dict(tick=t,set={'go': True}))
        repeated=self.enc.encode_patches('Hold',{'a':10,'b':0},{'go':True},t+100,events)
        expected,_=self.run_packet(self.generic,repeated,'tick')
        got,report=self.run_packet(self.exe,repeated)
        self.assertEqual(got,expected)
        self.assertEqual(report['execution_engine'],'specialized')
        self.assertEqual(report['stats'][1],1)

    def test_unsupported_verified_plan_fallback_and_identity(self):
        for tag, src in (('multi', MULTI), ('relation', REL), ('cycle', CYCLE), ('opposite', OPPOSITE)):
            with self.subTest(tag=tag):
                p, plan, _ = compile_plan(src, 'step')
                path, exe = self.root / f'{tag}.plan', self.root / f'{tag}.exe'
                path.write_bytes(plan)
                result = link_specialized(src, 'step', [], path, sha(plan), self.kit / 'kit.json', self.kitpin, exe)
                self.assertFalse(result['specialized'])
                self.assertIn('specialization_fallback', result)
                enc = RegionInputEncoder(p)
                pk = enc.encode_patches('Run', {'a': 0, 'b': 100}, {'go': True}, 1000, [])
                auto, _ = self.run_packet(exe, pk)
                tick, _ = self.run_packet(exe, pk, 'tick')
                self.assertEqual(auto, tick)
        modified = self.root / 'modified.plan'
        b = bytearray(self.data)
        b[-1] ^= 1
        modified.write_bytes(b)
        for plan, pin, source in ((modified, sha(b), SOURCE), (self.plan, self.pin, SOURCE + '\n')):
            output = self.root / 'must-not-link'
            with self.assertRaises(ValueError):
                link_specialized(source, 'step', QUERIES, plan, pin, self.kit / 'kit.json', self.kitpin, output)
            self.assertFalse(output.exists())

    def test_reusable_specialized_kit_preserves_exact_artifacts(self):
        kit = self.root / 'kit-v2'
        k = build_static_kit(kit, specialized=True)
        self.assertGreater(k['specialized_entry_build_ms'], 0)
        manifest = kit / 'kit.json'
        pin = k['kit_sha256']
        m = json.loads(manifest.read_text())
        self.assertEqual(m['format'], 'glyph.region-static-kit.v2')
        for key in ('runtime', 'entry'):
            self.assertEqual(m[key], json.loads((self.kit / 'kit.json').read_text())[key])
        cached, ordinary = self.root / 'cached-specialized', self.root / 'cached-ordinary'
        with patch('glyph.verified_region_plan_cli.subprocess.run', wraps=subprocess.run) as calls:
            result = link_specialized(SOURCE, 'step', QUERIES, self.plan, self.pin, manifest, pin, cached)
        self.assertTrue(result['specialized'])
        self.assertTrue(result['reused_specialized_entry'])
        self.assertFalse(self.meta['reused_specialized_entry'])
        self.assertFalse(any('-DGLYPH_SPECIALIZED_REGION' in call.args[0] for call in calls.call_args_list))
        self.assertEqual(cached.read_bytes(), self.exe.read_bytes())
        link_prepared(self.plan, self.pin, manifest, pin, ordinary)
        self.assertEqual(ordinary.read_bytes(), self.generic.read_bytes())
        pk = self.enc.encode_patches('Jump', {'a': 0, 'b': 3}, {'go': True}, 12345, [])
        got, report = self.run_packet(cached, pk)
        self.assertEqual(got, self.run_packet(ordinary, pk, 'tick')[0])
        self.assertEqual(report['execution_engine'], 'specialized')
        # Verify the ordinary fallback with a v2 kit and an unsupported recurrence.
        p, data, _ = compile_plan(CYCLE, 'step')
        path, exe = self.root / 'v2-cycle.plan', self.root / 'v2-cycle.exe'
        path.write_bytes(data)
        self.assertFalse(link_specialized(CYCLE, 'step', [], path, sha(data), manifest, pin, exe)['specialized'])
        pk = RegionInputEncoder(p).encode_patches('Run', {'a': 0, 'b': 1}, {'go': True}, 10000, [])
        self.assertEqual(self.run_packet(exe, pk)[0], self.run_packet(exe, pk, 'tick')[0])
        # New reusable object is independently pinned and path confined.
        obj = kit / m['specialized_entry']['path']
        original = obj.read_bytes()
        tampered = bytearray(original); tampered[-1] ^= 1; obj.write_bytes(tampered)
        try:
            with self.assertRaises(ValueError):
                link_specialized(SOURCE, 'step', QUERIES, self.plan, self.pin, manifest, pin, self.root / 'bad-cached')
        finally:
            obj.write_bytes(original)
        self.assertFalse((self.root / 'bad-cached').exists())
        for bad in ({**m, 'format': 'glyph.region-static-kit.v1'}, {**m, 'specialized_entry': {'path': '../outside.o', 'sha256': sha(original)}}, {**m, 'specialized_entry': {'path': 'missing.o', 'sha256': sha(original)}}):
            data = json.dumps(bad).encode(); manifest.write_bytes(data)
            with self.assertRaises((ValueError, OSError)):
                link_prepared(self.plan, self.pin, manifest, sha(data), self.root / 'bad-ordinary')
            self.assertFalse((self.root / 'bad-ordinary').exists())

    def test_native_fingerprint_and_deterministic_generation(self):
        src = hashlib.sha256(SOURCE.encode()).digest()
        words = self.data[112:]
        qs = json.dumps(QUERIES, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()
        fn = b'step'
        fp = hashlib.sha256(b'glyph.native-standalone-region.v1' + src + struct.pack('<Q', len(fn)) + fn +
                            struct.pack('<Q', len(qs)) + qs + struct.pack('<Q', len(words) // 8) + words).digest()
        native = self.data[:8] + fp + self.data[40:]
        with patch('glyph.verified_region_plan_cli.compile_plan', wraps=compile_plan) as invoke:
            code, proof = render_specialized(SOURCE, 'step', QUERIES, native)
            self.assertEqual(invoke.call_count, 1)
        self.assertEqual(proof['plan_sha256'], sha(native))
        self.assertEqual((code, proof), render_specialized(SOURCE, 'step', QUERIES, native))
        self.assertNotIn(SOURCE, code)
        self.assertNotIn(str(self.root), code)
        # Compile-cost caps never invalidate the original verified plan.
        with patch('glyph.verified_region_specialized._MAX_LEAF_INSTANTIATIONS', 1):
            from glyph.verified_region_specialized import UnsupportedSpecialization
            with self.assertRaises(UnsupportedSpecialization):
                render_specialized(SOURCE, 'step', QUERIES, native)
        # An attacker can recompute the format fingerprint, not the independent words.
        changed = bytearray(words); changed[-1] ^= 1
        forged_fp = hashlib.sha256(b'glyph.native-standalone-region.v1' + src + struct.pack('<Q', len(fn)) + fn +
                            struct.pack('<Q', len(qs)) + qs + struct.pack('<Q', len(changed) // 8) + changed).digest()
        with self.assertRaisesRegex(ValueError, 'independent source proof words differ'):
            render_specialized(SOURCE, 'step', QUERIES, self.data[:8] + forged_fp + self.data[40:112] + changed)
        invalid = bytearray(native)
        invalid[8] ^= 1
        with self.assertRaises(ValueError):
            render_specialized(SOURCE, 'step', QUERIES, bytes(invalid))

    def test_wide_nonunit_random_and_malformed(self):
        p, data, _ = compile_plan(WIDE, 'step', WIDE_QUERIES)
        path, exe = self.root / 'wide.plan', self.root / 'wide.exe'
        path.write_bytes(data)
        result = link_specialized(WIDE, 'step', WIDE_QUERIES, path, sha(data), self.kit / 'kit.json', self.kitpin, exe)
        self.assertTrue(result['specialized'])
        enc = RegionInputEncoder(p)
        rng = random.Random(20270102)
        items = []
        for i in range(200):
            horizon = rng.randrange(1, 1000)
            events = [dict(tick=t, set={'go': bool(rng.randrange(2))})
                      for t in sorted(rng.sample(range(horizon), min(horizon, rng.randrange(0, 12))))]
            counters = {k: (1 << 64) - rng.randrange(1, 301) for k in ('a', 'b')}
            items.append(enc.encode_patches(rng.choice(('Rise', 'Fall', 'Done')), counters, {'go': True}, horizon, events))
        packet = encode_batch(p, items)
        got, report = self.run_packet(exe, packet)
        expected, _ = self.run_packet(exe, packet, 'tick')
        self.assertEqual(got, expected)
        self.assertEqual(report['execution_engine'], 'specialized')
        self.assert_accounting(report)
        corrupted = bytearray(packet)
        corrupted[8] ^= 1
        for bad in (packet[:-1], packet + b'\0', bytes(corrupted)):
            with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                d = Path(tmp)
                inp, out = d / 'bad', d / 'out'
                inp.write_bytes(bad)
                proc = subprocess.run([str(exe), '--input', str(inp), '--output', str(out)], capture_output=True, timeout=30)
                self.assertNotEqual(proc.returncode, 0)
                self.assertFalse(out.exists())

    def test_direct_abi_budget_and_no_partial_output(self):
        code, _ = render_specialized(SOURCE, 'step', QUERIES, self.data)
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            p = Path(tmp)
            src, shared = p / 'code.cpp', p / 'code.so'
            src.write_text(code)
            subprocess.run(['g++', '-std=c++20', '-O3', '-shared', '-fPIC', str(src), '-o', str(shared)],
                           check=True, capture_output=True, timeout=180)
            lib = C.CDLL(str(shared))
            U, SZ, PTR = C.c_uint64, C.c_size_t, C.c_void_p
            run = lib.glyph_region_specialized_run_detailed
            run.argtypes = [PTR, PTR, SZ, C.c_uint, U, PTR, SZ, C.POINTER(SZ), C.POINTER(U), C.POINTER(U), SZ, PTR, SZ]
            packet = self.enc.encode_patches('Jump', {'a': 0, 'b': 2}, {'go': True}, 100, [])
            expected, _ = self.run_packet(self.exe, packet, 'tick')
            for cap, mode, detail_words, good, payload in ((1, 4, 7, False, packet), (100, 0, 7, False, packet),
                                                           (100, 4, 14, False, packet), (100, 4, 7, True, packet)):
                out = C.create_string_buffer(b'X' * len(expected), len(expected))
                used, stats, detail = SZ(1234), (U * 7)(*([99] * 7)), (U * detail_words)(*([99] * detail_words))
                err = C.create_string_buffer(256)
                rc = run(None, payload, len(payload), mode, cap, out, len(out), C.byref(used), stats, detail, detail_words, err, len(err))
                if good:
                    self.assertEqual(rc, 0, err.value)
                    self.assertEqual(used.value, len(expected))
                    self.assertEqual(out.raw, expected)
                    self.assertEqual(list(stats), list(detail))
                else:
                    self.assertNotEqual(rc, 0)
                    self.assertEqual(used.value, 0)
                    self.assertEqual(list(stats), [0] * 7)
                    self.assertEqual(list(detail), [0] * detail_words)
                    self.assertEqual(out.raw, b'X' * len(expected))
