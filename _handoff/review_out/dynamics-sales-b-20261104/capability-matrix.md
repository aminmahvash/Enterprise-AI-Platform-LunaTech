# قابلیت‌های فعلی — هیچ پذیرش کامل زنده ندارند

| قابلیت | وضعیت | پیاده‌سازی / شاهد | زنده |
|---|---|---|---|
| current/list/pending, greeting, explicit entity switch, errors | محدود | LLM-first typed plans/server IDs; offline tested | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| Quote/Order/Invoice list, latest, header/items, count, TotalAmount per currency | محدود | implemented, reader source/column preflight and independent fixture PASS | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| Quote→Order→Invoice and forward Lead→Opportunity→documents | محدود | approved lookup edges, multiple documents/NULL fixture; no name-based links | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| Reverse Lead→Opportunity through OriginatingLeadId | محدود | BLOCKED effective SELECT0 on actual relationship field | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| Customer/status/explicit raw-date document filters | محدود | typed discriminator and existing schema only; raw CreatedOn timezone not asserted | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| Document owner filtering | محدود | fails closed where SystemUser/team discriminator mapping unverified | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| Opportunity customer filtering | محدود | CustomerIdType effective SELECT0; keep unsupported | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| Ticket ownership count / exact customer info | محدود | independent offline COUNT / exact identity oracle PASS | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| Ticket responder count | پشتیبانی‌نشده | no verified response event source; never equate ownership/notes/solved | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| UoM names | پشتیبانی‌نشده | UoM source not visible; return actual UoMId only where available | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| Status labels with conflicts | محدود | raw code + conflict warning until entity/attribute/language resolved | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| General-user Dynamics record/field ACL | پشتیبانی‌نشده | Base SELECT not equivalent; owner-only pilot, no public release | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| New RAG / CRM writes | پشتیبانی‌نشده | outside mission; not activated | BLOCKED / NOT_RUN (provider429); only greeting had live PASS |
| Exact customer ticket ranking with ties and account/contact types | محدود | prepared SQL + independent fixture PASS; NULL/unknown types explicitly excluded | BLOCKED |
| Maximum company invoice per currency, all ties, header only | محدود | prepared SQL + independent fixture PASS; no cross-currency comparison | BLOCKED |
| Record-bound notes/emails and opportunity line items | محدود | 18 approved sources; 52 relationships; email summary only via ActivityPointerBase, typed parent JOIN; self-edges denied | BLOCKED |
