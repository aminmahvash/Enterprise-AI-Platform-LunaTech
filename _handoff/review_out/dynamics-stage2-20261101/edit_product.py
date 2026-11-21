from pathlib import Path
root=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
def edit(file,old,new):
 p=root/file;s=p.read_text(encoding='utf-8');assert s.count(old)==1,(file,s.count(old),old[:70]);p.write_text(s.replace(old,new),encoding='utf-8',newline='\n')
edit('backend/app/services/filter_coverage.py', '''        # Incident routes do not share Opportunity or Lead CRM status namespaces
        namespaces = []''','''        # Own namespace: dropping an Incident state must fail closed.
        from app.sql_agent.incident_states import requested
        return {'incident:' + key for key in requested(question_norm)}''')
edit('backend/app/services/filter_coverage.py', '''    else:
        key = tuple(sorted(int(s) for s in (statuses or [])))''','''    elif route_name.startswith('INCIDENT_'):
        # Callers supply these only after resolving the actual metadata codes.
        return {'incident:' + c for c in (status_canonicals or [])} if statuses else set()
    else:
        key = tuple(sorted(int(s) for s in (statuses or [])))''')
edit('backend/app/sql_agent/semantic_catalog.py', "dependencies={'incident','stringmap','account','contact','systemuser','opportunity','lead'}", "dependencies={'incident','stringmap','account','contact','systemuser','opportunity','lead','annotation'}")
edit('backend/app/sql_agent/semantic_catalog.py', "execution_policy=self,chat_entities=('incident',))", "execution_policy=self,chat_entities=tuple(k for k in ('incident','opportunity','lead') if k in sources))")
# Only enrich the already-approved model vocabulary; raw values stay local.
edit('backend/app/sql_agent/language_interpreter.py', "'detail':'توضیح شرح جزئیات',", "'note':'یادداشت یادداشتش نوت نوتش note', 'closed':'بسته', 'cancelled':'لغو لغوشده',\n    'detail':'توضیح شرح جزئیات',")
edit('backend/app/sql_agent/conversational_agent.py', "else 'summary' if 'summary' in kinds else 'detail'])", "else 'note' if 'note' in kinds else 'summary' if 'summary' in kinds else 'detail'])")
edit('backend/app/sql_agent/conversational_agent.py', "kinds&{'advice','current','detail','summary'}", "kinds&{'advice','current','detail','summary','note'}")
# Remaining occurrences are server-side reproof, not schema widening.
p=root/'backend/app/sql_agent/conversational_agent.py';s=p.read_text(encoding='utf-8');s=s.replace("mode=('detail','summary','advice')", "mode=('detail','summary','advice','note')").replace("kinds&{'current','advice','detail','summary'}", "kinds&{'current','advice','detail','summary','note'}")
s=s.replace("mode=proposal['mode']\n", "mode=proposal['mode']\n        if mode=='note' and 'note' not in kinds:raise ModelServiceError('AGENT_REFERENCE_INVALID','نوع پاسخ با سؤال یکسان نیست.')\n")
s=s.replace('mode is detail, summary or advice;', 'mode is detail, summary, advice or note;')
p.write_text(s,encoding='utf-8',newline='\n')
edit('backend/app/services/conversation_flow.py', "    followup=public_followup(question)", """    note=bool(re.fullmatch(r'(?:آخرین|اخرین) (?:یادداشتش|یادداشت این رکورد|نوتش)(?: چیست| چیه)?',q))
    if note:
        current=state.get('current_record') or {};reference=state.get('row_reference')
        if live and reference and current.get('result_id')==reference.get('result_id'):
            return TurnPlan(question,'ROW_DETAIL',version,sql=sql,row_index=current['index'],row_reference=reference,row_mode='note')
        return TurnPlan(question,'CLARIFY',version,answer='رکورد جاری مشخص نیست؛ ابتدا ردیف موردنظر را انتخاب کنید.',reason='current_record_missing')
    if sql and sql.get('bound_customer') and re.fullmatch(r'(?:فقط )?(?:بازها|باز|فعال|بسته|بسته ها|لغو|لغو شده|لغوشده)|لیست کن|نمایش بده|نشان بده|(?:(?:همان|همین) فهرست را )?(?:بر اساس|براساس) اولویت مرتب کن',q):
        return TurnPlan(question,'DATA',version,sql=sql,row_reference=state.get('row_reference'))
    followup=public_followup(question)""")
# Legacy tools now also carry a resolved state predicate instead of trusting text.
p=root/'backend/app/services/incident_sql.py';s=p.read_text(encoding='utf-8')
for name in ('count_by_customer','list_by_customer'):
 start=s.index('    def '+name+'(');end=s.index('\n    def ',start+5)
 block=s[start:end];block=block.replace('end_date=None) ->','end_date=None, state_codes=()) ->')
 marker='        params.extend(date_params)'
 assert marker in block
 block=block.replace(marker, "        if state_codes:\n            where_parts.append('[StateCode] IN (' + ','.join('?' for _ in state_codes) + ')')\n            params.extend(state_codes)\n"+marker)
 s=s[:start]+block+s[end:]
p.write_text(s,encoding='utf-8',newline='\n')
p=root/'backend/app/services/chat_service.py';s=p.read_text(encoding='utf-8');start=s.index('            elif decision.route is QuestionRoute.INCIDENT_CUSTOMER_SQL:',s.index('def _try_'));end=s.index('            elif decision.route is QuestionRoute.OPPORTUNITY_COUNT_SQL:',start);block=s[start:end]
block=block.replace('                _params = decision.params or {}', """                _params = decision.params or {}
                from app.sql_agent.incident_states import requested, resolve
                from app.sql_agent.catalog import get_active_sources
                _state_intents=requested(question)
                try:_state_codes=resolve(get_active_sources().sources['incident'],_state_intents)
                except Exception:
                    return self._followup_clarification('وضعیت درخواست از metadata تأیید نشد؛ هیچ داده‌ای خوانده نشد.','status_unverified',session_id,rid)""")
block=block.replace('name_param=_params.get("name"),','name_param=_params.get("name"), statuses=list(_state_codes), status_canonicals=list(_state_intents),')
block=block.replace('start_date=range_start, end_date=range_end)', 'start_date=range_start, end_date=range_end, state_codes=_state_codes)')
s=s[:start]+block+s[end:]
# Add internal tools to the same processing path after the shared agent and source admission.
anchor="        semantic_request = parse_request(question,snapshot) if prepared is None else None"
assert s.count(anchor)==1
replacement="""        if owner_scope and getattr(principal,'catalog_questions',False) and date_filter in (None,'','all') and time_filter is None:
            from app.sql_agent.owner_tools import customer_read
            try:
                scoped=customer_read(question,dialogue_plan,prepared,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event)
            except PreparedReadCancelled:return self._cancelled_result(session_id,rid)
            except Exception:
                scoped=(dict(answer='خواندن دامنهٔ مشتری انجام نشد؛ فیلتر، مرجع یا دسترسی را بررسی کنید.',kind='clarification',sources=[],provider='system',model='',meta=dict(status='execution_failed',reason='customer_scope_unavailable',query_executed=False)),None)
            if scoped is not None:
                data,scope=scoped;result=ChatResult(session_id=session_id,**data);result._policy_history_pending=True
                result._semantic_snapshot=snapshot
                if scope is not None:result._dialogue_sql=scope
                return result
"""+anchor
s=s.replace(anchor,replacement)
anchor="        from app.services.timefilter import has_temporal_filter"
# occurs once in personal path? restrict to slice.
start=s.index('    def _personal_sql_answer_impl(');at=s.index(anchor,start)
s=s[:at]+"""        if semantic_request is not None and date_filter in (None,'','all') and time_filter is None:
            from app.sql_agent.owner_tools import sales_read
            data=sales_read(semantic_request,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event)
            if data is not None:
                from app.services.conversation_flow import validated_sql
                result=ChatResult(session_id=session_id,**data);result._policy_history_pending=True
                result._semantic_snapshot=snapshot;result._dialogue_sql=validated_sql(question,snapshot,result.meta)
                return result
"""+s[at:]
# Note-specific outcomes retain context and never collapse execution errors to no note.
old="""                except Exception:
                    result=ChatResult(answer='جزئیات این ردیف خوانده نشد؛ مرجع، مجوز، نسخه منابع یا مهلت را بررسی و فهرست را دوباره درخواست کنید.',"""
new="""                except Exception as exc:
                    from app.sql_agent.catalog import SqlAccessDenied
                    reason=('note_access_denied' if isinstance(exc,(SqlAccessDenied,PermissionError)) else
                            'note_timeout' if isinstance(exc,TimeoutError) or getattr(exc,'reason','')=='timeout' else 'note_read_error')
                    if dialogue_plan.row_mode=='note':
                        return self._defer_policy_history(ChatResult(answer={'note_access_denied':'دسترسی خواندن یادداشت مجاز نیست.','note_timeout':'مهلت خواندن یادداشت پایان یافت.','note_read_error':'خواندن یادداشت با خطا متوقف شد.'}[reason],kind='clarification',sources=[],session_id=session_id,provider='system',model='',meta=dict(status='timeout' if reason=='note_timeout' else 'execution_failed',reason=reason,query_executed=False,request_id=rid)))
                    result=ChatResult(answer='جزئیات این ردیف خوانده نشد؛ مرجع، مجوز، نسخه منابع یا مهلت را بررسی و فهرست را دوباره درخواست کنید.',"""
assert s.count(old)==1;s=s.replace(old,new);p.write_text(s,encoding='utf-8',newline='\n')
