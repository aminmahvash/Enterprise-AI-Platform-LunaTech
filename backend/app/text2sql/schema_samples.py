"""Render example questions from the current approved projection."""

SUBJECTS = {
    "account": "شرکت", "contact": "مخاطب", "incident": "تیکت", "opportunity": "فرصت",
    "invoice": "فاکتور", "systemuser": "کاربر", "lead": "سرنخ", "transactioncurrency": "ارز",
}


def sample_questions(key, spec):
    if key == "activitypointer":
        return ["ایمیل‌های مرتبط با تیکت انتخاب‌شده را نشان بده",
                "چه ایمیل‌هایی برای همین تیکت ثبت شده‌اند؟",
                "موضوع و تاریخ ایمیل‌های همین تیکت را نمایش بده"]
    fields = spec["columns"]
    picked = set(spec.get("panel_columns", fields))
    subject = SUBJECTS.get(key, f"رکورد در نمای {spec['table']}")
    examples = []
    if key == "systemuser" and "IsDisabled" in picked:
        examples.append("چند کاربر فعال داریم؟")
        if "Title" in picked:
            examples.append("کاربرهای فعال را با سمتشان لیست کن")
    if "CreatedOn" in picked and fields["CreatedOn"].get("timezone") == "UTC":
        examples.append(f"این ماه چند {subject} جدید ثبت شده؟")
    examples.append(f"چند {subject} ثبت شده است؟")
    if key == "contact":
        if "CreatedOn" in picked and fields["CreatedOn"].get("timezone") == "UTC":
            examples.append("امروز چند مخاطب جدید ثبت شده؟")
        else:
            examples += ["تعداد مخاطبان ثبت‌شده را بگو", "تعداد کل مخاطبان در اسکیما چقدر است؟"]
    else:
        examples.append(f"{subject}‌ها را فهرست کن")
        titles = spec.get("panel_labels", {})
        label = next((titles.get(name) or name for name in fields
                      if name in picked and name != spec["key"] and fields[name].get("type") in {"nvarchar", "varchar"}
                      and name.casefold() not in {"description", "notetext"}), None)
        if label:
            examples.append(f"در فهرست {subject}‌ها ستون {label} را نشان بده")
        elif "StateCode" in picked:
            examples.append(f"تعداد {subject}‌ها را به تفکیک وضعیت نشان بده")
        else:
            examples.append(f"پنج مورد از {subject}‌های ثبت‌شده را نشان بده")
    return examples[:3]
