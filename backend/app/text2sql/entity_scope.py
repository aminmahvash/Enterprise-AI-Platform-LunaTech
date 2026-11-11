"""Require a verified entity when a data question contains an uncovered name."""
from app.core.text_normalization import normalize_text
from app.services.timefilter import JALALI_MONTHS
from app.text2sql.understanding import NameHint, grounded


DOMAINS = {"تیکت", "تیکتها", "تیکتهای", "کیس", "فاکتور", "فاکتورها", "فاکتورهای"}
GENERIC = set("""
    ها های هایی هایی‌که هایش هاش که چند چندتا چندتاست چندتاستند چندتاستش چندتاستند تا تاست چندم
    تعداد شمارش مجموع جمع میانگین مبلغ بیشترین کمترین برترین برتر بالاترین پایینترین
    بزرگترین بزرگ ترین کوچکترین کوچک ترین آخرین اخرین نخست اولین جدیدترین قدیمیترین
    باز بسته فعال غیرفعال حل شده لغو لغوشده وضعیت دلیل کد اولویت عادی مهم فوری
    امروز دیروز پریروز هفته ماه سال روز قبل گذشته جاری اخیر آینده امسال این در از تا بین
    همه تمام کل کلی هر برای را رو به با و یا نیز همچنین کدام کدامند کدوم کدومند چیست چیه
    لیست فهرست نمایش نشان نشون نشونم بده دهید بدهید کن کنید میخوام میخواهم لطفا لطفاً
    مشتری مشتریان مشتریهای شرکت شرکتها ما مون خودمان کارشناسها مالکان هرکدام مالک
    ماهم خودمون خود ما نظر اساس براساس تفکیک ثبت ثبت‌شده کرده کردند کرده‌اند زده زدند
    دارد دارند داریم هست هستند است بوده بود باشد نمایش‌دادن بنویس بگو بیان بگیر
    اول دوم سوم چهارم پنجم مورد موارد ردیف ردیفها همراه شماره تاریخ زمان عنوان
    یک دو سه چهار پنج شش هفت هشت نه ده صد هزار ریال تومان ارزی فهرستش لیستش آمار
""".split()) | DOMAINS | {normalize_text(month) for month in JALALI_MONTHS}


def _words(question):
    plain = "".join(char if char.isalnum() or char.isspace() else " " for char in normalize_text(question))
    return plain.split()


def uncovered_entity(question, request):
    """Inspect an already classified ticket/invoice read. This never selects its intent."""
    if request.source not in ("incident", "invoice"):
        return ""
    words = _words(question)
    if not DOMAINS.intersection(words):
        return ""
    terms = set(GENERIC)
    for value in (request.state, request.period):
        terms.update(_words(value))
    return " ".join(word for word in words if word not in terms and not word.isdecimal())


def guarded_names(question, request):
    residual = uncovered_entity(question, request)
    if not residual:
        return request.names
    known = {_word for hint in request.names if grounded(hint.literal, question) for _word in _words(hint.literal)}
    if set(_words(residual)) <= known:
        return request.names
    entity_text = request.entity_text.strip()
    if entity_text and grounded(entity_text, question) and set(_words(residual)) <= set(_words(entity_text)):
        residual = entity_text
    return [NameHint(literal=residual, corrected=residual, role="unknown")]
