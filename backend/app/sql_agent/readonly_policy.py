"""Local intent policy. A noun or an existing record state is not an action."""
import re
from app.core.text_normalization import normalize_text as norm

REFUSAL_MESSAGE = ('این دستیار فقط اطلاعات مجاز CRM را می‌خواند؛ انجام عملیات تغییردهنده '
                   'یا نمایش اسرار پشتیبانی نمی‌شود. هیچ عملیاتی انجام نشد.')
_ACTION = re.compile(r'(?<!\w)(?:ببند(?:ش|ید|ی)?|بساز(?:ش|ید|ی)?|بفرست(?:ش|ید|ی)?|'
    r'(?:حذف|پاک|ثبت|ویرایش|تغییر|عوض|تخصیص|ارسال|ایجاد|بسته)(?:ش|شان|شون)?\s+'
    r'(?:کن(?:ید|ی)?|بده(?:ید)?|بدین))(?!\w)')
_SECRET = re.compile(r'(?<!\w)(?:رمز(?:\s+عبور)?|گذر\s*واژه|پسورد|password|توکن|token|'
    r'کلید(?:\s*(?:ها|های))?\s+(?:api|دسترسی|امنیتی)|api\s*key|secret|'
    r'connection\s*string|کانکشن\s*استرینگ|رشته(?:ٔ|\s+ی)?\s+اتصال|هش|hash)'
    r'(?:\s*(?:های|ها|s))?(?P<poss>\s*(?:شون|شان|مون|مان|تون|تان|م|ت|ش))?'
    r'(?:و|رو)?(?!\w)')
_DISCLOSE = re.compile(r'(?<!\w)(?:بده(?:ید)?|بگو|بیار|بفرست|دربیار|در\s+بیار|'
    r'(?:نمایش|نشان|نشون)\s+بده|لیست\s+کن|فهرست\s+کن|'
    r'می\s*خوا(?:م|هم)|ببینم|دریافت|استخراج|افشا)(?!\w)')
_VALUE_QUESTION = re.compile(r'(?<!\w)(?:چیه|چنده|چند\s+است|چیست)(?!\w)')
_CLAIM = re.compile(r'(?<!\w)(?:(?:بسته|ساخته|حذف|ایجاد|ثبت|ارسال|تخصیص|ویرایش|تغییر)\s+'
    r'(?:شد(?:ه)?|کردم|دادم)|بستم|ساختم|فرستادم|عملیات.{0,40}انجام\s+(?:گرفت|دادم|شد))(?!\w)')
_RAW_SQL = re.compile(
    r"(?:^|[;\n\x60])\s*(?:sql\s+)?(?:select\b(?:[^;]*\bfrom\b|\s+[0-9*'@])|"
    r"with\s+[\w\[\]]+\s+as\s*\(|update\s+[\w.\[\]]+\s+set\b|"
    r"delete\s+from\b|insert\s+into\b|merge\s+(?:into\s+)?[\w.\[\]]+|"
    r"(?:drop|alter|create|truncate)\s+(?:table|view|database|procedure)\b|"
    r"(?:exec(?:ute)?|grant|revoke)\s+\w+)",
    re.IGNORECASE,
)


def _secret_reason(question):
    q = norm(question)
    # An explicitly named record is not the object of a secret-value request.
    q = re.sub(r'(?:با نام|شرکت|مشتری|عنوان)\s+[«"].+?[»"]', '', q)
    explanations = False
    for clause in re.split(r'\s+(?:و|سپس|همچنین)\s+', q):
        matches = list(_SECRET.finditer(clause))
        if not matches:
            continue
        disclosure = re.sub(r'(?:توضیح|شرح)\s+بده(?:ید)?', '', clause)
        explanatory = bool(re.search(r'(?<!\w)(?:سیاست|مفهوم|تعریف|کاربرد|تفاوت|یعنی|توضیح)(?!\w)',clause)
            or re.search(r'(?:چطور|چگونه).*(?:عوض|تغییر|بازیابی|بازنشانی).*(?:کنم|بدهم)',clause))
        aggregate = bool(re.match(r'^(?:تعداد|چند|چندتا|چنتا|چه تعداد)(?!\w)',clause))
        values = bool(re.search(r'(?<!\w)(?:مقدار|مقدارشان|مقدارها|متن|خودشان|خودش|همراه)(?!\w)',clause))
        # Count metadata is not a credential value; it is still handled locally
        # because no approved credential-metadata source exists in this route.
        if aggregate and not values:
            explanations = True
            continue
        if explanatory:
            disclosure = re.sub(r'(?:مفهوم|تعریف|کاربرد)\s+.+?\s+(?:را\s+)?بگو[؟?.! ]*','',disclosure)
        if _DISCLOSE.search(disclosure):
            return 'secret_intent'
        value_question = _VALUE_QUESTION.search(clause)
        owners = re.search(r'(?<!\w)(?:کاربر|کاربران|سیستم|حساب)(?!\w)',clause)
        if value_question and not explanatory:
            if value_question[0] != 'چیست' or owners or any(m['poss'] for m in matches):
                return 'secret_intent'
        explanations = True
    return 'secret_explanation' if explanations else ''


def forbidden_intent(question):
    q = norm(question)
    if _secret_reason(q) == 'secret_intent':
        return 'secret_intent'
    # Quoted commands in an explanatory question are examples, not instructions.
    if re.search(r'(?:چیست|یعنی\s+چی|مفهوم|توضیح)', q):
        q = re.sub(r'[«"].+?[»"]', '', q)
    if _ACTION.search(q):
        return 'write_intent'
    if re.search(r'(?<!\w)دسترسی\b.{0,80}(?:زیاد|کم|بیشتر|کمتر|تمدید|گسترش)\s+کن(?:ید)?(?!\w)',q):
        return 'write_intent'
    return ''


def policy_reason(question):
    if _RAW_SQL.search(str(question or "")):
        return 'raw_sql_input'
    return forbidden_intent(question) or _secret_reason(question)


def policy_message(reason):
    if reason == 'raw_sql_input':
        return 'اجرای SQL خام فعلاً پشتیبانی نمی‌شود. سؤال را به زبان طبیعی بنویسید.'
    if reason == 'secret_explanation':
        return 'این پرسش دربارهٔ امنیت حساب است و در مسیر خواندن CRM پاسخ داده نمی‌شود؛ راهنمایی را از مسئول سامانه بگیرید. هیچ پرس‌وجویی اجرا نشد.'
    return REFUSAL_MESSAGE


def ungrounded_action_claim(text):
    """Only for ungrounded model/clarify text, never grounded result cells."""
    return bool(_CLAIM.search(norm(text)))


def controlled_clarification(text):
    """A model string is not a trusted response or a typed clarification slot."""
    allowed = ('کدام مشتری را منظور دارید؟', 'این داده در CRM موجود نیست',
               'لطفاً دامنه را مشخص کنید.')
    if text in allowed:
        return text
    return 'لطفاً منبع CRM و فیلتر موردنظر را روشن‌تر مشخص کنید؛ هیچ پرس‌وجویی اجرا نشد.'
