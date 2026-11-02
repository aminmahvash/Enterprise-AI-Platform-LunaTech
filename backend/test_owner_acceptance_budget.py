"""Explicit 150+50 enrollment, with legacy budgets preserved; all I/O synthetic."""
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import tempfile
import io
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.sql_agent import owner_enrollment, owner_runtime
from app.sql_agent.sql_budget import BudgetStore, SqlBudget, SqlBudgetDenied, BudgetConnection
from test_stage2_security import Enrollment, Native, synthetic_codec


NEW = dict(automatic=150, owner=50, total=200)
OLD = dict(automatic=50, owner=10, total=60)
REAL_REVIEW_DOCUMENT = owner_enrollment.review_document


class AcceptanceBudget(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(); self.addCleanup(self.folder.cleanup)
        self.now = datetime.now(timezone.utc)
        self.store = BudgetStore(Path(self.folder.name)/'synthetic.json', codec=synthetic_codec)

    def budget(self, limits):
        budget = SqlBudget(self.store, 'a'*32, 'scope', clock=lambda:self.now, limits=limits)
        budget.initialize(self.now, self.now+timedelta(hours=1), create=True)
        budget.activate()
        return budget

    def test_new_last_attempt_and_overflow_are_enforced_before_native(self):
        budget = self.budget(NEW); native = Native()
        connection = BudgetConnection(native, budget, actor='automatic')
        for _ in range(150): connection.cursor().execute('SELECT 1')
        with self.assertRaises(SqlBudgetDenied): connection.cursor().execute('SELECT 1')
        self.assertEqual(len(native.calls), 150)
        self.assertEqual((budget.inspect()['automatic'], budget.inspect()['owner']), (150, 0))
        owner = BudgetConnection(native, budget, actor='owner')
        with self.assertRaises(SqlBudgetDenied): owner.cursor().execute('SELECT 1')
        budget.claim_owner()
        with self.assertRaises(SqlBudgetDenied): connection.cursor().execute('SELECT 1')
        for _ in range(50): owner.cursor().execute('SELECT 1')
        with self.assertRaises(SqlBudgetDenied): owner.cursor().execute('SELECT 1')
        state = budget.inspect()
        self.assertEqual((state['automatic'], state['owner'], len(native.calls)), (150, 50, 200))
        self.assertEqual(sum(state['attempts'].values()), 200)

    def test_legacy_budget_never_upgrades_and_reopen_keeps_limit(self):
        budget = self.budget(OLD); native = Native(); connection = BudgetConnection(native, budget)
        for _ in range(50): connection.cursor().execute('SELECT 1')
        before = self.store.path.read_bytes()
        reopened = SqlBudget(self.store, 'a'*32, 'scope', limits=OLD)
        self.assertEqual(reopened.inspect()['limits'], OLD)
        with self.assertRaises(SqlBudgetDenied): BudgetConnection(native, reopened).cursor().execute('SELECT 1')
        with self.assertRaises(SqlBudgetDenied): SqlBudget(self.store, 'a'*32, 'scope', limits=NEW).inspect()
        self.assertEqual(before, self.store.path.read_bytes())
        self.assertEqual(len(native.calls), 50)

    def test_higher_unknown_and_malformed_limits_fail_without_state(self):
        for limits in (dict(automatic=151, owner=50, total=201), dict(automatic=150, owner=51, total=201),
                       dict(automatic=150, owner=50, total=999), dict(automatic=True, owner=50, total=51),
                       dict(automatic=150, owner=50, total=200, extra=1)):
            with self.subTest(limits=limits), self.assertRaises(SqlBudgetDenied):
                SqlBudget(self.store, 'a'*32, 'scope', limits=limits)
        self.assertFalse(self.store.path.exists())

    def test_failure_consumes_one_attempt_and_expiry_scope_still_stop_before_send(self):
        budget = self.budget(NEW); native = Native(); native.fail_data = True
        connection = BudgetConnection(native, budget)
        with self.assertRaises(RuntimeError): connection.cursor().execute('SELECT 1')
        state = budget.inspect()
        self.assertEqual((state['automatic'], len(state['failed_ids']), len(native.calls)), (1, 1, 1))
        native.fail_data = False
        budget.scope_check = lambda:'changed'
        with self.assertRaises(SqlBudgetDenied): connection.cursor().execute('SELECT 1')
        budget.scope_check = lambda:'scope'; self.now += timedelta(hours=2)
        with self.assertRaises(SqlBudgetDenied): connection.cursor().execute('SELECT 1')
        self.assertEqual(len(native.calls), 1)


class OfficialEnrollment(Enrollment):
    def setUp(self):
        super().setUp()
        self.document['limits'] = dict(NEW, statement_seconds=15, maximum_hours=4)
        self.write_review()

    def write_review(self):
        self.review.write_text(json.dumps(dict(review=self.document, review_hash=owner_enrollment.digest(self.document))))
        self.phrase = owner_enrollment.confirmation_for(owner_enrollment.digest(self.document))

    def test_formal_enrollment_issues_new_limit_and_registered_budget_matches_review(self):
        native = Native()
        with patch('pyodbc.connect', return_value=native):
            cfg, client = owner_runtime.setup_config(review=self.review, confirmation=self.phrase, keep_client=True)
        self.addCleanup(client.close)
        state = client.budget.inspect()
        self.assertEqual(state['limits'], NEW)
        self.assertEqual((state['automatic'], len(native.calls)), (13, 13))
        self.assertEqual(owner_enrollment.registered_budget(cfg).inspect()['limits'], NEW)
        with self.assertRaisesRegex(PermissionError, 'EXPLICIT_OWNER_HANDOFF_REQUIRED'):
            owner_enrollment.claim_owner_reserve('wrong')
        self.assertEqual(client.budget.inspect()['phase'], 'automatic')
        owner_enrollment.claim_owner_reserve('OWNER RESERVE '+cfg['review_hash'])
        self.assertEqual(client.budget.inspect()['phase'], 'owner')

    def test_invalid_policy_or_altered_digest_never_sends_preflight(self):
        previous = self.owner.read_bytes()
        with patch('pyodbc.connect') as opened:
            self.document['limits']['automatic'] = 151; self.document['limits']['total'] = 201
            self.write_review()
            with self.assertRaises(SqlBudgetDenied): owner_runtime.setup_config(review=self.review, confirmation=self.phrase)
            self.review.write_text(json.dumps(dict(review=self.document, review_hash='0'*64)))
            with self.assertRaisesRegex(PermissionError, 'INVALID_ENROLLMENT_REVIEW'):
                owner_runtime.setup_config(review=self.review, confirmation=self.phrase)
            opened.assert_not_called()
        self.assertEqual(self.owner.read_bytes(), previous)
        self.assertFalse((self.root/'enrollment-pending.synthetic.json').exists())

    def test_real_review_builder_declares_new_policy_without_sql(self):
        snapshot = owner_enrollment.restricted_snapshot()
        profile = dict(id='synthetic', provider='custom', model='openai/gpt-oss-120b',
                       base_url='https://api.groq.com/openai/v1', api_key='SYNTHETIC_CREDENTIAL')
        pair, sid = 'synthetic:synthetic', 'S-1-5-21-111-222-333-500'
        self.previous.update(owner_sid=sid, profile_owner=pair, profile_id=profile['id'],
            profile_hash=owner_runtime.fingerprint(json.dumps(profile, sort_keys=True)),
            dsn_hash=owner_runtime.fingerprint(self.settings.sql_agent_readonly_dsn))
        store = Mock(); store.apply.return_value = snapshot
        with patch.object(owner_runtime, 'existing_profile', return_value=(pair, profile)), \
             patch.object(owner_runtime, 'owner_sid', return_value=sid), \
             patch('app.sql_agent.semantic_catalog.SemanticCatalogStore', return_value=store), \
             patch('pyodbc.connect') as opened:
            document, _, _ = REAL_REVIEW_DOCUMENT(self.settings)
            opened.assert_not_called()
        self.assertEqual(document['limits'], dict(NEW, statement_seconds=15, maximum_hours=4))

    def test_issued_legacy_review_reopens_with_its_own_smaller_limit(self):
        self.document['limits'] = dict(OLD, statement_seconds=15, maximum_hours=4)
        self.write_review()
        with patch('pyodbc.connect', return_value=Native()):
            cfg, client = owner_runtime.setup_config(review=self.review, confirmation=self.phrase, keep_client=True)
        self.addCleanup(client.close)
        self.assertEqual(owner_enrollment.registered_budget(cfg).inspect()['limits'], OLD)


class LauncherStartup(unittest.TestCase):
    def test_personal_enrollment_client_reaches_official_build_without_new_sql(self):
        import run_owner_pilot as launcher
        from test_owner_launcher_diagnostics import Output
        with tempfile.TemporaryDirectory() as folder:
            review = Path(folder)/'review.json'
            document = dict(limits=dict(NEW, statement_seconds=15, maximum_hours=4))
            review_hash = owner_enrollment.digest(document)
            review.write_text(json.dumps(dict(review=document, review_hash=review_hash)))
            cfg = dict(authorized_until=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat())
            client, app, server, listener = Mock(), Mock(), Mock(), Mock()
            with patch.object(sys, 'argv', ['run_owner_pilot', '--enroll-review', str(review)]), \
                 patch.object(sys, 'stdout', Output()) as output, patch.object(sys.stdin, 'isatty', return_value=True), \
                 patch('builtins.input', return_value=owner_enrollment.confirmation_for(review_hash)), \
                 patch.object(owner_runtime, 'setup_config', return_value=(cfg, client)) as setup, \
                 patch.object(owner_runtime, 'load_config', return_value=cfg), \
                 patch.object(owner_runtime, 'build_runtime', return_value=app) as build, \
                 patch.object(launcher, 'loopback_listener', return_value=listener), \
                 patch.object(launcher.atexit, 'register'), patch.object(launcher.shutil, 'which', return_value='synthetic-node'), \
                 patch.object(launcher.subprocess, 'run', return_value=SimpleNamespace(returncode=0)), \
                 patch.object(launcher.threading, 'Thread'), patch('uvicorn.Server', return_value=server), \
                 patch('pyodbc.connect') as opened:
                launcher.main()
                build.assert_called_once_with(18001, preflight_client=client)
                self.assertTrue(setup.call_args.kwargs['keep_client'])
                self.assertIn('150+50 quota', output.getvalue())
                server.run.assert_called_once_with(sockets=[listener])
                opened.assert_not_called()


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([loader.loadTestsFromTestCase(AcceptanceBudget),
        *(OfficialEnrollment(name) for name in OfficialEnrollment.__dict__ if name.startswith('test_')),
        loader.loadTestsFromTestCase(LauncherStartup)])


if __name__ == '__main__': unittest.main()
