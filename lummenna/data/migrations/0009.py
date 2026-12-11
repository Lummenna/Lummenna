"""Migration 0009 — enterprise identity: principals, keys, roles (EP-P3).

Adds the tables the Pro ``advanced_auth`` capability gates: ``principal``
(the authenticated caller), ``principal_key`` (per-user API credentials, stored
only as salted PBKDF2 hashes), and ``role`` (the permission→role mapping the
deny-by-default authorizer consults).

Nothing here changes the memory schema. Agent principals (MA-1, migration 0008)
keep functioning exactly as before: these are *API* identities layered above
them, and a principal optionally references one agent id for scope resolution.

The DDL is imported from ``lummenna.auth`` so the migrated schema and the one a
fresh store creates cannot drift apart (the 0006/0007/0008 precedent). Idempotent
by construction, so re-running is a no-op.

Design authority: ROADMAP.md → EP-P3; COMMERCIAL-LICENSE.md §3.1.
"""

from __future__ import annotations

import sqlite3

from lummenna.auth import create_auth_schema


def _column_names(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def run(conn: sqlite3.Connection) -> None:
    create_auth_schema(conn)

    # A key issued before the lookup-prefix optimisation carries an empty
    # ``lookup_prefix``, which would make it unauthenticatable — the row could
    # never be found by the indexed lookup. Revoke those keys instead of
    # backfilling a prefix we cannot recompute (the raw secret is not stored, by
    # design), so stale credentials fail closed and the operator re-issues. This
    # is a no-op on any store that has never issued a key.
    if "lookup_prefix" in _column_names(conn, "principal_key"):
        conn.execute(
            "UPDATE principal_key SET status = 'revoked', revoked_at = unixepoch()"
            " WHERE lookup_prefix = '' AND status = 'active'"
        )

    conn.commit()
