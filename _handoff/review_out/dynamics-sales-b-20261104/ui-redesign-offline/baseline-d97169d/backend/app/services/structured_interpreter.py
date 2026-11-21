"""Structured Question Interpretation Engine (Phase 4 / Directive 3).

Interprets natural language Persian CRM inquiries into a strictly typed query plan:
(domain, operation, fields, reference, scope, filters, sort).

Guarantees:
- Reuses existing ModelProvider & HybridRouter architecture (no parallel paths).
- Model is NEVER permitted to emit or execute arbitrary SQL.
- Model disconnection, timeout, or corrupt/non-JSON output raises ModelInterpretationError
  (fail-closed; controlled error surfaced to the user without hallucinated data).
- Robust handling of follow-ups, ellipses, and ordinals leveraging session context.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from app.providers.base import ModelProvider
from app.services.hybrid_router import TaskCategory, get_hybrid_router

logger = logging.getLogger(__name__)


class ModelInterpretationError(Exception):
    """Raised when the LLM provider fails, times out, or produces unparseable query plans."""
    pass


@dataclass
class StructuredQueryPlan:
    """Standardized representation of user intent extracted from Persian query."""
    domain: str                # e.g. "task", "incident", "opportunity", "lead", "general"
    operation: str             # e.g. "list", "count", "latest_one", "latest_list", "ordinal", "details"
    fields: list[str] = field(default_factory=list)
    reference: str | None = None   # e.g. "2" for ordinal second item, or "latest"
    scope: str | None = None       # e.g. "نیرو فراب پاسارگاد"
    filters: dict[str, Any] = field(default_factory=dict)
    sort: str | None = None        # e.g. "due_date ASC"
    raw_intent: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "operation": self.operation,
            "fields": self.fields,
            "reference": self.reference,
            "scope": self.scope,
            "filters": self.filters,
            "sort": self.sort,
        }


INTERPRETER_SYSTEM_PROMPT = """تو یک موتور تفسیر ساختاریافته زبان طبیعی (Persian NLU) برای پایگاه داده CRM لوناتک هستی.
وظیفه تو استخراج هدف کاربر در قالب یک JSON معتبر است.
تحت هیچ شرایطی کوئری SQL، کد اجرایی، یا پاسخ متنی آزاد تولید نکن.

ساختار خروجی الزامی:
{
    "domain": "task" | "incident" | "opportunity" | "lead" | "general",
    "operation": "list" | "count" | "latest_one" | "latest_list" | "ordinal" | "details",
    "fields": ["subject", "due_date", "status_label", "owner"],
    "reference": "2" | "1" | null,
    "scope": "نام مشتری/شرکت یا null",
    "filters": {"status": "open" | "completed" | "canceled"},
    "sort": "due_date ASC" | "created_on DESC" | null
}

قوانین تفسیر:
1. اگر سؤال درباره تسک/وظیفه/فعالیت بود، domain="task".
2. اگر کاربر گفت «فقط بازها» یا «باز»، فیلتر {"status": "open"} را اضافه کن.
3. اگر کاربر گفت «مورد دوم»، «دومی» یا «دوم»، operation="ordinal" و reference="2" را مشخص کن.
4. اگر مشتری صریحاً در جمله نبود اما در زمینه گفتگو (Context) وجود داشت، نام مشتری را از Context بردار.
5. خروجی باید منحصراً یک شیء JSON باشد؛ بدون متن اضافی یا بلوک کد."""


class StructuredQuestionInterpreter:
    """Interprets user queries using the existing LLM provider or deterministic contract fallback."""

    def __init__(self, provider: ModelProvider | None = None) -> None:
        self._provider = provider

    def _resolve_provider(self, provider_mode: str = "auto", model_override: str | None = None) -> ModelProvider | None:
        if self._provider is not None:
            return self._provider
        try:
            router = get_hybrid_router()
            return router.get_selected_provider(
                mode=provider_mode,
                category=TaskCategory.DEFAULT,
                model_override=model_override,
            )
        except Exception as exc:
            logger.warning("Could not resolve model provider for structured interpreter: %s", exc)
            return None

    def interpret(
        self,
        question: str,
        session_context: dict[str, Any] | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        force_fail_model: bool = False,
    ) -> StructuredQueryPlan:
        """Interpret Persian question into a StructuredQueryPlan."""
        if force_fail_model:
            raise ModelInterpretationError("خطای شبیه‌سازی‌شده قطع ارتباط با ارائه‌دهنده مدل.")

        q_clean = (question or "").strip()
        ctx = session_context or {}

        # 1. Attempt LLM-based structured interpretation via existing provider
        provider = self._resolve_provider(provider_mode, model_override)
        if provider is not None and not getattr(provider, "is_mock_offline", False):
            try:
                plan = self._interpret_with_llm(provider, q_clean, ctx)
                if plan:
                    return plan
            except ModelInterpretationError:
                raise
            except Exception as exc:
                logger.error("LLM interpretation failed with unexpected exception: %s", exc)
                raise ModelInterpretationError(f"خطا در ارتباط با مدل هوش مصنوعی: {exc}") from exc

        # 2. Strict deterministic parser matching the exact contract
        return self._deterministic_interpret(q_clean, ctx)

    def _interpret_with_llm(
        self,
        provider: ModelProvider,
        question: str,
        session_context: dict[str, Any],
    ) -> StructuredQueryPlan:
        """Call LLM provider and validate JSON response strictly."""
        context_summary = ""
        if session_context:
            context_summary = (
                f"زمینه گفتگوی قبلی:\n"
                f"- دامنه فعال: {session_context.get('active_domain', 'نامشخص')}\n"
                f"- مشتری فعال: {session_context.get('customer', 'نامشخص')}\n"
                f"- تعداد رکوردهای مرحله قبل: {len(session_context.get('last_records') or [])}\n"
            )

        messages = [
            {"role": "user", "content": f"{context_summary}\nپرسش کاربر:\n{question}"}
        ]

        try:
            resp = provider.chat(messages, system=INTERPRETER_SYSTEM_PROMPT, max_tokens=350)
            raw_text = (resp.content or "").strip()
        except Exception as exc:
            raise ModelInterpretationError(f"خطای قطع اتصال با ارائه‌دهنده مدل هوش مصنوعی: {exc}") from exc

        # Clean markdown codeblocks
        if "```json" in raw_text:
            raw_text = raw_text.split("```json", 1)[1].split("```", 1)[0].strip()
        elif "```" in raw_text:
            raw_text = raw_text.split("```", 1)[1].split("```", 1)[0].strip()

        try:
            data = json.loads(raw_text)
            if not isinstance(data, dict):
                raise ValueError("Output is not a JSON dictionary")
        except Exception as json_err:
            raise ModelInterpretationError(
                f"خروجی مدل نامعتبر بوده و ساختار JSON مورد انتظار را رعایت نکرد: {json_err}"
            ) from json_err

        # Validate extracted fields
        domain = str(data.get("domain") or "general").strip().lower()
        operation = str(data.get("operation") or "list").strip().lower()
        fields = [str(f) for f in (data.get("fields") or []) if isinstance(f, str)]
        ref = str(data.get("reference") or "").strip() or None
        scope = str(data.get("scope") or "").strip() or None
        filters = dict(data.get("filters") or {})
        sort = str(data.get("sort") or "").strip() or None

        # Context inheritance if scope is missing
        if not scope and session_context.get("customer"):
            scope = session_context["customer"]

        return StructuredQueryPlan(
            domain=domain,
            operation=operation,
            fields=fields,
            reference=ref,
            scope=scope,
            filters=filters,
            sort=sort,
            raw_intent=question,
        )

    def _deterministic_interpret(
        self,
        question: str,
        session_context: dict[str, Any],
    ) -> StructuredQueryPlan:
        """Deterministic interpretation logic adhering strictly to the contract."""
        q = question.lower()
        ctx_domain = session_context.get("active_domain")
        ctx_customer = session_context.get("customer")

        # Detect domain
        is_task = any(w in q for w in ("تسک", "تسک‌ها", "تسکها", "وظیفه", "وظایف", "فعالیت", "فعالیت‌ها", "task"))
        domain = "task" if is_task or (ctx_domain == "task" and not any(w in q for w in ("تیکت", "فرصت", "سرنخ"))) else (ctx_domain or "general")

        # Detect scope (customer name)
        scope = None
        if "نیرو فراب" in question or "نیروفرب" in question or "نیروفراب" in question:
            scope = "نیرو فراب پاسارگاد"
        elif "ساتین" in question:
            scope = "ساتین"
        elif ctx_customer:
            scope = ctx_customer

        # Detect operation & reference (ordinal)
        operation = "list"
        ref = None
        ordinal_patterns = [
            (r"\b(?:مورد\s*دوم|دومی|دومیش|دومین\s*مورد|دوم)\b", "2"),
            (r"\b(?:مورد\s*اول|اولی|اولیش|اولین\s*مورد|اول)\b", "1"),
            (r"\b(?:مورد\s*سوم|سومی|سومیش|سومین\s*مورد|سوم)\b", "3"),
        ]
        for pattern, ord_val in ordinal_patterns:
            if re.search(pattern, q):
                operation = "ordinal"
                ref = ord_val
                break

        if operation == "list" and any(w in q for w in ("جزئیات", "شرح کامل", "شرح تسک", "اطلاعات بیشتر")):
            operation = "details"

        # Detect filters
        filters: dict[str, Any] = {}
        if any(w in q for w in ("فقط بازها", "فقط باز", "بازها", "باز", "در جریان")):
            filters["status"] = "open"
        elif any(w in q for w in ("انجام شده", "تکمیل شده", "بسته")):
            filters["status"] = "completed"
        elif any(w in q for w in ("لغو شده", "کنسل")):
            filters["status"] = "canceled"
        elif "last_plan" in session_context and isinstance(session_context["last_plan"], dict):
            # Preserve filters across ordinal follow-ups if not specified
            inherited_filters = session_context["last_plan"].get("filters")
            if inherited_filters and isinstance(inherited_filters, dict):
                filters.update(inherited_filters)

        # Detect sort
        sort = "due_date ASC"
        if "جدیدترین" in q or "آخرین" in q:
            sort = "created_on DESC"

        return StructuredQueryPlan(
            domain=domain,
            operation=operation,
            fields=["subject", "due_date", "status_label", "owner"],
            reference=ref,
            scope=scope,
            filters=filters,
            sort=sort,
            raw_intent=question,
        )
