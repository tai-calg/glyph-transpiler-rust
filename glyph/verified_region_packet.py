"""Exact region input packet materialization without repeated domain scans.

Input domains are already certified finite Cartesian products. A mixed-radix
index is computed from validated fields; partial patches update only the
affected digit. All initial conditions, event order and types remain
strict. No source result or next-state assumption is cached.
"""
from itertools import islice,product
import struct
from .verified_region import valid_state,MAX_TICKS,MAX_EVENTS
from .verified_region_native import fingerprint,HEADER,IN,EVENT

class RegionInputEncoder:
    def __init__(self,p):
        self.p=p;self.fp=fingerprint(p);self.fields=p.fields
        self.names=tuple(f.name for f in self.fields)
        self.indices={f.name:i for i,f in enumerate(self.fields)}
        self.domains=tuple(f.values for f in self.fields)
        if tuple(product(*self.domains))!=p.inputs:raise ValueError('resident finite input order')
        self.maps=tuple({x:i for i,x in enumerate(f.values)} for f in self.fields)
        self.bool_fields=tuple(f.type_name=='B' for f in self.fields)
        self.all_bool=all(self.bool_fields)
        self.radices=tuple(len(x) for x in self.domains)
        stride=1;weights=[]
        for n in reversed(self.radices):weights.append(stride);stride*=n
        self.weights=tuple(reversed(weights))
        self.state_struct=struct.Struct('<HH'+'Q'*len(p.maxima))
    def digit(self,j,v):
        if self.bool_fields[j]:
            if type(v) is not bool:raise ValueError('invalid finite input digit')
            return int(v)
        if type(v) is not str:raise ValueError('invalid finite input digit')
        try:return self.maps[j][v]
        except KeyError:raise ValueError('invalid finite input digit') from None
    def full_digits(self,v):
        if type(v) is not dict or len(v)!=len(self.names):raise ValueError('invalid finite input fields')
        try:
            return [self.digit(j,v[name]) for j,name in enumerate(self.names)]
        except KeyError:raise ValueError('invalid finite input fields') from None
    def index(self,digits):
        index=0
        for dig,r in zip(digits,self.radices):index=index*r+dig
        return index
    def full_index(self,v):
        if type(v) is not dict or len(v)!=len(self.names):raise ValueError('invalid finite input fields')
        if self.all_bool:
            k=0
            try:
                for name in self.names:
                    z=v[name]
                    if type(z) is not bool:raise ValueError('invalid finite input digit')
                    k=(k<<1)|z
            except KeyError:raise ValueError('invalid finite input fields') from None
            return k
        return self.index(self.full_digits(v))
    def begin(self,mode,counters,ticks,count,iv):
        if type(ticks) is not int or not 0<=ticks<=MAX_TICKS:raise ValueError('invalid horizon')
        if not 0<=count<=MAX_EVENTS:raise ValueError('event budget')
        m,x=valid_state(self.p,mode,counters)
        pos=HEADER.size+self.state_struct.size
        out=bytearray(pos+count*EVENT.size)
        HEADER.pack_into(out,0,IN,self.fp,ticks,count)
        self.state_struct.pack_into(out,HEADER.size,m,iv,*x)
        return out,pos
    def encode_periodic_case(self,initial,spans,repeats):
        # Shared strict JSON-to-wire contract for glyph-sim and packet CLI.
        names=(self.p.mode_name,*self.p.counter_names)
        if type(initial) is not dict or set(initial)!=set(names):raise ValueError('initial state fields')
        if type(spans) is not list or not 1<=len(spans)<=64:raise ValueError('periodic spans')
        if any(type(z) is not dict or set(z)!={'duration','input'} for z in spans):raise ValueError('periodic span fields')
        return self.encode_periodic(initial[self.p.mode_name],{k:initial[k] for k in self.p.counter_names},
                                    [(z['duration'],z['input']) for z in spans],repeats)
    def encode_periodic(self,mode,counters,spans,repeats):
        # Explicit repeated-input contract, not lossy inference.
        values=list(islice(spans,65))
        if type(repeats) is not int or repeats<=0 or not 1<=len(values)<=64:
            raise ValueError('periodic dimensions')
        durations=[];indices=[]
        for d,v in values:
            if type(d) is not int or not 1<=d<=MAX_TICKS:raise ValueError('periodic duration')
            durations.append(d);indices.append(self.full_index(v))
        ticks=sum(durations)*repeats
        if ticks>MAX_TICKS:raise ValueError('periodic horizon')
        m,x=valid_state(self.p,mode,counters)
        out=HEADER.pack(b'GLYMRPT1',self.fp,ticks,len(values))+self.state_struct.pack(m,indices[0],*x)+struct.pack('<Q',repeats)
        return out+b''.join(EVENT.pack(d,v) for d,v in zip(durations,indices))

    def encode_full(self,mode,counters,input_,ticks,events):
        ev=list(islice(events,MAX_EVENTS+1))
        out,pos=self.begin(mode,counters,ticks,len(ev),self.full_index(input_))
        last=-1
        for t,v in ev:
            if type(t) is not int or not last<t<ticks:raise ValueError('event order')
            EVENT.pack_into(out,pos,t,self.full_index(v));pos+=EVENT.size;last=t
        return bytes(out)
    def encode_patches(self,mode,counters,input_,ticks,events):
        if type(events) is not list:raise ValueError('event list required')
        digits=self.full_digits(input_);iv=self.index(digits)
        out,pos=self.begin(mode,counters,ticks,len(events),iv)
        last=-1
        for e in events:
            if type(e) is not dict or len(e)!=2 or 'tick' not in e or 'set' not in e:raise ValueError('invalid event fields')
            t,patch=e['tick'],e['set']
            if type(t) is not int or not last<t<ticks:raise ValueError('event order')
            if type(patch) is not dict or not patch:raise ValueError('unknown or empty input patch')
            for k,v in patch.items():
                try:j=self.indices[k]
                except KeyError:raise ValueError('unknown or empty input patch') from None
                new=self.digit(j,v);iv+=(new-digits[j])*self.weights[j];digits[j]=new
            EVENT.pack_into(out,pos,t,iv);pos+=EVENT.size;last=t
        return bytes(out)
