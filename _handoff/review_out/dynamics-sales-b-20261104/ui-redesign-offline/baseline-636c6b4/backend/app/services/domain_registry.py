"""Allowlisted deterministic domain/capability registry (Phase 3).

Single source of domain metadata consumed by the existing router and
handlers. Registering metadata NEVER authorizes execution by itself:
handlers consult per-operation support flags, SQL text still comes from the
allowlisted tools, and the SQL Agent catalog is a separate concern that
must not automatically authorize deterministic execution or user-visible
schema disclosure.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DomainSpec:
    """Declarative capability record for one deterministic domain."""

    key: str
    aliases: tuple[str, ...]
    # Base subject nouns for generic count/latest-shape parsing.
    subjects: tuple[str, ...]
    table: str
    id_column: str
    display_id: str
    created_column: str
    secondary_key: str | None
    # Scope identity: "linked_customer" (CustomerId-grade) or
    # "free_text_company" (Lead CompanyName: never a linked identity).
    scope_kind: str
    scope_column: str | None
    status_resolver: str
    supported_operations: frozenset[str] = field(default_factory=frozenset)
    default_list_limit: int = 3
    max_list_limit: int = 50
    ordering: str = ""
    # Whole-system policy for scope-less requests: "allow" (global tools
    # exist and are authorized) or "deny" (ask for scope).
    global_policy: str = "allow"
    display_safe_fields: tuple[str, ...] = ()
    forbidden_fields: tuple[str, ...] = ()
    # General entity metadata contract (§3): approved logical entity name
    # for ObjectTypeCode resolution, canonical record/timestamp identity,
    # status/state attributes, owner role + label projection (when the
    # source exposes a verified owner relationship), and the approved
    # language preference. Metadata discovery never grants execution
    # permission; only registered capabilities may use it.
    object_type: str = ""
    status_attribute: str = "statuscode"
    state_attribute: str = ""
    owner_supported: bool = False
    owner_role: str = ""
    owner_label_column: str = ""
    language_preference: tuple[int, ...] = (1065, 1033)
    # Canonical output alias carrying the record identity in rendered rows
    # (distinct from physical source ID columns and display fields).
    # Ordinal selection and fixed-record refresh bind this key only.
    id_output_key: str = ""


REGISTRY: dict[str, DomainSpec] = {}


def _register(spec: DomainSpec) -> None:
    REGISTRY[spec.key] = spec


_register(DomainSpec(
    key="incident",
    aliases=("تیکت", "تیکتها", "کیس", "case", "incident", "اینسیدنت", "رکورد", "مورد"),
    subjects=("تیکت", "کیس", "case", "رکورد", "مورد"),
    table="incident",
    id_column="TicketNumber",
    display_id="ticket",
    created_column="CreatedOn",
    secondary_key="TicketNumber",
    scope_kind="linked_customer",
    scope_column="CustomerIdName",
    status_resolver="incident_status_labels",
    supported_operations=frozenset({
        "latest_one", "latest_list", "count", "get_by_id",
        "field_owner", "field_status", "field_date", "field_summary",
        "ordinal", "comparison",
    }),
    default_list_limit=1,
    max_list_limit=50,
    ordering="CreatedOn DESC, TicketNumber DESC",
    global_policy="allow",
    display_safe_fields=("ticket", "title", "description", "created", "owner",
                          "customer", "status", "state", "status_label"),
    forbidden_fields=("password", "secret", "connection_string", "api_key"),
    object_type="incident",
    status_attribute="statuscode",
    state_attribute="statecode",
    owner_supported=True,
    owner_role="systemuser",
    owner_label_column="OwnerIdName",
    language_preference=(1065, 1033),
    id_output_key="ticket",
))

_register(DomainSpec(
    key="opportunity",
    aliases=("فرصت", "فرصتها", "فرصت‌ها"),
    subjects=("فرصت",),
    table="opportunity",
    id_column="OpportunityId",
    display_id="name",
    created_column="CreatedOn",
    secondary_key="OpportunityId",
    scope_kind="linked_customer",
    scope_column="CustomerId",
    status_resolver="opportunity_status_labels",
    supported_operations=frozenset({
        "latest_one", "latest_list", "count", "get_by_id",
        "field_owner", "field_date", "field_status", "field_summary", "ordinal",
    }),
    default_list_limit=3,
    max_list_limit=50,
    ordering="CreatedOn DESC, OpportunityId DESC",
    global_policy="allow",
    display_safe_fields=("opportunity_id", "name", "customer_id", "status_code",
                          "status_label", "estimated_value", "created_on", "owner"),
    forbidden_fields=("password", "secret", "connection_string", "api_key"),
    object_type="opportunity",
    status_attribute="statuscode",
    state_attribute="",
    owner_supported=True,
    owner_role="systemuser",
    owner_label_column="OwnerIdName",
    language_preference=(1065, 1033),
    id_output_key="opportunity_id",
))

_register(DomainSpec(
    key="lead",
    aliases=("سرنخ", "سرنخها", "سرنخ‌ها", "لید", "لیدها", "lead"),
    subjects=("سرنخ", "لید"),
    table="lead",
    id_column="LeadId",
    display_id="full_name",
    created_column="CreatedOn",
    secondary_key="LeadId",
    scope_kind="free_text_company",
    scope_column="CompanyName",
    status_resolver="lead_status_labels",
    supported_operations=frozenset({
        "latest_one", "latest_list", "count",
        "field_date", "field_status", "field_summary", "ordinal",
    }),
    default_list_limit=3,
    max_list_limit=50,
    ordering="CreatedOn DESC, LeadId DESC",
    global_policy="allow",
    display_safe_fields=("lead_id", "full_name", "company_name", "subject",
                          "status_code", "status_label", "created_on"),
    forbidden_fields=("password", "secret", "connection_string", "api_key"),
    object_type="lead",
    status_attribute="statuscode",
    state_attribute="statecode",
    owner_supported=False,
    owner_role="",
    owner_label_column="",
    language_preference=(1065, 1033),
    id_output_key="lead_id",
))

_register(DomainSpec(
    key="task",
    aliases=("تسک", "تسکها", "تسک‌ها", "وظیفه", "وظایف", "فعالیت", "فعالیتها", "فعالیت‌ها", "task", "activity"),
    subjects=("تسک", "وظیفه", "فعالیت"),
    table="task",
    id_column="ActivityId",
    display_id="subject",
    created_column="CreatedOn",
    secondary_key="ActivityId",
    scope_kind="linked_customer",
    scope_column="RegardingObjectId",
    status_resolver="task_status_labels",
    supported_operations=frozenset({
        "latest_one", "latest_list", "count", "list", "ordinal", "details",
    }),
    default_list_limit=3,
    max_list_limit=50,
    ordering="CreatedOn DESC, ActivityId DESC",
    global_policy="allow",
    display_safe_fields=("activity_id", "subject", "description", "due_date",
                          "status_code", "status_label", "created_on", "owner"),
    forbidden_fields=("password", "secret", "connection_string", "api_key"),
    object_type="task",
    status_attribute="statuscode",
    state_attribute="statecode",
    owner_supported=True,
    owner_role="systemuser",
    owner_label_column="OwnerIdName",
    language_preference=(1065, 1033),
    id_output_key="activity_id",
))


def get_domain(key_or_alias: str | None) -> DomainSpec | None:
    """Resolve a domain key or subject alias to its spec, else None."""
    if not key_or_alias:
        return None
    want = str(key_or_alias).strip().lower()
    if want in REGISTRY:
        return REGISTRY[want]
    for spec in REGISTRY.values():
        if want in {a.lower() for a in spec.aliases}:
            return spec
    return None


def validate_registry(registry: dict[str, DomainSpec] | None = None) -> list[str]:
    """Fail-closed registry validation; returns error strings ([] == valid).

    Checks: conflicting aliases across domains; missing keys required for
    supported operations (table/id/created/scope/status); unknown scope
    kinds; ordinal support without a stable secondary key; missing ordering
    or global policy; invalid bounds.
    """
    reg = registry if registry is not None else REGISTRY
    errors: list[str] = []
    seen_aliases: dict[str, str] = {}
    for key, spec in reg.items():
        if spec.key != key:
            errors.append(f"{key}: key mismatch ({spec.key})")
        for alias in spec.aliases:
            lowered = str(alias).lower()
            if lowered in seen_aliases and seen_aliases[lowered] != key:
                errors.append(
                    f"{key}: alias {alias!r} conflicts with {seen_aliases[lowered]!r}")
            else:
                seen_aliases.setdefault(lowered, key)
        for attr in ("table", "id_column", "created_column", "status_resolver"):
            if not getattr(spec, attr, None):
                errors.append(f"{key}: missing {attr}")
        if spec.scope_kind not in ("linked_customer", "free_text_company", "none"):
            errors.append(f"{key}: unknown scope_kind {spec.scope_kind!r}")
        if spec.scope_kind != "none" and not spec.scope_column:
            errors.append(f"{key}: missing scope_column")
        for subject in spec.subjects:
            if str(subject).lower() not in {str(a).lower() for a in spec.aliases}:
                errors.append(f"{key}: subject {subject!r} not in aliases")
        if "ordinal" in spec.supported_operations and not spec.secondary_key:
            errors.append(f"{key}: ordinal support without stable secondary key")
        if not spec.ordering:
            errors.append(f"{key}: missing ordering")
        if spec.global_policy not in ("allow", "deny"):
            errors.append(f"{key}: missing global policy")
        if not 1 <= spec.default_list_limit <= spec.max_list_limit:
            errors.append(f"{key}: invalid bounds")
        if not spec.object_type:
            errors.append(f"{key}: missing approved entity binding (object_type)")
        if "field_status" in spec.supported_operations and not spec.status_attribute:
            errors.append(f"{key}: status support without approved status attribute")
        if spec.owner_supported and not spec.owner_label_column:
            errors.append(f"{key}: owner support without approved owner label projection")
        if "field_owner" in spec.supported_operations and not spec.owner_supported:
            errors.append(f"{key}: field_owner operation without supported owner role")
        if not spec.language_preference or spec.language_preference[0] is None:
            errors.append(f"{key}: missing language preference")
        if "ordinal" in spec.supported_operations and not spec.id_output_key:
            errors.append(f"{key}: ordinal support without canonical output ID key")
    return errors


def plan_list_operation(
    domain_key: str, requested: int | None, *, plural_implicit: bool = False,
) -> tuple[str, int] | None:
    """Shared generic list planning: (operation, applied_limit) or None.

    No sentence branches: explicit counts bind, bare singulars select one,
    bare plurals take the domain's documented default. Used by future-domain
    support and shared contract tests.
    """
    spec = get_domain(domain_key)
    if spec is None:
        return None
    if "latest_list" not in spec.supported_operations and "latest_one" not in spec.supported_operations:
        return None
    if requested is not None:
        if not isinstance(requested, int) or isinstance(requested, bool):
            return None
        if not 1 <= requested <= spec.max_list_limit:
            return None
        if "latest_list" not in spec.supported_operations and requested != 1:
            return None
        return ("latest_list" if requested != 1 else "latest_one",
                max(1, min(requested, spec.max_list_limit)))
    if plural_implicit:
        if "latest_list" not in spec.supported_operations:
            return None
        return ("latest_list", spec.default_list_limit)
    if "latest_one" not in spec.supported_operations:
        return None
    return ("latest_one", 1)
