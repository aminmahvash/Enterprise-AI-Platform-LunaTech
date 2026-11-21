path = r'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\app\sql_agent\formatter.py'
with open(path, 'r', encoding='utf-8') as f:
    text = f.read()

target = '    "isdisabled": "غیرفعال بودن حساب",\n}'
if '\r\n' in text:
    target = target.replace('\n', '\r\n')

replacement = '''    "isdisabled": "غیرفعال بودن حساب",
    "invoicenumber": "شماره فاکتور",
    "totalamount": "مبلغ کل",
    "customername": "نام مشتری",
    "currencyname": "ارز",
    "ordernumber": "شماره سفارش",
    "quotenumber": "شماره پیش‌فاکتور",
    "isocurrencycode": "کد ارز",
    "priceperunit": "قیمت واحد",
    "quantity": "تعداد",
    "extendedamount": "مبلغ ردیف",
    "ticket_count": "تعداد تیکت",
}'''
if '\r\n' in text:
    replacement = replacement.replace('\n', '\r\n')

if target in text:
    text = text.replace(target, replacement, 1)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    print('Updated formatter.py')
else:
    print('Target not found')
