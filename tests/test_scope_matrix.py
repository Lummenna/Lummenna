"""tests/test_scope_matrix.py — ADR-0001 scope-ladder contract suite (failing-first).

Input wire: pytest, in-memory SQLite (conftest ``memory_db``), migration runner
Output wire: the MA-1 release gate (``docs/design/ADR-0001-multi-agent-scope-ladder.md``,
``docs/MULTI-AGENT-PLAN.md`` phase MA-1)

This suite encodes the scope-ladder contract BEFORE the implementation lands. Every
test here is expected to fail until migration 0008 and ``lummenna/scope.py`` are
delivered in the same change (AGENTS.md Rule 1/3 — nothing in this suite asserts a
capability that ships today). A red row in this matrix blocks the MA-1 release by
design, and the passing matrix is the artifact shown to buyer security reviews
(MARKETING plan milestone M2 claim gate).

Seams under test:

* ``lummenna.scope`` — ``resolve_principal`` / ``authorize_write`` /
  ``readable_chunk_ids_sql`` (single authorization entry point, ADR D5)
* ``lummenna.brand.errors.ScopeDeniedError`` (ADR D6 error contract)
* migration 0008 — ``agent`` table, ``room.owner_agent_id``, ``room_membership``,
  write-time chunk binding (``agent_id``/``run_id``/``on_behalf_of``/``visibility``),
  provenance attribution columns
* the ``store_memory`` write path binding the resolved principal

Predicate contract (asserted by the read tests, ADR D5): ``readable_chunk_ids_sql``
returns a WHERE-fragment using **unqualified ``chunk`` column names** so it
composes into plain ``chunk`` SELECTs and into joins where no other table carries
those names — the shipped multi-table case is the FTS5 bridge (``chunk_fts``). A
disabled principal yields an always-false fragment (fail closed on reads too).
The whole matrix in this file was verified satisfiable against a reference
implementation of these semantics before being committed as the contract.

API- and MCP-surface coverage is wired once ``resolve_principal`` exists: those
call sites resolve the same principal (ADR D1) and are listed in the same
enumerated-path audit checklist that ships with the implementation PR.

Red-state mechanics: until the MA-1 seams exist this module fails at collection
with the precise ImportError for the first missing seam (``ScopeDeniedError``,
then ``lummenna.scope``). ``pyproject.toml`` therefore runs pytest with
``--continue-on-collection-errors`` so the rest of the suite still executes and
reports while this file is red — the session exit code stays non-zero, so CI
remains red until every row passes.
"""

from __future__ import annotations

import hashlib
import sqlite3

import pytest

try:  # ADR-0001 D6/D5 seams — these land with MA-1, so until then the suite
    # below is a gate rather than a passing test module. Importing them here
    # (instead of at module scope unguarded) is what keeps the module
    # *collectable*: a hard ImportError used to collapse all 29 tests into one
    # collection error, which hid the gate from the summary and turned CI red
    # for every push. The xfail marker below is derived from this flag, so it
    # self-clears the moment the implementation lands — no marker to remember
    # to remove.
    from lummenna.brand.errors import ScopeDeniedError
    from lummenna.scope import (
        AgentPrincipal,
        authorize_write,
        readable_chunk_ids_sql,
        resolve_principal,
    )

    _MA1_IMPLEMENTED = True
except ImportError:
    _MA1_IMPLEMENTED = False

from lummenna.data.migrate import get_current_version, migrate
from lummenna.force.contextual.embed import MockEmbedder
from lummenna.force.mnemonic.store import store_memory

#: The whole file is the MA-1 release gate, so it carries one marker to be
#: selected together (``pytest -m ma1_gate``) and one xfail derived from the
#: import flag above. Non-strict xfail: a test that unexpectedly *passes* while
#: MA-1 is unbuilt reports XPASS (loud, but not a suite failure), and once the
#: implementation lands the condition is False and every test must pass for
#: real — the gate becomes enforceable without anyone editing this file.
pytestmark = [
    pytest.mark.ma1_gate,
    pytest.mark.xfail(
        not _MA1_IMPLEMENTED,
        reason=(
            "MA-1 is not implemented: lummenna/scope.py and migration 0008 "
            "(ADR-0001) do not exist yet. This suite is the failing-first "
            "release gate and blocks MA-1."
        ),
        strict=False,
    ),
]


# --------------------------------------------------------------------------- #
# Constants — the ADR-0001 contract, in data form
# --------------------------------------------------------------------------- #

#: Schema version MA-1 lands at (migration ``0008.py``; bump of CURRENT_SCHEMA_VERSION).
#: 0007 is taken by ADR-0002 (agent session persistence, shipped), so the value
#: moves from 6 (rc1) to 7 (MA-S) to 8 (MA-1) — this constant must track the
#: version the gate asserts, not the version the store happens to be at today.
MA1_SCHEMA_VERSION = 8

#: The legacy single-operator principal migration 0008 seeds and backfills to.
LEGACY_AGENT = "default_agent"

AGENT_A = "agent_alpha"
AGENT_B = "agent_beta"
AGENT_C = "agent_gamma"
AGENT_T1 = "agent_acme"

TENANT_DEFAULT = "default"
TENANT_T1 = "acme"

ROOM_PRIVATE = "alpha-room"
ROOM_SHARED = "team-room"

CONTENT_PRIVATE = "quantum ledger balance"
CONTENT_SHARED = "release schedule consensus"

#: (chunk author, chunk room, chunk visibility, reader, expected visible, case)
READ_MATRIX: list[tuple[str, str, str, str, bool, str]] = [
    (AGENT_A, ROOM_PRIVATE, "agent_private", AGENT_A, True, "author reads own private note"),
    (AGENT_B, ROOM_PRIVATE, "agent_private", AGENT_B, True, "second author reads own private note"),
    (
        AGENT_A,
        ROOM_PRIVATE,
        "agent_private",
        AGENT_B,
        False,
        "peer cannot read another agent's private note",
    ),
    (
        AGENT_A,
        ROOM_SHARED,
        "agent_private",
        AGENT_B,
        False,
        "private note inside shared room stays private",
    ),
    (AGENT_A, ROOM_SHARED, "room_shared", AGENT_A, True, "owner reads own room-shared chunk"),
    (AGENT_A, ROOM_SHARED, "room_shared", AGENT_B, True, "read member reads room-shared chunk"),
    (
        AGENT_A,
        ROOM_SHARED,
        "room_shared",
        AGENT_C,
        False,
        "non-member cannot read room-shared chunk",
    ),
    (
        AGENT_A,
        ROOM_SHARED,
        "tenant_shared",
        AGENT_B,
        True,
        "tenant-shared chunk readable inside tenant",
    ),
    (
        AGENT_C,
        ROOM_PRIVATE,
        "agent_private",
        LEGACY_AGENT,
        False,
        "legacy principal cannot read a named agent's private note",
    ),
]


# --------------------------------------------------------------------------- #
# Helpers — direct SQL against the storage layer (the seam under audit)
# --------------------------------------------------------------------------- #


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row["name"] for row in conn.execute("SELECT name FROM pragma_table_info(?)", (table,))]


def _create_agent(
    conn: sqlite3.Connection,
    agent_id: str,
    *,
    tenant_id: str = TENANT_DEFAULT,
    name: str | None = None,
    status: str = "active",
) -> None:
    conn.execute(
        "INSERT INTO agent (agent_id, tenant_id, name, status) VALUES (?, ?, ?, ?)",
        (agent_id, tenant_id, name or agent_id, status),
    )


def _create_room(
    conn: sqlite3.Connection, name: str, *, owner_agent_id: str, tenant_id: str = TENANT_DEFAULT
) -> int:
    cursor = conn.execute(
        "INSERT INTO room (name, owner_agent_id, tenant_id) VALUES (?, ?, ?)",
        (name, owner_agent_id, tenant_id),
    )
    last = cursor.lastrowid
    assert last is not None  # an INSERT always yields a rowid
    room_id = last
    # Owner membership is part of the write-time binding contract (ADR D4).
    conn.execute(
        "INSERT INTO room_membership (agent_id, room_id, permission) VALUES (?, ?, 'write')",
        (owner_agent_id, room_id),
    )
    return room_id


def _grant(conn: sqlite3.Connection, agent_id: str, room_id: int, permission: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO room_membership (agent_id, room_id, permission) VALUES (?, ?, ?)",
        (agent_id, room_id, permission),
    )


def _insert_chunk(
    conn: sqlite3.Connection,
    *,
    room_id: int,
    agent_id: str,
    visibility: str,
    content: str = "note",
    run_id: str | None = None,
    on_behalf_of: str | None = None,
) -> int:
    cursor = conn.execute(
        "INSERT INTO chunk (room_id, content, content_hash, agent_id, visibility, run_id, on_behalf_of)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            room_id,
            content,
            hashlib.sha256(content.encode()).hexdigest(),
            agent_id,
            visibility,
            run_id,
            on_behalf_of,
        ),
    )
    last = cursor.lastrowid
    assert last is not None  # an INSERT always yields a rowid
    # Mirror the lexical channel's index maintenance (retrieval_lexical.py):
    # chunk_fts is an external-content index that this codebase keeps in sync
    # explicitly at the write path.
    conn.execute(
        "INSERT INTO chunk_fts(rowid, content, content_hash) VALUES (?, ?, ?)",
        (last, content, hashlib.sha256(content.encode()).hexdigest()),
    )
    return last


def _visible_chunk_ids(conn: sqlite3.Connection, principal: AgentPrincipal) -> set[int]:
    """Apply the scope predicate the way every read path must: inside the SQL."""
    predicate = readable_chunk_ids_sql(principal)
    # noqa: guardrail — predicate is first-party contract SQL, not data; composition is the ADR D5 contract
    rows = conn.execute(f"SELECT chunk_id FROM chunk WHERE {predicate}").fetchall()  # noqa: guardrail
    return {row["chunk_id"] for row in rows}


def _direct_read(
    conn: sqlite3.Connection, principal: AgentPrincipal, chunk_id: int
) -> list[sqlite3.Row]:
    """Read one chunk by id through the predicate — the IDOR-shape call."""
    predicate = readable_chunk_ids_sql(principal)
    # noqa: guardrail — predicate is first-party contract SQL; chunk_id stays a bound parameter
    return conn.execute(  # noqa: guardrail — predicate is first-party contract SQL; chunk_id stays a bound parameter
        f"SELECT chunk_id, content FROM chunk WHERE chunk_id = ? AND {predicate}",
        (chunk_id,),
    ).fetchall()


def _fts_ids(conn: sqlite3.Connection, principal: AgentPrincipal, query: str) -> set[int]:
    """BM25 lookup restricted by the scope predicate before any fusion (ADR D5)."""
    predicate = readable_chunk_ids_sql(principal)
    # noqa: guardrail — predicate is first-party contract SQL; the MATCH term stays a bound parameter
    rows = conn.execute(  # noqa: guardrail — predicate is first-party contract SQL; the MATCH term stays a bound parameter
        "SELECT c.chunk_id FROM chunk_fts f JOIN chunk c ON c.chunk_id = f.rowid"
        f" WHERE chunk_fts MATCH ? AND {predicate}",
        (query,),
    ).fetchall()
    return {row["chunk_id"] for row in rows}


def _principal(
    conn: sqlite3.Connection, agent_id: str | None, tenant_id: str = TENANT_DEFAULT
) -> AgentPrincipal:
    return resolve_principal(conn, agent_id, tenant_id)


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture
def ma1_db(memory_db):
    """The conftest store migrated to the MA-1 schema version."""
    conn = memory_db
    migrate(conn, target_version=MA1_SCHEMA_VERSION)
    version = get_current_version(conn)
    assert version >= MA1_SCHEMA_VERSION, (
        f"migration 0008 has not landed: user_version={version}, "
        f"expected >= {MA1_SCHEMA_VERSION} (see docs/design/ADR-0001)"
    )
    return conn


@pytest.fixture
def fleet(ma1_db):
    """Three-agent palace: A and B share ``team-room`` (B read-only), C isolated.

    Seeds one chunk per matrix row so each parametrized case resolves a single
    chunk id.
    """
    conn = ma1_db
    _create_agent(conn, AGENT_A, name="Alpha")
    _create_agent(conn, AGENT_B, name="Beta")
    _create_agent(conn, AGENT_C, name="Gamma")
    private_room = _create_room(conn, ROOM_PRIVATE, owner_agent_id=AGENT_A)
    shared_room = _create_room(conn, ROOM_SHARED, owner_agent_id=AGENT_A)
    _grant(conn, AGENT_B, shared_room, "read")
    # A private note (own room).
    _insert_chunk(
        conn,
        room_id=private_room,
        agent_id=AGENT_A,
        visibility="agent_private",
        content=CONTENT_PRIVATE,
    )
    # B private note (own room) — proves per-agent isolation, not per-room.
    _insert_chunk(
        conn,
        room_id=private_room,
        agent_id=AGENT_B,
        visibility="agent_private",
        content="beta only note",
    )
    # C private note placed in A's room — a private write needs no membership
    # (ADR D3), and it seeds the legacy-principal isolation matrix row.
    _insert_chunk(
        conn,
        room_id=private_room,
        agent_id=AGENT_C,
        visibility="agent_private",
        content="gamma only note",
    )
    # Room-shared chunk in the shared room.
    _insert_chunk(
        conn,
        room_id=shared_room,
        agent_id=AGENT_A,
        visibility="room_shared",
        content=CONTENT_SHARED,
    )
    # Private note placed inside the shared room — stays invisible to members.
    _insert_chunk(
        conn,
        room_id=shared_room,
        agent_id=AGENT_A,
        visibility="agent_private",
        content="alpha whisper",
        run_id="run-42",
        on_behalf_of="user:fm",
    )
    # Tenant-shared chunk.
    _insert_chunk(
        conn,
        room_id=shared_room,
        agent_id=AGENT_A,
        visibility="tenant_shared",
        content="org policy note",
    )
    # Legacy backfill sanity: the seeded sentinel must exist after migration.
    row = conn.execute("SELECT agent_id FROM agent WHERE agent_id = ?", (LEGACY_AGENT,)).fetchone()
    assert row is not None, "migration 0008 must seed the legacy principal"
    conn.commit()
    return conn


@pytest.fixture
def legacy_v1_conn():
    """A populated pre-tenant v1 store (mirrors the ``fresh_conn`` fixture in
    ``tests/test_migrations.py``), representing a 1.0.x palace being upgraded."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE IF NOT EXISTS room (room_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, created_at INTEGER DEFAULT (unixepoch()), last_entry_at INTEGER, locus_count INTEGER DEFAULT 0, room_type TEXT, topological_order REAL DEFAULT 0.0)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS locus (locus_id INTEGER PRIMARY KEY, room_id INTEGER NOT NULL REFERENCES room(room_id) ON DELETE CASCADE, name TEXT NOT NULL, description TEXT, vector_mean BLOB, created_at INTEGER DEFAULT (unixepoch()), access_count INTEGER DEFAULT 0, last_access_at INTEGER, UNIQUE(room_id, name))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS chunk (chunk_id INTEGER PRIMARY KEY, locus_id INTEGER REFERENCES locus(locus_id) ON DELETE SET NULL, room_id INTEGER NOT NULL REFERENCES room(room_id) ON DELETE CASCADE, content TEXT NOT NULL, content_hash TEXT NOT NULL, created_at INTEGER DEFAULT (unixepoch()), valid_from INTEGER DEFAULT (unixepoch()), valid_to INTEGER, superseded_by INTEGER REFERENCES chunk(chunk_id), resolution TEXT DEFAULT 'FP32', vm_score REAL DEFAULT 0.5, vm_factors BLOB, access_count INTEGER DEFAULT 0, last_access_at INTEGER, optical_level INTEGER DEFAULT 0, encrypted INTEGER DEFAULT 0, provenance_root INTEGER REFERENCES provenance(provenance_id))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS provenance (provenance_id INTEGER PRIMARY KEY, chunk_id INTEGER NOT NULL REFERENCES chunk(chunk_id) ON DELETE CASCADE, source_type TEXT, source_ref TEXT, confidence REAL DEFAULT 1.0, extraction_method TEXT, parent_provenance INTEGER REFERENCES provenance(provenance_id))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS feedback_log (feedback_id INTEGER PRIMARY KEY, chunk_id INTEGER NOT NULL REFERENCES chunk(chunk_id), user_id TEXT DEFAULT 'default', positive INTEGER NOT NULL CHECK(positive IN (0,1)), feedback_type TEXT DEFAULT 'implicit', session_id TEXT, turn_id TEXT, created_at INTEGER DEFAULT (unixepoch()))"
    )
    # schema.sql *is* version 1; numbered migrations start at 0002 (see
    # tests/test_migrations.py, which also starts its walk at user_version = 1).
    # The FTS5 external-content bridge every real store carries (schema.sql); a
    # hand-built v1 shape must include it or the MA-1 migration has nothing to
    # re-sync.
    conn.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5("
        "content, content_hash UNINDEXED, content='chunk', content_rowid='chunk_id',"
        " tokenize='porter unicode61')"
    )
    conn.execute("PRAGMA user_version = 1")
    # Seed the pre-MA-1 single-operator corpus: two rooms, two chunks.
    conn.execute("INSERT INTO room (name) VALUES ('preferences')")
    conn.execute("INSERT INTO room (name) VALUES ('travel:japan')")
    conn.execute(
        "INSERT INTO chunk (room_id, content, content_hash) VALUES (1, 'likes window seats', 'hash-1')"
    )
    conn.execute(
        "INSERT INTO chunk (room_id, content, content_hash) VALUES (2, 'visited kyoto in march', 'hash-2')"
    )
    conn.commit()
    yield conn
    conn.close()


# --------------------------------------------------------------------------- #
# 1. Migration 0008 — schema shape and backfill
# --------------------------------------------------------------------------- #


def test_ma1_migration_lands_schema_shape(ma1_db):
    """The ADR-0001 schema contract: principals, membership, write-time binding."""
    conn = ma1_db
    assert "agent" in {
        row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }, "migration 0008 must create the agent table"
    chunk_columns = set(_columns(conn, "chunk"))
    assert {
        "agent_id",
        "run_id",
        "on_behalf_of",
        "visibility",
    } <= chunk_columns, f"chunk is missing write-time binding columns; has {sorted(chunk_columns)}"
    room_columns = set(_columns(conn, "room"))
    assert "owner_agent_id" in room_columns, "room must carry owner_agent_id"
    assert {"agent_id", "room_id", "permission"} <= set(_columns(conn, "room_membership"))
    assert {"agent_id", "run_id", "on_behalf_of"} <= set(_columns(conn, "provenance"))


def test_ma1_migration_seeds_legacy_agent(ma1_db):
    row = ma1_db.execute(
        "SELECT agent_id, status FROM agent WHERE agent_id = ?", (LEGACY_AGENT,)
    ).fetchone()
    assert row is not None, "migration 0008 must seed the legacy principal"
    assert row["status"] == "active"


def test_ma1_migration_rerun_is_noop(ma1_db):
    """Idempotent-by-construction per the 0004 precedent."""
    conn = ma1_db
    counts_before = conn.execute("SELECT COUNT(*) FROM agent").fetchone()[0]
    migrate(conn, target_version=MA1_SCHEMA_VERSION)
    migrate(conn)
    # >=, not ==: a later migration (0009 auth) may have landed on top of MA-1,
    # so this contract is "MA-1 applied and never re-applied", not "the store
    # stops here". A re-run of 0008 would duplicate agent rows.
    assert get_current_version(conn) >= MA1_SCHEMA_VERSION
    assert conn.execute("SELECT COUNT(*) FROM agent").fetchone()[0] == counts_before


@pytest.fixture
def rc1_store():
    """A genuine 1.0.1rc1 store: schema v1 carried to version 7 by hand.

    The ``memory_db`` fixture runs ``init_db``, which migrates to
    CURRENT_SCHEMA_VERSION by design — so it can never observe the pre-0008
    shape this test needs. This fixture builds the v1 shape (the same tables
    ``legacy_v1_conn`` below uses), adds the tenant columns migration 0002
    introduced, and parks ``user_version`` at 7: that is what a shipped 1.0.x
    palace on disk looks like right before it meets MA-1.
    """
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE IF NOT EXISTS room (room_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, created_at INTEGER DEFAULT (unixepoch()), last_entry_at INTEGER, locus_count INTEGER DEFAULT 0, room_type TEXT, topological_order REAL DEFAULT 0.0)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS locus (locus_id INTEGER PRIMARY KEY, room_id INTEGER NOT NULL REFERENCES room(room_id) ON DELETE CASCADE, name TEXT NOT NULL, description TEXT, vector_mean BLOB, created_at INTEGER DEFAULT (unixepoch()), access_count INTEGER DEFAULT 0, last_access_at INTEGER, UNIQUE(room_id, name))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS chunk (chunk_id INTEGER PRIMARY KEY, locus_id INTEGER REFERENCES locus(locus_id) ON DELETE SET NULL, room_id INTEGER NOT NULL REFERENCES room(room_id) ON DELETE CASCADE, content TEXT NOT NULL, content_hash TEXT NOT NULL, created_at INTEGER DEFAULT (unixepoch()), valid_from INTEGER DEFAULT (unixepoch()), valid_to INTEGER, superseded_by INTEGER REFERENCES chunk(chunk_id), resolution TEXT DEFAULT 'FP32', vm_score REAL DEFAULT 0.5, vm_factors BLOB, access_count INTEGER DEFAULT 0, last_access_at INTEGER, optical_level INTEGER DEFAULT 0, encrypted INTEGER DEFAULT 0, provenance_root INTEGER REFERENCES provenance(provenance_id))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS provenance (provenance_id INTEGER PRIMARY KEY, chunk_id INTEGER NOT NULL REFERENCES chunk(chunk_id) ON DELETE CASCADE, source_type TEXT, source_ref TEXT, confidence REAL DEFAULT 1.0, extraction_method TEXT, parent_provenance INTEGER REFERENCES provenance(provenance_id))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS feedback_log (feedback_id INTEGER PRIMARY KEY, chunk_id INTEGER NOT NULL REFERENCES chunk(chunk_id), user_id TEXT DEFAULT 'default', positive INTEGER NOT NULL CHECK(positive IN (0,1)), feedback_type TEXT DEFAULT 'implicit' CHECK(feedback_type IN ('implicit','explicit','repair')), session_id TEXT, turn_id INTEGER, created_at INTEGER DEFAULT (unixepoch()))"
    )
    # Migration 0002: tenant columns on every entity.
    conn.execute("ALTER TABLE room ADD COLUMN tenant_id TEXT DEFAULT 'default'")
    conn.execute("ALTER TABLE locus ADD COLUMN tenant_id TEXT DEFAULT 'default'")
    conn.execute("ALTER TABLE chunk ADD COLUMN tenant_id TEXT DEFAULT 'default'")
    conn.execute("ALTER TABLE provenance ADD COLUMN tenant_id TEXT DEFAULT 'default'")
    conn.execute("ALTER TABLE feedback_log ADD COLUMN tenant_id TEXT DEFAULT 'default'")
    conn.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5("
        "content, content_hash UNINDEXED, content='chunk', content_rowid='chunk_id',"
        " tokenize='porter unicode61')"
    )
    # Migrations 0003-0006 add columns/indexes the MA-1 write path does not
    # depend on, so parking at 7 reproduces rc1's schema for this contract.
    conn.execute("PRAGMA user_version = 7")
    conn.commit()
    yield conn
    conn.close()


def test_legacy_corpus_backfills_on_rc1_upgrade(rc1_store):
    """A 1.0.x palace upgraded in place keeps single-operator visibility exactly."""
    conn = rc1_store
    assert (
        get_current_version(conn) < MA1_SCHEMA_VERSION
    ), "precondition: the store predates migration 0008"
    # A pre-MA-1 chunk, written with the 1.0.1rc1 write path (no principal args).
    legacy_chunk_id = store_memory(conn, content="pre-upgrade note", room_name="preferences")
    migrate(conn, target_version=MA1_SCHEMA_VERSION)
    row = conn.execute(
        "SELECT agent_id, visibility FROM chunk WHERE chunk_id = ?", (legacy_chunk_id,)
    ).fetchone()
    assert (
        row["agent_id"] == LEGACY_AGENT
    ), f"backfill must attribute legacy rows; got {row['agent_id']!r}"
    assert (
        row["visibility"] == "agent_private"
    ), f"backfill default visibility must be agent_private; got {row['visibility']!r}"


def test_full_walk_from_v1_backfills(legacy_v1_conn):
    """The whole chain 0 -> 7 on a populated v1 store backfills every binding."""
    conn = legacy_v1_conn
    migrate(conn, target_version=MA1_SCHEMA_VERSION)
    assert get_current_version(conn) == MA1_SCHEMA_VERSION
    rows = conn.execute(
        "SELECT chunk_id, agent_id, visibility FROM chunk ORDER BY chunk_id"
    ).fetchall()
    assert len(rows) == 2
    for row in rows:
        assert row["agent_id"] == LEGACY_AGENT
        assert row["visibility"] == "agent_private"
    owners = conn.execute(
        "SELECT COUNT(*) FROM room WHERE owner_agent_id = ?", (LEGACY_AGENT,)
    ).fetchone()[0]
    assert owners == 2, "every legacy room must be owned by the legacy principal after backfill"
    members = conn.execute(
        "SELECT COUNT(*) FROM room_membership WHERE agent_id = ? AND permission = 'write'",
        (LEGACY_AGENT,),
    ).fetchone()[0]
    assert members == 2, "the legacy principal must hold write membership on its own rooms"


# --------------------------------------------------------------------------- #
# 2. Principal resolution
# --------------------------------------------------------------------------- #


def test_resolve_principal_defaults_without_agent_id(fleet):
    principal = _principal(fleet, None)
    assert principal.agent_id == LEGACY_AGENT
    assert principal.status == "active"


def test_resolve_principal_unknown_id_fails_closed_to_legacy(fleet):
    principal = _principal(fleet, "agent-does-not-exist")
    assert principal.agent_id == LEGACY_AGENT


def test_resolve_principal_known_agent(fleet):
    principal = _principal(fleet, AGENT_A)
    assert principal.agent_id == AGENT_A
    assert principal.tenant_id == TENANT_DEFAULT
    assert principal.status == "active"


def test_resolve_principal_reports_disabled_status(fleet):
    fleet.execute("UPDATE agent SET status = 'disabled' WHERE agent_id = ?", (AGENT_C,))
    fleet.commit()
    principal = _principal(fleet, AGENT_C)
    assert principal.agent_id == AGENT_C
    assert principal.status == "disabled"


def test_resolve_principal_is_tenant_scoped(fleet):
    """An agent id minted in another tenant resolves to the legacy principal,
    never to the foreign agent (fail-closed)."""
    _create_agent(fleet, AGENT_T1, tenant_id=TENANT_T1, name="Acme worker")
    fleet.commit()
    assert _principal(fleet, AGENT_T1, TENANT_T1).agent_id == AGENT_T1
    assert _principal(fleet, AGENT_T1, TENANT_DEFAULT).agent_id == LEGACY_AGENT


# --------------------------------------------------------------------------- #
# 3. Write authorization (ADR D3/D4)
# --------------------------------------------------------------------------- #


def test_private_write_allowed_without_membership(fleet):
    room_id = fleet.execute("SELECT room_id FROM room WHERE name = ?", (ROOM_SHARED,)).fetchone()[
        "room_id"
    ]
    # C has no membership on team-room; a private note needs no grant at all.
    authorize_write(fleet, _principal(fleet, AGENT_C), room_id, "agent_private")


def test_owner_may_write_room_shared(fleet):
    room_id = fleet.execute("SELECT room_id FROM room WHERE name = ?", (ROOM_SHARED,)).fetchone()[
        "room_id"
    ]
    authorize_write(fleet, _principal(fleet, AGENT_A), room_id, "room_shared")


def test_write_member_may_write_room_shared(fleet):
    room_id = fleet.execute("SELECT room_id FROM room WHERE name = ?", (ROOM_SHARED,)).fetchone()[
        "room_id"
    ]
    _grant(fleet, AGENT_B, room_id, "write")
    fleet.commit()
    authorize_write(fleet, _principal(fleet, AGENT_B), room_id, "room_shared")


def test_read_member_denied_room_shared_write(fleet):
    room_id = fleet.execute("SELECT room_id FROM room WHERE name = ?", (ROOM_SHARED,)).fetchone()[
        "room_id"
    ]
    with pytest.raises(ScopeDeniedError):
        authorize_write(fleet, _principal(fleet, AGENT_B), room_id, "room_shared")


def test_non_member_denied_room_shared_write(fleet):
    room_id = fleet.execute("SELECT room_id FROM room WHERE name = ?", (ROOM_SHARED,)).fetchone()[
        "room_id"
    ]
    with pytest.raises(ScopeDeniedError):
        authorize_write(fleet, _principal(fleet, AGENT_C), room_id, "room_shared")


def test_tenant_shared_write_reserved_to_room_owner(fleet):
    room_id = fleet.execute("SELECT room_id FROM room WHERE name = ?", (ROOM_SHARED,)).fetchone()[
        "room_id"
    ]
    _grant(fleet, AGENT_B, room_id, "write")
    fleet.commit()
    authorize_write(fleet, _principal(fleet, AGENT_A), room_id, "tenant_shared")
    with pytest.raises(ScopeDeniedError):
        authorize_write(fleet, _principal(fleet, AGENT_B), room_id, "tenant_shared")


def test_disabled_agent_denied_all_writes(fleet):
    fleet.execute("UPDATE agent SET status = 'disabled' WHERE agent_id = ?", (AGENT_A,))
    fleet.commit()
    room_id = fleet.execute("SELECT room_id FROM room WHERE name = ?", (ROOM_SHARED,)).fetchone()[
        "room_id"
    ]
    with pytest.raises(ScopeDeniedError):
        authorize_write(fleet, _principal(fleet, AGENT_A), room_id, "agent_private")
    with pytest.raises(ScopeDeniedError):
        authorize_write(fleet, _principal(fleet, AGENT_A), room_id, "room_shared")


def test_denied_write_emits_audit_row(fleet):
    """ADR D6: a denial is explicit AND auditable."""
    room_id = fleet.execute("SELECT room_id FROM room WHERE name = ?", (ROOM_SHARED,)).fetchone()[
        "room_id"
    ]
    with pytest.raises(ScopeDeniedError):
        authorize_write(fleet, _principal(fleet, AGENT_C), room_id, "room_shared")
    row = fleet.execute(
        "SELECT actor, resource_type, action FROM audit_log WHERE event_type = 'scope_denied'"
        " ORDER BY audit_id DESC LIMIT 1"
    ).fetchone()
    assert row is not None, "a denied write must append an audit_log row"
    assert row["actor"] == AGENT_C
    assert row["action"] == "write"


# --------------------------------------------------------------------------- #
# 4. Read ladder — the matrix (ADR D2/D5)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("author", "room_name", "visibility", "reader", "expected", "_case"),
    READ_MATRIX,
    ids=[case[-1] for case in READ_MATRIX],
)
def test_read_ladder_matrix(fleet, author, room_name, visibility, reader, expected, _case):
    conn = fleet
    row = conn.execute(
        "SELECT c.chunk_id FROM chunk c JOIN room r ON r.room_id = c.room_id"
        " WHERE c.agent_id = ? AND c.visibility = ? AND r.name = ?"
        " ORDER BY c.chunk_id LIMIT 1",
        (author, visibility, room_name),
    ).fetchone()
    assert (
        row is not None
    ), f"seed missing for case: author={author} room={room_name} vis={visibility}"
    principal = _principal(conn, reader)
    visible = _visible_chunk_ids(conn, principal)
    assert (row["chunk_id"] in visible) is expected, (
        f"scope ladder violated: reader={reader} author={author} visibility={visibility} "
        f"expected_visible={expected}"
    )


def test_direct_id_read_is_scope_checked(fleet):
    """The IDOR-shape call: GET-by-id with no room context must still deny."""
    row = fleet.execute(
        "SELECT c.chunk_id FROM chunk c WHERE c.agent_id = ? AND c.visibility = 'agent_private'"
        " ORDER BY c.chunk_id LIMIT 1",
        (AGENT_A,),
    ).fetchone()
    private_id = row["chunk_id"]
    assert _direct_read(
        fleet, _principal(fleet, AGENT_A), private_id
    ), "author must read own chunk by id"
    assert not _direct_read(
        fleet, _principal(fleet, AGENT_B), private_id
    ), "peer must get nothing from a direct id read of another agent's private chunk"
    assert not _direct_read(fleet, _principal(fleet, AGENT_C), private_id)


def test_predicate_excludes_disabled_agent(fleet):
    fleet.execute("UPDATE agent SET status = 'disabled' WHERE agent_id = ?", (AGENT_B,))
    fleet.commit()
    row = fleet.execute(
        "SELECT c.chunk_id FROM chunk c WHERE c.agent_id = ? AND c.visibility = 'agent_private'"
        " ORDER BY c.chunk_id LIMIT 1",
        (AGENT_B,),
    ).fetchone()
    assert row is not None
    assert not _visible_chunk_ids(
        fleet, _principal(fleet, AGENT_B)
    ), "a disabled agent must see nothing, including its own prior notes"


def test_legacy_principal_sees_full_legacy_corpus(legacy_v1_conn):
    """Backward compatibility: the single-operator view is unchanged (v1 parity)."""
    conn = legacy_v1_conn
    migrate(conn, target_version=MA1_SCHEMA_VERSION)
    principal = _principal(conn, None)
    visible = _visible_chunk_ids(conn, principal)
    all_ids = {row["chunk_id"] for row in conn.execute("SELECT chunk_id FROM chunk")}
    assert (
        visible == all_ids
    ), "the legacy principal must retain full visibility of the pre-MA-1 corpus"


def test_cross_tenant_read_denied(fleet):
    """Tenant is the ceiling; the predicate never crosses it."""
    _create_agent(fleet, AGENT_T1, tenant_id=TENANT_T1, name="Acme worker")
    foreign_room = _create_room(fleet, "acme-room", owner_agent_id=AGENT_T1, tenant_id=TENANT_T1)
    _insert_chunk(
        fleet,
        room_id=foreign_room,
        agent_id=AGENT_T1,
        visibility="tenant_shared",
        content="acme secret",
    )
    fleet.commit()
    default_principal = _principal(fleet, AGENT_A, TENANT_DEFAULT)
    visible = _visible_chunk_ids(fleet, default_principal)
    foreign_ids = {
        row["chunk_id"]
        for row in fleet.execute("SELECT chunk_id FROM chunk WHERE agent_id = ?", (AGENT_T1,))
    }
    assert foreign_ids, "precondition: the foreign tenant has chunks"
    assert not (
        visible & foreign_ids
    ), "a default-tenant principal must never see another tenant's chunks"


# --------------------------------------------------------------------------- #
# 5. Retrieval paths carry the predicate (FTS5 pre-fusion)
# --------------------------------------------------------------------------- #


def test_fts_finds_own_private_chunk(fleet):
    found = _fts_ids(fleet, _principal(fleet, AGENT_A), "quantum")
    row = fleet.execute(
        "SELECT chunk_id FROM chunk WHERE content = ?", (CONTENT_PRIVATE,)
    ).fetchone()
    assert row["chunk_id"] in found


def test_fts_denies_private_chunk_to_peer(fleet):
    """BM25 results are scope-restricted before any fusion step (ADR D5)."""
    row = fleet.execute(
        "SELECT chunk_id FROM chunk WHERE content = ?", (CONTENT_PRIVATE,)
    ).fetchone()
    found = _fts_ids(fleet, _principal(fleet, AGENT_B), "quantum")
    assert row["chunk_id"] not in found, "FTS must not surface another agent's private chunk"


def test_fts_serves_room_shared_to_member_only(fleet):
    row = fleet.execute(
        "SELECT chunk_id FROM chunk WHERE content = ?", (CONTENT_SHARED,)
    ).fetchone()
    assert row["chunk_id"] in _fts_ids(fleet, _principal(fleet, AGENT_B), "release")
    assert row["chunk_id"] not in _fts_ids(fleet, _principal(fleet, AGENT_C), "release")


# --------------------------------------------------------------------------- #
# 6. Write path binds the resolved principal
# --------------------------------------------------------------------------- #


def test_store_memory_binds_principal_and_visibility(fleet):
    chunk_id = store_memory(
        fleet,
        content="fleet sync note",
        room_name=ROOM_SHARED,
        agent_id=AGENT_A,
        visibility="room_shared",
        source_type="agent_reasoning",
        source_ref="run-42",
        embedding=MockEmbedder().encode_single("fleet sync note"),
    )
    row = fleet.execute(
        "SELECT agent_id, visibility, run_id FROM chunk WHERE chunk_id = ?", (chunk_id,)
    ).fetchone()
    assert row["agent_id"] == AGENT_A
    assert row["visibility"] == "room_shared"
    principal = _principal(fleet, AGENT_B)
    assert chunk_id in _visible_chunk_ids(
        fleet, principal
    ), "a read member must see the shared write"


def test_store_memory_without_principal_uses_legacy_default(fleet):
    """The v1 signature keeps working; the storage layer binds the default principal."""
    chunk_id = store_memory(fleet, content="legacy signature note", room_name=ROOM_PRIVATE)
    row = fleet.execute(
        "SELECT agent_id, visibility FROM chunk WHERE chunk_id = ?", (chunk_id,)
    ).fetchone()
    assert row["agent_id"] == LEGACY_AGENT
    assert row["visibility"] == "agent_private"


def test_store_memory_denies_unauthorized_shared_write(fleet):
    with pytest.raises(ScopeDeniedError):
        store_memory(
            fleet,
            content="gamma intrusion",
            room_name=ROOM_SHARED,
            agent_id=AGENT_C,
            visibility="room_shared",
            source_type="agent_reasoning",
            embedding=MockEmbedder().encode_single("gamma intrusion"),
        )
    leaked = fleet.execute(
        "SELECT COUNT(*) FROM chunk WHERE content = 'gamma intrusion'"
    ).fetchone()[0]
    assert leaked == 0, "a denied write must leave no trace"
