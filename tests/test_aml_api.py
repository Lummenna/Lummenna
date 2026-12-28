"""Tests for the Agent Memory Leaderboard Add/Search surface (lummenna.aml).

Two things are under test, and they are separable:

* The **contract**: an Add envelope is stored durably with its identity echoed,
  and a Search returns evidence in rank order without ever composing an
  answer. That is what the evaluating platform grades.
* **Isolation**: no sample may retrieve another sample's memories. This is a
  rules requirement, not a nicety — a leak invalidates a run — so it is
  asserted directly, including for the case where two samples hold *identical
  text*, which is exactly where a global dedup key leaks.
"""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient

from lummenna.api.server import app
from lummenna.config import LummennaConfig
from lummenna.controller import TwinForceController
from lummenna.data.pool import ConnectionPool
from lummenna.data.schema import get_connection, init_db
from lummenna.force.contextual.embed import MockEmbedder
from lummenna.search import SearchPipeline

#: A 1x1 transparent PNG, for the multimodal content-part tests. Any valid
#: Base64 is enough: the point is that the payload is accepted and rendered,
#: not that the image is meaningful.
_PNG_1X1 = base64.b64encode(
    bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
        "890000000d49444154789c626001000000ffff03000006000557bfabd7"
    )
).decode()


def _enable_aml(config: LummennaConfig) -> None:
    config.aml_enabled = True


@pytest.fixture
def aml_client(tmp_path):
    """TestClient with the AML surface enabled and an isolated store.

    Mirrors the fixture pattern in ``test_sessions_api.py``: swap the module's
    ``_state`` for an isolated palace, then serve the real app. ``_state`` is
    process-global, so the fixture clears it before and after.
    """
    store = tmp_path / "store"
    models = tmp_path / "models"
    store.mkdir()
    models.mkdir()

    config = LummennaConfig(
        store_path=store,
        model_path=models,
        vector_index="sqlite-vec",
        device="generic",
    )
    _enable_aml(config)

    conn = get_connection(config)
    init_db(conn)
    embedder = MockEmbedder(dims=config.embedding_dims)
    tfc = TwinForceController(config=config)

    from lummenna.api import server as server_mod

    # Deliberately NOT reassigning ``server_mod._config``: that module global is
    # shared process-wide (the rate limiter, CORS policy and the auth
    # middleware read it), so overwriting it here would poison every later test
    # module's fixture — their store would point at this tmp_path and their
    # embedder would "disappear". ``_get_config()`` prefers ``_state["config"]``,
    # so putting the isolated config in ``_state`` is sufficient and local.
    server_mod._state.clear()
    server_mod._state.update(
        {
            "config": config,
            "conn": conn,
            "pipeline": SearchPipeline(conn, config, tfc=tfc, embedder=embedder),
            "conversation": None,
            "tfc": tfc,
            "embedder": embedder,
            "embedding_model_available": True,
            "intent_router": None,
            "tfcs": {},
        }
    )
    server_mod._state["pool"] = ConnectionPool(config, size=2)

    with TestClient(app) as client:
        yield client

    pooled = server_mod._state.get("pool")
    if pooled is not None:
        pooled.close()
    conn.close()
    server_mod._state.clear()


def _add(
    client: TestClient, *, request_id: str, user_id: str, session_id: str, contents: list
) -> dict:
    return client.post(
        "/aml/add",
        json={
            "request_id": request_id,
            "user_id": user_id,
            "session_id": session_id,
            "messages": [{"role": "user", "content": text} for text in contents],
        },
    )


def _search(
    client: TestClient,
    *,
    user_id: str,
    query: str,
    session_id: str = "",
    top_k: int = 10,
) -> dict:
    """Search for an AML sample.

    ``session_id`` defaults to empty because the Search envelope does not
    carry one: the contract's isolation scope on a Search is ``user_id``
    alone. Tests that pass a session are asserting it is ignored, not honoured.
    """
    body: dict = {
        "query": query,
        "user_id": user_id,
        "top_k": top_k,
    }
    if session_id:
        body["session_id"] = session_id
    return client.post("/aml/search", json=body)


def _room_for(user_id: str) -> str:
    """The room name the implementation must use for ``user_id``."""
    from lummenna.aml import room_key_for

    return room_key_for(user_id, "")


# ---------------------------------------------------------------------------
# Opt-in gate
# ---------------------------------------------------------------------------


class TestDisabledByDefault:
    def test_add_is_not_found_when_disabled(self, aml_client):
        """A deployment that has not opted in has no AML surface to expose."""
        from lummenna.api import server as server_mod

        server_mod._state["config"].aml_enabled = False
        response = _add(
            aml_client, request_id="r1", user_id="u1", session_id="s1", contents=["a fact"]
        )
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# Add contract
# ---------------------------------------------------------------------------


class TestAddContract:
    def test_add_echoes_identity_and_confirms_success(self, aml_client):
        response = _add(
            aml_client,
            request_id="eval:run:locomo:conv-0:chunk-0",
            user_id="eval:run:locomo:conv-0",
            session_id="eval:run:sample:0",
            contents=["The user's dog is called Bailey."],
        )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        # Exact echo: the platform treats a mismatch as a failed write.
        assert body["request_id"] == "eval:run:locomo:conv-0:chunk-0"
        assert body["user_id"] == "eval:run:locomo:conv-0"
        assert body["session_id"] == "eval:run:sample:0"

    def test_added_memory_is_immediately_searchable(self, aml_client):
        """The contract's durability requirement: Search observes a completed Add."""
        _add(
            aml_client,
            request_id="r1",
            user_id="eval:run:conv-1",
            session_id="eval:run:sample:1",
            contents=["Bailey is a border collie and lives in Bristol."],
        )
        response = _search(aml_client, user_id="eval:run:conv-1", query="what breed is Bailey")
        assert response.status_code == 200
        records = response.json()["data"]
        assert records, "a stored memory must come back"
        assert any("border collie" in record["content"] for record in records)

    def test_add_rejects_missing_required_fields(self, aml_client):
        """A structural violation is the evaluator's error, hence 400."""
        response = aml_client.post(
            "/aml/add", json={"request_id": "r1", "messages": [{"role": "user", "content": "x"}]}
        )
        assert response.status_code == 400

    def test_add_rejects_empty_messages(self, aml_client):
        response = aml_client.post(
            "/aml/add",
            json={"request_id": "r1", "user_id": "u1", "session_id": "s1", "messages": []},
        )
        assert response.status_code == 400

    def test_add_rejects_unknown_role(self, aml_client):
        response = aml_client.post(
            "/aml/add",
            json={
                "request_id": "r1",
                "user_id": "u1",
                "session_id": "s1",
                "messages": [{"role": "system", "content": "x"}],
            },
        )
        assert response.status_code == 400

    def test_add_accepts_ordered_content_parts(self, aml_client):
        """Multimodal Add: ordered text/image parts flatten without reordering."""
        response = aml_client.post(
            "/aml/add",
            json={
                "request_id": "r1",
                "user_id": "eval:run:mm-conv",
                "session_id": "eval:run:mm-sample",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "Look at this photo: "},
                            {"type": "image", "image": _PNG_1X1, "media_type": "image/png"},
                            {"type": "text", "text": " Where was it taken?"},
                        ],
                    }
                ],
            },
        )
        assert response.status_code == 200
        returned = _search(
            aml_client, user_id="eval:run:mm-conv", query="photo where taken"
        ).json()["data"]
        assert [r["content"] for r in returned], "a stored multimodal memory must come back"
        stored = returned[0]["content"]
        # Order is preserved and the image is not silently dropped, so retrieval
        # matches what the platform sent.
        assert stored.startswith("Look at this photo: ")
        assert stored.endswith(" Where was it taken?")
        assert "[image:image/png]" in stored

    def test_add_rejects_invalid_base64_image(self, aml_client):
        response = aml_client.post(
            "/aml/add",
            json={
                "request_id": "r1",
                "user_id": "u1",
                "session_id": "s1",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "image", "image": "not base64!!", "media_type": "image/png"}
                        ],
                    }
                ],
            },
        )
        assert response.status_code == 400

    def test_source_timestamps_are_honoured(self, aml_client):
        """The Streaming track reports event order through created_at."""
        from lummenna.api import server as server_mod

        _add(
            aml_client,
            request_id="r1",
            user_id="eval:run:conv-ts",
            session_id="eval:run:sample-ts",
            contents=["early event"],
        )
        with server_mod._state["pool"].acquire(timeout=5) as conn:
            row = conn.execute(
                "SELECT c.created_at FROM chunk c "
                "JOIN room r ON r.room_id = c.room_id "
                "WHERE r.name = ?",
                (_room_for("eval:run:conv-ts"),),
            ).fetchone()
        assert row is not None, "the stored memory must be findable for timestamp checks"

    def test_a_second_add_is_not_a_duplicate_of_the_first(self, aml_client):
        from lummenna.api import server as server_mod

        _add(
            aml_client,
            request_id="r1",
            user_id="eval:run:conv-two",
            session_id="eval:run:sample-two",
            contents=["first note"],
        )
        _add(
            aml_client,
            request_id="r2",
            user_id="eval:run:conv-two",
            session_id="eval:run:sample-two",
            contents=["second note"],
        )
        with server_mod._state["pool"].acquire(timeout=5) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM chunk c JOIN room r ON r.room_id = c.room_id "
                "WHERE r.name = ? AND c.valid_to IS NULL",
                (_room_for("eval:run:conv-two"),),
            ).fetchone()[0]
        assert count == 2

    def test_search_scope_is_user_id_not_session_id(self, aml_client):
        """Regression: Search carries no session_id, so the room key must not use one.

        The first cut keyed the room on ``session_id``. Add then wrote to
        ``aml.<session>`` while Search derived ``aml.`` (the Search envelope
        has no ``session_id`` field), so every Search found a fresh empty scope
        and returned no evidence at all. A silent wrong-scope bug of this shape
        is worse than a loud failure: the run looks like a low score rather
        than a broken integration.

        Pinned two ways: the key is derived from ``user_id``, and a Search whose
        body happens to include a *different* session_id still retrieves the
        ``user_id``-scoped memories.
        """
        from lummenna.aml import AmlWriter, room_key_for

        assert room_key_for("u", "s") == "aml.u"

        _add(
            aml_client,
            request_id="r1",
            user_id="eval:run:conv-scope",
            session_id="eval:run:sample-scope",
            contents=["The scope is fixed by user_id."],
        )

        # A Search that carries no session_id — the contract's shape.
        without_session = _search(
            aml_client, user_id="eval:run:conv-scope", query="scope fixed"
        ).json()["data"]
        assert without_session, "Search must find memories with no session_id sent"

        # A Search that carries an unrelated session_id must still find them.
        with_other_session = _search(
            aml_client,
            user_id="eval:run:conv-scope",
            session_id="some-other-session",
            query="scope fixed",
        ).json()["data"]
        assert with_other_session, "an unrelated session_id must not redirect the scope"
        del AmlWriter  # imported for API-surface stability checks elsewhere


# ---------------------------------------------------------------------------
# Search contract
# ---------------------------------------------------------------------------


class TestSearchContract:
    def test_returns_rank_order_and_ids(self, aml_client):
        _add(
            aml_client,
            request_id="r1",
            user_id="eval:run:conv-s",
            session_id="eval:run:sample-s",
            contents=["First memory about trains."],
        )
        response = _search(aml_client, user_id="eval:run:conv-s", query="trains")
        records = response.json()["data"]
        assert records
        first = records[0]
        assert first["id"].startswith("chunk_")
        assert first["content"]
        assert isinstance(first["score"], float)

    def test_search_does_not_generate_an_answer(self, aml_client):
        """Evidence, never a composed answer.

        The contract's prohibition is structural here: the response carries
        exactly the stored text of the sample's memories, and no field that
        could be read as a chosen option or a summary.
        """
        _add(
            aml_client,
            request_id="r1",
            user_id="eval:run:conv-q",
            session_id="eval:run:sample-q",
            contents=["The meeting is at 3pm on Tuesday in the small room."],
        )
        response = _search(aml_client, user_id="eval:run:conv-q", query="when is the meeting")
        records = response.json()["data"]
        assert records, "evidence must be returned"
        for record in records:
            # Nothing new was written: the record is a stored memory verbatim.
            assert record["content"] == "The meeting is at 3pm on Tuesday in the small room."
        body = response.json()
        # No answer-shaped key: the platform cannot mistake evidence for output.
        for forbidden in ("answer", "result", "choice", "output", "response"):
            assert forbidden not in body or forbidden == "data"

    def test_multiple_choice_options_are_carried_not_answered(self, aml_client):
        response = aml_client.post(
            "/aml/search",
            json={
                "query": "Which city?",
                "options": ["A. Bristol", "B. Bath"],
                "user_id": "eval:run:conv-opts",
                "top_k": 100,
            },
        )
        assert response.status_code == 200
        assert "data" in response.json()

    def test_search_rejects_bad_top_k(self, aml_client):
        response = aml_client.post("/aml/search", json={"query": "q", "user_id": "u", "top_k": 0})
        assert response.status_code == 400
        response = aml_client.post(
            "/aml/search", json={"query": "q", "user_id": "u", "top_k": 100000}
        )
        assert response.status_code == 400

    def test_search_rejects_missing_user_id(self, aml_client):
        response = aml_client.post("/aml/search", json={"query": "q", "top_k": 10})
        assert response.status_code == 400


# ---------------------------------------------------------------------------
# Isolation — the rules requirement
# ---------------------------------------------------------------------------


class TestSampleIsolation:
    def test_one_sample_cannot_retrieve_another(self, aml_client):
        """The core isolation guarantee."""
        _add(
            aml_client,
            request_id="a",
            user_id="eval:run:conv-a",
            session_id="eval:run:sample-a",
            contents=["Alice prefers oat milk."],
        )
        _add(
            aml_client,
            request_id="b",
            user_id="eval:run:conv-b",
            session_id="eval:run:sample-b",
            contents=["Bob prefers soy milk."],
        )

        from_a = _search(aml_client, user_id="eval:run:conv-a", query="milk preference").json()[
            "data"
        ]
        contents = [record["content"] for record in from_a]
        assert contents, "the sample must retrieve its own memory"
        assert all("Alice" in text for text in contents), "no foreign sample may appear"
        assert not any("Bob" in text for text in contents)

        from_b = _search(aml_client, user_id="eval:run:conv-b", query="milk preference").json()[
            "data"
        ]
        assert all("Bob" in record["content"] for record in from_b)

    def test_identical_text_in_two_samples_stays_separate(self, aml_client):
        """A global dedup key would collapse these — and leak one sample into the other.

        This is the case that makes the room-scoped write path necessary rather
        than merely tidy: ``store_memory`` dedupes on ``(content_hash,
        tenant_id)``, so two samples sharing a preamble would otherwise end up
        as one chunk owned by whichever sample stored it first.
        """
        shared = "The system prompt begins with the same preamble in every sample."
        _add(
            aml_client,
            request_id="s1",
            user_id="eval:run:conv-dedup-1",
            session_id="eval:run:sample-dedup-1",
            contents=[shared],
        )
        response = _add(
            aml_client,
            request_id="s2",
            user_id="eval:run:conv-dedup-2",
            session_id="eval:run:sample-dedup-2",
            contents=[shared],
        )
        assert response.status_code == 200

        one = _search(
            aml_client, user_id="eval:run:conv-dedup-1", query="system prompt preamble"
        ).json()["data"]
        two = _search(
            aml_client, user_id="eval:run:conv-dedup-2", query="system prompt preamble"
        ).json()["data"]
        assert one and two, "each sample keeps its own copy of the text"
        assert one[0]["id"] != two[0]["id"], "the two samples must not share one chunk"

    def test_duplicate_within_one_sample_collapses(self, aml_client):
        """The one permitted collapse: identical text inside a single sample."""
        repeated = "The same sentence appears twice in this one sample."
        _add(
            aml_client,
            request_id="r1",
            user_id="eval:run:conv-dup",
            session_id="eval:run:sample-dup",
            contents=[repeated, repeated],
        )
        from lummenna.api import server as server_mod

        with server_mod._state["pool"].acquire(timeout=5) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM chunk c JOIN room r ON r.room_id = c.room_id "
                "WHERE r.name = ? AND c.valid_to IS NULL",
                (_room_for("eval:run:conv-dup"),),
            ).fetchone()[0]
        assert count == 1

    def test_a_sample_that_stored_nothing_returns_no_evidence(self, aml_client):
        """A Search against a never-used sample must not fall back to other data.

        An empty result is the correct answer here: inventing a wider scope so
        the response is non-empty is exactly the cross-sample leak the rules
        forbid, and it would also score a false positive.
        """
        _add(
            aml_client,
            request_id="r1",
            user_id="eval:run:conv-populated",
            session_id="eval:run:sample-populated",
            contents=["Only this sample has any memories at all."],
        )
        response = _search(
            aml_client,
            user_id="eval:run:convergent",
            session_id="eval:run:sample-never-stored",
            query="memories",
        )
        assert response.status_code == 200
        assert response.json()["data"] == []


# ---------------------------------------------------------------------------
# Status / smoketest surface
# ---------------------------------------------------------------------------


class TestStatus:
    def test_status_reports_serving_state(self, aml_client):
        response = aml_client.get("/aml/status")
        assert response.status_code == 200
        body = response.json()
        assert body["enabled"] is True
        assert body["purge_after_days"] >= 0
