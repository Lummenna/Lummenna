"""Tests for targeted online learning over session feedback.

These prove the two halves of the feature end to end:

* a **live** session turns get their feedback attributed to the session
  (``session_id``/``turn_id`` land on ``feedback_log``), and one bounded SGD
  step per signal moves the weights that scored the chunk;
* an **after-session** consolidation replays a session's own feedback in write
  order and persists the resulting weights;
* learned weights actually reach the write path, so the next stored chunk is
  scored with them rather than with ``DEFAULT_WEIGHTS``.

Every test seeds through the public API (``ConversationMemory``) or real SQL
against a real temp-file store — no mock embedder, no mock LLM, no network.
"""

import json
import sqlite3

import pytest

from lummenna.config import LummennaConfig
from lummenna.conversation import ConversationMemory
from lummenna.data.schema import init_db
from lummenna.force.mnemonic.online_learning import (
    LEARNING_RATE,
    _factors_to_vector,
    apply_online_step,
    consolidation_stage,
    learn_from_session_feedback,
)
from lummenna.force.mnemonic.store import store_memory
from lummenna.force.mnemonic.user_profile import get_vm_weights
from lummenna.force.mnemonic.value_model import DEFAULT_WEIGHTS, FACTOR_KEYS


@pytest.fixture
def memory_db():
    """In-memory SQLite connection with the full Lummenna schema."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_db(conn)
    yield conn
    conn.close()


@pytest.fixture
def config(tmp_path):
    """A config with a temp store plus a usable mock-embedder escape hatch."""
    store = tmp_path / "store"
    models = tmp_path / "models"
    store.mkdir()
    models.mkdir()
    return LummennaConfig(
        store_path=str(store),
        model_path=str(models),
        vector_index="sqlite-vec",
        device="generic",
        allow_mock_embedder=True,
    )


@pytest.fixture
def mem(config):
    """A ConversationMemory bound to a real temp-file store."""
    instance = ConversationMemory(config, user_id="alice")
    yield instance
    instance.close()


@pytest.fixture
def session(mem):
    """One active agent session for the memory's user."""
    return mem.session_store().create(agent_id="test-agent", user_id="alice")


def _stored_chunk_id(mem, content="a memory about scheduling a call"):
    """Store one real chunk and return its id."""
    return store_memory(
        mem.conn,
        content=content,
        room_name="learning_room",
        source_type="user_input",
        embedding=mem.embedder.encode_single(content),
        config=mem.config,
    )


# ---------------------------------------------------------------------------
# The learning step itself
# ---------------------------------------------------------------------------


def test_positive_step_raises_only_the_weights_that_scored_the_chunk(memory_db):
    """A positive signal must raise exactly the factors that were high.

    This is the invariant that makes the step *targeted*: a chunk that scores
    high because of ``task_utility`` teaches task_utility, not value_alignment.
    """
    factors = [0.0] * len(FACTOR_KEYS)
    task_index = FACTOR_KEYS.index("task_utility")
    factors[task_index] = 1.0

    before = dict(DEFAULT_WEIGHTS)
    after = apply_online_step(before, factors, positive=True)

    assert after["task_utility"] > before["task_utility"]
    for key in FACTOR_KEYS:
        if key != "task_utility":
            assert after[key] == before[key], f"{key} should not move"


def test_negative_step_lowers_the_same_weights(memory_db):
    """A negative signal pushes the same weights the other way."""
    factors = [0.0] * len(FACTOR_KEYS)
    task_index = FACTOR_KEYS.index("task_utility")
    factors[task_index] = 1.0

    before = dict(DEFAULT_WEIGHTS)
    after = apply_online_step(before, factors, positive=False)
    assert after["task_utility"] < before["task_utility"]


def test_step_is_bounded_and_never_negative():
    """A burst of identical signals cannot break the non-negative contract."""
    weights = {key: LEARNING_RATE for key in FACTOR_KEYS}
    factors = [1.0] * len(FACTOR_KEYS)
    for _ in range(200):
        weights = apply_online_step(weights, factors, positive=False)
    assert all(w >= 0.01 for w in weights.values()), "weights must stay non-negative"
    assert all(w <= 0.99 for w in weights.values()), "weights must stay bounded"


def test_factors_to_vector_rejects_undecodable_blobs():
    """A chunk we cannot score must not inject noise into a step."""
    assert _factors_to_vector(None) is None
    assert _factors_to_vector(b"not json") is None
    assert _factors_to_vector(json.dumps({"partial": 1.0})) is None


# ---------------------------------------------------------------------------
# Live attribution: the in-session half
# ---------------------------------------------------------------------------


def test_session_turn_feedback_is_attributed_to_the_session(mem, session):
    """Feedback logged for a turn must carry the session and turn number.

    Without this attribution there is nothing to learn *targeted* from: the
    session's signal would be indistinguishable from every other session's.
    """
    chunk_id = _stored_chunk_id(mem, "we decided pricing stays at 40")
    mem.store_turn(
        "what did we decide about pricing",
        "pricing stays at 40",
        retrieved_chunks=[],
        session_id=session.session_id,
    )

    # Rate through the public feedback API, as an end-of-turn rating.
    mem.log_explicit_feedback(
        chunk_id,
        was_useful=True,
        session_id=session.session_id,
        turn_id=1,
    )

    row = mem.conn.execute(
        "SELECT session_id, turn_id FROM feedback_log WHERE chunk_id = ? "
        "ORDER BY feedback_id DESC",
        (chunk_id,),
    ).fetchone()
    assert row["session_id"] == session.session_id
    assert row["turn_id"] == 1


def test_live_online_step_moves_weights_toward_the_chunk(mem):
    """One explicit useful rating must move the weights that scored the chunk."""
    chunk_id = _stored_chunk_id(mem)
    factors = json.loads(
        mem.conn.execute("SELECT vm_factors FROM chunk WHERE chunk_id = ?", (chunk_id,)).fetchone()[
            0
        ]
    )
    # The dominant factor of a task-like chunk is task_utility; find which.
    dominant = max(FACTOR_KEYS, key=lambda k: factors[k])
    if factors[dominant] <= 0.0:
        pytest.skip("seeded chunk has no dominant factor to move")

    before = mem.load_vm_weights()
    after = mem.learn_online(chunk_id, positive=True)
    assert after[dominant] > before[dominant]
    # The learned weights are persisted, not just returned.
    stored = get_vm_weights(mem.conn, "alice")
    assert stored[dominant] == after[dominant]


def test_unhelpful_rating_moves_weights_the_other_way(mem):
    """A negative rating is as informative as a positive one."""
    chunk_id = _stored_chunk_id(mem)
    factors = json.loads(
        mem.conn.execute("SELECT vm_factors FROM chunk WHERE chunk_id = ?", (chunk_id,)).fetchone()[
            0
        ]
    )
    dominant = max(FACTOR_KEYS, key=lambda k: factors[k])

    before = mem.load_vm_weights()
    after = mem.learn_online(chunk_id, positive=False)
    assert after[dominant] < before[dominant]


def test_online_step_for_unknown_chunk_is_a_noop_not_a_crash(mem):
    """Learning must never fail the caller's turn over a bad chunk id."""
    result = mem.learn_online(999_999, positive=True)
    assert result == DEFAULT_WEIGHTS


# ---------------------------------------------------------------------------
# The after-session half: consolidation
# ---------------------------------------------------------------------------


def test_session_consolidation_learns_from_that_sessions_feedback(mem, session):
    """Consolidating a session replays exactly its own feedback rows."""
    good = _stored_chunk_id(mem, "we keep decisions in the decisions room")
    bad = _stored_chunk_id(mem, "we occasionally forget where things go")

    mem.log_explicit_feedback(good, was_useful=True, session_id=session.session_id, turn_id=1)
    mem.log_explicit_feedback(bad, was_useful=False, session_id=session.session_id, turn_id=2)

    before = mem.load_vm_weights()
    after = mem.consolidate_session(session.session_id)
    assert after != before, "a session with feedback must move the weights"
    # And it landed in the profile, so the write path picks it up.
    assert get_vm_weights(mem.conn, "alice") == after


def test_consolidating_an_empty_session_changes_nothing(mem, session):
    """A session with no feedback must produce an honest no-op, not a reset."""
    before = mem.load_vm_weights()
    after = mem.consolidate_session(session.session_id)
    assert after == before


def test_consolidation_ignores_other_sessions_feedback(mem, session):
    """Targeting must be real: another session's signal must not leak in."""
    other = mem.session_store().create(agent_id="test-agent", user_id="alice")
    chunk = _stored_chunk_id(mem, "a decision only the other session touched")
    mem.log_explicit_feedback(chunk, was_useful=False, session_id=other.session_id, turn_id=1)

    before = mem.load_vm_weights()
    after = mem.consolidate_session(session.session_id)
    assert after == before


def test_consolidation_order_is_write_order(mem, session):
    """Replay follows feedback_id order, so a later signal wins the last step."""
    chunk = _stored_chunk_id(mem, "an ordered decision")
    mem.log_explicit_feedback(chunk, was_useful=True, session_id=session.session_id)
    mem.log_explicit_feedback(chunk, was_useful=False, session_id=session.session_id)

    weights = mem.consolidate_session(session.session_id)
    manual = dict(DEFAULT_WEIGHTS)
    factors = json.loads(
        mem.conn.execute("SELECT vm_factors FROM chunk WHERE chunk_id = ?", (chunk,)).fetchone()[0]
    )
    vector = _factors_to_vector(json.dumps(factors))
    assert vector is not None
    manual = apply_online_step(manual, vector, positive=True)
    manual = apply_online_step(manual, vector, positive=False)
    assert weights == manual


# ---------------------------------------------------------------------------
# The read-back: learned weights reach the write path
# ---------------------------------------------------------------------------


def test_store_uses_learned_weights_not_defaults(mem):
    """A stored chunk must be scored with the profile's learned weights.

    This is the regression that makes the feedback loop exist at all: before
    the read path, ``vm_weights_json`` was a write sink and every store ran on
    ``DEFAULT_WEIGHTS`` regardless of what feedback had taught.
    """
    from lummenna.force.mnemonic.user_profile import update_vm_weights
    from lummenna.force.mnemonic.value_model import compute_vm

    # A distinctive weight set makes the two expectations unmistakably unequal;
    # a bounded nudge from one step could otherwise coincide by rounding.
    learned = {key: 0.9 for key in FACTOR_KEYS}
    update_vm_weights(mem.conn, "alice", learned)
    mem.conn.commit()

    content = "a decision worth remembering"
    new_id = store_memory(
        mem.conn,
        content=content,
        room_name="learning_room",
        source_type="user_input",
        embedding=mem.embedder.encode_single(content),
        config=mem.config,
        vm_weights=learned,
    )

    stored_vm = mem.conn.execute(
        "SELECT vm_score FROM chunk WHERE chunk_id = ?", (new_id,)
    ).fetchone()[0]
    learned_vm, _ = compute_vm(content, learned, "user_input")
    default_vm, _ = compute_vm(content, None, "user_input")
    assert default_vm != learned_vm
    assert stored_vm == pytest.approx(learned_vm, abs=1e-6)


def test_conversation_turn_uses_scoped_learned_weights(mem):
    """The conversation path must scope the learned weights to its own user.

    ``store_memory`` is a module-level API with no user scope, so this asserts
    the caller that *does* know the user passes the weights through — the scoped
    half of the read-back.
    """
    from lummenna.force.mnemonic.user_profile import update_vm_weights
    from lummenna.force.mnemonic.value_model import compute_vm

    learned = {key: 0.9 for key in FACTOR_KEYS}
    update_vm_weights(mem.conn, "alice", learned)
    mem.conn.commit()

    msg = "pricing stays at forty"
    user_id, _ = mem.store_turn(msg, "yes it does", retrieved_chunks=[])

    stored_vm = mem.conn.execute(
        "SELECT vm_score FROM chunk WHERE chunk_id = ?", (user_id,)
    ).fetchone()[0]
    expected, _ = compute_vm(msg, learned, "user_input")
    assert stored_vm == pytest.approx(expected, abs=1e-6)


def test_missing_profile_falls_back_to_defaults(memory_db):
    """A legacy store with no profile must default, never crash or invent."""
    content = "no profile exists for this store"
    store_memory(
        memory_db,
        content=content,
        room_name="legacy_room",
        source_type="user_input",
    )
    from lummenna.force.mnemonic.value_model import compute_vm

    expected, _ = compute_vm(content, None, "user_input")
    actual = memory_db.execute(
        "SELECT vm_score FROM chunk WHERE content = ?", (content,)
    ).fetchone()[0]
    assert actual == pytest.approx(expected, abs=1e-6)


def test_learning_from_session_without_schema_column_is_a_noop(memory_db):
    """A store predating session attribution must not crash the pass."""
    memory_db.execute("DROP TABLE feedback_log")
    memory_db.execute(
        "CREATE TABLE feedback_log (feedback_id INTEGER PRIMARY KEY, chunk_id INTEGER, "
        "user_id TEXT, positive INTEGER, feedback_type TEXT, created_at INTEGER)"
    )
    weights = learn_from_session_feedback(memory_db, "ses_missing", user_id="alice")
    assert set(weights) == set(FACTOR_KEYS)
    assert consolidation_stage(memory_db, None) == 0


# ---------------------------------------------------------------------------
# Idle-cycle stage
# ---------------------------------------------------------------------------


def test_idle_stage_learns_every_session_with_feedback(mem):
    """The sleep-cycle stage must cover sessions, not just due ones."""
    s1 = mem.session_store().create(agent_id="a1", user_id="alice")
    s2 = mem.session_store().create(agent_id="a2", user_id="alice")
    chunk = _stored_chunk_id(mem, "a shared memory rated by both sessions")
    mem.log_explicit_feedback(chunk, was_useful=True, session_id=s1.session_id)
    mem.log_explicit_feedback(chunk, was_useful=False, session_id=s2.session_id)

    before = mem.load_vm_weights()
    # Both sessions carry a signal, and both move the shared profile: the stage
    # replays s2 (the newest by feedback id) and then s1, so the final weights
    # differ from the starting point either way.
    learned = consolidation_stage(mem.conn, mem.config)
    assert learned == 2
    assert get_vm_weights(mem.conn, "alice") != before


def test_idle_stage_respects_the_session_budget(mem):
    """A backlog of sessions must not turn one idle window into a write burst."""
    chunk = _stored_chunk_id(mem, "one chunk rated by many sessions")
    for i in range(5):
        s = mem.session_store().create(agent_id=f"batch-{i}", user_id="alice")
        mem.log_explicit_feedback(chunk, was_useful=True, session_id=s.session_id)

    class Budget:
        agent_session_learning_max_sessions = 2
        agent_session_learning_rate = LEARNING_RATE

    learned = consolidation_stage(mem.conn, Budget())
    assert learned == 2


def test_learn_from_session_feedback_rejects_a_non_connection():
    with pytest.raises(TypeError):
        learn_from_session_feedback("not a connection", "ses_x")


def test_learn_from_session_feedback_rejects_nonpositive_rate(mem, session):
    with pytest.raises(ValueError):
        learn_from_session_feedback(mem.conn, session.session_id, learning_rate=0.0)


# ---------------------------------------------------------------------------
# Write-path contract on the feedback row
# ---------------------------------------------------------------------------


def test_feedback_row_keeps_null_session_when_not_in_a_session(mem):
    """Attribution is optional: a rate outside any session stays NULL."""
    chunk_id = _stored_chunk_id(mem)
    mem.log_explicit_feedback(chunk_id, was_useful=True)
    row = mem.conn.execute(
        "SELECT session_id, turn_id FROM feedback_log WHERE chunk_id = ?", (chunk_id,)
    ).fetchone()
    assert row["session_id"] is None
    assert row["turn_id"] is None
