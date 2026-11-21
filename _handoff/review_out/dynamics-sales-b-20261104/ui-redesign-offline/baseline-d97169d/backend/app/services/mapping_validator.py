"""Fail-Closed Deployment Mapping Validator and Drift Detector (Phase 4).

Validates mappings against the Product Catalog, enforces identifier safety,
verifies lifecycle transitions, and detects breaking vs inconsequential metadata drift.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from app.services.deployment_mapping import (
    PRODUCT_TASK_CATALOG,
    DeploymentMapping,
    MappingStatus,
)

logger = logging.getLogger(__name__)

_SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{1,127}$")


class MappingValidationError(Exception):
    """Raised when a deployment mapping fails structural, catalog, or security invariants."""
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__(f"Mapping validation failed with {len(errors)} error(s): " + "; ".join(errors))


class MappingValidator:
    """Strict validator ensuring mappings conform to catalog, security, and lifecycle rules."""

    def __init__(self, catalog: dict[str, Any] | None = None) -> None:
        self._catalog = catalog or PRODUCT_TASK_CATALOG

    def validate(self, mapping: DeploymentMapping) -> None:
        """Execute full validation suite; raises MappingValidationError on any failure."""
        errors: list[str] = []
        errors.extend(self.validate_structure(mapping))
        errors.extend(self.validate_catalog_conformance(mapping))
        errors.extend(self.validate_identifiers(mapping))
        errors.extend(self.validate_security_and_authorization(mapping))
        errors.extend(self.validate_time_and_ordering(mapping))

        if errors:
            logger.error("Mapping %s failed validation: %s", mapping.mapping_id, errors)
            raise MappingValidationError(errors)

    def validate_structure(self, mapping: DeploymentMapping) -> list[str]:
        errors = []
        if not mapping.mapping_id or not mapping.mapping_id.strip():
            errors.append("mapping_id cannot be empty")
        if not mapping.deployment_id or not mapping.deployment_id.strip():
            errors.append("deployment_id cannot be empty")
        if not mapping.version or not mapping.version.strip():
            errors.append("version cannot be empty")
        if not mapping.physical_source or not mapping.physical_source.strip():
            errors.append("physical_source cannot be empty")
        if not mapping.primary_key or not mapping.primary_key.strip():
            errors.append("primary_key cannot be empty")
        if not mapping.fields:
            errors.append("fields mapping dictionary cannot be empty")
        if not mapping.status_mappings:
            errors.append("status_mappings dictionary cannot be empty")
        return errors

    def validate_catalog_conformance(self, mapping: DeploymentMapping) -> list[str]:
        errors = []
        if mapping.catalog_version != self._catalog["version"]:
            errors.append(
                f"catalog_version '{mapping.catalog_version}' does not match supported catalog '{self._catalog['version']}'"
            )

        if mapping.target_entity != self._catalog["domain"]:
            errors.append(
                f"target_entity '{mapping.target_entity}' does not match catalog domain '{self._catalog['domain']}'"
            )

        allowed_adapters = self._catalog.get("allowed_adapters", [])
        if mapping.adapter not in allowed_adapters:
            errors.append(f"adapter '{mapping.adapter}' is not in allowed adapters: {allowed_adapters}")

        canonical_fields = set(self._catalog.get("canonical_fields", []))
        for logical_name in mapping.fields.keys():
            if logical_name not in canonical_fields:
                errors.append(f"Field '{logical_name}' is not in product catalog canonical fields")

        canonical_statuses = set(self._catalog.get("canonical_statuses", []))
        for status_key in canonical_statuses:
            if status_key not in mapping.status_mappings:
                errors.append(f"Missing required canonical status mapping for '{status_key}'")

        max_allowed = self._catalog.get("max_system_limit", 100)
        if mapping.max_limit > max_allowed:
            errors.append(f"max_limit ({mapping.max_limit}) exceeds system catalog cap ({max_allowed})")

        return errors

    def validate_identifiers(self, mapping: DeploymentMapping) -> list[str]:
        errors = []
        if not _SAFE_IDENTIFIER_RE.match(mapping.physical_source):
            errors.append(f"Invalid physical_source identifier '{mapping.physical_source}' (possible injection or unsafe characters)")

        if not _SAFE_IDENTIFIER_RE.match(mapping.primary_key):
            errors.append(f"Invalid primary_key identifier '{mapping.primary_key}'")

        for logical_name, binding in mapping.fields.items():
            if not _SAFE_IDENTIFIER_RE.match(binding.physical_column):
                errors.append(f"Invalid physical column identifier '{binding.physical_column}' for logical field '{logical_name}'")

        for rel_name, rel_binding in mapping.relationships.items():
            if not _SAFE_IDENTIFIER_RE.match(rel_binding.foreign_key):
                errors.append(f"Invalid foreign_key identifier '{rel_binding.foreign_key}' in relationship '{rel_name}'")

        return errors

    def validate_security_and_authorization(self, mapping: DeploymentMapping) -> list[str]:
        errors = []
        auth_policy = mapping.authorization_policy
        if auth_policy.direct_sql_base_table_permitted:
            errors.append("Security violation: direct_sql_base_table_permitted MUST be False (base tables bypass POA security)")

        # Ensure critical sensitive fields have masking enabled
        sensitive = mapping.sensitive_policy
        masked_set = set(sensitive.masked_fields)
        for req_masked in ("regarding_name", "owner"):
            if req_masked in mapping.fields and req_masked not in masked_set:
                errors.append(f"Field '{req_masked}' must be listed in sensitive_policy.masked_fields")

        return errors

    def validate_time_and_ordering(self, mapping: DeploymentMapping) -> list[str]:
        errors = []
        time_cfg = mapping.time_behavior
        if time_cfg.primary_date_field not in mapping.fields:
            errors.append(f"primary_date_field '{time_cfg.primary_date_field}' does not exist in mapped fields")

        ordering = mapping.ordering
        if not ordering.tie_breaker or not ordering.tie_breaker.strip():
            errors.append("Deterministic tie_breaker is strictly required in ordering configuration")

        return errors

    @staticmethod
    def validate_lifecycle_transition(current_status: MappingStatus, target_status: MappingStatus) -> bool:
        """Verify legal status transition according to lifecycle rules."""
        valid_transitions = {
            MappingStatus.PROPOSED: {MappingStatus.VALIDATED},
            MappingStatus.VALIDATED: {MappingStatus.APPROVED, MappingStatus.PROPOSED},
            MappingStatus.APPROVED: {MappingStatus.ACTIVE, MappingStatus.DEPRECATED},
            MappingStatus.ACTIVE: {MappingStatus.DEPRECATED, MappingStatus.BLOCKED_DRIFT},
            MappingStatus.BLOCKED_DRIFT: {MappingStatus.VALIDATED, MappingStatus.DEPRECATED},
            MappingStatus.DEPRECATED: set(),
        }
        allowed = valid_transitions.get(current_status, set())
        return target_status in allowed

    def detect_metadata_drift(
        self,
        mapping: DeploymentMapping,
        observed_schema: dict[str, str],  # column_name -> data_type
    ) -> tuple[bool, str, list[str]]:
        """Compare active mapping against observed physical schema.

        Returns:
            (is_breaking, drift_type, details)
            drift_type is one of: 'none', 'inconsequential', 'breaking'
        """
        observed_columns = {k.lower(): v.lower() for k, v in observed_schema.items()}
        missing_columns: list[str] = []
        mismatched_types: list[str] = []

        for logical_name, binding in mapping.fields.items():
            phys_col_lower = binding.physical_column.lower()
            if phys_col_lower not in observed_columns:
                missing_columns.append(f"{logical_name} -> {binding.physical_column}")
            else:
                obs_type = observed_columns[phys_col_lower]
                exp_type = binding.data_type.lower()
                # Simple loose type matching
                if exp_type not in obs_type and obs_type not in exp_type:
                    mismatched_types.append(
                        f"{binding.physical_column} expected '{exp_type}' but observed '{obs_type}'"
                    )

        if missing_columns or mismatched_types:
            details = [f"Missing: {c}" for c in missing_columns] + [f"Type mismatch: {t}" for t in mismatched_types]
            return True, "breaking", details

        # Check for extra columns in observed schema not present in mapping
        mapped_phys_cols = {b.physical_column.lower() for b in mapping.fields.values()}
        extra_columns = [col for col in observed_columns.keys() if col not in mapped_phys_cols]
        if extra_columns:
            return False, "inconsequential", [f"Additional unmapped columns observed: {extra_columns}"]

        return False, "none", []
