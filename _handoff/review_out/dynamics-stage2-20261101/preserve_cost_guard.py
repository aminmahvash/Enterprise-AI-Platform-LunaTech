from pathlib import Path
r=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=r/'backend/app/services/chat_service.py';s=p.read_text(encoding='utf-8')
condition="time_filter is None:"
full="(time_filter is None or getattr(time_filter,'preset','all')=='all' and not getattr(time_filter,'start',None) and not getattr(time_filter,'end',None)):"
start=s.index("        if owner_scope and getattr(principal,'catalog_questions',False) and date_filter in")
at=s.index(condition,start);s=s[:at]+s[at:].replace(condition,full,1)
start=s.index("        if semantic_request is not None and date_filter in (None,'','all') and time_filter is None:");end=s.index('        from app.services.timefilter import has_temporal_filter',start)
block=s[start:end];s=s[:start]+s[end:]
block=block.replace("if semantic_request is not None and date_filter in (None,'','all') and time_filter is None:","if semantic_request is not None and not temporal_scope:")
anchor="        if prepared and prepared['method'] == 'clarify_open_incidents':"
assert s.count(anchor)==1;s=s.replace(anchor,block+anchor)
p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/test_stage2_owner_tools.py';s=p.read_text(encoding='utf-8');old="""                self.assertEqual(r['meta']['status'],'done',r['meta'])
                self.assertEqual(r['table']['rows'],[{'total_count':count}])""";new="""                if 'کل' in q:
                    # Existing resource guard is mandatory; SELECT permission is not cost approval.
                    self.assertEqual(r['meta']['status'],'unsupported',r['meta'])
                    self.assertEqual(r['meta']['reason'],'full_count_cost_unverified')
                    self.assertEqual(self.calls,[])
                    continue
                self.assertEqual(r['meta']['status'],'done',r['meta'])
                self.assertEqual(r['table']['rows'],[{'total_count':count}])""";assert s.count(old)==1;s=s.replace(old,new);p.write_text(s,encoding='utf-8',newline='\n')
