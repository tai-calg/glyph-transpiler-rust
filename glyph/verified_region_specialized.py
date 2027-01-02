"""Source-verified, opt-in AOT specialization of pure unsigned region plans.

The generator only emits checked numeric plan data and fixed C++ templates.
It does not prove a host compiler's machine code. Unsupported domains retain
the existing resident engine; source/proof identity failures are errors.
"""
from __future__ import annotations

import bisect
import collections
import hashlib
import itertools
import math
import struct
from pathlib import Path

from .verified_aot_wire import REGION_HEADER, REGION_MAGIC, REGION_MAX_WORDS

_NONE = (1 << 64) - 1
_MAX_GENERATED = 2 * 1024 * 1024
_MAX_POST_CELLS = 200_000
_MAX_LEAF_INSTANTIATIONS = 512
_OPERATORS = ('==', '!=', '<', '<=', '>', '>=')


class UnsupportedSpecialization(ValueError):
    """A verified plan is outside the specialized executor's domain."""


def _lit(value):
    return f'{value}ULL'


class _Plan:
    """Read a checked source plan; derive and audit the specialization."""

    def __init__(self, plan):
        magic, self.fp, self.source, _, n = REGION_HEADER.unpack_from(plan)
        if magic != REGION_MAGIC or not 5 <= n <= REGION_MAX_WORDS or len(plan) != REGION_HEADER.size + 8 * n:
            raise ValueError('specialization plan format')
        w = iter(struct.unpack_from(f'<{n}Q', plan, REGION_HEADER.size))
        self.plan_sha256 = hashlib.sha256(plan).hexdigest()
        self.dim = dim = next(w)
        if not 1 <= dim <= 4:
            raise UnsupportedSpecialization('requires 1–4 counters without relation cuts')
        self.nm, self.ni, self.nq, self.nc = (next(w) for _ in range(4))
        self.maxima = tuple(next(w) for _ in range(dim))
        self.up = tuple(tuple(next(w) for _ in range(next(w))) for _ in range(dim))
        rows = self.nm * self.ni * self.nc
        self.table = tuple((next(w), tuple((next(w), next(w)) for _ in range(dim))) for _ in range(rows))
        qs = []
        for _ in range(self.nq):
            mode, k = next(w), next(w)
            qs.append((mode, tuple((next(w), next(w), next(w)) for _ in range(k))))
        self.queries = tuple(qs)
        if next(w, None) is not None:
            raise ValueError('specialization plan trailing words')
        self.cells = tuple(itertools.product(*(range(len(u)) for u in self.up)))
        if len(self.cells) != self.nc or rows > 16384:
            raise ValueError('specialization cell coverage')
        self.indices = {c: j for j, c in enumerate(self.cells)}
        self.held_input_admission = self._held_inputs()
        self.descriptors = self._descriptors()
        self.fixed_counts = collections.Counter()
        self.post_cells = 0
        self.fixed = self._fixed_points()

    def row(self, iv, mode, cell):
        return (iv * self.nm + mode) * self.nc + self.indices[cell]

    def get(self, iv, mode, cell):
        return self.table[self.row(iv, mode, cell)]

    def _held_inputs(self):
        """Admission is a cost proof, not a model-specific guess.

        The specialized executor does not have the resident held-input
        cycle/drift search. Require each fixed input to have either a
        constant state map, or acyclic non-self mode transitions with
        one-directional self updates within each mode. Otherwise the
        resident generic engine can be asymptotically better.
        """
        counts = collections.Counter()
        for iv in range(self.ni):
            edges = [set() for _ in range(self.nm)]
            directions = [[set() for _ in range(self.dim)] for _ in range(self.nm)]
            monotone = True
            constant, constant_state = True, None
            for m in range(self.nm):
                for c in self.cells:
                    target, actions = self.get(iv, m, c)
                    if target != m:
                        edges[m].add(target)
                    fixed_values = []
                    for j, (op, v) in enumerate(actions):
                        lo = self.up[j][c[j] - 1] + 1 if c[j] else 0
                        hi = self.up[j][c[j]]
                        if op == 1:
                            fixed_values.append(v)
                        elif lo == hi:
                            fixed_values.append(lo + (v if op == 2 else -v if op == 3 else 0))
                        else:
                            constant = False
                        if target != m or op == 0 or (op in (2, 3) and not v) or (op == 1 and lo == hi == v):
                            continue
                        if op == 2 or (op == 1 and v >= hi):
                            directions[m][j].add(1)
                        elif op == 3 or (op == 1 and v <= lo):
                            directions[m][j].add(-1)
                        else:
                            monotone = False
                    if constant:
                        state = (target, tuple(fixed_values))
                        if constant_state is None:
                            constant_state = state
                        elif state != constant_state:
                            constant = False
            monotone &= all(len(d) <= 1 for mode in directions for d in mode)
            color = {}
            def visit(m):
                if color.get(m) == 1:
                    return False
                if color.get(m) == 2:
                    return True
                color[m] = 1
                if not all(visit(x) for x in edges[m]):
                    return False
                color[m] = 2
                return True
            if monotone and all(visit(m) for m in range(self.nm)):
                counts['acyclic_monotone'] += 1
            elif constant:
                counts['constant_map'] += 1
            else:
                raise UnsupportedSpecialization('held-input recurrence requires resident cycle/drift search')
        return dict(total=self.ni, acyclic_monotone=counts['acyclic_monotone'], constant_map=counts['constant_map'])

    def _descriptors(self):
        """Coalesce only identical actions on one coordinate.

        Two linear passes propagate bounds along adjacent Cartesian cells,
        avoiding a quadratic run scan on large valid plans.
        """
        dim = self.dim
        steps = tuple(math.prod(len(u) for u in self.up[j + 1:]) for j in range(dim))
        axes = [dim] * len(self.table)
        bounds = [0] * len(self.table)
        for i, (target, updates) in enumerate(self.table):
            if target != (i // self.nc) % self.nm:
                continue
            active = [j for j, (op, v) in enumerate(updates) if op in (2, 3) and v]
            if len(active) > 1:
                raise UnsupportedSpecialization('multiple moving axes in a self transition')
            if active:
                axes[i] = active[0]
        for direction, indices in ((2, range(len(self.table) - 1, -1, -1)), (3, range(len(self.table)))):
            for i in indices:
                j = axes[i]
                if j == dim or self.table[i][1][j][0] != direction:
                    continue
                c = self.cells[i % self.nc][j]
                if direction == 2:
                    bounds[i] = self.up[j][c]
                    other = i + steps[j]
                    inside = c + 1 < len(self.up[j])
                else:
                    bounds[i] = self.up[j][c - 1] + 1 if c else 0
                    other = i - steps[j]
                    inside = c != 0
                if inside and self.table[i] == self.table[other]:
                    if axes[other] != j:
                        raise ValueError('specialization action-run identity')
                    bounds[i] = bounds[other]
        return tuple(action + (axes[i], bounds[i]) for i, action in enumerate(self.table))

    def _fixed_class(self, iv, mode, cell):
        """Classify every possible post-state, not only a representative.

        1 = all are fixed; 2 = no fixed state; 0 = mixed or proof-cost
        cap: retain the exact runtime check. No speculation on a partial
        intersection search.
        """
        target, updates = self.get(iv, mode, cell)
        lo, hi, axes = [], [], []
        for j, (op, value) in enumerate(updates):
            a = self.up[j][cell[j] - 1] + 1 if cell[j] else 0
            b = self.up[j][cell[j]]
            if op == 1:
                a = b = value
            elif op == 2:
                a, b = a + value, b + value
            elif op == 3:
                a, b = a - value, b - value
            if not 0 <= a <= b <= self.maxima[j]:
                raise ValueError('unchecked post-state image')
            lo.append(a)
            hi.append(b)
            axes.append(range(bisect.bisect_left(self.up[j], a), bisect.bisect_left(self.up[j], b) + 1))
        cost = math.prod(map(len, axes))
        if cost > 4096 or self.post_cells + cost > _MAX_POST_CELLS:
            return 0
        self.post_cells += cost
        classes = set()
        for cc in itertools.product(*axes):
            dst, actions = self.get(iv, target, cc)
            if dst != target:
                classes.add(2)
                continue
            each = []
            for j, (op, value) in enumerate(actions):
                a = max(lo[j], self.up[j][cc[j] - 1] + 1 if cc[j] else 0)
                b = min(hi[j], self.up[j][cc[j]])
                if a > b:
                    raise ValueError('empty successor intersection')
                if op == 0 or (op in (2, 3) and value == 0):
                    each.append(1)
                elif op in (2, 3) or not a <= value <= b:
                    each.append(2)
                elif a == b == value:
                    each.append(1)
                else:
                    each.append(0)
            classes.add(2 if 2 in each else 1 if all(x == 1 for x in each) else 0)
        return next(iter(classes)) if len(classes) == 1 else 0

    def _fixed_points(self):
        result = []
        for iv in range(self.ni):
            for mode in range(self.nm):
                for cell in self.cells:
                    if self.get(iv, mode, cell)[0] == mode:
                        result.append(0)
                    else:
                        f = self._fixed_class(iv, mode, cell)
                        self.fixed_counts[f] += 1
                        result.append(f)
        return tuple(result)

    def leaf(self, iv, mode, cell, fixed):
        i = self.row(iv, mode, cell)
        d = self.descriptors[i]
        return d + (self.fixed[i],) if fixed else d

    def tree(self, iv, mode, fixed, prefix=()):
        j = len(prefix)
        if j == self.dim:
            return ('leaf', self.leaf(iv, mode, prefix, fixed))
        groups = []
        for c in range(len(self.up[j])):
            q = self.tree(iv, mode, fixed, prefix + (c,))
            if groups and groups[-1][1] == q:
                groups[-1] = (c, q)
            else:
                groups.append((c, q))
        if len(groups) == 1:
            return groups[0][1]
        return ('branch', j, tuple(groups))

    @staticmethod
    def evaluate(tree, cell):
        if tree[0] == 'leaf':
            return tree[1]
        _, j, groups = tree
        for hi, subtree in groups:
            if cell[j] <= hi:
                return _Plan.evaluate(subtree, cell)
        raise ValueError('uncovered specialized cell')

    def groups(self, fixed=False):
        groups = {}
        for iv in range(self.ni):
            for mode in range(self.nm):
                tree = self.tree(iv, mode, fixed)
                for c in self.cells:
                    if self.evaluate(tree, c) != self.leaf(iv, mode, c, fixed):
                        raise ValueError('specialized decision tree does not cover source cell')
                key = (mode, tree) if fixed else tree
                groups.setdefault(key, []).append(iv * self.nm + mode)
        return groups

    def emit_tree(self, tree, mode=None):
        if tree[0] == 'leaf':
            target, updates, axis, bound, *fixed = tree[1]
            action = 'D{' + str(target) + ',{{' + ','.join(f'Update{{{op},{_lit(v)}}}' for op, v in updates) + '}},' + str(axis) + ',' + _lit(bound) + '}'
            if mode is None:
                return f'return {action};'
            return f'return leaf<{mode},{action},{fixed[0]}>(iv,m,x,t,end,add);'
        _, j, groups = tree
        output = []
        for k, (hi, q) in enumerate(groups):
            cond = f'if(x[{j}]<={_lit(self.up[j][hi])})' if k < len(groups) - 1 else ''
            output.append(cond + '{' + self.emit_tree(q, mode) + '}')
        return ''.join(output)

    def render(self):
        # Bound host-compiler specialization cost independently of wire-plan
        # size. Large/irregular verified plans keep the common resident kit.
        unique_leaves = {(mode, self.descriptors[i], self.fixed[i])
                         for i in range(len(self.table))
                         for mode in ((i // self.nc) % self.nm,)}
        if len(unique_leaves) > _MAX_LEAF_INSTANTIATIONS:
            raise UnsupportedSpecialization('too many distinct specialized action leaves')
        select_groups = self.groups()
        fixed_groups = self.groups(fixed=True)
        select = 'D select(unsigned iv,unsigned m,const V& x){switch(iv*NM+m){' + ''.join(
            ''.join(f'case {v}:' for v in keys) + self.emit_tree(t) for t, keys in select_groups.items()
        ) + 'default:throw 2;}}'
        dispatch = 'template<class Add>void dispatch(unsigned iv,unsigned&m,V&x,U&t,U end,Add&add){switch(iv*NM+m){' + ''.join(
            ''.join(f'case {v}:' for v in keys) + self.emit_tree(t, m) for (m, t), keys in fixed_groups.items()
        ) + 'default:throw 2;}}'
        def modeexpr(m, name='m'):
            return 'true' if m == _NONE else f'{name}=={m}'
        match = 'bool match(size_t q,unsigned m,const V& x){switch(q){' + ''.join(
            f'case {j}:return ' + modeexpr(m) + ''.join(f'&&x[{k}]{_OPERATORS[op]}{_lit(v)}' for k, op, v in ts) + ';'
            for j, (m, ts) in enumerate(self.queries)
        ) + 'default:return false;}}'
        query = ['std::pair<U,U> interval(size_t q,unsigned m,const V& x,unsigned j,Update u,U n){U c=0,f=NONE;switch(q){']
        observations = []
        for k, (m, ts) in enumerate(self.queries):
            query.append(f'case {k}:{{static constexpr std::array<Term,{len(ts)}> ts={{{{' +
                         ','.join(f'Term{{{j},{o},{_lit(v)}}}' for j, o, v in ts) + '}};')
            query.append(f'if(count_interval(x.data(),N,j,u.op==3,u.v,n,m,{_lit(m)},ts.data(),ts.size(),&c,&f))throw 2;break;}}')
            observations.append('{if(' + modeexpr(m, 'a.mode') + '){')
            if len(ts) == 1 and ts[0][1] == 5:
                j, _, v = ts[0]
                v = _lit(v)
                observations.append(f'''if(analytic&&a.axis=={j}){{auto u=a.u[{j}];U off=1,cnt=0;
                   if(u.op==2){{
                    if(y[{j}]>={v}){{if(x[{j}]<{v}){{U diff={v}-x[{j}];off=u.v==1?diff:(diff-1)/u.v+1;}}if(off<=n)cnt=n-off+1;}}
                   }}else{{if(x[{j}]>={v}){{U diff=x[{j}]-{v};cnt=std::min(n,u.v==1?diff:diff/u.v);}}}}
                   if(cnt)add(NM+{k},cnt,t+off);
                  }}else if(y[{j}]>={v})add(NM+{k},n,t+1);''')
            else:
                observations.append(f'''if(analytic){{auto[c,f]=interval({k},a.mode,x,a.axis,a.u[a.axis],n);if(c)add(NM+{k},c,t+f);}}
                   else if(match({k},a.mode,y))add(NM+{k},n,t+1);''')
            observations.append('}}')
        query.append('default:throw 2;}return {c,f};}')
        constants = f'''
constexpr size_t N={self.dim},NM={self.nm},NI={self.ni},NQ={self.nq},OBS=NM+NQ;
using V=std::array<U,N>;
constexpr V MAX={{{','.join(map(_lit,self.maxima))}}};
constexpr std::array<uint8_t,32> FP={{{','.join(map(str,self.fp))}}};
constexpr char PLAN_SHA[]="{self.plan_sha256}";
'''
        r = Path(__file__).with_name('resources')
        template = (r / 'glyph_region_specialized_template.hpp').read_text()
        replacements = {
            '@ARITHMETIC@': (r / 'glyph_region_specialized_arithmetic.hpp').read_text(),
            '@CONSTANTS@': constants, '@SELECT@': select, '@MATCH@': match,
            '@INTERVAL@': ''.join(query), '@OBSERVE@': ''.join(observations), '@DISPATCH@': dispatch,
        }
        for marker, value in replacements.items():
            if template.count(marker) != 1:
                raise RuntimeError('specialization template marker')
            template = template.replace(marker, value)
        if len(template.encode()) > _MAX_GENERATED:
            raise UnsupportedSpecialization('generated C++ exceeds specialization size budget')
        return template, dict(
            dimensions=self.dim, mode_input_groups=self.nm * self.ni,
            cells=self.nc, checked_abstract_cells=len(self.table),
            unique_decision_trees=len(select_groups), unique_mode_trees=len(fixed_groups),
            unique_action_leaves=len(unique_leaves),
            held_input_admission=self.held_input_admission,
            fixedpoint_nonself_rows=dict(mixed=self.fixed_counts[0], always_fixed=self.fixed_counts[1], never_fixed=self.fixed_counts[2]),
            checked_successor_cells=self.post_cells, generated_bytes=len(template.encode()),
        )


def render_specialized(raw, function, queries, plan):
    """Verify the exact source plan and generate a specialized C++ object.

    Both full-compiler and independently verified native fingerprints are
    accepted, but no identity or word mismatch is treated as a fallback.
    """
    from .verified_region_plan_cli import compile_plan
    _, reference, _ = compile_plan(raw, function, queries)
    if plan != reference:
        # The full source proof above is already the independent reference.
        # Native-plan identity and exact words still must both match; rerunning
        # an identical proof cannot add evidence. Never accept a supplied reference.
        from .verified_native_region_cli import _native_identity, _check_native_words
        _, _, words = _native_identity(raw, function, queries, plan)
        _check_native_words(words, reference)
    code, proof = _Plan(plan).render()
    proof.update(
        format='glyph.region-specialization-proof.v1',
        source_sha256=hashlib.sha256(raw.encode()).hexdigest(),
        plan_sha256=hashlib.sha256(plan).hexdigest(),
        generated_sha256=hashlib.sha256(code.encode()).hexdigest(),
        exact_source_plan=True,
        scope='checked region actions, observation ranges, coalesced cells and fixedpoint postimages; not machine-code proof',
    )
    return code, proof
