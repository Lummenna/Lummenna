"""Edge-case tests for bi-temporal memory queries.

Bitemporal queries are how the agent answers "what did I believe then?" A wrong
answer here silently rewrites history, so these tests pin the boundary
conditions: open vs closed windows, the exact instant a change lands, missing
rows, and malformed cycles.
"""

import hashlib
import sqlite3

import pytest

from lummenna.data.schema import init_db
from lummenna.force.mnemonic.retrieval_temporal import (
    temporal_point_query,
    walk_supersession_chain,
)


@pytest.fixture
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    init_db(db)
    yield db
    db.close()


def _insert_room(conn, name):
    return conn.execute("INSERT INTO room (name) VALUES (?)", (name,)).lastrowid


def _insert_chunk(
    conn,
    room_id,
    content,
    valid_from,
    valid_to=None,
    superseded_by=None,
    vm_score=0.5,
):
    content_hash = hashlib.sha256(content.encode()).hexdigest()
    return conn.execute(
        """
        INSERT INTO chunk (room_id, content, content_hash, valid_from, valid_to,
                           superseded_by, vm_score)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (room_id, content, content_hash, valid_from, valid_to, superseded_by, vm_score),
    ).lastrowid


class TestWindowBoundaries:
    def test_as_of_before_valid_from_excludes_the_fact(self, conn):
        room = _insert_room(conn, "r")
        _insert_chunk(conn, room, "belief alpha", valid_from=1000)
        assert temporal_point_query(conn, ["alpha"], as_of_unix=999) == []

    def test_valid_from_boundary_is_inclusive(self, conn):
        room = _insert_room(conn, "r")
        _insert_chunk(conn, room, "belief alpha", valid_from=1000)
        hits = temporal_point_query(conn, ["alpha"], as_of_unix=1000)
        assert [h.content for h in hits] == ["belief alpha"]

    def test_valid_to_boundary_is_exclusive(self, conn):
        room = _insert_room(conn, "r")
        _insert_chunk(conn, room, "belief alpha", valid_from=0, valid_to=1000)
        assert temporal_point_query(conn, ["alpha"], as_of_unix=1000) == []
        assert len(temporal_point_query(conn, ["alpha"], as_of_unix=999)) == 1

    def test_open_window_is_valid_at_any_later_point(self, conn):
        room = _insert_room(conn, "r")
        _insert_chunk(conn, room, "belief alpha", valid_from=0)
        for as_of in (1, 10**6, 10**12):
            assert len(temporal_point_query(conn, ["alpha"], as_of_unix=as_of)) == 1

    def test_default_excludes_superseded_versions(self, conn):
        room = _insert_room(conn, "r")
        _insert_chunk(conn, room, "belief alpha v1", valid_from=0, valid_to=500)
        _insert_chunk(conn, room, "belief alpha v2", valid_from=500)
        hits = temporal_point_query(conn, ["alpha"])
        assert [h.content for h in hits] == ["belief alpha v2"]

    def test_history_query_returns_the_version_valid_then(self, conn):
        room = _insert_room(conn, "r")
        _insert_chunk(conn, room, "budget alpha", valid_from=0, valid_to=1_000)
        _insert_chunk(conn, room, "budget beta", valid_from=1_000)
        old = temporal_point_query(conn, ["alpha"], as_of_unix=500)
        new = temporal_point_query(conn, ["beta"], as_of_unix=1_500)
        assert [h.content for h in old] == ["budget alpha"]
        assert [h.content for h in new] == ["budget beta"]

    def test_results_are_ordered_newest_first(self, conn):
        room = _insert_room(conn, "r")
        for i in range(5):
            _insert_chunk(conn, room, f"log entry {i}", valid_from=100 * i)
        hits = temporal_point_query(conn, ["log"])
        assert [h.valid_from for h in hits] == sorted(
            (h.valid_from for h in hits), reverse=True
        )


class TestKeywordMatching:
    def test_keywords_are_ored(self, conn):
        room = _insert_room(conn, "r")
        _insert_chunk(conn, room, "apples", valid_from=0)
        _insert_chunk(conn, room, "oranges", valid_from=0)
        hits = temporal_point_query(conn, ["apples", "oranges"])
        assert {h.content for h in hits} == {"apples", "oranges"}

    def test_empty_keyword_string_applies_no_filter(self, conn):
        room = _insert_room(conn, "r")
        _insert_chunk(conn, room, "anything", valid_from=0)
        # LIKE '%%' matches every row: an empty keyword is not a filter.
        assert len(temporal_point_query(conn, [""])) == 1

    def test_keyword_with_sql_wildcards_is_bound_as_data(self, conn):
        room = _insert_room(conn, "r")
        _insert_chunk(conn, room, "safe", valid_from=0)
        # A keyword that tries to break out of the LIKE pattern must not drop
        # rows or error; it simply matches nothing.
        assert temporal_point_query(conn, ["' OR 1=1 --"]) == []

    def test_no_match_returns_empty(self, conn):
        room = _insert_room(conn, "r")
        _insert_chunk(conn, room, "something", valid_from=0)
        assert temporal_point_query(conn, ["nothing-like-this"]) == []


class TestSupersessionWalking:
    def test_chain_is_followed_to_head(self, conn):
        room = _insert_room(conn, "r")
        a = _insert_chunk(conn, room, "v1", 1)
        b = _insert_chunk(conn, room, "v2", 2, superseded_by=None)
        conn.execute("UPDATE chunk SET superseded_by = ? WHERE chunk_id = ?", (b, a))
        chain = walk_supersession_chain(conn, a)
        assert [c.chunk_id for c in chain] == [a, b]
        assert [c.content for c in chain] == ["v1", "v2"]

    def test_chain_from_missing_chunk_is_empty(self, conn):
        assert walk_supersession_chain(conn, 424242) == []

    def test_self_referencing_chain_terminates(self, conn):
        room = _insert_room(conn, "r")
        a = _insert_chunk(conn, room, "loop", 1)
        conn.execute("UPDATE chunk SET superseded_by = ? WHERE chunk_id = ?", (a, a))
        chain = walk_supersession_chain(conn, a)
        assert [c.chunk_id for c in chain] == [a]

    def test_chain_reports_validity_fields(self, conn):
        room = _insert_room(conn, "r")
        a = _insert_chunk(conn, room, "v1", 1, valid_to=9)
        chain = walk_supersession_chain(conn, a)
        assert chain[0].valid_to == 9
        assert chain[0].superseded_by is None
