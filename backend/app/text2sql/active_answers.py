"""Public source names always follow the current turn's active projection."""
from app.text2sql.source_display import display_metadata


def active_titles(installation):
    from app.sql_agent.trace import event
    titles = {}
    for key, spec in installation.sources.items():
        metadata = display_metadata(spec)
        if not metadata["reportable"]:
            continue
        if not metadata["title"]:
            event(None, "source_title_missing", source=key)
            continue
        titles[key] = metadata["title"]
    return titles


def active_general_answer(installation):
    return "برای گزارش، یکی از منابع فعال را مشخص کنید: " + "؛ ".join(active_titles(installation).values())
