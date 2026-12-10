"""Migration 0007 — agent session persistence (MA-S).

Adds the two tables an agent needs to survive a restart: ``agent_session``
(the working context header — agent identity, status, rolling summary,
checkpointed state blob, TFC snapshot, retention horizon) and
``agent_session_turn`` (the ordered message-level records of one session,
each referencing the palace chunk the message became).

Nothing else changes. The migration is additive: rooms, loci, chunks,
provenance, feedback, and every migration-0002..0006 column are untouched,
so an existing corpus upgrades in place and single-agent behaviour is
bit-identical.

The DDL is imported from ``lummenna.sessions`` rather than restated here so
the migrated schema and the schema the store creates on a fresh database
cannot drift apart (precedent: migration 0006 importing
``create_nonce_table`` from ``lummenna.p2p.replay``). Every statement is
idempotent by construction, so re-running this migration is a no-op.

Design authority: docs/design/ADR-0002-agent-session-persistence.md.
"""

from __future__ import annotations

import sqlite3

from lummenna.sessions import create_session_tables


def run(conn: sqlite3.Connection) -> None:
    create_session_tables(conn)
    conn.commit()
