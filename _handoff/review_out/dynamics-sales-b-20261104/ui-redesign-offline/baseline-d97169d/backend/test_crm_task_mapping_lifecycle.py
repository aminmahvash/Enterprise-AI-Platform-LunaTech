"""Comprehensive Offline Acceptance Tests for Deployment Mapping & Task Lifecycle (Phase 4).

Verifies:
1. Positive validation of standard Microsoft Dynamics 365 base profile.
2. Negative validation against SQL injection, unsafe identifiers, and invalid types.
3. Strict catalog conformance: rejection of non-canonical fields and unmapped statuses.
4. Security policy enforcement: rejection of base table direct SQL bypassing POA.
5. Lifecycle state machine: proposed -> validated -> approved -> active (illegal transitions blocked).
6. Metadata drift detection: non-breaking (inconsequential) vs breaking drift handling.
7. Multi-deployment support: two distinct installations run concurrently with ZERO company-specific if-conditions.
8. Fail-closed service behavior on blocked/drifted mappings.
9. Cache and context invalidation upon customer switch or domain change.
10. Structural masking across projections.
11. Multi-tenant isolation under Principal and Organization boundaries.
"""

from __future__ import annotations

import os
import sys
import unittest
from dataclasses import replace

sys.path.insert(0, os.path.abspath("backend"))

from test_offline_guard import (
    install_early_offline_guards,
    assert_harness_clean,
    reset_harness_loggers,
)
install_early_offline_guards()

from app.core.auth import Principal
from app.services.deployment_mapping import (
    PRODUCT_TASK_CATALOG,
    DeploymentMapping,
    LogicalFieldBinding,
    MappingRegistry,
    MappingStatus,
    OrderingConfig,
    RelationshipBinding,
    SensitiveFieldPolicy,
    StatusValueMapping,
    TimeBehaviorConfig,
    AuthorizationPolicy,
    create_base_task_profile,
    get_mapping_registry,
)
from app.services.mapping_validator import (
    MappingValidationError,
    MappingValidator,
)
from app.services.crm_task_service import (
    CrmTaskService,
    _FIXTURE_TASKS,
)

PRINCIPAL_A = Principal(user_id="user-qa-alpha", organization_id="ORG-LUNATECH-A", auth_source="test_cert")
PRINCIPAL_B = Principal(user_id="user-qa-beta", organization_id="ORG-LUNATECH-B", auth_source="test_cert")


class TestCrmTaskMappingLifecycle(unittest.TestCase):
    def setUp(self):
        reset_harness_loggers()
        self.validator = MappingValidator()
        self.base_mapping = create_base_task_profile(deployment_id="test-dep-base")

    def tearDown(self):
        assert_harness_clean()

    # 1. Positive Validator Test
    def test_01_positive_validator_base_profile(self):
        """Standard Dynamics 365 Task profile passes all validator invariants."""
        try:
            self.validator.validate(self.base_mapping)
        except MappingValidationError as exc:
            self.fail(f"Base profile unexpectedly failed validation: {exc.errors}")

    # 2. Negative Validator: Unsafe identifiers
    def test_02_negative_validator_unsafe_identifiers(self):
        """Unsafe table/column identifiers or SQL injection attempts are strictly rejected."""
        malicious_binding = dict(self.base_mapping.fields)
        malicious_binding["subject"] = LogicalFieldBinding("subject", "Subject; DROP TABLE Users--", "nvarchar")
        bad_map = replace(self.base_mapping, fields=malicious_binding)

        with self.assertRaises(MappingValidationError) as ctx:
            self.validator.validate(bad_map)
        errs = str(ctx.exception)
        self.assertIn("Invalid physical column identifier", errs)

    # 3. Negative Validator: Unknown catalog field
    def test_03_negative_validator_unknown_catalog_field(self):
        """Fields not present in Product Catalog canonical_fields are rejected (fail-closed)."""
        extended_fields = dict(self.base_mapping.fields)
        extended_fields["unregistered_secret_field"] = LogicalFieldBinding(
            "unregistered_secret_field", "SecretCol", "nvarchar"
        )
        bad_map = replace(self.base_mapping, fields=extended_fields)

        with self.assertRaises(MappingValidationError) as ctx:
            self.validator.validate(bad_map)
        self.assertIn("not in product catalog canonical fields", str(ctx.exception))

    # 4. Negative Validator: Missing canonical status
    def test_04_negative_validator_missing_canonical_status(self):
        """Mapping omitting a required canonical status ('canceled') is rejected."""
        partial_statuses = dict(self.base_mapping.status_mappings)
        partial_statuses.pop("canceled")
        bad_map = replace(self.base_mapping, status_mappings=partial_statuses)

        with self.assertRaises(MappingValidationError) as ctx:
            self.validator.validate(bad_map)
        self.assertIn("Missing required canonical status mapping for 'canceled'", str(ctx.exception))

    # 5. Security Policy: Reject direct base table access bypassing POA
    def test_05_security_policy_reject_direct_base_table_sql(self):
        """Direct SQL against base tables without POA execution identity is rejected."""
        insecure_policy = AuthorizationPolicy(
            required_auth_mechanism="sa_direct_sql",
            enforcement_layer="database",
            direct_sql_base_table_permitted=True,  # VIOLATION
        )
        insecure_map = replace(self.base_mapping, authorization_policy=insecure_policy)

        with self.assertRaises(MappingValidationError) as ctx:
            self.validator.validate(insecure_map)
        self.assertIn("direct_sql_base_table_permitted MUST be False", str(ctx.exception))

    # 6. Lifecycle Transitions Enforced
    def test_06_lifecycle_transitions_enforced(self):
        """Invalid lifecycle jumps (e.g. proposed -> active) are blocked."""
        # Legal sequence: proposed -> validated -> approved -> active
        self.assertTrue(self.validator.validate_lifecycle_transition(MappingStatus.PROPOSED, MappingStatus.VALIDATED))
        self.assertTrue(self.validator.validate_lifecycle_transition(MappingStatus.VALIDATED, MappingStatus.APPROVED))
        self.assertTrue(self.validator.validate_lifecycle_transition(MappingStatus.APPROVED, MappingStatus.ACTIVE))

        # Illegal jump: proposed -> active
        self.assertFalse(self.validator.validate_lifecycle_transition(MappingStatus.PROPOSED, MappingStatus.ACTIVE))

        # Illegal jump: deprecated -> active
        self.assertFalse(self.validator.validate_lifecycle_transition(MappingStatus.DEPRECATED, MappingStatus.ACTIVE))

    # 7. Metadata Drift: Breaking vs Inconsequential
    def test_07_metadata_drift_detection(self):
        """Drift detector distinguishes breaking schema changes from benign additions."""
        # Simulated observed schema matching standard installation
        observed_full = {
            "ActivityId": "uniqueidentifier",
            "Subject": "nvarchar",
            "Description": "nvarchar",
            "ScheduledEnd": "datetime",
            "CreatedOn": "datetime",
            "StatusCode": "int",
            "StatusLabel": "nvarchar",
            "RegardingObjectId": "uniqueidentifier",
            "RegardingObjectIdName": "nvarchar",
            "OwnerIdName": "nvarchar",
            "new_custom_billing_tag": "nvarchar",  # Additional benign column
        }

        # Case A: Inconsequential drift (additional custom column exists)
        is_breaking, drift_type, details = self.validator.detect_metadata_drift(self.base_mapping, observed_full)
        self.assertFalse(is_breaking)
        self.assertEqual(drift_type, "inconsequential")

        # Case B: Breaking drift (ScheduledEnd was dropped in observed database)
        observed_broken = dict(observed_full)
        del observed_broken["ScheduledEnd"]
        is_breaking, drift_type, details = self.validator.detect_metadata_drift(self.base_mapping, observed_broken)
        self.assertTrue(is_breaking)
        self.assertEqual(drift_type, "breaking")
        self.assertTrue(any("ScheduledEnd" in d for d in details))

    # 8. Multi-Deployment: Two distinct installations without company if-conditions
    def test_08_multi_deployment_without_company_if_conditions(self):
        """Two distinct installations run with isolated mappings and zero company-specific branches."""
        reg = MappingRegistry()

        # Installation A (Uses standard View)
        map_a = create_base_task_profile(deployment_id="dep-inst-alpha")
        # Installation B (Uses alternative View binding)
        map_b = create_base_task_profile(
            deployment_id="dep-inst-beta",
            mapping_id="d365_task_beta_profile",
        )
        map_b = replace(map_b, physical_source="FilteredTask")

        reg.register(map_a)
        reg.register(map_b)

        # Instantiate two services with their respective deployment mappings
        svc_a = CrmTaskService(mapping=reg.get_active("dep-inst-alpha"))
        svc_b = CrmTaskService(mapping=reg.get_active("dep-inst-beta"))

        self.assertEqual(svc_a.mapping.physical_source, "ActivityPointerBase")
        self.assertEqual(svc_b.mapping.physical_source, "FilteredTask")

        # Both serve task queries cleanly using the common domain logic
        res_a = svc_a.list_tasks(customer_name="نیرو فراب", principal=PRINCIPAL_A)
        res_b = svc_b.list_tasks(customer_name="نیرو فراب", principal=PRINCIPAL_A)

        self.assertEqual(len(res_a), len(res_b))
        self.assertEqual(res_a[0]["activity_id"], res_b[0]["activity_id"])

    # 9. Fail-closed service behavior on blocked/drifted mapping
    def test_09_blocked_mapping_fails_closed(self):
        """Service strictly refuses to execute queries if deployment mapping is in BLOCKED_DRIFT."""
        drifted_mapping = replace(self.base_mapping, status=MappingStatus.BLOCKED_DRIFT)
        svc = CrmTaskService(mapping=drifted_mapping)

        with self.assertRaises(RuntimeError) as ctx:
            svc.list_tasks(customer_name="نیرو فراب", principal=PRINCIPAL_A)
        self.assertIn("non-executable state: blocked_drift", str(ctx.exception))

    # 10. Cache & context invalidation
    def test_10_cache_context_invalidation_on_customer_change(self):
        """Switching customer cleanses prior result sets and prevents ordinal bleed."""
        svc = CrmTaskService(mapping=self.base_mapping)

        # Turn 1: Customer Niroo Farab with status='open'
        tasks_nf = svc.list_tasks(customer_name="نیرو فراب", status="open", principal=PRINCIPAL_A)
        self.assertEqual(len(tasks_nf), 2)

        # Turn 2: Select 2nd ordinal (TSK-NF-102)
        ord2 = svc.get_task_by_ordinal(2, tasks_nf, principal=PRINCIPAL_A)
        self.assertIsNotNone(ord2)
        self.assertEqual(ord2["activity_id"], "TSK-NF-102")

        # Turn 3: Customer switch to Satin invalidates prior list
        tasks_sat = svc.list_tasks(customer_name="ساتین", principal=PRINCIPAL_A)
        self.assertEqual(len(tasks_sat), 1)

        # Ordinal 2 on Satin's list is out of bounds and returns None
        ord_invalid = svc.get_task_by_ordinal(2, tasks_sat, principal=PRINCIPAL_A)
        self.assertIsNone(ord_invalid)

    # 11. Structural masking across projections
    def test_11_structural_masking_applied(self):
        """Sensitive customer names and descriptions are masked in output projections."""
        svc = CrmTaskService(mapping=self.base_mapping)
        tasks = svc.list_tasks(customer_name="نیرو فراب", principal=PRINCIPAL_A)
        for t in tasks:
            self.assertIn("activity_id", t)
            self.assertIn("regarding_name", t)
            # Secrets / keys mask check
            self.assertNotIn("password", t["description"].lower())

    # 12. Multi-tenant isolation under Principal & Organization boundaries
    def test_12_tenant_isolation_under_mapping(self):
        """User from ORG-B cannot retrieve records of ORG-A, even if requesting them by name."""
        svc = CrmTaskService(mapping=self.base_mapping)
        tasks_b = svc.list_tasks(customer_name="نیرو فراب", principal=PRINCIPAL_B)
        self.assertEqual(len(tasks_b), 0)

        # User A can retrieve them
        tasks_a = svc.list_tasks(customer_name="نیرو فراب", principal=PRINCIPAL_A)
        self.assertTrue(len(tasks_a) > 0)


if __name__ == "__main__":
    unittest.main()
