from pathlib import Path
r=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=r/'backend/app/services/filter_coverage.py';s=p.read_text(encoding='utf-8');old="""        # Callers supply these only after resolving the actual metadata codes.
        return {'incident:' + c for c in (status_canonicals or [])} if statuses else set()""";new="""        from app.sql_agent.catalog import get_active_sources
        from app.sql_agent.incident_states import resolve
        intents=set(status_canonicals or [])
        try:expected=resolve(get_active_sources().sources['incident'],intents)
        except Exception:return set()
        if not intents or tuple(sorted(statuses or []))!=expected:return set()
        return {'incident:' + c for c in intents}""";assert old in s;s=s.replace(old,new);p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/test_stage2_owner_tools.py';s=p.read_text(encoding='utf-8');old="""            r=self.request('تعداد تیکتهای شرکت «'+NAME+'»',stream)
            self.assertEqual(r['table']['rows'],[{'total_count':4}],r['meta'])""";new="""            r=self.request('تعداد تیکتهای شرکت «'+NAME+'»',stream)
            self.assertEqual(r['meta']['status'],'done',r['meta'])
            self.assertEqual(r['table']['rows'],[{'total_count':4}],r['meta'])""";assert old in s;s=s.replace(old,new)
start=s.index('    def test_history_note_and_repair_sentinels_never_egress(self):');end=s.index('\ndef load_tests',start)
block=s[start:end];lines=block.splitlines();body=lines[1:];body=['    '+line for line in body]
block=lines[0]+"\n        for stream in (False,True):\n"+'\n'.join(body)+'\n';block=block.replace('self.current();','self.current(stream);').replace("self.request('آخرین یادداشتش چیست؟',False,sid)","self.request('آخرین یادداشتش چیست؟',stream,sid)").replace("self.request('داینامیکس را توضیح بده',False,sid)","self.request('داینامیکس را توضیح بده',stream,sid)")
s=s[:start]+block+s[end:];p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/test_stage2_fixture_launcher.py';s=p.read_text(encoding='utf-8');anchor="            self.assertEqual(rows,[{'total_count':0}])";s=s.replace(anchor,anchor+"\n            rows,_=golden._fake_sql_execute(None,'SELECT COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident WHERE CustomerId=?',[golden.GUID_ACCT_NIROO],'Incident',1)\n            self.assertEqual(rows,[{'total_count':0}])")
anchor='    def test_root_is_only_a_canonical_wrapper(self):'
s=s.replace(anchor,"""    def test_incident_coverage_rejects_a_wrong_state_binding(self):
        from app.services.filter_coverage import extract_question_conditions,conditions_from_query_plan,missing_conditions
        wanted=extract_question_conditions('فقط بازها',route='INCIDENT_CUSTOMER_SQL')
        wrong=conditions_from_query_plan(route='INCIDENT_CUSTOMER_SQL',statuses=[99],status_canonicals=['open'])
        self.assertEqual(missing_conditions(wanted,wrong),{'status':{'incident:open'}})

"""+anchor)
p.write_text(s,encoding='utf-8',newline='\n')
