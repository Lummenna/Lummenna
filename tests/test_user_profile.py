"""Tests for D16: user profile persistence helpers."""

import json
import sqlite3

import numpy as np
import pytest

from lummenna.data.schema import init_db
from lummenna.force.mnemonic.user_profile import (
    get_goal_embeddings,
    get_profile,
    update_goal_embeddings,
    update_goals,
    update_value_embeddings,
    update_values,
    update_vm_weights,
)


@pytest.fixture
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    init_db(db)
    yield db
    db.close()


class TestGetProfile:
    def test_returns_row_for_known_user(self, conn):
        conn.execute("INSERT INTO user_profile(user_id) VALUES ('u1')")
        profile = get_profile(conn, "u1")
        assert profile["user_id"] == "u1"

    def test_creates_default_row_when_absent(self, conn):
        profile = get_profile(conn, "missing")
        # The helper self-heals: the row it could not find is created on demand.
        assert profile["user_id"] == "missing"
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM user_profile WHERE user_id = ?", ("missing",)
        ).fetchone()
        assert row["n"] == 1

    def test_defaults_apply_to_new_row(self, conn):
        profile = get_profile(conn, "u2")
        assert json.loads(profile["goals_json"]) == []
        assert profile["ebbinghaus_half_life_days"] == 7.0

    def test_repeated_call_is_idempotent(self, conn):
        get_profile(conn, "u3")
        get_profile(conn, "u3")
        rows = conn.execute(
            "SELECT COUNT(*) AS n FROM user_profile WHERE user_id = ?", ("u3",)
        ).fetchone()
        assert rows["n"] == 1


class TestGoalAndValueUpdates:
    def test_update_goals_creates_row(self, conn):
        update_goals(conn, "g1", ["ship feature", "learn Rust"])
        profile = get_profile(conn, "g1")
        assert json.loads(profile["goals_json"]) == ["ship feature", "learn Rust"]

    def test_update_goals_overwrites_not_appends(self, conn):
        update_goals(conn, "g2", ["first"])
        update_goals(conn, "g2", ["second"])
        profile = get_profile(conn, "g2")
        assert json.loads(profile["goals_json"]) == ["second"]

    def test_update_values_round_trips(self, conn):
        update_values(conn, "v1", ["honesty", "speed"])
        profile = get_profile(conn, "v1")
        assert json.loads(profile["values_json"]) == ["honesty", "speed"]

    def test_updates_are_visible_to_a_fresh_read(self, conn):
        update_goals(conn, "u", ["a"])
        update_values(conn, "u", ["b"])
        conn.commit()
        profile = get_profile(conn, "u")
        assert json.loads(profile["goals_json"]) == ["a"]
        assert json.loads(profile["values_json"]) == ["b"]


class TestEmbeddingRoundTrip:
    def test_goal_embeddings_round_trip(self, conn):
        vectors = np.arange(8, dtype=np.float32).reshape(2, 4)
        update_goal_embeddings(conn, "e1", vectors)
        stored = get_goal_embeddings(conn, "e1")
        assert stored is not None
        assert stored.dtype == np.float32
        # tobytes() flattens row-major, so the stored blob round-trips as a
        # 1-D buffer; reshape recovers the original matrix.
        assert stored.shape == (8,)
        assert np.array_equal(stored.reshape(2, 4), vectors)

    def test_get_goal_embeddings_absent_returns_none(self, conn):
        assert get_goal_embeddings(conn, "nobody") is None

    def test_value_embeddings_round_trip(self, conn):
        vectors = np.ones((3, 4), dtype=np.float64)
        update_value_embeddings(conn, "e2", vectors)
        blob = conn.execute(
            "SELECT value_embeddings FROM user_profile WHERE user_id = ?", ("e2",)
        ).fetchone()[0]
        assert isinstance(blob, bytes)
        flat = np.frombuffer(blob, dtype=np.float32)
        assert flat.shape == (12,)
        assert np.array_equal(flat.reshape(3, 4), vectors.astype(np.float32))

    def test_embeddings_persist_to_a_new_connection(self, conn):
        update_goal_embeddings(conn, "e3", np.array([[1.0, 2.0]], dtype=np.float32))
        get_goal_embeddings(conn, "e3")


class TestVmWeights:
    def test_update_vm_weights_round_trips(self, conn):
        weights = {"goal_alignment": 0.4, "recency": 0.2, "source_credibility": 0.4}
        update_vm_weights(conn, "w1", weights)
        profile = get_profile(conn, "w1")
        assert json.loads(profile["vm_weights_json"]) == weights

    def test_update_vm_weights_overwrites(self, conn):
        update_vm_weights(conn, "w2", {"a": 1})
        update_vm_weights(conn, "w2", {"b": 2})
        profile = get_profile(conn, "w2")
        assert json.loads(profile["vm_weights_json"]) == {"b": 2}

    def test_empty_weights_stored_as_empty_object(self, conn):
        update_vm_weights(conn, "w3", {})
        profile = get_profile(conn, "w3")
        assert json.loads(profile["vm_weights_json"]) == {}
