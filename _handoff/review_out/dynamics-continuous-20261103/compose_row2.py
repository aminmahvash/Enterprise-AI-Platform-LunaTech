from pathlib import Path
out=Path(__file__).parent;s=(out/'b_followup_body.py').read_text(encoding='utf-8')
s=s.replace("'b-followup-final.json'","'b-row2-note.json'")
a=s.index(' customers=reference(');b=s.index(" names=reference(",a)
s=s[:a]+''' metadata.column_metadata('annotation')
 codes=resolve(snapshot.sources['incident'],{'open'})
 recent=reference('SELECT TOP 20 CustomerId FROM dbo.Incident WHERE CustomerIdType=? AND CustomerId IS NOT NULL AND StateCode IN ('+','.join('?' for _ in codes)+') ORDER BY CreatedOn DESC,IncidentId DESC',[snapshot.entity_codes['account'],*codes])
 from collections import Counter
 frequency=Counter(str(r['CustomerId']) for r in recent)
 candidate=next((v for v,n in frequency.items() if n>=2),None)
 customers=[dict(CustomerId=candidate)] if candidate else []
'''+s[b:]
a=s.index(' # Stop at28');b=s.index(' report[\'result\']',a)
s=s[:a]+s[b:]
(out/'b_row2_body.py').write_text(s,encoding='utf-8')
r=(out/'run_b_followup.py').read_text(encoding='utf-8').replace("str(OUT/'b_followup_body.py')","str(OUT/'b_row2_body.py')")
(out/'run_b_row2.py').write_text(r,encoding='utf-8')
