"""Test sort order direction, status validation, and field separation (Commit A)."""
import unittest
from types import SimpleNamespace

from app.sql_agent.incident_natural import order_sql
from app.sql_agent.formatter import _FIELD_LABELS
from app.sql_agent.conversational_agent import _semantic_schema


class TestSortAndDirection(unittest.TestCase):

    def setUp(self):
        self.policy = {
            'created_column': 'CreatedOn',
            'key_column': 'IncidentId',
            'priority_values': (1, 2, 3),
            'list_fields': ['IncidentId', 'Title', 'CreatedOn', 'OwnerIdName'],
        }

    def test_order_sql_asc(self):
        req = SimpleNamespace(sort_by='created_asc')
        sql = order_sql(req, self.policy)
        self.assertEqual(sql, '[CreatedOn] ASC, [IncidentId] ASC')

    def test_order_sql_desc(self):
        req = SimpleNamespace(sort_by='created_desc')
        sql = order_sql(req, self.policy)
        self.assertEqual(sql, '[CreatedOn] DESC, [IncidentId] DESC')

    def test_order_sql_oldest(self):
        req = SimpleNamespace(sort_by='oldest')
        sql = order_sql(req, self.policy)
        self.assertEqual(sql, '[CreatedOn] ASC, [IncidentId] ASC')

    def test_order_sql_priority(self):
        req = SimpleNamespace(sort_by='priority')
        sql = order_sql(req, self.policy)
        self.assertTrue(sql.startswith('CASE WHEN [PriorityCode] = 1 THEN 0'))
        self.assertTrue(sql.endswith('[CreatedOn] DESC, [IncidentId] DESC'))

    def test_formatter_owner_and_createdby_separated(self):
        self.assertEqual(_FIELD_LABELS.get('owneridname'), 'مالک')
        self.assertEqual(_FIELD_LABELS.get('createdbyname'), 'ثبت‌کننده')
        self.assertEqual(_FIELD_LABELS.get('estimatedvalue'), 'مبلغ تخمینی (ریال)')

    def test_semantic_schema_sort_choices(self):
        doc = {
            'state': {
                'status_choices': {},
                'has_current': False,
                'has_customer_scope': False,
                'has_document_scope': False,
                'pending': False,
                'subject': False,
                'list_rows': 0,
            },
            'request': {'schema': ['incident', 'opportunity', 'lead']},
        }
        schema = _semantic_schema(doc)
        sort_enums = schema['schema']['properties']['sort']['enum']
        self.assertIn('created_asc', sort_enums)
        self.assertIn('created_desc', sort_enums)
        self.assertIn('amount_desc', sort_enums)
        self.assertIn('amount_asc', sort_enums)


if __name__ == '__main__':
    unittest.main()
