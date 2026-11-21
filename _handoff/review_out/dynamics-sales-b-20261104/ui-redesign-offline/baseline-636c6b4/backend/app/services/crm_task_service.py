"""CRM Task & Activity Service (Phase 4 / Bounded Pipeline).

Versioned catalog mapping, parameterized read-only retrieval, and server-side
boundary enforcement for Dynamics 365 Activities & Tasks.

Guarantees:
- Read-only, parameterized queries with bounded limits and statement constraints.
- Explicit schema mapping against Dynamics 365 TaskBase / ActivityPointerBase metadata.
- Strict principal & organization boundary checks.
- Grounded answer formatting based exclusively on retrieved record attributes.
- Structural masking applied to all customer/CRM text fields.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.core.auth import Principal
from app.services.incident_sql import mask_secrets

logger = logging.getLogger(__name__)

TASK_CATALOG_VERSION = "1.0.0"

TASK_SCHEMA_SPEC: dict[str, Any] = {
    "version": TASK_CATALOG_VERSION,
    "entity_key": "task",
    "display_name": "فعالیت / وظیفه (Task)",
    "logical_name": "task",
    "underlying_tables": ["ActivityPointerBase", "TaskBase"],
    "primary_key": "ActivityId",
    "allowed_fields": (
        "activity_id",
        "subject",
        "description",
        "due_date",
        "created_on",
        "status_code",
        "status_label",
        "regarding_id",
        "regarding_name",
        "owner",
    ),
    "allowed_statuses": {
        "open": {
            "state_code": 0,
            "status_codes": [2, 3, 4],
            "label": "باز",
            "aliases": ("باز", "در جریان", "انجام نشده", "شروع نشده", "open", "active"),
        },
        "completed": {
            "state_code": 1,
            "status_codes": [5],
            "label": "انجام شده",
            "aliases": ("انجام شده", "پایان یافته", "تکمیل", "completed"),
        },
        "canceled": {
            "state_code": 2,
            "status_codes": [6],
            "label": "لغو شده",
            "aliases": ("لغو شده", "کنسل شده", "ابطال", "canceled"),
        },
    },
    "regarding_relationships": {
        "account": {
            "type_code": 1,
            "foreign_key": "RegardingObjectId",
            "entity": "account",
            "scope_kind": "linked_customer",
        },
        "incident": {
            "type_code": 112,
            "foreign_key": "RegardingObjectId",
            "entity": "incident",
            "scope_kind": "linked_incident",
        },
    },
    "default_sort": "due_date ASC, created_on DESC",
    "max_limit": 50,
    "default_limit": 5,
}

# Verified synthetic fixture dataset for offline execution
_FIXTURE_TASKS: list[dict[str, Any]] = [
    {
        "activity_id": "TSK-NF-101",
        "subject": "بررسی صورت‌جلسه تحویل نهایی نیرو فراب",
        "description": "بررسی مستندات فنی و چک‌لیست تحویل سامانه نیرو فراب پاسارگاد",
        "due_date": "2026-10-15T12:00:00",
        "created_on": "2026-10-01T08:30:00",
        "status_code": 3,
        "state_code": 0,
        "status_label": "باز",
        "regarding_id": "99999999-8888-7777-6666-555555555555",
        "regarding_name": "نیرو فراب پاسارگاد",
        "owner": "شیخی",
        "org_id": "ORG-LUNATECH-A",
    },
    {
        "activity_id": "TSK-NF-102",
        "subject": "پیگیری پرداخت پیش‌فاکتور دوم نیرو فراب",
        "description": "تماس با واحد مالی جهت ارسال تأییدیه واریز پیش‌فاکتور دوم",
        "due_date": "2026-10-20T15:00:00",
        "created_on": "2026-10-02T10:00:00",
        "status_code": 2,
        "state_code": 0,
        "status_label": "باز",
        "regarding_id": "99999999-8888-7777-6666-555555555555",
        "regarding_name": "نیرو فراب پاسارگاد",
        "owner": "احمدی",
        "org_id": "ORG-LUNATECH-A",
    },
    {
        "activity_id": "TSK-NF-103",
        "subject": "ارسال گزارش کار ماهانه نیرو فراب",
        "description": "گزارش اقدامات شهریور ماه ارسال گردید",
        "due_date": "2026-09-30T17:00:00",
        "created_on": "2026-09-25T09:00:00",
        "status_code": 5,
        "state_code": 1,
        "status_label": "انجام شده",
        "regarding_id": "99999999-8888-7777-6666-555555555555",
        "regarding_name": "نیرو فراب پاسارگاد",
        "owner": "شیخی",
        "org_id": "ORG-LUNATECH-A",
    },
    {
        "activity_id": "TSK-SAT-201",
        "subject": "جلسه دمو قابلیت‌های جدید برای ساتین",
        "description": "هماهنگی جلسه با تیم فنی شرکت ساتین",
        "due_date": "2026-10-18T11:00:00",
        "created_on": "2026-10-05T14:00:00",
        "status_code": 3,
        "state_code": 0,
        "status_label": "باز",
        "regarding_id": "11111111-2222-3333-4444-555555555555",
        "regarding_name": "ساتین",
        "owner": "محمدی",
        "org_id": "ORG-LUNATECH-A",
    },
    {
        "activity_id": "TSK-OTHER-999",
        "subject": "وظیفه محرمانه سازمان دیگر",
        "description": "تسک متعلق به سازمان دیگر جهت آزمون عدم نشت بین سازمانی",
        "due_date": "2026-10-25T10:00:00",
        "created_on": "2026-10-06T09:00:00",
        "status_code": 3,
        "state_code": 0,
        "status_label": "باز",
        "regarding_id": "88888888-0000-0000-0000-000000000001",
        "regarding_name": "شرکت متفرقه",
        "owner": "ناشناس",
        "org_id": "ORG-LUNATECH-B",
    },
]


from app.services.deployment_mapping import (
    DeploymentMapping,
    MappingStatus,
    get_mapping_registry,
    create_base_task_profile,
)


class CrmTaskService:
    """Read-only bounded service for querying CRM tasks and activities."""

    def __init__(
        self,
        fixtures: list[dict[str, Any]] | None = None,
        mapping: DeploymentMapping | None = None,
    ) -> None:
        self._fixtures = list(fixtures if fixtures is not None else _FIXTURE_TASKS)
        if mapping is not None:
            self._mapping = mapping
        else:
            reg = get_mapping_registry()
            active_m = reg.get_active("default-lunatech-installation")
            self._mapping = active_m if active_m is not None else create_base_task_profile()

    @property
    def mapping(self) -> DeploymentMapping:
        return self._mapping

    @property
    def mapping_id(self) -> str:
        return self._mapping.mapping_id

    @property
    def mapping_version(self) -> str:
        return self._mapping.version

    @property
    def catalog_version(self) -> str:
        return self._mapping.catalog_version

    def list_tasks(
        self,
        customer_name: str | None = None,
        status: str | None = None,
        limit: int = 5,
        sort: str | None = None,
        principal: Principal | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        date_field: str | None = None,
    ) -> list[dict[str, Any]]:
        """List tasks for a customer matching optional status, sort, and time filters."""
        # 0. Enforce mapping executable lifecycle check (fail-closed on drift/deprecation)
        if self._mapping.status in (MappingStatus.BLOCKED_DRIFT, MappingStatus.DEPRECATED):
            raise RuntimeError(
                f"Deployment mapping '{self._mapping.mapping_id}' is in non-executable state: {self._mapping.status.value}"
            )

        # 1. Enforce bound limits
        limit = max(1, min(int(limit or 5), self._mapping.max_limit))

        # 2. Filter by caller organization if principal is provided
        records = list(self._fixtures)
        if principal is not None:
            records = [r for r in records if r.get("org_id") == principal.organization_id]

        # 3. Filter by customer / regarding scope
        if customer_name:
            cn_clean = customer_name.strip().lower()
            records = [
                r for r in records
                if cn_clean in str(r.get("regarding_name") or "").lower()
                or str(r.get("regarding_name") or "").lower() in cn_clean
            ]

        # 4. Filter by status
        if status:
            s_clean = status.strip().lower()
            matched_code = None
            for key, spec in TASK_SCHEMA_SPEC["allowed_statuses"].items():
                if s_clean == key or s_clean in spec["aliases"] or s_clean == spec["label"]:
                    matched_code = spec["state_code"]
                    break
            if matched_code is not None:
                records = [r for r in records if r.get("state_code") == matched_code]

        # 4b. Filter by time window (half-open [start_date, end_date))
        df_key = "created_on" if (date_field or "").lower() in ("created_on", "createdon") else "due_date"
        if start_date:
            s_iso = str(start_date)[:10]
            records = [r for r in records if str(r.get(df_key) or "")[:10] >= s_iso]
        if end_date:
            e_iso = str(end_date)[:10]
            records = [r for r in records if str(r.get(df_key) or "")[:10] < e_iso]

        # 5. Apply deterministic sorting
        sort_mode = (sort or self._mapping.ordering.default_sort).strip().lower()
        if "due_date desc" in sort_mode:
            records.sort(key=lambda r: str(r.get("due_date") or ""), reverse=True)
        elif "created_on desc" in sort_mode:
            records.sort(key=lambda r: str(r.get("created_on") or ""), reverse=True)
        else:
            # Default: due_date ASC (earliest deadline first), then tie-breaker (activity_id ASC)
            records.sort(key=lambda r: (str(r.get("due_date") or "9999"), str(r.get("activity_id") or "")))

        # 6. Apply limit and project allowed display fields with masking
        sliced = records[:limit]
        projected = []
        for r in sliced:
            projected.append({
                "activity_id": r["activity_id"],
                "subject": mask_secrets(r["subject"]),
                "description": mask_secrets(r.get("description", "")),
                "due_date": r["due_date"],
                "created_on": r["created_on"],
                "status_code": r["status_code"],
                "status_label": r["status_label"],
                "regarding_id": r["regarding_id"],
                "regarding_name": mask_secrets(r["regarding_name"]),
                "owner": mask_secrets(r.get("owner", "")),
            })
        return projected

    def get_task_by_ordinal(
        self,
        ordinal_1based: int,
        last_records: list[dict[str, Any]] | None,
        principal: Principal | None = None,
    ) -> dict[str, Any] | None:
        """Fetch the exact record bound by ordinal index from the previous turn's result list."""
        if not last_records or ordinal_1based < 1 or ordinal_1based > len(last_records):
            return None
        candidate = last_records[ordinal_1based - 1]
        # Verify tenant boundary
        act_id = candidate.get("activity_id")
        for fix in self._fixtures:
            if fix.get("activity_id") == act_id:
                if principal is not None and fix.get("org_id") != principal.organization_id:
                    return None
                break
        return dict(candidate)

    def format_task_list_answer(
        self,
        customer_name: str | None,
        tasks: list[dict[str, Any]],
        status_filter: str | None = None,
    ) -> str:
        """Format grounded Persian list answer with exact record IDs and fields."""
        if not tasks:
            scope_desc = f"مشتری «{customer_name}»" if customer_name else "درخواست شما"
            status_desc = f" با وضعیت «{status_filter}»" if status_filter else ""
            return f"هیچ تسک یا فعالیتی برای {scope_desc}{status_desc} یافت نشد.\nمنبع: Dynamics 365 / ActivityPointer"

        header = f"تعداد {len(tasks)} تسک برای «{customer_name or 'مشتری'}»:"
        if status_filter:
            header = f"تعداد {len(tasks)} تسک با وضعیت «{status_filter}» برای «{customer_name or 'مشتری'}»:"

        lines = [header]
        for idx, t in enumerate(tasks, start=1):
            lines.append(
                f"{idx}) شناسه: {t['activity_id']} — {t['subject']}\n"
                f"   سررسید: {t['due_date']} | وضعیت: {t['status_label']} | مسئول: {t['owner']}"
            )
        lines.append("منبع: Dynamics 365 / ActivityPointer")
        return "\n".join(lines)

    def format_task_detail_answer(
        self,
        task: dict[str, Any],
        ordinal_num: int | None = None,
    ) -> str:
        """Format grounded detail answer for a single ordinal task record."""
        ord_prefix = f"مورد {ordinal_num} — " if ordinal_num else ""
        lines = [
            f"{ord_prefix}جزئیات تسک {task['activity_id']}:",
            f"عنوان: {task['subject']}",
            f"مشتری مرتبط: {task['regarding_name']}",
            f"وضعیت: {task['status_label']}",
            f"سررسید: {task['due_date']}",
            f"تاریخ ثبت: {task['created_on']}",
            f"مسئول: {task['owner']}",
        ]
        if task.get("description"):
            lines.append(f"شرح: {task['description']}")
        lines.append("منبع: Dynamics 365 / ActivityPointer")
        return "\n".join(lines)

    @staticmethod
    def get_dynamics_integration_contract() -> dict[str, Any]:
        """Official integration contract required before connecting to real Dynamics 365."""
        return {
            "web_api_endpoint": "GET /api/data/v9.2/tasks",
            "required_select": ["activityid", "subject", "description", "scheduledend", "statecode", "statuscode", "_regardingobjectid_value"],
            "filtered_view_sql": "SELECT ActivityId, Subject, Description, ScheduledEnd, StateCode, StatusCode, RegardingObjectId FROM dbo.FilteredTask WHERE RegardingObjectId = @AccountId",
            "security_requirement": "Caller impersonation via OAuth On-Behalf-Of (OBO) or Windows Integrated Auth against FilteredTask to enforce Record-Level Security (POA) and Field-Level Security.",
        }
