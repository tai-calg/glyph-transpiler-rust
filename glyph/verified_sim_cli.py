"""Batch virtual verification using finite, multi-counter region and GF(2) affine engines.

Compile ordinary Glyph next-function once to a native observation engine.
Finite-mode counts, first-hit, final state, mode/numeric conjunctions and affine parity first-hit/miss.
No host/lifecycle effects.
"""
import argparse,json,subprocess,sys,tempfile,time,os
from pathlib import Path
from glyph.compiler import GlyphError
from glyph.verified_region import prepare,verify,MAX_EVENTS,Unsupported
from glyph.verified_region_native import render,encode,decode_batch,encode_batch
from glyph.verified_finite import prepare_finite
from glyph.verified_finite_native import render as render_finite, encode as encode_finite, encode_batch as encode_finite_batch, decode_batch as decode_finite_batch, MAX_BATCH_BYTES
from glyph.verified_compile_cache import compile_native
from glyph.verified_affine import prepare_affine
from glyph.verified_affine_native import render as render_affine, encode as encode_affine, encode_batch as encode_affine_batch, decode_batch as decode_affine_batch
from glyph.verified_cli_json import strict_json
from glyph.verified_observation_assertions import fields,region_assertions,finite_assertions,validate_affine_assertions,affine_assertions

def batch(p,config,exe,root,engine,*,reference=False,resident=None):
    fields(config,['format','scenarios']+(['queries'] if 'queries' in config else []))
    periodic=config['format']=='glyph.verified-region.periodic.v1'
    if config['format'] not in ('glyph.verified-region.scenarios.v1','glyph.verified-region.periodic.v1') or type(config['scenarios']) is not list or not 1<=len(config['scenarios'])<=256:
        raise ValueError('scenario format/budget')
    if periodic and (resident is None or reference):raise ValueError('explicit periodic scenarios require pinned region resident runtime')
    seen=set();total_events=0;result=[];all_pass=True;runtime=0.;items=[];metadata=[];reference_args=[]
    input_started=time.perf_counter()
    for i,s in enumerate(config['scenarios']):
        fields(s,['name','initial_state','spans','repeats','assertions'] if periodic else ['name','ticks','initial_state','initial_input','events','assertions'])
        name=s['name']
        if type(name) is not str or not name or name in seen:raise ValueError('duplicate/invalid scenario')
        seen.add(name);fields(s['initial_state'],[p.mode_name,*p.counter_names])
        if periodic:
            data=resident.encoder.encode_periodic_case(s['initial_state'],s['spans'],s['repeats'])
            s={**s,'ticks':int.from_bytes(data[40:48],'little')}
            items.append(data);metadata.append((name,s,len(data)));continue
        if type(s['events']) is not list or len(s['events'])>MAX_EVENTS:raise ValueError('event budget')
        total_events+=len(s['events'])
        if total_events>200000:raise ValueError('batch event budget')
        initial=s['initial_state'];counters={k:initial[k] for k in p.counter_names}
        if resident is not None:
            data=resident.encoder.encode_patches(initial[p.mode_name],counters,s['initial_input'],s['ticks'],s['events'])
        else:
            p.input_id(s['initial_input']);current=s['initial_input'].copy();events=[]
            for e in s['events']:
                fields(e,['tick','set']);patch=e['set']
                if type(patch) is not dict or not patch or not set(patch)<=current.keys():raise ValueError('unknown or empty input patch')
                current={**current,**patch};events.append((e['tick'],current))
            data=encode(p,initial[p.mode_name],counters,s['initial_input'],s['ticks'],events)
            if reference:reference_args.append((initial[p.mode_name],counters,s['initial_input'],s['ticks'],events))
        items.append(data);metadata.append((name,s,len(data)))
    input_encode_ms=(time.perf_counter()-input_started)*1000
    if reference:
        if resident is not None:raise ValueError('region reference/resident conflict')
        from glyph.verified_region import observe
        t=time.perf_counter();observations=[observe(p,*a,engine='drift' if engine=='auto' else engine,diagnostic=True) for a in reference_args];runtime=time.perf_counter()-t
        stats_lines=[' '.join(f'{k}={v}' for k,v in row.pop('diagnostic').items()) for row in observations]
    elif resident is not None:
        # One native call with exact per-item work rows when the pinned
        # ABI supports it. Older pinned ABI-1 libraries keep the prior
        # scenario loop and the same global work budget.
        def diag(st):
            return dict(jumps=st['jumps'],region_skipped=st['region_skipped'],exact_skipped=st['exact_skipped'],drift_skipped=st['drift_skipped'],rejected=st['drift_rejections'],charged=st['charged'])
        t=time.perf_counter()
        if resident._detail_fn is not None:
            observations=resident.run_batch(items,engine=engine,detailed=True)
            stats_lines=[diag(st) for st in resident.last_details]
            aggregate=resident.last_stats.copy();native_calls=1
        else:
            observations=[];stats_lines=[];budget=remaining=resident.work_budget;aggregate={}
            try:
                for packet in items:
                    if remaining<=0:raise Unsupported('resident region batch work budget exceeded')
                    resident.work_budget=remaining
                    observations.append(resident.run_encoded(packet,engine=engine));st=resident.last_stats
                    remaining-=st['charged'];stats_lines.append(diag(st))
                    for k,v in st.items():aggregate[k]=aggregate.get(k,0)+v
            finally:resident.work_budget=budget
            native_calls=len(items)
        runtime=time.perf_counter()-t
    else:
        ip=root/'batch-in';out=root/'batch-out';ip.write_bytes(encode_batch(p,items));t=time.perf_counter()
        r=subprocess.run([str(exe),str(ip),str(out),'batch-'+engine],capture_output=True,check=True,timeout=120);runtime=time.perf_counter()-t
        observations=decode_batch(p,out.read_bytes(),[s['ticks'] for _,s,_ in metadata])
        stats_lines=r.stderr.decode().strip().splitlines()
        if len(stats_lines)!=len(metadata):raise ValueError('batch diagnostics missing')
    for (name,s,nbytes),measured,line in zip(metadata,observations,stats_lines):
        stats=line if type(line) is dict else dict(kv.split('=') for kv in line.split())
        checks=region_assertions(p,s['assertions'],measured);all_pass&=all(x['passed'] for x in checks)
        result.append({'name':name,'ticks':s['ticks'],**measured,'assertions':checks,'diagnostic':{k:int(v) for k,v in stats.items()},'input_bytes':nbytes})
    out={'format':'glyph.verified-region.results.v1','source_sha256':p.sha,'function':p.function,'all_pass':all_pass,'native_execution_ms':0. if reference else runtime*1000,'reference_execution_ms':runtime*1000 if reference else 0.,'native_process_count':0 if reference or resident is not None else 1,'scenarios':result}
    if resident is not None:out.update(selected_executor='resident-region',resident_work=aggregate,input_encode_ms=input_encode_ms,resident_runtime_sha256=resident.artifact_pin,resident_native_calls=native_calls,resident_runtime_kind=resident.runtime_kind,resident_portfolio_sha256=resident.portfolio_pin)
    return out


def finite_batch(p,config,exe,root,engine,*,reference=False):
    fields(config,['format','scenarios']+(['queries'] if 'queries' in config else []))
    if config['format']!='glyph.verified-finite.scenarios.v1' or type(config['scenarios']) is not list or not 1<=len(config['scenarios'])<=256:raise ValueError('finite format/budget')
    if engine not in ('auto','routed','tick'):raise ValueError('finite backend supports routed/tick')
    seen=set();total=0;runtime=0.;results=[];all_pass=True;items=[];reference_args=[]
    for i,s in enumerate(config['scenarios']):
        fields(s,['name','ticks','initial_state','initial_input','events','assertions'])
        name=s['name']
        if type(name) is not str or not name or name in seen:raise ValueError('scenario name')
        seen.add(name);current=s['initial_input'].copy();p.input.value(current)
        if type(s['events']) is not list or len(s['events'])>MAX_EVENTS:raise ValueError('event budget')
        total+=len(s['events'])
        if total>200000:raise ValueError('batch event budget')
        events=[]
        for e in s['events']:
            fields(e,['tick','set']);patch=e['set']
            if type(patch) is not dict or not patch or not set(patch)<=current.keys():raise ValueError('unknown or empty input patch')
            current={**current,**patch};events.append((e['tick'],current))
        data=encode_finite(p,s['initial_state'],s['initial_input'],s['ticks'],events);items.append((name,s,data))
        if reference:reference_args.append((s['initial_state'],s['initial_input'],s['ticks'],events))
    if reference:
        if engine!='auto':raise ValueError('finite reference uses routed exact observation')
        from glyph.verified_finite import observe_finite
        t=time.perf_counter();observations=[observe_finite(p,*a) for a in reference_args];runtime=time.perf_counter()-t;chunks=[]
    else:
        # Chunk only on the explicit aggregate byte budget; avoid one native
        # process launch for each scenario in a normal virtual verification batch.
        chunks=[];chunk=[];bytes_=0
        for item in items:
            n=len(item[2])
            if n>MAX_BATCH_BYTES:raise ValueError('finite scenario exceeds native batch byte budget')
            if chunk and bytes_+n>MAX_BATCH_BYTES:chunks.append(chunk);chunk=[];bytes_=0
            chunk.append(item);bytes_+=n
        if chunk:chunks.append(chunk)
        observations=[]
        for i,chunk in enumerate(chunks):
            inp=root/f'finite-in-{i}';out=root/f'finite-out-{i}'
            inp.write_bytes(encode_finite_batch(p,[x[2] for x in chunk]))
            t=time.perf_counter();subprocess.run([str(exe),str(inp),str(out),'batch-tick' if engine=='tick' else 'batch-routed'],check=True,capture_output=True,timeout=120);runtime+=time.perf_counter()-t
            observations.extend(decode_finite_batch(p,out.read_bytes(),[x[1]['ticks'] for x in chunk]))
    for (name,s,data),obs in zip(items,observations):
        checks=finite_assertions(p,s['assertions'],obs);all_pass&=all(x['passed'] for x in checks)
        results.append({'name':name,'ticks':s['ticks'],**obs,'assertions':checks,'input_bytes':len(data)})
    return {'format':'glyph.verified-finite.results.v1','source_sha256':p.sha,'function':p.function,'all_pass':all_pass,'native_execution_ms':0. if reference else runtime*1000,'reference_execution_ms':runtime*1000 if reference else 0.,'native_process_count':len(chunks),'scenarios':results}



def prepare_affine_batch(p,config,*,reference=False):
    fields(config,['format','scenarios']+(['queries'] if 'queries' in config else []))
    if config['format']!='glyph.verified-affine.scenarios.v1' or type(config['scenarios']) is not list or not 1<=len(config['scenarios'])<=256:raise ValueError('affine format/budget')
    seen=set();total=0;items=[];reference_args=[]
    for s in config['scenarios']:
        fields(s,['name','ticks','initial_state','initial_input','events','assertions'])
        name=s['name']
        if type(name) is not str or not name or name in seen:raise ValueError('scenario name')
        seen.add(name);p.state.value(s['initial_state']);p.input.value(s['initial_input']);current=s['initial_input'].copy()
        if type(s['events']) is not list or len(s['events'])>MAX_EVENTS:raise ValueError('event budget')
        total+=len(s['events'])
        if total>200000:raise ValueError('batch event budget')
        events=[]
        for e in s['events']:
            fields(e,['tick','set']);patch=e['set']
            if type(patch) is not dict or not patch or not set(patch)<=current.keys():raise ValueError('unknown or empty input patch')
            current={**current,**patch};events.append((e['tick'],current))
        validate_affine_assertions(p,s['assertions'])
        data=encode_affine(p,s['initial_state'],s['initial_input'],s['ticks'],events);items.append((name,s,data))
        if reference:reference_args.append((s['initial_state'],s['initial_input'],s['ticks'],events))
    return items,reference_args

def finish_affine_batch(p,items,obs,runtime,*,reference=False):
    if len(items)!=len(obs):raise ValueError('affine result count')
    result=[];all_pass=True
    for (name,s,data),measured in zip(items,obs):
        checks=affine_assertions(p,s['assertions'],measured);all_pass&=all(x['passed'] for x in checks)
        result.append({'name':name,'ticks':s['ticks'],**measured,'assertions':checks,'input_bytes':len(data)})
    return {'format':'glyph.verified-affine.results.v1','source_sha256':p.sha,'function':p.function,'all_pass':all_pass,'native_execution_ms':0. if reference else runtime*1000,'reference_execution_ms':runtime*1000 if reference else 0.,'native_process_count':0 if reference else 1,'scenarios':result}

def affine_batch(p,config,exe,root,engine,*,reference=False,power_cache=None):
    if engine not in ('auto','jump','tick'):raise ValueError('affine backend supports jump/tick')
    items,reference_args=prepare_affine_batch(p,config,reference=reference)
    if reference:
        from glyph.verified_affine import observe_affine
        t=time.perf_counter();power_cache={} if power_cache is None else power_cache;obs=[observe_affine(p,*a,engine='jump' if engine=='auto' else engine,power_cache=power_cache) for a in reference_args];runtime=time.perf_counter()-t
    else:
        ip=root/'affine-batch-in';out=root/'affine-batch-out';ip.write_bytes(encode_affine_batch(p,[x[2] for x in items]))
        t=time.perf_counter();subprocess.run([str(exe),str(ip),str(out),'batch-tick' if engine=='tick' else 'batch-jump'],check=True,capture_output=True,timeout=120);runtime=time.perf_counter()-t
        obs=decode_affine_batch(p,out.read_bytes(),[s['ticks'] for _,s,_ in items])
    return finish_affine_batch(p,items,obs,runtime,reference=reference)


def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('source',type=Path);a.add_argument('scenarios',type=Path);a.add_argument('--function',required=True);a.add_argument('--output',type=Path,required=True)
    a.add_argument('--bit-executor',choices=('auto','reference','native','compiled'),default='auto',help='typed Boolean observation portfolio lifecycle');a.add_argument('--multi-executor',choices=('reference','native-tick','auto','resident'),default='reference',help='multi-control proof portfolio or exact dense native tick');a.add_argument('--multi-resident-runtime',type=Path,help='preinstalled bounded joint-root native cycle runtime');a.add_argument('--multi-resident-runtime-sha256',help='separately trusted native SHA256');a.add_argument('--region-resident-runtime',type=Path,help='preinstalled reusable checked unsigned region runtime');a.add_argument('--region-resident-runtime-sha256',help='separately trusted native SHA256');a.add_argument('--region-resident-portfolio',type=Path,help='explicit pinned ordinary/relational runtime manifest');a.add_argument('--region-resident-portfolio-sha256',help='trusted SHA256 of manifest bytes');a.add_argument('--region-pure-island',action='store_true',help='explicitly select closed pure unsigned function from original system (no host effects)');a.add_argument('--joint-executor',choices=('reference','native'),default='reference');a.add_argument('--coupled-executor',choices=('reference','native-tick'),default='reference',help='coupled exact periodic observer or dense native tick fallback');a.add_argument('--hybrid-executor',choices=('native','reference'),default='native',help='hybrid exact interpreted-plan execution needs no C++ compiler');a.add_argument('--hybrid-jobs',type=int,default=1,help='parallel private child builds, 1..4');a.add_argument('--affine-layout',choices=('separated','augmented'),help='exact affine native representation (default: separated)');a.add_argument('--cache-dir',type=Path,help='private local content-addressed cache of generated native binaries');a.add_argument('--backend',choices=('auto','region','finite','affine','hybrid','coupled','coupled-bank','graph','joint-affine','joint-partitioned','semantic-affine','multi-control','bit','bit-periodic','bit-blocks'),default='auto');a.add_argument('--mask-summaries',choices=('auto','on','off'),default='auto',help='finite bitmask observation tables; auto uses them only for event-heavy batches');a.add_argument('--engine',choices=('auto','drift','cycle','region','tick','routed','jump'),default='auto');a=a.parse_args(argv)
    try:
        if a.output.exists() or a.output.resolve() in (a.source.resolve(),a.scenarios.resolve()):raise ValueError('output exists')
        if a.scenarios.stat().st_size>64*1024**2:raise ValueError('input too large')
        cs=strict_json(a.scenarios.read_text());
        if type(cs) is not dict:raise ValueError('scenario object required')
        formats={'glyph.verified-bit-blocks.scenarios.v1':'bit-blocks','glyph.verified-bit-packed.scenarios.v1':'bit','glyph.verified-bit-periodic-packed.scenarios.v1':'bit-periodic','glyph.verified-bit-periodic.scenarios.v1':'bit-periodic','glyph.verified-bit.scenarios.v1':'bit','glyph.verified-region.scenarios.v1':'region','glyph.verified-region.periodic.v1':'region','glyph.verified-finite.scenarios.v1':'finite','glyph.verified-affine.scenarios.v1':'affine','glyph.verified-hybrid.scenarios.v1':'hybrid','glyph.verified-coupled.scenarios.v1':'coupled','glyph.verified-coupled-bank.scenarios.v1':'coupled-bank','glyph.verified-graph.scenarios.v1':'graph','glyph.verified-joint-affine.scenarios.v1':'joint-affine','glyph.verified-joint-partitioned.scenarios.v1':'joint-partitioned','glyph.verified-semantic-affine.scenarios.v1':'semantic-affine','glyph.verified-multi-control.scenarios.v1':'multi-control'}
        actual=formats.get(cs.get('format')) if type(cs.get('format')) is str else None
        if actual is None:raise ValueError('unknown scenario format')
        if a.backend=='auto':a.backend=actual
        elif a.backend!=actual:raise ValueError('scenario format does not match backend')
        if a.bit_executor!='auto' and a.backend not in ('bit','bit-periodic','bit-blocks'):raise ValueError('bit executor requires bit backend')
        if a.multi_executor!='reference' and a.backend not in ('multi-control','graph'):raise ValueError('multi executor requires multi-control or graph backend')
        if (a.multi_resident_runtime is None)!=(a.multi_resident_runtime_sha256 is None):raise ValueError('multi resident runtime requires separate SHA256')
        if (a.multi_executor=='resident' and (a.backend!='multi-control' or a.multi_resident_runtime is None)) or (a.multi_resident_runtime is not None and (a.backend!='multi-control' or a.multi_executor not in ('auto','resident'))):raise ValueError('resident runtime requires multi-control auto/resident executor')
        if (a.region_resident_runtime is None)!=(a.region_resident_runtime_sha256 is None):raise ValueError('region resident runtime requires separate SHA256')
        if (a.region_resident_portfolio is None)!=(a.region_resident_portfolio_sha256 is None):raise ValueError('region portfolio requires separate SHA256')
        if a.region_resident_runtime is not None and a.region_resident_portfolio is not None:raise ValueError('region runtime and portfolio conflict')
        region_resident=a.region_resident_runtime is not None or a.region_resident_portfolio is not None
        if region_resident and (a.backend!='region' or a.cache_dir is not None or a.mask_summaries=='on'):raise ValueError('region resident requires region backend without compile cache or mask summaries')
        if a.region_pure_island and not region_resident:raise ValueError('explicit region island requires pinned resident runtime')
        if cs['format']=='glyph.verified-region.periodic.v1' and not region_resident:raise ValueError('explicit periodic scenarios require pinned region resident runtime')
        if a.joint_executor!='reference' and a.backend not in ('joint-affine','joint-partitioned','semantic-affine'):raise ValueError('joint executor requires joint backend')
        if a.coupled_executor!='reference' and a.backend!='coupled':raise ValueError('coupled executor requires coupled backend')
        if a.hybrid_executor!='native' and a.backend!='hybrid':raise ValueError('hybrid executor requires hybrid backend')
        if a.hybrid_jobs!=1 and a.backend!='hybrid':raise ValueError('hybrid jobs requires hybrid backend')
        if a.affine_layout and a.backend!='affine':raise ValueError('affine layout requires affine backend')
        if (a.backend=='region' and a.engine not in ('auto','drift','cycle','region','tick') or a.backend=='finite' and a.engine not in ('auto','routed','tick') or a.backend=='affine' and a.engine not in ('auto','jump','tick')):raise ValueError('engine does not match backend')
        if a.backend not in ('bit','bit-periodic','bit-blocks'):
            from glyph.compilation import CompilationPipeline
        if a.backend in ('bit','bit-periodic','bit-blocks'):
            if a.engine!='auto' or a.mask_summaries=='on' or a.cache_dir is not None:raise ValueError('bit portfolio uses auto and no compile cache')
            from glyph.verified_bit_portfolio import prepare as prepare_bits,run as run_bits
            from glyph.assembly_frontend import parse_compilation_model
            if a.source.stat().st_size>4*1024**2:raise ValueError('source too large')
            t=time.perf_counter();model=parse_compilation_model(a.source.read_text(),str(a.source));p=prepare_bits(model,a.function);prep=(time.perf_counter()-t)*1000
            if a.backend=='bit-periodic':
                from glyph.verified_bit_periodic import run_periodic
                result=run_periodic(p,cs,executor=a.bit_executor)
            elif a.backend=='bit-blocks':
                from glyph.verified_bit_blocks import run_blocks
                result=run_blocks(p,cs,executor=a.bit_executor)
            else:result=run_bits(p,cs,executor=a.bit_executor)
            result['prepare_ms']=prep
        elif a.backend in ('joint-affine','joint-partitioned','semantic-affine'):
            if a.mask_summaries=='on':raise ValueError('joint affine does not use finite mask summaries')
            if a.backend=='joint-affine':
                from glyph.verified_joint_affine import prepare_joint as prep_joint,run_joint as run_joint_plan
            elif a.backend=='joint-partitioned':
                from glyph.verified_joint_affine import prepare_partitioned as prep_joint,run_partitioned as run_joint_plan
            else:
                from glyph.verified_joint_affine import prepare_semantic as prep_joint,run_partitioned as run_joint_plan
            t=time.perf_counter();model=CompilationPipeline().compile_text(a.source.read_text(),str(a.source)).model
            p=prep_joint(model,a.function,cs.get('components'));prep=(time.perf_counter()-t)*1000
            result=run_joint_plan(p,cs,executor=a.joint_executor,engine=a.engine,cache_dir=a.cache_dir);result['prepare_ms']=prep
        elif a.backend=='graph':
            if a.engine!='auto' or a.mask_summaries=='on' or (a.cache_dir is not None and a.multi_executor=='reference'):raise ValueError('graph uses auto; cache only for native multi-control portfolio')
            from glyph.verified_dependency_graph import prepare_graph,run_graph
            t=time.perf_counter();model=CompilationPipeline().compile_text(a.source.read_text(),str(a.source)).model
            p=prepare_graph(model,a.function,cs.get('components'));prep=(time.perf_counter()-t)*1000
            result=run_graph(p,cs,multi_executor=a.multi_executor,cache_dir=a.cache_dir);result['prepare_ms']=prep
        elif a.backend=='multi-control':
            if a.engine!='auto' or a.mask_summaries=='on' or (a.cache_dir is not None and a.multi_executor=='reference'):raise ValueError('multi-control uses auto; cache only for native/portfolio')
            from glyph.verified_multi_control import prepare_multi,MultiAutoSession
            t=time.perf_counter()
            if a.multi_resident_runtime is not None:
                from glyph.assembly_frontend import parse_compilation_model
                model=parse_compilation_model(a.source.read_text(),str(a.source));diagnostics='lanes'
            else:model=CompilationPipeline().compile_text(a.source.read_text(),str(a.source)).model;diagnostics='scalar'
            p=prepare_multi(model,a.function,cs.get('components'),diagnostics=diagnostics);prep=(time.perf_counter()-t)*1000
            with MultiAutoSession(p,executor=a.multi_executor,cache_dir=a.cache_dir,resident_binary=a.multi_resident_runtime,resident_sha256=a.multi_resident_runtime_sha256) as session:result=session.run(cs)
            result['prepare_ms']=prep
        elif a.backend=='coupled-bank':
            if a.engine!='auto' or a.mask_summaries=='on' or a.cache_dir is not None:raise ValueError('coupled bank exact interpreted execution uses auto without native build/cache')
            from glyph.verified_coupled_bank import prepare_bank,run_bank
            t=time.perf_counter();model=CompilationPipeline().compile_text(a.source.read_text(),str(a.source)).model
            p=prepare_bank(model,a.function,cs.get('components'));prep=(time.perf_counter()-t)*1000
            result=run_bank(p,cs);result['prepare_ms']=prep
        elif a.backend=='coupled':
            if a.engine!='auto' or a.mask_summaries=='on' or (a.cache_dir is not None and a.coupled_executor=='reference'):raise ValueError('coupled executor uses auto engine; cache only for native-tick')
            from glyph.verified_coupled import prepare_coupled,run_coupled
            t=time.perf_counter();model=CompilationPipeline().compile_text(a.source.read_text(),str(a.source)).model
            p=prepare_coupled(model,a.function,cs.get('components'));prep=(time.perf_counter()-t)*1000
            if a.coupled_executor=='native-tick':
                from glyph.verified_coupled_native import CoupledNativeSession
                t=time.perf_counter()
                with CoupledNativeSession(p,a.cache_dir) as native:
                    build=(time.perf_counter()-t)*1000;result=run_coupled(p,cs,native=native);result['build_ms']=build
            else:result=run_coupled(p,cs)
            result['prepare_ms']=prep;result['executor']=a.coupled_executor
        elif a.backend=='hybrid':
            if a.engine not in ('auto','tick') or a.mask_summaries=='on':raise ValueError('hybrid supports auto/tick with child defaults')
            from glyph.verified_hybrid import prepare_hybrid
            from glyph.verified_hybrid_native import run_hybrid
            t=time.perf_counter();model=CompilationPipeline().compile_text(a.source.read_text(),str(a.source)).model
            p=prepare_hybrid(model,a.function,cs.get('components'));prep=(time.perf_counter()-t)*1000
            with tempfile.TemporaryDirectory() as d:
                result=run_hybrid(p,cs,Path(d),a.cache_dir,engine=a.engine,jobs=a.hybrid_jobs,executor=a.hybrid_executor);result['prepare_ms']=prep
        elif region_resident:
            from glyph.assembly_frontend import parse_compilation_model
            from glyph.verified_region_resident import open_region_session
            t=time.perf_counter();raw=a.source.read_bytes().decode('utf-8')
            if a.region_pure_island:
                from glyph.verified_pure_island import prepare_region_island
                island,p,cert=prepare_region_island(raw,a.function,cs.get('queries',()))
            else:
                p=prepare(parse_compilation_model(raw,str(a.source)),a.function,cs.get('queries',()));cert=None
            prep=(time.perf_counter()-t)*1000;t=time.perf_counter()
            with open_region_session(p,binary=a.region_resident_runtime,runtime_sha256=a.region_resident_runtime_sha256,portfolio=a.region_resident_portfolio,portfolio_sha256=a.region_resident_portfolio_sha256) as session:
                load=(time.perf_counter()-t)*1000;result=batch(p,cs,None,None,a.engine,resident=session)
            result.update(prepare_ms=prep,resident_load_ms=load,build_ms=0.0)
            if cert is not None:result.update(pure_island_certificate=cert['island'],original_source_sha256=cert['island']['original_raw_sha256'],pure_island_scope='selected pure function only; no host/lifecycle effects')
        else:
            t=time.perf_counter();model=CompilationPipeline().compile_text(a.source.read_text(),str(a.source)).model;p={'region':prepare,'finite':prepare_finite,'affine':prepare_affine}[a.backend](model,a.function,cs.get('queries',()));prep=(time.perf_counter()-t)*1000
            with tempfile.TemporaryDirectory() as d:
                root=Path(d);source=root/'sim.cpp';exe=root/'sim'
                # Use compact mask tables only for event-heavy finite workflows or
                # explicit opt-in. Ordinary/sparse builds retain the smaller code.
                mask_enabled=False
                if a.backend=='finite':
                    sc=cs.get('scenarios',[]);events=sum(len(x.get('events',[])) for x in sc if type(x) is dict and type(x.get('events',[])) is list) if type(sc) is list else 0
                    mask_enabled=(a.mask_summaries=='on' or a.mask_summaries=='auto' and events>=4096)
                elif a.mask_summaries=='on':raise ValueError('mask summaries require the finite backend')
                source.write_text(render(p) if a.backend=='region' else render_affine(p,layout=a.affine_layout or 'separated') if a.backend=='affine' else render_finite(p,mask_summaries=mask_enabled));t=time.perf_counter()
                exe,cache_hit=compile_native(source,exe,a.cache_dir);build=(time.perf_counter()-t)*1000
                result={'region':batch,'finite':finite_batch,'affine':affine_batch}[a.backend](p,cs,exe,root,a.engine);result['prepare_ms']=prep;result['build_ms']=build;result['native_cache_hit']=cache_hit
                if a.backend=='finite':result['mask_summaries_requested']=mask_enabled
                if a.backend=='affine':result['affine_layout']=a.affine_layout or 'separated';result['state_bits']=len(p.state.fields);result['input_bits']=len(p.input.fields);result['control_fields']=[p.input.fields[i][0] for i in p.controls];result['linear_data_fields']=[p.input.fields[i][0] for i in p.data];result['augmented_dimension']=p.dimension
        tmp=a.output.with_name(a.output.name+f'.partial.{os.getpid()}')
        with tmp.open('x') as f:json.dump(result,f,indent=2,ensure_ascii=False);f.write('\n')
        try:os.link(tmp,a.output)
        finally:tmp.unlink()
        print(f'{len(result["scenarios"])} scenarios; {"PASS" if result["all_pass"] else "FAIL"}')
        return 0 if result['all_pass'] else 1
    except (ValueError,OSError,GlyphError,subprocess.SubprocessError) as e:
        print(f'error: {e}',file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
