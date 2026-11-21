"""Conversation-local known-record egress guard; never a general PII guarantee."""
import hashlib,re,time
from app.core.text_normalization import normalize_text

def _digest(text):return hashlib.sha256(normalize_text(text).strip().encode()).hexdigest()

def _spans(text):
    value=normalize_text(text).strip()
    if 4<=len(value)<=4096:yield value
    words=re.findall(r'\w+',value)[:200]
    for n in (1,2,3):
        for i in range(min(100,len(words)-n+1)):
            part=' '.join(words[i:i+n])
            if (n==1 and len(part)>=4 or n>1 and len(part)>=10):yield part

def record_fingerprints(table):
    found=[]
    for row in (table or {}).get('rows',[])[:20]:
        for key,value in row.items():
            if not isinstance(value,str):continue
            # Whole field values and multiword fragments. Single words in
            # free prose are too broad; proper name fields remain protected.
            for span in _spans(value[:4096]):
                if span!=normalize_text(value).strip() and len(span.split())==1 and 'name' not in key.lower():continue
                found.append(_digest(span))
    return list(dict.fromkeys(found))[:512]

def public_record_risk(question,guard):
    if re.search(r'[0-9a-f]{8}-[0-9a-f-]{27,}|\bgsk_[A-Za-z0-9]+|\bBearer\s+\S+|(?:password|pwd|server|driver)\s*=',question,re.I):return True
    if not guard or time.time()-guard.get('created',0)>900:return False
    forbidden=set(guard.get('digests') or ())
    return any(_digest(span) in forbidden for span in _spans(question))
