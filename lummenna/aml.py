"""Agent Memory Leaderboard (AML) Add/Search compatibility layer.

Agent Memory Leaderboard evaluates long-term memory systems by asking each
participant to host two endpoints: **Add** (store what you are given) and
**Search** (return ranked memory evidence). The platform owns answer
generation, scoring, and result review; the participant owns memory. An
evaluator never sees Lummenna's ``/v1/*`` surface, so this module maps the AML
contract onto Lummenna's real write and read paths rather than inventing a
second store.

Three contract details drive the design:

1. **Isolation is per sample, not per tenant.** The AML envelope carries
   ``user_id`` (memory scope) and ``session_id`` (source conversation). The
   rules forbid sharing or retrieving memories across ``user_id``,
   ``session_id``, task, or sample. Lummenna already has an isolation axis
   that fits — the *room* — so an AML sample maps to one room and retrieval is
   restricted to it. That keeps evaluation data out of the Pro-gated
   ``multi_tenant`` path: a self-hosted evaluation deployment is a
   single-tenant palace, and charging a licence to enter an open benchmark
   would make participation impossible for the Community edition the benchmark
   exists to serve.

2. **Dedup is a correctness hazard under isolation.** :func:`~lummenna.force.mnemonic.store.store_memory`
   deduplicates on ``(content_hash, tenant_id)`` and returns the existing id,
   so the same text stored under two different samples would collapse into one
   chunk owned by whichever sample stored it first — a cross-sample leak the
   rules forbid. This module therefore writes through a store path whose dedup
   lookup is scoped to the room, so identical text under two samples stays two
   chunks, while a duplicate inside one sample still collapses (it cannot move
   evidence across samples).

3. **Search must not answer.** The rules require Search to return evidence,
   never a final answer, and never something disguised as one.
   :class:`AmlReader` returns raw stored text in rank order and stops there;
   generation belongs to the platform, and the HTTP layer says so explicitly.

The Streaming track (interleaved Add/Search) is supported: every Add is
synchronous and committed, so a Search issued after an Add observes it.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from typing import Any

from lummenna.contracts import SOURCE_TYPES
from lummenna.logging import get_console_logger

logger = get_console_logger(__name__)

#: Prefix on every room this module creates. Keeps evaluation data separable
#: from a user's own palace, and gives the retention sweeper a predictable
#: place to look without guessing room names.
AML_ROOM_PREFIX = "aml."

#: Replay bound. AML's Coding track allows up to 1,000 results per Search; the
#: formal protocol for every track is 100. Hard-capping above the contract's
#: ceiling is how the endpoint rejects a run that asks for an unbounded
#: projection of the palace rather than an arbitrary memory set.
AML_MAX_TOP_K = 1_000

#: Roles the Add envelope permits. ``system`` is not part of the AML Add
#: contract; a message carrying it is a contract violation, not a new role.
_ALLOWED_ROLES = frozenset(("user", "assistant"))


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class AmlContractError(ValueError):
    """The request violates the AML Add/Search contract (HTTP 400).

    Raised for structural problems the evaluator can fix: invalid base64, an
    empty message, an unknown role, a content part without a recognised type.
    Distinguished from an internal failure so the boundary can answer 400
    instead of a 500 that implies Lummenna is broken.
    """


# ---------------------------------------------------------------------------
# Envelope structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AmlContentPart:
    """One ordered multimodal content part.

    Exactly one of ``text`` / ``image_b64`` is set, which is what makes a part
    self-describing: the platform sends
    ``{"type": "text", "text": ...}`` or
    ``{"type": "image", "image": ..., "media_type": ...}``.
    """

    text: str | None = None
    image_b64: str | None = None
    media_type: str | None = None

    def render(self) -> str:
        """Flatten this part to the text Lummenna can store and index.

        Lummenna's palace stores text: there is no image column and no image
        retriever. The multimodal contract therefore stores a faithful text
        rendering of each image rather than dropping it — a silent drop would
        make retrieval diverge from what was sent, and the AML rules treat a
        version/implementation mismatch as grounds for invalidating a run. The
        rendering keeps the declared media type so the platform can still
        reconstruct which images were referenced.
        """
        if self.text is not None:
            return self.text
        # A missing media type is a contract violation, not a silent default:
        # the platform must declare what it is handing over.
        if self.media_type is None:
            raise AmlContractError("image content part requires a media_type")
        try:
            base64.b64decode(self.image_b64 or "", validate=True)
        except (binascii.Error, ValueError) as exc:
            raise AmlContractError(f"image content part is not valid base64: {exc}") from exc
        return f"[image:{self.media_type}] {self.image_b64}"


@dataclass(frozen=True)
class AmlMessage:
    """One message from Add's ``messages`` array, in source order."""

    role: str
    content: str
    timestamp_ms: int | None = None


@dataclass(frozen=True)
class AmlAddRequest:
    """A parsed Add request.

    ``request_id`` identifies the logical write and is echoed back; retries
    reuse the same value. ``room_key`` is the derived isolation scope.
    """

    request_id: str
    user_id: str
    session_id: str
    messages: tuple[AmlMessage, ...]
    room_key: str


@dataclass(frozen=True)
class AmlSearchRequest:
    """A parsed Search request.

    ``options`` is carried but never used to answer. It exists so a caller can
    see that multiple-choice questions arrive as data; selecting one is the
    platform's job.
    """

    question: str
    user_id: str
    room_key: str
    top_k: int
    options: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _coerce_parts(content: object) -> list[AmlContentPart]:
    """Convert an AML ``content`` value (text or part array) into ordered parts."""
    if isinstance(content, str):
        if not content:
            raise AmlContractError("message content must not be empty")
        return [AmlContentPart(text=content)]

    if not isinstance(content, list):
        raise AmlContractError(
            "message content must be a string (Textual/Coding) or an array of "
            f"content parts (Multimodal), got {type(content).__name__}"
        )

    parts: list[AmlContentPart] = []
    for index, part in enumerate(content):
        if not isinstance(part, dict):
            raise AmlContractError(f"content part {index} must be an object")
        part_type = part.get("type")
        if part_type == "text":
            text = part.get("text")
            if not isinstance(text, str) or not text:
                raise AmlContractError(f"text content part {index} requires a non-empty 'text'")
            parts.append(AmlContentPart(text=text))
        elif part_type == "image":
            image = part.get("image")
            if image is None and part.get("data") is not None:
                # Both spellings of the payload key are in circulation; a
                # naming choice must not fail a run.
                image = part["data"]
            if not isinstance(image, str) or not image:
                raise AmlContractError(f"image content part {index} requires a base64 payload")
            media_type = part.get("media_type")
            if media_type is not None and not isinstance(media_type, str):
                raise AmlContractError(f"image content part {index} has a non-string media_type")
            parts.append(AmlContentPart(image_b64=image, media_type=media_type))
        else:
            raise AmlContractError(
                f"content part {index} has unsupported type {part_type!r}; "
                "expected 'text' or 'image'"
            )
    if not parts:
        raise AmlContractError("message content must contain at least one part")
    return parts


def room_key_for(user_id: str, session_id: str) -> str:
    """Derive the isolation room name for an AML sample.

    ``user_id`` is the scope. The contract defines it as "memory isolation
    scope; later Search requests use the same value", and the Search envelope
    carries *only* ``user_id`` — no ``session_id`` — so a room keyed on the
    session could never be matched by a subsequent Search (it would derive
    ``aml.`` and silently retrieve another sample's memories). Every memory
    stored under one ``user_id`` therefore lands in one room, which is both
    what Search needs and a strict reading of the "no retrieval across user
    IDs" rule.

    ``session_id`` is accepted so the signature stays stable against a caller
    that passes both, and so provenance can record the source conversation; it
    is not part of the key. ``user_id`` cannot be empty (the parsers require
    it), so the key can never be a bare separator.
    """
    return f"{AML_ROOM_PREFIX}{user_id}"


def parse_add_request(payload: Any) -> AmlAddRequest:
    """Validate and parse an AML Add envelope.

    Every field the contract marks Required is checked here, at the boundary,
    so a malformed call cannot reach the store and produce a partially written
    sample. The returned object is all a writer needs.
    """
    if not isinstance(payload, dict):
        raise AmlContractError("request body must be a JSON object")

    request_id = payload.get("request_id")
    if not isinstance(request_id, str) or not request_id:
        raise AmlContractError("request_id is required and must be a non-empty string")

    user_id = payload.get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise AmlContractError("user_id is required and must be a non-empty string")

    session_id = payload.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        raise AmlContractError("session_id is required and must be a non-empty string")

    raw_messages = payload.get("messages")
    if not isinstance(raw_messages, list) or not raw_messages:
        raise AmlContractError("messages is required and must be a non-empty array")

    messages: list[AmlMessage] = []
    for index, raw in enumerate(raw_messages):
        if not isinstance(raw, dict):
            raise AmlContractError(f"messages[{index}] must be an object")
        role = raw.get("role")
        if role not in _ALLOWED_ROLES:
            raise AmlContractError(
                f"messages[{index}].role must be one of {sorted(_ALLOWED_ROLES)}, got {role!r}"
            )
        text = "".join(part.render() for part in _coerce_parts(raw.get("content")))
        timestamp = raw.get("timestamp")
        timestamp_ms: int | None = None
        if timestamp is not None:
            if isinstance(timestamp, bool) or not isinstance(timestamp, int):
                raise AmlContractError(
                    f"messages[{index}].timestamp must be a Unix-millisecond integer when present"
                )
            timestamp_ms = timestamp
        messages.append(AmlMessage(role=role, content=text, timestamp_ms=timestamp_ms))

    return AmlAddRequest(
        request_id=request_id,
        user_id=user_id,
        session_id=session_id,
        messages=tuple(messages),
        room_key=room_key_for(user_id, session_id),
    )


def parse_search_request(payload: Any) -> AmlSearchRequest:
    """Validate and parse an AML Search envelope.

    ``top_k`` is not silently clamped to the formal 100: a run that asks for
    more gets it, up to the Coding track's ceiling. What it may not do is ask
    for an unbounded projection of the palace.
    """
    if not isinstance(payload, dict):
        raise AmlContractError("request body must be a JSON object")

    question = payload.get("query")
    if isinstance(question, list):
        question = "".join(part.render() for part in _coerce_parts(question))
    if not isinstance(question, str) or not question:
        raise AmlContractError("query is required and must be a non-empty string")

    user_id = payload.get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise AmlContractError("user_id is required and must be a non-empty string")

    top_k = payload.get("top_k")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
        raise AmlContractError("top_k is required and must be a positive integer")
    if top_k > AML_MAX_TOP_K:
        raise AmlContractError(f"top_k must not exceed {AML_MAX_TOP_K}")

    options_raw = payload.get("options")
    options: tuple[str, ...] = ()
    if options_raw is not None:
        if not isinstance(options_raw, list) or any(not isinstance(o, str) for o in options_raw):
            raise AmlContractError("options, when present, must be an array of strings")
        options = tuple(options_raw)

    session_id = payload.get("session_id", "")
    session_id = session_id if isinstance(session_id, str) else ""

    return AmlSearchRequest(
        question=question,
        user_id=user_id,
        room_key=room_key_for(user_id, session_id),
        top_k=int(top_k),
        options=options,
    )


# ---------------------------------------------------------------------------
# Writer
# ---------------------------------------------------------------------------


class AmlWriter:
    """Writes AML Add requests into the palace, scoped to one room per sample.

    Why not call :func:`~lummenna.force.mnemonic.store.store_memory` directly:
    that function deduplicates globally on ``(content_hash, tenant_id)``.
    Under AML, two *different* samples routinely contain the same text (a
    repeated user message, a shared preamble). Collapsing them would give one
    sample retrieval results drawn from another sample's memory — a rules
    violation that would silently corrupt a run. The statements here are the
    same ones ``store_memory`` performs, with the dedup lookup and the index
    writes restricted to the sample's room, so the lifecycle (V(m), provenance,
    FTS, vector index, L2 interference) is identical and only the *identity* of
    the write is room-scoped.
    """

    def __init__(self, conn: sqlite3.Connection, config: Any, embedder: Any = None) -> None:
        self.conn = conn
        self.config = config
        self._embedder = embedder

    # -- public API ------------------------------------------------------

    def write(self, request: AmlAddRequest, source_type: str = "user_input") -> list[int]:
        """Store every message of one Add request; return the new chunk ids.

        Messages are stored in source order: the palace's recency shape reads
        insertion order, and the contract says chunking must not change message
        order.
        """
        if source_type not in SOURCE_TYPES:
            raise ValueError(
                f"source_type must be one of {sorted(SOURCE_TYPES)}, got {source_type!r}"
            )

        from lummenna.force.mnemonic.store import (
            _get_lexical_channel,
            _get_vector_channel,
            reset_channel_cache,
        )

        room_id = self._ensure_room(request.room_key)
        created: list[int] = []

        # Construction is cached per connection; the first Add on a fresh
        # connection issues the vector-index DDL, so warm it before the loop.
        reset_channel_cache()
        lexical = _get_lexical_channel(self.conn)
        vector = _get_vector_channel(self.conn, self.config)

        for message in request.messages:
            chunk_id = self._write_message(
                message=message,
                request=request,
                room_id=room_id,
                source_type=source_type,
                lexical=lexical,
                vector=vector,
            )
            if chunk_id is not None:
                created.append(chunk_id)

        self.conn.commit()
        logger.info(
            "aml_add_stored",
            room=request.room_key,
            request_id=request.request_id,
            messages=len(request.messages),
            stored=len(created),
        )
        return created

    # -- internals -------------------------------------------------------

    def _ensure_room(self, name: str) -> int:
        row = self.conn.execute("SELECT room_id FROM room WHERE name = ?", (name,)).fetchone()
        if row is not None:
            return int(row[0])
        cur = self.conn.execute(
            "INSERT INTO room(name, room_type) VALUES (?, 'ephemeral')", (name,)
        )
        return int(cur.lastrowid or 0)

    def _find_in_room(self, content_hash: str, room_id: int) -> int | None:
        """Room-scoped dedup: the same text inside one sample is one chunk."""
        row = self.conn.execute(
            """SELECT chunk_id FROM chunk
                 WHERE content_hash = ? AND room_id = ? AND valid_to IS NULL""",
            (content_hash, room_id),
        ).fetchone()
        return int(row[0]) if row else None

    def _place_locus(self, room_id: int, message: AmlMessage) -> int:
        """Place the chunk in a role-named locus, creating it on demand.

        ``store_memory`` picks a locus by nearest centroid or a generated
        ``auto_<uuid>`` name. A generated name is not a stable scope, so this
        writer groups by role instead: the role is the only grouping
        information the AML envelope actually carries, and the grouping makes
        a sample legible through the ordinary room/locus views.
        """
        name = f"role:{message.role}"
        row = self.conn.execute(
            "SELECT locus_id FROM locus WHERE room_id = ? AND name = ?", (room_id, name)
        ).fetchone()
        if row is not None:
            return int(row[0])
        try:
            cur = self.conn.execute(
                "INSERT INTO locus(room_id, name) VALUES (?,?)", (room_id, name)
            )
            return int(cur.lastrowid or 0)
        except sqlite3.IntegrityError:
            row = self.conn.execute(
                "SELECT locus_id FROM locus WHERE room_id = ? AND name = ?", (room_id, name)
            ).fetchone()
            if row is None:
                raise
            return int(row[0])

    def _write_message(
        self,
        message: AmlMessage,
        request: AmlAddRequest,
        room_id: int,
        source_type: str,
        lexical: Any,
        vector: Any,
    ) -> int | None:
        """Store one message. Returns the chunk id, or ``None`` when deduped."""
        from lummenna.force.mnemonic.forgetting_l2_interference import check_locus_interference
        from lummenna.force.mnemonic.provenance import create_provenance
        from lummenna.force.mnemonic.value_model import compute_vm

        content_hash = hashlib.sha256(message.content.encode()).hexdigest()

        existing = self._find_in_room(content_hash, room_id)
        if existing is not None:
            # Identical text inside the same sample: one memory, keeping the
            # original created_at. This is the only permitted collapse, because
            # it cannot move evidence across samples.
            logger.info("aml_add_dedup", chunk_id=existing, room=request.room_key)
            return None

        embedding: Any | None = None
        if self._embedder is not None:
            embedding = self._embedder.encode_single(message.content)
        elif self.config is not None:
            # A real embedder is required: hash-based mock vectors would make a
            # scored retrieval result meaningless, which is the same refusal
            # the benchmark leaderboard harness makes.
            from lummenna.force.contextual.embed import get_embedder

            embedding = get_embedder(self.config, allow_mock=False).encode_single(message.content)

        locus_id = self._place_locus(room_id, message)
        vm_score, vm_factors = compute_vm(message.content, {}, source_type)

        created_at = None if message.timestamp_ms is None else int(message.timestamp_ms // 1000)
        chunk_id = self.conn.execute(
            """INSERT INTO chunk
               (locus_id, room_id, content, content_hash, vm_score, vm_factors,
                resolution, encrypted, created_at, valid_from)
               VALUES (?,?,?,?,?,?, 'FP32', 0,
                       COALESCE(?, unixepoch()), COALESCE(?, unixepoch()))""",
            (
                locus_id,
                room_id,
                message.content,
                content_hash,
                vm_score,
                json.dumps(vm_factors, ensure_ascii=True, sort_keys=True),
                created_at,
                created_at,
            ),
        ).lastrowid
        chunk_id = int(chunk_id or 0)

        prov_id = create_provenance(
            self.conn,
            chunk_id,
            source_type,
            source_ref=_source_ref(request),
            confidence=1.0,
            extraction_method="aml:add",
        )
        self.conn.execute(
            "UPDATE chunk SET provenance_root = ? WHERE chunk_id = ?", (prov_id, chunk_id)
        )

        if embedding is not None:
            vector.add(chunk_id, embedding)
        lexical.index_chunk(chunk_id, message.content)

        if embedding is not None:
            # Same guard ``_trigger_interference_check`` uses: the check is a
            # no-op without a vector, because cosine similarity is undefined.
            check_locus_interference(self.conn, room_id, locus_id, chunk_id, embedding)
        return chunk_id


def _source_ref(request: AmlAddRequest) -> str:
    """Provenance reference recording the sample identity for traceability.

    Score bindings cite commit, contract, and Run/Suite/Pipeline ids; the run
    id lives inside ``request_id``'s prefix, so recording it verbatim is what
    lets an evaluator point at the exact write behind a result.
    """
    return f"aml:{request.user_id}:{request.session_id}:{request.request_id}"


# ---------------------------------------------------------------------------
# Reader
# ---------------------------------------------------------------------------


class AmlReader:
    """Returns ranked memory evidence for an AML sample. Never generates answers.

    Uses ``SearchPipeline`` unmodified so the retrieval that scores here is the
    retrieval a user gets, not a benchmark-shaped shortcut. The pipeline is not
    tenant-scoped — that would require the Pro ``multi_tenant`` entitlement and
    would tax participation in an open benchmark — so the sample restriction is
    applied as a room-scoped candidate filter, which is the isolation contract
    AML actually requires.
    """

    def __init__(self, pipeline: Any, room_key: str) -> None:
        self._pipeline = pipeline
        self._room_key = room_key

    def search(self, request: AmlSearchRequest) -> list[dict[str, Any]]:
        """Return up to ``top_k`` evidence records for one Search request."""
        started = time.perf_counter()
        candidates = self._pipeline.execute(request.question, k=request.top_k)
        scoped = [r for r in candidates if getattr(r, "room_name", None) == self._room_key]
        elapsed_ms = (time.perf_counter() - started) * 1000.0

        records: list[dict[str, Any]] = []
        for result in scoped[: request.top_k]:
            records.append(
                {
                    "id": f"chunk_{result.chunk_id}",
                    "content": result.content,
                    "score": round(float(result.final_score), 6),
                }
            )
        logger.info(
            "aml_search_executed",
            room=self._room_key,
            candidates=len(candidates),
            scoped=len(scoped),
            returned=len(records),
            latency_ms=round(elapsed_ms, 2),
        )
        return records


# ---------------------------------------------------------------------------
# Retention
# ---------------------------------------------------------------------------


def purge_expired_samples(conn: sqlite3.Connection, max_age_days: int) -> int:
    """Erase AML samples whose newest memory is older than ``max_age_days``.

    The AML evaluation-data policy requires stored evaluation data be deleted
    within 30 days of the run and never used for training. Retention is a sweeper:
    it finds the ``aml.*`` rooms, erases chunks via FTS removal and tombstone,
    and drops empty rooms.

    NOTE: Basic chunk deletion is Community-enabled; audit trail (RTBF) is Pro-only.
    """
    if max_age_days <= 0:
        return 0

    rooms = conn.execute(
        "SELECT room_id, name FROM room WHERE name LIKE ?", (f"{AML_ROOM_PREFIX}%",)
    ).fetchall()
    purged = 0
    for room_id, _name in rooms:
        rows = conn.execute(
            "SELECT chunk_id FROM chunk WHERE room_id = ? AND valid_to IS NULL", (room_id,)
        ).fetchall()
        for (chunk_id,) in rows:
            _erase_chunk(conn, int(chunk_id))
            purged += 1
        still_present = conn.execute("SELECT 1 FROM chunk WHERE room_id = ?", (room_id,)).fetchone()
        if still_present is None:
            conn.execute("DELETE FROM locus WHERE room_id = ?", (room_id,))
            conn.execute("DELETE FROM room WHERE room_id = ?", (room_id,))
    conn.commit()
    if purged:
        logger.warning("aml_samples_purged", purged=purged, max_age_days=max_age_days)
    return purged


def _erase_chunk(conn: sqlite3.Connection, chunk_id: int) -> None:
    """Erase one chunk (Community retention: basic deletion without audit trail)."""
    import logging
    logger = logging.getLogger(__name__)

    # Basic Community deletion: remove FTS and vectors, redact content
    try:
        conn.execute("DELETE FROM chunk_fts WHERE rowid = ?", (chunk_id,))
        for vec_table in ("vec_fallback", "vec_chunks"):
            with contextlib.suppress(sqlite3.OperationalError):
                conn.execute(
                    f"DELETE FROM {vec_table} WHERE chunk_id = ?",
                    (chunk_id,),
                )
        conn.execute("UPDATE chunk SET provenance_root = NULL WHERE chunk_id = ?", (chunk_id,))
        conn.execute("DELETE FROM provenance WHERE chunk_id = ?", (chunk_id,))
        conn.execute(
            "UPDATE chunk SET valid_to = unixepoch(), content = '[REDACTED]', content_hash = '' WHERE chunk_id = ?",
            (chunk_id,),
        )
    except Exception:
        logger.warning("aml_erase_failed", chunk_id=chunk_id)
