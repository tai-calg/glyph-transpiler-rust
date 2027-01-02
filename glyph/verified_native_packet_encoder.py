"""Create the exact native packet from app-native typed input and prepared schema.

No source reparse or scenario execution is needed by the sender. The
prepared native runtime still validates every received byte and assertion.
Only supported source-derived schemas are accepted; use a trusted handle.
"""
import hashlib,json,struct

def _keys(x,keys):
    if type(x) is not dict or x.keys()!=set(keys):raise ValueError('typed field shape')
def _u(x,maxv):
    if type(x) is not int or not 0<=x<=maxv:raise ValueError('unsigned value bound')
    return x
def _digit(v,domain):
    for i,d in enumerate(domain):
        if type(v) is type(d) and v==d:return i
    raise ValueError('typed input domain')
def _index(fields,value):
    _keys(value,(f['name'] for f in fields));idx=0
    for f in fields:idx=idx*len(f['domain'])+_digit(value[f['name']],f['domain'])
    return idx
def _patch(fields,current,patch):
    if type(patch) is not dict or not patch:raise ValueError('nonempty input patch required')
    domains={f['name']:f['domain'] for f in fields}
    for k,v in patch.items():
        if k not in domains:raise ValueError('unknown input field')
        _digit(v,domains[k]);current[k]=v
def _horizon(s,periodic):
    if periodic:
        _keys(s,('name','initial_state','spans','repeats','assertions'))
        spans=s['spans'];rep=_u(s['repeats'],100_000_000)
        if not rep or type(spans) is not list or not 1<=len(spans)<=64:raise ValueError('periodic dimensions')
        total=0
        for p in spans:
            _keys(p,('duration','input'));d=_u(p['duration'],100_000_000)
            if not d:raise ValueError('zero duration')
            total+=d
        return _u(total*rep,100_000_000)
    _keys(s,('name','ticks','initial_state','initial_input','events','assertions'))
    return _u(s['ticks'],100_000_000)

class NativePacketEncoder:
    def __init__(self,schema):
        if type(schema) in (bytes,str):schema=json.loads(schema)
        if type(schema) is not dict or schema.get('format')!='glyph.native-direct.packet-schema.v1':raise ValueError('native prepared schema required')
        self.s=json.loads(json.dumps(schema))
        self.fp=bytes.fromhex(self.s['fingerprint_hex'])
        if len(self.fp)!=32:raise ValueError('fingerprint length')
        self.contract=self.s['contract'];self.format=self.contract['format']
        self.multi=self.format=='glyph.verified-multi-control.scenarios.v1'
        self.periodic=self.format=='glyph.verified-region.periodic.v1'
        if not (self.multi or self.periodic or self.format=='glyph.verified-region.scenarios.v1'):raise ValueError('unsupported wire format')
        if self.multi:
            self.inputs={x['field']:x['fields'] for x in self.s['input_products']}
            self.roots=self.s['roots'];self.children=self.s['affine_children'];self.ext=self.s['external_bits'];self.eb=self.s['external_bytes']
            self.shape=tuple((k,tuple(f['name'] for f in fields)) for k,fields in self.inputs.items())
            self.domains={k:{f['name']:{(type(v),v):i for i,v in enumerate(f['domain'])} for f in fields} for k,fields in self.inputs.items()}
            self.order={k:tuple((f['name'],len(f['domain'])) for f in fields) for k,fields in self.inputs.items()}
            self.memo={}
        else:self.fields=self.s['input_fields']

    def _snapshot(self,value):
        _keys(value,self.inputs)
        for k,f in self.inputs.items():_index(f,value[k])
        roots=bytes(_index(r['input_fields'],value[r['input_field']]) for r in self.roots)
        ext=sum(int(value[k][f])<<i for i,(k,f) in enumerate(self.ext))
        return roots+ext.to_bytes(self.eb,'little')

    def _fast_snapshot(self,value):
        key=tuple(value[k][f] for k,fields in self.shape for f in fields)
        hit=self.memo.get(key)
        if hit is not None:return hit
        ids={}
        for k,fields in self.order.items():
            idx=0
            for f,radix in fields:idx=idx*radix+self.domains[k][f][(type(value[k][f]),value[k][f])]
            ids[k]=idx
        roots=bytes(ids[r['input_field']] for r in self.roots)
        ext=sum(int(value[k][f])<<i for i,(k,f) in enumerate(self.ext))
        packed=roots+ext.to_bytes(self.eb,'little')
        if len(self.memo)<4096:self.memo[key]=packed
        return packed

    def _multi_record(self,s,t,events):
        state=s['initial_state'];_keys(state,[r['field'] for r in self.roots]+[d['field'] for d in self.children])
        out=bytearray(struct.pack('<QQ',t,len(events)))
        out.extend(bytes(_index(r['state_fields'],state[r['field']]) for r in self.roots))
        for d in self.children:
            x=state[d['field']];fields=d['state_bits'];_keys(x,fields)
            if any(type(x[k]) is not bool for k in fields):raise ValueError('affine state Boolean')
            out.extend(struct.pack('<Q',sum(int(x[k])<<i for i,k in enumerate(fields))))
        initial=self._snapshot(s['initial_input']);cur={k:dict(v) for k,v in s['initial_input'].items()}
        out.extend(initial);prev=-1
        for e in events:
            _keys(e,('tick','set'));tick=_u(e['tick'],100_000_000)
            if not prev<tick<t:raise ValueError('event order')
            patch=e['set']
            if type(patch) is not dict or not patch:raise ValueError('nonempty input patch required')
            for k,v in patch.items():
                if k not in self.inputs:raise ValueError('unknown input product')
                if type(v) is not dict or not v:raise ValueError('nonempty input patch required')
                domains=self.domains[k]
                for f,x in v.items():
                    if f not in domains or type(x) not in (bool,str) or (type(x),x) not in domains[f]:raise ValueError('typed input domain')
                    cur[k][f]=x
            out.extend(struct.pack('<I',tick));out.extend(self._fast_snapshot(cur));prev=tick
        return out

    def _region_record(self,s,t,events):
        schema=self.s;values=s['initial_state'];mode=schema['mode_field'];counters=schema['counters']
        _keys(values,[mode]+[x['name'] for x in counters])
        md=_digit(values[mode],schema['modes']);x=[_u(values[c['name']],c['maximum']) for c in counters]
        if self.periodic:iv=_index(self.fields,s['spans'][0]['input'])
        else:iv=_index(self.fields,s['initial_input'])
        out=bytearray((b'GLYMRPT1' if self.periodic else b'GLYMREG1')+self.fp+struct.pack('<QQHH',t,len(events),md,iv))
        for v in x:out.extend(struct.pack('<Q',v))
        if self.periodic:
            out.extend(struct.pack('<Q',s['repeats']))
            for p in events:out.extend(struct.pack('<QH',p['duration'],_index(self.fields,p['input'])))
        else:
            cur=dict(s['initial_input']);prev=-1
            for e in events:
                _keys(e,('tick','set'));tick=_u(e['tick'],100_000_000)
                if not prev<tick<t:raise ValueError('event order')
                _patch(self.fields,cur,e['set']);out.extend(struct.pack('<QH',tick,_index(self.fields,cur)));prev=tick
        return out

    def encode(self,scenarios):
        """Return metadata bytes, exact packet bytes, SHA-256. Input is already
        available as Python application objects, not a JSON string."""
        if type(scenarios) is not list or not 1<=len(scenarios)<=256:raise ValueError('scenario count')
        out=bytearray((b'' if self.multi else b'GLYMBAI1')+self.fp+struct.pack('<Q',len(scenarios)))
        names=set();meta=[];total=0
        for s in scenarios:
            t=_horizon(s,self.periodic);name=s['name']
            if type(name) is not str or not name or name in names:raise ValueError('scenario identity')
            names.add(name);meta.append(dict(name=name,ticks=t,assertions=s['assertions']))
            events=s['spans'] if self.periodic else s['events']
            if type(events) is not list or len(events)>(64 if self.periodic else 100_000):raise ValueError('event count')
            if not self.periodic:
                total+=len(events)
                if total>200_000:raise ValueError('batch event count')
            record=self._multi_record(s,t,events) if self.multi else self._region_record(s,t,events)
            if not self.multi:out.extend(struct.pack('<Q',len(record)))
            out.extend(record)
            if len(out)>(4_000_000 if self.multi else 64*1024*1024+4096):raise ValueError('packet byte budget')
        packet=bytes(out)
        side=json.dumps(dict(format='glyph.verified-native-packet.scenarios.v1',contract=self.contract,scenarios=meta),separators=(',',':'),allow_nan=False).encode()
        return side,packet,hashlib.sha256(packet).hexdigest()
