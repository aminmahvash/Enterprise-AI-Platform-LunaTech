"""Offline unit tests for Commit B: removing word-based rules, typo handling, clarification loop guard."""
import unittest
from types import SimpleNamespace

from app.sql_agent.conversational_agent import _is_name_grounded_in_question
from app.services.chat_service import _semantic_continuation


class TestRuleRemovalBeforeModel(unittest.TestCase):

    def test_name_grounded_exact(self):
        self.assertTrue(_is_name_grounded_in_question("ساتین", "فرصت‌های شرکت ساتین چیست؟"))
        self.assertTrue(_is_name_grounded_in_question("رشد طیور زواره", "تیکت‌های رشد طیور زواره"))

    def test_name_grounded_with_typo(self):
        # Typo: "تساتین" in question, candidate "ساتین"
        self.assertTrue(_is_name_grounded_in_question("ساتین", "فرصت‌های تساتین چیست؟"))
        # Typo: "پاسارکاد" vs "پاسارگاد"
        self.assertTrue(_is_name_grounded_in_question("پاسارگاد", "تیکت شرکت پاسارکاد"))

    def test_name_grounded_unrelated_rejected(self):
        self.assertFalse(_is_name_grounded_in_question("شرکت خیالی ناموجود", "فرصت‌های باز را نشان بده"))

    def test_name_grounded_from_pending_or_subject(self):
        self.assertTrue(_is_name_grounded_in_question("ساتین", "مشتری", pending_name="ساتین"))
        self.assertTrue(_is_name_grounded_in_question("آویژه", "بله", subject_name="آویژه"))

    def test_semantic_continuation_last_reference(self):
        snapshot = SimpleNamespace(catalog_version='v1', semantic_version='v1')
        pending = {
            'slot': 'last_reference',
            'name': '',
            'question': 'آخرین تیکت باز',
            'created_turn': 1,
            'catalog_version': 'v1',
            'semantic_version': 'v1'
        }
        # Reply referring to list
        cont = _semantic_continuation('آخریِ همین فهرست', pending, snapshot, 2)
        self.assertIn('آخرین ردیف همین فهرست', cont)

        # Reply referring to newest
        cont2 = _semantic_continuation('جدیدترین تیکت', pending, snapshot, 2)
        self.assertIn('جدیدترین', cont2)

    def test_semantic_continuation_role(self):
        snapshot = SimpleNamespace(catalog_version='v1', semantic_version='v1')
        pending = {
            'slot': 'role',
            'name': 'رشد طیور زواره',
            'question': 'تعداد تیکت های رشد طیور زواره',
            'created_turn': 1,
            'catalog_version': 'v1',
            'semantic_version': 'v1'
        }
        cont = _semantic_continuation('مشتری', pending, snapshot, 2)
        self.assertIsNotNone(cont)
        self.assertIn('شرکت «رشد طیور زواره»', cont)


if __name__ == '__main__':
    unittest.main()
