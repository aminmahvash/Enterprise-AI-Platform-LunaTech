import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from app.services.question_router import get_question_router, QuestionRoute
from test_golden import build_chat_service
import test_phase3_verify as V

def test_topic_search_route():
    service = build_chat_service()
    question = "تیکت‌های مربوط به خطا را لیست کن"
    decision = get_question_router().classify(question, [])
    assert decision.route == QuestionRoute.INCIDENT_TOPIC_SEARCH_SQL
    
    with V._stubs():
        res = service.ask(question, session_id="test_topic_1")
        assert res is not None
        assert "هیچ تیکتی با موضوع یا حاوی کلمه" in res.answer or "تیکت‌های مرتبط با موضوع" in res.answer

def test_problem_extraction_fast_path():
    service = build_chat_service()
    
    service._sessions.append("test_session_1", "user", "تیکت اولی")
    service._sessions.commit_context("test_session_1", {
        "last_record": {
            "ticket": "T-C2",
            "title": "Title C two",
            "description": "Body C two",
        }
    }, 0)
    
    question = "مشکل تیکت اول چی بوده"
    decision = get_question_router().classify(question, [])
    assert decision.route == QuestionRoute.INCIDENT_FOLLOWUP_SQL
    
    with V._stubs():
        from unittest.mock import patch
        with patch.object(service._incident_sql(), 'get_ticket_annotations', return_value=(["یک یادداشت راهگشا"], {"annotation_count": 1})):
            res = service.ask(question, session_id="test_session_1")
            assert res is not None
            assert "شرح مشکل" in res.answer or "جزئیات" in res.answer

def test_general_knowledge_route():
    service = build_chat_service()
    question = "داینامیکس را به طور کامل توضیح بده"
    decision = get_question_router().classify(question, [])
    assert decision.route == QuestionRoute.GENERAL
    
    with V._stubs():
        res = service.ask(question, session_id="test_gen_1")
        assert res is not None
        assert "پرس‌وجوی امن قابل پاسخ‌گویی نبود" not in res.answer
        assert "تخصصی" in res.answer or "دسترسی" in res.answer or "اطلاعات" in res.answer

def test_no_interference_with_customer():
    question = "تیکت‌های شرکت ساتین را لیست کن"
    decision = get_question_router().classify(question, [])
    assert decision.route == QuestionRoute.INCIDENT_CUSTOMER_SQL
