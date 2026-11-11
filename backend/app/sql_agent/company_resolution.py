"""Account name matching with a bounded Reader candidate set."""
import re


PREFIX = re.compile(r"^(?:شرکت|کارخانه|موسسه|مؤسسه|سازمان|فروشگاه)\s+")
LETTERS = str.maketrans("يىك", "ییک")
CHOICE_LIMIT = 5
CANDIDATE_LIMIT = 51


def normalize_company(value):
    spaced = re.sub(r"[\s\u200c\u200d]+", " ", value.translate(LETTERS)).strip()
    return PREFIX.sub("", spaced).replace(" ", "").lower()


def _escaped(char):
    if "a" <= char <= "z":
        return f"[{char}{char.upper()}]"
    return {"ی": "[یيى]", "ک": "[کك]", "[": "[[]", "%": "[%]", "_": "[_]"}.get(char, char)


def normalized_substring_pattern(compact_name):
    return "%" + "%".join(map(_escaped, compact_name)) + "%"


def company_candidates_sql(table, name, limit=CANDIDATE_LIMIT):
    key = normalize_company(name)
    if not 2 <= len(key) <= 100:
        return None
    # Every exact, substring or one-edit match contains one of these ordered
    # subsequences. SQL only retrieves candidates; Python proves the tier.
    patterns = tuple(dict.fromkeys("%" + "%".join(map(_escaped, key[:i] + key[i+1:])) + "%"
                                   for i in range(len(key))))
    predicate = " OR ".join("[Name] LIKE ?" for _ in patterns)
    return (f"SELECT TOP {limit} [AccountId], [Name] FROM {table} "
            f"WHERE ({predicate}) ORDER BY [Name], [AccountId]"), patterns


def _one_edit(left, right):
    if len(left) > len(right):
        left, right = right, left
    if len(right) - len(left) > 1:
        return False
    for index, (a, b) in enumerate(zip(left, right)):
        if a != b:
            return left[index + (len(left) == len(right)):] == right[index + 1:]
    return True


def rank_company_candidates(name, rows):
    key = normalize_company(name)
    tiers = ([], [], [])
    for identity, label in rows:
        if not isinstance(label, str):
            continue
        candidate = normalize_company(label)
        if key == candidate:
            tiers[0].append((identity, label))
        elif key in candidate:
            tiers[1].append((identity, label))
        elif _one_edit(key, candidate):
            tiers[2].append((identity, label))
    return next((tier for tier in tiers if tier), [])
