from pathlib import Path
root=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=root/'backend/app/sql_agent/executor.py';s=p.read_text(encoding='utf-8')
s=s.replace("class PreparedReadCancelled(Exception):", "class PreparedReadFailure(RuntimeError):\n    def __init__(self, reason):\n        self.reason=reason\n        super().__init__('PREPARED_READ_'+reason.upper())\n\n\nclass PreparedReadCancelled(Exception):")
s=s.replace("raise RuntimeError('پرس‌وجوی آماده اجرا نشد؛ اتصال یا مهلت اجرا را بررسی کنید.') from None", "raise PreparedReadFailure('timeout' if any(code in result.error.upper() for code in ('HYT00','HYT01','TIMEOUT')) else 'permission' if '42501' in result.error else 'execution') from None")
s=s.replace('f"SELECT TOP 1 [AnnotationId], [ObjectId], [ObjectTypeCode], [Subject], [NoteText], [CreatedOn] "','f"SELECT TOP 1 [AnnotationId], [Subject], [NoteText], [CreatedOn], [IsDocument] "')
s=s.replace('f"WHERE [ObjectId] = ? AND [ObjectTypeCode] = ? AND ([IsDocument] = 0 OR [IsDocument] IS NULL) "','f"WHERE [ObjectId] = ? AND [ObjectTypeCode] = ? "')
s=s.replace('f"SELECT TOP 50 a.[NoteText], a.[CreatedOn] "','f"SELECT TOP 1 a.[AnnotationId], a.[Subject], a.[NoteText], a.[CreatedOn], a.[IsDocument] "')
s=s.replace('f"WHERE i.[TicketNumber] = ? AND a.[NoteText] IS NOT NULL "\n            f"AND (a.[IsDocument] = 0 OR a.[IsDocument] IS NULL) "', 'f"WHERE i.[TicketNumber] = ? AND a.[ObjectTypeCode] = ? "')
s=s.replace('rows, meta = self._execute(sql, [ticket_no.strip()], "annotation", 50)', 'code=self._snapshot.entity_codes.get("incident")\n        if type(code) is not int:raise CatalogConfigError("نوع تیکت در metadata تأیید نشده است.")\n        rows, meta = self._execute(sql, [ticket_no.strip(), code], "annotation", 1)')
s=s.replace('notes = [str(r.get("NoteText") or "").strip() for r in rows if r.get("NoteText")]\n        return [n for n in notes if n],', 'notes = [str(r.get("NoteText") or "").strip() for r in rows]\n        return notes,')
p.write_text(s,encoding='utf-8',newline='\n')
p=root/'backend/app/sql_agent/incident_natural.py';s=p.read_text(encoding='utf-8')
s=s.replace("meta.get('entity')!='incident' or meta.get('answer_type')!='list'", "meta.get('entity') not in ('incident','opportunity','lead') or meta.get('answer_type')!='list'")
s=s.replace("spec=snapshot.sources['incident'];idcol=spec['id_column'];projection=meta.get('context_projection') or {}", "spec=snapshot.sources[meta['entity']];idcol=spec['id_column'];projection=meta.get('context_projection') or {}")
s=s.replace("return dict(result_id=result_id,entity='incident',created=time.time()", "return dict(result_id=result_id,entity=meta['entity'],created=time.time()")
s=s.replace("    policy=policy_for(snapshot)\n    if (not reference or reference.get('entity')!='incident' or index<0 or", "    entity=(reference or {}).get('entity')\n    policy=policy_for(snapshot) if entity=='incident' else {'result_ttl_seconds':900}\n    if (not reference or entity not in ('incident','opportunity','lead') or entity not in snapshot.sources or index<0 or")
anchor="    fields=[c for c in policy['detail_fields'] if c in snapshot.sources['incident']['columns']]"
assert s.count(anchor)==1
s=s.replace(anchor,"""    if mode=='note' or entity!='incident':
        spec=snapshot.sources[entity];key=spec['id_column']
        fields=[key] if mode=='note' else list(spec['columns'])
        _,source,_=service._mapping(entity)
        rows,meta=service._execute('SELECT TOP 2 '+', '.join('['+c+']' for c in fields)+' FROM '+source+' WHERE ['+key+'] = ? ORDER BY ['+key+']',[identifier],entity,2)
        if len(rows)!=1 or str(rows[0].get(key,'')).lower()!=identifier.lower():
            raise CatalogConfigError('رکورد جاری دیگر یکتا یا در دسترس نیست.')
        if mode=='note':
            from app.sql_agent.record_notes import read_current_note
            data=read_current_note(service,identifier,entity);data['meta']['request_id']=rid
            return data
        return dict(answer='اطلاعات ثبت‌شدهٔ همان ردیف.',kind='prepared_sql',sources=[],provider='system',model='catalog',table=dict(columns=fields,rows=rows),
            meta={**meta,'status':'done','entity':entity,'answer_type':'detail','result_id':reference['result_id'],'request_id':rid,'response_source':'prepared_sql'})
"""+anchor)
p.write_text(s,encoding='utf-8',newline='\n')
# General parser uses the same tenant state metadata for closed/cancelled as for customer lists.
p=root/'backend/app/sql_agent/semantic_request.py';s=p.read_text(encoding='utf-8');anchor="    for column, info in spec.get('option_values',{}).items():";at=s.index(anchor,s.index('def parse_request'))
s=s[:at]+"""    if key=='incident':
        from app.sql_agent.incident_states import requested,resolve
        intents=requested(status_text)-{'open'}
        if intents:
            try:matched.append(Predicate('StateCode','in',resolve(spec,intents)))
            except Exception:return stop('status_unverified','وضعیت تیکت در metadata یکتا نیست.','status')
            for word in ('بسته','لغو','لغوشده'):
                consumed.extend(m.span() for m in re.finditer(r'(?<!\\w)'+word+r'(?!\\w)',status_text))
"""+s[at:];p.write_text(s,encoding='utf-8',newline='\n')
