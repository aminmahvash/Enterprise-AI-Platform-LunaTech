"""Detection-only Persian normalization; never use to rewrite record values."""
import re

_TRANSLATE = str.maketrans('يىك۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', 'ییک01234567890123456789')
QUOTED_TEXT = re.compile(r'«[^»]*»|"[^"]*"|\'[^\']*\'|‹[^›]*›|“[^”]*”')

def strip_terminal_request_operator(value):
    """Separate a grammatical request suffix from a literal name candidate.

    A bare/quoted name is not corrected. Only the terminal verb phrase is
    consumed; a company actually named رو or نشون remains a possible value.
    """
    return re.sub(r'\s+(?:(?:را|رو)\s+)?(?:(?:نشان|نشون|نمایش)\s+)?(?:بده|بدهید|بدین)\s*[؟?!.،,]*$', '',value).strip()


def normalize_question_spelling(text):
    """Correct structural CRM typos only; never alter quoted/name values."""
    value=str(text or '')
    protected=[m.span() for m in QUOTED_TEXT.finditer(value)]
    role=re.search(r'(?<!\w)(?:با نام|عنوان|شرکت|مشتری|مالک|مسئول|خانم|آقای)\s+',value)
    if role:protected.append((role.end(),len(value)))
    def fix(match):
        if any(a<=match.start()<b for a,b in protected):return match[0]
        word = match[0]
        if word == 'عداد': return 'تعداد'
        if word == 'هقته': return 'هفته'
        if word == 'کرندند': return 'کردند'
        return word.replace('تکیت','تیکت',1)
    value=re.sub(r'(?<!\w)(?:عداد|هقته|کرندند|تکیت(?:های|ها)?)(?!\w)',fix,value)
    protected=[m.span() for m in QUOTED_TEXT.finditer(value)]
    role=re.search(r'(?<!\w)(?:با نام|عنوان|شرکت|مشتری|مالک|مسئول|خانم|آقای)\s+',value)
    if role:protected.append((role.end(),len(value)))
    # One-edit repair only in grammatical operator positions. A bare/quoted
    # record value is never a fuzzy candidate or a customer lookup.
    def one_edit(a,b):
        if abs(len(a)-len(b))>1:return False
        if len(a)==len(b):
            d=[i for i,(x,y) in enumerate(zip(a,b)) if x!=y]
            return len(d)==1 or len(d)==2 and d[1]==d[0]+1 and a[d[0]]==b[d[1]] and a[d[1]]==b[d[0]]
        if len(a)>len(b):a,b=b,a
        return any(a==b[:i]+b[i+1:] for i in range(len(b)))
    def operator_fix(m):
        if any(a<=m.start()<b for a,b in protected):return m[0]
        word=m[0];before=value[:m.start()];after=value[m.end():]
        candidates= ('لیست','فهرست') if re.search(r'را\s*$',before) and re.match(r'\s+کن(?:ید)?\b',after) else ('ثبت','ایجاد') if re.match(r'\s+شده\b',after) else ('یعنی',) if re.match(r'\s+(?:چی|چیست|چیه|چه)\b',after) and not re.search(r'\b(?:تعداد|چند|شمارش|فهرست|لیست)\b',before) else ()
        matches=[v for v in candidates if one_edit(word,v)]
        return matches[0] if len(matches)==1 else word
    return re.sub(r'\w+',operator_fix,value)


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


def normalize_with_offsets(text, *, lowercase=True):
    """The detection policy plus spans into the original, unmodified string."""
    raw = str(text or '')
    value = raw.translate(_TRANSLATE).replace('\u200c', ' ')
    spans = [(i, i+1) for i in range(len(value))]
    parts, mapped, cursor = [], [], 0
    for match in re.finditer(r'(?<=[\u0600-\u06FF])[-\u2010\u2011\u2012\u2013\u2014_]+(?=[\u0600-\u06FF])', value):
        parts.extend(value[cursor:match.start()]);mapped.extend(spans[cursor:match.start()])
        parts.append(' ');mapped.append((match.start(), match.end()));cursor=match.end()
    parts.extend(value[cursor:]);mapped.extend(spans[cursor:])
    if lowercase:
        # Whole-string casing retains Python's contextual Unicode behavior.
        folded=''.join(parts).lower()
        mapped=[span for char,span in zip(parts,mapped) for _ in char.lower()]
        parts=list(folded)
    output, offsets, pending = [], [], None
    for char, span in zip(parts, mapped):
        if char.isspace():
            pending = (pending[0] if pending else span[0], span[1])
            continue
        if pending and output:
            output.append(' ');offsets.append(pending)
        pending = None
        output.append(char);offsets.append(span)
    return ''.join(output), tuple(offsets)


def original_span(text, start, end, *, lowercase=True):
    """Extract a normalized match's value by offsets, never by rewriting it."""
    _, offsets = normalize_with_offsets(text, lowercase=lowercase)
    if start < 0 or end > len(offsets) or start >= end:return ''
    return str(text)[offsets[start][0]:offsets[end-1][1]]


def original_fragment(text, fragment, *, alef_equivalent=False):
    """Recover a unique original value; ambiguity has no normalized fallback.

    Alef equivalence is only for the existing legacy classifier's candidates.
    It changes detection, never the returned literal.
    """
    value, offsets = normalize_with_offsets(text)
    target = normalize_text(fragment).strip(' «»\"\'؟?،,.')
    if alef_equivalent:
        value=re.sub(r'\bآ','ا',value);target=re.sub(r'\bآ','ا',target)
    if not target:return ''
    candidates={str(text)[offsets[m.start()][0]:offsets[m.end()-1][1]]
                for m in re.finditer(r'(?<!\w)'+re.escape(target)+r'(?!\w)',value)}
    return next(iter(candidates)) if len(candidates)==1 else ''


_QWERTY_TO_FA = {
    'q': 'ض', 'w': 'ص', 'e': 'ث', 'r': 'ق', 't': 'ف', 'y': 'غ', 'u': 'ع', 'i': 'ه', 'o': 'خ', 'p': 'ح', '[': 'ج', ']': 'چ', '\\': 'پ',
    'a': 'ش', 's': 'س', 'd': 'ی', 'f': 'ب', 'g': 'ل', 'h': 'ا', 'j': 'ت', 'k': 'ن', 'l': 'م', ';': 'ک', "'": 'گ',
    'z': 'ظ', 'x': 'ط', 'c': 'ز', 'v': 'ر', 'b': 'ذ', 'n': 'د', 'm': 'ئ', ',': 'و',
    'C': 'ژ', 'H': 'آ', 'T': '،', '?': '؟'
}
_COMMON_ENGLISH = {
    'what', 'how', 'why', 'when', 'where', 'who', 'which', 'is', 'are', 'the', 'a', 'an', 'and', 'or', 'to', 'for',
    'in', 'on', 'at', 'by', 'from', 'with', 'show', 'list', 'open', 'closed', 'ticket', 'tickets', 'lead', 'leads',
    'opportunity', 'opportunities', 'help', 'hello', 'hi', 'yes', 'no', 'can', 'could', 'would', 'should', 'me', 'my',
    'you', 'your', 'all', 'count', 'detail', 'details', 'status', 'priority', 'date', 'customer', 'company', 'owner', 'name'
}

def transliterate_qwerty_persian(text: str) -> str:
    raw = str(text or '').strip()
    if not raw:
        return raw
    if re.search(r'[\u0600-\u06FF]', raw):
        return raw
    if not re.fullmatch(r'[\x20-\x7E]+', raw):
        return raw
    words = re.findall(r'[a-zA-Z]+', raw.lower())
    if any(w in _COMMON_ENGLISH for w in words):
        return raw
    converted = ''.join(_QWERTY_TO_FA.get(c, c) for c in raw)
    if re.search(r'[\u0600-\u06FF]', converted):
        return converted
    return raw
