"""Strict shared JSON decoder for verified command-line paths."""
import json
def strict_json(s):
    def unique(pairs):
        d={}
        for k,v in pairs:
            if k in d:raise ValueError(f'duplicate JSON key {k}')
            d[k]=v
        return d
    return json.loads(s,object_pairs_hook=unique,parse_constant=lambda x:(_ for _ in ()).throw(ValueError('nonfinite JSON')))
