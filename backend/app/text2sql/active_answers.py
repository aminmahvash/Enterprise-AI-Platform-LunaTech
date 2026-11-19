"""Public source names always follow the current turn's active projection."""


def active_titles(installation):
    return {key: spec.get("panel_title") or spec.get("meaning") or spec["table"]
            for key, spec in installation.sources.items() if not spec.get("parent_required")}


def active_general_answer(installation):
    return "برای گزارش، یکی از منابع فعال را مشخص کنید: " + "؛ ".join(active_titles(installation).values())
