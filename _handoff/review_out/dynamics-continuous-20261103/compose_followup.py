from pathlib import Path
out=Path(__file__).parent;s=(out/'b_acceptance_body.py').read_text(encoding='utf-8')
s=s.replace("'b-acceptance.json'","'b-followup-final.json'")
a=s.index(' # Confirm the organization');b=s.index(' # One bounded customer candidate');s=s[:a]+s[b:]
s=s.replace("report['result']='PASS' if all(i['result']=='PASS' for i in report['cases']) else 'PARTIAL'", """
 # Independent latest and list-reference checks through real SSE on the new B build.
 rr=reference('SELECT TOP 1 IncidentId FROM dbo.Incident ORDER BY CreatedOn DESC,IncidentId DESC')
 latest,item=ask('latest_sse','آخرین تیکت',stream=True);expected=[str(r['IncidentId']).lower() for r in rr];matched(item,ids(latest,'IncidentId')==expected)
 detail,item=ask('first_detail_sse','اولی را توضیح بده',latest['session_id'],True);matched(item,ids(detail,'IncidentId')==expected)
 value,item=ask('active_accounts','فهرست مشتریان فعال')
 req=parse_request('فهرست مشتریان فعال',snapshot);codes=next(p.values for p in req.predicates if p.column=='StateCode')
 rr=reference('SELECT TOP 10 AccountId FROM dbo.Account WHERE StateCode IN ('+','.join('?' for _ in codes)+') ORDER BY AccountId DESC',list(codes))
 matched(item,ids(value,'AccountId')==[str(r['AccountId']).lower() for r in rr])
 report['result']='PASS' if all(i['result']=='PASS' for i in report['cases']) else 'PARTIAL'
""")
s=s.replace(' # One bounded customer candidate', ' from app.sql_agent.semantic_request import parse_request\n # One bounded customer candidate')
(out/'b_followup_body.py').write_text(s,encoding='utf-8')
r=(out/'run_b_acceptance.py').read_text(encoding='utf-8').replace("str(OUT/'b_acceptance_body.py')","str(OUT/'b_followup_body.py')")
(out/'run_b_followup.py').write_text(r,encoding='utf-8')

