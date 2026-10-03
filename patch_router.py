import re

with open("backend/app/services/question_router.py", "r", encoding="utf-8") as f:
    content = f.read()

# Add INCIDENT_TOPIC_SEARCH_SQL to Enum
content = content.replace(
    'INCIDENT_TEXT_SQL = "INCIDENT_TEXT_SQL"',
    'INCIDENT_TEXT_SQL = "INCIDENT_TEXT_SQL"\n    INCIDENT_TOPIC_SEARCH_SQL = "INCIDENT_TOPIC_SEARCH_SQL"'
)

# Add route logic
topic_logic = """
        # ---- Topic Search (Phase 3: Package 4) -----------------------------
        topic_match = re.search(
            r"(?:مربوط\\s+به|با\\s+موضوع|درباره[\\u200c ]?ی?|حاوی|با\\s+عنوان)\\s+([\\u0600-\\u06FF\\u200c\\w]+(?:\\s+[\\u0600-\\u06FF\\u200c\\w]+){0,3})",
            q,
        )
        if topic_match:
            topic_keyword = topic_match.group(1).strip()
            # Stop words that usually mean the end of the keyword phrase
            stop_words = ["را", "رو", "لیست", "نمایش", "پیدا", "بده", "بگو", "نشان", "چند", "تعداد", "است", "هست", "دارد", "داره", "کن"]
            tokens = topic_keyword.split()
            clean_tokens = []
            for t in tokens:
                if t in stop_words: break
                clean_tokens.append(t)
            topic_keyword = " ".join(clean_tokens).strip()
            
            if topic_keyword and not any(t in q for t in _CUSTOMER_TERMS):
                return RouteDecision(
                    QuestionRoute.INCIDENT_TOPIC_SEARCH_SQL,
                    0.95,
                    "incident topic search",
                    {"keyword": topic_keyword},
                )
"""

content = content.replace(
    '# ---- Bug C: content/narrative questions take the semantic path ------',
    topic_logic + '\n        # ---- Bug C: content/narrative questions take the semantic path ------'
)

# Issue 3: General knowledge routing
general_logic = """
        # ---- General Knowledge Fallback -------------------------------------
        crm_words = ["تیکت", "فرصت", "سرنخ", "مشتری", "فاکتور", "تماس", "لید", "اینسیدنت", "رکورد", "جدول", "case"]
        if not any(w in q for w in crm_words) and any(w in q for w in ("چیست", "توضیح بده", "تعریف کن", "چیه")):
            return RouteDecision(QuestionRoute.GENERAL, 0.95, "general knowledge")
"""
content = content.replace(
    '# 0) Analytical incident questions (no deterministic tool matched) go',
    general_logic + '\n        # 0) Analytical incident questions (no deterministic tool matched) go'
)

with open("backend/app/services/question_router.py", "w", encoding="utf-8") as f:
    f.write(content)
