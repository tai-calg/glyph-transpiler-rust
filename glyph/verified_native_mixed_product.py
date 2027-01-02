"""Independent verifier for explicit native mixed independent product.
Checks deterministic source augmentation and every sub-proof, packet,
observation and assertion against original typed source.
"""
import hashlib,json,struct,tempfile
from pathlib import Path
from .compilation import CompilationPipeline
from .verified_hybrid import prepare_hybrid
from .verified_hybrid_native import run_hybrid
from .verified_native_region_product import verify as verify_region,project,FORMAT,RECONSTRUCTIBLE_FORMAT,canon,Bundle,digest,hexdigest
from .verified_native_island_verify import verify as verify_island
from .verified_multi_plan_cli import compile_plan
from .verified_native_multi_verify import split_artifact
from .verified_multi_native import encode_scenarios,decode
from .verified_multi_control import finish_batch
from .verified_cli_json import strict_json
from .compiler import FunctionDecl,ProductDecl,SumDecl
def require(b,m):
    if not b:raise ValueError(m)
def allocate(model):
    occupied={getattr(d,'name','')for d in model.program.declarations}
    occupied.update(v.name for d in model.program.declarations if isinstance(d,SumDecl)for v in d.variants)
    for i in range(1024):
        n=f'GlyphMix{i}';names=[n+'State',n+'Input',n+'Step',n+'StateArg',n+'InputArg']
        if not occupied.intersection(names):return names
    raise ValueError('wrapper naming budget')
def augment(source,model,plan,selected):
    # Existing prepare_hybrid has independently certified every original
    # top constructor and exact child field path/type. Project only these
    # whole components; no partial state, new-state wire or operation rewrite.
    S,I,F,s,x=allocate(model)
    decls={d.name:d for d in model.program.declarations if isinstance(d,(FunctionDecl,ProductDecl))}
    top=decls[plan.function];st=decls[top.params[0].ty.name];it=decls[top.params[1].ty.name]
    fields={f.name:f.ty.name for f in st.fields};inputs={f.name:f.ty.name for f in it.fields}
    chosen=[c for c in plan.components if c.field in selected]
    require(chosen and len(chosen)==len(selected),'subset field coverage')
    used={c.input_field for c in chosen}
    ro=[(c.field,fields[c.field])for c in chosen];ri=[(n,t)for n,t in inputs.items()if n in used]
    sig=lambda x:','.join(f'{n}:{t}'for n,t in x)
    body=','.join(f'{c.function}({s}.{c.field},{x}.{c.input_field})'for c in chosen)
    wrapper=f'\n*{S}({sig(ro)})\n*{I}({sig(ri)})\n>{F}({s}:{S},{x}:{I}):{S}\n  _ >> {S}({body})\n'
    return source+wrapper,F,used
def subconfig(cfg,selected,used,format):
    child=dict(format=format,components={n:v for n,v in cfg['components'].items()if n in selected},scenarios=[])
    for s in cfg['scenarios']:
        e=[]
        for v in s['events']:
            patch={n:z for n,z in v['set'].items()if n in used}
            if patch:e.append(dict(tick=v['tick'],set=patch))
        child['scenarios'].append(dict(name=s['name'],ticks=s['ticks'],initial_state={n:v for n,v in s['initial_state'].items()if n in selected},
             initial_input={n:v for n,v in s['initial_input'].items()if n in used},events=e,assertions={n:v for n,v in s['assertions'].items()if n in selected}))
    return child
def prepare(source,fn,cfg,*,prepared=None):
    require(cfg['format'] in (MIXED_FORMAT,MIXED_RECONSTRUCTIBLE_FORMAT),'original independent hybrid contract')
    if prepared is None:m=CompilationPipeline().compile_text(source).model;p=prepare_hybrid(m,fn,cfg['components'])
    else:m,p=prepared
    # Use same strict input/event validity and product expanded event budget.
    project(p,{**cfg,'format':FORMAT})
    numeric={c.field for c in p.components if c.backend=='region'}
    boolean={c.field for c in p.components if c.backend in ('finite','affine')}
    require(numeric and boolean and numeric|boolean=={c.field for c in p.components},'mixed subset')
    require(any(c.backend=='affine' for c in p.components),'multi engine requires affine child')
    return m,p,numeric,boolean

MIXED_FORMAT='glyph.verified-native-mixed-product.scenarios.v1'
MIXED_RECONSTRUCTIBLE_FORMAT='glyph.verified-native-mixed-product.reconstructible.scenarios.v1'
def normalized(s):
    r=json.loads(json.dumps(s))
    for a in r:
        a.pop('diagnostic',None)
        for o in a['observations'].values():o.setdefault('queries',{})
    return r

def verify(source,spec,function,artifacts,*,input_packet=None,input_packet_sha256=None):
    if type(source) is str:source=source.encode('ascii')
    if type(spec) is str:spec=spec.encode('ascii')
    require(type(source) is bytes and len(source)<=512*1024 and type(spec) is bytes and len(spec)<=64*1024*1024,'mixed source/spec budget')
    raw=source.decode('ascii');cfg=strict_json(spec.decode('ascii'))
    from .verified_native_mixed_product_typed import FORMAT as TYPED_FORMAT,decode_mixed_typed_input
    typed=cfg['format']==TYPED_FORMAT
    require(typed==(input_packet is not None) and typed==(input_packet_sha256 is not None),'typed mixed trusted packet required only for typed contract')
    prepared=None
    if typed:
        m=CompilationPipeline().compile_text(raw).model;p=prepare_hybrid(m,function,cfg['components'])
        cfg=decode_mixed_typed_input(source,spec,function,p,cfg,input_packet,input_packet_sha256)
        prepared=(m,p)
    model,p,numeric,boolean=prepare(raw,function,cfg,prepared=prepared);compact=cfg['format']==MIXED_RECONSTRUCTIBLE_FORMAT
    cm=[dict(field=c.field,input_field=c.input_field,function=c.function,backend=c.backend,queries=list(c.queries))for c in p.components]
    meta=dict(function=function,component_map=cm);sp=digest(source);cp=digest(spec)
    require(set(artifacts)=={'plan','packet','result','certificate','report'},'mixed artifacts')
    a=Bundle(artifacts['plan'],b'GLYMXPL1',sp,cp);b=Bundle(artifacts['packet'],b'GLYMXTH1' if typed else (b'GLYMXPH1' if compact else b'GLYMXPK1'),sp,cp);c=Bundle(artifacts['result'],b'GLYMXRS1',sp,cp)
    require(a.n==b.n==c.n==2 and a.read()==canon(meta).encode('ascii'),'mixed top proof mapping')
    if typed:require(b.read()==digest(input_packet),'mixed root packet pin')
    rows=[dict(name=s['name'],ticks=s['ticks'],last_state={},observations={},assertions={})for s in cfg['scenarios']]
    all_pass=True;charge=0;subproofs=[]
    for selected,format in [(numeric,RECONSTRUCTIBLE_FORMAT if compact else FORMAT),(boolean,'glyph.verified-multi-control.scenarios.v1')]:
        aug,fn,used=augment(raw,model,p,selected);child=subconfig(cfg,selected,used,format);child_raw=canon(child).encode('ascii')
        aug_bytes=a.read();island=a.read();child_plan=a.read();child_cert=a.read()
        spec_bytes=b.read();child_packet=b.read();child_result=c.read();child_report=c.read()
        require(aug_bytes==aug.encode('ascii') and spec_bytes==(digest(child_raw) if compact else child_raw),'mixed deterministic projection differs')
        child_arts=dict(plan=child_plan,packet=child_packet,result=child_result,certificate=child_cert,report=child_report)
        rep=strict_json(child_report.decode('ascii'))
        if format in (FORMAT,RECONSTRUCTIBLE_FORMAT):
            require(not island,'mixed numeric subgroup island artifact')
            ev=verify_region(aug,child_raw,fn,child_arts);require(ev['verified'],'numeric group proof')
            cur_charge=rep['charged_work']
        else:
            ev=verify_island(aug,fn,child,island.decode('ascii'),child_plan);require(ev['verified'],'multi group source proof')
            cert=strict_json(child_cert.decode('ascii'));fp=child_plan[8:40]
            require(cert['format']=='glyph.native-standalone-multi.v1' and cert['function']==fn and canon(cert['observation_contract'])==canon(child['components'])
                    and cert['source_sha256']==hexdigest(island) and cert['original_raw_sha256']==hexdigest(aug_bytes)
                    and cert['plan_sha256']==hexdigest(child_plan) and cert['fingerprint_hex']==fp.hex()
                    and cert['selected_declarations']==ev['selected_declarations'] and cert['island_binding']=='glyph.native-island.v1',
                    'multi group certificate binding')
            l,_,_=compile_plan(island.decode('ascii'),fn,child['components'],frontend='full')
            _,_,_,words,_=split_artifact(child_plan)
            root_rows=0;affine_modes=0;reused_rows=0;reused_modes=0;reused_actions=0
            finite_seen=set();affine_seen=set();wires_seen=set()
            for co in l.plan.roots:
                n=co.plan.state.size*co.plan.input.size;root_rows+=n
                if co.plan.function in finite_seen:reused_rows+=n
                finite_seen.add(co.plan.function)
            original={z.field:z for z in p.components}
            for co in l.plan.data:
                n=1<<len(co.plan.input.fields);affine_modes+=n
                if co.plan.function in affine_seen:reused_modes+=n
                affine_seen.add(co.plan.function)
                key=(co.plan.function,original[co.field].input_field)
                if key in wires_seen:reused_actions+=words[2]*words[4]
                wires_seen.add(key)
            work=cert.get('symbolic_nodes_evaluated')
            require(type(work) is int and 0<=work<=50000000,'multi proof diagnostic work')
            extra=dict(scope='explicit closed pure island only, excluded system/effect/temporal behavior not executed or proved',finite_table_rows=root_rows,
                exhaustive_affine_input_modes=affine_modes,symbolic_nodes_evaluated=work,reused_finite_rows=reused_rows,reused_affine_input_modes=reused_modes,
                reused_wire_action_rows=reused_actions,runtime_portfolio='exact-shared-affine'if reused_actions else'unchanged-baseline-affine')
            main=dict(format='glyph.native-standalone-multi.v1',function=fn,observation_contract=child['components'],source_sha256=hexdigest(island),
                original_raw_sha256=hexdigest(aug_bytes),plan_sha256=hexdigest(child_plan),fingerprint_hex=fp.hex(),selected_declarations=ev['selected_declarations'],island_binding='glyph.native-island.v1')
            require(canon(cert)==canon({**main,**extra}),'multi group certificate metadata')
            packet=encode_scenarios(l,child['scenarios'])
            expected_packet=fp+packet[32:]
            if compact:
                require(child_packet==digest(expected_packet),'multi group reconstructible packet digest');child_packet=expected_packet
            else:require(child_packet==expected_packet,'multi group exact packet')
            require(child_result[:32]==fp,'multi group result identity')
            h=[s['ticks']for s in child['scenarios']];decoded=decode(l,l.sha+child_result[32:],h)
            expected=finish_batch(l.plan,child,decoded)
            expect_rows=normalized(expected['scenarios'])
            rs=rep['diagnostics']['stats'];require(type(rs)is list and len(rs)==4 and all(type(x)is int and x>=0 for x in rs) and rs[0]==sum(h) and rs[0]==rs[1]+rs[2] and rs[3]>=rs[1],'multi group accounting')
            cur_charge=rs[3]
            expected_report=dict(format='glyph.native-direct.result.v1',route='finite-affine',all_pass=expected['all_pass'],verified_native_structure=True,diagnostics={'stats':rs},scenarios=expect_rows,packet_sha256=hexdigest(child_packet),result_sha256=hexdigest(child_result))
            require(canon(rep)==canon(expected_report),'multi group binary observations/assertions mismatch')
        charge+=cur_charge;require(charge<=200000000,'mixed aggregate charge')
        all_pass&=rep['all_pass'];require(len(rep['scenarios'])==len(rows),'mixed subgroup result size')
        for dest,row in zip(rows,rep['scenarios']):
            require((dest['name'],dest['ticks'])==(row['name'],row['ticks']),'mixed subgroup result identity')
            for k in ('last_state','observations','assertions'):
                require(set(row[k])==selected and not set(dest[k])&selected,'mixed subgroup result coverage')
                dest[k].update(row[k])
        subproofs.append(dict(format=format,function=fn,augmented_source_sha256=hexdigest(aug_bytes),plan_sha256=hexdigest(child_plan),charged_work=cur_charge))
    for z in(a,b,c):z.end()
    # Crucial: independent original full hybrid proof; not only rechecked
    # generated subgroup sources. This catches projection/state semantics.
    original={**cfg,'format':'glyph.verified-hybrid.scenarios.v1'}
    with tempfile.TemporaryDirectory()as t:ref=run_hybrid(p,original,Path(t),executor='reference')
    require(ref['all_pass'] is all_pass and canon(normalized(ref['scenarios']))==canon(rows),'mixed original source observation mismatch')
    report=dict(format='glyph.native-mixed-product.typed.result.v1' if typed else ('glyph.native-mixed-product.reconstructible.result.v1' if compact else 'glyph.native-mixed-product.result.v1'),original_source_sha256=sp.hex(),spec_sha256=cp.hex(),**meta,all_pass=all_pass,charged_work=charge,subproofs=subproofs,scenarios=rows)
    if typed:report['original_input_packet_sha256']=hexdigest(input_packet)
    require(artifacts['report']==(canon(report)+'\n').encode('ascii'),'mixed composed report mismatch')
    cert=dict(format='glyph.native-mixed-product.typed.certificate.v1' if typed else ('glyph.native-mixed-product.reconstructible.certificate.v1' if compact else 'glyph.native-mixed-product.certificate.v1'),source_sha256=sp.hex(),spec_sha256=cp.hex(),**meta,charged_work=charge,plan_sha256=hexdigest(artifacts['plan']),packet_sha256=hexdigest(artifacts['packet']),result_sha256=hexdigest(artifacts['result']),report_sha256=hexdigest(artifacts['report']),scope='pure independent numeric plus finite/GF(2) product; original spec required to reconstruct exact subgroup packets; deterministic subsource projection; not machine-code proof' if compact else 'pure independent numeric plus finite/GF(2) product; deterministic subsource projection; not machine-code proof')
    if typed:
        cert['original_input_packet_sha256']=hexdigest(input_packet)
        cert['scope']='pure independent numeric plus finite/GF(2) product; original metadata and trusted typed packet required to reconstruct exact subgroup packets; deterministic subsource projection; not machine-code proof'
    require(artifacts['certificate']==(canon(cert)+'\n').encode('ascii'),'mixed certificate mismatch')
    return dict(verified=True,original_reference=True,component_count=len(p.components),scenarios=len(rows),charged_work=charge,all_pass=all_pass)

def main(argv=None):
    import argparse,sys
    from .verified_aot_wire import bounded
    from .verified_region import Unsupported
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--source',type=Path,required=True);a.add_argument('--spec',type=Path,required=True);a.add_argument('--function',required=True);a.add_argument('--artifact-dir',type=Path,required=True);a.add_argument('--input-packet',type=Path);a.add_argument('--input-packet-sha256');x=a.parse_args(argv)
    try:
        arts={n:bounded(x.artifact_dir/n,64*1024*1024)for n in ('plan','packet','result','certificate','report')}
        print(json.dumps(verify(bounded(x.source,512*1024),bounded(x.spec,64*1024*1024),x.function,arts,input_packet=bounded(x.input_packet,64*1024*1024+4096) if x.input_packet is not None else None,input_packet_sha256=x.input_packet_sha256)));return 0
    except (ValueError,KeyError,TypeError,RuntimeError,Unsupported,OSError)as e:
        print('glyph-native-mixed-product-verify:',e,file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
