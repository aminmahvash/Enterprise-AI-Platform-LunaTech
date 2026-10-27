"""Detection-only Persian normalization; never use to rewrite record values."""
import re

_TRANSLATE = str.maketrans('يىك۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', 'ییک01234567890123456789')
QUOTED_TEXT = re.compile(r'«[^»]*»|"[^"]*"|\'[^\']*\'|‹[^›]*›|“[^”]*”')


def quote_aware_detection(text):
    """Only explicit name/title roles hide quotations; other quotes keep text."""
    def replace(match):
        if re.search(r'(?<!\w)(?:با\s+نام|نام|عنوان|شرکت|مشتری)\s*$', text[:match.start()]):
            return ' ' * len(match[0])
        return match[0][1:-1]
    return QUOTED_TEXT.sub(replace, text)


def normalize_text(text, *, lowercase=True):
    value = str(text or '').translate(_TRANSLATE).replace('\u200c', ' ')
    value = re.sub(r'(?<=[\u0600-\u06FF])[-\u2010\u2011\u2012\u2013\u2014_]+(?=[\u0600-\u06FF])', ' ', value)
    return ' '.join((value.lower() if lowercase else value).split())


def original_fragment(text, fragment):
    """Recover original spelling for a detection-only ambiguous-name slot."""
    words = list(re.finditer(r'[^\s\u200c]+', str(text)))
    target = normalize_text(fragment)
    for i, first in enumerate(words):
        for last in words[i:]:
            candidate = str(text)[first.start():last.end()]
            value = normalize_text(candidate).strip(' «»\"\'؟?،,.')
            if value == target:
                return candidate.strip(' «»\"\'؟?،,.')
            if len(value) > len(target):
                break
    return fragment
