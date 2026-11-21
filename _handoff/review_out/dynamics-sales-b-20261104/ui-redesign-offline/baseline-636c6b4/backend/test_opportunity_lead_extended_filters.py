"""Offline reproducing test for Commit C: extending filters to opportunity, lead, text search, unpursued leads."""
import unittest
from types import SimpleNamespace

from app.sql_agent.conversational_agent import _semantic_schema
from app.sql_agent.semantic_request import parse_request
from app.sql_agent.semantic_request import Predicate


class TestOpportunityLeadExtendedFilters(unittest.TestCase):

    def setUp(self):
        self.doc = {
            'state': {
                'status_choices': {},
                'has_current': False,
                'has_customer_scope': False,
                'has_document_scope': False,
                'pending': False,
                'subject': False,
                'list_rows': 0,
                'sales_contract': True,
            },
            'request': {'schema': ['incident', 'opportunity', 'lead']},
        }

    def test_schema_includes_extended_operations_and_fields(self):
        schema = _semantic_schema(self.doc)
        op_enums = schema['schema']['properties']['operation']['enum']
        self.assertIn('sum', op_enums)
        self.assertIn('unpursued_leads', op_enums)
        self.assertIn('subject_ticket_rank', op_enums)

        req_fields = schema['schema']['properties']['requested_field']['enum']
        self.assertIn('unpursued', req_fields)
        self.assertIn('subject_rank', req_fields)

    def test_license_keyword_is_text_search_not_role_ambiguous(self):
        snapshot = SimpleNamespace(
            sources={
                'incident': {
                    'physical_name': 'Incident',
                    'columns': ['IncidentId', 'Title', 'Description', 'CreatedOn', 'StateCode', 'StatusCode'],
                    'id_column': 'IncidentId',
                    'option_values': {
                        'StateCode': {'status': 'observed_metadata_unambiguous', 'values': [{'value': 0, 'label': 'فعال'}]},
                        'StatusCode': {'status': 'observed_metadata_unambiguous', 'values': [{'value': 1, 'label': 'در حال بررسی'}]},
                    },
                    'semantic': {
                        'aliases_fa': ['تیکت', 'تیکت‌ها'],
                        'status_aliases': {'باز': {'column': 'StateCode', 'values': (0,)}},
                    }
                }
            },
            relationships=[],
            chat_entities=['incident'],
            catalog_version='v1',
            semantic_version='v1',
        )
        req = parse_request('تیکت‌های لایسنس', snapshot)
        self.assertNotEqual(req.issue, 'role_ambiguous')
        self.assertTrue(any(p.column == 'Title' and p.operator == 'like' and 'لایسنس' in p.values[0] for p in req.predicates))


if __name__ == '__main__':
    unittest.main()
