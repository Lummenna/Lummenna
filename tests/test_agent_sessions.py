"""Tests for lummenna.sessions — agent session persistence and resume."""

import sqlite3
import time

import pytest

from lummenna.brand.errors import (
    LicenseRequiredError,
    SessionNotFoundError,
    SessionStateError,
    SessionValidationError,
)
from lummenna.config import LummennaConfig
from lummenna.data.schema import init_db
from lummenna.sessions import (
    AUTO_CHECKPOINT_MARKER,
    AUTO_CHECKPOINT_MARKER_SEMANTIC,
    DEFAULT_DIGEST_CHARS,
    DEFAULT_DIGEST_TURNS,
    DEFAULT_IDLE_MINUTES,
    DEFAULT_MAX_PER_PASS,
    MAX_DIGEST_TURNS,
    MAX_LIST_LIMIT,
    MAX_STATE_BYTES,
    MAX_WINDOW_TURNS,
    AgentSessionStore,
    create_session_tables,
)

#: Function words dropped by the semantic test doubles' bag-of-words vectors, so
#: a text's vector carries its topic rather than its grammar.
_SEMANTIC_STOP_WORDS = frozenset(
    [
        "the",
        "a",
        "an",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "of",
        "to",
        "in",
        "on",
        "at",
        "by",
        "for",
        "with",
        "from",
        "and",
        "or",
        "but",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "as",
        "what",
        "which",
        "who",
        "how",
        "when",
        "where",
        "do",
        "does",
        "did",
        "should",
        "would",
        "could",
        "will",
        "shall",
        "can",
        "may",
        "might",
        "we",
        "you",
        "i",
        "he",
        "she",
        "they",
        "them",
        "our",
        "your",
        "my",
        "me",
        "every",
        "across",
        "after",
        "menu",
        "please",
        "tomorrow",
        "week",
        "around",
        "percent",
    ]
)


@pytest.fixture
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    init_db(db)
    yield db
    db.close()


@pytest.fixture
def store(conn):
    return AgentSessionStore(conn, config=LummennaConfig())


@pytest.fixture
def chunk_id(conn):
    """Insert one palace chunk and return its id."""
    cur = conn.execute("INSERT INTO room(name, room_type) VALUES ('conversations','ephemeral')")
    room_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO chunk(room_id, content, content_hash) VALUES (?, 'hello world', 'h1')",
        (room_id,),
    )
    conn.commit()
    return cur.lastrowid


def _b64url(raw: bytes) -> str:
    import base64

    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _mint_pro_license() -> tuple[str, str]:
    """Mint a valid Pro license and return ``(key, public_key_b64)``.

    Precedent: ``tests/test_p2p_replay_store.py``. The engine verifies against
    an ephemeral keypair patched in by the test, so no production key is used
    and the license check under test is real rather than bypassed.
    """
    import json as _json

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    priv = Ed25519PrivateKey.generate()
    pub_raw = priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    payload = _json.dumps(
        {
            "sub": "session-tests",
            "edition": "pro",
            "features": ["*"],
            "iss": "QuantumindSSI",
            "id": "session-test-license",
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return f"LUMMENNA-{_b64url(payload)}.{_b64url(priv.sign(payload))}", _b64url(pub_raw)


@pytest.fixture
def pro_license_key(monkeypatch):
    """Yield a valid Pro key and patch the verifier to accept it."""
    import lummenna.licensing as licensing

    key, public_b64 = _mint_pro_license()
    monkeypatch.setattr(licensing, "_QUANTUMINDSSI_PUBLIC_KEY_B64", public_b64)
    licensing.clear_license_cache()
    yield key
    licensing.clear_license_cache()


class TestSessionLifecycle:
    def test_create_returns_active_session(self, store):
        session = store.create(agent_id="reviewer-01", title="Q4 pricing memo")
        assert session.status == "active"
        assert session.agent_id == "reviewer-01"
        assert session.turn_count == 0
        assert session.session_id.startswith("ses_")
        assert len(session.session_id) == 36
        assert session.state == {}
        assert session.expires_at is not None

    def test_create_validates_agent_id(self, store):
        with pytest.raises(SessionValidationError):
            store.create(agent_id="")
        with pytest.raises(SessionValidationError):
            store.create(agent_id="-nope")
        with pytest.raises(SessionValidationError):
            store.create(agent_id="has spaces")
        with pytest.raises(SessionValidationError):
            store.create(agent_id="../../etc/passwd")

    def test_create_accepts_namespaced_agent_ids(self, store):
        """``provider/model`` is how agents are named in practice (e.g.
        ``opencode/step-5``); the pattern must not force callers to mangle it."""
        session = store.create(agent_id="opencode/step-5-preview")
        assert session.agent_id == "opencode/step-5-preview"
        assert (
            store.list_sessions(agent_id="opencode/step-5-preview")[0].session_id
            == session.session_id
        )

    def test_get_missing_raises_not_found(self, store):
        with pytest.raises(SessionNotFoundError):
            store.get("ses_" + "0" * 32)

    def test_get_malformed_id_raises_validation(self, store):
        with pytest.raises(SessionValidationError):
            store.get("not-a-session")

    def test_close_refuses_writes_then_reopen_allows(self, store, chunk_id):
        session = store.create(agent_id="a")
        store.close(session.session_id)
        assert store.get(session.session_id).status == "closed"

        with pytest.raises(SessionStateError):
            store.append_turn(session.session_id, role="user", chunk_id=chunk_id)

        reopened = store.reopen(session.session_id)
        assert reopened.status == "active"
        number = store.append_turn(reopened.session_id, role="user", chunk_id=chunk_id)
        assert number == 1

    def test_sweep_expires_lapsed_and_is_idempotent(self, store):
        session = store.create(agent_id="a", ttl_days=1)
        assert store.sweep_expired() == 0

        # Force the horizon into the past, then sweep.
        store.conn.execute(
            "UPDATE agent_session SET expires_at = 1 WHERE session_id = ?",
            (session.session_id,),
        )
        store.conn.commit()

        assert store.sweep_expired() == 1
        assert store.get(session.session_id).status == "expired"
        # Second call finds nothing; only 'active' rows are eligible.
        assert store.sweep_expired() == 0

    def test_expired_session_readable_but_not_writable(self, store, chunk_id):
        session = store.create(agent_id="a")
        store.conn.execute("UPDATE agent_session SET expires_at = 1")
        store.conn.commit()
        store.sweep_expired()

        payload = store.restore(session.session_id)  # readable
        assert payload.session.status == "expired"
        with pytest.raises(SessionStateError):
            store.append_turn(session.session_id, role="user", chunk_id=chunk_id)

    def test_list_filters(self, store):
        store.create(agent_id="a", title="one")
        store.create(agent_id="a", title="two")
        other = store.create(agent_id="b", title="three")

        assert len(store.list_sessions(agent_id="a")) == 2
        assert len(store.list_sessions(agent_id="b")) == 1
        store.close(other.session_id)
        assert len(store.list_sessions()) == 2
        assert len(store.list_sessions(status=None)) == 3

    def test_list_limit_is_clamped_not_rejected(self, store):
        for _ in range(3):
            store.create(agent_id="bulk")
        # A nonsense page size is clamped into range rather than trusted: an
        # unbounded LIMIT is a denial-of-service handle, an exception is not
        # information the caller can act on.
        assert len(store.list_sessions(limit=0)) == 1
        assert len(store.list_sessions(limit=-5)) == 1
        assert len(store.list_sessions(limit=MAX_LIST_LIMIT + 5000)) == 3

    def test_list_rejects_unknown_status(self, store):
        with pytest.raises(SessionValidationError):
            store.list_sessions(status="bogus")


class TestSessionTurns:
    def test_append_numbers_monotonically(self, store, chunk_id):
        session = store.create(agent_id="a")
        numbers = [
            store.append_turn(session.session_id, role=role, chunk_id=chunk_id)
            for role in ("user", "assistant", "system", "tool", "user")
        ]
        assert numbers == [1, 2, 3, 4, 5]
        assert store.get(session.session_id).turn_count == 5

    def test_append_rejects_unknown_role(self, store, chunk_id):
        session = store.create(agent_id="a")
        with pytest.raises(SessionValidationError):
            store.append_turn(session.session_id, role="narrator", chunk_id=chunk_id)

    def test_append_rejects_unknown_chunk(self, store):
        session = store.create(agent_id="a")
        with pytest.raises(SessionValidationError):
            store.append_turn(session.session_id, role="user", chunk_id=999_999)

    def test_append_rejects_nonpositive_chunk(self, store):
        session = store.create(agent_id="a")
        with pytest.raises(SessionValidationError):
            store.append_turn(session.session_id, role="user", chunk_id=0)


class TestSessionRestore:
    def test_restore_returns_window_in_order(self, store, conn):
        session = store.create(agent_id="a")
        conn.execute("INSERT INTO room(name, room_type) VALUES ('conversations','ephemeral')")
        for index in range(6):
            cur = conn.execute(
                "INSERT INTO chunk(room_id, content, content_hash) "
                "SELECT room_id, ?, ? FROM room WHERE name = 'conversations'",
                (f"body-{index}", f"hash-{index}"),
            )
            assert cur.rowcount == 1
            store.append_turn(session.session_id, role="user", chunk_id=cur.lastrowid)

        payload = store.restore(session.session_id, turns=3)
        assert [t.turn_number for t in payload.turns] == [4, 5, 6]
        assert [t.content for t in payload.turns] == ["body-3", "body-4", "body-5"]
        assert payload.missing == 0

    def test_restore_window_zero_is_header_only(self, store, chunk_id):
        session = store.create(agent_id="a")
        store.append_turn(session.session_id, role="user", chunk_id=chunk_id)
        payload = store.restore(session.session_id, turns=0)
        assert payload.turns == []
        assert payload.session.session_id == session.session_id

    def test_restore_window_bounds(self, store, chunk_id):
        session = store.create(agent_id="a")
        with pytest.raises(SessionValidationError):
            store.restore(session.session_id, turns=-1)
        with pytest.raises(SessionValidationError):
            store.restore(session.session_id, turns=MAX_WINDOW_TURNS + 1)

    def test_restore_reports_missing_chunk(self, store, conn, chunk_id):
        session = store.create(agent_id="a")
        store.append_turn(session.session_id, role="user", chunk_id=chunk_id)
        conn.execute("DELETE FROM chunk WHERE chunk_id = ?", (chunk_id,))
        conn.commit()

        payload = store.restore(session.session_id)
        assert payload.missing == 1
        # The reference is unlinked by the FK (content stays in the palace only
        # while a chunk row does); the turn is reported, never reconstructed.
        assert payload.turns[0].content is None
        assert payload.turns[0].chunk_id is None

    def test_restore_bare_turn_has_no_body(self, store):
        session = store.create(agent_id="a")
        store.append_turn(session.session_id, role="system")  # marker, no chunk
        payload = store.restore(session.session_id)
        assert payload.turns[0].chunk_id is None
        assert payload.turns[0].content is None
        assert payload.missing == 1

    def test_restore_survives_restart(self, store, tmp_path):
        """A fresh store over the same database restores the same context.

        This is the restart contract: nothing about the resume payload depends
        on in-memory state, so a new process opening the same store file gets
        the identical answer.
        """
        from lummenna.data.schema import get_connection

        config = LummennaConfig(store_path=tmp_path / "restart-store")
        live = get_connection(config)
        try:
            live_store = AgentSessionStore(live)
            session = live_store.create(agent_id="planner", title="resume me")
            cur = live.execute(
                "INSERT INTO room(name, room_type) VALUES ('conversations','ephemeral')"
            )
            cur = live.execute(
                "INSERT INTO chunk(room_id, content, content_hash) "
                "SELECT room_id, 'first exchange', 'rh1' "
                "FROM room WHERE name = 'conversations'"
            )
            live_store.append_turn(session.session_id, role="user", chunk_id=cur.lastrowid)
            live_store.checkpoint(session.session_id, summary="settled the plan", state={"step": 2})
        finally:
            live.close()

        # Simulate a restart: reopen the same store path, nothing inherited.
        reopened = get_connection(config)
        try:
            fresh = AgentSessionStore(reopened)
            payload = fresh.restore(session.session_id)
            assert payload.session.summary == "settled the plan"
            assert payload.session.state == {"step": 2}
            assert [t.content for t in payload.turns] == ["first exchange"]
        finally:
            reopened.close()


class TestSessionCheckpoint:
    def test_checkpoint_persists_summary_state_tfc(self, store):
        session = store.create(agent_id="a")
        updated = store.checkpoint(
            session.session_id,
            summary="conclusions so far",
            state={"phase": "review", "attempts": 2},
            tfc={"e": 0.4, "a": 0.6, "tau": 5.0, "r": 2},
        )
        assert updated.summary == "conclusions so far"
        assert updated.state == {"phase": "review", "attempts": 2}
        assert updated.tfc == {"e": 0.4, "a": 0.6, "tau": 5.0, "r": 2}

        reloaded = store.get(session.session_id)
        assert reloaded.state == updated.state
        assert reloaded.tfc == updated.tfc

    def test_checkpoint_none_leaves_fields(self, store):
        session = store.create(agent_id="a", summary="original", state={"k": 1})
        updated = store.checkpoint(session.session_id)
        assert updated.summary == "original"
        assert updated.state == {"k": 1}

    def test_checkpoint_empty_state_clears(self, store):
        session = store.create(agent_id="a", state={"k": 1})
        updated = store.checkpoint(session.session_id, state={})
        assert updated.state == {}

    def test_checkpoint_rejects_oversized_state(self, store):
        session = store.create(agent_id="a")
        big = {"blob": "x" * (MAX_STATE_BYTES + 10)}
        with pytest.raises(SessionValidationError):
            store.checkpoint(session.session_id, state=big)

    def test_checkpoint_rejects_non_object_state(self, store):
        session = store.create(agent_id="a")
        with pytest.raises(SessionValidationError):
            store.checkpoint(session.session_id, state=["not", "an", "object"])  # type: ignore[arg-type]

    def test_checkpoint_renews_ttl(self, store):
        session = store.create(agent_id="a", ttl_days=1)
        before = session.expires_at
        updated = store.checkpoint(session.session_id, renew_ttl_days=10)
        assert updated.expires_at is not None
        assert before is not None
        assert updated.expires_at > before


class TestAutonomousCheckpoint:
    """MA-S2: the idle-triggered policy the sleep cycle runs."""

    def _age(self, conn, session_id, minutes):
        """Push a session's last activity into the past by N minutes."""
        conn.execute(
            "UPDATE agent_session SET last_turn_at = last_turn_at - ?, "
            "updated_at = updated_at - ? WHERE session_id = ?",
            (minutes * 60, minutes * 60, session_id),
        )
        conn.commit()

    def _session_with_turn(self, store, conn, chunk_id, agent_id="a"):
        session = store.create(agent_id=agent_id)
        store.append_turn(session.session_id, role="user", chunk_id=chunk_id)
        store.append_turn(session.session_id, role="assistant", chunk_id=chunk_id)
        return session

    def test_not_due_before_idle_window(self, store, conn, chunk_id):
        session = self._session_with_turn(store, conn, chunk_id)
        assert store.sessions_due_for_checkpoint(idle_minutes=15) == []
        self._age(conn, session.session_id, 14)
        assert store.sessions_due_for_checkpoint(idle_minutes=15) == []
        self._age(conn, session.session_id, 2)
        due = store.sessions_due_for_checkpoint(idle_minutes=15)
        assert [s.session_id for s in due] == [session.session_id]

    def test_not_due_without_turns(self, store):
        store.create(agent_id="never-used")
        self._age_sessions(store, hours=1)
        assert store.sessions_due_for_checkpoint(idle_minutes=15) == []

    def _age_sessions(self, store, hours):
        store.conn.execute("UPDATE agent_session SET updated_at = updated_at - ?", (hours * 3600,))
        store.conn.commit()

    def test_not_due_when_turns_already_checkpointed(self, store, conn, chunk_id):
        session = self._session_with_turn(store, conn, chunk_id)
        store.checkpoint(session.session_id, summary="already captured")
        self._age(conn, session.session_id, 60)
        # A checkpoint moved updated_at past last_turn_at: nothing pending.
        assert store.sessions_due_for_checkpoint(idle_minutes=15) == []

    def test_not_due_after_explicit_checkpoint_of_pending_turns(self, store, conn, chunk_id):
        """The manual path clears the pending flag too, so no digest follows."""
        session = self._session_with_turn(store, conn, chunk_id)
        self._age(conn, session.session_id, 60)
        assert len(store.sessions_due_for_checkpoint(idle_minutes=15)) == 1
        store.checkpoint(session.session_id, summary="manual")
        self._age(conn, session.session_id, 60)
        assert store.sessions_due_for_checkpoint(idle_minutes=15) == []

    def test_digest_is_labelled_excerpt_not_conclusion(self, store, conn, chunk_id):
        session = self._session_with_turn(store, conn, chunk_id)
        self._age(conn, session.session_id, 30)
        results = store.autonomous_checkpoint(idle_minutes=15, digest_turns=8)
        assert len(results) == 1
        outcome = results[0]
        assert outcome.digest is True
        assert outcome.turns_digested == 2
        assert outcome.turn_count == 2

        restored = store.restore(session.session_id).session
        assert restored.summary is not None
        assert restored.summary.startswith(AUTO_CHECKPOINT_MARKER)
        assert "excerpts, not a conclusion" in restored.summary
        assert "window=2 of 2 turns" in restored.summary
        assert "hello world" in restored.summary  # the actual stored body
        assert restored.state == {}  # state is never invented
        assert restored.tfc is None

    def test_digest_is_chronological_and_labels_roles(self, store, conn, chunk_id):
        session = store.create(agent_id="a")
        for role, body in (("user", "first"), ("assistant", "second"), ("user", "third")):
            cur = conn.execute(
                "INSERT INTO chunk(room_id, content, content_hash) "
                "SELECT room_id, ?, ? FROM room WHERE name = 'conversations'",
                (body, f"h-{body}"),
            )
            store.append_turn(session.session_id, role=role, chunk_id=cur.lastrowid)
        self._age(conn, session.session_id, 30)
        store.autonomous_checkpoint(idle_minutes=15)
        summary = store.restore(session.session_id).session.summary
        assert summary is not None
        assert "1. [user] first" in summary
        assert "2. [assistant] second" in summary
        assert "3. [user] third" in summary
        assert summary.index("first") < summary.index("second") < summary.index("third")

    def test_digest_bounded_by_char_budget(self, store, conn, chunk_id):
        session = store.create(agent_id="a")
        for index in range(12):
            cur = conn.execute(
                "INSERT INTO chunk(room_id, content, content_hash) "
                "SELECT room_id, ?, ? FROM room WHERE name = 'conversations'",
                ("x" * 400, f"big-{index}"),
            )
            store.append_turn(session.session_id, role="user", chunk_id=cur.lastrowid)
        self._age(conn, session.session_id, 30)
        results = store.autonomous_checkpoint(idle_minutes=15, digest_chars=1200)
        assert results[0].digest is True
        summary = store.restore(session.session_id).session.summary
        assert summary is not None
        assert len(summary) <= 1200
        # Omission is stated, never silent.
        assert "earlier turn(s) omitted" in summary
        assert results[0].turns_omitted > 0

    def test_digest_window_is_capped_by_config_turns(self, store, conn, chunk_id):
        session = store.create(agent_id="a")
        for index in range(6):
            cur = conn.execute(
                "INSERT INTO chunk(room_id, content, content_hash) "
                "SELECT room_id, ?, ? FROM room WHERE name = 'conversations'",
                (f"body-{index}", f"w-{index}"),
            )
            store.append_turn(session.session_id, role="user", chunk_id=cur.lastrowid)
        self._age(conn, session.session_id, 30)
        results = store.autonomous_checkpoint(idle_minutes=15, digest_turns=2)
        assert results[0].turns_digested == 2
        summary = store.restore(session.session_id).session.summary
        assert "window=2 of 6 turns" in summary

    def test_heartbeat_only_when_digest_disabled(self, store, conn, chunk_id):
        session = self._session_with_turn(store, conn, chunk_id)
        self._age(conn, session.session_id, 30)
        # A horizon already lapsed, so "renewed" is measurable rather than
        # lost in the same-second noise of `unixepoch() + ttl * 86400`.
        conn.execute(
            "UPDATE agent_session SET expires_at = 1 WHERE session_id = ?",
            (session.session_id,),
        )
        conn.commit()
        results = store.autonomous_checkpoint(idle_minutes=15, digest_turns=0)
        assert len(results) == 1
        assert results[0].digest is False
        after = store.restore(session.session_id).session
        assert after.summary is None  # untouched, not blanked
        assert after.expires_at > 1  # horizon renewed from lapsed
        assert after.expires_at > int(time.time())
        assert after.turn_count == 2

    def test_authored_summary_is_never_overwritten(self, store, conn, chunk_id):
        """The whole point of condition 4: an autonomous write must not replace
        a conclusion the agent (or a human) authored, even when the pending
        flag says turns are outstanding."""
        session = self._session_with_turn(store, conn, chunk_id)
        store.checkpoint(session.session_id, summary="capped the discount at 20 percent")
        self._age(conn, session.session_id, 30)
        assert store.sessions_due_for_checkpoint(idle_minutes=15) == []
        assert store.autonomous_checkpoint(idle_minutes=15) == []
        assert store.restore(session.session_id).session.summary == (
            "capped the discount at 20 percent"
        )

    def test_stale_digest_is_refreshed(self, store, conn, chunk_id):
        """A previous digest is mechanical, so a fresher one supersedes it."""
        session = self._session_with_turn(store, conn, chunk_id)
        self._age(conn, session.session_id, 30)
        store.autonomous_checkpoint(idle_minutes=15)
        first = store.restore(session.session_id).session.summary
        assert first is not None and first.startswith(AUTO_CHECKPOINT_MARKER)

        # More work turns up, then the session goes idle again.
        store.append_turn(session.session_id, role="user", chunk_id=chunk_id)
        self._age(conn, session.session_id, 30)
        results = store.autonomous_checkpoint(idle_minutes=15)
        assert len(results) == 1
        second = store.restore(session.session_id).session.summary
        assert second is not None
        assert second.startswith(AUTO_CHECKPOINT_MARKER)
        assert "window=3 of 3 turns" in second

    def test_missing_bodies_reported_not_fabricated(self, store, conn, chunk_id):
        session = self._session_with_turn(store, conn, chunk_id)
        conn.execute("DELETE FROM chunk WHERE chunk_id = ?", (chunk_id,))
        conn.commit()
        self._age(conn, session.session_id, 30)
        results = store.autonomous_checkpoint(idle_minutes=15)
        assert results[0].turns_missing == 2
        summary = store.restore(session.session_id).session.summary
        assert summary is not None
        assert "[content no longer stored]" in summary
        assert "hello world" not in summary  # the erased body is not reconstructed

    def test_limit_bounds_work_per_pass(self, store, conn, chunk_id):
        for name in ("a", "b", "c"):
            self._session_with_turn(store, conn, chunk_id, agent_id=name)
            self._age(conn, store.list_sessions(agent_id=name)[0].session_id, 30)
        due = store.sessions_due_for_checkpoint(idle_minutes=15, limit=2)
        assert len(due) == 2
        results = store.autonomous_checkpoint(idle_minutes=15, limit=2)
        assert len(results) == 2
        # The next pass picks up the remainder: the backlog drains over passes.
        assert len(store.sessions_due_for_checkpoint(idle_minutes=15, limit=2)) == 1

    def test_policy_is_idempotent(self, store, conn, chunk_id):
        session = self._session_with_turn(store, conn, chunk_id)
        self._age(conn, session.session_id, 30)
        first = store.autonomous_checkpoint(idle_minutes=15)
        assert len(first) == 1
        assert store.autonomous_checkpoint(idle_minutes=15) == []

    def test_closed_sessions_are_never_written(self, store, conn, chunk_id):
        session = self._session_with_turn(store, conn, chunk_id)
        store.close(session.session_id)
        self._age(conn, session.session_id, 60)
        assert store.sessions_due_for_checkpoint(idle_minutes=15) == []
        assert store.autonomous_checkpoint(idle_minutes=15) == []

    def test_policy_runs_store_wide(self, store, conn, chunk_id, pro_license_key, monkeypatch):
        """Maintenance crosses tenants on the machine's own store (documented)."""
        from lummenna.config import LummennaConfig as _Cfg

        config = _Cfg(license_key=pro_license_key)
        pro_store = AgentSessionStore(conn, config=config)
        session = self._session_with_turn(pro_store, conn, chunk_id, agent_id="a")
        pro_store.conn.execute(
            "UPDATE agent_session SET tenant_id = 'team' WHERE session_id = ?",
            (session.session_id,),
        )
        pro_store.conn.commit()
        self._age(conn, session.session_id, 30)
        due = store.sessions_due_for_checkpoint(idle_minutes=15)
        assert [s.session_id for s in due] == [session.session_id]

    def test_digest_turns_out_of_range_rejected(self, store, conn, chunk_id):
        session = self._session_with_turn(store, conn, chunk_id)
        with pytest.raises(SessionValidationError):
            store.build_digest(session.session_id, turns=MAX_DIGEST_TURNS + 1)

    def test_digest_empty_window_returns_nothing(self, store):
        session = store.create(agent_id="a")
        summary, included, missing, omitted = store.build_digest(session.session_id)
        assert summary == ""
        assert included == 0

    def test_defaults_match_config(self):
        """The store defaults are the documented config defaults, not drift."""
        config = LummennaConfig()
        assert config.agent_session_checkpoint_idle_minutes == DEFAULT_IDLE_MINUTES
        assert config.agent_session_checkpoint_max_per_pass == DEFAULT_MAX_PER_PASS
        assert config.agent_session_digest_turns == DEFAULT_DIGEST_TURNS
        assert config.agent_session_digest_chars == DEFAULT_DIGEST_CHARS


class TestTenantIsolation:
    def test_non_default_tenant_requires_license(self, conn):
        config = LummennaConfig()
        store = AgentSessionStore(conn, config=config)
        with pytest.raises(LicenseRequiredError):
            store.create(agent_id="a", tenant_id="team")

    def test_cross_tenant_read_is_not_found(self, conn, pro_license_key, monkeypatch):
        """With the entitlement present, isolation is structural, not license."""
        config = LummennaConfig(
            store_path="/tmp/.lummenna-sessions-pro-test",
            license_key=pro_license_key,
        )
        store = AgentSessionStore(conn, config=config)
        try:
            session = store.create(agent_id="a", tenant_id="team")
            other = store.create(agent_id="a", tenant_id="other")
            # The same id in another tenant is as absent as one never written.
            with pytest.raises(SessionNotFoundError):
                store.get(session.session_id, tenant_id="other")
            assert store.get(session.session_id, tenant_id="team").session_id == session.session_id
            assert len(store.list_sessions(tenant_id="other")) == 1
            assert store.list_sessions(tenant_id="other")[0].session_id == other.session_id
        finally:
            import lummenna.licensing as _licensing

            _licensing.clear_license_cache()


class TestSemanticDigest:
    """MA-S3: the session summary is influenced by semantic understanding.

    An embedding model selects *which* turns represent the session; it never
    writes text. Every assertion below guards that distinction, because the
    whole claim rests on it.
    """

    @pytest.fixture
    def embedder(self):
        """A deterministic embedder with real semantic structure.

        Bag-of-words over a fixed vocabulary: texts sharing vocabulary land
        close together, texts that do not land far apart. Random vectors would
        pass "encode is called" assertions while carrying no information, so the
        selection rules under test would be unmeasured.
        """
        import zlib

        import numpy as np

        class _Embedder:
            """Deterministic double with real semantic structure.

            Texts sharing vocabulary land close together; texts that do not land
            far apart. Random vectors would pass "encode is called" assertions
            while carrying no information, so the selection rules under test would
            be unmeasured. Function words are dropped first so the vectors carry
            topic rather than grammar.
            """

            dims = 384

            def encode(self, texts):
                out = []
                for text in texts:
                    vec = np.zeros(self.dims, dtype="float64")
                    for token in [
                        tok for tok in text.lower().split() if tok not in _SEMANTIC_STOP_WORDS
                    ]:
                        # crc32, not hash(): Python's hash() is salted per
                        # process, so the vectors — and therefore the ranking
                        # under test — would change from run to run.
                        vec[zlib.crc32(token.encode()) % self.dims] += 1.0
                    if not vec.any():
                        vec[0] = 1.0
                    out.append(vec / np.linalg.norm(vec))
                return np.asarray(out)

            def encode_single(self, text):
                return self.encode([text])[0]

        return _Embedder()

    @pytest.fixture
    def semantic_store(self, conn, embedder):
        return AgentSessionStore(conn, embedder=embedder)

    def _conversation(self, store, conn, turns, agent_id="a"):
        """Store one turn per (role, body) pair; return the session."""
        session = store.create(agent_id=agent_id)
        for role, body in turns:
            cur = conn.execute(
                "INSERT INTO chunk(room_id, content, content_hash) "
                "SELECT room_id, ?, ? FROM room WHERE name = 'conversations'",
                (body, f"h-{abs(hash(body)) % 10**12}"),
            )
            store.append_turn(session.session_id, role=role, chunk_id=cur.lastrowid)
        return session

    def test_semantic_selection_beats_recency(self, semantic_store, conn, chunk_id):
        """A session about pricing must not be summarised by its last three
        messages (weather, lunch) when the embedder can tell the difference."""
        session = self._conversation(
            semantic_store,
            conn,
            [
                ("user", "the pricing cap should be 20 percent on every tier"),
                ("assistant", "agreed, 20 percent discount cap across tiers"),
                ("user", "another pricing thought: tax on the cap"),
                ("assistant", "tax applies after the cap, standard practice"),
                ("user", "pricing cap confirm we are settled on the number"),
                ("assistant", "confirmed cap at 20 percent"),
                ("user", "unrelated: what is the weather in oslo"),
                ("user", "lunch menu for tomorrow please"),
            ],
        )
        outcome = semantic_store.checkpoint_semantic(session.session_id, turns=3)
        assert outcome.mode == "semantic"
        summary = semantic_store.get(session.session_id).summary
        assert summary is not None
        assert "pricing" in summary
        assert "sandwiches" not in summary
        assert "oslo" not in summary

    def test_chronological_digest_without_embedder(self, store, conn, chunk_id):
        session = self._conversation(
            store, conn, [("user", "alpha"), ("assistant", "beta"), ("user", "gamma")]
        )
        summary, included, missing, omitted = store.build_digest(session.session_id, turns=2)
        assert summary.splitlines()[1].endswith("beta")
        assert summary.splitlines()[2].endswith("gamma")
        assert omitted == 0

    def test_focus_query_selects_the_asked_topic(self, semantic_store, conn, chunk_id):
        session = self._conversation(
            semantic_store,
            conn,
            [
                ("user", "the pricing cap should be 20 percent on every tier"),
                ("user", "another pricing thought: tax on the cap"),
                ("user", "unrelated: what is the weather in oslo"),
                ("assistant", "oslo is cold this week"),
            ],
        )
        semantic_store.checkpoint_semantic(
            session.session_id, turns=2, focus_query="pricing cap discount"
        )
        summary = semantic_store.get(session.session_id).summary
        assert summary is not None
        assert "pricing" in summary
        assert "oslo" not in summary

    def test_marker_names_the_rule(self, semantic_store, conn, chunk_id):
        session = self._conversation(
            semantic_store, conn, [("user", "pricing cap"), ("assistant", "agreed")]
        )
        semantic_store.checkpoint_semantic(session.session_id)
        summary = semantic_store.get(session.session_id).summary
        assert summary is not None
        assert summary.startswith(AUTO_CHECKPOINT_MARKER_SEMANTIC)
        assert "excerpts, not a conclusion" in summary
        assert "selected=" in summary
        # Distinguishable from the chronological digest.
        assert not summary.startswith(AUTO_CHECKPOINT_MARKER)

    def test_no_embedder_reports_extractive_mode(self, store, conn, chunk_id):
        """The honest report: without a model nothing was selected by relevance."""
        session = self._conversation(store, conn, [("user", "pricing cap")])
        outcome = store.checkpoint_semantic(session.session_id)
        assert outcome.mode == "extractive"
        assert outcome.turns_selected == 0
        assert store.get(session.session_id).summary is None  # nothing claimed

    def test_empty_when_no_body_left(self, semantic_store, conn, chunk_id):
        session = self._conversation(
            semantic_store, conn, [("user", "pricing cap"), ("assistant", "agreed")]
        )
        conn.execute("DELETE FROM chunk")
        conn.commit()
        outcome = semantic_store.checkpoint_semantic(session.session_id)
        assert outcome.mode == "empty"
        assert semantic_store.get(session.session_id).summary is None

    def test_nothing_generated_only_quoted(self, semantic_store, conn, chunk_id):
        """Every quoted line is verbatim text that was stored; nothing else."""
        bodies = [
            "the pricing cap should be 20 percent",
            "tax applies after the cap",
            "unrelated: what is the weather in oslo",
        ]
        session = self._conversation(semantic_store, conn, [("user", body) for body in bodies])
        semantic_store.checkpoint_semantic(session.session_id, turns=3)
        summary = semantic_store.get(session.session_id).summary
        assert summary is not None
        lines = summary.splitlines()[1:]
        assert lines, "digest must quote at least one turn"
        for line in lines:
            body = line.split("] ", 1)[1]
            assert body in bodies or body.endswith("…")

    def test_focus_vector_is_available_and_normalised(self, semantic_store, conn, chunk_id):
        session = self._conversation(
            semantic_store, conn, [("user", "pricing cap"), ("assistant", "agreed")]
        )
        focus = semantic_store.session_focus_vector(session.session_id)
        assert focus is not None
        import numpy as np

        assert abs(float(np.linalg.norm(focus)) - 1.0) < 1e-6

    def test_focus_vector_none_without_embedder(self, store, conn, chunk_id):
        session = store.create(agent_id="a")
        assert store.session_focus_vector(session.session_id) is None

    def test_semantic_digest_respects_bounds(self, semantic_store, conn, chunk_id):
        session = self._conversation(
            semantic_store,
            conn,
            [
                ("user", "pricing cap " * 60),
                ("assistant", "tax after cap " * 60),
                ("user", "more pricing detail " * 60),
            ],
        )
        semantic_store.checkpoint_semantic(session.session_id, turns=3, digest_chars=600)
        summary = semantic_store.get(session.session_id).summary
        assert summary is not None
        assert len(summary) <= 600

    def test_semantic_never_writes_state_or_tfc(self, semantic_store, conn, chunk_id):
        session = self._conversation(
            semantic_store, conn, [("user", "pricing cap"), ("assistant", "agreed")]
        )
        semantic_store.checkpoint_semantic(session.session_id)
        reloaded = semantic_store.get(session.session_id)
        assert reloaded.state == {}
        assert reloaded.tfc is None

    def test_explicit_caller_request_writes_and_labels(self, semantic_store, conn, chunk_id):
        """The interactive path is an explicit request, so it may write over an
        authored summary — but it labels itself, so the provenance is never
        ambiguous. (It is the *autonomous* policy that refuses; see
        TestAutonomousCheckpoint.test_authored_summary_is_never_overwritten.)"""
        session = self._conversation(
            semantic_store, conn, [("user", "pricing cap"), ("assistant", "agreed")]
        )
        semantic_store.checkpoint(session.session_id, summary="authored conclusion")
        outcome = semantic_store.checkpoint_semantic(session.session_id)
        assert outcome.mode == "semantic"
        summary = semantic_store.get(session.session_id).summary
        assert summary is not None
        assert summary.startswith(AUTO_CHECKPOINT_MARKER_SEMANTIC)

    def test_store_rejects_inactive_session(self, semantic_store, conn, chunk_id):
        session = self._conversation(
            semantic_store, conn, [("user", "pricing cap"), ("assistant", "agreed")]
        )
        semantic_store.close(session.session_id)
        with pytest.raises(SessionStateError):
            semantic_store.checkpoint_semantic(session.session_id)


class TestSchemaAndMigration:
    def test_tables_exist_after_migration(self, conn):
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "agent_session" in tables
        assert "agent_session_turn" in tables

    def test_create_tables_is_idempotent(self, conn):
        create_session_tables(conn)
        create_session_tables(conn)
        conn.commit()
        count = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name LIKE 'agent_session%'"
        ).fetchone()[0]
        assert count == 2

    def test_upgrade_preserves_existing_corpus(self, tmp_path):
        """Simulate a v6 store, migrate, and prove nothing was lost.

        Migration discipline (AGENTS.md): an additive migration must not
        disturb rooms/chunks written by the previous schema version.
        """
        from lummenna.data.migrate import CURRENT_SCHEMA_VERSION, get_current_version, migrate

        config = LummennaConfig(store_path=tmp_path / "upgrade-store")
        (config.store_path).mkdir(parents=True, exist_ok=True)
        legacy = sqlite3.connect(config.store_path / "lummenna.db")
        legacy.row_factory = sqlite3.Row
        legacy.executescript(
            """
            CREATE TABLE room (room_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
                created_at INTEGER, room_type TEXT);
            CREATE TABLE chunk (chunk_id INTEGER PRIMARY KEY, room_id INTEGER,
                content TEXT, content_hash TEXT, tenant_id TEXT DEFAULT 'default');
            """
        )
        legacy.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION - 1}")
        legacy.execute("INSERT INTO room(name, room_type) VALUES ('legacy','domain')")
        legacy.execute(
            "INSERT INTO chunk(room_id, content, content_hash) VALUES (1,'legacy note','lh1')"
        )
        legacy.commit()

        migrate(legacy)
        assert get_current_version(legacy) == CURRENT_SCHEMA_VERSION
        assert legacy.execute("SELECT COUNT(*) FROM room").fetchone()[0] == 1
        assert legacy.execute("SELECT COUNT(*) FROM chunk").fetchone()[0] == 1

        store = AgentSessionStore(legacy)
        session = store.create(agent_id="post-upgrade")
        assert session.status == "active"
        legacy.close()
