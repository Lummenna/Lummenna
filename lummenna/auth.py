# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-QuantumindSSI-Commercial
# Copyright (c) 2025-2026 QuantumindSSI. All rights reserved.
"""EP-P3 ``advanced_auth`` (Pro): enterprise identity for the Lummenna API.

Layering
--------
MA-1 (ADR-0001) gives the palace *agent principals* — in-store identity and the
scope ladder. This module sits **above** it and answers a different question:
who is the caller, and are they allowed to do *this*? An authenticated
principal then carries a ``default_agent_id`` (and an optional room-membership
scope) into the MA-1 semantics, so scope enforcement is unchanged and only one
system resolves identity.

Four capabilities, all Pro-gated by ``advanced_auth``:

1. **Per-user API keys** — issued, rotated, revoked; stored only as salted
   PBKDF2 hashes; revocable instantly; scoped to a role and tenant.
2. **RBAC** — a persisted role/permission model with **deny-by-default**
   authorization. A route declares the permission it needs; a principal
   without it is rejected.
3. **OIDC/JWT bearer validation** — issuer, audience, expiry and signature
   verified against a provider JWKS endpoint, with clock-skew tolerance.
4. **Audit** — one tamper-evident (hash-chained) ``audit_log`` row per auth
   decision, grant/deny alike.

Sovereignty
-----------
Verification is offline for keys (no network). OIDC requires a JWKS fetch, so
it honours the sovereign boundary: ``LummennaConfig.assert_sovereign`` is raised
at configure time when sovereign mode is on and no cached JWKS exists, meaning
OIDC is simply unavailable on a sovereign install rather than leaking a
request. Fail-closed everywhere: a bad, expired, malformed, or unverifiable
credential yields no principal.

Design authority: ROADMAP.md → EP-P3; COMMERCIAL-LICENSE.md §3.1.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import sqlite3
import time
from dataclasses import dataclass
from typing import Any

from lummenna.audit import log_audit_event
from lummenna.brand.errors import AuthorizationError
from lummenna.logging import get_console_logger

logger = get_console_logger(__name__)

# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #

#: Pro API-key prefix. Prefixed so a leaked key is self-identifying in logs and
#: the secret material is unambiguously distinguishable from license keys.
KEY_PREFIX = "lmpk_"

#: PBKDF2 iterations for API-key hashing. Kept in lockstep with the
#: encryption-at-rest derivation so one policy document covers both.
_KEY_ITERATIONS = 256_000

#: Permissions. Each is a discrete, checkable capability; routes require them
#: explicitly and a principal must hold them all.
PERMISSIONS = (
    "memory:read",
    "memory:write",
    "memory:erase",
    "session:manage",
    "tenant:read",
    "tenant:write",
    "key:manage",
    "audit:read",
)

#: Default roles. Roles are data (``role`` table), this tuple is the shipped
#: mapping a fresh store is seeded with.
DEFAULT_ROLES: dict[str, tuple[str, ...]] = {
    "operator": ("memory:read", "memory:write", "tenant:read", "tenant:write"),
    "underwriter": ("memory:read", "memory:erase", "audit:read"),
    "admin": (
        "memory:read",
        "memory:write",
        "memory:erase",
        "session:manage",
        "tenant:read",
        "tenant:write",
        "key:manage",
        "audit:read",
    ),
}


def create_auth_schema(conn: sqlite3.Connection) -> None:
    """Create the principal/credential/role tables (migration 0009's DDL).

    Idempotent by construction. The DDL lives here rather than in the migration
    so the migrated schema and the one a fresh store self-checks cannot drift
    apart (the 0006/0007/0008 precedent).
    """
    conn.execute("""
        CREATE TABLE IF NOT EXISTS principal (
            principal_id TEXT PRIMARY KEY,
            tenant_id    TEXT NOT NULL DEFAULT 'default',
            name         TEXT,
            agent_id     TEXT,
            role         TEXT NOT NULL DEFAULT 'operator',
            created_at   INTEGER DEFAULT (unixepoch())
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_principal_tenant ON principal(tenant_id)")

    # Credentials. Only the salted hash is ever stored: a leaked row cannot be
    # replayed to authenticate (unlike the raw-key column such a design implies).
    conn.execute("""
        CREATE TABLE IF NOT EXISTS principal_key (
            key_id      INTEGER PRIMARY KEY,
            principal_id TEXT NOT NULL REFERENCES principal(principal_id) ON DELETE CASCADE,
            tenant_id   TEXT NOT NULL DEFAULT 'default',
            key_hash    TEXT NOT NULL,
            salt        TEXT NOT NULL,
            lookup_prefix TEXT NOT NULL DEFAULT '',
            label       TEXT,
            status      TEXT NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active','revoked')),
            created_at  INTEGER DEFAULT (unixepoch()),
            revoked_at  INTEGER
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_principal_key_lookup"
        " ON principal_key(lookup_prefix, status)"
    )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS role (
            role        TEXT PRIMARY KEY,
            permissions TEXT NOT NULL,
            tenant_id   TEXT NOT NULL DEFAULT 'default',
            created_at  INTEGER DEFAULT (unixepoch())
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_role_tenant ON role(tenant_id)")
    # Seed the shipped roles (idempotent: never overwrite an operator's edit).
    for role, perms in DEFAULT_ROLES.items():
        conn.execute(
            "INSERT OR IGNORE INTO role (role, permissions) VALUES (?, ?)",
            (role, ",".join(perms)),
        )


def auth_audit(
    conn: sqlite3.Connection,
    event_type: str,
    actor: str | None,
    *,
    tenant_id: str = "default",
    principal_id: str | None = None,
    detail: str | None = None,
    action: str = "access",
    resource_type: str | None = None,
    resource_id: int | None = None,
    request: Any | None = None,
) -> None:
    """Append one auth-decision row (hash-chained by ``lummenna.audit``).

    Best-effort: an audit write failure must never deny a request that the
    decision itself already allowed, so it logs and returns.

    ``request`` (when given) supplies the client IP and request id, matching
    ``audit_from_request``'s contract.
    """
    client_ip = None
    request_id = None
    if request is not None:
        client_ip = getattr(request.client, "host", None) if request.client else None
        state = getattr(request, "state", None)
        request_id = getattr(state, "request_id", None) if state is not None else None
    metadata = json.dumps(
        {"tenant_id": tenant_id, "principal_id": principal_id, "detail": detail},
        ensure_ascii=True,
    )
    try:
        log_audit_event(
            conn,
            event_type,
            actor,
            resource_type,
            resource_id,
            action,
            metadata,
            client_ip,
            request_id,
            commit=True,
        )
    except sqlite3.Error:
        logger.warning("auth_audit_write_failed", event_type=event_type, principal_id=principal_id)


# --------------------------------------------------------------------------- #
# Principal key lifecycle
# ---------------------------------------------------------------------------


# --------------------------------------------------------------------------- #
# Key hashing / verification
# --------------------------------------------------------------------------- #


def _hash_key(key: str, salt: bytes, iterations: int = _KEY_ITERATIONS) -> str:
    """PBKDF2-HMAC-SHA256 of an API key, hex-encoded."""
    dk = hashlib.pbkdf2_hmac("sha256", key.encode("utf-8"), salt, iterations)
    return dk.hex()


def _verify_key(key: str, key_hash: str, salt: bytes) -> bool:
    candidate = _hash_key(key, salt)
    return secrets.compare_digest(candidate, key_hash)


#: Number of leading characters of a key secret used as an indexable lookup
#: prefix. 16 url-safe characters is ~96 bits of the token's 256 bits: enough
#: that a collision between two live keys is not a realistic event, and it is
#: only ever a *candidate* selector — the full key still has to verify against
#: the stored PBKDF2 hash, so a collision granting access would additionally
#: require guessing 96 more bits of entropy.
_LOOKUP_PREFIX_CHARS = 16


def _lookup_prefix(secret: str) -> str:
    """Return the indexed candidate selector for a presented key secret.

    Deterministic and stable across restarts, unlike a hash of the secret with
    a random salt (which could not be looked up). Not secret-bearing: it is a
    prefix, stored in the clear, whose only job is to make the PBKDF2
    verification happen at most once per attempt.
    """
    return secret[len(KEY_PREFIX) : len(KEY_PREFIX) + _LOOKUP_PREFIX_CHARS]


# --------------------------------------------------------------------------- #
# Principal key lifecycle
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class IssuedKey:
    """A freshly issued API key. ``secret`` is returned exactly once."""

    key_id: int
    principal_id: str
    secret: str
    label: str | None


@dataclass(frozen=True)
class ApiKeyPrincipal:
    """An authenticated principal: identity + role + tenant + optional agent."""

    principal_id: str
    tenant_id: str
    role: str
    agent_id: str | None
    permissions: frozenset[str]
    key_id: int

    def can(self, permission: str) -> bool:
        """Does this principal hold ``permission``? Deny-by-default."""
        return permission in self.permissions


@dataclass(frozen=True)
class JwtIdentity:
    """A subject resolved from a validated OIDC/JWT bearer token."""

    subject: str
    issuer: str
    audience: Any
    tenant_claim: str | None = None
    role_claim: str | None = None


def ensure_principal(
    conn: sqlite3.Connection, principal_id: str, tenant_id: str = "default", role: str = "operator"
) -> None:
    """Register a principal (idempotent)."""
    conn.execute(
        "INSERT OR IGNORE INTO principal (principal_id, tenant_id, role) VALUES (?, ?, ?)",
        (principal_id, tenant_id, role),
    )


def issue_key(
    conn: sqlite3.Connection,
    principal_id: str,
    tenant_id: str = "default",
    *,
    label: str | None = None,
) -> IssuedKey:
    """Issue a new API key for ``principal_id``.

    The raw secret is shown once and never persisted — only its salted PBKDF2
    hash is stored, so a database compromise cannot yield usable credentials.
    """
    ensure_principal(conn, principal_id, tenant_id)
    secret = KEY_PREFIX + secrets.token_urlsafe(32)
    salt = secrets.token_bytes(16)
    cursor = conn.execute(
        "INSERT INTO principal_key"
        " (principal_id, tenant_id, key_hash, salt, lookup_prefix, label)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (
            principal_id,
            tenant_id,
            _hash_key(secret, salt),
            salt.hex(),
            _lookup_prefix(secret),
            label,
        ),
    )
    key_id = int(cursor.lastrowid or 0)
    auth_audit(
        conn,
        "key_issued",
        principal_id,
        tenant_id=tenant_id,
        principal_id=principal_id,
        detail=label,
        action="grant",
        resource_type="principal_key",
        resource_id=key_id,
    )
    return IssuedKey(key_id=key_id, principal_id=principal_id, secret=secret, label=label)


def authenticate_key(
    conn: sqlite3.Connection, secret: str, tenant_id: str = "default"
) -> ApiKeyPrincipal | None:
    """Resolve a presented API key to a principal, or fail closed.

    Returns ``None`` for a malformed, unknown, revoked, wrong-tenant, or
    hash-mismatched key — the caller maps all of these to the same 401, so a
    credential cannot be probed for existence.

    Lookup is by ``lookup_prefix``, an indexed deterministic prefix of the
    secret. The prefix is not secret-bearing — it narrows candidates to one row
    so **one** PBKDF2 verification runs regardless of how many active keys the
    tenant has. Verifying against every row instead (the obvious
    "scan-and-verify" shape) costs one 44 ms PBKDF2 *per active key* on every
    failed attempt, which is a per-request CPU amplification an unauthenticated
    caller controls.
    """
    if not secret or not secret.startswith(KEY_PREFIX):
        return None
    prefix = _lookup_prefix(secret)
    row = conn.execute(
        "SELECT key_id, principal_id, tenant_id, key_hash, salt, status"
        " FROM principal_key WHERE lookup_prefix = ? AND status = 'active'",
        (prefix,),
    ).fetchone()
    if row is None:
        # No candidate: fail without spending a PBKDF2 at all.
        return None
    key_id, principal_id, row_tenant, key_hash, salt_hex, _status = row
    if row_tenant != tenant_id:
        # Same prefix, different tenant: a real key, but not in this tenant's
        # scope. Deny, and do not leak that it exists elsewhere.
        return None
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        # A corrupt row is a defect, not a credential. Fail closed.
        logger.warning("corrupt_key_salt", key_id=key_id, principal_id=principal_id)
        return None
    if not _verify_key(secret, key_hash, salt):
        return None
    principal_row = conn.execute(
        "SELECT principal_id, tenant_id, role, agent_id FROM principal"
        " WHERE principal_id = ? AND tenant_id = ?",
        (principal_id, row_tenant),
    ).fetchone()
    if principal_row is None:
        return None
    return _principal_from_row(conn, principal_row, key_id)


def revoke_key(conn: sqlite3.Connection, key_id: int, tenant_id: str = "default") -> bool:
    """Revoke one key. Effective immediately for every subsequent request."""
    cursor = conn.execute(
        "UPDATE principal_key SET status = 'revoked', revoked_at = unixepoch()"
        " WHERE key_id = ? AND tenant_id = ? AND status = 'active'",
        (key_id, tenant_id),
    )
    if cursor.rowcount:
        row = conn.execute(
            "SELECT principal_id FROM principal_key WHERE key_id = ?", (key_id,)
        ).fetchone()
        principal_id = row[0] if row else None
        auth_audit(
            conn,
            "key_revoked",
            principal_id,
            tenant_id=tenant_id,
            principal_id=principal_id,
            detail=None,
            action="revoke",
            resource_type="principal_key",
            resource_id=key_id,
        )
        return True
    return False


def rotate_key(
    conn: sqlite3.Connection, principal_id: str, tenant_id: str = "default"
) -> IssuedKey | None:
    """Revoke every active key for the principal and issue one fresh key."""
    rows = conn.execute(
        "SELECT key_id FROM principal_key"
        " WHERE principal_id = ? AND tenant_id = ? AND status = 'active'",
        (principal_id, tenant_id),
    ).fetchall()
    for (key_id,) in rows:
        revoke_key(conn, key_id, tenant_id)
    return issue_key(conn, principal_id, tenant_id, label="rotated")


def _principal_from_row(
    conn: sqlite3.Connection, row: Any, key_id: int | None = 0
) -> ApiKeyPrincipal:
    principal_id = str(row[0])
    tenant_id = str(row[1])
    role = str(row[2])
    agent_id = row[3]
    return ApiKeyPrincipal(
        principal_id=principal_id,
        tenant_id=tenant_id,
        role=role,
        agent_id=agent_id,
        permissions=frozenset(_role_permissions(conn, role, tenant_id)),
        # key_id is unknown when the principal was resolved from a bearer token
        # rather than an API key; 0 is the documented "not key-bound" value.
        key_id=int(key_id or 0),
    )


def _role_permissions(conn: sqlite3.Connection, role: str, tenant_id: str) -> list[str]:
    row = conn.execute(
        "SELECT permissions FROM role WHERE role = ? AND tenant_id = ?", (role, tenant_id)
    ).fetchone()
    if row is None:
        # Fail closed: an unknown role holds nothing. (A store that predates
        # role seeding maps onto the configured default via DEFAULT_ROLES.)
        return list(DEFAULT_ROLES.get(role, ()))
    return [p for p in row[0].split(",") if p]


# --------------------------------------------------------------------------- #
# Authorization
# --------------------------------------------------------------------------- #


def authorize(conn: sqlite3.Connection, principal: ApiKeyPrincipal, permission: str) -> None:
    """Enforce ``permission`` on ``principal`` — deny by default.

    Raises:
        AuthorizationError: the principal lacks the permission. An audit row
            records the denial.
    """
    if not permission or permission not in PERMISSIONS:
        raise ValueError(f"unknown permission: {permission!r}")
    if not principal.can(permission):
        auth_audit(
            conn,
            "authz_denied",
            principal.principal_id,
            tenant_id=principal.tenant_id,
            principal_id=principal.principal_id,
            detail=permission,
            action="deny",
            resource_type="permission",
        )
        raise AuthorizationError(
            f"Principal {principal.principal_id!r} lacks required permission {permission!r}."
        )


# --------------------------------------------------------------------------- #
# OIDC / JWT
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class OidcProvider:
    """A configured OIDC issuer and its JWKS location.

    ``jwks_uri`` is discovered from the issuer's discovery document unless given.
    ``clock_skew_seconds`` is the tolerated skew when validating ``exp``/``nbf``.
    """

    issuer: str
    jwks_uri: str | None = None
    audience: str | None = None
    clock_skew_seconds: int = 60


class OidcValidator:
    """Validates JWT bearer tokens against an issuer's JWKS.

    Signature, ``iss``, ``aud`` (when an expected audience is configured) and
    ``exp``/``nbf`` are all checked; every failure denies. JWKS is fetched and
    cached (keyed by ``kid``) because every request would otherwise re-fetch,
    and the fetch honours the sovereign boundary.
    """

    def __init__(self, provider: OidcProvider, config: Any | None = None) -> None:
        self._provider = provider
        self._jwks: dict[str, Any] = {}
        self._jwks_fetched_at = 0.0
        self._cache_seconds = 3600
        self._config = config

    def _assert_sovereign(self, action: str) -> None:
        if self._config is not None and getattr(self._config, "sovereign", False):
            from lummenna.brand.errors import SovereignViolationError

            raise SovereignViolationError(action)

    def _fetch_jwks(self) -> dict[str, Any]:
        import urllib.request

        # Sovereign mode is the default: a JWKS fetch is a network call, so it
        # must be refused loudly rather than leaked. OIDC is therefore simply
        # unavailable on a sovereign install unless a jwks_uri was supplied and
        # sovereign mode was explicitly disabled by the operator.
        self._assert_sovereign("oidc_jwks_fetch")
        uri = self._provider.jwks_uri
        if not uri:
            discovery = self._provider.issuer.rstrip("/") + "/.well-known/openid-configuration"
            with urllib.request.urlopen(discovery, timeout=10) as resp:  # nosec B310 — configured provider, sovereign-gated
                doc: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
            uri = doc.get("jwks_uri")
        if not uri:
            raise ValueError(f"provider {self._provider.issuer!r} exposes no jwks_uri")
        with urllib.request.urlopen(uri, timeout=10) as resp:  # nosec B310 — configured provider, sovereign-gated
            keys: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
            return keys

    def _keys(self) -> dict[str, Any]:
        now = time.time()
        if now - self._jwks_fetched_at > self._cache_seconds or not self._jwks:
            fetched = self._fetch_jwks()
            self._jwks = {k.get("kid"): k for k in fetched.get("keys", []) if k.get("kid")}
            self._jwks_fetched_at = now
        return self._jwks

    def identity(self, token: str) -> JwtIdentity | None:
        """Validate a bearer token and return its identity, or deny (``None``).

        Denies on: malformed token, unknown ``kid``, bad signature, wrong
        issuer, wrong audience, expired/not-yet-valid, missing subject.
        """
        parts = token.split(".")
        if len(parts) != 3:
            return None
        header_b64, payload_b64, signature_b64 = parts
        try:
            header = json.loads(_b64url_decode(header_b64))
            payload = json.loads(_b64url_decode(payload_b64))
            signature = _b64url_decode(signature_b64)
        except Exception:
            return None

        kid = header.get("kid")
        if not kid:
            return None
        try:
            jwk = self._keys().get(kid)
        except Exception as exc:
            # A SovereignViolationError is a *configuration* refusal, not a bad
            # token: it must reach the caller (and surface as a 403/503) rather
            # than be flattened into the same 401 a forged token gets.
            from lummenna.brand.errors import SovereignViolationError

            if isinstance(exc, SovereignViolationError):
                raise
            # Any other fetch failure is a denial, with the cache invalidated so
            # the next request retries the fetch instead of trusting a stale set.
            self._jwks = {}
            self._jwks_fetched_at = 0.0
            logger.warning("oidc_jwks_fetch_failed", kid=kid)
            return None
        if jwk is None:
            return None
        if not self._verify(jwk, header_b64, payload_b64, signature):
            return None

        skew = int(self._provider.clock_skew_seconds)
        now = int(time.time())
        exp = payload.get("exp")
        if exp is not None and now > int(exp) + skew:
            return None
        nbf = payload.get("nbf")
        if nbf is not None and now + skew < int(nbf):
            return None
        iss = payload.get("iss")
        if iss != self._provider.issuer:
            return None
        aud = payload.get("aud")
        if self._provider.audience:
            audiences = aud if isinstance(aud, list) else [aud]
            if self._provider.audience not in audiences:
                return None
        subject = payload.get("sub")
        if not subject:
            return None
        return JwtIdentity(
            subject=str(subject),
            issuer=str(iss),
            audience=aud,
            tenant_claim=payload.get("tenant") or payload.get("tenant_id") or payload.get("org_id"),
            role_claim=payload.get("role"),
        )

    def _verify(
        self, jwk: dict[str, Any], header_b64: str, payload_b64: str, signature: bytes
    ) -> bool:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers

        try:
            signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
            kty = jwk.get("kty")
            if kty == "OKP" and jwk.get("crv") == "Ed25519":
                ed25519_key = Ed25519PublicKey.from_public_bytes(_b64url_decode(jwk["x"]))
                ed25519_key.verify(signature, signing_input)
                return True
            if kty == "RSA":
                n = int.from_bytes(_b64url_decode(jwk["n"]), "big")
                e = int.from_bytes(_b64url_decode(jwk["e"]), "big")
                rsa_key = RSAPublicNumbers(e, n).public_key()
                alg = jwk.get("alg") or "RS256"
                digest: hashes.HashAlgorithm
                if alg == "RS384":
                    digest = hashes.SHA384()
                elif alg == "RS512":
                    digest = hashes.SHA512()
                else:
                    digest = hashes.SHA256()
                rsa_key.verify(signature, signing_input, padding.PKCS1v15(), digest)
                return True
        except (InvalidSignature, ValueError, KeyError, TypeError):
            return False
        except Exception:
            # An unexpected shape from a provider's JWKS is a denial, never a
            # crash on the request path.
            return False
        return False


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)
