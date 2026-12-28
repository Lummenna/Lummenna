# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-QuantumindSSI-Commercial
# Copyright (c) 2025-2026 QuantumindSSI. All rights reserved.
"""D18: Licensing & Entitlement Engine (Community edition).

Retained as a data-structures registry for potential future Pro features.
No runtime license-gating exists in the Community (AGPL) edition.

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

from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING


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
    # All Pro features removed - Lummenna is now fully Community (AGPL).
    # The licensing framework is preserved for potential future Pro features.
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
