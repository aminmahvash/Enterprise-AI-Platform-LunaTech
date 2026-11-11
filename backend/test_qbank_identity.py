from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from app.services.chat_service import _semantic_continuation
from app.sql_agent.local_role_read import find_owner_candidates
from app.sql_agent.owner_tools import semantic_read


class NamedIdentity(TestCase):
    def test_owner_search_normalizes_and_keeps_all_matching_ids(self):
        service = Mock()
        service._execute.return_value = ([
            {"owner_id": "00000000-0000-0000-0000-000000000001", "name": "الف نیک‌کار"},
            {"owner_id": "00000000-0000-0000-0000-000000000002", "name": "ب نيك كار"},
        ], {})
        result = find_owner_candidates("نيك‌كار", service, "[dbo].[Incident]", 200)
        self.assertEqual(len(result), 2)
        sql, binds, *_ = service._execute.call_args.args
        self.assertNotIn("نيك", sql)
        self.assertIn("[یيى]", binds[0])
        self.assertEqual(find_owner_candidates("الف نیک کار", service, "[dbo].[Incident]", 200), result[:1])

    def test_owner_scope_is_not_passed_as_chatresult_keyword(self):
        slots = dict(entity="incident", role="owner", name="نام نمونه", requested_field="default",
                     reference=None, status="preserve", priority="preserve", operation="list",
                     date_period="none", limit=None, sort="none")
        snapshot = SimpleNamespace(sources={"incident": {}})
        with patch("app.sql_agent.local_role_read.answer_owner", return_value={"meta": {}, "scope": {"bound_owner": "sample"}}):
            payload, scope = semantic_read(slots, {}, snapshot, None, None, "test")
        self.assertNotIn("scope", payload)
        self.assertEqual(scope, {"bound_owner": "sample"})

    def test_choice_replays_the_previous_question_with_full_name(self):
        snapshot = SimpleNamespace(catalog_version="v", semantic_version="v")
        pending = dict(slot="named_lookup", name="نیککار", question="تیکت‌های نیککار",
                       names=["الف نیک کار", "ب نیک کار"], created_turn=3, catalog_version="v")
        self.assertEqual(_semantic_continuation("گزینه ۲", pending, snapshot, 4), "تیکت‌های ب نیک کار")
        pending["name"] = "نیک کار"
        pending["question"] = "تیکت‌های نیک‌کار"
        self.assertEqual(_semantic_continuation("گزینه ۲", pending, snapshot, 4), "تیکت های ب نیک کار")
        self.assertIsNone(_semantic_continuation("تیکت باز چند تاست؟", pending, snapshot, 4))
