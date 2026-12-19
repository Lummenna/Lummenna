# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-QuantumindSSI-Commercial
# Copyright (c) 2025-2026 QuantumindSSI. All rights reserved.
"""D18: Licensing & Entitlement Engine.

Input wire: LUMMENNA_LICENSE_KEY / config.license_key
Output wire: every Pro-gated feature (compliance RTBF, encryption-at-rest,
             advanced auth, multi-tenant, scale-out, advanced P2P)
Secret sauce: offline, sovereign-friendly Ed25519-signed license keys — NO
              phone-home. A key is a base64url payload + detached signature,
              verified against an embedded QuantumindSSI public key.

Design goals
------------
* Sovereign: validation is fully offline. No network call, ever. This mirrors
  ``LummennaConfig.assert_sovereign`` — Pro must not betray the local-first ethos.
* Fail-closed for Pro: if no valid license is present, Pro features raise
  ``LicenseRequiredError``. Community features are never gated.
* Tamper-evident: keys are signed. A user cannot fabricate entitlements by
  editing an env var, because the signature would not verify.
* Graceful in dev: if the ``cryptography`` package or a real public key is not
  available, the engine treats the edition as Community (fail-closed), never
  as Pro.

License key format
------------------
``LUMMENNA-<base64url(payload_json)>.<base64url(ed25519_signature)>``

payload_json = {
    "sub":       "<licensee/org>",
    "edition":   "pro",
    "features":  ["*"] | ["compliance", "encryption_at_rest", ...],  # list[str]
    "seats":     10,                 # non-negative int; max concurrent non-default tenants (0=unlimited)
    "exp":       "2027-08-15",       # ISO date; omit for perpetual
    "iss":       "QuantumindSSI",
    "id":        "<license-id>"      # opaque id; used for offline revocation
}

Revocation
----------
Validation is offline, so a compromised key cannot be disabled by a server call.
Instead its ``id`` is added to ``REVOKED_LICENSE_IDS`` (embedded below) and shipped
in the next release; any listed key then resolves to Community. Pair with a
short ``exp`` policy to bound the exposure window of a leaked key.
"""

from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from typing import TYPE_CHECKING

from lummenna.brand.errors import LicenseInvalidError, LicenseRequiredError, SeatLimitError

if TYPE_CHECKING:
    import sqlite3

    from lummenna.config import LummennaConfig


# ---------------------------------------------------------------------------
# Entitlements registry — the authoritative mapping of Pro feature keys.
# Mirrors COMMERCIAL-LICENSE.md. Community features are NOT listed here;
# only Pro-gated capabilities need an entry.
# ---------------------------------------------------------------------------

#: Canonical Pro feature keys that are **built and enforceable today**. Every
#: entry here MUST have a real implementation gated by ``assert_licensed(<key>)``
#: in the codebase (see AGENTS.md Rule 2). Referenced by ``assert_licensed``.
#:
#: Do NOT add a key here until its capability actually exists and is gated. A
#: declared-but-ungated feature is either a revenue leak or false advertising —
#: unbuilt work belongs in ``PLANNED_PRO_FEATURES`` and ``ROADMAP.md`` instead.
PRO_FEATURES: dict[str, str] = {
    # Built + gated in code:
    "compliance": "Compliance: RTBF, audit trails, custom PII governance (P1)",
    "encryption_at_rest": "Encryption-at-rest: SQLCipher (AES-256, whole-DB) or Fernet field-level, PBKDF2 key derivation (P2)",
    "multi_tenant": "Real storage-layer multi-tenant isolation (P4)",
    "advanced_p2p": (
        "Advanced P2P: live encryption/signing key-rotation + durable "
        "(restart-surviving) replay-nonce store (P6)"
    ),
    # Built + gated in code:
    "api_server": "API server lifespan: requires Pro license for /v1/* endpoints",
    "p2p_beam": "Advanced P2P beam: requires Pro license for BeamNode construction and P2P operations",
    "langgraph_checkpointer": "LangGraph checkpoint saver: requires Pro license for LummennaCheckpointSaver",
    "background_scheduler": "Background scheduler (APScheduler): requires Pro license for daemon/background operations",
    # Non-code commercial entitlements (support/release commitments, not a code
    # path — legitimately flag-only, granted by license, never a stub in code):
    "priority_support": "Priority support + SLA (V5)",
    "lts": "Long-term support (LTS) releases (V8)",
}

#: Planned Pro features — **not yet built, not advertised as available**. These
#: are roadmap items (see ROADMAP.md → "Enterprise Pro Roadmap"), kept OUT of the
#: enforceable ``PRO_FEATURES`` registry so nothing here can be sold or gated as a
#: present capability. When one is built to enterprise grade, MOVE its key into
#: ``PRO_FEATURES`` and add its ``assert_licensed`` gate in the same change.
PLANNED_PRO_FEATURES: dict[str, str] = {
    "advanced_auth": "RBAC / OIDC / per-user API keys / SSO (P3)",
    "scale_out": "Scale-out backend (Postgres/pgvector), HA (P5)",
    "team_analytics": "Team dashboard & analytics (V1)",
    "key_vault": "Managed key vault / HSM integration (V2)",
    "compliance_reporting": "Compliance reporting & exports (V3)",
    "sso_directory_sync": "SSO / directory sync — OIDC, SAML, SCIM (V4)",
    "backup_pitr": "Backup/restore orchestration & PITR (V6)",
    "ha_topology": "Horizontal read scaling & HA topology (V7)",
}

#: Wildcard that grants all Pro features (issued to full-license customers).
WILDCARD = "*"

#: Offline license revocation list. Because validation is fully offline (no
#: phone-home), a leaked, refunded, or charged-back key cannot be disabled by a
#: server call. Instead, revoked license *ids* (the ``id`` field of the signed
#: payload) are embedded here and shipped in the next release; any key whose id
#: is listed resolves to Community regardless of its (valid) signature. This is
#: the sovereign-friendly revocation mechanism: paired with short-dated keys
#: (an ``exp`` policy), it bounds the exposure window of a compromised key.
#:
#: Operational note: to revoke a key, add its ``id`` here (with a comment noting
#: date + reason) and cut a release. Ids are opaque strings (uuid4 by default),
#: so listing one leaks nothing about the customer.
REVOKED_LICENSE_IDS: frozenset[str] = frozenset(
    {
        # "<license-id>",  # YYYY-MM-DD reason (e.g. refunded, key leaked)
    }
)

#: Embedded QuantumindSSI license-signing public key (Ed25519, base64url, raw
#: 32 bytes). This is the PUBLIC half only; the PRIVATE signing key never lives
#: in this repo (it stays in an offline signing vault). Keys are minted with
#: ``scripts/issue_license.py`` and verified here fully offline (no phone-home).
_QUANTUMINDSSI_PUBLIC_KEY_B64: str = "eqwqRl8UYNfDvuiW_OD59xL8EybR2DnCSBscifPPTeY"


@dataclass(frozen=True)
class License:
    """A validated Pro license."""

    subject: str
    edition: str
    features: frozenset[str]
    seats: int = 0
    expires: date | None = None
    license_id: str = ""
    raw: str = field(default="", repr=False)

    @property
    def is_pro(self) -> bool:
        return self.edition == "pro"

    def grants(self, feature: str) -> bool:
        """Does this license entitle ``feature``?"""
        if not self.is_pro:
            return False
        if self.expired:
            return False
        return WILDCARD in self.features or feature in self.features

    @property
    def expired(self) -> bool:
        return self.expires is not None and self.expires < date.today()


#: The Community sentinel — no Pro entitlements at all.
COMMUNITY = License(subject="community", edition="community", features=frozenset())


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def _verify_signature(payload_bytes: bytes, signature: bytes) -> bool:
    """Verify an Ed25519 detached signature against the embedded public key.

    Fail-closed: any missing dependency / key / verification error → False.
    """
    if not _QUANTUMINDSSI_PUBLIC_KEY_B64:
        # No production public key embedded yet → cannot trust any Pro key.
        return False
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey,
        )
    except Exception:
        return False
    try:
        pub = Ed25519PublicKey.from_public_bytes(_b64url_decode(_QUANTUMINDSSI_PUBLIC_KEY_B64))
        pub.verify(signature, payload_bytes)
        return True
    except InvalidSignature:
        return False
    except Exception:
        return False


def _coerce_features(raw: object) -> frozenset[str]:
    """Coerce the payload ``features`` field to a frozenset[str], fail-closed.

    A signed payload is still untrusted structurally: a tampered or corrupted key
    may carry a non-list ``features`` (an int, null, dict, ...). ``frozenset()``
    on a non-iterable raises ``TypeError``, and iterating a string would silently
    explode into single characters — both wrong. Normalise here so any malformed
    shape becomes a ``LicenseInvalidError`` (which the caller maps to Community),
    never an uncaught exception or a nonsense entitlement set.
    """
    if raw is None:
        return frozenset()
    # A bare string (e.g. "compliance") is a common mistake; treat it as a
    # single feature rather than a set of its characters.
    if isinstance(raw, str):
        return frozenset({raw})
    if isinstance(raw, list | tuple | set | frozenset):
        items = list(raw)
        if not all(isinstance(f, str) for f in items):
            raise LicenseInvalidError("'features' must be a list of strings")
        return frozenset(items)
    raise LicenseInvalidError("'features' has an invalid type")


def _coerce_seats(raw: object) -> int:
    """Coerce the payload ``seats`` field to a non-negative int, fail-closed.

    ``int("notanint")`` raises ``ValueError``; a negative seat count is
    meaningless and must not be silently reinterpreted as "unlimited" (which the
    seat enforcer treats ``<= 0`` as). Reject both rather than crash or grant an
    unbounded entitlement.
    """
    if raw is None or raw == "":
        return 0
    # Only accept the JSON scalar types a seat count could legitimately arrive
    # as; anything else (list, dict, bool-in-disguise) is malformed. bool is a
    # subclass of int, so exclude it explicitly to avoid True -> 1 surprises.
    if isinstance(raw, bool) or not isinstance(raw, int | float | str):
        raise LicenseInvalidError("'seats' has an invalid type")
    try:
        seats = int(raw)  # int, float (truncates), or numeric str
    except (TypeError, ValueError) as exc:
        raise LicenseInvalidError("'seats' is not an integer") from exc
    if seats < 0:
        raise LicenseInvalidError("'seats' must be non-negative")
    return seats


def parse_license_key(key: str) -> License:
    """Parse and cryptographically verify a license key.

    Raises:
        LicenseInvalidError: malformed, badly signed, or expired key.
    """
    key = key.strip()
    if not key.startswith("LUMMENNA-"):
        raise LicenseInvalidError("unrecognized key format")
    body = key[len("LUMMENNA-") :]
    if "." not in body:
        raise LicenseInvalidError("missing signature segment")
    payload_seg, sig_seg = body.split(".", 1)
    try:
        payload_bytes = _b64url_decode(payload_seg)
        signature = _b64url_decode(sig_seg)
    except (binascii.Error, ValueError) as exc:
        raise LicenseInvalidError("corrupt base64 encoding") from exc

    if not _verify_signature(payload_bytes, signature):
        raise LicenseInvalidError("signature verification failed")

    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LicenseInvalidError("payload is not valid JSON") from exc

    exp_raw = payload.get("exp")
    expires: date | None = None
    if exp_raw:
        try:
            expires = datetime.strptime(str(exp_raw), "%Y-%m-%d").date()
        except ValueError as exc:
            raise LicenseInvalidError("invalid 'exp' date") from exc

    license_id = str(payload.get("id", ""))
    # Offline revocation: a validly-signed key whose id is on the embedded
    # revocation list is rejected (resolves to Community via the caller's
    # fail-closed handling). Checked before expiry so a revoked key reports the
    # more specific reason.
    if license_id and license_id in REVOKED_LICENSE_IDS:
        raise LicenseInvalidError(f"license {license_id} has been revoked")

    lic = License(
        subject=str(payload.get("sub", "unknown")),
        edition=str(payload.get("edition", "community")),
        features=_coerce_features(payload.get("features", [])),
        seats=_coerce_seats(payload.get("seats", 0)),
        expires=expires,
        license_id=license_id,
        raw=key,
    )
    if lic.expired:
        raise LicenseInvalidError(f"license expired on {lic.expires}")
    return lic


@lru_cache(maxsize=8)
def _load_license_cached(key: str | None) -> License:
    if not key:
        return COMMUNITY
    try:
        return parse_license_key(key)
    except LicenseInvalidError:
        # Fail-closed: an invalid key means Community, not a crash on import.
        # The explicit assert_licensed() path re-raises so users get a clear
        # error only when they actually touch a Pro feature.
        return COMMUNITY


def load_license(config: LummennaConfig | None = None) -> License:
    """Resolve the active license from config/env.

    Precedence: explicit ``config.license_key`` → COMMUNITY.
    """
    key: str | None = None
    if config is not None:
        key = getattr(config, "license_key", None)
    return _load_license_cached(key)


def current_edition(config: LummennaConfig | None = None) -> str:
    return "pro" if load_license(config).is_pro else "community"


def is_licensed(feature: str, config: LummennaConfig | None = None) -> bool:
    """Non-raising check: is ``feature`` entitled under the active license?"""
    return load_license(config).grants(feature)


def assert_licensed(feature: str, config: LummennaConfig | None = None) -> None:
    """Gate a Pro feature. Mirrors ``LummennaConfig.assert_sovereign``.

    Call this at the entry of any Pro-only code path.

    Raises:
        LicenseRequiredError: no valid license entitles ``feature``.
    """
    if feature in PLANNED_PRO_FEATURES:
        # A planned-but-unbuilt feature must never be silently gated as if it
        # exists (AGENTS.md Rule 2/3). If code reaches here, the capability was
        # wired before it was implemented — surface that as a programming error.
        raise ValueError(
            f"Pro feature {feature!r} is planned but not yet built "
            f"(see PLANNED_PRO_FEATURES / ROADMAP.md); do not gate it as available."
        )
    if feature not in PRO_FEATURES and feature != WILDCARD:
        # Guard against typos: an unknown feature key is a programming error,
        # not a licensing decision. Surface it loudly in that case.
        raise ValueError(f"Unknown Pro feature key: {feature!r}")
    lic = load_license(config)
    if not lic.grants(feature):
        raise LicenseRequiredError(PRO_FEATURES.get(feature, feature))


def licensed_seats(config: LummennaConfig | None = None) -> int:
    """Return the licensed seat count, or 0 for unlimited.

    Seats are enforced as the maximum number of concurrent **non-default
    tenants** (the one countable, offline-checkable resource in a sovereign
    single-node deployment). A value of 0 (the default when a key omits
    ``seats``) means unlimited — perpetual/wildcard licences are not seat-capped.
    """
    lic = load_license(config)
    return lic.seats if lic.is_pro else 0


def _distinct_nondefault_tenants(conn: sqlite3.Connection) -> set[str]:
    """Return the set of distinct non-default tenant ids present in ``room``.

    ``room`` is where a tenant first materialises (a store under a new tenant
    inserts its room), so it is the authoritative place to count live tenants.
    Returns an empty set on schemas that predate tenant support.
    """
    try:
        rows = conn.execute(
            "SELECT DISTINCT tenant_id FROM room WHERE tenant_id != 'default'"
        ).fetchall()
    except Exception:
        # Schema predates the tenant_id column (migration 0002); no tenants.
        return set()
    return {r[0] for r in rows if r[0]}


def assert_seat_available(
    conn: sqlite3.Connection, tenant_id: str, config: LummennaConfig | None = None
) -> None:
    """Raise ``SeatLimitError`` if creating ``tenant_id`` would exceed the seats.

    A no-op when: the tenant is ``default`` (never counts against seats), the
    licence is unlimited (``seats == 0``), or ``tenant_id`` is already an active
    tenant (using an existing seat, not claiming a new one). Only the creation of
    a *new* non-default tenant beyond the licensed count is rejected.

    Call this at the tenant write boundary, after the ``multi_tenant`` gate.
    """
    if tenant_id == "default":
        return
    seats = licensed_seats(config)
    if seats <= 0:
        return  # unlimited
    active = _distinct_nondefault_tenants(conn)
    if tenant_id in active:
        return  # reusing an existing seat
    if len(active) >= seats:
        raise SeatLimitError(seats=seats, current=len(active))


def clear_license_cache() -> None:
    """Reset cached license resolution (useful in tests / after key rotation)."""
    _load_license_cached.cache_clear()
