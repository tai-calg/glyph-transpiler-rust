"""Independent verification of the explicit native region product bundle.

Reconstruct the original typed product structure, exact projected child
scenario bytes, each complete bound source proof, packet, every observation
and assertion. This is deliberately a source/observation proof, not a
machine-code proof or a verifier of measured performance.
"""
import argparse
import hashlib
import json
import struct
import sys
from collections import defaultdict
from pathlib import Path
from .compilation import CompilationPipeline
from .verified_hybrid import prepare_hybrid
from .verified_native_island_verify import verify as verify_island
from .verified_region import MAX_TICKS, MAX_EVENTS, observe, Unsupported
from .verified_region_packet import RegionInputEncoder
from .verified_region_native import encode_batch, decode_batch, fingerprint
from .verified_observation_assertions import fields, region_assertions
from .verified_cli_json import strict_json
from .verified_aot_wire import bounded

FORMAT='glyph.verified-native-region-product.scenarios.v1'
RECONSTRUCTIBLE_FORMAT='glyph.verified-native-region-product.reconstructible.scenarios.v1'
MAX_BUNDLE=64*1024*1024
def canon(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False,ensure_ascii=True)
def digest(x):return hashlib.sha256(x).digest()
def hexdigest(x):return digest(x).hex()
def demand(ok,msg):
    if not ok:raise ValueError(msg)
def project(plan,cfg):
    fields(cfg,['format','components','scenarios'])
    demand(cfg['format'] in (FORMAT,RECONSTRUCTIBLE_FORMAT) and type(cfg['scenarios']) is list and 1<=len(cfg['scenarios'])<=256,'hybrid scenarios')
    demand(canon(cfg['components'])==canon({c.field:{'backend':c.backend,'queries':c.queries} for c in plan.components}),'contract changed')
    ns=[c.field for c in plan.components];routes=defaultdict(list)
    for c in plan.components:routes[c.input_field].append(c.field)
    data={n:[] for n in ns};seen=set();total=0;expanded=0
    for i,s in enumerate(cfg['scenarios']):
        fields(s,['name','ticks','initial_state','initial_input','events','assertions'])
        name=s['name'];ticks=s['ticks']
        demand(type(name) is str and name and name not in seen and type(ticks) is int and 0<=ticks<=MAX_TICKS,'scenario identity/horizon');seen.add(name)
        fields(s['initial_state'],ns);fields(s['initial_input'],plan.input_fields);fields(s['assertions'],ns)
        demand(all(type(v) is dict for v in s['initial_input'].values()),'input shape')
        demand(type(s['events']) is list and len(s['events'])<=MAX_EVENTS,'event budget')
        total+=len(s['events']);demand(total<=200000,'total event budget')
        last=-1;events={n:[] for n in ns}
        for e in s['events']:
            fields(e,['tick','set']);tick=e['tick'];p=e['set']
            demand(type(tick) is int and last<tick<ticks and type(p) is dict and bool(p) and set(p)<=routes.keys(),'event order/shape')
            last=tick
            for f,v in p.items():
                demand(type(v) is dict and bool(v) and set(v)<=s['initial_input'][f].keys(),'event patch')
                expanded+=len(routes[f]);demand(expanded<=200000,'product expanded event budget')
                for n in routes[f]:events[n].append({'tick':tick,'set':v})
        for j,c in enumerate(plan.components):
            data[c.field].append(dict(name=f'c{j}r{i}',ticks=ticks,initial_state=s['initial_state'][c.field],initial_input=s['initial_input'][c.input_field],events=events[c.field],assertions=s['assertions'][c.field]))
    return data

class Bundle:
    def __init__(self,b,magic,source_pin,spec_pin):
        demand(type(b) is bytes and 80<=len(b)<=MAX_BUNDLE,'product bundle size')
        demand(b[:8]==magic and b[8:40]==source_pin and b[40:72]==spec_pin,'product bundle source/spec binding')
        self.b=b;self.n=struct.unpack_from('<Q',b,72)[0];self.pos=80
        demand(1<=self.n<=16,'product batch count')
    def read(self):
        demand(self.pos+8<=len(self.b),'truncated product length')
        n=struct.unpack_from('<Q',self.b,self.pos)[0];self.pos+=8
        demand(n<=len(self.b)-self.pos,'truncated product artifact')
        v=self.b[self.pos:self.pos+n];self.pos+=n;return v
    def end(self):demand(self.pos==len(self.b),'trailing product bundle bytes')

def rebinding(raw,magic,item_magic,old,new,n):
    # Existing native and Python plan identities differ. Verify, then
    # replace ONLY identity bytes in each separately framed child packet.
    demand(len(raw)>=48 and raw[:8]==magic and raw[8:40]==old and struct.unpack_from('<Q',raw,40)[0]==n,'child batch identity')
    out=bytearray(raw);out[8:40]=new;pos=48
    for _ in range(n):
        demand(pos+8<=len(raw),'truncated child length')
        l=struct.unpack_from('<Q',raw,pos)[0];pos+=8
        demand(l>=40 and l<=len(raw)-pos and raw[pos:pos+8]==item_magic and raw[pos+8:pos+40]==old,'child record identity')
        out[pos+8:pos+40]=new;pos+=l
    demand(pos==len(raw),'child trailing bytes');return bytes(out)

def verify(source,spec,function,artifacts,*,input_packet=None,input_packet_sha256=None):
    """Verify every child observation against independent region observers."""
    if type(source) is str:source=source.encode('ascii')
    if type(spec) is str:spec=spec.encode('ascii')
    demand(type(source) is bytes and len(source)<=512*1024 and type(spec) is bytes and len(spec)<=MAX_BUNDLE,'product source/spec size')
    demand(type(function) is str and 0<len(function)<=512,'function identity')
    cfg=strict_json(spec.decode('ascii'))
    from .verified_native_region_product_typed import FORMAT as TYPED_FORMAT,decode_typed_input
    demand(type(cfg) is dict and cfg.get('format') in (FORMAT,RECONSTRUCTIBLE_FORMAT,TYPED_FORMAT),'product config')
    typed=cfg['format']==TYPED_FORMAT
    reconstructible=typed or cfg['format']==RECONSTRUCTIBLE_FORMAT
    demand(typed==(input_packet is not None) and typed==(input_packet_sha256 is not None),'typed packet arguments required only for typed format')
    # The original source and exact original spec are required in both formats.
    # In the reconstructible format the transport contains only each packet's
    # digest; the verifier generates the packet from the independently proved
    # projection and compares the digest before checking the child observations.
    source_text=source.decode('ascii');model=CompilationPipeline().compile_text(source_text).model
    plan=prepare_hybrid(model,function,cfg['components'])
    demand(all(c.backend=='region' for c in plan.components),'product region children only')
    component_map=[dict(field=c.field,input_field=c.input_field,function=c.function,backend=c.backend,queries=list(c.queries)) for c in plan.components]
    if typed:cfg=decode_typed_input(source,spec,function,plan,cfg,input_packet,input_packet_sha256)
    data=project(plan,cfg)
    groups=defaultdict(list)
    # Native traversal is scenario-major, then original component order.
    for i in range(len(cfg['scenarios'])):
        for j,c in enumerate(plan.components):
            groups[(c.function,canon(c.queries))].append((j,i,data[c.field][i]))
    source_pin,spec_pin=digest(source),digest(spec)
    demand(set(artifacts)=={'plan','packet','result','certificate','report'},'product artifacts')
    a=Bundle(artifacts['plan'],b'GLYPRPL1',source_pin,spec_pin)
    b=Bundle(artifacts['packet'],b'GLYPRTH1' if typed else (b'GLYPRPH1' if reconstructible else b'GLYPRPK1'),source_pin,spec_pin)
    if typed:demand(b.read()==digest(input_packet),'typed product root packet digest')
    c=Bundle(artifacts['result'],b'GLYPRRS1',source_pin,spec_pin)
    demand(a.n==len(groups) and b.n==c.n and a.n<=b.n,'product bundle count mismatch')
    meta=dict(function=function,component_map=component_map)
    demand(a.read()==canon(meta).encode('ascii'),'independent top product mapping')
    rows=[dict(name=s['name'],ticks=s['ticks'],last_state={},observations={},assertions={}) for s in cfg['scenarios']]
    child_plans=[];total_batches=0;proof_groups=0;charged=0;all_pass=True
    for (fn,qs),items in sorted(groups.items()):
        batches=[];chunk=[];events=0
        for item in items:
            n=len(item[2]['events'])
            if chunk and (len(chunk)>=256 or events+n>200000):batches.append(chunk);chunk=[];events=0
            chunk.append(item);events+=n
        if chunk:batches.append(chunk)
        island=a.read();native_plan=a.read();cert_raw=a.read();proof_groups+=1
        for batch_index,batch in enumerate(batches):
            total_batches+=1;demand(total_batches<=b.n,'extra expected child batch')
            child=dict(format='glyph.verified-region.scenarios.v1',queries=json.loads(qs),scenarios=[v[2] for v in batch])
            if reconstructible:
                packet_digest=b.read();demand(len(packet_digest)==32,'reconstructible child packet digest size')
            else:
                child_spec=b.read();native_packet=b.read()
                demand(child_spec==canon(child).encode('ascii'),'child scenario projection differs')
            native_result=c.read();child_report=c.read()
            if batch_index==0:
                v=verify_island(source_text,fn,child,island.decode('ascii'),native_plan)
                demand(v['verified'],'independent child source proof')
                p=plan.components[batch[0][0]].plan
                cert=strict_json(cert_raw.decode('ascii'))
                feasible=sum(a.clause>=0 for iv in p.table for mode in iv for a in mode)
                cells=sum(len(mode) for iv in p.table for mode in iv)
                expected_cert=dict(format='glyph.native-standalone-region.v1',function=fn,queries=json.loads(qs),
                    feasible_cells=feasible,empty_cells=cells-feasible,
                    scope='explicit closed pure island only, excluded system/effect/temporal behavior not executed or proved',
                    source_sha256=hexdigest(island),plan_sha256=hexdigest(native_plan),fingerprint_hex=native_plan[8:40].hex(),
                    original_raw_sha256=source_pin.hex(),selected_declarations=v['selected_declarations'],island_binding='glyph.native-island.v1')
                demand(canon(cert)==canon(expected_cert),'child certificate binding')
            p=plan.components[batch[0][0]].plan
            enc=RegionInputEncoder(p)
            pk_items=[];h=[]
            for _,_,s in batch:
                initial=s['initial_state'];counters={k:initial[k] for k in p.counter_names}
                fields(initial,(p.mode_name,*p.counter_names))
                pk_items.append(enc.encode_patches(initial[p.mode_name],counters,s['initial_input'],s['ticks'],s['events']))
                h.append(s['ticks'])
            py_fp=fingerprint(p);native_fp=native_plan[8:40]
            expected_packet=rebinding(encode_batch(p,pk_items),b'GLYMBAI1',b'GLYMREG1',py_fp,native_fp,len(batch))
            if reconstructible:
                demand(digest(expected_packet)==packet_digest,'reconstructible child packet digest differs')
                native_packet=expected_packet
            else:demand(expected_packet==native_packet,'child packet differs')
            decoded=decode_batch(p,rebinding(native_result,b'GLYMBAO1',b'GLYMRES1',native_fp,py_fp,len(batch)),h)
            report=strict_json(child_report.decode('ascii'));demand(report['format']=='glyph.native-direct.result.v1' and report['verified_native_structure'] is True and report['packet_sha256']==hexdigest(native_packet) and report['result_sha256']==hexdigest(native_result),'child result report identity')
            stats=report['diagnostics']['stats']
            demand(type(stats) is list and len(stats)==7 and all(type(z) is int and z>=0 for z in stats) and stats[0]==sum(h) and stats[0]==sum(stats[1:5]),'child result accounting')
            charged+=stats[5];demand(charged<=200000000,'product aggregate work budget')
            expected_rows=[];child_pass=True
            for (j,i,s),o in zip(batch,decoded):
                o.setdefault('queries',{})
                initial=s['initial_state'];iv=s['initial_input'].copy();ev=[]
                for e in s['events']:
                    iv={**iv,**e['set']};ev.append((e['tick'],iv))
                ref=observe(p,initial[p.mode_name],{k:initial[k] for k in p.counter_names},s['initial_input'],s['ticks'],ev,engine='drift')
                ref.setdefault('queries',{});demand(canon(ref)==canon(o),'independent child observation mismatch')
                checks=region_assertions(p,s['assertions'],o);child_pass&=all(a['passed']for a in checks)
                expected_rows.append(dict(name=s['name'],ticks=s['ticks'],**o,assertions=checks))
                n=plan.components[j].field;dest=rows[i]
                demand(n not in dest['last_state'],'duplicate result')
                dest['last_state'][n]=o['last_state'];dest['observations'][n]={k:o[k] for k in ('counts','first_tick','queries')};dest['assertions'][n]=checks
            expected_report=dict(format='glyph.native-direct.result.v1',route='relational-region' if p.relations else 'unsigned-region',all_pass=child_pass,verified_native_structure=True,diagnostics={'stats':stats},scenarios=expected_rows,packet_sha256=hexdigest(native_packet),result_sha256=hexdigest(native_result))
            demand(canon(report)==canon(expected_report),'child result/assertion report mismatch')
            all_pass&=child_pass
            child_plans.append(dict(function=fn,queries=json.loads(qs),plan_sha256=hexdigest(native_plan),scenario_count=len(batch)))
    demand(total_batches==b.n and proof_groups==a.n,'unused child records')
    for bundle in (a,b,c):bundle.end()
    report=dict(format='glyph.native-region-product.typed.result.v1' if typed else ('glyph.native-region-product.reconstructible.result.v1' if reconstructible else 'glyph.native-region-product.result.v1'),original_source_sha256=source_pin.hex(),spec_sha256=spec_pin.hex(),**meta,all_pass=all_pass,native_proof_batches=total_batches,native_proof_groups=proof_groups,charged_work=charged,child_plans=child_plans,scenarios=rows)
    if typed:report['original_input_packet_sha256']=input_packet_sha256
    demand(artifacts['report']==(canon(report)+'\n').encode('ascii'),'composed result mismatch')
    cert=dict(format='glyph.native-region-product.typed.certificate.v1' if typed else ('glyph.native-region-product.reconstructible.certificate.v1' if reconstructible else 'glyph.native-region-product.certificate.v1'),source_sha256=source_pin.hex(),spec_sha256=spec_pin.hex(),**meta,native_proof_batches=total_batches,native_proof_groups=proof_groups,charged_work=charged,
              plan_sha256=hexdigest(artifacts['plan']),packet_sha256=hexdigest(artifacts['packet']),result_sha256=hexdigest(artifacts['result']),report_sha256=hexdigest(artifacts['report']),
              scope='pure independent numeric region product; original spec required to reconstruct exact packets; exact child source and observations; not machine-code proof' if reconstructible else 'pure independent numeric region product; exact child source and observations; not machine-code proof')
    if typed:
        cert['original_input_packet_sha256']=input_packet_sha256
        cert['scope']='pure independent numeric region product; original source, metadata and trusted typed input packet required to reconstruct exact packets; exact child source and observations; not machine-code proof'
    demand(artifacts['certificate']==(canon(cert)+'\n').encode('ascii'),'product certificate mismatch')
    return dict(format='glyph.native-region-product.independent-verification.v1',verified=True,reference_observations_checked=True,source_sha256=source_pin.hex(),spec_sha256=spec_pin.hex(),child_batches=total_batches,proof_groups=proof_groups,component_count=len(plan.components),scenario_count=len(rows),charged_work=charged,all_pass=all_pass)

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--source',type=Path,required=True);a.add_argument('--spec',type=Path,required=True);a.add_argument('--function',required=True);a.add_argument('--artifact-dir',type=Path,required=True)
    a.add_argument('--input-packet',type=Path);a.add_argument('--input-packet-sha256')
    x=a.parse_args(argv)
    try:
        arts={n:bounded(x.artifact_dir/n,MAX_BUNDLE) for n in ('plan','packet','result','certificate','report')}
        print(json.dumps(verify(bounded(x.source,512*1024),bounded(x.spec,MAX_BUNDLE),x.function,arts,input_packet=bounded(x.input_packet,MAX_BUNDLE+4096) if x.input_packet else None,input_packet_sha256=x.input_packet_sha256)));return 0
    except (ValueError,KeyError,TypeError,RuntimeError,Unsupported,OSError) as e:
        print('glyph-native-region-product-verify:',e,file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
