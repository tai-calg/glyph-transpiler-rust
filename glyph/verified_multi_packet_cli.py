"""Portable verified multi-control binary input workflow (no JSON event scan).

describe: derive the source-bound packet schema for a native producer.
encode: convert typed JSON scenarios to the identical binary packet.
run: prove the current source and consume a validated binary packet.
A component-only specification deliberately supplies no scenario assertions.
"""
import argparse,json,struct,time,sys
from pathlib import Path
from .verified_multi_control import prepare_multi,batch_meta,finish_batch
from .verified_multi_native import layout
from .verified_multi_resident import FullSnapshotEncoder,MultiResidentSession,plan,MAX_RESIDENT_LOGICAL_TICKS,MAX_RESIDENT_EVENTS
from .verified_cli_json import strict_json
from .verified_region import MAX_TICKS,MAX_EVENTS,Unsupported

MAX_PACKET=4_000_000

def schema(l):
    p=l.plan
    roots=[]
    for r in l.roots:
        typ=r.root.plan
        roots.append({'field':r.root.field,'shared_input_field':r.root.input_field,
             'state_fields':[k for k,_ in typ.state.fields],'state_index_values':r.states,
             'input_fields':[k for k,_ in typ.input.fields],'input_index_values':r.inputs,
             'observations':{'fields':[[k,t.domain()] for k,t in typ.state.fields],
                             'queries':[q.name for q in typ.queries]}})
    return {'format':'glyph.multi-native-packet.schema.v1','fingerprint_hex':l.sha.hex(),
            'source_sha256':p.graph.source_sha256,'function':p.function,
            'endianness':'little','header':['fingerprint[32]','batch_count:u64'],
            'scenario':['ticks:u64','event_count:u64','initial_root_state_indices:u8[root_count]',
                        'initial_affine_states:u64[data_count]','initial_input_snapshot',
                        'events[event_count] (tick:u32, input_snapshot)'],
            'input_snapshot':['root_input_indices:u8[root_count]','external_boolean_bits:packed_little_endian'],
            'external_bytes':l.ext_bytes,'external_bits':[list(x) for x in l.ext_fields],
            'roots':roots,'affine_children':[{'field':c.field,'state_bits':[k for k,_ in c.plan.state.fields],
                 'queries':[{'name':q.name,'mask':q.mask,'value':q.value} for q in c.plan.queries]} for c in p.data],
            'validity':'Every root index is zero-based in the corresponding domain; duplicate shared input products and root-leaf external bits must agree. Unused padding zero. Strictly ordered input events at 0 <= tick < ticks. Input snapshot is a complete typed input, not a delta.',
            'observation_contract':'final state, finite-state counts and first ticks, affine parity first-hit and first-miss; not full waveform',
            'limits':{'batch':256,'per_scenario_ticks':MAX_TICKS,'per_scenario_events':MAX_EVENTS,
                      'logical_ticks':MAX_RESIDENT_LOGICAL_TICKS,'total_events':MAX_RESIDENT_EVENTS,'packet_bytes':MAX_PACKET}}

def horizons(l,packet):
    if type(packet) is not bytes or not 40<=len(packet)<=MAX_PACKET or packet[:32]!=l.sha:raise ValueError('multi packet size/identity')
    batch=struct.unpack_from('<Q',packet,32)[0]
    if not 1<=batch<=256:raise ValueError('multi packet batch')
    pos=40;total=events=0;ts=[]
    initial=len(l.roots)+8*len(l.plan.data)+len(l.roots)+l.ext_bytes
    evt=4+len(l.roots)+l.ext_bytes
    for _ in range(batch):
        if pos+16+initial>len(packet):raise ValueError('multi packet truncated header')
        t,n=struct.unpack_from('<QQ',packet,pos)
        total+=t;events+=n
        if t>MAX_TICKS or n>MAX_EVENTS or total>MAX_RESIDENT_LOGICAL_TICKS or events>MAX_RESIDENT_EVENTS:raise ValueError('multi packet budget')
        pos+=16+initial+n*evt
        if pos>len(packet):raise ValueError('multi packet truncated events')
        ts.append(t)
    if pos!=len(packet):raise ValueError('multi packet trailing data')
    return ts

def _json(path):
    if path.stat().st_size>64*1024**2:raise ValueError('JSON input too large')
    return strict_json(path.read_text())

def stream(s,metadata,source,wire):
    """Private framed pipe, one independent packet per request."""
    def send(obj):
        payload=json.dumps(obj,ensure_ascii=False,separators=(',',':')).encode('utf-8')
        if len(payload)>16*1024**2:raise ValueError('stream response too large')
        wire.write(struct.pack('<I',len(payload)));wire.write(payload);wire.flush()
    send(dict(format='glyph.multi-packet-stream-ready.v1',**metadata))
    i=0
    while True:
        head=source.read(4)
        if not head:return 0
        i+=1
        if len(head)!=4:
            send(dict(format='glyph.multi-packet-stream-error.v1',request=i,error='truncated frame header'));return 2
        n=struct.unpack('<I',head)[0]
        if not 40<=n<=MAX_PACKET:
            send(dict(format='glyph.multi-packet-stream-error.v1',request=i,error='frame size'));return 2
        packet=source.read(n)
        if len(packet)!=n:
            send(dict(format='glyph.multi-packet-stream-error.v1',request=i,error='truncated frame'));return 2
        try:
            t=time.perf_counter();hs=horizons(s.layout,packet);rows,nbytes=s.run_encoded(packet,hs)
            result=dict(format='glyph.multi-packet-stream-result.v1',request=i,packet_bytes=nbytes,
                        resident_work=s.last_stats,native_execution_ms=(time.perf_counter()-t)*1000,
                        scenarios=[{'index':j,'ticks':h,**r} for j,(h,r) in enumerate(zip(hs,rows))],assertions_supplied=False)
        except (ValueError,Unsupported) as e:
            send(dict(format='glyph.multi-packet-stream-error.v1',request=i,error=str(e)))
        else:send(result)

def main(argv=None):
    from .assembly_frontend import parse_compilation_model
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('command',choices=('describe','encode','run','stream'));a.add_argument('source',type=Path);a.add_argument('spec',type=Path)
    a.add_argument('--function',required=True);a.add_argument('--output',type=Path);a.add_argument('--packet',type=Path);a.add_argument('--runtime',type=Path);a.add_argument('--runtime-sha256')
    x=a.parse_args(argv)
    try:
        if x.command=='stream':
            if x.output is not None or x.packet is not None:raise ValueError('stream uses stdin/stdout only')
        elif x.output is None or x.output.exists():raise ValueError('new output file required')
        if x.command in ('run','stream') and (x.runtime is None or x.runtime_sha256 is None):raise ValueError('run/stream requires runtime and separately trusted SHA256')
        if x.command=='run' and x.packet is None:raise ValueError('run requires packet')
        if x.command not in ('run','stream') and (x.packet is not None or x.runtime is not None or x.runtime_sha256 is not None):raise ValueError('packet/runtime only for run or stream')
        t=time.perf_counter();spec=_json(x.spec)
        if type(spec) is not dict or type(spec.get('components')) is not dict:raise ValueError('component specification required')
        is_full=spec.get('format')=='glyph.verified-multi-control.scenarios.v1'
        if not is_full and set(spec)!={'components'}:raise ValueError('component-only specification fields')
        p=prepare_multi(parse_compilation_model(x.source.read_text(),str(x.source)),x.function,spec['components'],diagnostics='lanes')
        prep=(time.perf_counter()-t)*1000
        if x.command=='stream':
            if is_full:raise ValueError('stream requires component-only specification')
            t=time.perf_counter();s=MultiResidentSession(p,x.runtime,runtime_sha256=x.runtime_sha256);load=(time.perf_counter()-t)*1000
            return stream(s,dict(source_sha256=p.graph.source_sha256,function=p.function,fingerprint_hex=s.layout.sha.hex(),
                                 prepare_ms=prep,resident_plan_load_ms=load,runtime_sha256=s.artifact_pin),sys.stdin.buffer,sys.stdout.buffer)
        if x.command=='describe':
            l=layout(p);plan(l);out=schema(l);out['prepare_ms']=prep
        elif x.command=='encode':
            if not is_full:raise ValueError('encode requires scenario specification')
            batch_meta(p,spec);l=layout(p);plan(l);packet=FullSnapshotEncoder(l).encode(spec['scenarios']);horizons(l,packet)
            with x.output.open('xb') as f:f.write(packet)
            print(json.dumps({'format':'glyph.multi-native-packet.v1','bytes':len(packet),'fingerprint_hex':l.sha.hex(),'assertions_in_packet':False}))
            return 0
        else:
            t=time.perf_counter();s=MultiResidentSession(p,x.runtime,runtime_sha256=x.runtime_sha256);load=(time.perf_counter()-t)*1000
            if x.packet.stat().st_size>MAX_PACKET:raise ValueError('multi packet too large')
            t=time.perf_counter();packet=x.packet.read_bytes();hs=horizons(s.layout,packet)
            if is_full:
                batch_meta(p,spec)
                # Full scenario input is optional. If supplied, bind all
                # names/assertions to the packet by exact byte equality.
                if s.encoder.encode(spec['scenarios'])!=packet:raise ValueError('packet differs from provided scenarios')
            rows,nbytes=s.run_encoded(packet,hs);runtime=(time.perf_counter()-t)*1000
            if is_full:out=finish_batch(p,spec,rows,native_ms=runtime,packet_bytes=nbytes,mode='resident-cycle')
            else:out={'format':'glyph.multi-native-packet.results.v1','scenarios':[{'index':i,'ticks':h,**r} for i,(h,r) in enumerate(zip(hs,rows))],
                      'native_execution_ms':runtime,'packet_bytes':nbytes,'selected_executor':'resident-cycle','native_process_count':0}
            out.update(source_sha256=p.graph.source_sha256,function=p.function,fingerprint_hex=s.layout.sha.hex(),
                       prepare_ms=prep,resident_plan_load_ms=load,resident_runtime_sha256=s.artifact_pin,resident_work=s.last_stats,assertions_supplied=is_full)
        with x.output.open('x',encoding='utf-8') as f:json.dump(out,f,ensure_ascii=False,separators=(',',':'));f.write('\n')
        return 0 if out.get('all_pass',True) else 1
    except (OSError,ValueError,Unsupported) as e:
        print(f'glyph-multi-packet: {e}',file=__import__('sys').stderr);return 2
if __name__=='__main__':raise SystemExit(main())
