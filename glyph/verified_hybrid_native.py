"""Route nested scenarios to certified child observers; recombine exact observations."""
import time,json,copy,tempfile,shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from .verified_region import MAX_TICKS,MAX_EVENTS
from .verified_region_native import render
from .verified_finite_native import render as render_finite
from .verified_affine_native import render as render_affine
from .verified_compile_cache import compile_native

def build_hybrid(plan,root,cache_dir=None,*,jobs=1):
    """Compile immutable child binaries once in a caller-owned private root."""
    if type(jobs) is not int or not 1<=jobs<=4:raise ValueError('hybrid build jobs: 1..4')
    def build(item):
        i,c=item;work=root/f'build-{i}';work.mkdir();src=work/'sim.cpp';exe=work/'sim'
        src.write_text({'region':render,'finite':render_finite,'affine':render_affine}[c.backend](c.plan))
        t=time.perf_counter();binary,hit=compile_native(src,exe,cache_dir)
        # Copy cache hits into a private session directory. A later cache
        # eviction/rebuild must not change the executable used by this snapshot.
        if binary!=exe:shutil.copy2(binary,exe)
        return exe,(time.perf_counter()-t)*1000,hit
    t=time.perf_counter()
    if jobs==1:compiled=tuple(map(build,enumerate(plan.components)))
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:compiled=tuple(pool.map(build,enumerate(plan.components)))
    return compiled,(time.perf_counter()-t)*1000

def run_hybrid(plan,config,root,cache_dir=None,*,engine='auto',jobs=1,executor='native',_built=None):
    # Local import avoids cyclic CLI/backend initialization.
    from .verified_sim_cli import fields,batch,finite_batch,affine_batch
    fields(config,['format','components','scenarios'])
    if config['format']!='glyph.verified-hybrid.scenarios.v1' or type(config['scenarios']) is not list or not 1<=len(config['scenarios'])<=256:
        raise ValueError('hybrid scenario format/budget')
    if engine not in ('auto','tick'):raise ValueError('hybrid supports auto/tick')
    if executor not in ('native','reference'):raise ValueError('hybrid executor')
    if executor=='reference' and (engine!='auto' or jobs!=1):raise ValueError('hybrid reference uses auto exact observers without builds')
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canonical(config['components'])!=canonical({c.field:{'backend':c.backend,'queries':c.queries} for c in plan.components}):
        raise ValueError('hybrid observation contract changed; prepare a new plan')
    names=[c.field for c in plan.components];routes={}
    for c in plan.components:routes.setdefault(c.input_field,[]).append(c.field)
    data={c.field:[] for c in plan.components}
    seen=set();total=0
    for s in config['scenarios']:
        fields(s,['name','ticks','initial_state','initial_input','events','assertions'])
        name=s['name'];ticks=s['ticks']
        if type(name) is not str or not name or name in seen or type(ticks) is not int or not 0<=ticks<=MAX_TICKS:raise ValueError('hybrid scenario identity/horizon')
        seen.add(name)
        fields(s['initial_state'],names);fields(s['initial_input'],plan.input_fields);fields(s['assertions'],names)
        if any(type(v) is not dict for v in s['initial_input'].values()):raise ValueError('hybrid nested input')
        if type(s['events']) is not list or len(s['events'])>MAX_EVENTS:raise ValueError('hybrid event budget')
        total+=len(s['events'])
        if total>200000:raise ValueError('hybrid batch event budget')
        last=-1;ev={c.field:[] for c in plan.components}
        for e in s['events']:
            fields(e,['tick','set']);tick=e['tick'];patch=e['set']
            if type(tick) is not int or not last<tick<ticks or type(patch) is not dict or not patch or not set(patch)<=routes.keys():
                raise ValueError('hybrid events strictly increasing and within horizon')
            last=tick
            for field,change in patch.items():
                if type(change) is not dict or not change or not set(change)<=s['initial_input'][field].keys():
                    raise ValueError('hybrid nested input patch')
                for owner in routes[field]:ev[owner].append({'tick':tick,'set':change})
        for c in plan.components:
            data[c.field].append({'name':name,'ticks':ticks,'initial_state':s['initial_state'][c.field],
                                  'initial_input':s['initial_input'][c.input_field],'events':ev[c.field],
                                  'assertions':s['assertions'][c.field]})
    result={'format':'glyph.verified-hybrid.results.v1','function':plan.function,
            'source_sha256':plan.components[0].plan.sha,'all_pass':True,'components':{},
            'native_execution_ms':0.,'reference_execution_ms':0.,'executor':executor,'build_ms':0.,'native_process_count':0,'scenarios':[
                {'name':s['name'],'ticks':s['ticks'],'last_state':{},'observations':{},'assertions':{}} for s in config['scenarios']]}
    if executor=='reference':
        compiled=tuple((None,0.,False) for _ in plan.components)
    elif _built is None:
        compiled,wall=build_hybrid(plan,root,cache_dir,jobs=jobs);result['build_ms']=wall
    else:
        compiled=_built
    result['reused_prepared_session']=_built is not None
    for i,c in enumerate(plan.components):
        work=root/f'component-{i}';work.mkdir()
        exe,build,hit=compiled[i]
        if _built is not None:build=0.;hit=executor=='native'
        child_config={'format':f'glyph.verified-{c.backend}.scenarios.v1','queries':list(c.queries),'scenarios':data[c.field]}
        child={'region':batch,'finite':finite_batch,'affine':affine_batch}[c.backend](c.plan,child_config,exe,work,engine,reference=executor=='reference')
        info={'backend':c.backend,'function':c.function,'input_field':c.input_field,'build_ms':build,
              'native_execution_ms':child['native_execution_ms'],'reference_execution_ms':child['reference_execution_ms'],'native_cache_hit':hit}
        result['components'][c.field]=info
        result['native_execution_ms']+=child['native_execution_ms'];result['reference_execution_ms']+=child['reference_execution_ms']
        result['native_process_count']+=child.get('native_process_count',1);result['all_pass']&=child['all_pass']
        if len(child['scenarios'])!=len(result['scenarios']):raise ValueError('hybrid result cardinality')
        for out,row in zip(result['scenarios'],child['scenarios']):
            if out['name']!=row['name'] or out['ticks']!=row['ticks']:raise ValueError('hybrid result identity')
            out['last_state'][c.field]=row['last_state'];out['assertions'][c.field]=row['assertions']
            out['observations'][c.field]={k:v for k,v in row.items() if k in ('counts','first_tick','queries')}
    return result


class HybridSession:
    """Repeated queries against an immutable source and observation contract.

    New source/queries require construction of a new session. Scenario values
    and events remain dynamic and are validated on every run. Lifetime owns the
    private compiled snapshot. No daemon, network listener or global cache.
    """
    def __init__(self,source,function,components,cache_dir=None,*,jobs=1,executor='native'):
        from .compilation import CompilationPipeline
        from .verified_hybrid import prepare_hybrid
        if executor not in ('native','reference') or executor=='reference' and jobs!=1:raise ValueError('hybrid executor/build jobs')
        self._executor=executor
        self._temp=tempfile.TemporaryDirectory(prefix='glyph-hybrid-session-')
        self._root=Path(self._temp.name)
        try:
            t=time.perf_counter();self._specs=copy.deepcopy(components)
            model=CompilationPipeline().compile_text(source).model
            self._plan=prepare_hybrid(model,function,self._specs);self.prepare_ms=(time.perf_counter()-t)*1000
            if executor=='native':self._built,self.build_ms=build_hybrid(self._plan,self._root,cache_dir,jobs=jobs)
            else:self._built=();self.build_ms=0.
        except BaseException:
            self.close();raise
    @property
    def source_sha256(self):return self._plan.components[0].plan.sha
    def certificate(self):return copy.deepcopy(self._plan.certificate())
    def run(self,scenarios,*,engine='auto'):
        if self._temp is None:raise ValueError('hybrid session is closed')
        config={'format':'glyph.verified-hybrid.scenarios.v1','components':self._specs,'scenarios':scenarios}
        with tempfile.TemporaryDirectory(dir=self._root) as d:
            ans=run_hybrid(self._plan,config,Path(d),engine=engine,executor=self._executor,_built=self._built)
            ans['prepare_ms']=0.;return ans
    def close(self):
        if self._temp is not None:self._temp.cleanup();self._temp=None
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()
