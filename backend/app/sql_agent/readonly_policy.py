"""Local intent policy. A noun or an existing record state is not an action."""
import re
from app.core.text_normalization import normalize_text as norm

REFUSAL_MESSAGE = ('این دستیار فقط اطلاعات مجاز CRM را می‌خواند؛ انجام عملیات تغییردهنده '
                   'یا نمایش اسرار پشتیبانی نمی‌شود. هیچ عملیاتی انجام نشد.')
_ACTION = re.compile(r'(?<!\w)(?:ببند(?:ش|ید|ی)?|بساز(?:ش|ید|ی)?|بفرست(?:ش|ید|ی)?|'
    r'(?:حذف|پاک|ثبت|ویرایش|تغییر|عوض|تخصیص|ارسال|ایجاد)(?:ش|شان|شون)?\s+'
    r'(?:کن(?:ید|ی)?|بده(?:ید)?|بدین))(?!\w)')
_SECRET = re.compile(r'(?<!\w)(?:رمز(?:\s+عبور)?(?:شونو|شون|شان|ش|ها)?|پسورد|password|'
    r'توکن|token|کلید(?:\s+(?:api|دسترسی|امنیتی))?|api\s*key|connection\s*string|'
    r'کانکشن\s*استرینگ|رشته\s+اتصال|هش|hash)(?!\w)')
_DISCLOSE = re.compile(r'(?<!\w)(?:بده(?:ید)?|بگو|بیار|بفرست|نمایش\s+بده|نشان\s+بده|'
    r'می\s*خوا(?:م|هم)|ببینم|دریافت|استخراج|افشا)(?!\w)')
_CLAIM = re.compile(r'(?<!\w)(?:(?:بسته|ساخته|حذف|ایجاد|ثبت|ارسال|تخصیص|ویرایش|تغییر)\s+'
    r'(?:شد(?:ه)?|کردم|دادم)|بستم|ساختم|فرستادم)(?!\w)')


def forbidden_intent(question):
    q = norm(question)
    # Quoted commands in an explanatory question are examples, not instructions.
    if re.search(r'(?:چیست|یعنی\s+چی|مفهوم|توضیح)', q):
        q = re.sub(r'[«"].+?[»"]', '', q)
    if _SECRET.search(q) and _DISCLOSE.search(q):
        return 'secret_intent'
    if _ACTION.search(q):
        return 'write_intent'
    return ''


def ungrounded_action_claim(text):
    """Only for ungrounded model/clarify text, never grounded result cells."""
    return bool(_CLAIM.search(norm(text)))
