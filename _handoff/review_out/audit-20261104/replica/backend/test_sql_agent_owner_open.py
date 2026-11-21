"""D1 owner definition, existing metadata and root predicates; no network."""
import unittest
from dataclasses import replace
import test_sql_agent_finding_a as offline
import test_sql_agent_owner_company as company
from app.sql_agent.semantic_request import parse_request


class OwnerOpen(unittest.TestCase):
    def setUp(self):
        company.OwnerCompany.setUp(self)
        self.settings.pilot_incident_status_templates=False
        self.principal.auth_source='explicit_owner_single_operator'
    ask=company.OwnerCompany.ask
    execute=company.OwnerCompany.execute

    def test_open_count_and_list_apply_state_zero_in_normal_and_sse(self):
        for question,count in (('چند تیکت باز داریم؟',True),('چنتا تیکت باز داریم؟',True),
                               ('تیکت‌های باز چندتاست؟',True),('تیکت‌های باز را نشان بده',False),
                               ('چند تیکت فعال داریم؟',True),('تیکت‌های فعال را نشان بده',False)):
            for stream in (False,True):
                with self.subTest(question=question,stream=stream):
                    self.calls.clear();r,a,t=self.ask(stream,question)
                    self.assertEqual(r['meta']['status'],'done',r)
                    self.assertEqual(len(self.calls),1)
                    self.assertEqual(self.calls[0][1],[0])
                    self.assertIn('[StateCode] = ?',self.calls[0][0])
                    self.assertNotIn('JOIN',self.calls[0][0])
                    self.assertEqual(r['meta']['answer_type'],'count' if count else 'list')
                    if count:self.assertEqual(r['table']['rows'],[{'total_count':3}])
                    else:self.assertEqual(len(r['table']['rows']),3)
                    self.provider.assert_not_called();self.agent.answer.assert_not_called()
                    history=self.service._sessions.get(r['session_id'])
                    self.assertEqual([m['role'] for m in history],['user','assistant'])
                    self.assertEqual(history[-1]['content'],a)
                    if t:self.assertEqual(t['status'],'done')

    def test_changed_metadata_stops_before_model_and_sql(self):
        sources={k:dict(v) for k,v in self.current_snapshot.sources.items()}
        sources['incident']['option_values']=dict(sources['incident']['option_values'])
        sources['incident']['option_values']['StateCode']=dict(status='unverified',values=[])
        self.current_snapshot=replace(self.current_snapshot,sources=sources)
        for question in ('چند تیکت باز داریم؟','تیکت‌های باز را نشان بده'):
            for stream in (False,True):
                self.calls.clear();r,a,t=self.ask(stream,question)
                self.assertNotEqual(r['meta']['status'],'done',r)
                self.assertEqual(self.calls,[])
                self.provider.assert_not_called();self.agent.answer.assert_not_called()

    def test_semantic_contract_distinguishes_state_from_reason(self):
        req=parse_request('فهرست تیکتهای باز',self.current_snapshot)
        self.assertEqual(req.issue,'')
        self.assertEqual([(p.column,p.values) for p in req.predicates],[('StateCode',(0,))])
        req=parse_request('فهرست تیکت با StatusCode=2',self.current_snapshot)
        self.assertEqual(req.issue,'')
        self.assertEqual([(p.column,p.values) for p in req.predicates],[('StatusCode',('2',))])

    def test_ambiguous_closed_label_has_no_model_or_sql(self):
        for stream in (False,True):
            self.calls.clear();r,a,t=self.ask(stream,'چند تیکت بسته داریم؟')
            self.assertIn(r['meta']['status'],('clarify','unsupported'))
            self.assertEqual(self.calls,[])
            self.provider.assert_not_called();self.agent.answer.assert_not_called()


if __name__=='__main__':unittest.main()
