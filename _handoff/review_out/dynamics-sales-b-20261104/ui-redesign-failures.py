import json
from pathlib import Path
import re

root = Path(__file__).resolve().parent
folders = [root / name for name in ('ui-redesign-offline', 'ui-redesign-baseline', 'ui-redesign-d97169d')]
runfiles = [folder / filename for folder, filename in zip(folders, ('results.json', 'retry.json', 'retry.json'))]
runs = [json.loads(p.read_text(encoding='utf-8-sig')) for p in runfiles]
files = [row['file'] for row in runs[1]]
failure = re.compile(r'^(?:FAIL|ERROR): (test_\w+) \(__main__\.(\w+)\.\1\)', re.M)

def failed(folder, file):
    log = folder / Path(file).stem / 'run.log'
    return {(cls, method) for method, cls in failure.findall(log.read_text(encoding='utf-8-sig'))}

reasons = {
    'test_permanent_plan_failures_never_retry_or_destroy_reference': 'سه فراخوانی _post_chat ثبت شد؛ انتظار یک فراخوانی بود.',
    'test_service_disabled_source_and_restricted_list_fields_are_not_bypassed': 'وضعیت clarify برگشت؛ تست done را انتظار داشت.',
    'test_json_mode_provider_requirement_is_met_before_internal_read': 'مسیر JSON mode با clarify خاتمه یافت؛ تست done را انتظار داشت.',
    'test_owner_normal_sse_persist_safe_diagnostic_and_preserve_pending': 'سه فراخوانی post ثبت شد؛ انتظار یک فراخوانی بود.',
    'test_groq_reasoning_contract_keeps_schema_and_completion_ceiling_without_retry': 'مقدار سقف توکن ۲۰۴۸ بود؛ انتظار ۷۰۰ بود.',
    'test_list_detail_explain_current_second_summary_share_original_list': 'context مورد انتظار None بود و فراخوانی .get با AttributeError شکست خورد.',
    'test_owner_not_found_then_full_name_keeps_the_original_count_and_open_filter': 'نام کامل به clarify ختم شد؛ تست done را انتظار داشت.',
    'test_unapproved_relationship_and_inactive_entity_have_specific_stops': 'دلیل entity_not_found برگشت؛ انتظار entity_unsupported بود.',
    'test_unknown_span_normalization_sends_only_unknown_token_categories': 'execute یک بار فراخوانی شد؛ تست صفر فراخوانی را انتظار داشت.',
    'test_unknown_values_never_egress_and_interpreter_cannot_drop_them': 'هیچ فراخوانی _post_chat ثبت نشد؛ انتظار یک فراخوانی بود.',
    'test_number_clarifies_projection_and_detaches_prior_ticket': 'دلیل clarification_limit_reached جای number_kind_ambiguous برگشت.',
    'test_owner_chain_one_session_recovers_after_clarification': 'در نوبت ۱۶ هر دو مسیر، clarification_limit_reached جای last_reference_ambiguous برگشت.',
    'test_number_pending_expiry_does_not_poison_next_question': 'دلیل clarification_limit_reached جای pending_expired برگشت.',
    'test_record_writer_incomplete_diagnostic_and_fail_closed': 'کلید max_tokens در payload نویسنده نبود و تست KeyError داد.',
    'test_reply_and_owner_field_variants_preserve_reference_normal_sse': 'شش زیرآزمونِ پرسش مالک در normal/SSE وضعیت generation_failed گرفتند؛ انتظار done بود.',
    'test_sales_installed_agent_and_catalog_gate_in_both_transports': 'درخواست فروش clarify برگشت؛ تست done را انتظار داشت.',
    'test_note_uses_the_current_sales_entity_type': 'درخواست یادداشت موجودیت فروش clarify برگشت؛ تست done را انتظار داشت.',
    'test_local_selection_reaches_coordinator_writer_and_shared_metrics_normal_sse': 'for_profile مدل fixture محلی را با PROHIBITED_MODEL رد کرد.',
}
lines = [
    '# مقایسهٔ ۱۸ روش ناموفق بک‌اند',
    '',
    'علت هر ردیف مشاهدهٔ شکست assertion یا exception است. زیرآزمون‌ها با روش والد شمرده شده‌اند.',
    '',
    '| نام کامل تست | علت مشاهده‌شده در worktree | 636c6b4 | d97169d |',
    '|---|---|---|---|',
]
total = 0
earlier_failed = 0
for file in files:
    observed, base, earlier = (failed(folder, file) for folder in folders)
    assert observed == base, (file, observed ^ base)
    module = Path(file).stem
    for cls, method in sorted(observed):
        total += 1
        earlier_failed += (cls, method) in earlier
        result = 'شکست' if (cls, method) in earlier else 'موفق'
        lines.append(f'| `{module}.{cls}.{method}` | {reasons[method]} | شکست | {result} |')
assert total == len(reasons) == 18
lines.extend(['', f'از این ۱۸ روش، {earlier_failed} مورد در d97169d هم ناموفق بود.'])
for folder, run in zip(folders, runs):
    lines.extend(['', f'## فرمان‌های دقیق {folder.name}', '', '```powershell'])
    for row in run:
        if row['file'] in files:
            lines.append('& ' + ' '.join("'" + part.replace("'", "''") + "'" for part in row['command']))
    lines.extend(['```', '', 'لاگ خام هر فایل در پوشهٔ هم‌نام آن کنار JSON فرمان‌ها ذخیره شده است.'])
(root / 'ui-redesign-failures.md').write_text('\n'.join(lines).replace('\\`', '`') + '\n', encoding='utf-8')
print(total, earlier_failed)
