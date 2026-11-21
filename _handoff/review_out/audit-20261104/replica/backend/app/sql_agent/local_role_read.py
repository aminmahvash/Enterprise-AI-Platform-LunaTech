"""Bounded same-source owner display-name reads; no invented CRM relationship."""
import re
from app.core.text_normalization import normalize_text,original_span
from app.sql_agent.executor import CatalogIncidentSqlService
from app.sql_agent.formatter import prepared_display


def incident_role(question):
    q=normalize_text(question)
    m=re.fullmatch(r'\s*(?P<count>تعداد|شمارش|چندتا|چند تا|چنتا|چند)?\s*'
        r'(?:فهرست\s+)?(?:تیکت|کیس|incident)(?:\s*(?:های|ها))?'
        r'(?:\s+(?P<state>باز|فعال))?\s+(?P<role>مالک|مسئول|مشتری|شرکت)\s+'
        r'(?P<name>«[^»]+»|"[^"]+"|.+?)'
        r'(?:\s+(?:را\s+)?(?:نشان بده|نمایش بده|بشمار|بگو|داریم))?[؟?!.،, ]*',q)
    if not m:return None
    a,b=m.span('name')
    quoted=q[a] in '«"' and q[b-1] in '»"'
    if quoted:a,b=a+1,b-1
    elif set(q[a:b].split()) & set('با که بدون در از تا دارای وضعیت اولویت امروز دیروز هفته ماه سال باز فعال'.split()):return None
    name=original_span(question,a,b)
    if not name or len(name)>200 or any(ord(c)<32 for c in name):return None
    return dict(role=m['role'],name=name,count=bool(m['count']),open=bool(m['state']),role_span=m.span('role'))


def answer_owner(question,snapshot,settings,executor,rid,cancel_event=None,*,resolved_request=None):
    scope=resolved_request if resolved_request is not None else incident_role(question)
    if not scope or scope['role'] not in ('مالک','مسئول'):return None
    spec=snapshot.sources.get('incident',{})
    if not {'OwnerId','OwnerIdName','IncidentId'}<=set(spec.get('columns',())):return None
    service=CatalogIncidentSqlService(settings,snapshot,executor,rid,cancel_event=cancel_event)
    _,source,cols=service._mapping('incident')
    qi=service._qi
    if settings.sql_agent_max_rows<2:raise ValueError('OWNER_RESOLUTION_LIMIT')
    name=scope['name'];names=[name]
    stripped=re.sub(r'^(?:خانم|آقای|اقای)\s+','',name)
    if stripped!=name:names.append(stripped)
    owners,details=service._execute('SELECT DISTINCT TOP 2 [OwnerId] AS [owner_id], [OwnerIdName] AS [name] FROM '+source+
        ' WHERE [OwnerIdName] IN ('+','.join('?' for _ in names)+') AND [OwnerId] IS NOT NULL ORDER BY [OwnerId]',names,'incident',2)
    # A surname/honorific is not an identity. Offer bounded existing full
    # names for explicit confirmation, never silently pick one or count all.
    if not owners and (stripped!=name or len(name.split())==1):
        escaped=''.join('\\'+c if c in '\\%_[' else c for c in stripped)
        # Resolve only owners actually recorded on accessible tickets. OwnerId
        # is polymorphic; do not assume every owner is a SystemUser or JOIN a
        # team source that is outside this runtime's approved catalog.
        candidates,_=service._execute('SELECT DISTINCT TOP 3 [OwnerIdName] FROM '+source+
            " WHERE [OwnerId] IS NOT NULL AND ([OwnerIdName] = ? OR [OwnerIdName] LIKE ? ESCAPE '\\') ORDER BY [OwnerIdName]",
            [stripped,'% '+escaped],'incident',min(3,settings.sql_agent_max_rows))
        names=list(dict.fromkeys(r['OwnerIdName'] for r in candidates if isinstance(r.get('OwnerIdName'),str) and r['OwnerIdName']))
        if names:
            return dict(answer='نام کامل مالک را از گزینه‌های محدود انتخاب کنید؛ شمارش اصلی هنوز اجرا نشده است.\n'+
                '\n'.join(str(i+1)+'. '+value for i,value in enumerate(names)),
                kind='clarification',sources=[],provider='system',model='',meta={**details,'status':'clarify',
                'reason':'owner_name_confirmation','name_options':names,'llm_calls':0,'data_reads':2,'sql_agent_invoked':False})
    if len(owners)!=1:
        reason='owner_ambiguous' if owners else 'owner_not_found'
        return dict(answer=('این نام به چند مالک ثبت‌شده مربوط است؛ نام یا شناسه دقیق مالک را مشخص کنید.' if owners else
            'مالک با این نام پیدا نشد؛ نام کامل ثبت‌شدهٔ مالک را وارد کنید.'),kind='clarification',sources=[],provider='system',model='',
            meta={**details,'status':'clarify','reason':reason,'llm_calls':0,'data_reads':1,'sql_agent_invoked':False})
    from app.services.incident_sql import normalize_canonical_guid
    oid=normalize_canonical_guid(owners[0].get('owner_id'))
    if not oid:raise ValueError('INVALID_OWNER_ID')
    params=[oid];where=' WHERE [OwnerId] = ?'
    if scope['open']:
        from app.sql_agent.pilot_contracts import incident_open_code
        where+=' AND [StateCode] = ?';params.append(incident_open_code(snapshot))
    columns=['total_count'] if scope['count'] else [c for c in ('IncidentId','TicketNumber','Title','OwnerIdName','StateCode','StatusCode') if c in spec['columns']]
    select='COUNT_BIG([IncidentId]) AS [total_count]' if scope['count'] else 'TOP '+str(min(10,settings.sql_agent_max_rows))+' '+', '.join(qi(c) for c in columns)
    sql='SELECT '+select+' FROM '+source+where+('' if scope['count'] else ' ORDER BY [CreatedOn] DESC, [IncidentId] DESC')
    rows,details=service._execute(sql,params,'incident',1 if scope['count'] else min(10,settings.sql_agent_max_rows))
    if scope['count'] and not (len(rows)==1 and set(rows[0])=={'total_count'} and type(rows[0]['total_count']) is int and rows[0]['total_count']>=0):
        raise ValueError('INVALID_OWNER_COUNT')
    answer=('تعداد تیکت‌های این مالک: '+str(rows[0]['total_count']) if scope['count'] else str(len(rows))+' تیکت این مالک نمایش داده شد.')
    return dict(answer=answer,kind='prepared_sql',sources=[],provider='system',model='template',
        table=dict(columns=columns,rows=rows,**prepared_display(columns,rows,spec,{c:c for c in columns})),
        meta={**details,'status':'done','intent':'DATA','llm_calls':0,'data_reads':2,'sql_agent_invoked':False,
              'answer_type':'count' if scope['count'] else 'list','template_id':'INCIDENT_OWNER_NAME_SQL','response_source':'prepared_sql'})
