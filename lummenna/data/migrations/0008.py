"""Migration 0008 — agent principals and write-time scope binding (MA-1).

Implements ADR-0001 (docs/design/ADR-0001-multi-agent-scope-ladder.md): the
``agent`` principal table, ``room.owner_agent_id``, the ``room_membership``
coarse-grant table, and the write-time binding columns on ``chunk``
(``agent_id``/``run_id``/``on_behalf_of``/``visibility``) plus attribution
columns on ``provenance``.

Two halves:

1. **Additive** — create ``agent``/``room_membership``, backfill owners,
   memberships and bindings. Idempotent by construction.
2. **Rebuild of ``chunk``** — SQLite cannot add a ``NOT NULL`` column (nor a
   CHECK on one) in place, and write-time binding is the load-bearing
   constraint of this migration: a chunk with no author is unreadable by design.
   The table is therefore rebuilt with the 12-step ALTER-TABLE procedure
   (https://sqlite.org/lang_altertable.html#otheralter), the same precedent
   migration 0004 used: create, copy preserving ``chunk_id`` primary keys (so
   inbound FKs from ``provenance.provenance_root`` and ``feedback_log.chunk_id``
   stay valid), drop, rename, reindex, then re-sync the external-content FTS5
   index.

Backfill semantics keep the single-operator experience bit-identical: the
``default_agent`` sentinel is seeded, every existing room is owned by it, it
holds a write membership on each, and every pre-MA-1 chunk is attributed to it
with ``visibility='agent_private'`` — so 1.0.x's full-visibility answer for the
legacy corpus is preserved exactly.

Design authority: docs/design/ADR-0001.
"""

from __future__ import annotations

import sqlite3

from lummenna.scope import LEGACY_AGENT, ensure_scope_schema

#: The rebuilt ``chunk`` table, transcribed explicitly from the runtime DDL
#: produced by schema.sql + migrations 0002..0007 (verified against
#: ``sqlite_master`` on a live store rather than generated, because SQLite
#: reports expression defaults with and without their outer parens depending on
#: the path that created them). Only the MA-1 additions differ: the four binding
#: columns, with ``agent_id`` and ``visibility`` NOT NULL.
_CHUNK_REBUILD_DDL = """
CREATE TABLE chunk_ma1 (
    chunk_id        INTEGER PRIMARY KEY,
    locus_id        INTEGER REFERENCES locus(locus_id) ON DELETE SET NULL,
    room_id         INTEGER NOT NULL REFERENCES room(room_id) ON DELETE CASCADE,
    content         TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    created_at      INTEGER DEFAULT (unixepoch()),
    valid_from      INTEGER DEFAULT (unixepoch()),
    valid_to        INTEGER,
    superseded_by   INTEGER REFERENCES chunk(chunk_id),
    resolution      TEXT DEFAULT 'FP32' CHECK(resolution IN ('FP32','FP16','INT8','BINARY','RELEASED')),
    vm_score        REAL DEFAULT 0.5,
    vm_factors      BLOB,
    access_count    INTEGER DEFAULT 0,
    last_access_at  INTEGER,
    optical_level   INTEGER DEFAULT 0,
    encrypted       INTEGER DEFAULT 0,
    provenance_root INTEGER REFERENCES provenance(provenance_id),
    tenant_id TEXT DEFAULT 'default',
    agent_id      TEXT NOT NULL DEFAULT 'default_agent',
    run_id        TEXT,
    on_behalf_of  TEXT,
    visibility    TEXT NOT NULL DEFAULT 'agent_private'
                  CHECK (visibility IN ('agent_private','room_shared','tenant_shared'))
)
"""

#: Non-unique indexes on ``chunk`` as of migration 0007, recreated after the
#: rebuild, each paired with the columns it needs. The column set is checked
#: against the store so a truncated schema skips (rather than aborts on) an
#: index whose supporting column never existed.
_CHUNK_INDEXES_WITH_COLUMNS = (
    (
        "CREATE INDEX IF NOT EXISTS idx_chunk_locus ON chunk(locus_id, vm_score DESC)",
        ("locus_id", "vm_score"),
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_chunk_room ON chunk(room_id, created_at DESC)",
        ("room_id", "created_at"),
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_chunk_valid ON chunk(valid_from, valid_to) WHERE valid_to IS NULL",
        ("valid_from", "valid_to"),
    ),
    ("CREATE INDEX IF NOT EXISTS idx_chunk_hash ON chunk(content_hash)", ("content_hash",)),
    ("CREATE INDEX IF NOT EXISTS idx_chunk_tenant ON chunk(tenant_id)", ("tenant_id",)),
    ("CREATE INDEX IF NOT EXISTS idx_chunk_encrypted ON chunk(encrypted)", ("encrypted",)),
)


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    return any(row[1] == column for row in conn.execute(f"PRAGMA table_info({table})"))


#: The carried columns of the rebuild, in ``_CHUNK_REBUILD_DDL`` order.
#: ``agent_id``/``run_id``/``on_behalf_of``/``visibility`` are excluded: they are
#: always written with backfilled values (see ``_rebuild_copy_sql``), so they are
#: selected by expression, not by name, and listing them here would copy twice.
_CHUNK_COLUMNS = (
    "locus_id",
    "room_id",
    "content",
    "content_hash",
    "created_at",
    "valid_from",
    "valid_to",
    "superseded_by",
    "resolution",
    "vm_score",
    "vm_factors",
    "access_count",
    "last_access_at",
    "optical_level",
    "encrypted",
    "provenance_root",
    "tenant_id",
)


def _rebuild_copy_sql(conn: sqlite3.Connection) -> tuple[str, tuple[str, ...]]:
    """Build the INSERT..SELECT that copies ``chunk`` into the rebuilt table.

    The source column list is derived from ``PRAGMA table_info`` rather than
    transcribed, because a store may legitimately have walked only part of the
    chain (a hand-cut fixture, or a truncated test store whose ``chunk`` has
    only ``chunk_id/room_id/content/content_hash``). Those stores have no
    ``locus_id``, no ``vm_score`` and no ``encrypted`` to copy, and a hardcoded
    list would abort the whole migration on the first missing one — which is
    exactly what a defensive-by-construction migration must not do.
    """
    present = {row[1] for row in conn.execute("PRAGMA table_info(chunk)")}
    columns = [c for c in _CHUNK_COLUMNS if c in present]
    # agent_id / visibility are always written with a backfilled value; run_id /
    # on_behalf_of are carried when present (added by the ALTERs above), and
    # default to NULL via the rebuilt table's schema when the store never had
    # them.
    insert_columns = ["chunk_id"] + columns + ["agent_id", "visibility"]
    select_parts = (
        ["chunk_id"]
        + columns
        + [
            f"COALESCE(agent_id, '{LEGACY_AGENT}')",
            "COALESCE(visibility, 'agent_private')",
        ]
    )
    sql = (
        "INSERT INTO chunk_ma1 (" + ", ".join(insert_columns) + ")"  # nosec B608 — identifiers from PRAGMA
        " SELECT " + ", ".join(select_parts) + " FROM chunk"  # nosec B608 — column names, not caller text
    )
    return sql, tuple(insert_columns)


def run(conn: sqlite3.Connection) -> None:
    # The rebuild needs foreign keys off, and PRAGMA foreign_keys is a no-op
    # inside a transaction, so this migration manages its own boundaries (the
    # 0004 precedent).
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("BEGIN")
    try:
        # 1. Principals + memberships (additive, idempotent).
        ensure_scope_schema(conn)

        # 2. Room ownership.
        if not _has_column(conn, "room", "owner_agent_id"):
            conn.execute("ALTER TABLE room ADD COLUMN owner_agent_id REFERENCES agent(agent_id)")
        conn.execute(
            "UPDATE room SET owner_agent_id = ? WHERE owner_agent_id IS NULL", (LEGACY_AGENT,)
        )
        # Backfill memberships (idempotent): the owner holds write on its rooms.
        conn.execute(
            "INSERT OR IGNORE INTO room_membership (agent_id, room_id, permission)"
            " SELECT ?, room_id, 'write' FROM room",
            (LEGACY_AGENT,),
        )

        # 3. Write-time binding columns on chunk (added before the rebuild so the
        #    copy below can select them by name on a store already walked once).
        if not _has_column(conn, "chunk", "agent_id"):
            conn.execute("ALTER TABLE chunk ADD COLUMN agent_id TEXT")
        if not _has_column(conn, "chunk", "run_id"):
            conn.execute("ALTER TABLE chunk ADD COLUMN run_id TEXT")
        if not _has_column(conn, "chunk", "on_behalf_of"):
            conn.execute("ALTER TABLE chunk ADD COLUMN on_behalf_of TEXT")
        if not _has_column(conn, "chunk", "visibility"):
            conn.execute(
                "ALTER TABLE chunk ADD COLUMN visibility TEXT DEFAULT 'agent_private'"
                " CHECK (visibility IN ('agent_private','room_shared','tenant_shared'))"
            )

        # 4. Rebuild chunk to enforce NOT NULL on agent_id / visibility,
        #    preserving chunk_id values (inbound FKs) and every other column.
        conn.execute(_CHUNK_REBUILD_DDL)
        copy_sql, _columns = _rebuild_copy_sql(conn)
        present_chunk_columns = [row[1] for row in conn.execute("PRAGMA table_info(chunk)")]
        conn.execute(copy_sql)  # nosec B608 — column names from PRAGMA table_info, not caller data
        conn.execute("DROP TABLE chunk")
        conn.execute("ALTER TABLE chunk_ma1 RENAME TO chunk")
        for index_sql, index_columns in _CHUNK_INDEXES_WITH_COLUMNS:
            # Guarded the same way as the copy: an index built on a column this
            # store never had is skipped rather than aborting the migration.
            if all(c in present_chunk_columns for c in index_columns):
                conn.execute(index_sql)
        # chunk_fts is an external-content index kept in sync explicitly by the
        # write paths in this codebase, so the rename leaves it stale: re-sync.
        # A store may legitimately have been built without the virtual table
        # (a hand-made schema, or a truncated test fixture); only re-sync when
        # the bridge actually exists.
        fts = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'chunk_fts'"
        ).fetchone()
        if fts is not None:
            conn.execute("INSERT INTO chunk_fts(chunk_fts) VALUES('rebuild')")

        # 5. Provenance attribution (nullable; provenance rows gain agent context).
        # A store may have no provenance table at all (a hand-cut fixture); the
        # agent columns are added on the next full init/migrate pass.
        provenance_exists = (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'provenance'"
            ).fetchone()
            is not None
        )
        if provenance_exists:
            for column in ("agent_id", "run_id", "on_behalf_of"):
                if not _has_column(conn, "provenance", column):
                    conn.execute(f"ALTER TABLE provenance ADD COLUMN {column} TEXT")
            conn.execute(
                "UPDATE provenance SET agent_id = ? WHERE agent_id IS NULL", (LEGACY_AGENT,)
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_provenance_agent ON provenance(agent_id)")

        # 6. Ladder read indexes.
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chunk_agent ON chunk(agent_id)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_chunk_visibility ON chunk(room_id, visibility)"
        )

        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        conn.execute("PRAGMA foreign_keys = ON")
        raise

    violations = conn.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        conn.execute("PRAGMA foreign_keys = ON")
        raise sqlite3.IntegrityError(f"migration 0008 left dangling foreign keys: {violations!r}")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.commit()
