with open('backend/test_golden_offline.py', 'r', encoding='utf-8') as f:
    code = f.read()

# Replace COUNT(*) checks with helper or broader check
# Incident count
code = code.replace(
    '        # Count\n        if "COUNT(*)" in s:',
    '        # Count\n        if "COUNT(*)" in s or "COUNT_BIG" in s or "COUNT(" in s:'
)

# Opportunity whole-system count
code = code.replace(
    '        # Whole-system count (Case 2: meta_total_count_gt > 100)\n        if "COUNT(*)" in s and not cust and not status_codes:\n            return ([{"total_count": 150}], meta)',
    '        # Whole-system count (Case 2: meta_total_count_gt > 100)\n        if ("COUNT(*)" in s or "COUNT_BIG" in s or "COUNT(" in s) and not cust and not status_codes:\n            return ([{"total_count": 150}], meta)'
)

# Opportunity filtered count
code = code.replace(
    '        if "COUNT(*)" in s:\n            return ([{"total_count": len(rows)}], meta)',
    '        if "COUNT(*)" in s or "COUNT_BIG" in s or "COUNT(" in s:\n            return ([{"total_count": len(rows)}], meta)'
)

# Lead whole-system count
code = code.replace(
    '        # Whole-system count (Case 3 / 15: meta_total_count_gt > 300)\n        if "COUNT(*)" in s and not cust and not status_codes:\n            return ([{"total_count": 350}], meta)',
    '        # Whole-system count (Case 3 / 15: meta_total_count_gt > 300)\n        if ("COUNT(*)" in s or "COUNT_BIG" in s or "COUNT(" in s) and not cust and not status_codes:\n            return ([{"total_count": 350}], meta)'
)

# Lead filtered count
code = code.replace(
    '        if "COUNT(*)" in s:\n            return ([{"total_count": len(rows)}], meta)\n\n        m = re.search(r"TOP (\\d+)", s)',
    '        if "COUNT(*)" in s or "COUNT_BIG" in s or "COUNT(" in s:\n            return ([{"total_count": len(rows)}], meta)\n\n        m = re.search(r"TOP (\\d+)", s)'
)

with open('backend/test_golden_offline.py', 'w', encoding='utf-8', newline='') as f:
    f.write(code)

print("Updated backend/test_golden_offline.py")
