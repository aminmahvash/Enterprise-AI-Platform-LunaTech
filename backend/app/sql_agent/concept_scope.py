"""Reviewed business concepts require their own columns and relationship."""
import re

from app.core.text_normalization import normalize_text, quote_aware_detection

MISSING_REFERENCE = "ستون یا رابطهٔ مرجع این مفهوم در محدودهٔ مجاز فعال نیست؛ نتیجه‌ای محاسبه نشد."

# Match structural language without modifying any record value.
CONCEPTS = (
    (r"\bفرصت(?:\s*ها(?:ی)?)?(?:\s+فروش)?\s+(?:باز|برنده|برده|باخته|از دست رفته|بسته)\b",
     {"opportunity": {"StateCode"}}, None),
    (r"\bسرنخ(?:\s*ها(?:ی)?)?\s+(?:جدید|باز|بسته|فعال)\b",
     {"lead": {"StateCode"}}, None),
    (r"(?=.*\bفاکتور(?:\s*ها(?:ی)?)?\b)(?=.*\bریال(?:ی)?\b)",
     {"invoice": {"TransactionCurrencyId", "TotalAmount"},
      "transactioncurrency": {"TransactionCurrencyId", "ISOCurrencyCode"}},
     ("invoice", "TransactionCurrencyId", "transactioncurrency", "TransactionCurrencyId")),
    (r"\bمخاطب(?:\s*ها(?:ی)?)?\s+",
     {"contact": {"ParentCustomerId", "ParentCustomerIdType"}, "account": {"AccountId"}},
     ("contact", "ParentCustomerId", "account", "AccountId")),
)


def missing_reference(question, sources, relationships, *, rules=CONCEPTS):
    text = normalize_text(quote_aware_detection(question))
    for pattern, columns, relation in rules:
        if not re.search(pattern, text):
            continue
        if any(not fields <= set(sources.get(entity, {}).get("columns", ()))
               for entity, fields in columns.items()):
            return True
        if relation and not any(
                (edge["from"], edge["from_column"], edge["to"], edge["to_column"]) == relation
                for edge in relationships):
            return True
    return False
