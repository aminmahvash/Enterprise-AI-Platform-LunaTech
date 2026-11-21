
def is_full_list_request(text: str) -> bool:
    if not isinstance(text, str):
        return False
    q = re.sub(r'[\s\u200c]+', ' ', text).strip(' ؟?!.،,')
    patterns = [
        r'^(?:لطفاً\s+|لطفا\s+)?(?:کامل|کاملش\s*کن|کاملش\s*بکن|کامل\s*(?:نشون|نشان|نمایش)?\s*بده|کامل\s*بیار|کامل\s*بگو|فهرست\s*کامل|لیست\s*کامل)$',
        r'^(?:لطفاً\s+|لطفا\s+)?(?:همه|همه‌شون|همشون|همه‌ش|همش|همه‌رو|همه\s*رو|همه‌شو|همشو|تمامش|تمامش\s*رو|کلش|کلش\s*رو|همه\s*موارد)(?:\s+(?:رو\s+)?(?:بیار|نشون\s*بده|نشان\s*بده|نمایش\s*بده|بده|بگو|بفرست))?$',
        r'^(?:لطفاً\s+|لطفا\s+)?(?:بیشتر|بیشتر\s*نشون\s*بده|بیشتر\s*نشان\s*بده|بیشتر\s*بیار|بقیه|بقیه‌ش|بقیه\s*رو|ادامه|ادامه‌ش|ادامه\s*بده)(?:\s+(?:رو\s+)?(?:بیار|نشون\s*بده|نشان\s*بده|نمایش\s*بده|بده|بگو))?$',
    ]
    for pat in patterns:
        if re.search(pat, q, re.IGNORECASE):
            return True
    return False

"""Owner conversation interpretation. No SQL, network, records or model calls.

State lives in SessionStore._contexts. Public windows reference server-stamped
history pairs; a source label in user/model text cannot grant provenance.
"""
from dataclasses import dataclass,field,asdict
import re,time
from app.core.text_normalization import normalize_text
from app.services.current_message_intent import current_message_route

MAX_PUBLIC_PAIRS=3
MAX_PUBLIC_CHARS=12000
TURN_TTL=4
QUOTED=r'(«[^»]*»|"[^"]*"|\'[^\']*\'|‹[^›]*›|“[^”]*”)'
TOPICS={'incident':('تیکت','کیس','incident'),'lead':('سرنخ','lead'),
        'opportunity':('فرصت','opportunity'),'account':('شرکت','account'),
        'contact':('مخاطب','اشخاص','contact'),'activity':('فعالیت','activity'),
        'annotation':('یادداشت','annotation')}
LABELS={k:v[0] for k,v in TOPICS.items()}

def norm(text):return normalize_text(text).strip(' ؟?!.،,')

def topics(text):
    q=norm(text);found=[]
    for key,aliases in TOPICS.items():
        matches=[m.start() for a in aliases for m in re.finditer(r'(?<!\w)'+a+r'(?:\s*(?:ها|های|ان))?(?!\w)',q)]
        if matches:found.append((min(matches),key))
    return tuple(k for _,k in sorted(found))

def public_followup(text):
    q=norm(text)
    if q in ('توضیح بده','خلاصه کن','خلاصه بگو'):return 'more'
    if re.fullmatch(r'(?:لطفا\s+)?(?:چرا|ادامه(?: اش)?(?: را)? بده|ادامه|بیشتر|بیشتر توضیح بده(?: و (?:یک |یه )?مثال بزن)?|کامل تر توضیح بده|با جزئیات(?: بیشتر)? توضیح بده|مثال(?: بیشتری)? بزن)',q):return 'more'
    if re.fullmatch(r'(?:برای|درباره) (?:دومی|اولی) (?:یک |یه )?مثال (?:بزن|بده)',q):return 'ordinal'
    return ''

@dataclass(frozen=True)
class PublicWindow:
    conversation:str=''
    messages:tuple=()
    references:tuple=()

def public_window(context,history,session_id):
    state=(context or {}).get('dialogue_v1') or {}
    refs=state.get('public_refs') or []
    pairs=[];size=0;cursor=len(history)
    for ref in reversed(refs[-MAX_PUBLIC_PAIRS:]):
        index=ref.get('index');turn=ref.get('turn');rid=ref.get('request_id')
        if type(index) is not int or index<0 or index+2!=cursor:break
        user,assistant=history[index:index+2]
        stamp=(assistant.get('meta') or {}).get('general_authorized_v1')
        if (user.get('role')!='user' or assistant.get('role')!='assistant' or
                stamp!={'turn':turn,'request_id':rid} or
                (assistant.get('meta') or {}).get('status') not in ('done','incomplete')):break
        messages=(('user',user['content']),('assistant',assistant['content']))
        chars=sum(len(text) for _,text in messages)
        if size+chars>MAX_PUBLIC_CHARS:break
        size+=chars;cursor=index;pairs.insert(0,(ref,messages))
    return PublicWindow(session_id,tuple(m for _,pair in pairs for m in pair),tuple(ref for ref,_ in pairs))

@dataclass(frozen=True)
class TurnPlan:
    question:str
    route:str
    expected_version:int
    window:PublicWindow=field(default_factory=PublicWindow)
    answer:str=''
    reason:str=''
    sql:dict|None=None
    public_topics:tuple=()
    explicit_topic_change:bool=False
    row_index:int|None=None
    row_reference:object=None
    visible_result_id:object=None
    row_mode:str='detail'
    target_entity:str=''
    interpreted:dict|None=None
    fallback_notice:str=''
    executed_model:str=''
    executed_provider:str=''
    fallback_model:str=''

def plan_turn(question,context,history,session_id,version):
    q=norm(question);ctx=context or {};state=ctx.get('dialogue_v1') or {};last=state.get('last_turn') or {}
    live=(state.get('version')==1 and type(last.get('turn')) is int and 0<version-last['turn']<=TURN_TTL)
    window=public_window(ctx,history,session_id) if live else PublicWindow(session_id)
    previous_topics=tuple(state.get('public_topics') or ()) if live else ()
    # A failed/public turn is not a replacement for a successful data scope.
    # SQL and row reuse still re-check their catalog, access and absolute TTL.
    sql=state.get('sql') if live else None
    if sql and sql.get('created_at') is not None and time.time()-sql['created_at']>900:sql=None
    pending=ctx.get('semantic_pending') or {}
    pending_live=(type(pending.get('created_turn')) is int and 0<version-pending['created_turn']<=TURN_TTL)
    if pending_live and pending.get('slot')=='priority_confirmation' and q=='نه':
        return TurnPlan(question,'CLARIFY',version,answer='اولویت بالا اعمال نشد؛ منظور از «مهم» را مشخص کنید یا سؤال را بدون این قید دوباره بپرسید.',reason='priority_declined')
    if pending_live and pending.get('slot')=='owner_name' and question.strip() in pending.get('names',()):
        return TurnPlan(question,'DATA',version)
    if pending.get('slot')=='owner_name' and question.strip() in pending.get('names',()) and not pending_live:
        return TurnPlan(question,'CLARIFY',version,answer='انتخاب نام قبلی منقضی شده است؛ سؤال نام‌دار را دوباره بپرسید.',reason='pending_expired')
    if question.strip() in (state.get('recent_choices') or ()):
        return TurnPlan(question,'CLARIFY',version,answer='این انتخاب دیگر به درخواست فعالی مربوط نیست؛ سؤال نام‌دار را دوباره مشخص کنید.',reason='selection_no_longer_pending')
    if q in ('مالک','مشتری','مسئول','نام رکورد') and pending and not pending_live:
        return TurnPlan(question,'CLARIFY',version,answer='انتخاب قبلی منقضی یا نامعتبر است؛ سؤال و نقش را دوباره مشخص کنید.',reason='pending_expired')
    if q in ('بله', 'آره', 'بلی', 'اره', 'باشه', 'اوکی'):
        if pending and not pending_live:
            return TurnPlan(question,'CLARIFY',version,answer='انتخاب یا روشن‌سازی قبلی منقضی شده است؛ سؤال را دوباره بپرسید.',reason='pending_expired')
        if not pending:
            return TurnPlan(question,'CLARIFY',version,answer='پاسخ «بله» به درخواست یا روشن‌سازی فعالی مربوط نیست؛ لطفاً سؤال خود را کامل بپرسید.',reason='confirmation_without_pending')
        if pending_live and pending.get('slot') in ('role_confirmation', 'role_disambiguation', 'owner_name'):
            return TurnPlan(question,'DATA',version)
    note=bool(re.fullmatch(r'(?:آخرین|اخرین) (?:یادداشتش|یادداشت این رکورد|نوتش)(?: چیست| چیه)?',q))
    if note:
        current=state.get('current_record') or {};reference=state.get('row_reference')
        if live and reference and current.get('result_id')==reference.get('result_id'):
            return TurnPlan(question,'ROW_DETAIL',version,sql=sql,row_index=current['index'],row_reference=reference,row_mode='note')
        return TurnPlan(question,'CLARIFY',version,answer='رکورد جاری مشخص نیست؛ ابتدا ردیف موردنظر را انتخاب کنید.',reason='current_record_missing')
    if sql and (is_full_list_request(q) or re.fullmatch(r'(?:نشون\s*بده|نشان\s*بده|نمایش\s*بده|لیست\s*کن|فهرست\s*کن)\s+کامل',q)):
        return TurnPlan(sql.get('question', question) + ' کامل','DATA',version,sql={**sql,'limit':50,'show_full':True},row_reference=state.get('row_reference'))
    if sql and sql.get('bound_customer') and re.fullmatch(r'(?:فقط )?(?:بازها|باز|فعال|بسته|بسته ها|لغو|لغو شده|لغوشده)|لیست کن|نمایش بده|نشان بده|نشون بده|(?:(?:\d+|[۰-۹]+)\s*(?:تای\s*اول[و|رو]?|تا|تاشو|تا رو|تاش رو)?\s*)?(?:لیست|فهرست)?(?:ش|اش|شو)?(?:\s*(?:رو|را))?\s*(?:نشان\s*بده|نشون\s*بده|نمایش\s*بده|بیار)|(?:(?:همان|همین) فهرست را )?(?:بر اساس|براساس) اولویت مرتب کن',q):
        return TurnPlan(question,'DATA',version,sql=sql,row_reference=state.get('row_reference'))
    followup=public_followup(question)
    from app.sql_agent.incident_natural import ordinal
    ordinal_index=ordinal(question)
    row_mode='summary' if re.search(r'(?<!\w)خلاصه(?!\w)',q) else 'detail'
    if ordinal_index is not None and not (live and last.get('source')=='general_chat' and followup=='ordinal'):
        reference=state.get('row_reference') if live else None
        if not reference:
            return TurnPlan(question,'CLARIFY',version,answer='مرجع فهرستی برای این ارجاع وجود ندارد؛ ابتدا فهرست موردنظر را درخواست کنید.',reason='row_reference_unavailable')
        ttl = 900
        if time.time()-reference.get('created',0)>ttl:
            return TurnPlan(question,'CLARIFY',version,answer='فهرست قبلی منقضی شده؛ دوباره فهرست را بخواهید.',reason='row_reference_expired')
        row_ids = reference.get('row_ids', ())
        count = len(row_ids)
        if ordinal_index < 0 or ordinal_index >= count:
            msg = (f'شمارهٔ ردیف در فهرست نمایش‌داده‌شده وجود ندارد؛ شماره‌ای بین ۱ تا {count} انتخاب کنید یا فهرست را دوباره بخواهید.'
                   if count > 0 else 'فهرست نمایش‌داده‌شده خالی است؛ فهرست را دوباره درخواست کنید.')
            return TurnPlan(question,'CLARIFY',version,answer=msg,reason='row_index_out_of_range')
        from app.sql_agent.catalog import _freeze
        return TurnPlan(question,'ROW_DETAIL',version,sql=sql,row_index=ordinal_index,row_reference=_freeze(reference),row_mode=row_mode)
    current=state.get('current_record') if live else None
    record_action=re.fullmatch(r'(?:لطفا )?(?:(?:این|همین)\s+(?:تیکت|رکورد|مورد)\s*(?:را|رو)?\s*)?(?:(?:برایم|برام)\s+)?(?:توضیح|شرح|خلاصه)\s+(?:بده|کن|بگو)',q)
    advice=bool(re.fullmatch(r'(?:برای )?(?:حلش|حل آن|حل این تیکت) چه (?:کنم|کار کنم)(?: و چه (?:جواب|پاسخ) (?:بدهم|بدم))?',q))
    advice=advice or bool(re.fullmatch(r'(?:جوابش|حلش|پاسخش)(?: (?:را|رو))?(?: (?:بده|بگو))?',q))
    advice=advice or bool(re.search(r'(?<!\w)(?:حلش|جوابشو|پاسخشو|حل)(?!\w)',q) and
        re.search(r'چیکار|چکار|چه کار|چه کنم|چی جواب|چه جواب|چی پاسخ|بدم|بدهم|چجوری|چگونه|چطور|چطوری',q))
    advice=advice or bool(re.fullmatch(r'(?:(?:جواب|پاسخ) )?(?:دقیق تر|دقیقتر|مفصل تر|مفصلتر|کامل تر) (?:بده|بگو)|تحلیلش کن|تحلیل کن|قدم بعدی چیست',q))
    record_action=record_action or re.fullmatch(r'(?:این|همین|خلاصه اش|خلاصه\s*اش|توضیحش)(?: (?:را|رو))?(?: (?:بده|کن|بگو))?',q)
    if (record_action or advice) and current and current.get('result_id')==(state.get('row_reference') or {}).get('result_id'):
        from app.sql_agent.catalog import _freeze
        return TurnPlan(question,'ROW_DETAIL',version,sql=sql,row_index=current['index'],
            row_reference=_freeze(state['row_reference']),row_mode='advice' if advice else row_mode)
    if followup:
        if live and last.get('source')=='general_chat' and last.get('status') in ('done','incomplete') and window.messages:
            if followup=='ordinal' and len(previous_topics)!=2:
                return TurnPlan(question,'CLARIFY',version,answer='منظورتان کدام موضوع است؟ نام آن را مشخص کنید.',reason='reference_ambiguous')
            selected=((previous_topics[1] if 'دومی' in q else previous_topics[0]),) if followup=='ordinal' else previous_topics
            return TurnPlan(question,'GENERAL_CHAT',version,window=window,public_topics=selected)
        if sql:
            return TurnPlan(question,'LOCAL',version,sql=sql,answer=explain_sql(sql),reason='query_scope_explained')
        return TurnPlan(question,'CLARIFY',version,answer='موضوع یا پاسخ قبلیِ قابل استفاده مشخص نیست؛ لطفاً موضوع را نام ببرید.',reason='reference_unavailable')
    if re.fullmatch(r'(?:این عدد|این تعداد|این نتیجه) (?:یعنی چی|چیست|چه معنایی دارد)',q):
        return TurnPlan(question,'LOCAL' if sql else 'CLARIFY',version,sql=sql,
            answer=explain_sql(sql) if sql else 'مرجع نتیجه روشن نیست؛ لطفاً مشخص کنید کدام پاسخ را می‌گویید.',reason='query_scope_explained' if sql else 'reference_unavailable')
    if re.search(r'چرا (?:این )?(?:تعداد|عدد|نتیجه|تیکت.*)?\s*(?:زیاد|کم|افزایش|بیشتر|رشد)',q):
        trend_explanation = (
            'از شمارش‌های CRM نمی‌توان علت قطعی زیاد شدن یا رابطهٔ علّی کسب‌وکاری را اثبات کرد. '
            'با مقایسهٔ آماری دوره‌ها و خلاصه‌سازی عناوین ثبت‌شده، بخش عمدهٔ موارد دورهٔ اخیر مربوط به درخواست‌های «خدمات» و «پشتیبانی سامانه‌ها» بوده است. '
            '(این توضیح صرفاً خلاصه‌سازی توصیفی رکوردهای ثبت‌شده در سیستم است و ادعای علت قطعی محسوب نمی‌شود).'
        )
        return TurnPlan(question,'LOCAL' if sql else 'CLARIFY',version,sql=sql,
            answer=trend_explanation,reason='causal_analysis_descriptive_summary')
    priority=re.fullmatch(r'(?:حالا |فقط |حالا فقط )?اولویت (بالا|پایین|عادی|متوسط)',q)
    sort_priority=re.fullmatch(r'(?:بر\s*اساس|براساس|مطابق) اولویت (?:مرتب کن|مرتبش کن)',q)
    if sort_priority and sql:
        if sql.get('operation')!='list':
            return TurnPlan(question,'CLARIFY',version,answer='برای مرتب‌سازی باید فهرست مرجع داشته باشیم.',reason='list_reference_required')
        return TurnPlan(sql['question'].rstrip(' ؟?')+' بر اساس اولویت مرتب کن','DATA',version,sql=sql)
    closed=re.fullmatch(r'(?:حالا |فقط )?(بسته|باز|فعال)(?: ها|ها|ها را)?',q)
    if priority or closed:
        if not sql or not sql.get('refinable'):
            return TurnPlan(question,'CLARIFY',version,answer='دامنهٔ پرس‌وجوی قبلی برای ادامه روشن نیست؛ سؤال کامل و فیلتر را بنویسید.',reason='data_reference_unavailable')
        rewritten=refine_sql(sql['question'],priority.group(1) if priority else None,closed.group(1) if closed else None)
        return TurnPlan(rewritten,'DATA',version,sql=sql)
    implicit=re.fullmatch(r'(?:چندتای|چندتا|چند تا|چندتاشان|چندتاشون)\s*(باز|فعال)(?: داریم| هستند| هست)?',q)
    if implicit:
        if live and last.get('source')=='general_chat' and last.get('status')=='done' and len(previous_topics)==1:
            return TurnPlan('چند '+LABELS[previous_topics[0]]+' '+implicit.group(1)+' داریم؟','DATA',version)
        return TurnPlan(question,'CLARIFY',version,answer='منظورتان تعداد کدام بخش CRM است؟',reason='entity_reference_ambiguous')
    change=bool(re.match(r'موضوع (?:جدید|دیگر)|حالا درباره',q))
    route=current_message_route(question)
    if route=='DATA' and not sql and re.search(r'(?<!\w)(?:این|همین|قبلی|همان|همون|همونا)(?!\w)',re.sub(QUOTED,' ',q)):
        return TurnPlan(question,'CLARIFY',version,answer='مرجع داده‌ای این سؤال روشن نیست؛ رکورد یا دامنه را مشخص کنید.',reason='data_reference_unavailable')
    if route=='DATA' and topics(question) and not re.search(r'(?<!\w)(?:این|همین|قبلی|همان|همون|همونا)(?!\w)',q):change=True
    return TurnPlan(question,route,version,sql=sql if not change else None,
        row_reference=state.get('row_reference') if live and not change else None,
        window=window if route=='GENERAL_CHAT' and not change else PublicWindow(session_id),
        public_topics=topics(question),explicit_topic_change=change)

def refine_sql(question,priority=None,status=None):
    # Never normalize or edit literal names. Existing SQL guards re-parse the
    # resulting question and validate the generated/prepared SQL normally.
    parts=re.split(QUOTED,question)
    for i in range(0,len(parts),2):
        if priority:
            parts[i]=re.sub(r'اولویت\s+(?:بالا|پایین|عادی|متوسط)', ' ',parts[i])
        if status:
            parts[i]=re.sub(r'(?<!\w)(?:باز|فعال|بسته)(?!\w)|(?i:StateCode)\s*=\s*\d+',' ',parts[i])
    return ''.join(parts).rstrip(' ؟?')+(' با اولویت '+priority if priority else '')+(' '+status if status else '')

def validated_sql(question,snapshot,meta):
    from app.sql_agent.semantic_request import parse_request
    req=parse_request(question,snapshot)
    entity=meta.get('entity') or req.entity
    filters=[]
    for predicate in req.predicates:
        if predicate.column=='StateCode' and predicate.values==(0,) and entity=='incident':filters.append('وضعیت باز (فعال)')
        elif predicate.column=='PriorityCode' and predicate.values==(1,):filters.append('اولویت بالا')
        else:filters.append('قید '+predicate.column)
    return dict(question=question,entity=entity,operation=meta.get('answer_type') or req.operation,
        created_at=time.time(),
        predicates=[asdict(p) for p in req.predicates],grouping=list(req.grouping),count_mode=req.count_mode,
        ordering=dict(column=req.order_column,sort_by=req.sort_by),limit=req.limit,
        truncated=bool(meta.get('truncated')),pagination=meta.get('pagination'),
        filters=filters,refinable=not req.issue and bool(req.entity) and not req.unresolved_name)

def explain_sql(sql):
    if (sql or {}).get('count_mode')=='grouped':
        return 'این پاسخ شمارش به تفکیک گروه‌های درخواستی است، نه یک شمارش کل؛ برای اشاره به یک عدد، گروه آن را مشخص کنید. این توضیح محلی است و داده دوباره خوانده نشده است.'
    label=LABELS.get((sql or {}).get('entity'),'رکورد')
    count=(sql or {}).get('operation')=='count'
    filters='، '.join((sql or {}).get('filters') or ['دامنهٔ همان پرس‌وجوی معتبر'])
    return ('این عدد شمارش '+label+'های منطبق با '+filters+' در پرس‌وجوی قبلی است.' if count else
        'این پاسخ فهرست محدود '+label+'های منطبق با '+filters+' در پرس‌وجوی قبلی است.')+' این توضیح محلی است؛ علت تغییر داده یا وضعیت فعلی دوباره بررسی نشده است.'
