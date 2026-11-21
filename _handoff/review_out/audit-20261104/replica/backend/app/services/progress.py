"""Progress stages shared by backend and frontend.

These describe the phases of a chat request so the UI can show a meaningful
status instead of a generic "loading" text. They are purely client-presentation
state: they do not send any extra tokens to the model (as required).
"""

# Stage labels (Persian) used by the UI.
STAGE_TEXT = {
    "analyze": "در حال تحلیل درخواست",
    "search": "در حال جستجوی فایل‌ها",
    "process": "در حال پردازش داده",
    "generate": "در حال تولید پاسخ",
    "done": "پاسخ آماده شد",
}

# Ordered stage names for editor display.
STAGES = ["analyze", "search", "process", "generate", "done"]


def stage_label(key: str) -> str:
    return STAGE_TEXT.get(key, key)
