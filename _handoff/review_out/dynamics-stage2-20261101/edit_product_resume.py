from pathlib import Path
root=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=root/'backend/app/services/chat_service.py';s=p.read_text(encoding='utf-8');start=s.index('            elif decision.route is QuestionRoute.INCIDENT_CUSTOMER_SQL:');end=s.index('            elif decision.route is QuestionRoute.OPPORTUNITY_COUNT_SQL:',start);block=s[start:end]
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

