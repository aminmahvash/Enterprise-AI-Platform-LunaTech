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
    return {"title": spec.get("display_title") or spec.get("panel_title") or configured.get("title"),
            "reportable": not spec.get("parent_required") and spec.get("reportable", configured.get("reportable", True))}
