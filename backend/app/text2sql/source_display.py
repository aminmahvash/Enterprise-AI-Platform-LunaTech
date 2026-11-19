"""Owner-approved display metadata. These entries never select a query."""

BASE_DISPLAY = {
    "Account": {"title": "شرکت‌ها"},
    "Contact": {"title": "مخاطبین"},
    "Incident": {"title": "تیکت‌ها"},
    "OpportunityBase": {"title": "فرصت‌های فروش"},
    "InvoiceBase": {"title": "فاکتورها"},
    "LeadBase": {"title": "سرنخ‌ها"},
    "TransactionCurrencyBase": {"title": "ارزها", "reportable": False},
    "SystemUser": {"title": "کاربران CRM"},
    "ActivityPointer": {"title": "فعالیت‌های کاربران"},
}


def display_metadata(spec):
    configured = BASE_DISPLAY.get(spec["table"], {})
    panel_title = spec.get("panel_title")
    raw_names = {spec["table"].casefold(), (spec.get("schema", "dbo") + "." + spec["table"]).casefold()}
    if panel_title and panel_title.strip().casefold() in raw_names:
        panel_title = None
    return {"title": spec.get("display_title") or panel_title or configured.get("title"),
            "reportable": not spec.get("parent_required") and spec.get("reportable", configured.get("reportable", True))}
