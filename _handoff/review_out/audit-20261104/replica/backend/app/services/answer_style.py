"""Answer length/style helpers.

Centralizes detection of whether a user wants a short/summary answer vs. a
full/detailed one. A single source of truth for both the token budget and the
system prompt keeps local and cloud behaviour consistent:

  - "detail"   (کامل / جامع / با جزئیات ...) -> generous budget + ask for a
    thorough answer.
  - "summary"  (خلاصه / کوتاه ...)           -> short budget + ask for the
    essentials only.
  - "heavy"    (مقایسه / تحلیل / بررسی ...)  -> analysis-style budget.
  - "default"  -> local models answer naturally (never pushed to truncate);
                 cloud models answer short and direct.

Length is enforced by the system prompt sensibly and by an appropriate token
budget, never by blindly truncating the model output.
"""

import re

_DETAIL_RE = re.compile(
    r"(کامل|جامع|با جزئیات|جزئیات|جزئیاتش|مفصل|مفصّل|به تفصیل|تفصیل|تشریح|"
    r"شرح کامل|توضیح کامل|کاملا|کاملاً|تمام جزئیات|همه ابعاد|"
    r"full|complete|comprehensive|detailed|detail|in depth|thorough|extensive)",
    re.IGNORECASE,
)

_SUMMARY_RE = re.compile(
    r"(خلاصه|خلاصه کن|کوتاه|کوتاه و خلاصه|به اختصار|به طور خلاصه|خلاصه‌وار|"
    r"کوتاه بگو|کوتاه و مفید|ولی کوتاه|"
    r"summary|summarize|summarise|brief|tl;dr|short|concise)",
    re.IGNORECASE,
)

_HEAVY_RE = re.compile(
    r"(مقایسه|تحلیل|بررسی|چرا|تفکیک|گروه|پیش‌بینی|پیش بینی|مقایسه کن|"
    r"چند فایل|چندین|visual|dashboard|compar|analyz|investigat)",
    re.IGNORECASE,
)


def style_for(question: str) -> str:
    """Return 'detail', 'summary', 'heavy' or 'default' for a question.

    Priority matters: an explicit "complete" request wins over a generic
    keyword and a short/summary ask wins over the analysis fallback.
    """
    q = question or ""
    if _DETAIL_RE.search(q):
        return "detail"
    if _SUMMARY_RE.search(q):
        return "summary"
    if _HEAVY_RE.search(q):
        return "heavy"
    return "default"


def system_prompt(question: str, is_local: bool) -> str:
    """Build a length-aware system prompt for the given question/provider."""
    style = style_for(question)
    if style == "detail":
        return (
            "پاسخ کامل، جامع و با جزئیات بده. به مؤلفه‌های اصلی سؤال اشاره کن "
            "و توضیح کافی ارائه بده، بدون حذف بخش‌های مهم."
        )
    if style == "summary":
        return (
            "پاسخ کوتاه، دقیق و مستقیم بده و صرفاً نکات اصلی را پوشش بده. "
            "از توضیح اضافی و حاشیه بپرهیز."
        )
    if style == "heavy":
        return "پاسخ دقیق و مستند بده و به تحلیل کامل سؤال بپرداز."
    if is_local:
        # Local CPU models (e.g. Qwen2.5:14b) must NOT be pushed to truncate a
        # natural answer. Their output is bounded by num_predict, not by the
        # prompt, so we simply ask for a precise answer.
        return "پاسخ دقیق بده."
    # Cloud default: short, direct, no fluff for simple questions. When the
    # user asks for detail the "detail" branch above overrides this.
    return (
        "پاسخ کوتاه، دقیق و مستقیم بده؛ مگر اینکه کاربر جزئیات بیشتر، "
        "توضیح کامل یا تحلیلی جامع خواسته باشد."
    )
