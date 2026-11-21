"""Continuous counters are fresh/revocable; legacy histories never migrate."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch
from app.sql_agent.sql_budget import BudgetStore, SqlBudget, SqlBudgetDenied, BudgetConnection
from app.sql_agent.owner_session import OwnerSessions
from test_stage2_security import Native, synthetic_codec


class Continuous(unittest.TestCase):
    def test_no_pilot_deadline_quota_or_claim_but_revocation_stops_before_send(self):
        with tempfile.TemporaryDirectory() as folder:
            now=datetime.now(timezone.utc)
            store=BudgetStore(Path(folder)/'usage.json',codec=synthetic_codec)
            budget=SqlBudget(store,'a'*32,'scope',continuous=True,clock=lambda:now)
            budget.initialize_continuous(now,create=True)
            raw=Native();connection=BudgetConnection(raw,budget,actor='preflight')
            from app.sql_agent.sql_budget import sql_category
            with sql_category('preflight'):connection.cursor().execute('SELECT 1')
            budget.activate();connection.actor='runtime';now+=timedelta(days=30)
            for _ in range(205):connection.cursor().execute('SELECT 1')
            self.assertEqual(budget.inspect()['automatic'],206)
            self.assertIsNone(budget.inspect()['end']);self.assertIsNone(budget.inspect()['limits'])
            with self.assertRaises(SqlBudgetDenied):budget.claim_owner()
            before=len(raw.calls);budget.scope_check=lambda:(_ for _ in ()).throw(PermissionError('OWNER_ACCESS_REVOKED'))
            with self.assertRaises(PermissionError):connection.cursor().execute('SELECT 1')
            self.assertEqual(len(raw.calls),before)

    def test_legacy_file_cannot_be_read_as_continuous_or_upgraded(self):
        with tempfile.TemporaryDirectory() as folder:
            store=BudgetStore(Path(folder)/'legacy.json',codec=synthetic_codec)
            now=datetime.now(timezone.utc);old=SqlBudget(store,'a'*32,'scope')
            old.initialize(now,now+timedelta(hours=1),create=True);before=store.path.read_bytes()
            new=SqlBudget(store,'a'*32,'scope',continuous=True)
            with self.assertRaises(SqlBudgetDenied):new.inspect()
            self.assertEqual(before,store.path.read_bytes())

    def test_continuous_sessions_keep_single_use_tokens_without_four_hour_pilot(self):
        now=datetime.now(timezone.utc);sessions=OwnerSessions(object(),datetime.max.replace(tzinfo=timezone.utc),clock=lambda:now,continuous=True)
        first=sessions.issue_bootstrap();cookie=sessions.exchange(first)
        self.assertIsNotNone(cookie);self.assertIsNone(sessions.exchange(first))
        now+=timedelta(days=30);self.assertIsNotNone(sessions.authenticate(cookie))
        next_token=sessions.issue_bootstrap();self.assertIsNotNone(sessions.exchange(next_token))
        sessions.close();self.assertIsNone(sessions.authenticate(cookie))


if __name__=='__main__':unittest.main()
