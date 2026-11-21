"""Execute the existing single-source self-name contract without model egress."""
from types import SimpleNamespace
from app.sql_agent.semantic_request import validate_semantics, valid_count_results
from app.sql_agent.catalog import require_pilot_data_access
from app.sql_agent.executor import CatalogIncidentSqlService
from app.sql_agent.formatter import prepared_display


def answer_name_request(request,snapshot,settings,executor,rid,cancel_event=None):
    if (request.issue or request.grouping or request.operation not in ('list','count')
            or request.operation=='count' and request.order_column
            or not any(p.operator in ('eq','prefix') for p in request.predicates)):
        return None
    if any(p.operator not in ('eq','prefix','in','=') for p in request.predicates):return None
    spec=snapshot.sources[request.entity]
    allowed={spec.get('semantic',{}).get('name_column'),spec.get('semantic',{}).get('title_column')}
    if any(p.column not in allowed for p in request.predicates if p.operator in ('eq','prefix')):return None
    service=CatalogIncidentSqlService(settings,snapshot,executor,rid,cancel_event=cancel_event)
    _,source,_=service._mapping(request.entity)
    qi=service._qi;params=[];clauses=[]
    for p in request.predicates:
        if p.operator=='in':
            clauses.append(qi(p.column)+' IN ('+','.join('?' for _ in p.values)+')');params.extend(p.values)
        else:
            clauses.append(qi(p.column)+(' LIKE ?' if p.operator=='prefix' else ' = ?'))
            params.append(p.values[0]+'%' if p.operator=='prefix' else p.values[0])
    count=request.operation=='count'
    columns=['total_count'] if count else list(dict.fromkeys(c for c in
        (spec['id_column'],spec.get('semantic',{}).get('name_column'),'StateCode','StatusCode') if c in spec['columns']))
    limit=1 if count else min(request.limit or 10,settings.sql_agent_max_rows)
    sql=('SELECT COUNT_BIG(*) AS [total_count]' if count else
         'SELECT TOP '+str(limit)+' '+', '.join(qi(c) for c in columns))+' FROM '+source+' WHERE '+' AND '.join(clauses)
    if not count:
        sql+=' ORDER BY '+(qi(request.order_column)+' DESC, ' if request.order_column else '')+qi(spec['id_column'])+(' DESC' if request.order_column else ' ASC')
    # Prove semantics on a temporary AST with typed bind values; only the
    # placeholder SQL goes to the existing validator/executor. No literal SQL
    # or parameter is sent to a provider or trace output.
    from sqlglot import parse_one,exp
    values=iter(params)
    def bind(node):
        if not isinstance(node,exp.Placeholder):return node
        value=next(values)
        return exp.Literal.number(value) if type(value) is int else exp.National(this=str(value))
    proof=parse_one(sql,read='tsql').transform(bind)
    sentinel=object()
    if next(values,sentinel) is not sentinel:raise ValueError('UNBOUND_PARAMETER')
    validate_semantics(proof.sql(dialect='tsql'),request,snapshot)
    rows,details=service._execute(sql,params,request.entity,limit)
    require_pilot_data_access(snapshot)
    if not isinstance(rows,list) or any(not isinstance(row,dict) or set(row)!=set(columns) for row in rows):
        raise ValueError('INVALID_PROJECTED_RESULT')
    if not valid_count_results([sql],[SimpleNamespace(columns=columns,rows=rows)],request):
        raise ValueError('INVALID_COUNT_RESULT')
    label=spec.get('semantic',{}).get('label_fa',request.entity)
    answer=(f'تعداد {label} مطابق فیلتر نام: {rows[0]["total_count"]}' if count else
            f'{len(rows)} {label} مطابق فیلتر نام نمایش داده شد.' if rows else 'رکوردی مطابق این نام و فیلترها پیدا نشد.')
    display=prepared_display(columns,rows,spec,{c:c for c in columns})
    return dict(answer=answer,kind='prepared_sql',sources=[],table=dict(columns=columns,rows=rows,**display),
        provider='system',model='template',meta={**details,'status':'done','intent':'DATA','request_id':rid,
            'answer_type':'count' if count else 'list','entity':request.entity,'template_id':'CATALOG_SELF_NAME',
            'response_source':'prepared_sql','sql_agent_invoked':False,'llm_calls':0,'data_reads':1,
            'context_projection':{c:c for c in columns if c in spec['columns']}})
