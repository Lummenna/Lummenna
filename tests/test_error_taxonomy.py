"""Tests for the brand error taxonomy's identity contract.

Every error carries a stable machine-readable ``code`` so callers can branch on
it without parsing message text. These tests pin the code assignment, the
catch-family hierarchy, and that each class is constructible with the arguments
its production call sites use.
"""

import re

import pytest

from lummenna.brand.errors import (
    AssemblyTimeoutError,
    BackupDependencyMissingError,
    BackupError,
    BackupIntegrityError,
    BackupNotConfiguredError,
    BackupRestoreError,
    BackupUploadError,
    BudgetExceededError,
    ConsolidationFailedError,
    ContextError,
    FeedbackLogError,
    LicenseError,
    LicenseInvalidError,
    LicenseRequiredError,
    LocusConflictError,
    LummennaError,
    ModelNotAvailableError,
    PalaceError,
    RetrievalEmptyError,
    RoomNotFoundError,
    SeatLimitError,
    SovereignViolationError,
    TenantQuotaError,
    TFCError,
    TFCStuckError,
    ValueModelUncalibratedError,
)

_CODE_RE = re.compile(r"^[A-Z]{2,4}-\d{4}$")

PREFIX_EXPECTATIONS = {
    "LME": "RoomNotFoundError",
    "LCX": "BudgetExceededError",
    "LLM": "TFCStuckError",
    "LLC": "LicenseRequiredError",
}

ALL_ERRORS = [
    LummennaError,
    PalaceError,
    RoomNotFoundError,
    LocusConflictError,
    ConsolidationFailedError,
    ContextError,
    BudgetExceededError,
    RetrievalEmptyError,
    AssemblyTimeoutError,
    TFCError,
    TFCStuckError,
    ValueModelUncalibratedError,
    SovereignViolationError,
    ModelNotAvailableError,
    FeedbackLogError,
    LicenseError,
    LicenseRequiredError,
    LicenseInvalidError,
    SeatLimitError,
    TenantQuotaError,
    BackupError,
    BackupNotConfiguredError,
    BackupDependencyMissingError,
    BackupUploadError,
    BackupRestoreError,
    BackupIntegrityError,
]

# Exact codes as declared in brand/errors.py, per class.
EXPECTED_CODES = {
    LummennaError: "LME-0000",
    PalaceError: "LME-0000",
    RoomNotFoundError: "LME-1001",
    LocusConflictError: "LME-1002",
    ConsolidationFailedError: "LME-1003",
    ContextError: "LME-0000",
    BudgetExceededError: "LCX-2001",
    RetrievalEmptyError: "LCX-2002",
    AssemblyTimeoutError: "LCX-2003",
    TFCError: "LLM-3001",
    TFCStuckError: "LLM-3002",
    SovereignViolationError: "LLM-3003",
    ValueModelUncalibratedError: "LLM-3004",
    ModelNotAvailableError: "LME-2001",
    FeedbackLogError: "LME-2002",
    LicenseError: "LLC-4000",
    LicenseRequiredError: "LLC-4001",
    LicenseInvalidError: "LLC-4002",
    SeatLimitError: "LLC-4003",
    TenantQuotaError: "LME-6001",
    BackupError: "LME-5000",
    BackupNotConfiguredError: "LME-5001",
    BackupDependencyMissingError: "LME-5002",
    BackupUploadError: "LME-5003",
    BackupRestoreError: "LME-5004",
    BackupIntegrityError: "LME-5005",
}


class TestCodeContract:
    @pytest.mark.parametrize("cls", ALL_ERRORS)
    def test_code_is_well_formed(self, cls):
        assert cls.code, f"{cls.__name__} exposes no stable code"
        assert _CODE_RE.match(cls.code), f"{cls.__name__}.code={cls.code!r} is not XXX-####"

    def test_declared_codes_are_as_documented(self):
        for cls, code in EXPECTED_CODES.items():
            assert cls.code == code, f"{cls.__name__}.code={cls.code!r}, expected {code!r}"

    def test_concrete_codes_are_unique(self):
        # Base-family classes intentionally share a placeholder code; every
        # leaf class must own its own.
        leaves = [c for c in ALL_ERRORS if c not in (LummennaError, PalaceError, ContextError)]
        codes = [c.code for c in leaves]
        assert len(codes) == len(set(codes)), "two concrete errors share a code"

    def test_family_prefix_matches_family_error(self):
        for prefix, leaf in PREFIX_EXPECTATIONS.items():
            assert globals()[leaf].code.startswith(prefix), (
                f"{leaf}.code={globals()[leaf].code!r} does not use the {prefix} family prefix"
            )


class TestFamilyHierarchy:
    @pytest.mark.parametrize(
        "subclass",
        [RoomNotFoundError, LocusConflictError, ConsolidationFailedError],
    )
    def test_palace_failures_catch_as_palace_error(self, subclass):
        assert issubclass(subclass, PalaceError)

    @pytest.mark.parametrize(
        "subclass",
        [BudgetExceededError, RetrievalEmptyError, AssemblyTimeoutError],
    )
    def test_context_failures_catch_as_context_error(self, subclass):
        assert issubclass(subclass, ContextError)

    @pytest.mark.parametrize(
        "subclass",
        [TFCStuckError, ValueModelUncalibratedError],
    )
    def test_tfc_failures_catch_as_tfc_error(self, subclass):
        assert issubclass(subclass, TFCError)

    @pytest.mark.parametrize(
        "subclass",
        [LicenseRequiredError, LicenseInvalidError, SeatLimitError],
    )
    def test_license_failures_catch_as_license_error(self, subclass):
        assert issubclass(subclass, LicenseError)

    @pytest.mark.parametrize(
        "subclass",
        [
            BackupNotConfiguredError,
            BackupDependencyMissingError,
            BackupUploadError,
            BackupRestoreError,
            BackupIntegrityError,
        ],
    )
    def test_backup_failures_catch_as_backup_error(self, subclass):
        assert issubclass(subclass, BackupError)

    def test_tenant_quota_is_not_a_license_gate(self):
        # Documented distinction: a quota is operational, not entitlement.
        assert not issubclass(TenantQuotaError, LicenseError)

    @pytest.mark.parametrize("cls", ALL_ERRORS)
    def test_everything_catches_as_lummenna_error(self, cls):
        assert issubclass(cls, Exception)
        if cls is not LummennaError:
            assert issubclass(cls, LummennaError)


class TestRaisingContracts:
    def test_room_not_found_names_the_room(self):
        assert "kitchen" in str(RoomNotFoundError("kitchen"))

    def test_budget_exceeded_is_constructible_without_args(self):
        str(BudgetExceededError())

    def test_retrieval_empty_echoes_the_query_prefix(self):
        msg = str(RetrievalEmptyError("z" * 100))
        assert "z" * 60 in msg

    def test_license_required_carries_feature_name(self):
        err = LicenseRequiredError("compliance")
        assert "compliance" in str(err)
        assert err.feature == "compliance"

    def test_seat_limit_reports_counts(self):
        err = SeatLimitError(5, 3)
        assert err.seats == 5
        assert err.current == 3
        assert "5" in str(err)

    def test_sovereign_violation_names_the_operation(self):
        assert "azure_monitor_telemetry_export" in str(
            SovereignViolationError("azure_monitor_telemetry_export")
        )

    def test_model_unavailable_retains_model_path(self):
        err = ModelNotAvailableError("/models/bge", hint="provision first")
        assert err.model_path == "/models/bge"
        assert "provision first" in str(err)

    def test_tenant_quota_reports_identifiers(self):
        err = TenantQuotaError("acme", 100, 101)
        assert (err.tenant_id, err.limit, err.current) == ("acme", 100, 101)

    def test_backup_integrity_reports_blob_and_detail(self):
        err = BackupIntegrityError("snap.db", "checksum mismatch")
        assert err.blob_name == "snap.db"
        assert "checksum mismatch" in str(err)
