"""Typed exclusions shared by chat generation and the owner dashboard."""
from app.text2sql.understood_sql import Filter
from app.text2sql.validation import InvalidQuery


def default_report_filters(spec):
    codes = spec.get("codes", {})
    configured = spec.get("default_filters")
    if configured is None:
        configured = legacy_exclusions(spec.get("panel_guidance", ""), codes)
    filters = []
    for index, entry in enumerate(configured):
        field = entry["column"]
        values = tuple(entry["values"])
        labels = codes.get(field, {})
        if (field not in spec["columns"] or not values or len(values) > 24
                or any(type(value) is not int or str(value) not in labels for value in values)):
            raise InvalidQuery("default_filter_scope")
        label = "، ".join(dict.fromkeys(labels[str(value)] for value in values))
        filters.append(Filter(field, f"default_exclusion_{index}", "NOT IN", values, label))
    return tuple(filters)


def legacy_exclusions(guidance, codes):
    """Read the existing reviewed numeric-exclusion directive without interpreting free-form prose."""
    marker = "به‌طور پیش‌فرض حذف شوند"
    entries = []
    for line in guidance.splitlines():
        if marker not in line:
            continue
        prefix, _, _ = line.partition(marker)
        values = tuple(dict.fromkeys(int(word) for word in "".join(
            char if char.isdecimal() else " " for char in prefix
        ).split()))
        fields = [field for field, labels in codes.items()
                  if values and all(str(value) in labels for value in values)]
        if len(fields) != 1:
            raise InvalidQuery("default_filter_scope")
        entries.append({"column": fields[0], "values": values})
    return entries
