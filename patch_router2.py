with open('backend/app/services/question_router.py', 'r', encoding='utf-8') as f:
    c = f.read()

c = c.replace('_FOLLOWUP_SUMMARY_WORDS = ("خلاصه", "توضیح", "توضیحات", "توضیحش", "شرح", "شرحش", "بیشتر")',
              '_FOLLOWUP_SUMMARY_WORDS = ("خلاصه", "توضیح", "توضیحات", "توضیحش", "شرح", "شرحش", "بیشتر", "مشکل", "مشکلش", "علت", "علتش", "خطا", "خطاش")')

with open('backend/app/services/question_router.py', 'w', encoding='utf-8') as f:
    f.write(c)
