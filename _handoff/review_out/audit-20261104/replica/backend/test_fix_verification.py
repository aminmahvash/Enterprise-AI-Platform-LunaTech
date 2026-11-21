import sys
import io
sys.path.insert(0, '.')

# Redirect stdout to capture Persian output
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# Test only the extractor and resolver logic
from app.services.incident_sql import IncidentSqlService, _find_entity_matches, disambiguate_entity, _normalize_for_match

print("=" * 60)
print("Testing extract_entity_candidate")
print("=" * 60)

xc = IncidentSqlService.extract_entity_candidate

test_cases = [
    # (input, expected_kind, expected_name)
    ('مدیران صنعت چند تیکت داره؟', None, 'مدیران صنعت'),
    ('مدیران صنعت چند تیکت دارد؟', None, 'مدیران صنعت'),
    ('مدیران صنعت چند تیکت دارد', None, 'مدیران صنعت'),
    ('نیرو فراب چند تیکت دارد', None, 'نیرو فراب'),
    ('مدیران صنیعت چند تیکت دارند؟', None, 'مدیران صنیعت'),
    ('تعداد تیکت نیرو فراب', None, 'نیرو فراب'),
    ('رضایی چند تیکت دارند؟', None, 'رضایی'),
    ('؟', None, None),
    ('رضایی چندتاست', None, 'رضایی'),
    ('حسین نظری چندتاست؟', None, 'حسین نظری'),
    ('تعداد تیکت های شیخی', None, 'شیخی'),
    ('تعداد تیکت های رضایی', None, 'رضایی'),
    ('داینامیکس چیه', None, None),
    ('چند تیکت داریم؟', None, None),
]

print("\nEXTRACTION TESTS:")
all_pass = True
for tc, exp_kind, exp_name in test_cases:
    result = xc(tc)
    if exp_name is None:
        passed = result is None
        got = result
    else:
        passed = result is not None and result[0] == exp_kind and result[1] == exp_name
        got = result
    status = "PASS" if passed else "FAIL"
    if not passed:
        all_pass = False
    print(f"  [{status}] {repr(tc)} -> expected=({exp_kind}, {repr(exp_name)}), got={got}")

print("\n" + "=" * 60)
print("Testing disambiguate_entity (with mock data)")
print("=" * 60)

# Mock data from test_router_fixes.py
owners = ["صبا شیخی", "حسین نظری", "مائده خراسانی", "مهسا رضایی"]
customers = ["نیرو فراب پاسارگاد", "تشک پارسینا"]

disambiguate_tests = [
    # (candidate, expected_kind, expected_match)
    ('شیخی', 'owner', 'صبا شیخی'),
    ('نیرو فراب', 'customer', 'نیرو فراب پاسارگاد'),
    ('رضایی', 'owner', 'مهسا رضایی'),
    ('زرنگی', 'none', None),
    ('صنیعت', 'customer', 'مدیران صنعت'),  # This won't match mock data
]

print("\nDISAMBIGUATION TESTS (mock data):")
for candidate, exp_kind, exp_match in disambiguate_tests:
    kind, matched, note = disambiguate_entity(candidate, owners, customers)
    passed = kind == exp_kind and matched == exp_match
    status = "PASS" if passed else "FAIL"
    if not passed:
        all_pass = False
    print(f"  [{status}] {repr(candidate)} -> expected=({exp_kind}, {repr(exp_match)}), got=({kind}, {repr(matched)})")

print("\n" + "=" * 60)
print("Testing fuzzy matching: 'صنیعت' -> 'صنعت'")
print("=" * 60)

# Test if fuzzy matching works for typo
# We need a customer/owner with "صنعت" in it
test_customers = ["مدیران صنعت", "نیرو فراب پاسارگاد"]
test_owners = ["صبا شیخی"]

# Test _find_entity_matches directly
match, alt = _find_entity_matches("صنیعت", test_customers)
print(f"  _find_entity_matches('صنیعت', {test_customers}) -> match={repr(match)}, alt={repr(alt)}")

match, alt = _find_entity_matches("مدیران صنیعت", test_customers)
print(f"  _find_entity_matches('مدیران صنیعت', {test_customers}) -> match={repr(match)}, alt={repr(alt)}")

# Test disambiguate with typo
kind, matched, note = disambiguate_entity("مدیران صنیعت", test_owners, test_customers)
print(f"  disambiguate_entity('مدیران صنیعت') -> kind={kind}, matched={repr(matched)}, note={repr(note)}")

print("\n" + "=" * 60)
print("Testing resolve_entity with mock service")
print("=" * 60)

# Create a mock service that returns our test data
class MockIncidentSqlService(IncidentSqlService):
    def distinct_entity_lists(self):
        return (owners, customers)

mock_service = MockIncidentSqlService()

resolve_tests = [
    ('مدیران صنعت چند تیکت دارند؟', 'customer', 'مدیران صنعت'),  # Not in mock data
    ('نیرو فراب چند تیکت دارد', 'customer', 'نیرو فراب پاسارگاد'),
    ('رضایی چند تیکت دارند؟', 'owner', 'مهسا رضایی'),
    ('مدیران صنیعت چند تیکت دارند؟', 'customer', 'مدیران صنعت'),  # Fuzzy
    ('؟', 'none', None),
]

print("\nRESOLVE_ENTITY TESTS (mock service):")
for tc, exp_kind, exp_name in resolve_tests:
    kind, name, note = mock_service.resolve_entity(tc)
    passed = kind == exp_kind and name == exp_name
    status = "PASS" if passed else "FAIL"
    if not passed:
        all_pass = False
    print(f"  [{status}] {repr(tc)} -> expected=({exp_kind}, {repr(exp_name)}), got=({kind}, {repr(name)})")

print("\n" + "=" * 60)
if all_pass:
    print("ALL TESTS PASSED!")
else:
    print("SOME TESTS FAILED!")
print("=" * 60)