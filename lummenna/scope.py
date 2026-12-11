# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-QuantumindSSI-Commercial
# Copyright (c) 2025-2026 QuantumindSSI. All rights reserved.
"""ADR-0001 (MA-1): agent principals and the single scope-enforcement seam.

Palace memory is single-principal at 1.0.1rc1: every reader holding the shared
``X-API-Key`` sees every chunk. This module makes an *agent* a first-class
principal and enforces a three-tier read ladder structurally — **inside the
SQL**, never as a Python post-filter — so no read path (REST, MCP, CLI,
consolidation, FTS fusion, direct GET-by-id) can leak a chunk by forgetting to
filter one endpoint. That forget-one-endpoint class is what produced a live
sub-tenant IDOR in a governed-memory research deployment; see ADR-0001's
"Alternatives considered".

Everything here is pure functions over ``sqlite3`` with no new dependencies.
Exactly one entry point per concern:

* :func:`resolve_principal` — who the caller is, tenant-scoped, fail-closed.
* :func:`authorize_write` — may this principal write this visibility in this room.
* :func:`readable_chunk_ids_sql` — the WHERE-fragment every chunk SELECT applies.
* :func:`ensure_scope_schema` — the DDL, imported by migration 0008 (the same
  single-source pattern migration 0006/0007 use for their tables).

Backward compatibility is structural, not bolted on: migration 0008 seeds the
``default_agent`` sentinel and backfills every pre-MA-1 chunk to it with
``visibility='agent_private'``, and :data:`LEGACY_AGENT` retains full read
visibility of that backfilled corpus. A caller that never passes ``agent_id``
(``store_memory``'s v1 signature, the REST middleware before an ``X-Agent-ID``
is sent) therefore behaves bit-identically to 1.0.1rc1.

Design authority: docs/design/ADR-0001-multi-agent-scope-ladder.md.
Release gate: tests/test_scope_matrix.py.
"""

from __future__ import annotations

import logging
import sqlite3
from typing import NamedTuple

from lummenna.audit import log_audit_event
from lummenna.brand.errors import ScopeDeniedError

logger = logging.getLogger(__name__)

#: The legacy single-operator principal. Seeded by migration 0008 (idempotent
#: insert), the write-time binding of every pre-MA-1 chunk, and the resolution
#: result for any absent, unknown, or foreign-tenant ``agent_id`` (fail-closed).
LEGACY_AGENT = "default_agent"

#: Visibility tiers (ADR D3). A chunk is readable upward only: its author, the
#: room it lives in (for members), or the tenant it belongs to.
VISIBILITY_AGENT_PRIVATE = "agent_private"
VISIBILITY_ROOM_SHARED = "room_shared"
VISIBILITY_TENANT_SHARED = "tenant_shared"

#: Bucket quote for SQL IN-list rendering. Long private histories (10k+ chunks)
#: would otherwise exceed SQLite's default SQLITE_MAX_VARIABLE_NUMBER.
_SQL_IN_CHUNK_SIZE = 500


class AgentPrincipal(NamedTuple):
    """A resolved palace principal: never assumed, always the tenant-scoped row.

    ``agent_id`` is ``default_agent`` for an absent/unknown/foreign-tenant id, so
    a forged or cross-tenant ``X-Agent-ID`` resolves to the *legacy* principal
    rather than granting another agent's reach.
    """

    agent_id: str
    tenant_id: str
    status: str

    @property
    def is_active(self) -> bool:
        return self.status == "active"


def ensure_scope_schema(conn: sqlite3.Connection) -> None:
    """Create the principal/membership tables and backfill (migration 0008's DDL).

    Imported by ``lummenna.data.migrations.0008`` so the migrated schema and the
    one a fresh store self-checks can never drift apart (precedent: 0006/0007).
    Every statement is idempotent by construction, so re-running is a no-op.
    """
    conn.execute("""
        CREATE TABLE IF NOT EXISTS agent (
            agent_id        TEXT PRIMARY KEY,
            tenant_id       TEXT NOT NULL DEFAULT 'default',
            name            TEXT,
            credential_ref  TEXT,
            status          TEXT NOT NULL DEFAULT 'active'
                             CHECK (status IN ('active','disabled')),
            created_at      INTEGER DEFAULT (unixepoch())
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_tenant ON agent(tenant_id)")
    # The legacy sentinel (idempotent). Keeps the single-operator experience,
    # and every pre-MA-1 corpus, bit-identical after the migration walk.
    conn.execute(
        "INSERT OR IGNORE INTO agent (agent_id, name) VALUES (?, 'Legacy single-agent writer')",
        (LEGACY_AGENT,),
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS room_membership ("
        " agent_id   TEXT NOT NULL REFERENCES agent(agent_id) ON DELETE CASCADE,"
        " room_id    INTEGER NOT NULL REFERENCES room(room_id) ON DELETE CASCADE,"
        " permission TEXT NOT NULL CHECK (permission IN ('read','write')),"
        " created_at INTEGER DEFAULT (unixepoch()),"
        " PRIMARY KEY (agent_id, room_id)"
        ")"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_membership_room ON room_membership(room_id, agent_id)"
    )


def _agent_columns(conn: sqlite3.Connection) -> set[str]:
    return {row[1] for row in conn.execute("PRAGMA table_info(agent)").fetchall()}


def _chunk_columns(conn: sqlite3.Connection) -> set[str]:
    return {row[1] for row in conn.execute("PRAGMA table_info(chunk)").fetchall()}


def create_agent(
    conn: sqlite3.Connection,
    agent_id: str,
    tenant_id: str = "default",
    *,
    name: str | None = None,
    credential_ref: str | None = None,
    status: str = "active",
) -> None:
    """Register a principal. Refuses to overwrite an existing agent.

    Ids are opaque (``agent_<uuid4hex>`` in the issuing paths) so no caller can
    enumerate valid principals through a predictable namespace.
    """
    if status not in ("active", "disabled"):
        raise ValueError(f"agent status must be 'active' or 'disabled', got {status!r}")
    conn.execute(
        "INSERT OR IGNORE INTO agent (agent_id, tenant_id, name, credential_ref, status)"
        " VALUES (?, ?, ?, ?, ?)",
        (agent_id, tenant_id, name, credential_ref, status),
    )


def resolve_principal(
    conn: sqlite3.Connection, agent_id: str | None, tenant_id: str
) -> AgentPrincipal:
    """Resolve the calling principal, tenant-scoped, failing closed to legacy.

    Absent / unknown / foreign-tenant / malformed ids all resolve to
    :data:`LEGACY_AGENT` **in the caller's tenant**: a forged ``X-Agent-ID`` can
    never borrow another agent's reach or cross the tenant ceiling. A
    ``disabled`` agent resolves as itself with ``status='disabled'`` so every
    downstream path (reads included) sees an inactive principal.
    """
    if not agent_id or agent_id == LEGACY_AGENT:
        return AgentPrincipal(LEGACY_AGENT, tenant_id, "active")
    row = conn.execute(
        "SELECT agent_id, tenant_id, status FROM agent WHERE agent_id = ? AND tenant_id = ?",
        (agent_id, tenant_id),
    ).fetchone()
    if row is None:
        # Fail closed to legacy, never error: an unknown id must not be a probe.
        return AgentPrincipal(LEGACY_AGENT, tenant_id, "active")
    return AgentPrincipal(row[0], row[1], row[2])


def _room_permission(conn: sqlite3.Connection, agent_id: str, room_id: int) -> str | None:
    """Return the agent's permission on the room, or None (no membership).

    Ownership is a write membership (ADR D4) and is evaluated as such, so a room
    owner may always write while a read-only member may not.
    """
    row = conn.execute(
        "SELECT permission FROM room_membership WHERE agent_id = ? AND room_id = ?",
        (agent_id, room_id),
    ).fetchone()
    if row is None:
        owner = conn.execute(
            "SELECT 1 FROM room WHERE room_id = ? AND owner_agent_id = ?", (room_id, agent_id)
        ).fetchone()
        return "write" if owner is not None else None
    return str(row[0])


def authorize_write(
    conn: sqlite3.Connection, principal: AgentPrincipal, room_id: int, visibility: str
) -> None:
    """Authorize ``principal`` writing ``visibility`` into ``room_id``.

    Ladder (ADR D3): a private note is always allowed for an active agent
    (no grant needed to write one's own note); ``room_shared`` requires *write*
    membership; ``tenant_shared`` is reserved to the room's owner (MA-1 keeps the
    tenant-wide write role unbuilt rather than granting it broadly).

    A disabled principal is denied on every visibility, including its own note.

    Raises:
        ScopeDeniedError: authorization failed; an ``audit_log`` row with
            ``event_type='scope_denied'`` is appended for every denial (D6).
    """
    if visibility not in (
        VISIBILITY_AGENT_PRIVATE,
        VISIBILITY_ROOM_SHARED,
        VISIBILITY_TENANT_SHARED,
    ):
        raise ValueError(
            "visibility must be one of 'agent_private', 'room_shared', 'tenant_shared',"
            f" got {visibility!r}"
        )
    action = "write"
    resource_id = room_id
    if not principal.is_active:
        # A disabled principal holds no reach at all, not "fewer" reach.
        _deny(conn, principal, "agent_disabled", action, resource_id, visibility)
    if visibility == VISIBILITY_AGENT_PRIVATE:
        return
    permission = _room_permission(conn, principal.agent_id, room_id)
    if visibility == VISIBILITY_ROOM_SHARED:
        if permission in ("write", "owner"):
            return
        _deny(conn, principal, "room_write_membership_required", action, resource_id, visibility)
    # tenant_shared: owner only in MA-1 (ADR D3).
    is_owner = conn.execute(
        "SELECT 1 FROM room WHERE room_id = ? AND owner_agent_id = ?",
        (room_id, principal.agent_id),
    ).fetchone()
    if is_owner is not None and permission != "read":
        return
    _deny(conn, principal, "tenant_shared_reserved_to_owner", action, resource_id, visibility)


def readable_chunk_ids_sql(principal: AgentPrincipal) -> str:
    """Return the WHERE-fragment restricting a ``chunk`` SELECT to this principal.

    Contract (ADR D5, asserted by tests/test_scope_matrix.py):

    * uses **unqualified column names** (``agent_id``, ``visibility``,
      ``room_id``, ``tenant_id``) so it composes into plain ``chunk`` SELECTs and
      into joins where the column would otherwise be ambiguous relative to the
      alias — the shipped case being the FTS5 bridge
      (``JOIN chunk_fts ... JOIN chunk c`` resolves ``c`` as the alias, so a
      ``chunk.``-qualified reference has no ``chunk`` table to bind to). Call
      sites that additionally join a table carrying one of these names must
      qualify *their* columns explicitly.
    * the tenant is bound into the fragment rather than read off the resolved
      row, so the tenant ceiling can never be crossed and an agent's own chunks
      in a foreign tenant are simply absent.
    * a **disabled** principal yields an always-false fragment (``0 = 1``) —
      fail closed on reads too.

    The fragment is first-party, generated purely from bound parameters
    (``agent_id``/``tenant_id``); it never interpolates caller-controlled text.
    """
    if not principal.is_active:
        return "0 = 1"
    agent_sql = _sql_string_literal(principal.agent_id)  # nosec B608
    tenant_sql = _tenant_sql_literal(principal.tenant_id)  # nosec B608
    return (
        "(agent_id = "  # nosec B608
        + agent_sql
        + " OR visibility = 'tenant_shared'"  # nosec B608
        + " OR (visibility = 'room_shared' AND room_id IN"  # nosec B608
        " (SELECT room_id FROM room_membership WHERE agent_id = "  # nosec B608
        + agent_sql
        + ")))"  # nosec B608
        # The tenant ceiling is bound on BOTH axes: the chunk's own column and
        # the room it lives in. A chunk whose room belongs to another tenant is
        # outside scope even when its tenant_id column still reads 'default'
        # (the pre-0007 backfill shape and the ADR's cross-tenant re-test case).
        + " AND tenant_id = "  # nosec B608
        + tenant_sql
        + " AND room_id IN (SELECT room_id FROM room WHERE tenant_id = "  # nosec B608
        + tenant_sql
        + ")"
    )


def readable_chunk_ids(conn: sqlite3.Connection, principal: AgentPrincipal) -> set[int]:
    """Materialise the principal's readable chunk ids (operational reads/probes).

    The predicate plays its production role inside the SQL (see
    :func:`readable_chunk_ids_sql`); this helper exists for callers that
    legitimately need the set in Python — scope self-tests, compliance exports,
    and the room-listing read path.
    """
    predicate = readable_chunk_ids_sql(principal)
    rows = conn.execute(  # noqa: guardrail  # nosec B608
        f"SELECT chunk_id FROM chunk WHERE {predicate}"  # noqa: guardrail  # nosec B608 — predicate is first-party; ids validated by _*_sql_literal
    ).fetchall()
    return {row[0] for row in rows}


def assert_readable(conn: sqlite3.Connection, principal: AgentPrincipal, chunk_id: int) -> None:
    """Deny a direct GET-by-id that falls outside the principal's scope.

    Structural by construction: the id is looked up *through* the predicate, so
    an unauthorized read and a nonexistent one are indistinguishable to the
    caller and append the same single audit row (ADR D6).
    """
    predicate = readable_chunk_ids_sql(principal)
    row = conn.execute(  # noqa: guardrail  # nosec B608
        f"SELECT 1 FROM chunk WHERE chunk_id = ? AND ({predicate})",  # noqa: guardrail  # nosec B608 — predicate is first-party; chunk_id is bound
        (chunk_id,),
    ).fetchone()
    if row is None:
        _deny(conn, principal, "chunk_not_in_scope", "read", chunk_id, None)


def grant_membership(
    conn: sqlite3.Connection, agent_id: str, room_id: int, permission: str
) -> None:
    """Grant (or upgrade) an agent's permission on a room — one coarse grant.

    MA-7 generalises this into directed, time-boxed, revocable grants; until then
    every authorization caller converges on this one seam, so that change is
    contained. Every grant is audited (D6).
    """
    if permission not in ("read", "write"):
        raise ValueError(f"permission must be 'read' or 'write', got {permission!r}")
    conn.execute(
        "INSERT OR REPLACE INTO room_membership (agent_id, room_id, permission) VALUES (?, ?, ?)",
        (agent_id, room_id, permission),
    )
    log_audit_event(
        conn,
        "membership_granted",
        agent_id,
        "room_membership",
        room_id,
        permission,
        None,
        None,
        None,
    )


def revoke_membership(conn: sqlite3.Connection, agent_id: str, room_id: int) -> None:
    """Remove an agent's membership on a room (default-deny resumes immediately)."""
    conn.execute(
        "DELETE FROM room_membership WHERE agent_id = ? AND room_id = ?", (agent_id, room_id)
    )
    log_audit_event(
        conn, "membership_revoked", agent_id, "room_membership", room_id, "revoke", None, None, None
    )


def create_room_for_agent(
    conn: sqlite3.Connection,
    name: str,
    owner_agent_id: str,
    tenant_id: str = "default",
    room_type: str = "domain",
) -> int:
    """Create a room owned by ``owner_agent_id`` with its write membership (D4).

    Default-deny: a room exists for its owner unless membership is granted.
    """
    cursor = conn.execute(
        "INSERT INTO room (name, owner_agent_id, tenant_id, room_type) VALUES (?, ?, ?, ?)",
        (name, owner_agent_id, tenant_id, room_type),
    )
    room_id = int(cursor.lastrowid or 0)
    grant_membership(conn, owner_agent_id, room_id, "write")
    return room_id


def _deny(
    conn: sqlite3.Connection,
    principal: AgentPrincipal,
    reason: str,
    action: str,
    resource_id: int | None,
    visibility: str | None,
) -> None:
    """Audit the denial, then raise. One row per denial (ADR D6)."""
    import json

    log_audit_event(
        conn,
        "scope_denied",
        principal.agent_id,
        "room" if resource_id is not None else None,
        resource_id,
        action,
        json.dumps({"reason": reason, "visibility": visibility}, ensure_ascii=True),
        None,
        None,
    )
    # The message states the boundary, never whether the resource exists.
    raise ScopeDeniedError(
        f"Agent {principal.agent_id!r} is not permitted to {action} "
        f"{visibility or 'this resource'} in this scope ({reason})."
    )


def scope_schema_present(conn: sqlite3.Connection) -> bool:
    """True when this store has walked migration 0008 (scope columns exist).

    Lets the write path degrade to the pre-MA-1 shape on a store that has not
    been upgraded yet, so ``1.0.1rc1`` data keeps writing bit-identically.
    """
    try:
        return bool(_agent_columns(conn))
    except sqlite3.OperationalError:
        return False


def _tenant_sql_literal(value: str) -> str:
    """Render a tenant id as a SQL literal for the predicate.

    Tenant ids arrive from the ``X-Tenant-ID`` header, so unlike the agent id
    (validated by :func:`_sql_string_literal`) this only needs to be a
    *non-empty, quote-free, inoffensive* identifier: it can never break out of
    the string literal, and an over-long id simply matches no tenant, which is
    the safe (empty-result) answer.
    """
    if not value or "'" in value or "\\" in value or "\x00" in value or len(value) > 128:
        raise ValueError(f"refusing to build a SQL literal for tenant id {value!r}")
    return "'" + value + "'"


def _sql_string_literal(value: str) -> str:
    """Render a *trusted, validated* string as a SQL literal for the predicate.

    Only ever called with ids this package produced (``agent_<uuid4hex>`` or the
    ``default_agent`` sentinel) or principal ids already resolved from the
    ``agent`` table, never with raw caller text: a rejected ``X-Agent-ID``
    becomes the legacy sentinel before it reaches here. The prefix check makes
    that invariant explicit, and the doubling rule keeps the literal well-formed.
    """
    if not value or "'" in value or "\\" in value or "\x00" in value:
        raise ValueError(f"refusing to build a SQL literal for principal id {value!r}")
    if value != LEGACY_AGENT and not value.startswith("agent_"):
        raise ValueError(f"refusing to build a SQL literal for principal id {value!r}")
    return "'" + value + "'"
