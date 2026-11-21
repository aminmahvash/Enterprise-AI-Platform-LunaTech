import sys

# 1. Update ChatPanel.jsx
path_chat = r'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\frontend\src\components\ChatPanel.jsx'
with open(path_chat, 'r', encoding='utf-8') as f:
    chat_content = f.read()

has_crlf = '\r\n' in chat_content
nl = '\r\n' if has_crlf else '\n'

old_starters = (
    "const STARTERS = [\n"
    "  // Exact string of the backend capability path (ask/stream parity verified\n"
    "  // server-side: provider \"system\" / model \"catalog\", no LLM/SQL).\n"
    "  'چه کارهایی میتونی بکنی؟',\n"
    "  'در ۳۰ روز اخیر چند تیکت ثبت شده است؟',\n"
    "  'آخرین تیکت‌های ثبت‌شده را نشان بده',\n"
    "  'تعداد فرصت‌های باز چقدر است؟',\n"
    "  'تعداد سرنخ‌های جدید چقدر است؟',\n"
    "]"
)

new_starters = (
    "const STARTERS = [\n"
    "  'آخرین تیکت‌های ثبت‌شده را نشان بده',\n"
    "  'این ماه چند تیکت ثبت شده؟',\n"
    "  'بیشترین مبلغ فاکتور امسال برای کدام مشتری بوده؟',\n"
    "  'سفارش‌های امسال چندتاست؟',\n"
    "  'تعداد فرصت‌های باز چقدر است؟',\n"
    "]"
)

chat_content = chat_content.replace(old_starters.replace('\n', nl), new_starters.replace('\n', nl))

# Update details & meta in ChatPanel.jsx
target_block = (
    "              {m.role === 'assistant' && !isLive && (\n"
    "                <div className=\"answer-meta\">\n"
    "                  <span className=\"usage\" data-testid=\"trace-id\">کد پیگیری: <span dir=\"ltr\">{m.meta?.trace_id || m.requestId?.slice(0, 12) || '—'}</span></span>\n"
    "                  <span className=\"usage\" data-testid=\"response-runtime\">نسخه: <span dir=\"ltr\">{m.meta?.runtime_build_id || 'احرازنشده'}</span> · پورت: {m.meta?.service_port || 'احرازنشده'}</span>\n"
)

replacement_block = (
    "              {m.role === 'assistant' && !isLive && (\n"
    "                <div className=\"answer-meta\">\n"
)

if target_block.replace('\n', nl) in chat_content:
    print("Found target_block in ChatPanel.jsx")

# Let's inspect the exact lines in ChatPanel.jsx around 347-396
lines = chat_content.split(nl)
new_lines = []
skip = False
i = 0
while i < len(lines):
    line = lines[i]
    if "<span className=\"usage\" data-testid=\"trace-id\">" in line and i > 0 and 'answer-meta' in lines[i-1]:
        # we found the start of meta spans before badge
        # advance past trace-id and response-runtime
        i += 2
        continue
    if "{reason && (" in line:
        # replace reason block with unified details
        # find end of reason block </details>
        details_end = i
        while details_end < len(lines) and "</details>" not in lines[details_end]:
            details_end += 1
        
        replacement = [
            "                  <details",
            "                    className={`answer-reason ${reason ? (reason.known ? '' : 'unknown') : 'answer-tech-details'}`}",
            "                  >",
            "                    <summary>جزئیات فنی پاسخ</summary>",
            "                    <div className=\"tech-details-body\">",
            "                      {reason && (",
            "                        <div>{reason.known && <span>{reason.text} · </span>}<code className=\"ltr\">{reason.code}</code></div>",
            "                      )}",
            "                      <div><span className=\"usage\" data-testid=\"trace-id\">کد پیگیری: <span dir=\"ltr\">{m.meta?.trace_id || m.requestId?.slice(0, 12) || '—'}</span></span></div>",
            "                      <div><span className=\"usage\" data-testid=\"response-runtime\">نسخه: <span dir=\"ltr\">{m.meta?.runtime_build_id || 'احرازنشده'}</span> · پورت: {m.meta?.service_port || 'احرازنشده'}</span></div>",
            "                      {requested && badge.type === 'model' && requested !== badge.text && (",
            "                        <div>",
            "                          <span className=\"answer-requested\" title=\"Provider/Model درخواستی این پیام (مقدار واقعی همان نشان مجاور است)\">",
            "                            {m.meta?.source_type === 'general_chat' ? 'نقش مدل (انتخاب بخش SQL): ' : 'درخواستی: '}{requested}",
            "                          </span>",
            "                        </div>",
            "                      )}",
            "                      {m.usage && (",
            "                        <div className=\"usage\">",
            "                          In: {m.usage.input_tokens ?? '-'} | Out: {m.usage.output_tokens ?? '-'} | Total: {m.usage.total_tokens ?? '-'}",
            "                          {m.usage.reasoning_tokens != null ? ` | Reasoning: ${m.usage.reasoning_tokens}` : ''}",
            "                          {m.cost ? ` | ${m.cost}` : ''}",
            "                        </div>",
            "                      )}",
            "                    </div>",
            "                  </details>"
        ]
        new_lines.extend(replacement)
        i = details_end + 2 # skip closing )}
        continue
    if "{requested && badge.type === 'model' && requested !== badge.text && (" in line:
        # skip separate requested outside details
        while i < len(lines) and "</span>" not in lines[i]:
            i += 1
        i += 2 # skip </span> and )}
        continue
    if "function DataTable({ table }) {" in line:
        new_lines.append(line)
        new_lines.append("  const allColumns = table?.columns || []")
        new_lines.append("  const rows = table?.rows || []")
        new_lines.append("  const isInternal = (c) => {")
        new_lines.append("    const l = c.toLowerCase()")
        new_lines.append("    if (l === 'ticketnumber' || l === 'invoicenumber' || l === 'ordernumber' || l === 'quotenumber') return false")
        new_lines.append("    return l.endsWith('id') || l === 'objecttypecode' || l === 'customeridtype'")
        new_lines.append("  }")
        new_lines.append("  const columns = allColumns.length > 1 && allColumns.some(c => !isInternal(c)) ? allColumns.filter(c => !isInternal(c)) : allColumns")
        i += 3 # skip const columns, const rows
        continue
    new_lines.append(line)
    i += 1

updated_chat = nl.join(new_lines)
with open(path_chat, 'w', encoding='utf-8') as f:
    f.write(updated_chat)
print("Updated ChatPanel.jsx successfully")
