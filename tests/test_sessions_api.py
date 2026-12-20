"""Tests for the agent-session REST endpoints (lummenna.api.server /v1/sessions)."""

import pytest
from fastapi.testclient import TestClient

from lummenna.api.server import app
from lummenna.config import LummennaConfig
from lummenna.controller import TwinForceController
from lummenna.conversation import ConversationMemory
from lummenna.data.schema import get_connection, init_db
from lummenna.force.contextual.embed import MockEmbedder

#: Function words dropped by the semantic test double's bag-of-words vectors,
#: so a text's vector carries its topic rather than its grammar.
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
def client(tmp_path):
    """TestClient with isolated filesystem state, mirroring test_api_server.py."""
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
    conn = get_connection(config)
    init_db(conn)
    embedder = MockEmbedder(dims=config.embedding_dims)

    from lummenna.api import server as server_mod

    tfc = TwinForceController(config=config)
    server_mod._state.clear()
    server_mod._state.update(
        {
            "config": config,
            "conn": conn,
            "pipeline": None,
            "conversation": ConversationMemory(
                config=config, conn=conn, tfc=tfc, embedder=embedder
            ),
            "tfc": tfc,
            "embedder": embedder,
            "embedding_model_available": False,
        }
    )

    from lummenna.data.pool import ConnectionPool
    from lummenna.search import SearchPipeline

    server_mod._state["pipeline"] = SearchPipeline(conn, config, tfc=tfc, embedder=embedder)
    server_mod._state["pool"] = ConnectionPool(config, size=2)

    with TestClient(app) as c:
        yield c

    pooled = server_mod._state.get("pool")
    if pooled is not None:
        pooled.close()
    conn.close()
    server_mod._state.clear()


@pytest.fixture
def chunk_id(client):
    """Store one chunk through the API and return its id."""
    resp = client.post("/v1/store", json={"content": "a stored body", "room": "notes"})
    assert resp.status_code == 200, resp.text
    return resp.json()["chunk_id"]


def _start(client, agent_id="api-agent", **extra):
    payload = {"agent_id": agent_id}
    payload.update(extra)
    resp = client.post("/v1/sessions", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestSessionEndpoints:
    def test_create_and_get(self, client):
        created = _start(client, title="api smoke")
        assert created["status"] == "active"
        assert created["agent_id"] == "api-agent"
        assert created["session_id"].startswith("ses_")

        fetched = client.get(f"/v1/sessions/{created['session_id']}")
        assert fetched.status_code == 200
        assert fetched.json()["title"] == "api smoke"
        assert fetched.json()["state"] == {}

    def test_create_rejects_bad_agent_id(self, client):
        resp = client.post("/v1/sessions", json={"agent_id": ""})
        assert resp.status_code == 422
        resp = client.post("/v1/sessions", json={"agent_id": "has spaces"})
        assert resp.status_code == 422

    def test_get_unknown_is_404_not_500(self, client):
        resp = client.get("/v1/sessions/ses_" + "0" * 32)
        assert resp.status_code == 404
        assert "detail" in resp.json()

    def test_get_malformed_id_is_422(self, client):
        resp = client.get("/v1/sessions/not-a-session")
        assert resp.status_code == 422

    def test_list_filters_and_totals(self, client):
        _start(client, agent_id="lister")
        _start(client, agent_id="lister")
        other = _start(client, agent_id="other")

        all_active = client.get("/v1/sessions")
        assert all_active.status_code == 200
        assert all_active.json()["total"] == 3

        scoped = client.get("/v1/sessions", params={"agent_id": "lister"})
        assert scoped.json()["total"] == 2

        client.post(f"/v1/sessions/{other['session_id']}/close")
        still_active = client.get("/v1/sessions")
        assert still_active.json()["total"] == 2
        closed = client.get("/v1/sessions", params={"status": "closed"})
        assert closed.json()["total"] == 1

    def test_list_limit_bounded(self, client):
        resp = client.get("/v1/sessions", params={"limit": 10_000})
        assert resp.status_code == 422

    def test_restore_round_trip(self, client):
        session = _start(client)
        turn = client.post(
            "/v1/turn",
            json={
                "user_msg": "what did we decide about pricing?",
                "assistant_msg": "we capped the discount at 20 percent",
                "session_id": session["session_id"],
            },
        )
        assert turn.status_code == 200, turn.text
        assert turn.json()["session_turn_count"] == 2

        client.post(
            f"/v1/sessions/{session['session_id']}/checkpoint",
            json={"summary": "pricing capped", "state": {"cap": 0.2}, "tfc": {"e": 0.4}},
        )

        restored = client.post(f"/v1/sessions/{session['session_id']}/restore")
        assert restored.status_code == 200
        body = restored.json()
        assert body["session"]["summary"] == "pricing capped"
        assert body["session"]["state"] == {"cap": 0.2}
        assert body["session"]["tfc"] == {"e": 0.4}
        assert [t["role"] for t in body["turns"]] == ["user", "assistant"]
        assert "pricing" in body["turns"][0]["content"]
        assert body["missing_turns"] == 0
        assert body["window"] == 2

    def test_restore_window_zero_is_header_only(self, client):
        session = _start(client)
        client.post(
            "/v1/turn",
            json={
                "user_msg": "hello",
                "assistant_msg": "hi",
                "session_id": session["session_id"],
            },
        )
        body = client.post(
            f"/v1/sessions/{session['session_id']}/restore", params={"turns": 0}
        ).json()
        assert body["turns"] == []
        assert body["session"]["turn_count"] == 2

    def test_restore_window_bounded(self, client):
        session = _start(client)
        resp = client.post(
            f"/v1/sessions/{session['session_id']}/restore", params={"turns": 10_000}
        )
        assert resp.status_code == 422

    def test_turn_with_unknown_session_is_404(self, client):
        resp = client.post(
            "/v1/turn",
            json={
                "user_msg": "hello",
                "assistant_msg": "hi",
                "session_id": "ses_" + "0" * 32,
            },
        )
        assert resp.status_code == 404

    def test_append_turn_requires_existing_chunk(self, client):
        session = _start(client)
        resp = client.post(
            f"/v1/sessions/{session['session_id']}/turns",
            json={"role": "user", "chunk_id": 999_999},
        )
        assert resp.status_code == 422

    def test_append_turn_rejects_unknown_role(self, client):
        session = _start(client)
        resp = client.post(
            f"/v1/sessions/{session['session_id']}/turns",
            json={"role": "narrator"},
        )
        assert resp.status_code == 422

    def test_append_turn_then_read_back(self, client):
        session = _start(client)
        stored = client.post(
            "/v1/store", json={"content": "remember the sabbath", "room": "notes"}
        ).json()
        appended = client.post(
            f"/v1/sessions/{session['session_id']}/turns",
            json={"role": "assistant", "chunk_id": stored["chunk_id"]},
        )
        assert appended.status_code == 200
        assert appended.json()["turn_number"] == 1

        body = client.post(f"/v1/sessions/{session['session_id']}/restore").json()
        assert body["turns"][0]["content"] == "remember the sabbath"
        assert body["turns"][0]["room"] == "notes"

    def test_close_then_write_is_409(self, client, chunk_id):
        session = _start(client)
        client.post(f"/v1/sessions/{session['session_id']}/close")
        resp = client.post(
            f"/v1/sessions/{session['session_id']}/turns",
            json={"role": "user", "chunk_id": chunk_id},
        )
        assert resp.status_code == 409
        reopened = client.post(f"/v1/sessions/{session['session_id']}/reopen")
        assert reopened.status_code == 200
        assert reopened.json()["status"] == "active"

    def test_checkpoint_rejects_oversized_state(self, client):
        session = _start(client)
        resp = client.post(
            f"/v1/sessions/{session['session_id']}/checkpoint",
            json={"state": {"blob": "x" * 70_000}},
        )
        assert resp.status_code == 422

    def test_sweep_reports_lapsed(self, client):
        _start(client, ttl_days=1)
        assert client.post("/v1/sessions/sweep").json()["swept"] == 0
        # Move the horizon into the past, then sweep.
        from lummenna.api import server as server_mod

        conn = server_mod._state["conn"]
        conn.execute("UPDATE agent_session SET expires_at = 1")
        conn.commit()
        assert client.post("/v1/sessions/sweep").json()["swept"] == 1
        assert client.post("/v1/sessions/sweep").json()["swept"] == 0


class TestSemanticSummaryEndpoint:
    """POST /v1/sessions/{id}/summarize — semantic session summary."""

    def test_semantic_summary_selects_by_relevance(self, client, chunk_id, structured_embedder):
        session = _start(client)
        for body in (
            "the pricing cap should be 20 percent",
            "unrelated: what is the weather in oslo",
            "another pricing thought: tax on the cap",
        ):
            client.post(
                f"/v1/sessions/{session['session_id']}/turns",
                json={"role": "user", "chunk_id": _store_chunk(client, body)},
            )
        resp = client.post(
            f"/v1/sessions/{session['session_id']}/summarize",
            json={"semantic": True, "turns": 2, "query": "pricing cap"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["mode"] == "semantic"
        assert body["turns_selected"] >= 1
        assert body["summary"] is not None
        assert "pricing" in body["summary"]
        assert "oslo" not in body["summary"]

    def test_extractive_mode_reported_when_no_embedder(self, client, chunk_id):
        """semantic=False never claims a ranking it did not perform."""
        session = _start(client)
        resp = client.post(
            f"/v1/sessions/{session['session_id']}/summarize",
            json={"semantic": False},
        )
        assert resp.status_code == 200
        assert resp.json()["mode"] == "extractive"
        assert resp.json()["summary"] is None  # nothing claimed

    def test_summary_bounded_by_digest_chars(self, client, chunk_id):
        session = _start(client)
        for index in range(4):
            client.post(
                f"/v1/sessions/{session['session_id']}/turns",
                json={
                    "role": "user",
                    "chunk_id": _store_chunk(client, f"pricing detail {index} " * 40),
                },
            )
        resp = client.post(
            f"/v1/sessions/{session['session_id']}/summarize",
            json={"semantic": True, "turns": 4, "digest_chars": 1500},
        )
        assert resp.status_code == 200
        assert len(resp.json()["summary"]) <= 1500

    def test_unknown_session_is_404(self, client):
        resp = client.post("/v1/sessions/ses_" + "0" * 32 + "/summarize", json={})
        assert resp.status_code == 404

    def test_closed_session_is_409(self, client, chunk_id):
        session = _start(client)
        client.post(f"/v1/sessions/{session['session_id']}/close")
        resp = client.post(f"/v1/sessions/{session['session_id']}/summarize", json={})
        assert resp.status_code == 409

    def test_turns_bounded(self, client):
        session = _start(client)
        resp = client.post(f"/v1/sessions/{session['session_id']}/summarize", json={"turns": 500})
        assert resp.status_code == 422


@pytest.fixture
def structured_embedder():
    """A bag-of-words embedder: shared vocabulary lands close together.

    Installed into the server's resident embedder slot so the semantic endpoint
    ranks with a model that actually carries sentence semantics — the default
    hash-seeded MockEmbedder does not, and would make the assertion unmeasurable.
    """
    import zlib

    import numpy as np

    from lummenna.api import server as server_mod

    class _BagOfWords:
        # 384 is the store's documented dimensionality; /v1/store validates it,
        # so the double must honour the same contract as the real embedder.
        dims = 384

        def encode(self, texts):
            out = []
            for text in texts:
                vec = np.zeros(self.dims, dtype="float64")
                for token in [
                    tok for tok in text.lower().split() if tok not in _SEMANTIC_STOP_WORDS
                ]:
                    vec[zlib.crc32(token.encode()) % self.dims] += 1.0
                if not vec.any():
                    vec[0] = 1.0
                out.append(vec / np.linalg.norm(vec))
            return np.asarray(out)

        def encode_single(self, text):
            return self.encode([text])[0]

    original = server_mod._state.get("embedder")
    server_mod._state["embedder"] = _BagOfWords()
    yield _BagOfWords()
    server_mod._state["embedder"] = original


def _store_chunk(client, content, room="notes"):
    resp = client.post("/v1/store", json={"content": content, "room": room})
    assert resp.status_code == 200, resp.text
    return resp.json()["chunk_id"]
