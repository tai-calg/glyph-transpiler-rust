"""Explicit source-verified unsigned region packet schema/producer/consumer.

Binary packets hold pure-function initial state and input events only;
no real system/lifecycle effects are invoked. Full JSON config assertions
may be checked only after exact byte equality with the submitted packet.
A private length-framed stream reuses one pinned source-independent runtime.
"""
import argparse,json,os,struct,sys,time
from pathlib import Path
from .compiler import GlyphError
from .verified_cli_json import strict_json
from .verified_region import prepare,MAX_EVENTS,MAX_TICKS
from .verified_region_native import fingerprint,encode_batch
from .verified_region_packet import RegionInputEncoder
from .verified_region_resident import RegionResidentSession,open_region_session,MAX_PACKET,MAX_WORK,packet_horizons,encode_resident_batch
from .verified_observation_assertions import fields,region_assertions
from .verified_aot_wire import write

def read_json(path):
    if path.stat().st_size>64*1024**2:raise ValueError('JSON input size')
    return strict_json(path.read_text())
def config_packets(p,config,encoder):
    fields(config,['format','scenarios']+(['queries'] if 'queries' in config else []))
    periodic=config['format']=='glyph.verified-region.periodic.v1'
    if config['format'] not in ('glyph.verified-region.scenarios.v1','glyph.verified-region.periodic.v1') or type(config['scenarios']) is not list or not 1<=len(config['scenarios'])<=256:raise ValueError('scenario format/budget')
    if config.get('queries',[])!=[q.spec(p) for q in p.queries]:raise ValueError('scenario queries differ from verified queries')
    names=set();total=0;items=[]
    for s in config['scenarios']:
        fields(s,['name','initial_state','spans','repeats','assertions'] if periodic else ['name','ticks','initial_state','initial_input','events','assertions'])
        name=s['name']
        if type(name) is not str or not name or name in names:raise ValueError('scenario name')
        names.add(name);fields(s['initial_state'],[p.mode_name,*p.counter_names])
        if periodic:
            items.append(encoder.encode_periodic_case(s['initial_state'],s['spans'],s['repeats']))
            continue
        ev=s['events']
        if type(ev) is not list or len(ev)>MAX_EVENTS:raise ValueError('event budget')
        total+=len(ev)
        if total>200000:raise ValueError('batch event budget')
        initial=s['initial_state'];packet=encoder.encode_patches(initial[p.mode_name],{k:initial[k] for k in p.counter_names},s['initial_input'],s['ticks'],ev)
        items.append(packet)
    return encode_resident_batch(p,items) if periodic else encode_batch(p,items)
def schema(p,certificate):
    enc=RegionInputEncoder(p)
    return {'format':'glyph.region-packet.schema.v1','fingerprint_hex':fingerprint(p).hex(),'source_sha256':p.sha,'function':p.function,
            'pure_island_certificate':certificate,'mode_field':p.mode_name,'mode_order':list(p.modes),
            'counter_fields':[{'name':k,'type':t,'maximum':v} for k,t,v in zip(p.counter_names,p.counter_types,p.maxima)],
            'input_fields':[{'name':f.name,'type':f.type_name,'values':list(f.values),'stride':w} for f,w in zip(p.fields,enc.weights)],
            'input_domain_order':[dict(zip(enc.names,iv)) for iv in p.inputs],
            'queries':[q.spec(p) for q in p.queries],'relations':[(p.counter_names[a],p.counter_names[b]) for a,b in p.relations],'endianness':'little',
            'single_packet':{'magic_ascii':'GLYMREG1','layout':['magic[8]','fingerprint[32]','ticks:u64','events:u64','initial_mode:u16','initial_input:u16','counters:u64[N]','events:(tick:u64,input:u16)[events]']},
            'periodic_packet':{'magic_ascii':'GLYMRPT1','layout':['magic[8]','fingerprint[32]','ticks:u64','span_count:u64','initial_mode:u16','first_input:u16','counters:u64[N]','repeats:u64','spans:(duration:u64,input:u16)[span_count]'],'constraints':'1..64 positive spans; repeats>0; sum(duration)*repeats=ticks; initial input equals first span; not expanded event count limit'},
            'batch_packet':{'magic_ascii':'GLYMBAI1','layout':['magic[8]','fingerprint[32]','count:u64','items:(length:u64,complete_single_packet[length])[count]']},
            'observation_contract':'exact aggregate mode counts, first ticks, query counts/first ticks and final counters; not full waveform or external effects',
            'limits':{'ticks_per_scenario':MAX_TICKS,'events_per_scenario':MAX_EVENTS,'batch_count':256,'packet_bytes':MAX_PACKET,'work_budget':MAX_WORK},
            'assertions_in_packet':False}
def result(s,p,packet,engine,config=None):
    t=time.perf_counter();is_batch,horizons=packet_horizons(p,packet)
    if config is not None:
        expected=config_packets(p,config,s.encoder)
        if expected!=packet:raise ValueError('packet differs from provided scenarios')
    got=s.run_encoded(packet,engine=engine);rows=got if is_batch else [got]
    cases=[];passed=True
    for j,(h,row) in enumerate(zip(horizons,rows)):
        if config is None:cases.append({'index':j,'ticks':h,**row})
        else:
            c=config['scenarios'][j];checks=region_assertions(p,c['assertions'],row);passed&=all(x['passed'] for x in checks)
            cases.append({'index':j,'name':c['name'],'ticks':h,**row,'assertions':checks})
    return {'format':'glyph.region-packet.result.v1','scenarios':cases,'assertions_supplied':config is not None,'all_pass':passed if config is not None else None,'resident_work':s.last_stats,'execution_ms':(time.perf_counter()-t)*1000,'packet_bytes':len(packet)}
def send(wire,obj):
    data=json.dumps(obj,separators=(',',':'),ensure_ascii=False).encode('utf-8')
    if len(data)>16*1024**2:raise ValueError('region response size')
    wire.write(struct.pack('<I',len(data)));wire.write(data);wire.flush()
def stream(s,p,engine,meta,source,wire):
    send(wire,dict(format='glyph.region-stream.ready.v1',**meta))
    j=0
    while True:
        h=source.read(4)
        if not h:return 0
        j+=1
        if len(h)!=4:
            send(wire,dict(format='glyph.region-stream.error.v1',request=j,error='truncated frame header'));return 2
        n=struct.unpack('<I',h)[0]
        if not 56<=n<=MAX_PACKET:
            send(wire,dict(format='glyph.region-stream.error.v1',request=j,error='frame size'));return 2
        packet=source.read(n)
        if len(packet)!=n:
            send(wire,dict(format='glyph.region-stream.error.v1',request=j,error='truncated frame'));return 2
        try:r=result(s,p,packet,engine)
        except (ValueError,GlyphError) as e:send(wire,dict(format='glyph.region-stream.error.v1',request=j,error=str(e)))
        else:r.update(format='glyph.region-stream.result.v1',request=j);send(wire,r)
def stream_json(s,p,engine,meta,source,wire):
    """Private framed typed scenarios with one verified plan/runtime.

    Each independent request is fully parsed, typed, executed and checked.
    Query identity is fixed at source-proof time. No cross-request state,
    result caching or network listener is introduced.
    """
    from .verified_sim_cli import batch
    queries=[q.spec(p) for q in p.queries]
    send(wire,dict(format='glyph.region-json-stream.ready.v1',queries=queries,**meta))
    j=0
    while True:
        h=source.read(4)
        if not h:return 0
        j+=1
        if len(h)!=4:
            send(wire,dict(format='glyph.region-json-stream.error.v1',request=j,error='truncated frame header'));return 2
        n=struct.unpack('<I',h)[0]
        if not 1<=n<=64*1024**2:
            send(wire,dict(format='glyph.region-json-stream.error.v1',request=j,error='frame size'));return 2
        data=source.read(n)
        if len(data)!=n:
            send(wire,dict(format='glyph.region-json-stream.error.v1',request=j,error='truncated frame'));return 2
        start=time.perf_counter()
        try:
            config=strict_json(data.decode('utf-8'))
            if type(config) is not dict or config.get('queries',[])!=queries:raise ValueError('scenario queries differ from verified queries')
            r=batch(p,config,None,None,engine,resident=s)
            r.update(format='glyph.region-json-stream.result.v1',request=j,processing_ms=(time.perf_counter()-start)*1000)
            send(wire,r)
        except (ValueError,GlyphError) as e:
            send(wire,dict(format='glyph.region-json-stream.error.v1',request=j,error=str(e)))
def main(argv=None):
    from .assembly_frontend import parse_compilation_model
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('command',choices=('describe','encode','run','stream','stream-json'));a.add_argument('source',type=Path);a.add_argument('--function',required=True)
    a.add_argument('--queries',type=Path);a.add_argument('--scenarios',type=Path);a.add_argument('--pure-island',action='store_true');a.add_argument('--island-certificate',type=Path)
    a.add_argument('--runtime',type=Path);a.add_argument('--runtime-sha256');a.add_argument('--runtime-portfolio',type=Path);a.add_argument('--runtime-portfolio-sha256');a.add_argument('--packet',type=Path);a.add_argument('--output',type=Path)
    a.add_argument('--engine',choices=('auto','drift','cycle','region','tick'),default='auto');x=a.parse_args(argv)
    try:
        if x.command in ('stream','stream-json'):
            if x.output is not None or x.packet is not None or x.scenarios is not None:raise ValueError('stream uses independent packets on stdin/stdout')
        elif x.output is None or x.output.exists():raise ValueError('new output file required')
        if x.command in ('run','stream','stream-json'):
            explicit=x.runtime is not None or x.runtime_sha256 is not None
            portfolio=x.runtime_portfolio is not None or x.runtime_portfolio_sha256 is not None
            if explicit==portfolio or (explicit and (x.runtime is None or x.runtime_sha256 is None)) or (portfolio and (x.runtime_portfolio is None or x.runtime_portfolio_sha256 is None)):
                raise ValueError('one pinned runtime or portfolio required')
        elif any(y is not None for y in (x.runtime,x.runtime_sha256,x.runtime_portfolio,x.runtime_portfolio_sha256)):raise ValueError('runtime only for run or stream')
        if (x.command=='run')!=(x.packet is not None):raise ValueError('run requires packet')
        if x.command=='encode' and x.scenarios is None:raise ValueError('encode requires scenarios')
        if x.island_certificate is not None and not x.pure_island:raise ValueError('island certificate requires explicit pure island')
        config=read_json(x.scenarios) if x.scenarios else None
        if config is not None and type(config) is not dict:raise ValueError('scenario object required')
        qs=read_json(x.queries) if x.queries else config.get('queries',[]) if config is not None else []
        if type(qs) is not list or config is not None and config.get('queries',[])!=qs:raise ValueError('query list differs')
        if x.source.stat().st_size>4*1024**2:raise ValueError('source too large')
        start=time.perf_counter();raw=x.source.read_bytes().decode('utf-8');certificate=None
        if x.pure_island:
            from .verified_pure_island import prepare_region_island,verify_region_island
            if x.island_certificate:
                i,p=verify_region_island(raw,x.function,qs,read_json(x.island_certificate))
            else:i,p,_=prepare_region_island(raw,x.function,qs)
            certificate=i.certificate
        else:p=prepare(parse_compilation_model(raw,str(x.source)),x.function,qs)
        prep=(time.perf_counter()-start)*1000
        meta={'source_sha256':p.sha,'fingerprint_hex':fingerprint(p).hex(),'function':p.function,'pure_island_certificate':certificate,'prepare_ms':prep}
        if x.command=='describe':write(x.output,(json.dumps(schema(p,certificate),ensure_ascii=False,indent=2)+'\n').encode());return 0
        if x.command=='encode':write(x.output,config_packets(p,config,RegionInputEncoder(p)));return 0
        t=time.perf_counter()
        with open_region_session(p,binary=x.runtime,runtime_sha256=x.runtime_sha256,portfolio=x.runtime_portfolio,portfolio_sha256=x.runtime_portfolio_sha256) as s:
            meta.update(resident_load_ms=(time.perf_counter()-t)*1000,runtime_sha256=s.artifact_pin,runtime_kind=s.runtime_kind,portfolio_sha256=s.portfolio_pin)
            if x.command=='stream':return stream(s,p,x.engine,meta,sys.stdin.buffer,sys.stdout.buffer)
            if x.command=='stream-json':return stream_json(s,p,x.engine,meta,sys.stdin.buffer,sys.stdout.buffer)
            if x.packet.stat().st_size>MAX_PACKET:raise ValueError('packet size')
            packet=x.packet.read_bytes();r=result(s,p,packet,x.engine,config);r.update(meta)
            write(x.output,(json.dumps(r,separators=(',',':'),ensure_ascii=False)+'\n').encode())
            return 1 if r['all_pass'] is False else 0
    except (OSError,ValueError,GlyphError) as e:
        print(f'error: {e}',file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
