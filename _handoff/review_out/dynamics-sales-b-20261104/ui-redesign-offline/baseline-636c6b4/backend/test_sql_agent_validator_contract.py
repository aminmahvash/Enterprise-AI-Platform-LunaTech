"""Real parser, loader and prompt; no model, settings, DB or network."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / '.venv/Lib/site-packages')]
from app.sql_agent import catalog, prompts
from app.sql_agent.validator import SqlValidationError, validate_and_bound
import sqlglot
from sqlglot import exp


class ValidatorContract(unittest.TestCase):
    def setUp(self):
        with patch.object(catalog, '_CONFIG_PATH', ROOT / 'nonexistent-test-selection.json'):
            self.pilot_snapshot = catalog.get_active_sources()
        # Parser relationship positives use explicitly synthetic approvals.
        # The real installation's unconfirmed edges remain disabled below.
        self.snapshot = catalog.ActiveSourcesSnapshot(self.pilot_snapshot.sources,
            tuple(dict(r, pilot_enabled=True) for r in catalog.relationships()))

    def validate(self, sql, snapshot=None):
        return validate_and_bound(sql, snapshot=self.snapshot if snapshot is None else snapshot)

    def test_positive_scope_and_literals(self):
        for sql in ["SELECT Name FROM Account", "SELECT COUNT(*) AS n FROM Account",
            "SELECT '-- /* */' AS x", "SELECT N'a''--b' AS x",
            "WITH x AS (SELECT Name FROM Account) SELECT Name FROM x",
            "SELECT t.Name FROM (SELECT Name FROM Account) t",
            "SELECT a.Name FROM Account a WHERE EXISTS (SELECT 1 FROM Contact c WHERE c.ParentCustomerId=a.AccountId)",
            "SELECT i.TicketNumber FROM Incident i JOIN Account a ON i.CustomerId=a.AccountId WHERE i.CustomerIdType=1",
            "SELECT i.TicketNumber FROM Incident i WHERE NOT EXISTS (SELECT 1 FROM AnnotationBase a WHERE a.ObjectId=i.IncidentId AND a.ObjectTypeCode=112)",
            "SELECT i.TicketNumber FROM Incident i JOIN AnnotationBase a ON a.ObjectId=i.IncidentId AND a.ObjectTypeCode=112"]:
            with self.subTest(sql=sql):
                self.validate(sql)

    def test_exists_polymorphic_or_bypass(self):
        sql = '''SELECT i.TicketNumber FROM Incident i WHERE EXISTS (
            SELECT 1 FROM Account a
            WHERE (a.AccountId = i.CustomerId AND i.CustomerIdType = 1) OR 1 = 1)'''
        with self.assertRaises(SqlValidationError):
            self.validate(sql)
        prefix = 'SELECT i.TicketNumber FROM Incident i WHERE EXISTS (SELECT 1 FROM Account a WHERE '
        relation = 'a.AccountId=i.CustomerId'
        self.validate(prefix + relation + ' AND i.CustomerIdType=1)')
        self.validate(prefix + relation + " AND i.CustomerIdType=1 AND (a.Name=N'x' OR a.Name=N'y'))")
        for condition in [relation, relation + ' AND i.CustomerIdType=2',
                          relation + ' AND (i.CustomerIdType=1 OR 1=1)',
                          'a.AccountId=i.OwnerId', 'NOT (' + relation + ')']:
            with self.subTest(condition=condition), self.assertRaises(SqlValidationError):
                self.validate(prefix + condition + ')')

    def test_parent_types_and_scope_identity(self):
        self.validate("SELECT a.Subject FROM ActivityPointerBase a JOIN Account c ON a.RegardingObjectId=c.AccountId WHERE a.RegardingObjectTypeCode=1")
        self.validate("SELECT a.Name FROM Account a WHERE EXISTS (SELECT 1 FROM Contact a WHERE a.ParentCustomerId IS NOT NULL)")
        for predicate in ['i.CustomerIdType=1 AND NOT i.CustomerIdType=1',
                          'i.CustomerIdType=1 AND i.CustomerIdType<>1',
                          'i.CustomerIdType IN (1)', 'a.AccountId=1']:
            with self.subTest(predicate=predicate), self.assertRaises(SqlValidationError):
                self.validate('SELECT i.Title FROM Incident i JOIN Account a ON i.CustomerId=a.AccountId WHERE ' + predicate)

    def test_correlated_parent_must_restrict_outer_rows(self):
        predicate = 'a.ObjectId=i.IncidentId AND a.ObjectTypeCode=112'
        exists = 'EXISTS (SELECT 1 FROM Incident i WHERE ' + predicate + ')'
        self.validate('SELECT a.NoteText FROM AnnotationBase a WHERE ' + exists)
        for condition in [exists + ' OR 1=1', 'NOT ' + exists,
                          '1=1 OR (' + exists + ')',
                          'EXISTS (SELECT 1 FROM Incident i WHERE ' + predicate + ' HAVING 1=1)',
                          'EXISTS (SELECT COUNT(*) FROM Incident i WHERE ' + predicate + ')']:
            with self.subTest(condition=condition), self.assertRaises(SqlValidationError):
                self.validate('SELECT a.NoteText FROM AnnotationBase a WHERE ' + condition)

    def test_negative_rules(self):
        for sql in ["SELECT * FROM Account", "SELECT a.* FROM Account a", "SELECT Name FROM unapproved.Account",
            "SELECT SUM(*) FROM Account", "SELECT COUNT(a.*) FROM Account a", "SELECT Name FROM Account UNION SELECT FullName FROM Contact",
            "SELECT Name FROM otherdb.dbo.Account", "SELECT otherdb.dbo.Account.Name FROM Account",
            "SELECT Name FROM Unknown", "SELECT Secret FROM Account", "SELECT Name INTO x FROM Account",
            "SELECT a.Name FROM Account a JOIN Contact c ON a.AccountId=c.ContactId",
            "SELECT i.Title FROM Incident i JOIN Account a ON i.CustomerId=a.AccountId",
            "SELECT i.Title FROM Incident i JOIN Account a ON i.CustomerId=a.AccountId WHERE i.CustomerIdType=2",
            "SELECT i.Title FROM Incident i JOIN Account a ON i.CustomerId=a.AccountId WHERE i.CustomerIdType=1 OR 1=1",
            "SELECT i.Title FROM Incident i JOIN Account a ON i.CustomerId=a.AccountId WHERE i.CustomerIdType=1 AND i.CustomerIdType=2",
            "SELECT NoteText FROM AnnotationBase", "SELECT Description FROM ActivityPointerBase",
            "SELECT Name FROM Account --x", "SELECT TOP (0) Name FROM Account", "SELECT TOP (10) PERCENT Name FROM Account",
            "WITH x AS (SELECT Name FROM Account) SELECT Secret FROM x",
            "SELECT CreatedOn FROM Account a JOIN Contact c ON c.ParentCustomerId=a.AccountId",
            "SELECT a.Name FROM Account a WHERE EXISTS (SELECT 1 FROM Contact a WHERE a.AccountId=1)",
            "SELECT i.Title FROM Incident i LEFT JOIN Account a ON i.CustomerId=a.AccountId WHERE i.CustomerIdType=1"]:
            with self.subTest(sql=sql), self.assertRaises(SqlValidationError):
                self.validate(sql)

    def test_selection_and_bounds(self):
        empty = catalog.ActiveSourcesSnapshot({}, ())
        with self.assertRaises(SqlValidationError):
            self.validate('SELECT Name FROM Account', empty)
        selected = catalog.ActiveSourcesSnapshot({'account': {'physical_name': 'Account', 'columns': ('AccountId',)}}, ())
        for sql in ['SELECT Name FROM Account', 'WITH x AS (SELECT Name FROM Account) SELECT Name FROM x']:
            with self.assertRaises(SqlValidationError):
                self.validate(sql, selected)
        bounded = self.validate('SELECT Name FROM Account WHERE AccountId IN (SELECT MIN(AccountId) FROM Account)')
        self.assertIsNotNone(sqlglot.parse_one(bounded, read='tsql').args.get('limit'))
        self.assertNotIn('TOP', self.validate('SELECT COUNT(*) FROM Account'))
        computed = self.validate('WITH x AS (SELECT CustomerIdName, COUNT(*) AS n FROM Incident GROUP BY CustomerIdName) SELECT AVG(n) FROM x')
        self.assertNotIn('TOP', computed)
        self.assertIn('TOP 200', self.validate('SELECT COUNT(*) OVER () AS n, Name FROM Account'))
        for bound in [0, -1, True]:
            with self.assertRaises(SqlValidationError):
                validate_and_bound('SELECT Name FROM Account', max_rows=bound, snapshot=self.snapshot)

    def test_order_alias_and_correlated_column_boundaries(self):
        selected = catalog.ActiveSourcesSnapshot({
            'account': dict(self.snapshot.sources['account'], columns=('Name',)),
        }, ())
        self.validate('SELECT Name AS CreatedOn FROM Account ORDER BY CreatedOn DESC', selected)
        for sql in [
            'SELECT Name AS CreatedOn FROM Account ORDER BY DATEPART(year, CreatedOn)',
            'SELECT Name AS CreatedOn FROM Account ORDER BY ROW_NUMBER() OVER (ORDER BY CreatedOn)',
            'SELECT Name AS CreatedOn, ROW_NUMBER() OVER (ORDER BY CreatedOn) AS n FROM Account',
        ]:
            with self.subTest(sql=sql), self.assertRaises(SqlValidationError):
                self.validate(sql, selected)
        selected = catalog.ActiveSourcesSnapshot({
            'account': dict(self.snapshot.sources['account'], columns=('AccountId', 'Name', 'CreatedOn')),
            'contact': dict(self.snapshot.sources['contact'], columns=('ContactId', 'ParentCustomerId')),
        }, tuple(r for r in self.snapshot.relationships if r['name'] == 'contact_parent_account'))
        self.validate("SELECT a.Name FROM Account a WHERE EXISTS (SELECT 1 FROM Contact c WHERE a.CreatedOn > '2020-01-01')", selected)
        for query in [
            "SELECT a.Name FROM Account a WHERE EXISTS (SELECT 1 FROM Contact c WHERE CreatedOn > '2020-01-01')",
            "SELECT a.Name FROM Account a WHERE EXISTS (SELECT 1 FROM Contact c WHERE c.CreatedOn > '2020-01-01')",
            "WITH x AS (SELECT CreatedOn FROM Contact) SELECT CreatedOn FROM x",
            "SELECT t.CreatedOn FROM (SELECT CreatedOn FROM Contact) t",
        ]:
            with self.subTest(query=query), self.assertRaises(SqlValidationError):
                self.validate(query, selected)

    def test_examples_and_size(self):
        self.assertLessEqual(len(prompts.rendered_examples(self.snapshot)), 8)
        for _, sql in prompts.rendered_examples(self.snapshot):
            self.validate(sql)
        from app.services import crm_vocabulary
        sizes = {}
        for name, snap in [('default', self.pilot_snapshot), ('empty', catalog.ActiveSourcesSnapshot({}, ())),
            ('minimum', catalog.ActiveSourcesSnapshot({'account': self.snapshot.sources['account']}, ()))]:
            text = prompts.build_system_prompt('2026-09-02', '1405-06-11', 'ندارد', snapshot=snap)
            sizes[name] = len(text)
            for _, sql in prompts.rendered_examples(snap):
                self.assertIn(sql, text)
                self.validate(sql, snap)
            if name == 'empty':
                self.assertFalse(prompts.rendered_examples(snap))
                self.assertNotIn('SQL=dbo.Account', text)
            if name == 'default':
                options = snap.sources['opportunity'].get('option_values', {}).get('StatusCode')
                if options:
                    for value in options['values']:
                        self.assertIn(str(value['value'])+'='+value['label'],text)
                    # Old catalogs still render the original vocabulary with
                    # its explicit installation-unverified qualification.
                    legacy = catalog.ActiveSourcesSnapshot({'opportunity':dict(snap.sources['opportunity'],option_values={})},())
                    fallback=prompts.build_system_prompt('2026-09-02','1405-06-11','ندارد',snapshot=legacy)
                    self.assertIn(str(crm_vocabulary.OPPORTUNITY_STATUS_CODES),fallback)
                    self.assertIn('not installation-verified',fallback)
                else:
                    self.assertIn(str(crm_vocabulary.OPPORTUNITY_STATUS_CODES), text)
        print('PROMPT_CHARACTERS', sizes)

    def test_derived_output_alias_arity(self):
        self.validate('WITH x(label) AS (SELECT Name FROM Account) SELECT label FROM x')
        self.validate('SELECT x.label FROM (SELECT Name FROM Account) x(label)')
        for sql in [
            'WITH x(label, invented) AS (SELECT Name FROM Account) SELECT invented FROM x',
            'SELECT x.invented FROM (SELECT Name FROM Account) x(label, invented)',
        ]:
            with self.subTest(sql=sql), self.assertRaises(SqlValidationError):
                self.validate(sql)

    def test_verified_schema_only_and_ast_canonicalization(self):
        for sql in ['SELECT Name FROM Account', 'SELECT Name FROM dbo.Account']:
            bounded = self.validate(sql, self.pilot_snapshot)
            table = next(sqlglot.parse_one(bounded,read='tsql').find_all(exp.Table))
            self.assertEqual((table.db,table.name),('dbo','Account'))
        for sql in ['SELECT Name FROM other.Account','SELECT Name FROM LunaGroup_MSCRM.dbo.Account']:
            with self.subTest(sql=sql),self.assertRaises(SqlValidationError):
                self.validate(sql, self.pilot_snapshot)
        legacy = catalog.ActiveSourcesSnapshot({'account':{'physical_name':'Account','columns':('Name',)}},())
        with self.assertRaises(SqlValidationError):
            self.validate('SELECT Name FROM dbo.Account',legacy)

    def test_pilot_blocks_unconfirmed_relationships_and_columns(self):
        # Stored metadata may contain approved Lead/note edges; these tested account/contact/activity edges remain unapproved.
        self.assertFalse(any(r['name'] in ('incident_customer_account','incident_customer_contact','incident_owner_systemuser','contact_parent_account','annotation_object_incident','activitypointer_regarding_incident','opportunity_customer_account') for r in self.pilot_snapshot.relationships))
        for sql in [
            'SELECT CloseBy FROM OpportunityBase',
            'SELECT o.OwnerIdName FROM OpportunityBase o',
            'SELECT c.FullName FROM Contact c JOIN Account a ON c.ParentCustomerId=a.AccountId',
            'SELECT o.Name FROM OpportunityBase o JOIN Account a ON o.CustomerId=a.AccountId',
            'SELECT a.NoteText FROM AnnotationBase a JOIN Incident i ON a.ObjectId=i.IncidentId WHERE a.ObjectTypeCode=112',
            'SELECT a.Subject FROM ActivityPointerBase a JOIN Incident i ON a.RegardingObjectId=i.IncidentId WHERE a.RegardingObjectTypeCode=112',
            'SELECT FullName FROM Contact WHERE ParentCustomerId IN (SELECT AccountId FROM Account)',
            'SELECT Name, (SELECT COUNT(*) FROM Contact) AS n FROM Account',
            'WITH c AS (SELECT ParentCustomerId FROM Contact) SELECT Name FROM Account WHERE AccountId IN (SELECT ParentCustomerId FROM c)',
            'SELECT ContactId FROM Contact WHERE ParentCustomerId IN (SELECT ContactId FROM Contact)',
            'WITH c AS (SELECT ContactId, ParentCustomerId FROM Contact) SELECT ContactId FROM c WHERE ParentCustomerId IN (SELECT ContactId FROM c)',
        ]:
            with self.subTest(sql=sql), self.assertRaises(SqlValidationError):
                self.validate(sql, self.pilot_snapshot)
        self.validate('SELECT TOP 20 AccountId, Name FROM Account ORDER BY AccountId', self.pilot_snapshot)
        self.validate('SELECT TOP 20 ContactId, FullName FROM Contact ORDER BY ContactId', self.pilot_snapshot)
        self.validate('WITH c AS (SELECT ContactId, FullName FROM Contact) SELECT FullName FROM c', self.pilot_snapshot)
        self.validate('SELECT c.FullName FROM (SELECT FullName FROM Contact) c', self.pilot_snapshot)
        text = prompts.build_system_prompt('2026-09-02', '1405-06-11', 'ندارد', snapshot=self.pilot_snapshot)
        self.assertNotIn('CloseBy', text)
        self.assertNotIn('JOIN incident.', text)
        for _, sql in prompts.rendered_examples(self.pilot_snapshot):
            self.validate(sql, self.pilot_snapshot)

    def test_inactive_column_in_every_clause(self):
        selected = catalog.ActiveSourcesSnapshot({
            'account': dict(self.snapshot.sources['account'], columns=('Name',)),
        }, ())
        self.validate('SELECT Name AS label FROM Account ORDER BY label', selected)
        self.validate('SELECT Name, COUNT(*) AS n FROM Account GROUP BY Name HAVING COUNT(*) > 0 ORDER BY Name', selected)
        for sql in [
            'SELECT AccountId FROM Account',
            "SELECT Name FROM Account WHERE AccountId IS NOT NULL",
            'SELECT Name FROM Account GROUP BY Name, AccountId',
            'SELECT Name FROM Account GROUP BY Name HAVING MAX(AccountId) IS NOT NULL',
            'SELECT Name FROM Account ORDER BY AccountId',
            'WITH x AS (SELECT AccountId AS Name FROM Account) SELECT Name FROM x',
            'SELECT x.Name FROM (SELECT AccountId AS Name FROM Account) x',
            'SELECT Name FROM Account a JOIN Account b ON a.AccountId=b.AccountId',
            'WITH x AS (SELECT * FROM Account) SELECT Name FROM x',
            'SELECT x.Name FROM (SELECT a.* FROM Account a) x',
        ]:
            with self.subTest(sql=sql), self.assertRaises(SqlValidationError):
                self.validate(sql, selected)


if __name__ == '__main__':
    unittest.main()
