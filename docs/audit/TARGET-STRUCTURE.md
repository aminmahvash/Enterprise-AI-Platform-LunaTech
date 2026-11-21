# ساختار هدف

```text
core/
  planning/   routing/   sql/   answers/   conversation/   llm/
connectors/
  sqlserver/
adapters/
  dynamics_crm/
tenants/
  lunatech/
    schema.yaml   labels.yaml   rules.yaml   features.yaml
ui/
  backend/   src/
eval/
  lunatech/
    regression/   acceptance/
tests/
scripts/
```

`core` مسئول برنامه، ساخت و اعتبارسنجی SQL، اسکوپ، گارد فقط‌خواندنی، گارد عددی، پاسخ فارسی و قرارداد مستقل از provider است. `connectors/sqlserver` اتصال، Reader، بودجه و مرز اجرای فقط‌خواندنی را پیاده می‌کند. adapter داینامیکس متادیتا، StringMap و قواعد UTC و CreatedOn را فراهم می‌کند. YAML یا JSON هر tenant جدول و رابطه، برچسب، دامنه، سنجه، grant و فلگ را تعریف می‌کند. UI قرارداد HTTP، نشست، پنل‌ها و wiring را مالک است.

هر شرکت یا جدول جدید با تغییر تنظیمات tenant و بازبینی مجوز و projection اضافه می‌شود. سؤال مشخص و انتظار نتیجهٔ آن فقط در eval و fixture باقی می‌ماند. برنامه‌ریز با شناسه‌های معنایی پیکربندی و قابلیت‌های connector کار می‌کند.

## برنامهٔ مهاجرت

| کارت | هدف | فایل‌های تغییر | ریسک | معیار سبز شدن | بدون دیتابیس شرکت |
| --- | --- | --- | --- | --- | --- |
| ۱. پاک‌سازی داده و رازها | جداسازی شواهد، لاگ، نسخهٔ اسکیما و راز | `.gitignore`، `.env.example`، `artifacts/**`، `evidence/**`، `_handoff/**` و `backend/app/text2sql/installations/*` | از دست رفتن امکان بازپخش | درخت محصول فقط دادهٔ عمومی یا fixture مصنوعی داشته باشد. آرشیو خصوصی قابل بازیابی باشد و راز تأییدشده باطل و عوض شود. | بله، جز تأیید تعویض راز در سامانهٔ مالک. |
| ۲. انتقال ارزیابی | ساخت eval مستقل با manifest موردها | `qbank/{followup_close_regression,followup_close_harness,runner}.py` از آرشیو، `backend/test_*acceptance*.py`، `scripts/server_acceptance.py` و `eval/lunatech/**` | از دست رفتن کیس یا وابستگی آن | manifest همهٔ R01–R15 و A1–A8 را پوشش دهد. CI با stub اجرا شود و اجرای زنده opt-in باشد. | قرارداد runner بله، بررسی نتیجهٔ واقعی خیر. |
| ۳. رابط مدل و اتصال | جدا کردن provider، Reader و اجرای فقط‌خواندنی | `backend/app/providers/**`، `backend/app/text2sql/{live,reader,service,provider}.py`، `backend/app/sql/{client,safety}.py` | تغییر بودجه، لغو نوبت یا egress | تست بودجه، timeout، گارد و مجوز با provider و Reader جعلی سبز باشد. | بله برای قرارداد. Smoke گویش با SQL Server آزمایشی. |
| ۴. مرز Dynamics | استخراج StringMap، قواعد زمان و scope و سنجهٔ CRM | `backend/app/text2sql/{engine,understood_engine,understood_sql,bound_engine,schema_metadata,schema_projection,catalog}.py` و `backend/app/sql_agent/{dynamics_metadata,semantic_catalog,owner_scope}.py`، `tenants/lunatech/**` | تغییر اسکوپ، تاریخ یا گروه‌بندی | در دو tenant مصنوعی متفاوت، افزودن جدول فقط به‌وسیلهٔ YAML انجام شود و گارد با grant محدود عمل کند. | بله برای قرارداد. تطبیق نصب به بازبینی زنده نیاز دارد. |
| ۵. حذف کد مرده | حذف مسیرهای بدون مصرف و فلگ‌های بی‌اثر پس از جایگزینی | `backend/app/core/config.py`، `backend/app/services/{chat_service,question_router,timefilter}.py`، `backend/app/sql_agent/unified_chat.py` و اسکریپت‌های موقت | قطع مسیر operator یا fixture | ماتریس نقاط ورود و پوشش تست نشان دهند مسیر باقی‌مانده قراردادهای لازم را دارد. | بله، با fixture و تنظیمات ترکیبی. |
| ۶. تفکیک UI | جابه‌جایی چت، بیلدر و داشبورد با قرارداد HTTP مشترک | `frontend/**`، `backend/app/api/**`، `backend/app/text2sql/{routes,schema_routes,dashboard_routes}.py` و launcherها | شکست احراز هویت، استریم یا نمودار | build، چت، فعال‌سازی اسکیما، نمودار و refresh داشبورد در fixture سبز شوند. | بله، با API و fixture مصنوعی. |

## نگاشت فایل‌های غیرکد و اسنپ‌شات

قواعد از بالا به پایین اعمال می‌شوند و `**` ادامهٔ مسیر فعلی است.

| مسیر فعلی | مقصد پیشنهادی |
| --- | --- |
| `_handoff/**`، `artifacts/**`، `evidence/**` و `docs/artifacts/**` | مخزن خصوصی جدا با مسیر آرشیو موجود، شامل کپی‌های کد. |
| `qbank/**` در آرشیو `a8992db` | `eval/lunatech/**` برای ورودی و runner پالایش‌شده، مخزن خصوصی جدا برای نتیجه و trace واقعی. |
| `data/schema_v*.json` و `data/schema_active.json` زمان اجرا | `tenants/lunatech/schema/**` برای projection بازبینی‌شده و state خصوصی برای نسخه و اشاره‌گر اجرایی. |
| `backend/app/schema_catalog.json`، `backend/app/sql_agent/{owner_scope_baseline,incident_semantic_catalog}.v1.json` و `backend/app/text2sql/installations/lunatech-review.json` | `tenants/lunatech/schema.yaml` و `tenants/lunatech/rules.yaml` پس از پالایش. |
| `backend/app/text2sql/installations/fixture.json` و `frontend/tests/fixtures/**` | `tests/fixtures/**` برای fixture مصنوعی. |
| `backend/golden_dataset.json`، `backend/owner_acceptance*.json` و `backend/test_router_out.json` | `eval/lunatech/**` برای تعریف پالایش‌شدهٔ موارد و مخزن خصوصی جدا برای نتیجهٔ واقعی. |
| `frontend/public/config/sample_questions.json` | `tenants/lunatech/sample_questions.yaml` پس از بازبینی. |
| `.env.example` و `frontend/.env.example` | `.env.example` با نام و placeholder عمومی. |
| `frontend/**` غیرکد | `ui/**` با ساختار نسبی، شامل manifest و lockfile. |
| requirements و `.gitignore` | ریشه. وابستگی مستقل eval به `eval/lunatech/` می‌رود. |
| فایل‌های پشتیبان، متن خروجی و فایل‌های موقت ریشه | مخزن خصوصی جدا برای شواهد قابل نگه‌داری. حذف پس از بررسی مصرف‌کننده. |
| `docs/**` و سایر Markdownها | `docs/**` با مسیر موجود. گزارش عملیاتی شرکت به مخزن خصوصی جدا برود. |
| سایر فایل‌های غیرکد | مخزن خصوصی جدا برای خروجی و پشتیبان، یا بستهٔ مصرف‌کننده برای دادهٔ مصنوعی و تنظیم عمومی. در صورت ابهام مقصد تا بررسی مصرف‌کننده نامشخص است. |

`backend/app/`، `frontend/src/` و `scripts/` در نسخهٔ تحویل و پایه یکسان‌اند. اسنپ‌شات تعدادی تست و ابزار توسعهٔ تحویل را کم کرده و `_handoff/` را افزوده است. نگاشت یک‌به‌یک در ادامه به کد نسخهٔ تحویل ارجاع دارد.

## نگاشت تک‌به‌تک فایل‌های کد نسخهٔ تحویل

| مسیر فعلی | مقصد پیشنهادی |
| --- | --- |
| add_topic.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| artifacts/phase3-b2-reproduction/test_frontend_parser.mjs | مخزن خصوصی جدا / artifacts/phase3-b2-reproduction/test_frontend_parser.mjs |
| artifacts/snapshot_pre_c2/backend/app/services/chat_service.py | مخزن خصوصی جدا / artifacts/snapshot_pre_c2/backend/app/services/chat_service.py |
| artifacts/snapshot_pre_c2/backend/app/services/incident_sql.py | مخزن خصوصی جدا / artifacts/snapshot_pre_c2/backend/app/services/incident_sql.py |
| artifacts/snapshot_pre_c2/backend/test_phase3_completion_suite.py | مخزن خصوصی جدا / artifacts/snapshot_pre_c2/backend/test_phase3_completion_suite.py |
| artifacts/snapshot_pre_c2/backend/test_phase3_turn_c.py | مخزن خصوصی جدا / artifacts/snapshot_pre_c2/backend/test_phase3_turn_c.py |
| artifacts/snapshot_pre_c3_20261007_1505/chat_service.py | مخزن خصوصی جدا / artifacts/snapshot_pre_c3_20261007_1505/chat_service.py |
| artifacts/snapshot_pre_c3_20261007_1505/incident_sql.py | مخزن خصوصی جدا / artifacts/snapshot_pre_c3_20261007_1505/incident_sql.py |
| artifacts/snapshot_pre_c3_20261007_1505/test_golden_offline.py | مخزن خصوصی جدا / artifacts/snapshot_pre_c3_20261007_1505/test_golden_offline.py |
| artifacts/snapshot_pre_c3_20261007_1505/test_phase3_completion_suite.py | مخزن خصوصی جدا / artifacts/snapshot_pre_c3_20261007_1505/test_phase3_completion_suite.py |
| artifacts/snapshot_pre_c3_20261007_1505/test_phase3_turn_c2.py | مخزن خصوصی جدا / artifacts/snapshot_pre_c3_20261007_1505/test_phase3_turn_c2.py |
| artifacts/sql-agent-sales-20261030/run_checks.py | مخزن خصوصی جدا / artifacts/sql-agent-sales-20261030/run_checks.py |
| artifacts/sql-agent-stabilization-20261027/inspect_q096.py | مخزن خصوصی جدا / artifacts/sql-agent-stabilization-20261027/inspect_q096.py |
| artifacts/sql-agent-stabilization-20261027/inspect_reports.py | مخزن خصوصی جدا / artifacts/sql-agent-stabilization-20261027/inspect_reports.py |
| artifacts/sql-agent-stabilization-20261027/run_acceptance.py | مخزن خصوصی جدا / artifacts/sql-agent-stabilization-20261027/run_acceptance.py |
| backend/app/analytics/__init__.py | core/analytics/__init__.py |
| backend/app/analytics/base.py | core/analytics/base.py |
| backend/app/analytics/pandas_engine.py | core/analytics/pandas_engine.py |
| backend/app/api/__init__.py | ui/backend/api/__init__.py |
| backend/app/api/chat.py | ui/backend/api/chat.py |
| backend/app/api/dashboard.py | ui/backend/api/dashboard.py |
| backend/app/api/files.py | ui/backend/api/files.py |
| backend/app/api/health.py | ui/backend/api/health.py |
| backend/app/api/llm.py | ui/backend/api/llm.py |
| backend/app/api/rag.py | ui/backend/api/rag.py |
| backend/app/api/ui_info.py | ui/backend/api/ui_info.py |
| backend/app/core/__init__.py | core/core/__init__.py |
| backend/app/core/audit.py | core/core/audit.py |
| backend/app/core/auth.py | core/core/auth.py |
| backend/app/core/config.py | core/core/config.py |
| backend/app/core/container.py | core/core/container.py |
| backend/app/core/local_test.py | core/core/local_test.py |
| backend/app/core/logging_setup.py | core/core/logging_setup.py |
| backend/app/core/provider_policy.py | core/core/provider_policy.py |
| backend/app/core/request_lifetime.py | core/core/request_lifetime.py |
| backend/app/core/text_normalization.py | core/core/text_normalization.py |
| backend/app/core/url_safety.py | core/core/url_safety.py |
| backend/app/main.py | ui/backend/main.py |
| backend/app/parsers/__init__.py | core/parsers/__init__.py |
| backend/app/parsers/base.py | core/parsers/base.py |
| backend/app/parsers/csv.py | core/parsers/csv.py |
| backend/app/parsers/docx.py | core/parsers/docx.py |
| backend/app/parsers/excel.py | core/parsers/excel.py |
| backend/app/parsers/factory.py | core/parsers/factory.py |
| backend/app/parsers/pdf.py | core/parsers/pdf.py |
| backend/app/parsers/txt.py | core/parsers/txt.py |
| backend/app/providers/__init__.py | core/llm/__init__.py |
| backend/app/providers/anthropic.py | core/llm/anthropic.py |
| backend/app/providers/base.py | core/llm/base.py |
| backend/app/providers/embeddings.py | core/llm/embeddings.py |
| backend/app/providers/extra_openai.py | core/llm/extra_openai.py |
| backend/app/providers/factory.py | core/llm/factory.py |
| backend/app/providers/gemini.py | core/llm/gemini.py |
| backend/app/providers/gemini_egress.py | core/llm/gemini_egress.py |
| backend/app/providers/json_output.py | core/llm/json_output.py |
| backend/app/providers/model_catalog.py | core/llm/model_catalog.py |
| backend/app/providers/ollama.py | core/llm/ollama.py |
| backend/app/providers/openai.py | core/llm/openai.py |
| backend/app/providers/sentence_transformer.py | core/llm/sentence_transformer.py |
| backend/app/rag/__init__.py | core/rag/__init__.py |
| backend/app/rag/chroma_store.py | core/rag/chroma_store.py |
| backend/app/rag/chunker.py | core/rag/chunker.py |
| backend/app/rag/clean.py | core/rag/clean.py |
| backend/app/rag/pipeline.py | core/rag/pipeline.py |
| backend/app/rag/vectorstore.py | core/rag/vectorstore.py |
| backend/app/rag/vectorstore_factory.py | core/rag/vectorstore_factory.py |
| backend/app/schemas/__init__.py | core/schemas/__init__.py |
| backend/app/schemas/chat.py | core/schemas/chat.py |
| backend/app/schemas/common.py | core/schemas/common.py |
| backend/app/schemas/file.py | core/schemas/file.py |
| backend/app/schemas/rag.py | core/schemas/rag.py |
| backend/app/services/__init__.py | core/services/__init__.py |
| backend/app/services/answer_style.py | core/services/answer_style.py |
| backend/app/services/chat_service.py | ui/backend/chat.py + core/conversation/ + adapters/dynamics_crm/ + tenants/lunatech/rules.yaml |
| backend/app/services/cloud_chat.py | core/services/cloud_chat.py |
| backend/app/services/cloud_connection.py | core/services/cloud_connection.py |
| backend/app/services/company_360.py | adapters/dynamics_crm/services/company_360.py |
| backend/app/services/conversation_flow.py | core/services/conversation_flow.py |
| backend/app/services/crm_task_service.py | adapters/dynamics_crm/services/crm_task_service.py |
| backend/app/services/crm_vocabulary.py | adapters/dynamics_crm/services/crm_vocabulary.py |
| backend/app/services/current_message_intent.py | core/services/current_message_intent.py |
| backend/app/services/dashboard.py | ui/backend/services/dashboard.py |
| backend/app/services/deployment_mapping.py | tenants/lunatech/deployment_mapping.yaml |
| backend/app/services/domain_registry.py | tenants/lunatech/domain_registry.yaml |
| backend/app/services/file_repository.py | core/services/file_repository.py |
| backend/app/services/file_service.py | core/services/file_service.py |
| backend/app/services/filter_coverage.py | core/services/filter_coverage.py |
| backend/app/services/gates.py | core/services/gates.py |
| backend/app/services/hybrid_router.py | core/services/hybrid_router.py |
| backend/app/services/incident_sql.py | adapters/dynamics_crm/services/incident_sql.py |
| backend/app/services/incident_text_sql.py | adapters/dynamics_crm/services/incident_text_sql.py |
| backend/app/services/kb_builder.py | core/services/kb_builder.py |
| backend/app/services/mapping_validator.py | core/services/mapping_validator.py |
| backend/app/services/model_registry.py | core/services/model_registry.py |
| backend/app/services/model_router.py | core/services/model_router.py |
| backend/app/services/progress.py | core/services/progress.py |
| backend/app/services/public_payload.py | core/services/public_payload.py |
| backend/app/services/question_router.py | core/routing/ یا core/answers/ برای منطق عمومی + tenants/lunatech/rules.yaml برای قرارداد tenant |
| backend/app/services/relevance.py | core/services/relevance.py |
| backend/app/services/session_ids.py | core/services/session_ids.py |
| backend/app/services/sql_analytics.py | connectors/sqlserver/services/sql_analytics.py |
| backend/app/services/status.py | adapters/dynamics_crm/services/status.py |
| backend/app/services/structured_interpreter.py | core/services/structured_interpreter.py |
| backend/app/services/table_rag_service.py | core/services/table_rag_service.py |
| backend/app/services/ticket_thread.py | adapters/dynamics_crm/services/ticket_thread.py |
| backend/app/services/timefilter.py | core/services/timefilter.py |
| backend/app/sql/__init__.py | core/sql/__init__.py |
| backend/app/sql/client.py | connectors/sqlserver/sql/client.py |
| backend/app/sql/safety.py | core/sql/safety.py |
| backend/app/sql_agent/__init__.py | core/sql_agent/__init__.py |
| backend/app/sql_agent/acceptance_budget.py | core/sql_agent/acceptance_budget.py |
| backend/app/sql_agent/agent.py | core/sql_agent/agent.py |
| backend/app/sql_agent/amount_request.py | core/sql_agent/amount_request.py |
| backend/app/sql_agent/catalog.py | core/sql_agent/catalog.py |
| backend/app/sql_agent/catalog_admin.py | core/sql_agent/catalog_admin.py |
| backend/app/sql_agent/catalog_answers.py | core/routing/ یا core/answers/ برای منطق عمومی + tenants/lunatech/rules.yaml برای قرارداد tenant |
| backend/app/sql_agent/catalog_metadata.py | core/sql_agent/catalog_metadata.py |
| backend/app/sql_agent/company_resolution.py | core/sql_agent/company_resolution.py |
| backend/app/sql_agent/concept_scope.py | core/sql_agent/concept_scope.py |
| backend/app/sql_agent/conversational_agent.py | core/sql_agent/conversational_agent.py |
| backend/app/sql_agent/dynamics_metadata.py | adapters/dynamics_crm/sql_agent/dynamics_metadata.py |
| backend/app/sql_agent/executor.py | core/sql_agent/executor.py |
| backend/app/sql_agent/failure_category.py | core/sql_agent/failure_category.py |
| backend/app/sql_agent/formatter.py | core/sql_agent/formatter.py |
| backend/app/sql_agent/incident_natural.py | adapters/dynamics_crm/sql_agent/incident_natural.py |
| backend/app/sql_agent/incident_states.py | adapters/dynamics_crm/sql_agent/incident_states.py |
| backend/app/sql_agent/language_interpreter.py | core/sql_agent/language_interpreter.py |
| backend/app/sql_agent/linked_leads.py | adapters/dynamics_crm/sql_agent/linked_leads.py |
| backend/app/sql_agent/local_name_read.py | adapters/dynamics_crm/sql_agent/local_name_read.py |
| backend/app/sql_agent/local_panel.py | core/sql_agent/local_panel.py |
| backend/app/sql_agent/local_role_read.py | adapters/dynamics_crm/sql_agent/local_role_read.py |
| backend/app/sql_agent/log.py | core/sql_agent/log.py |
| backend/app/sql_agent/mock_pilot.py | core/sql_agent/mock_pilot.py |
| backend/app/sql_agent/multi_provider_chain.py | core/sql_agent/multi_provider_chain.py |
| backend/app/sql_agent/owner_diagnostics.py | core/sql_agent/owner_diagnostics.py |
| backend/app/sql_agent/owner_enrollment.py | core/sql_agent/owner_enrollment.py |
| backend/app/sql_agent/owner_followups.py | core/sql_agent/owner_followups.py |
| backend/app/sql_agent/owner_local_control.py | core/sql_agent/owner_local_control.py |
| backend/app/sql_agent/owner_models.py | core/sql_agent/owner_models.py |
| backend/app/sql_agent/owner_provider.py | core/sql_agent/owner_provider.py |
| backend/app/sql_agent/owner_runtime.py | core/sql_agent/owner_runtime.py |
| backend/app/sql_agent/owner_scope.py | adapters/dynamics_crm/sql_agent/owner_scope.py |
| backend/app/sql_agent/owner_scope_reapproval.py | adapters/dynamics_crm/sql_agent/owner_scope_reapproval.py |
| backend/app/sql_agent/owner_session.py | core/sql_agent/owner_session.py |
| backend/app/sql_agent/owner_tools.py | core/sql_agent/owner_tools.py |
| backend/app/sql_agent/pending_company.py | core/sql_agent/pending_company.py |
| backend/app/sql_agent/pilot_contracts.py | core/sql_agent/pilot_contracts.py |
| backend/app/sql_agent/prompts.py | core/sql_agent/prompts.py |
| backend/app/sql_agent/readonly_policy.py | core/sql_agent/readonly_policy.py |
| backend/app/sql_agent/record_analysis.py | core/sql_agent/record_analysis.py |
| backend/app/sql_agent/record_notes.py | adapters/dynamics_crm/sql_agent/record_notes.py |
| backend/app/sql_agent/requested_limit.py | core/sql_agent/requested_limit.py |
| backend/app/sql_agent/sales_documents.py | adapters/dynamics_crm/sql_agent/sales_documents.py |
| backend/app/sql_agent/semantic_catalog.py | core/sql_agent/semantic_catalog.py |
| backend/app/sql_agent/semantic_request.py | core/sql_agent/semantic_request.py + adapters/dynamics_crm/ و tenants/lunatech/ برای قواعد نصب |
| backend/app/sql_agent/sql_budget.py | core/sql_agent/sql_budget.py |
| backend/app/sql_agent/temporal_contract.py | core/sql_agent/temporal_contract.py |
| backend/app/sql_agent/trace.py | core/sql_agent/trace.py |
| backend/app/sql_agent/unified_chat.py | core/sql_agent/unified_chat.py |
| backend/app/sql_agent/validator.py | core/sql_agent/validator.py + adapters/dynamics_crm/ و tenants/lunatech/ برای قواعد نصب |
| backend/app/text2sql/__init__.py | core/text2sql/__init__.py |
| backend/app/text2sql/active_answers.py | core/routing/ یا core/answers/ برای منطق عمومی + tenants/lunatech/rules.yaml برای قرارداد tenant |
| backend/app/text2sql/ambiguity_step.py | core/text2sql/ambiguity_step.py |
| backend/app/text2sql/analytics_contract.py | adapters/dynamics_crm/text2sql/analytics_contract.py |
| backend/app/text2sql/bound_engine.py | core/text2sql/bound_engine.py + adapters/dynamics_crm/ و tenants/lunatech/ برای قواعد نصب |
| backend/app/text2sql/catalog.py | core/text2sql/catalog.py |
| backend/app/text2sql/dashboard.py | ui/backend/text2sql/dashboard.py |
| backend/app/text2sql/dashboard_routes.py | ui/backend/text2sql/dashboard_routes.py |
| backend/app/text2sql/display_labels.py | adapters/dynamics_crm/text2sql/display_labels.py |
| backend/app/text2sql/engine.py | core/text2sql/engine.py + adapters/dynamics_crm/ و tenants/lunatech/ برای قواعد نصب |
| backend/app/text2sql/entity_display.py | adapters/dynamics_crm/text2sql/entity_display.py |
| backend/app/text2sql/entity_guard.py | core/text2sql/entity_guard.py |
| backend/app/text2sql/entity_names.py | adapters/dynamics_crm/text2sql/entity_names.py |
| backend/app/text2sql/entity_scope.py | adapters/dynamics_crm/text2sql/entity_scope.py |
| backend/app/text2sql/fixture.py | core/text2sql/fixture.py |
| backend/app/text2sql/fluent_display.py | core/text2sql/fluent_display.py |
| backend/app/text2sql/ledger.py | core/text2sql/ledger.py |
| backend/app/text2sql/list_followup.py | core/text2sql/list_followup.py |
| backend/app/text2sql/live.py | ui/backend/composition.py + connectors/sqlserver/reader.py + core/llm/policy.py |
| backend/app/text2sql/metadata.py | connectors/sqlserver/text2sql/metadata.py |
| backend/app/text2sql/model_retry.py | core/text2sql/model_retry.py |
| backend/app/text2sql/provider.py | core/text2sql/provider.py |
| backend/app/text2sql/reader.py | connectors/sqlserver/text2sql/reader.py |
| backend/app/text2sql/report_filters.py | adapters/dynamics_crm/text2sql/report_filters.py |
| backend/app/text2sql/routes.py | core/text2sql/routes.py |
| backend/app/text2sql/runtime_flags.py | core/text2sql/runtime_flags.py |
| backend/app/text2sql/schema_manager.py | core/text2sql/schema_manager.py |
| backend/app/text2sql/schema_metadata.py | adapters/dynamics_crm/text2sql/schema_metadata.py |
| backend/app/text2sql/schema_projection.py | core/text2sql/schema_projection.py + adapters/dynamics_crm/ و tenants/lunatech/ برای قواعد نصب |
| backend/app/text2sql/schema_routes.py | ui/backend/text2sql/schema_routes.py |
| backend/app/text2sql/schema_samples.py | core/text2sql/schema_samples.py |
| backend/app/text2sql/service.py | core/text2sql/service.py |
| backend/app/text2sql/source_display.py | adapters/dynamics_crm/text2sql/source_display.py |
| backend/app/text2sql/time_defaults.py | adapters/dynamics_crm/text2sql/time_defaults.py |
| backend/app/text2sql/understanding.py | core/text2sql/understanding.py |
| backend/app/text2sql/understood_engine.py | core/text2sql/understood_engine.py + adapters/dynamics_crm/ و tenants/lunatech/ برای قواعد نصب |
| backend/app/text2sql/understood_sql.py | core/text2sql/understood_sql.py + adapters/dynamics_crm/ و tenants/lunatech/ برای قواعد نصب |
| backend/app/text2sql/validation.py | core/text2sql/validation.py + adapters/dynamics_crm/ و tenants/lunatech/ برای قواعد نصب |
| backend/check_local_services.py | scripts/check_local_services.py |
| backend/diagnose.py | scripts/diagnose.py |
| backend/measure_agent.py | scripts/measure_agent.py |
| backend/offline_sql_fixture.py | scripts/offline_sql_fixture.py |
| backend/owner_18004_defaults.py | scripts/owner_18004_defaults.py |
| backend/owner_rag_pilot.py | scripts/owner_rag_pilot.py |
| backend/probe_gemini.py | scripts/probe_gemini.py |
| backend/profile_db.py | scripts/profile_db.py |
| backend/run_model_selection_checks.py | scripts/run_model_selection_checks.py |
| backend/run_owner_pilot.py | scripts/run_owner_pilot.py |
| backend/run_phase3_audit_wrapper.py | scripts/run_phase3_audit_wrapper.py |
| backend/run_production.py | scripts/run_production.py |
| backend/run_sql_pilot.py | scripts/run_sql_pilot.py |
| backend/run_text2sql_18006.py | scripts/run_text2sql_18006.py |
| backend/scripts/discover_sql_pilot_metadata.py | scripts/scripts/discover_sql_pilot_metadata.py |
| backend/scripts/refresh_sql_agent_catalog.py | scripts/scripts/refresh_sql_agent_catalog.py |
| backend/scripts/sql_fetch_recorder.py | eval/lunatech/backend/scripts/sql_fetch_recorder.py |
| backend/search_terms.py | scripts/search_terms.py |
| backend/test_acceptance_ordinal.py | tests/test_acceptance_ordinal.py |
| backend/test_active_general_answers.py | tests/test_active_general_answers.py |
| backend/test_active_schema_routing.py | tests/test_active_schema_routing.py |
| backend/test_ambiguity_provider_body.py | tests/test_ambiguity_provider_body.py |
| backend/test_ambiguity_step.py | tests/test_ambiguity_step.py |
| backend/test_b2_reproduction.py | tests/test_b2_reproduction.py |
| backend/test_batch2.py | tests/test_batch2.py |
| backend/test_batch41.py | tests/test_batch41.py |
| backend/test_cancel_contract.py | tests/test_cancel_contract.py |
| backend/test_capability_and_chat_parity.py | tests/test_capability_and_chat_parity.py |
| backend/test_chat_routing_live.py | eval/lunatech/backend/test_chat_routing_live.py |
| backend/test_cloud_free_chat_contract.py | tests/test_cloud_free_chat_contract.py |
| backend/test_colloquial.py | eval/lunatech/backend/test_colloquial.py |
| backend/test_context_followup.py | tests/test_context_followup.py |
| backend/test_conversation_continuity.py | tests/test_conversation_continuity.py |
| backend/test_coverage_guard.py | tests/test_coverage_guard.py |
| backend/test_crm_context_contract.py | tests/test_crm_context_contract.py |
| backend/test_crm_context_live.py | eval/lunatech/backend/test_crm_context_live.py |
| backend/test_crm_dispatch_contract.py | tests/test_crm_dispatch_contract.py |
| backend/test_crm_general_contract.py | tests/test_crm_general_contract.py |
| backend/test_crm_routing_live.py | eval/lunatech/backend/test_crm_routing_live.py |
| backend/test_crm_semantics_contract.py | tests/test_crm_semantics_contract.py |
| backend/test_crm_semantics_live.py | eval/lunatech/backend/test_crm_semantics_live.py |
| backend/test_crm_task_full_path.py | tests/test_crm_task_full_path.py |
| backend/test_crm_task_mapping_lifecycle.py | tests/test_crm_task_mapping_lifecycle.py |
| backend/test_cross_customer_ordinal.py | tests/test_cross_customer_ordinal.py |
| backend/test_customer_followup_admission.py | tests/test_customer_followup_admission.py |
| backend/test_dashboard_detail.py | tests/test_dashboard_detail.py |
| backend/test_delivery_decimal.py | tests/test_delivery_decimal.py |
| backend/test_delivery_guard.py | tests/test_delivery_guard.py |
| backend/test_dependent_query_and_trend.py | tests/test_dependent_query_and_trend.py |
| backend/test_diagnose_filter_coverage.py | eval/lunatech/backend/test_diagnose_filter_coverage.py |
| backend/test_diagnose_unbound.py | eval/lunatech/backend/test_diagnose_unbound.py |
| backend/test_dynamics_metadata_pipeline.py | tests/test_dynamics_metadata_pipeline.py |
| backend/test_edge_cases.py | eval/lunatech/backend/test_edge_cases.py |
| backend/test_entity_display.py | tests/test_entity_display.py |
| backend/test_entity_fast_path.py | tests/test_entity_fast_path.py |
| backend/test_entity_filter.py | tests/test_entity_filter.py |
| backend/test_entity_names.py | tests/test_entity_names.py |
| backend/test_extract.py | eval/lunatech/backend/test_extract.py |
| backend/test_fix_badge_item3.py | tests/test_fix_badge_item3.py |
| backend/test_fix_budget_isolation_item4.py | tests/test_fix_budget_isolation_item4.py |
| backend/test_fix_errors_item2.py | tests/test_fix_errors_item2.py |
| backend/test_fix_g_offline.py | tests/test_fix_g_offline.py |
| backend/test_fix_groq_item5.py | tests/test_fix_groq_item5.py |
| backend/test_fix_h_golden.py | tests/test_fix_h_golden.py |
| backend/test_fix_h_offline.py | tests/test_fix_h_offline.py |
| backend/test_fix_i_offline.py | tests/test_fix_i_offline.py |
| backend/test_fix_routing_item1.py | tests/test_fix_routing_item1.py |
| backend/test_fix_verification.py | eval/lunatech/backend/test_fix_verification.py |
| backend/test_fixes.py | eval/lunatech/backend/test_fixes.py |
| backend/test_fluent_display.py | tests/test_fluent_display.py |
| backend/test_gate_p3l1.py | eval/lunatech/backend/test_gate_p3l1.py |
| backend/test_gate_p3l1r.py | eval/lunatech/backend/test_gate_p3l1r.py |
| backend/test_gemini_provider_contract.py | tests/test_gemini_provider_contract.py |
| backend/test_global_sql.py | eval/lunatech/backend/test_global_sql.py |
| backend/test_golden.py | eval/lunatech/backend/test_golden.py |
| backend/test_golden_offline.py | eval/lunatech/backend/test_golden_offline.py |
| backend/test_golden_questions_contract.py | tests/test_golden_questions_contract.py |
| backend/test_hints.py | eval/lunatech/backend/test_hints.py |
| backend/test_incident_conversation.py | tests/test_incident_conversation.py |
| backend/test_incident_count_chat_acceptance.py | eval/lunatech/backend/test_incident_count_chat_acceptance.py |
| backend/test_incident_count_fix.py | tests/test_incident_count_fix.py |
| backend/test_incident_customer_count_contract.py | tests/test_incident_customer_count_contract.py |
| backend/test_incident_date_filter_acceptance.py | eval/lunatech/backend/test_incident_date_filter_acceptance.py |
| backend/test_incident_date_range.py | tests/test_incident_date_range.py |
| backend/test_incident_natural_catalog.py | tests/test_incident_natural_catalog.py |
| backend/test_incident_sql_tools.py | eval/lunatech/backend/test_incident_sql_tools.py |
| backend/test_incident_sql_tools_after_c3.py | tests/test_incident_sql_tools_after_c3.py |
| backend/test_incident_status_templates.py | tests/test_incident_status_templates.py |
| backend/test_incident_text_sql.py | eval/lunatech/backend/test_incident_text_sql.py |
| backend/test_list_totals.py | tests/test_list_totals.py |
| backend/test_local_auth_experience.py | tests/test_local_auth_experience.py |
| backend/test_local_pilot_read_projection.py | tests/test_local_pilot_read_projection.py |
| backend/test_local_sql_pilot.py | tests/test_local_sql_pilot.py |
| backend/test_malik.py | eval/lunatech/backend/test_malik.py |
| backend/test_model_connection_profiles.py | tests/test_model_connection_profiles.py |
| backend/test_model_selection_contract.py | tests/test_model_selection_contract.py |
| backend/test_model_selection_live.py | eval/lunatech/backend/test_model_selection_live.py |
| backend/test_multi_provider_chain.py | tests/test_multi_provider_chain.py |
| backend/test_mvp_catalog.py | tests/test_mvp_catalog.py |
| backend/test_negative_scope.py | tests/test_negative_scope.py |
| backend/test_offline_guard.py | tests/test_offline_guard.py |
| backend/test_ollama_dev_unlimited.py | tests/test_ollama_dev_unlimited.py |
| backend/test_opportunity_count_contract.py | tests/test_opportunity_count_contract.py |
| backend/test_opportunity_lead_extended_filters.py | tests/test_opportunity_lead_extended_filters.py |
| backend/test_opportunity_routing.py | eval/lunatech/backend/test_opportunity_routing.py |
| backend/test_overlay_join_scope.py | tests/test_overlay_join_scope.py |
| backend/test_owner_acceptance_budget.py | tests/test_owner_acceptance_budget.py |
| backend/test_owner_browser_replay.py | tests/test_owner_browser_replay.py |
| backend/test_owner_continuous.py | tests/test_owner_continuous.py |
| backend/test_owner_continuous_endpoint_trace.py | tests/test_owner_continuous_endpoint_trace.py |
| backend/test_owner_continuous_trace.py | tests/test_owner_continuous_trace.py |
| backend/test_owner_dashboard.py | tests/test_owner_dashboard.py |
| backend/test_owner_delivery_contract.py | tests/test_owner_delivery_contract.py |
| backend/test_owner_general_chat.py | tests/test_owner_general_chat.py |
| backend/test_owner_isolated_state.py | tests/test_owner_isolated_state.py |
| backend/test_owner_language_followups.py | tests/test_owner_language_followups.py |
| backend/test_owner_launcher_continuous.py | tests/test_owner_launcher_continuous.py |
| backend/test_owner_launcher_diagnostics.py | tests/test_owner_launcher_diagnostics.py |
| backend/test_owner_live_repairs.py | tests/test_owner_live_repairs.py |
| backend/test_owner_llm_policy.py | tests/test_owner_llm_policy.py |
| backend/test_owner_llm_response.py | tests/test_owner_llm_response.py |
| backend/test_owner_model_retry.py | tests/test_owner_model_retry.py |
| backend/test_owner_polish.py | tests/test_owner_polish.py |
| backend/test_owner_profile_resilience.py | tests/test_owner_profile_resilience.py |
| backend/test_owner_public_streaming.py | tests/test_owner_public_streaming.py |
| backend/test_owner_scope_reapproval.py | tests/test_owner_scope_reapproval.py |
| backend/test_owner_selected_provider.py | tests/test_owner_selected_provider.py |
| backend/test_owner_semantic_followups.py | tests/test_owner_semantic_followups.py |
| backend/test_owner_semantic_interpreter.py | tests/test_owner_semantic_interpreter.py |
| backend/test_owner_source_and_negative_controls.py | tests/test_owner_source_and_negative_controls.py |
| backend/test_owner_temporal_rules.py | tests/test_owner_temporal_rules.py |
| backend/test_owner_understanding.py | tests/test_owner_understanding.py |
| backend/test_panel_response_repairs.py | tests/test_panel_response_repairs.py |
| backend/test_phase3_closure.py | tests/test_phase3_closure.py |
| backend/test_phase3_completion_suite.py | eval/lunatech/backend/test_phase3_completion_suite.py |
| backend/test_phase3_corrective.py | tests/test_phase3_corrective.py |
| backend/test_phase3_errors.py | tests/test_phase3_errors.py |
| backend/test_phase3_package4_qa.py | tests/test_phase3_package4_qa.py |
| backend/test_phase3_reopened.py | tests/test_phase3_reopened.py |
| backend/test_phase3_required_scope.py | tests/test_phase3_required_scope.py |
| backend/test_phase3_resources.py | tests/test_phase3_resources.py |
| backend/test_phase3_scope_faults.py | tests/test_phase3_scope_faults.py |
| backend/test_phase3_session.py | tests/test_phase3_session.py |
| backend/test_phase3_step1_reproduce.py | eval/lunatech/backend/test_phase3_step1_reproduce.py |
| backend/test_phase3_stream.py | tests/test_phase3_stream.py |
| backend/test_phase3_turn_c.py | tests/test_phase3_turn_c.py |
| backend/test_phase3_turn_c2.py | tests/test_phase3_turn_c2.py |
| backend/test_phase3_turn_c3.py | eval/lunatech/backend/test_phase3_turn_c3.py |
| backend/test_phase3_verify.py | tests/test_phase3_verify.py |
| backend/test_phase4_package1_security.py | tests/test_phase4_package1_security.py |
| backend/test_provider_rate_diagnostics.py | tests/test_provider_rate_diagnostics.py |
| backend/test_qbank_context_dates.py | tests/test_qbank_context_dates.py |
| backend/test_qbank_extra_provider.py | tests/test_qbank_extra_provider.py |
| backend/test_qbank_identity.py | tests/test_qbank_identity.py |
| backend/test_qbank_output.py | tests/test_qbank_output.py |
| backend/test_qbank_routing.py | tests/test_qbank_routing.py |
| backend/test_qbank_safety.py | tests/test_qbank_safety.py |
| backend/test_rag_sql.py | eval/lunatech/backend/test_rag_sql.py |
| backend/test_record_analysis_clean_prompt.py | tests/test_record_analysis_clean_prompt.py |
| backend/test_related_plan_repair.py | tests/test_related_plan_repair.py |
| backend/test_relative_date_e2e.py | eval/lunatech/backend/test_relative_date_e2e.py |
| backend/test_repair_batch.py | tests/test_repair_batch.py |
| backend/test_reproduce_phase3_pkg1.py | tests/test_reproduce_phase3_pkg1.py |
| backend/test_request_lifecycle.py | eval/lunatech/backend/test_request_lifecycle.py |
| backend/test_resolve.py | eval/lunatech/backend/test_resolve.py |
| backend/test_route.py | eval/lunatech/backend/test_route.py |
| backend/test_router_fixes.py | tests/test_router_fixes.py |
| backend/test_router_fixes.py.pre-gatea-router-sensitivity-20261010-110743263.bak | مخزن خصوصی جدا در صورت نیاز تاریخی، سپس حذف از درخت محصول |
| backend/test_routing_safety.py | eval/lunatech/backend/test_routing_safety.py |
| backend/test_rule_removal_before_model.py | tests/test_rule_removal_before_model.py |
| backend/test_sales_alias_admission.py | tests/test_sales_alias_admission.py |
| backend/test_sales_context_continuity.py | tests/test_sales_context_continuity.py |
| backend/test_sales_document_read.py | tests/test_sales_document_read.py |
| backend/test_sales_sql_package_contract.py | tests/test_sales_sql_package_contract.py |
| backend/test_schema_activity_display.py | tests/test_schema_activity_display.py |
| backend/test_schema_draft_fix.py | tests/test_schema_draft_fix.py |
| backend/test_schema_panel_projection.py | tests/test_schema_panel_projection.py |
| backend/test_schema_version_history.py | tests/test_schema_version_history.py |
| backend/test_semantic_catalog_admin.py | tests/test_semantic_catalog_admin.py |
| backend/test_semantic_model_fixture.py | eval/lunatech/backend/test_semantic_model_fixture.py |
| backend/test_shared_conversational_agent.py | tests/test_shared_conversational_agent.py |
| backend/test_sort_and_direction_fix.py | tests/test_sort_and_direction_fix.py |
| backend/test_sql_agent.py | tests/test_sql_agent.py |
| backend/test_sql_agent_account_only_contract.py | tests/test_sql_agent_account_only_contract.py |
| backend/test_sql_agent_catalog_questions.py | tests/test_sql_agent_catalog_questions.py |
| backend/test_sql_agent_chat_contract.py | tests/test_sql_agent_chat_contract.py |
| backend/test_sql_agent_finding_a.py | tests/test_sql_agent_finding_a.py |
| backend/test_sql_agent_finding_b.py | tests/test_sql_agent_finding_b.py |
| backend/test_sql_agent_finding_c.py | tests/test_sql_agent_finding_c.py |
| backend/test_sql_agent_finding_d.py | tests/test_sql_agent_finding_d.py |
| backend/test_sql_agent_finding_e.py | tests/test_sql_agent_finding_e.py |
| backend/test_sql_agent_grouping_contract.py | tests/test_sql_agent_grouping_contract.py |
| backend/test_sql_agent_json_validation_retry.py | tests/test_sql_agent_json_validation_retry.py |
| backend/test_sql_agent_latest_language.py | tests/test_sql_agent_latest_language.py |
| backend/test_sql_agent_linked_leads.py | tests/test_sql_agent_linked_leads.py |
| backend/test_sql_agent_local_name_filters.py | tests/test_sql_agent_local_name_filters.py |
| backend/test_sql_agent_local_owner_session.py | tests/test_sql_agent_local_owner_session.py |
| backend/test_sql_agent_local_public_prompt.py | tests/test_sql_agent_local_public_prompt.py |
| backend/test_sql_agent_metadata.py | tests/test_sql_agent_metadata.py |
| backend/test_sql_agent_missing_record_scope.py | tests/test_sql_agent_missing_record_scope.py |
| backend/test_sql_agent_mock_path.py | tests/test_sql_agent_mock_path.py |
| backend/test_sql_agent_owner_amount.py | tests/test_sql_agent_owner_amount.py |
| backend/test_sql_agent_owner_company.py | tests/test_sql_agent_owner_company.py |
| backend/test_sql_agent_owner_final_contract.py | tests/test_sql_agent_owner_final_contract.py |
| backend/test_sql_agent_owner_model_choices.py | tests/test_sql_agent_owner_model_choices.py |
| backend/test_sql_agent_owner_open.py | tests/test_sql_agent_owner_open.py |
| backend/test_sql_agent_owner_scope.py | tests/test_sql_agent_owner_scope.py |
| backend/test_sql_agent_payload_boundary.py | tests/test_sql_agent_payload_boundary.py |
| backend/test_sql_agent_pilot_required_round.py | tests/test_sql_agent_pilot_required_round.py |
| backend/test_sql_agent_policy_history.py | tests/test_sql_agent_policy_history.py |
| backend/test_sql_agent_prepared_display.py | tests/test_sql_agent_prepared_display.py |
| backend/test_sql_agent_response_processing_contract.py | tests/test_sql_agent_response_processing_contract.py |
| backend/test_sql_agent_role_continuation.py | tests/test_sql_agent_role_continuation.py |
| backend/test_sql_agent_sources.py | tests/test_sql_agent_sources.py |
| backend/test_sql_agent_stabilization_constraints.py | tests/test_sql_agent_stabilization_constraints.py |
| backend/test_sql_agent_stabilization_dates.py | tests/test_sql_agent_stabilization_dates.py |
| backend/test_sql_agent_stabilization_intents.py | tests/test_sql_agent_stabilization_intents.py |
| backend/test_sql_agent_status_label_resolution.py | tests/test_sql_agent_status_label_resolution.py |
| backend/test_sql_agent_status_participle.py | tests/test_sql_agent_status_participle.py |
| backend/test_sql_agent_validator_contract.py | tests/test_sql_agent_validator_contract.py |
| backend/test_sql_client.py | eval/lunatech/backend/test_sql_client.py |
| backend/test_sql_executor_diagnostics.py | tests/test_sql_executor_diagnostics.py |
| backend/test_sql_fetch_recorder.py | eval/lunatech/backend/test_sql_fetch_recorder.py |
| backend/test_sql_global_answer_contract.py | tests/test_sql_global_answer_contract.py |
| backend/test_sql_limited_acceptance.py | eval/lunatech/backend/test_sql_limited_acceptance.py |
| backend/test_sql_readonly_timeout.py | tests/test_sql_readonly_timeout.py |
| backend/test_sql_safety_contract.py | tests/test_sql_safety_contract.py |
| backend/test_stage2_auth.py | tests/test_stage2_auth.py |
| backend/test_stage2_fixture_launcher.py | tests/test_stage2_fixture_launcher.py |
| backend/test_stage2_http_quota.py | tests/test_stage2_http_quota.py |
| backend/test_stage2_owner_tools.py | tests/test_stage2_owner_tools.py |
| backend/test_stage2_security.py | tests/test_stage2_security.py |
| backend/test_step0_owner_bugs.py | tests/test_step0_owner_bugs.py |
| backend/test_stream_error_mapping.py | eval/lunatech/backend/test_stream_error_mapping.py |
| backend/test_text2sql_18006.py | tests/test_text2sql_18006.py |
| backend/test_text2sql_wire.py | tests/test_text2sql_wire.py |
| backend/test_ticket_context_patch.py | tests/test_ticket_context_patch.py |
| backend/test_time_display_defaults.py | tests/test_time_display_defaults.py |
| backend/test_ui_demo_fixture.py | tests/test_ui_demo_fixture.py |
| backend/test_ui_info.py | tests/test_ui_info.py |
| backend/test_unified_list_followup.py | tests/test_unified_list_followup.py |
| backend/test_unified_model_routing.py | tests/test_unified_model_routing.py |
| backend/test_unified_owner_chat.py | tests/test_unified_owner_chat.py |
| backend/test_zero_result_and_capabilities.py | tests/test_zero_result_and_capabilities.py |
| build_frontend.bat | scripts/build_frontend.bat |
| chat_service.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| debug_exc.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| debug_exc2.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| debug_exc3.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| debug_q.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| deploy_backend.bat | scripts/deploy_backend.bat |
| diagnose_server.bat | scripts/diagnose_server.bat |
| docs/metadata_discovery.sql | adapters/dynamics_crm/docs/metadata_discovery.sql |
| docs/metadata_discovery_paged.sql | adapters/dynamics_crm/docs/metadata_discovery_paged.sql |
| evidence/session_ids.py | مخزن خصوصی جدا / evidence/session_ids.py |
| evidence/test_phase3_closure.py | مخزن خصوصی جدا / evidence/test_phase3_closure.py |
| evidence/test_phase3_corrective.py | مخزن خصوصی جدا / evidence/test_phase3_corrective.py |
| evidence/test_phase3_errors.py | مخزن خصوصی جدا / evidence/test_phase3_errors.py |
| evidence/test_phase3_reopened.py | مخزن خصوصی جدا / evidence/test_phase3_reopened.py |
| evidence/test_phase3_session.py | مخزن خصوصی جدا / evidence/test_phase3_session.py |
| evidence/test_phase3_stream.py | مخزن خصوصی جدا / evidence/test_phase3_stream.py |
| evidence/test_phase3_verify.py | مخزن خصوصی جدا / evidence/test_phase3_verify.py |
| find_is_problem.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| find_is_problem2.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| fix_general.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| fix_incident_sql.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| fix_ordinal_problem.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| fix_sig.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| fix_turn.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| frontend/index.html | ui/index.html |
| frontend/scripts/auth-contract-checks.mjs | ui/scripts/auth-contract-checks.mjs |
| frontend/scripts/demo-preview.mjs | ui/scripts/demo-preview.mjs |
| frontend/scripts/model-selection-checks.mjs | ui/scripts/model-selection-checks.mjs |
| frontend/scripts/simulated-checks.mjs | ui/scripts/simulated-checks.mjs |
| frontend/src/App.jsx | ui/src/App.jsx |
| frontend/src/components/AppSidebar.jsx | ui/src/components/AppSidebar.jsx |
| frontend/src/components/CatalogAdminPanel.jsx | ui/src/components/CatalogAdminPanel.jsx |
| frontend/src/components/ChatPage.jsx | ui/src/components/ChatPage.jsx |
| frontend/src/components/ChatPanel.jsx | ui/src/components/ChatPanel.jsx |
| frontend/src/components/DashboardPanel.jsx | ui/src/components/DashboardPanel.jsx |
| frontend/src/components/FileList.jsx | ui/src/components/FileList.jsx |
| frontend/src/components/FilesPanel.jsx | ui/src/components/FilesPanel.jsx |
| frontend/src/components/FilterPanel.jsx | ui/src/components/FilterPanel.jsx |
| frontend/src/components/FluentDisplay.jsx | ui/src/components/FluentDisplay.jsx |
| frontend/src/components/Icon.jsx | ui/src/components/Icon.jsx |
| frontend/src/components/KbPanel.jsx | ui/src/components/KbPanel.jsx |
| frontend/src/components/KnowledgeBasePanel.jsx | ui/src/components/KnowledgeBasePanel.jsx |
| frontend/src/components/LocalOwnerGate.jsx | ui/src/components/LocalOwnerGate.jsx |
| frontend/src/components/MetricCharts.jsx | ui/src/components/MetricCharts.jsx |
| frontend/src/components/ModelPanel.jsx | ui/src/components/ModelPanel.jsx |
| frontend/src/components/OwnerModelPanel.jsx | ui/src/components/OwnerModelPanel.jsx |
| frontend/src/components/PlaceholderPage.jsx | ui/src/components/PlaceholderPage.jsx |
| frontend/src/components/SchemaBuilderPanel.jsx | ui/src/components/SchemaBuilderPanel.jsx |
| frontend/src/components/SourceDetail.jsx | ui/src/components/SourceDetail.jsx |
| frontend/src/components/StatusPanel.jsx | ui/src/components/StatusPanel.jsx |
| frontend/src/components/Text2SqlPanel.jsx | ui/src/components/Text2SqlPanel.jsx |
| frontend/src/components/UploadBox.jsx | ui/src/components/UploadBox.jsx |
| frontend/src/hooks/useChat.js | ui/src/hooks/useChat.js |
| frontend/src/hooks/useFiles.js | ui/src/hooks/useFiles.js |
| frontend/src/main.jsx | ui/src/main.jsx |
| frontend/src/services/api.js | ui/src/services/api.js |
| frontend/src/styles/demo.css | ui/src/styles/demo.css |
| frontend/src/styles/global.css | ui/src/styles/global.css |
| frontend/src/styles/ownerDashboard.css | ui/src/styles/ownerDashboard.css |
| frontend/src/types/index.js | ui/src/types/index.js |
| frontend/src/utils/catalogActions.js | ui/src/utils/catalogActions.js |
| frontend/src/utils/catalogDisplay.js | ui/src/utils/catalogDisplay.js |
| frontend/src/utils/demoDisplay.js | ui/src/utils/demoDisplay.js |
| frontend/src/utils/markdown.jsx | ui/src/utils/markdown.jsx |
| frontend/src/utils/messageState.js | ui/src/utils/messageState.js |
| frontend/src/utils/modelSelection.js | ui/src/utils/modelSelection.js |
| frontend/src/utils/resultChart.js | ui/src/utils/resultChart.js |
| frontend/src/utils/resultChart.test.js | tests/ui/src/utils/resultChart.test.js |
| frontend/src/utils/safeText.js | ui/src/utils/safeText.js |
| frontend/src/utils/selection.js | ui/src/utils/selection.js |
| frontend/src/utils/text2sqlMode.js | ui/src/utils/text2sqlMode.js |
| frontend/tests/demo-display.test.cjs | tests/ui/tests/demo-display.test.cjs |
| frontend/tests/failure-categories.test.cjs | tests/ui/tests/failure-categories.test.cjs |
| frontend/tests/owner-creation-display.test.cjs | tests/ui/tests/owner-creation-display.test.cjs |
| frontend/tests/owner-pilot-ui.test.cjs | tests/ui/tests/owner-pilot-ui.test.cjs |
| frontend/tests/owner-runtime-contract.test.cjs | tests/ui/tests/owner-runtime-contract.test.cjs |
| frontend/tests/schema-panel-ui.test.cjs | tests/ui/tests/schema-panel-ui.test.cjs |
| frontend/tests/text2sql-mode.test.cjs | tests/ui/tests/text2sql-mode.test.cjs |
| frontend/vite.config.js | ui/vite.config.js |
| health_check.bat | scripts/health_check.bat |
| incident_sql.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| launcher-18006.bat | scripts/launcher-18006.bat |
| launcher.bat | scripts/launcher.bat |
| open-18006.bat | scripts/open-18006.bat |
| patch_chat3.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| patch_general.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| patch_general_early.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| patch_incident_sql.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| patch_router.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| patch_router2.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| patch_summary.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| patch_topic.py | حذف بعد از تأیید نبود مصرف‌کننده یا انتقال به مخزن خصوصی جدا |
| run_all_tests.bat | scripts/run_all_tests.bat |
| scripts/check_remote_embedding.py | scripts/check_remote_embedding.py |
| scripts/generate_schema.py | scripts/generate_schema.py |
| scripts/health_check.py | scripts/health_check.py |
| scripts/live_stream_check.py | scripts/live_stream_check.py |
| scripts/live_test_suite.py | eval/lunatech/scripts/live_test_suite.py |
| scripts/local_runtime.ps1 | scripts/local_runtime.ps1 |
| scripts/sales_demo_stats.py | scripts/sales_demo_stats.py |
| scripts/server_acceptance.py | eval/lunatech/scripts/server_acceptance.py |
| scripts/start_backend_logged.ps1 | scripts/start_backend_logged.ps1 |
| scripts/start_frontend_logged.ps1 | scripts/start_frontend_logged.ps1 |
| scripts/start_local.ps1 | scripts/start_local.ps1 |
| setup_iis.ps1 | scripts/setup_iis.ps1 |
| start_backend.bat | scripts/start_backend.bat |
| start_frontend.bat | scripts/start_frontend.bat |
| start_local.bat | scripts/start_local.bat |
| test_golden_offline.py | eval/lunatech/test_golden_offline.py |
| test_phase3_completion_suite.py | eval/lunatech/test_phase3_completion_suite.py |
| test_phase3_turn_c2.py | tests/test_phase3_turn_c2.py |
| validate_backend.bat | scripts/validate_backend.bat |
