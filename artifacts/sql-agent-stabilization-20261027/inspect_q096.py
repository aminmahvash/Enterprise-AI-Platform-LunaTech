"""Local source inspection; emit schema and sanitized SQL only."""
from pathlib import Path
import re, sys, json, html
sys.stdout.reconfigure(encoding='utf-8')
scope={}
source=Path(__file__).with_name('inspect_reports.py').read_text(encoding='utf-8')
# Reuse reviewed XML extraction while suppressing its general row summaries.
exec(source[:source.index("    print('HEADERS'")],scope)
rows=scope['rows']
header=next((r for r in rows.values() if len(r)>60),{})
print('HEADERS',json.dumps(header,ensure_ascii=False))
for row in (rows[126],rows[127]):
    print('Q096_METADATA')
    for key in ('AA','AB','AC','AD','AE','AF','AL','AM','AQ','AR','AS','AT','AU','AV','AW','AX'):
        value=row.get(key,'')
        if value.startswith(('{','[')):
            try:
                obj=json.loads(value)
                if isinstance(obj,dict): print(key,{k:obj[k] for k in obj if k in ('code','component','status','intent','exc_type','type','query_executed')})
            except ValueError: print(key,'invalid JSON')
        elif re.fullmatch(r'[A-Za-z0-9_@ ./-]*',value):print(key,value)
    vocabulary=set('ایمیل ایمیل‌های ایمیل‌ها ایمیلهای ایمیلهایی دارند ندارند بدون دارای که چیه چیست چیست؟ تعداد کاربران فعال را به تفکیک واحد کسب و کار سازمان تیم بشمار تیکت های فرصت مشتریان مخاطبان سرنخ بر اساس وضعیت نشان بده فروش شرکت نمونه چند داریم ماه دیروز آخرین مالک سیستم نام شماره عنوان کد فهرست کن Show show list count top Top accounts account contacts contact users active tickets incidents opportunities leads by name all total'.split())
    vocabulary.update(('آقای','خانم','مخاطب','مشتری','آقا','اقای'))
    print('QUESTION_SHAPE',' '.join(w if w.strip('؟?،,.') in vocabulary else '[متن]' for w in row['B'].split()))
    print('QUESTION_ENCODING',[(hex(ord(c))) for c in row['B'][:6]])
    try:
        repaired=row['B'].encode('latin1').decode('utf-8')
        print('RECOVERED_SHAPE',' '.join(w if w.strip('؟?،,.') in vocabulary else '[متن]' for w in repaired.split()))
    except (ValueError,UnicodeError):pass
text=(scope['ROOT']/'review.html').read_text(encoding='utf-8')
for m in re.finditer('ParseError',text):
    region=html.unescape(text[max(0,m.start()-1500):m.end()+1500])
    print('ERROR_ASCII',re.sub(r'[^\x20-\x7e\n]+','[text]',region))
    # Inspect structured layout, not unrelated CRM entries.
    print('CLOSEST_TAGS',re.findall(r'<[^>]+>',region)[-20:])
evidence=scope['ROOT'].parent/'Q096-error-evidence.json'
obj=json.loads(evidence.read_text(encoding='utf-8'))
def safe(value):
    if isinstance(value,dict):return {k:safe(v) for k,v in value.items()}
    if isinstance(value,list):return [safe(v) for v in value]
    if not isinstance(value,str):return value
    value=re.sub(r"N?'(?:''|[^'])*'", "N'شرکت نمونه'",value)
    value=re.sub(r'[a-fA-F0-9]{8}-(?:[a-fA-F0-9-]{27,})','[synthetic-id]',value)
    return re.sub(r'[\u0600-\u06ff\u200c]+','[text]',value)
print('EVIDENCE',json.dumps(safe(obj),ensure_ascii=False))
