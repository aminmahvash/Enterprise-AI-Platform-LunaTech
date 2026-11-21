"""Owner-approved meaning: recorded link in Lead, no inferred cross-table JOIN."""
import re
from app.core.text_normalization import normalize_text
from app.sql_agent.executor import CatalogIncidentSqlService


def answer_linked_leads(question,snapshot,settings,executor,rid,cancel_event=None):
    q=normalize_text(question).strip(' ؟?!.،,')
    entity=r'(?:سرنخ|لید)(?:\s*(?:های|ها))?'
    converted=r'تبدیل\s+شده(?:\s+(?:اند|است|هستند))?'
    patterns=(r'(?:چندتا|چند تا|چنتا|چند)(?:\s+از)?\s+'+entity+r'\s+به\s+فرصت\s+'+converted,
              r'(?:تعداد|شمارش)\s+'+entity+r'\s+'+converted+r'\s+به\s+فرصت')
    if not any(re.fullmatch(p,q) for p in patterns):return None
    if 'lead_qualifying_opportunity_link' not in getattr(snapshot.access_grant,'approved_contracts',()):return None
    spec=snapshot.sources.get('lead',{})
    if not {'LeadId','QualifyingOpportunityId'}<=set(spec.get('columns',())):return None
    service=CatalogIncidentSqlService(settings,snapshot,executor,rid,cancel_event=cancel_event)
    _,source,_=service._mapping('lead')
    rows,details=service._execute('SELECT COUNT_BIG(*) AS [total_count] FROM '+source+
        ' WHERE [QualifyingOpportunityId] IS NOT NULL',[],'lead',1)
    if not (len(rows)==1 and set(rows[0])=={'total_count'} and type(rows[0]['total_count']) is int and rows[0]['total_count']>=0):
        raise ValueError('INVALID_LINKED_LEAD_COUNT')
    return dict(answer='تعداد سرنخ‌هایی که لینک فرصت در آن‌ها ثبت شده است: '+str(rows[0]['total_count'])+
        '\nمعیار: وجود لینک فرصت در خود سرنخ؛ صرف وضعیت تأیید صلاحیت ملاک نیست.',
        kind='prepared_sql',sources=[],provider='system',model='template',
        table={'columns':['total_count'],'rows':rows,'column_labels':{'total_count':'تعداد'}},
        meta={**details,'status':'done','intent':'DATA','llm_calls':0,'data_reads':1,'sql_agent_invoked':False,
              'answer_type':'count','template_id':'LEAD_RECORDED_OPPORTUNITY_LINK_COUNT','response_source':'prepared_sql'})
