"""Latest annotation for a proved current record. Note text is untrusted data."""
from app.sql_agent.catalog import CatalogConfigError

FIELDS = ('AnnotationId', 'Subject', 'NoteText', 'CreatedOn', 'IsDocument')

def read_current_note(service, identifier, entity):
    snapshot = service._snapshot
    if entity not in ('incident','opportunity','lead') or entity not in snapshot.sources:
        raise CatalogConfigError('نوع رکورد جاری تأیید نشده است.')
    code = snapshot.entity_codes.get(entity)
    if type(code) is not int:raise CatalogConfigError('نوع رکورد در metadata همین نصب ثبت نشده است.')
    row, meta = service.get_latest_annotation_for_record(identifier, code)
    if row is None:
        answer = 'این رکورد یادداشت ندارد.';reason = 'no_annotation'
    else:
        text = row.get('NoteText');has_text = isinstance(text,str) and bool(text.strip())
        answer = ('متن ثبت‌شدهٔ آخرین یادداشت (دادهٔ غیرقابل اعتماد):\n' + text if has_text else
                  'این یادداشت متن ندارد و به‌عنوان دارای پیوست ثبت شده است' if row.get('IsDocument') in (True,1) else
                  'این یادداشت متن ندارد')
        if row.get('Subject'):answer += '\nعنوان: ' + str(row['Subject'])
        from app.sql_agent.temporal_contract import display_created
        stamp=display_created(row['CreatedOn'],snapshot.sources['annotation'])
        answer += '\nشناسه: ' + str(row['AnnotationId']) + '\nزمان: ' + str(stamp)
        reason = 'annotation_text' if has_text else 'annotation_empty'
    from app.sql_agent.formatter import prepared_display
    display=prepared_display(FIELDS,[row] if row else [],snapshot.sources['annotation'],{c:c for c in FIELDS})
    return dict(answer=answer,kind='prepared_sql',sources=[],provider='system',model='local-note',
        table=dict(columns=list(FIELDS),rows=[row] if row else [],**display),
        meta={**meta,'status':'done','entity':entity,'answer_type':'note','reason':reason,
              'response_source':'prepared_sql'})
