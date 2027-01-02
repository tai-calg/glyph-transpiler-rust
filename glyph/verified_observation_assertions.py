"""Shared lightweight typed observation assertion checks."""
def fields(x,names):
    if type(x) is not dict or set(x)!=set(names):raise ValueError('invalid fields')


def region_assertions(p,assertions,measured):
    checks=[];used=set()
    if type(assertions) is not list or len(assertions)>128:raise ValueError('assertion budget')
    for a in assertions:
        if type(a) is not dict or type(a.get('name')) is not str or not a['name'] or a['name'] in used:raise ValueError('assertion identity')
        used.add(a['name']);kind=a.get('kind')
        if kind in ('never','eventually'):
            fields(a,['name','kind','mode'])
            if a['mode'] not in p.modes:raise ValueError('unknown mode')
            count=measured['counts'][a['mode']];first=measured['first_tick'][a['mode']];passed=(count==0 if kind=='never' else count>0)
            checks.append({**a,'passed':passed,'count':count,'first_tick':first})
        elif kind in ('query_never','query_eventually'):
            fields(a,['name','kind','query'])
            obs=measured.get('queries',{})
            if type(a['query']) is not str or a['query'] not in obs:raise ValueError('unknown query')
            value=obs[a['query']];passed=(value['count']==0 if kind=='query_never' else value['count']>0)
            checks.append({**a,'passed':passed,**value})
        elif kind=='final':
            fields(a,['name','kind','field','value'])
            field=a['field']
            if type(field) is not str or field not in measured['last_state']:raise ValueError('unknown state field')
            if field==p.mode_name:
                if a['value'] not in p.modes:raise ValueError('invalid enum assertion')
            elif type(a['value']) is not int or not 0<=a['value']<=p.maxima[p.counter_names.index(field)]:raise ValueError('invalid counter assertion')
            passed=measured['last_state'][field]==a['value'];checks.append({**a,'passed':passed,'observed':measured['last_state'][field]})
        else:raise ValueError('unsupported assertion')
    return checks


def finite_assertions(p,assertions,obs):
    names=[n for n,_ in p.state.fields];types=dict(p.state.fields)
    checks=[];used=set()
    if type(assertions) is not list or len(assertions)>128:raise ValueError('assertion budget')
    for a in assertions:
        if type(a) is dict and a.get('kind') in ('query_never','query_eventually'):
            fields(a,['name','kind','query']);name_=a['name'];kind=a['kind'];q=a['query']
            if type(name_) is not str or not name_ or name_ in used or type(q) is not str or q not in obs.get('queries',{}):raise ValueError('invalid pair assertion')
            used.add(name_);value=obs['queries'][q];passed=(value['count']==0 if kind=='query_never' else value['count']>0)
            checks.append({**a,'passed':passed,**value});continue
        fields(a,['name','kind','field','value']);name_=a['name'];field=a['field'];kind=a['kind']
        if type(name_) is not str or not name_ or name_ in used or type(field) is not str or field not in types or type(kind) is not str or kind not in ('never','eventually','final'):raise ValueError('finite assertion')
        used.add(name_);ty=types[field];v=ty.value(a['value']);digit=ty.domain().index(v);j=names.index(field)
        if kind=='final':passed=obs['last_state'][field]==v;check={**a,'passed':passed,'observed':obs['last_state'][field]}
        else:
            count,first=obs['counts'][j][digit],obs['first_tick'][j][digit];passed=count==0 if kind=='never' else count>0
            check={**a,'passed':passed,'count':count,'first_tick':first}
        checks.append(check)
    return checks


def validate_affine_assertions(p,assertions):
    names={k for k,_ in p.state.fields};qnames={q.name for q in p.queries}
    if type(assertions) is not list or len(assertions)>128:raise ValueError('assertion budget')
    used=set()
    for a in assertions:
        if type(a) is not dict or type(a.get('name')) is not str or not a['name'] or a['name'] in used:raise ValueError('assertion name')
        used.add(a['name']);kind=a.get('kind')
        if kind in ('query_never','query_eventually','query_always'):
            fields(a,['name','kind','query'])
            if type(a['query']) is not str or a['query'] not in qnames:raise ValueError('unknown parity query')
        elif kind=='final':
            fields(a,['name','kind','field','value'])
            if type(a['field']) is not str or a['field'] not in names or type(a['value']) is not bool:raise ValueError('invalid final Boolean assertion')
        else:raise ValueError('affine assertions: query_never, query_eventually, query_always, final')


def affine_assertions(p,assertions,measured):
    validate_affine_assertions(p,assertions)
    checks=[]
    for a in assertions:
        kind=a['kind']
        if kind=='final':
            value=measured['last_state'][a['field']];passed=value==a['value'];extra={'observed':value}
        else:
            extra=measured['queries'][a['query']]
            passed=(extra['first_hit'] is None if kind=='query_never' else extra['first_hit'] is not None if kind=='query_eventually' else extra['first_miss'] is None)
        checks.append({**a,'passed':passed,**extra})
    return checks

