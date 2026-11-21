from pathlib import Path
r=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=r/'backend/app/sql_agent/semantic_catalog.py';s=p.read_text(encoding='utf-8')
old="        relations=tuple(r for r in relations if r['from'] in sources and r['to'] in sources)"
new="""        # Metadata discovery in 497a82f is not approval to activate new JOINs.
        # Current-record notes use typed predicates; sales list/count tools need no new JOIN.
        metadata_only_edges={'opportunity_lead','lead_qualifying_opportunity',
                             'annotation_object_opportunity','annotation_object_lead'}
        relations=tuple(r for r in relations if r['from'] in sources and r['to'] in sources
                        and r['name'] not in metadata_only_edges)"""
assert s.count(old)==1;s=s.replace(old,new)
old='            if check_data and self.reader and not global_stop:'
new="""            if check_data and key in ('activitypointer','annotation'):
                # No unrelated activity/note row is probed from the admin panel.
                data=dict(status='record_scope_required',checked_at=None)
            elif check_data and self.reader and not global_stop:"""
assert s.count(old)==1;s=s.replace(old,new);p.write_text(s,encoding='utf-8',newline='\n')
