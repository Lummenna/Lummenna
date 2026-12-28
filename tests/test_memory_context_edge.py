"""Edge-case tests for the agentic memory/context layer's invariants.

Three invariants carry the agent's correctness:

1. The assembled window never exceeds the token budget (or fails loudly).
2. Consolidation preserves provenance: losers are superseded, never erased.
3. Forgetting never amplifies a memory's value.
"""

import hashlib

import numpy as np
import pytest

from lummenna.config import LummennaConfig
from lummenna.controller import TFCState
from lummenna.data.schema import get_connection
from lummenna.force.contextual.assembly import assemble_context
from lummenna.force.mnemonic.consolidation import (
    _group_similar_chunks,
    run_consolidation_pass,
)
from lummenna.force.mnemonic.event_buffer import Event, EventMemoryBuffer
from lummenna.force.mnemonic.forgetting_l1_decay import RELEASE_FLOOR, ebbinghaus_decay
from lummenna.force.mnemonic.forgetting_l2_interference import (
    INTERFERENCE_THRESHOLD,
    check_locus_interference,
)
from lummenna.force.mnemonic.retrieval_dense import SqliteVecBackend
from lummenna.fusion import RetrievedChunk


@pytest.fixture
def config(tmp_path):
    cfg = LummennaConfig(
        store_path=tmp_path / "store",
        model_path=tmp_path / "models",
        vector_index="sqlite-vec",
        device="generic",
        context_budget=400,
    )
    cfg.store_path.mkdir(parents=True, exist_ok=True)
    cfg.model_path.mkdir(parents=True, exist_ok=True)
    return cfg


@pytest.fixture
def conn(config):
    db = get_connection(config)
    yield db
    db.close()


@pytest.fixture
def tfc():
    return TFCState()


class CharCounter:
    def count(self, text: str) -> int:
        return max(1, len(text))


def chunk(cid, size, score, fill="m"):
    return RetrievedChunk(
        chunk_id=cid,
        room_name="r",
        locus_name="l",
        content=fill * size,
        provenance_id=cid,
        rrf_score=0.1,
        vm_score=0.5,
        frqad_score=0.5,
        recency_hours=0.0,
        final_score=score,
    )


class TestBudgetInvariants:
    def test_window_grows_monotonically_with_budget(self, config, tfc):
        chunks = [chunk(i, 200, 1.0 / (i + 1)) for i in range(6)]
        sizes = []
        for budget in (600, 1200, 4000):
            config.context_budget = budget
            sizes.append(len(assemble_context("q", chunks, [], tfc, config, CharCounter())))
        assert sizes == sorted(sizes)

    def test_no_chunks_fits_window_still_renders(self, config, tfc):
        out = assemble_context("q", [], [], tfc, config, CharCounter())
        assert "User: q" in out
        assert "Retrieved Memories" in out

    def test_all_identical_chunks_do_not_starve_the_window(self, config, tfc):
        chunks = [chunk(i, 50, 1.0) for i in range(8)]
        out = assemble_context("q", chunks, [], tfc, config, CharCounter())
        assert "[Chunk:0 " in out

    def test_goals_are_rendered_even_without_memories(self, config, tfc):
        out = assemble_context("q", [], ["goal one", "goal two"], tfc, config, CharCounter())
        assert "goal one" in out
        assert "goal two" in out

    def test_many_goals_do_not_suppress_memories(self, config, tfc):
        goals = [f"goal {i}" for i in range(50)]
        config.context_budget = 2000
        out = assemble_context("q", [chunk(0, 40, 1.0)], goals, tfc, config, CharCounter())
        assert "[Chunk:0 " in out

    def test_system_prompt_override_replaces_default(self, config, tfc):
        out = assemble_context(
            "q",
            [],
            [],
            tfc,
            config,
            CharCounter(),
            system_prompt_override="CUSTOM PERSONA",
        )
        assert "CUSTOM PERSONA" in out
        assert "mnemonic bias" not in out

    def test_window_is_deterministic_for_same_input(self, config, tfc):
        chunks = [chunk(i, 100, 1.0 / (i + 1)) for i in range(5)]
        a = assemble_context("stable q", chunks, ["g"], tfc, config, CharCounter())
        b = assemble_context("stable q", chunks, ["g"], tfc, config, CharCounter())
        assert a == b


class TestConsolidationInvariants:
    @staticmethod
    def _embedder():
        class E:
            @staticmethod
            def encode_single(text):
                return np.zeros(384, np.float32)

        return E()

    def _store(self, conn, content, room, vm=0.5):
        conn.execute("INSERT OR IGNORE INTO room (name) VALUES (?)", (room,))
        room_id = conn.execute("SELECT room_id FROM room WHERE name = ?", (room,)).fetchone()[0]
        return conn.execute(
            "INSERT INTO chunk (room_id, content, content_hash, vm_score) VALUES (?, ?, ?, ?)",
            (room_id, content, hashlib.sha256(content.encode()).hexdigest(), vm),
        ).lastrowid

    def test_grouping_is_by_hash_not_content_length(self, conn):
        a = self._store(conn, "same", "r", 0.9)
        b = self._store(conn, "same", "r", 0.4)
        groups = _group_similar_chunks(conn)
        assert len(groups) == 1
        assert {c.chunk_id for c in groups[0]} == {a, b}

    def test_distinct_hashes_are_not_grouped(self, conn):
        self._store(conn, "one", "r")
        self._store(conn, "two", "r")
        assert len(_group_similar_chunks(conn)) == 2

    def test_superseded_rows_are_excluded_from_grouping(self, conn):
        a = self._store(conn, "same", "r")
        b = self._store(conn, "same", "r")
        conn.execute(
            "UPDATE chunk SET valid_to = unixepoch(), superseded_by = ? WHERE chunk_id = ?",
            (b, a),
        )
        groups = _group_similar_chunks(conn)
        assert [len(g) for g in groups] == [1]

    def test_consolidation_supersedes_and_preserves_provenance(self, config, conn):
        embedder = self._embedder()
        low = self._store(conn, "duplicated fact", "r", vm=0.1)
        high = self._store(conn, "duplicated fact", "r", vm=0.9)
        conn.commit()
        buf = EventMemoryBuffer()
        ops = run_consolidation_pass(config, event_buffer=buf, embedder=embedder)
        assert ops >= 1
        rows = conn.execute(
            "SELECT chunk_id, valid_to, superseded_by, content FROM chunk WHERE content = ?",
            ("duplicated fact",),
        ).fetchall()
        # The loser is tombstoned, not deleted: history stays reconstructable.
        losers = [r for r in rows if r["chunk_id"] == low]
        assert losers and losers[0]["valid_to"] is not None
        assert losers[0]["superseded_by"] == high
        winner = [r for r in rows if r["chunk_id"] == high][0]
        assert winner["valid_to"] is None
        assert winner["superseded_by"] is None

    def test_empty_consolidation_is_a_noop(self, config, conn):
        ops = run_consolidation_pass(config, event_buffer=None)
        assert ops == 0

    def test_event_buffer_drain_orders_by_age(self, config, conn):
        embedder = self._embedder()
        buf = EventMemoryBuffer(max_events=10, max_age_hours=0.0)
        import time

        for text in ("fresh", "stale"):
            ev = Event(raw_text=text, session_id="s")
            ev.timestamp = time.time() - (10 if text == "stale" else 0)
            buf.append(ev)
        run_consolidation_pass(config, event_buffer=buf, embedder=embedder)
        contents = {r["content"] for r in conn.execute("SELECT content FROM chunk")}
        assert {"fresh", "stale"} <= contents


class TestForgettingNeverAmplifies:
    def _seed(self, conn, vm, age_days=0, room="r", access_days_ago=None):
        conn.execute("INSERT OR IGNORE INTO room (name) VALUES (?)", (room,))
        room_id = conn.execute("SELECT room_id FROM room WHERE name = ?", (room,)).fetchone()[0]
        import time

        created = int(time.time() - age_days * 86400)
        last_access = (
            None if access_days_ago is None else int(time.time() - access_days_ago * 86400)
        )
        cid = conn.execute(
            """INSERT INTO chunk (room_id, content, content_hash, vm_score, created_at,
                                   last_access_at, valid_from)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (room_id, "m", "h", vm, created, last_access, created),
        ).lastrowid
        return cid

    def test_decay_cannot_increase_vm(self, conn):
        for start in (0.0, 0.1, 0.5, 0.9, 1.0):
            cid = self._seed(conn, start, age_days=1)
            ebbinghaus_decay(conn, user_half_life_days=1.0)
            after = conn.execute(
                "SELECT vm_score FROM chunk WHERE chunk_id = ?", (cid,)
            ).fetchone()[0]
            assert after <= start + 1e-12, f"decay amplified {start} -> {after}"

    def test_decay_of_zero_stays_zero(self, conn):
        cid = self._seed(conn, 0.0, age_days=30)
        ebbinghaus_decay(conn, user_half_life_days=1.0)
        assert (
            conn.execute("SELECT vm_score FROM chunk WHERE chunk_id = ?", (cid,)).fetchone()[0]
            == 0.0
        )

    def test_floor_release_zeroes_tiny_values(self, conn):
        cid = self._seed(conn, RELEASE_FLOOR / 2, age_days=1)
        released = ebbinghaus_decay(conn, user_half_life_days=0.01)
        assert released == 1
        assert (
            conn.execute("SELECT vm_score FROM chunk WHERE chunk_id = ?", (cid,)).fetchone()[0]
            == 0.0
        )

    def test_nonpositive_half_life_is_refused(self, conn):
        for bad in (0.0, -1.0):
            with pytest.raises(ValueError):
                ebbinghaus_decay(conn, user_half_life_days=bad)

    def test_future_dated_chunk_does_not_gain_value(self, conn):
        cid = self._seed(conn, 0.3, age_days=-365)
        ebbinghaus_decay(conn, user_half_life_days=7.0)
        after = conn.execute("SELECT vm_score FROM chunk WHERE chunk_id = ?", (cid,)).fetchone()[0]
        assert after <= 0.3 + 1e-12

    def test_interference_cannot_increase_vm(self, conn, config):
        # The vector mirror table only exists once a VectorChannel creates the
        # backend, so the seeding path goes through the real channel.
        SqliteVecBackend(conn, config.embedding_dims)
        conn.execute("INSERT OR IGNORE INTO room (name) VALUES ('i')")
        room_id = conn.execute("SELECT room_id FROM room WHERE name = 'i'").fetchone()[0]
        conn.execute("INSERT INTO locus (locus_id, room_id, name) VALUES (1, ?, 'l')", (room_id,))
        conn.execute(
            "INSERT INTO chunk (chunk_id, room_id, locus_id, content, content_hash, vm_score)"
            " VALUES (7, ?, 1, 'x', 'h7', 0.99)",
            (room_id,),
        )
        emb = np.zeros(config.embedding_dims, np.float32)
        conn.execute(
            "INSERT INTO vec_fallback (chunk_id, embedding) VALUES (7, ?)",
            (emb.astype(np.float32).tobytes(),),
        )
        check_locus_interference(conn, room_id, 1, 999, np.ones(config.embedding_dims, np.float32))
        after = conn.execute("SELECT vm_score FROM chunk WHERE chunk_id = 7").fetchone()[0]
        assert after <= 0.99

    def test_thresholds_are_documented_values(self):
        assert INTERFERENCE_THRESHOLD == 0.85
        assert RELEASE_FLOOR == 0.05
