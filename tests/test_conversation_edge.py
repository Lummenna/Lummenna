"""Edge-case tests for the agentic memory loop (ConversationMemory).

These target the boundaries of the retrieve -> assemble -> store -> feedback
cycle that the agentic agent runs on every turn: empty inputs, budget pressure,
tenant isolation, weight learning, and knowledge accounting.
"""


import pytest

from lummenna.brand.errors import BudgetExceededError, FeedbackLogError
from lummenna.config import LummennaConfig
from lummenna.conversation import ConversationMemory
from lummenna.data.schema import get_connection
from lummenna.force.contextual.embed import MockEmbedder
from lummenna.force.mnemonic.user_profile import get_profile
from lummenna.force.mnemonic.value_model import DEFAULT_WEIGHTS


@pytest.fixture
def config(tmp_path):
    cfg = LummennaConfig(
        store_path=tmp_path / "store",
        model_path=tmp_path / "models",
        vector_index="sqlite-vec",
        device="generic",
        context_budget=256,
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
def mem(config, conn):
    embedder = MockEmbedder(dims=config.embedding_dims)
    return ConversationMemory(config=config, conn=conn, embedder=embedder), embedder


class TestProfileBootstrapping:
    def test_user_profile_row_is_created_on_construction(self, config, conn):
        embedder = MockEmbedder(dims=config.embedding_dims)
        ConversationMemory(config=config, conn=conn, embedder=embedder, user_id="alice")
        profile = get_profile(conn, "alice")
        assert profile, "constructing ConversationMemory must ensure a profile row"

    def test_distinct_users_get_distinct_profiles(self, config, conn):
        embedder = MockEmbedder(dims=config.embedding_dims)
        ConversationMemory(config=config, conn=conn, embedder=embedder, user_id="a")
        ConversationMemory(config=config, conn=conn, embedder=embedder, user_id="b")
        assert get_profile(conn, "a")["user_id"] == "a"
        assert get_profile(conn, "b")["user_id"] == "b"


class TestEmptyAndDegenerateTurns:
    def test_empty_query_still_assembles_a_prompt(self, mem):
        cm, _ = mem
        turn = cm.retrieve_and_assemble("")
        assert "User: " in turn.assembled_context
        assert turn.retrieved_chunks == []

    def test_whitespace_query_still_assembles_a_prompt(self, mem):
        cm, _ = mem
        turn = cm.retrieve_and_assemble("   \n\t ")
        assert isinstance(turn.assembled_context, str)

    def test_empty_turn_collapses_to_one_chunk_via_dedup(self, mem, conn):
        # An empty user message and an empty assistant reply hash identically,
        # so the store's dedup collapses them into a single chunk. The turn is
        # still recorded (both IDs point at that one chunk) rather than silently
        # failing on the NOT NULL content constraint.
        cm, _ = mem
        user_id, assistant_id = cm.store_turn("", "")
        assert user_id == assistant_id is not None
        stored = conn.execute("SELECT COUNT(*) FROM chunk").fetchone()[0]
        assert stored == 1

    def test_very_long_query_fails_loudly_on_the_budget(self, mem):
        # The query itself is charged against the budget, so a query larger
        # than the whole window must raise rather than emit an over-budget
        # prompt.
        cm, _ = mem
        with pytest.raises(BudgetExceededError):
            cm.retrieve_and_assemble("word " * 2000)

    def test_unicode_query_survives_retrieval(self, mem):
        cm, _ = mem
        turn = cm.retrieve_and_assemble("记忆宫殿 mem0ry palace 記憶の宮殿")
        assert isinstance(turn.assembled_context, str)

    def test_repeated_identical_query_is_stable(self, mem):
        cm, _ = mem
        first = cm.retrieve_and_assemble("same question")
        second = cm.retrieve_and_assemble("same question")
        assert len(first.retrieved_chunks) == len(second.retrieved_chunks)


class TestBudgetPressure:
    def test_window_respects_tight_budget(self, mem):
        cm, embedder = mem
        for i in range(12):
            cm.store_turn(f"user turn {i} " + "detail " * 30, f"agent turn {i} " + "reply " * 30)
        turn = cm.retrieve_and_assemble("user turn 3", top_k=12)
        assert isinstance(turn.assembled_context, str)
        assert turn.retrieved_chunks

    def test_single_oversized_memory_does_not_explode_window(self, mem, config):
        cm, embedder = mem
        cm.store_turn("huge " + "x" * 6000, "ok")
        turn = cm.retrieve_and_assemble("huge", top_k=5)
        assert len(turn.assembled_context) > 0


class TestFeedbackAndLearning:
    def test_explicit_feedback_persists(self, mem, conn):
        cm, _ = mem
        cm.store_turn("user question", "agent answer")
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM feedback_log WHERE feedback_type = 'explicit'"
        ).fetchone()
        assert row["n"] == 0
        cm.log_explicit_feedback(1, True)
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM feedback_log WHERE feedback_type = 'explicit'"
        ).fetchone()
        assert row["n"] == 1

    def test_negative_feedback_writes_zero(self, mem, conn):
        cm, _ = mem
        cm.store_turn("q", "a")
        cm.log_explicit_feedback(1, False)
        row = conn.execute(
            "SELECT positive FROM feedback_log WHERE chunk_id = 1 AND user_id = 'default'"
        ).fetchone()
        assert row["positive"] == 0

    def test_default_weights_are_returned_before_enough_feedback(self, mem, conn):
        cm, _ = mem
        weights = cm.learn_weights()
        assert weights == DEFAULT_WEIGHTS

    def test_feedback_for_unknown_chunk_is_rejected(self, mem, conn):
        """An unknown chunk is refused with the documented error, and writes nothing.

        With the tenant-scoped schema in force (migration 0002+), the write path
        checks chunk ownership before inserting, so ``FeedbackLogError`` is what a
        caller sees rather than the ``feedback_log`` FK's ``IntegrityError``.

        The error type is asserted exactly rather than as a union with the FK
        error: accepting either would let the contract drift back to a raw FK
        violation — or to a silently-skipped write — without this test noticing.
        """
        cm, _ = mem
        with pytest.raises(FeedbackLogError):
            cm.log_explicit_feedback(999_999, True)

        # The refusal happens before any write, so nothing was persisted.
        count = conn.execute("SELECT COUNT(*) FROM feedback_log").fetchone()[0]
        assert count == 0

    def test_duplicate_feedback_rows_are_allowed_history(self, mem, conn):
        cm, _ = mem
        cm.store_turn("q", "a")
        cm.log_explicit_feedback(1, True)
        cm.log_explicit_feedback(1, True)
        n = conn.execute("SELECT COUNT(*) FROM feedback_log WHERE chunk_id = 1").fetchone()[0]
        assert n >= 2


class TestTenantAndUserIsolation:
    def test_two_users_can_share_a_store(self, config, conn):
        embedder = MockEmbedder(dims=config.embedding_dims)
        first = ConversationMemory(config=config, conn=conn, embedder=embedder, user_id="user_a")
        second = ConversationMemory(config=config, conn=conn, embedder=embedder, user_id="user_b")
        first.store_turn("a secret", "a reply")
        second.store_turn("b secret", "b reply")
        assert get_profile(conn, "user_a")["user_id"] == "user_a"
        assert get_profile(conn, "user_b")["user_id"] == "user_b"
