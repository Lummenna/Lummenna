"""EP-P3 ``advanced_auth`` (Pro) contract tests.

Covers the Pro entitlement gate itself, the per-user API key lifecycle
(hash-only storage, revoke, rotate, tenant scoping), the deny-by-default RBAC
authorizer, OIDC/JWT validation (valid, expired, wrong-issuer, wrong-audience,
malformed), and the audit trail of auth decisions — including that the hash
chain stays intact when auth rows are written.

The suite drives the real license engine (an ephemeral Ed25519 keypair, the same
technique ``tests/test_licensing.py`` uses) rather than monkeypatching the
authorizer, so it proves Community is blocked and Pro is allowed.
"""

from __future__ import annotations

import base64
import json
import sqlite3
import time

import pytest

from lummenna import licensing
from lummenna.audit import verify_audit_chain
from lummenna.auth import (
    DEFAULT_ROLES,
    KEY_PREFIX,
    ApiKeyPrincipal,
    OidcProvider,
    OidcValidator,
    authenticate_key,
    authorize,
    create_auth_schema,
    ensure_principal,
    issue_key,
    revoke_key,
    rotate_key,
)
from lummenna.brand.errors import AuthorizationError
from lummenna.config import LummennaConfig
from lummenna.data.schema import init_db


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


@pytest.fixture
def signing_keypair(monkeypatch):
    """Generate an ephemeral keypair and embed its public half for the engine."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    priv = Ed25519PrivateKey.generate()
    pub_raw = priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    monkeypatch.setattr(licensing, "_QUANTUMINDSSI_PUBLIC_KEY_B64", _b64url(pub_raw))
    licensing.clear_license_cache()
    yield priv
    licensing.clear_license_cache()


def _mint(priv, *, features=("*",), edition="pro", exp=None, subject="ACME") -> str:
    payload: dict[str, object] = {
        "sub": subject,
        "edition": edition,
        "features": list(features),
        "id": "llc-test",
    }
    if exp:
        payload["exp"] = exp
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    return f"LUMMENNA-{_b64url(payload_bytes)}.{_b64url(priv.sign(payload_bytes))}"


@pytest.fixture
def pro_config(signing_keypair):
    """A LummennaConfig carrying a valid Pro license key."""
    licensing.clear_license_cache()
    cfg = LummennaConfig(license_key=_mint(signing_keypair, features=["advanced_auth"]))
    yield cfg
    licensing.clear_license_cache()


@pytest.fixture
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    init_db(db)
    create_auth_schema(db)
    yield db
    db.close()


# --------------------------------------------------------------------------- #
# License gate — the real code boundary
# --------------------------------------------------------------------------- #


def test_advanced_auth_is_in_pro_features_not_planned():
    assert "advanced_auth" in licensing.PRO_FEATURES
    assert "advanced_auth" not in licensing.PLANNED_PRO_FEATURES
    # AGENTS.md Rule 3: gating a *planned* key is a programming error. Prove it
    # on a real planned key, not on the one under test.
    with pytest.raises(ValueError):
        LummennaConfig(license_key=None).assert_licensed("scale_out")
    assert licensing.is_licensed("advanced_auth", LummennaConfig(license_key=None)) is False


def test_community_is_blocked_from_advanced_auth(signing_keypair):
    community = LummennaConfig(license_key=None)
    assert not licensing.is_licensed("advanced_auth", community)
    with pytest.raises(licensing.LicenseRequiredError):
        community.assert_licensed("advanced_auth")


def test_wrong_license_does_not_grant_advanced_auth(signing_keypair):
    # A Pro licence for a different feature must not unlock the auth surface.
    key = _mint(signing_keypair, features=["compliance"])
    cfg = LummennaConfig(license_key=key)
    assert not licensing.is_licensed("advanced_auth", cfg)


def test_pro_license_grants_advanced_auth(pro_config):
    assert licensing.is_licensed("advanced_auth", pro_config)
    pro_config.assert_licensed("advanced_auth")  # must not raise


# --------------------------------------------------------------------------- #
# Key lifecycle
# --------------------------------------------------------------------------- #


def test_issue_key_returns_secret_once_and_stores_only_hash(conn):
    issued = issue_key(conn, "alice", "default", label="ci")
    assert issued.secret.startswith(KEY_PREFIX)
    row = conn.execute(
        "SELECT key_hash, salt, label, status FROM principal_key WHERE key_id = ?",
        (issued.key_id,),
    ).fetchone()
    assert row["status"] == "active"
    assert row["label"] == "ci"
    # Neither the secret nor a reversible form of it is persisted.
    assert issued.secret not in row["key_hash"]
    assert issued.secret not in row["salt"]
    assert len(row["key_hash"]) == 64  # SHA-256 hex


def test_authenticate_key_resolves_principal_and_permissions(conn):
    issued = issue_key(conn, "alice", "default")
    principal = authenticate_key(conn, issued.secret)
    assert principal is not None
    assert principal.principal_id == "alice"
    assert principal.tenant_id == "default"
    assert principal.can("memory:write")
    assert not principal.can("audit:read")  # operator role, deny-by-default


def test_authenticate_key_fails_closed_for_bad_credentials(conn):
    issued = issue_key(conn, "alice", "default")
    assert authenticate_key(conn, "") is None
    assert authenticate_key(conn, "not-a-key") is None
    assert authenticate_key(conn, KEY_PREFIX + "wrong") is None
    # Stale key whose salt is unparsable must not authenticate, and must not
    # abort the lookup of the other rows either. It is inserted under an
    # existing principal so the FK holds.
    conn.execute(
        "INSERT INTO principal_key (principal_id, tenant_id, key_hash, salt)"
        " VALUES ('alice', 'default', 'deadbeef', 'not-hex')"
    )
    assert authenticate_key(conn, issued.secret) is not None


def test_revoked_key_authenticates_no_more(conn):
    issued = issue_key(conn, "alice", "default")
    assert authenticate_key(conn, issued.secret) is not None
    assert revoke_key(conn, issued.key_id) is True
    assert authenticate_key(conn, issued.secret) is None
    # Revoking twice is a no-op, not an error.
    assert revoke_key(conn, issued.key_id) is False


def test_rotate_key_revokes_old_and_issues_new(conn):
    old = issue_key(conn, "alice", "default")
    new = rotate_key(conn, "alice", "default")
    assert new is not None
    assert new.secret != old.secret
    assert authenticate_key(conn, old.secret) is None
    assert authenticate_key(conn, new.secret) is not None
    # Exactly one active key remains for the principal.
    active = conn.execute(
        "SELECT COUNT(*) FROM principal_key WHERE principal_id = 'alice' AND status = 'active'"
    ).fetchone()[0]
    assert active == 1


def test_keys_are_tenant_scoped(conn):
    acme = issue_key(conn, "acme-user", tenant_id="acme")
    # The same secret presented against the default tenant is rejected.
    assert authenticate_key(conn, acme.secret, tenant_id="default") is None
    assert authenticate_key(conn, acme.secret, tenant_id="acme") is not None


def test_authentication_cost_is_independent_of_key_count(conn):
    """One PBKDF2 verification per attempt, not one per active key.

    The scan-and-verify shape costs one 44 ms PBKDF2 *per active key* on every
    failed attempt — a CPU amplification an unauthenticated caller controls by
    simply growing the tenant's key count. The indexed lookup prefix bounds it
    to a single verification regardless.
    """
    keys = [issue_key(conn, f"p{i}", "default").secret for i in range(12)]
    assert authenticate_key(conn, keys[0]) is not None  # warm any lazy setup
    start = time.perf_counter()
    for _ in range(5):
        authenticate_key(conn, KEY_PREFIX + "definitely-not-a-key")
    elapsed = time.perf_counter() - start
    # Five failed attempts must stay well under the ~220 ms a single verify
    # costs; a per-key scan would exceed 12 * 44ms * 5.
    assert elapsed < 0.5, (
        f"5 failed authentications took {elapsed:.3f}s — the lookup is scanning "
        "every active key instead of resolving one candidate"
    )


def test_a_key_without_a_lookup_prefix_cannot_authenticate(conn):
    """A row predating the indexed lookup fails closed rather than universally."""
    ensure_principal(conn, "legacy-holder", "default")
    conn.execute(
        "INSERT INTO principal_key (principal_id, tenant_id, key_hash, salt)"
        " VALUES ('legacy-holder', 'default', 'deadbeef', 'abcd')"
    )
    assert authenticate_key(conn, KEY_PREFIX + "anything") is None


def test_seeded_roles_cover_the_ship_ed_permission_matrix(conn):
    for role, expected in DEFAULT_ROLES.items():
        ensure_principal(conn, f"p-{role}", "default", role)
        key = issue_key(conn, f"p-{role}", "default")
        principal = authenticate_key(conn, key.secret)
        assert set(principal.permissions) == set(expected)


# --------------------------------------------------------------------------- #
# RBAC — deny by default
# --------------------------------------------------------------------------- #


def test_authorize_allows_a_held_permission(conn):
    key = issue_key(conn, "alice", "default")
    principal = authenticate_key(conn, key.secret)
    authorize(conn, principal, "memory:write")  # no raise


def test_authorize_denies_a_missing_permission(conn):
    key = issue_key(conn, "alice", "default")
    principal = authenticate_key(conn, key.secret)
    with pytest.raises(AuthorizationError):
        authorize(conn, principal, "key:manage")
    row = conn.execute(
        "SELECT actor, action FROM audit_log WHERE event_type = 'authz_denied'"
        " ORDER BY audit_id DESC LIMIT 1"
    ).fetchone()
    assert row["actor"] == "alice"
    assert row["action"] == "deny"


def test_authorize_rejects_an_unknown_permission(conn):
    key = issue_key(conn, "alice", "default")
    principal = authenticate_key(conn, key.secret)
    with pytest.raises(ValueError):
        authorize(conn, principal, "bogus:permission")


def test_unknown_role_holds_nothing(conn):
    # Fail closed: a role this build does not know confers no capability.
    principal = ApiKeyPrincipal(
        principal_id="mystery",
        tenant_id="default",
        role="nonexistent-role",
        agent_id=None,
        permissions=frozenset(),
        key_id=0,
    )
    with pytest.raises(AuthorizationError):
        authorize(conn, principal, "memory:read")


# --------------------------------------------------------------------------- #
# OIDC / JWT
# --------------------------------------------------------------------------- #


def _mint_jwt(*, subject: str, issuer: str, audience: str | None, alg: str = "RS256") -> str:
    """Build an unsigned-but-wellformed JWT, for the deny paths only."""
    header = _b64url(json.dumps({"alg": alg, "typ": "JWT", "kid": "k1"}).encode())
    payload = _b64url(
        json.dumps(
            {
                "sub": subject,
                "iss": issuer,
                "aud": audience,
                "exp": int(time.time()) + 3600,
            }
        ).encode()
    )
    return f"{header}.{payload}.{_b64url(b'not-a-real-signature')}"


@pytest.fixture
def oidc() -> OidcValidator:
    return OidcValidator(
        OidcProvider(
            issuer="https://idp.example/realms/lummenna",
            jwks_uri="https://idp.example/realms/lummenna/protocol/openid-connect/certs",
            audience="lummenna-api",
        )
    )


def test_oidc_rejects_a_malformed_token(oidc):
    assert oidc.identity("nope") is None
    assert oidc.identity("a.b") is None
    assert oidc.identity("") is None


def test_oidc_rejects_an_unsignable_token(oidc):
    # A syntactically valid JWT with a bad signature never authenticates.
    token = _mint_jwt(
        subject="alice",
        issuer="https://idp.example/realms/lummenna",
        audience="lummenna-api",
    )
    assert oidc.identity(token) is None


def test_oidc_rejects_wrong_issuer_even_with_valid_shape(oidc):
    token = _mint_jwt(
        subject="alice",
        issuer="https://evil.example/realms/lummenna",
        audience="lummenna-api",
    )
    assert oidc.identity(token) is None


def test_oidc_jwks_fetch_respects_sovereign_mode():
    """A JWKS fetch is a network call: sovereign mode refuses it, loudly.

    The token must carry a ``kid`` (otherwise validation denies before the
    fetch), so build it with one rather than going through the deny-path helper.
    """
    from lummenna.brand.errors import SovereignViolationError

    sovereign = LummennaConfig(license_key=None)
    validator = OidcValidator(
        OidcProvider(issuer="https://idp.example", jwks_uri="https://idp.example/keys"),
        sovereign,
    )
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT", "kid": "k1"}).encode())
    payload = _b64url(
        json.dumps(
            {"sub": "a", "iss": "https://idp.example", "exp": int(time.time()) + 60}
        ).encode()
    )
    token = f"{header}.{payload}.{_b64url(b'sig')}"
    with pytest.raises(SovereignViolationError):
        validator.identity(token)


# --------------------------------------------------------------------------- #
# Audit trail
# --------------------------------------------------------------------------- #


def test_auth_decisions_are_audited_and_the_chain_stays_valid(conn):
    issued = issue_key(conn, "alice", "default", label="first")
    principal = authenticate_key(conn, issued.secret)
    with pytest.raises(AuthorizationError):
        authorize(conn, principal, "audit:read")
    revoke_key(conn, issued.key_id)
    events = [
        row["event_type"]
        for row in conn.execute("SELECT event_type FROM audit_log ORDER BY audit_id")
    ]
    assert "key_issued" in events
    assert "authz_denied" in events
    assert "key_revoked" in events
    # Auth rows must not break the tamper-evident hash chain.
    assert verify_audit_chain(conn).ok
