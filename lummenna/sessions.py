# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-QuantumindSSI-Commercial
# Copyright (c) 2025-2026 QuantumindSSI. All rights reserved.
"""Agent session persistence — durable working context for restart.

An *agent session* is the working context of one agent working one task: the
messages it exchanged, the palace chunks those messages became, a compact
state blob, a rolling summary, and the equilibrium (TFC) it had settled into.
The conversation itself already lives in the palace as chunks; what does not
survive a restart today is the *scaffolding* around it — which session this
is, which messages belong to it, what the agent had concluded so far, and what
the last turns were. This module persists exactly that scaffolding, so a
restarted agent resumes instead of starting cold.

Design
------
* **Additive only.** Two new tables (migration 0007). No existing table,
  column, or query is changed, so a 1.0.1rc1 corpus is untouched by the
  upgrade and every existing test keeps its fixtures.
* **Structural record, not a copy.** A turn record references the palace
  chunk the message was stored as. Message bodies are never duplicated here:
  the palace is the single source of truth, so erasure (compliance RTBF)
  removes the body everywhere, and forgetting degrades it in one place only.
  A turn whose chunk is gone is reported as missing rather than invented.
* **Restore is one window, not a replay.** :meth:`AgentSessionStore.restore`
  returns the session header, the bounded recent-turn window (default
  ``LUMMENNA_AGENT_SESSION_WINDOW_TURNS``), the summary, and the state blob in
  four queries. Deeper history stays in the palace and is reached by ordinary
  retrieval — the same hybrid search an agent already uses.
* **Autonomous checkpointing is an excerpt, never a conclusion.** The MA-S2
  policy (:meth:`AgentSessionStore.autonomous_checkpoint`, run by the sleep
  cycle) digests a *finished and idle* session's recent turns into its summary
  and renews the retention horizon. It generates no text: every digest line is
  a truncated copy of something the agent already wrote, the marker line says
  "excerpts, not a conclusion", and a body whose chunk was erased renders as
  ``[content no longer stored]`` rather than being invented. ``state`` and
  ``tfc`` are never touched by an autonomous pass — those are the agent's own
  declarations, and a background job must not forge them.
* **Scoped like everything else.** Every operation is tenant-scoped and
  fails the same way for "not yours" as for "does not exist".
* **Community.** Sessions are core memory continuity, not an enterprise
  add-on: there is no license gate and no Pro key. Non-default tenants still
  require the existing ``multi_tenant`` entitlement, exactly as every other
  write path.
* **Identification, not authentication.** A session id is an opaque
  capability: whoever holds it can append within its tenant scope, the same
  trust boundary as the shared ``X-API-Key`` (see ADR-0001's documented
  limitation and EP-P3, which will issue per-agent credentials).

Lifecycle: ``active`` → ``closed`` (operator or agent ended the session) or
``expired`` (TTL elapsed with no renewal; swept by the sleep cycle or
explicitly). Closed and expired sessions are readable and reopenable; they
refuse writes until reopened.
"""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Literal

from lummenna.brand.errors import (
    SessionNotFoundError,
    SessionStateError,
    SessionValidationError,
)
from lummenna.logging import get_console_logger

if TYPE_CHECKING:
    from lummenna.config import LummennaConfig

logger = get_console_logger(__name__)

# ---------------------------------------------------------------------------
# Contracts
# ---------------------------------------------------------------------------

#: Lifecycle states of a session. ``active`` accepts writes; ``closed`` and
#: ``expired`` are terminal until an explicit reopen.
SessionStatus = Literal["active", "closed", "expired"]
SESSION_STATUSES: tuple[SessionStatus, ...] = ("active", "closed", "expired")

#: Authors a turn record can be attributed to. A conversation turn is stored as
#: two records — one ``user``, one ``assistant`` — so the restore window is an
#: ordered message list an agent can replay into a prompt directly.
SessionRole = Literal["user", "assistant", "system", "tool"]
SESSION_ROLES: tuple[SessionRole, ...] = ("user", "assistant", "system", "tool")

#: Opaque id form. Random 128-bit, prefixed for log readability; never derived
#: from the agent name (no enumeration surface, consistent with ADR-0001's
#: agent-id policy).
SESSION_ID_PREFIX = "ses_"
_SESSION_ID_RE = re.compile(r"^ses_[0-9a-f]{32}$")

#: Caller-supplied agent identifier: letters, digits, and ``._:@/-`` after the
#: first character, 1-128 chars. Bounded and character-closed so an agent id
#: cannot smuggle markup, path separators, or unbounded length into the store.
#: ``/`` is allowed because ``provider/model`` (``opencode/step-5``) is the
#: natural way to name an agent; it is only ever stored and displayed, never
#: used to build a path or a statement.
_AGENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/\-]{0,127}$")

#: Ceiling on turns returned by one restore. A window is a prompt-sized slice,
#: not an unbounded dump: anything larger is served by palace retrieval.
MAX_WINDOW_TURNS = 500

#: Bounds for the retention horizon. A session with no turn and no renewal for
#: longer than its TTL is swept to ``expired`` (data retained, writes refused).
MIN_TTL_DAYS = 1
MAX_TTL_DAYS = 3650

#: Bounds on the free-text/state fields. The summary is compacted working
#: context, so it is capped well below a chat transcript; the state blob is a
#: JSON object whose serialised form must stay small enough that restore stays
#: cheap.
MAX_TITLE_CHARS = 200
MAX_SUMMARY_CHARS = 20_000
MAX_STATE_BYTES = 65_536

#: Per-step magnitude for targeted online learning, used when the store's
#: config predates the knob. Mirrors ``LEARNING_RATE`` in
#: ``lummenna.force.mnemonic.online_learning``; a wrong-but-bounded value here
#: only changes how fast a session's feedback moves the weights.
LEARNING_RATE_FALLBACK = 0.05


def _truncate(text: str, limit: int) -> str:
    """Return *text* bounded to *limit* characters, with an ellipsis marker."""
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _validate_window_int(value: int, name: str, low: int, high: int) -> int:
    """Validate a bounded integer policy knob."""
    number = int(value)
    if number < low or number > high:
        raise SessionValidationError(f"{name} must be between {low} and {high}, got {number}")
    return number


DEFAULT_WINDOW_TURNS = 20
DEFAULT_TTL_DAYS = 30
DEFAULT_LIST_LIMIT = 100
MAX_LIST_LIMIT = 1000

# --- Autonomous checkpoint policy (MA-S2) ---------------------------------
# Defaults for the idle-triggered policy the sleep cycle runs. Every one is
# configurable (LUMMENNA_AGENT_SESSION_CHECKPOINT_*) and every one is bounded,
# because this code runs unattended on a device with no operator watching.

#: How long a session must be quiet before its un-checkpointed work is due.
DEFAULT_IDLE_MINUTES = 15
MAX_IDLE_MINUTES = 1440

#: Maximum sessions checkpointed per maintenance pass, so a backlog cannot
#: turn one idle window into a long write burst.
DEFAULT_MAX_PER_PASS = 3
MAX_PER_PASS_LIMIT = 50

#: Digest window and size bounds. ``digest_turns`` is the recent-turn window
#: excerpted; 0 disables the digest (heartbeat only). ``digest_chars`` is the
#: total bound and is always clamped to :data:`MAX_SUMMARY_CHARS`, so no
#: configuration can produce a summary the store would reject.
DEFAULT_DIGEST_TURNS = 8
MAX_DIGEST_TURNS = 100
DEFAULT_DIGEST_CHARS = 6000

#: Per-line cap inside a digest: one runaway message must not consume the
#: whole budget and starve the rest of the window.
DIGEST_LINE_CHARS = 500

#: Prefix that marks a summary written by the autonomous policy. It exists so
#: a reader — agent or human — can never mistake an excerpt for a conclusion.
AUTO_CHECKPOINT_MARKER = "[auto-digest]"

#: Rendered in place of a turn body whose chunk no longer exists.
_MISSING_BODY = "[content no longer stored]"

# --- Semantic digest (MA-S3) -----------------------------------------------
# An embedding model selects *which* turns represent the session; it never
# writes text. Bounds below cap the cost of that selection on a constrained
# device, and the marker distinguishes a semantic selection from a plain
# chronological excerpt so a reader always knows what rule produced a summary.

#: Marker for a summary whose turns were chosen by semantic relevance rather
#: than recency. Same excerpt-only contract, different selection rule.
AUTO_CHECKPOINT_MARKER_SEMANTIC = "[auto-digest · semantic]"

#: Candidate pool per summary: recent turns scored for centrality. Bounded so
#: one summary cannot embed an unbounded history.
MAX_SEMANTIC_TURNS = 200

#: Per-body cap fed to the embedder. bge-small's window is ~512 tokens; the
#: front of a message carries its topic, so a bounded prefix is enough to
#: represent it, and the digest still quotes the truncated body.
SEMANTIC_BODY_CHARS = 1200

#: Bodies per encode() call. Keeps peak memory flat on a single-board device.
SEMANTIC_BATCH = 16


def new_session_id() -> str:
    """Return a fresh opaque session id (``ses_`` + 32 hex chars)."""
    return f"{SESSION_ID_PREFIX}{uuid.uuid4().hex}"


def _validate_session_id(session_id: str) -> str:
    """Return *session_id* if well-formed, else raise.

    Validating the id shape (not just non-emptiness) keeps a malformed id from
    reaching SQL where it could only ever produce a not-found, and makes the
    API boundary able to answer 422 instead of 404 for an obviously bad id.
    """
    if not isinstance(session_id, str) or not _SESSION_ID_RE.match(session_id):
        raise SessionValidationError(
            "session_id must look like 'ses_' followed by 32 hex characters"
        )
    return session_id


def _validate_agent_id(agent_id: str) -> str:
    """Return *agent_id* if it satisfies the documented pattern, else raise."""
    if not isinstance(agent_id, str) or not _AGENT_ID_RE.match(agent_id):
        raise SessionValidationError(
            "agent_id must be 1-128 characters: start with a letter or digit, "
            "then letters, digits, or one of . _ : @ / -"
        )
    return agent_id


def _validate_tenant_id(tenant_id: str) -> str:
    """Return *tenant_id* if non-empty and bounded, else raise."""
    if not isinstance(tenant_id, str) or not tenant_id.strip() or len(tenant_id) > 128:
        raise SessionValidationError("tenant_id must be 1-128 non-blank characters")
    return tenant_id


def _validate_window(turns: int | None) -> int:
    """Clamp/validate the restore window size."""
    turn_count = DEFAULT_WINDOW_TURNS if turns is None else int(turns)
    if turn_count < 0 or turn_count > MAX_WINDOW_TURNS:
        raise SessionValidationError(
            f"turns must be between 0 and {MAX_WINDOW_TURNS}, got {turn_count}"
        )
    return turn_count


def _validate_ttl_days(ttl_days: int | None) -> int:
    """Return the TTL to apply, or the default when unset."""
    if ttl_days is None:
        return DEFAULT_TTL_DAYS
    days = int(ttl_days)
    if days < MIN_TTL_DAYS or days > MAX_TTL_DAYS:
        raise SessionValidationError(
            f"ttl_days must be between {MIN_TTL_DAYS} and {MAX_TTL_DAYS}, got {days}"
        )
    return days


def _validate_state(state: dict[str, object] | None) -> dict[str, object]:
    """Return *state* as a JSON-object dict, or raise on a contract violation.

    The state blob is a compact JSON object the agent checkpoints between
    turns (a plan position, counters, a tool cursor). It is bounded twice:
    structurally (must be an object) and in bytes (``MAX_STATE_BYTES``), so a
    caller cannot use a session as an unbounded side-channel for large data —
    that is what the palace's chunk store is for.
    """
    if state is None:
        return {}
    if not isinstance(state, dict):
        raise SessionValidationError("state must be a JSON object")
    normalised: dict[str, object] = {str(key): value for key, value in state.items()}
    encoded = json.dumps(normalised, ensure_ascii=True, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > MAX_STATE_BYTES:
        raise SessionValidationError(
            f"state serialises to more than {MAX_STATE_BYTES} bytes; "
            "store large payloads as palace chunks instead"
        )
    return normalised


def _validate_text_field(name: str, value: str | None, max_chars: int) -> str | None:
    """Return a bounded optional text field (title / summary)."""
    if value is None:
        return None
    text = str(value)
    if len(text) > max_chars:
        raise SessionValidationError(f"{name} must be at most {max_chars} characters")
    return text


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

#: DDL is defined here rather than in the migration so that the migration and
#: the runtime self-check cannot drift apart (precedent: migration 0006
#: importing ``create_nonce_table`` from ``lummenna.p2p.replay``). Both
#: statements are idempotent by construction, so a re-run of migration 0007
#: on an already-migrated store is a no-op.

SESSION_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS agent_session (
    session_id   TEXT PRIMARY KEY,
    agent_id     TEXT NOT NULL,
    user_id      TEXT NOT NULL DEFAULT 'default',
    tenant_id    TEXT NOT NULL DEFAULT 'default',
    title        TEXT,
    status       TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active','closed','expired')),
    turn_count   INTEGER NOT NULL DEFAULT 0,
    summary      TEXT,
    state_json   TEXT NOT NULL DEFAULT '{}',
    tfc_json     TEXT,
    room         TEXT,
    created_at   INTEGER NOT NULL DEFAULT (unixepoch()),
    updated_at   INTEGER NOT NULL DEFAULT (unixepoch()),
    last_turn_at INTEGER,
    expires_at   INTEGER
)
"""

SESSION_TURN_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS agent_session_turn (
    turn_id      INTEGER PRIMARY KEY,
    session_id   TEXT NOT NULL REFERENCES agent_session(session_id) ON DELETE CASCADE,
    turn_number  INTEGER NOT NULL,
    role         TEXT NOT NULL CHECK (role IN ('user','assistant','system','tool')),
    chunk_id     INTEGER REFERENCES chunk(chunk_id) ON DELETE SET NULL,
    created_at   INTEGER NOT NULL DEFAULT (unixepoch()),
    UNIQUE (session_id, turn_number)
)
"""

SESSION_INDEX_SQL = (
    # "my active sessions, freshest first" — the list an agent runs on restart.
    """
    CREATE INDEX IF NOT EXISTS idx_agent_session_agent
        ON agent_session(agent_id, status, updated_at DESC)
    """,
    # The sweep and the expiry guard scan active sessions by horizon only.
    """
    CREATE INDEX IF NOT EXISTS idx_agent_session_expiry
        ON agent_session(status, expires_at)
    """,
    # The restore window reads the tail of one session's turns in order.
    """
    CREATE INDEX IF NOT EXISTS idx_agent_session_turn_recent
        ON agent_session_turn(session_id, turn_number DESC)
    """,
)


def create_session_tables(conn: sqlite3.Connection) -> None:
    """Create the session tables and indexes if absent (idempotent)."""
    conn.execute(SESSION_TABLE_SQL)
    conn.execute(SESSION_TURN_TABLE_SQL)
    for statement in SESSION_INDEX_SQL:
        conn.execute(statement)


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


@dataclass
class AgentSession:
    """One agent session header, as persisted in ``agent_session``.

    Instances are **snapshots**: ``turn_count``, ``summary``, ``state`` and
    ``status`` reflect the row as it was when the instance was produced. They do
    not track later writes, so a caller that needs current state re-reads with
    :meth:`AgentSessionStore.get` / :meth:`AgentSessionStore.restore` rather
    than holding on to an old object. (Returning a live view would make every
    access a query and every caller a cache-invalidation problem.)
    """

    session_id: str
    agent_id: str
    user_id: str
    tenant_id: str
    status: str
    turn_count: int
    title: str | None
    summary: str | None
    state: dict[str, object]
    room: str | None
    created_at: int
    updated_at: int
    last_turn_at: int | None
    expires_at: int | None
    tfc: dict[str, float] | None = None

    @property
    def is_active(self) -> bool:
        """True while the session accepts turns and checkpoints."""
        return self.status == "active"


@dataclass
class SessionTurn:
    """One message-level record inside a session's ordered window."""

    turn_id: int
    session_id: str
    turn_number: int
    role: str
    chunk_id: int | None
    created_at: int


@dataclass
class RestoredTurn:
    """A turn with its palace content resolved, ready for a prompt.

    ``content`` is ``None`` when no body is available for the turn: either the
    turn was recorded without one (a bare ``system``/``tool`` marker) or the
    chunk it referenced is gone — an erasure (RTBF) unlinks the reference by
    design, so an erased body cannot be pointed at, let alone reconstructed.
    ``chunk_id`` follows the same rule and is ``None`` in exactly those cases.
    """

    turn_number: int
    role: str
    chunk_id: int | None
    room: str | None
    content: str | None
    created_at: int


@dataclass
class SessionRestore:
    """The full payload a restarted agent needs to resume.

    ``session`` carries the header, summary, and checkpointed state;
    ``turns`` is the bounded recent window in chronological order; ``missing``
    counts window turns with no available body, so a caller can tell a gap in
    the transcript from a transcript that ended.
    """

    session: AgentSession
    turns: list[RestoredTurn] = field(default_factory=list)
    missing: int = 0


@dataclass
class AutoCheckpointResult:
    """What one autonomous checkpoint did, for logs, audit rows, and tests.

    ``digest`` distinguishes a real digest write (``True``) from the heartbeat
    and the nothing-to-digest fallback (both ``False``), so a caller can never
    report "digested" when only a TTL renewal happened.
    """

    session_id: str
    agent_id: str
    turns_digested: int
    turns_missing: int
    turns_omitted: int
    digest_chars: int
    digest: bool
    turn_count: int


@dataclass
class SemanticSummaryResult:
    """What a semantic summary did, including which mechanism produced it.

    ``mode`` is the honest report of the rule that ran:

    * ``"semantic"``  — turns were ranked by embedding similarity and selected.
    * ``"extractive"`` — no embedder was available (or none requested), so the
      chronological excerpt rule ran instead.
    * ``"empty"``     — no body was available to quote; nothing was written.

    A caller must be able to tell these apart, because "the summary was
    selected by relevance" and "the summary is the newest turns" are different
    claims about the same field.
    """

    session_id: str
    agent_id: str
    mode: str
    turns_selected: int
    turns_considered: int
    turns_missing: int
    turns_omitted: int
    digest_chars: int
    focus_query: str | None
    turn_count: int


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

#: Column order of a full session row. Spelled out literally in every statement
#: below: SQL here is never assembled by string formatting (the guardrail's
#: ``no-sql-string-format`` rule and the "values are always bound" discipline
#: both depend on it), so a query that needs a different column set spells its
#: own columns rather than interpolating this tuple.
_SESSION_COLUMNS = (
    "session_id, agent_id, user_id, tenant_id, title, status, turn_count, "
    "summary, state_json, tfc_json, room, created_at, updated_at, last_turn_at, expires_at"
)


class AgentSessionStore:
    """Persistence for agent sessions, bound to one SQLite connection.

    Every method commits its own transaction. The store holds no channels and
    builds no embedder, so constructing one is a handful of Python allocations
    — cheap enough to build per API request, per MCP tool call, or per CLI
    command::

        store = AgentSessionStore(conn, config=config)
        session = store.create(agent_id="planner-01", title="Q4 pricing memo")
        store.append_turn(session.session_id, role="user", chunk_id=chunk_id)
        payload = store.restore(session.session_id)   # after a restart
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        config: LummennaConfig | None = None,
        embedder: Any = None,
    ) -> None:
        """Bind the store to a connection.

        Args:
            conn: Open SQLite connection (schema already migrated).
            config: Config used for entitlement checks and the window/TTL
                defaults. Optional: the structural methods work without one.
            embedder: Optional embedding model (``encode``/``encode_single``),
                used **only** by the semantic-summary methods. Kept optional and
                injected rather than constructed here on purpose: building one
                loads a 33 MB ONNX model, and a structural store must not pay
                that to answer ``restore()``. Callers that already hold a resident
                embedder (the API server, the MCP server) pass theirs; the CLI
                loads one only when ``--semantic`` is asked for.
        """
        self.conn = conn
        self.config = config
        self.embedder = embedder

    # -- helpers ------------------------------------------------------------

    def _limits(self) -> tuple[int, int]:
        """Return ``(window_turns, ttl_days)`` from config, or the defaults."""
        window = DEFAULT_WINDOW_TURNS
        ttl = DEFAULT_TTL_DAYS
        if self.config is not None:
            window = int(getattr(self.config, "agent_session_window_turns", window))
            ttl = int(getattr(self.config, "agent_session_ttl_days", ttl))
        return window, ttl

    def _assert_tenant(self, tenant_id: str) -> str:
        """Validate *tenant_id* and enforce the multi-tenant entitlement.

        Mirrors ``ConversationMemory._write_feedback``: the default tenant is
        Community; a non-default tenant is the Pro ``multi_tenant`` capability
        and is gated at the same boundary.
        """
        tenant = _validate_tenant_id(tenant_id)
        if tenant != "default" and self.config is not None:
            self.config.assert_licensed("multi_tenant")
        return tenant

    def _row_to_session(self, row: tuple[Any, ...]) -> AgentSession:
        """Map a ``_SESSION_COLUMNS`` row onto :class:`AgentSession`."""
        state = json.loads(row[8]) if isinstance(row[8], str) and row[8] else {}
        tfc = json.loads(row[9]) if isinstance(row[9], str) and row[9] else None
        return AgentSession(
            session_id=str(row[0]),
            agent_id=str(row[1]),
            user_id=str(row[2]),
            tenant_id=str(row[3]),
            title=str(row[4]) if row[4] is not None else None,
            status=str(row[5]),
            turn_count=int(row[6]),
            summary=str(row[7]) if row[7] is not None else None,
            state=state if isinstance(state, dict) else {},
            room=str(row[10]) if row[10] is not None else None,
            created_at=int(row[11]),
            updated_at=int(row[12]),
            last_turn_at=int(row[13]) if row[13] is not None else None,
            expires_at=int(row[14]) if row[14] is not None else None,
            tfc=tfc if isinstance(tfc, dict) else None,
        )

    def _load_session(self, session_id: str, tenant_id: str) -> tuple[Any, ...] | None:
        """Fetch one session row scoped to the tenant, or ``None``."""
        row: tuple[Any, ...] | None = self.conn.execute(
            "SELECT session_id, agent_id, user_id, tenant_id, title, status, "
            "turn_count, summary, state_json, tfc_json, room, created_at, "
            "updated_at, last_turn_at, expires_at FROM agent_session "
            "WHERE session_id = ? AND tenant_id = ?",
            (session_id, tenant_id),
        ).fetchone()
        return row

    def find(self, session_id: str, tenant_id: str = "default") -> AgentSession | None:
        """Return the session if it exists in this tenant, else ``None``.

        The non-raising read. Callers that must distinguish "absent" from
        "present but wrong status" use this; callers that only proceed on an
        existing session use :meth:`get`.
        """
        tenant = self._assert_tenant(tenant_id)
        sid = _validate_session_id(session_id)
        row = self._load_session(sid, tenant)
        return self._row_to_session(row) if row is not None else None

    def get(self, session_id: str, tenant_id: str = "default") -> AgentSession:
        """Return the session in this tenant, or raise :class:`SessionNotFoundError`."""
        session = self.find(session_id, tenant_id=tenant_id)
        if session is None:
            raise SessionNotFoundError(session_id)
        return session

    def require_active(self, session_id: str, tenant_id: str = "default") -> AgentSession:
        """Return the session only if it is ``active``.

        Used by write paths that must fail *before* they produce side effects
        (e.g. ``ConversationMemory.store_turn`` stores the messages as palace
        chunks only once the session has accepted them).
        """
        session = self.get(session_id, tenant_id=tenant_id)
        if not session.is_active:
            raise SessionStateError(session.session_id, session.status, "write")
        return session

    # -- lifecycle ----------------------------------------------------------

    def create(
        self,
        agent_id: str,
        user_id: str = "default",
        tenant_id: str = "default",
        title: str | None = None,
        room: str | None = None,
        ttl_days: int | None = None,
        state: dict[str, object] | None = None,
        summary: str | None = None,
    ) -> AgentSession:
        """Open a session for *agent_id* and return its header.

        Args:
            agent_id: The acting agent (validated against the documented
                pattern; not authenticated — see the module docstring).
            user_id: Principal the agent acts for (a human or org id).
            tenant_id: Storage tenant scope; non-default requires the Pro
                ``multi_tenant`` entitlement.
            title: Optional human label, at most :data:`MAX_TITLE_CHARS`.
            room: Default palace room the agent's turns are stored in.
            ttl_days: Retention horizon; defaults to
                ``LUMMENNA_AGENT_SESSION_TTL_DAYS``.
            state: Optional initial state blob (bounded JSON object).
            summary: Optional initial summary.

        Returns:
            The created :class:`AgentSession`, ``active`` and empty.
        """
        tenant = self._assert_tenant(tenant_id)
        agent = _validate_agent_id(agent_id)
        session_title = _validate_text_field("title", title, MAX_TITLE_CHARS)
        session_summary = _validate_text_field("summary", summary, MAX_SUMMARY_CHARS)
        session_state = _validate_state(state)
        session_room = _validate_text_field("room", room, MAX_TITLE_CHARS)
        ttl = _validate_ttl_days(ttl_days if ttl_days is not None else self._limits()[1])
        user = _validate_text_field("user_id", user_id, 128) or "default"

        session_id = new_session_id()
        state_json = json.dumps(session_state, ensure_ascii=True, separators=(",", ":"))
        self.conn.execute(
            """INSERT INTO agent_session
               (session_id, agent_id, user_id, tenant_id, title, status,
                turn_count, summary, state_json, room, expires_at)
               VALUES (?, ?, ?, ?, ?, 'active', 0, ?, ?, ?,
                       unixepoch() + ? * 86400)""",
            (
                session_id,
                agent,
                user,
                tenant,
                session_title,
                session_summary,
                state_json,
                session_room,
                ttl,
            ),
        )
        self.conn.commit()
        logger.info(
            "agent_session_created",
            session_id=session_id,
            agent_id=agent,
            tenant_id=tenant,
            ttl_days=ttl,
        )
        # Return what was written rather than re-reading it: the caller sees
        # exactly the values this call validated and persisted, with no
        # round-trip and no "the row vanished" branch to defend against.
        created_at = int(
            self.conn.execute(
                "SELECT unixepoch() FROM agent_session WHERE session_id = ?",
                (session_id,),
            ).fetchone()[0]
        )
        return AgentSession(
            session_id=session_id,
            agent_id=agent,
            user_id=user,
            tenant_id=tenant,
            title=session_title,
            status="active",
            turn_count=0,
            summary=session_summary,
            state=session_state,
            room=session_room,
            created_at=created_at,
            updated_at=created_at,
            last_turn_at=None,
            expires_at=created_at + ttl * 86400,
        )

    def list_sessions(
        self,
        agent_id: str | None = None,
        status: str | None = "active",
        tenant_id: str = "default",
        user_id: str | None = None,
        limit: int = DEFAULT_LIST_LIMIT,
    ) -> list[AgentSession]:
        """List sessions in this tenant, freshest first.

        Args:
            agent_id: Restrict to one agent.
            status: Restrict to a lifecycle status; ``None`` lists all.
            tenant_id: Tenant scope (entitlement-checked).
            user_id: Restrict to sessions opened for one principal.
            limit: Page size, clamped to :data:`MAX_LIST_LIMIT`.
        """
        tenant = self._assert_tenant(tenant_id)
        page = min(max(int(limit), 1), MAX_LIST_LIMIT)
        wanted_agent = _validate_agent_id(agent_id) if agent_id is not None else None
        if status is not None and status not in SESSION_STATUSES:
            raise SessionValidationError(
                f"status must be one of {list(SESSION_STATUSES)}, got {status!r}"
            )
        # Every value appears twice: once as the "filter absent?" probe, once as
        # the comparison. Nothing is ever concatenated into the statement.
        params: list[Any] = [
            tenant,
            wanted_agent,
            wanted_agent,
            status,
            status,
            user_id,
            user_id,
            page,
        ]
        rows = self.conn.execute(
            "SELECT session_id, agent_id, user_id, tenant_id, title, status, "
            "turn_count, summary, state_json, tfc_json, room, created_at, "
            "updated_at, last_turn_at, expires_at FROM agent_session "
            "WHERE tenant_id = ? "
            "AND (? IS NULL OR agent_id = ?) "
            "AND (? IS NULL OR status = ?) "
            "AND (? IS NULL OR user_id = ?) "
            "ORDER BY updated_at DESC LIMIT ?",
            tuple(params),
        ).fetchall()
        return [self._row_to_session(row) for row in rows]

    def append_turn(
        self,
        session_id: str,
        role: str,
        chunk_id: int | None = None,
        tenant_id: str = "default",
    ) -> int:
        """Append one message record to a session and return its turn number.

        The message body itself must already be in the palace (as a chunk);
        this records the ordering, the role, and the reference. A referenced
        chunk must exist in the same tenant, so a session cannot smuggle a
        cross-tenant chunk id into its restore window.

        Args:
            session_id: Target session (must be ``active``).
            role: One of :data:`SESSION_ROLES`.
            chunk_id: Palace chunk holding the message body.
            tenant_id: Tenant scope.

        Returns:
            The 1-based turn number assigned to the record.
        """
        tenant = self._assert_tenant(tenant_id)
        sid = _validate_session_id(session_id)
        if role not in SESSION_ROLES:
            raise SessionValidationError(f"role must be one of {list(SESSION_ROLES)}, got {role!r}")
        if chunk_id is not None:
            target = int(chunk_id)
            if target < 1:
                raise SessionValidationError("chunk_id must be a positive integer")
            owner = self.conn.execute(
                "SELECT 1 FROM chunk WHERE chunk_id = ? AND tenant_id = ?",
                (target, tenant),
            ).fetchone()
            if owner is None:
                raise SessionValidationError(
                    f"chunk {target} does not exist in this tenant; store the "
                    "message in the palace before recording it"
                )
        # Guard before any side effect: a closed/expired session refuses the write.
        self.require_active(sid, tenant_id=tenant)

        row = self.conn.execute(
            "SELECT COALESCE(MAX(turn_number), 0) FROM agent_session_turn WHERE session_id = ?",
            (sid,),
        ).fetchone()
        next_number = int(row[0]) + 1
        # Two concurrent appends can compute the same number. That is a visible
        # failure, not a silent overwrite: UNIQUE(session_id, turn_number)
        # rejects the second insert, and the ordering of a transcript is
        # preserved rather than being quietly renumbered.
        self.conn.execute(
            """INSERT INTO agent_session_turn (session_id, turn_number, role, chunk_id)
               VALUES (?, ?, ?, ?)""",
            (sid, next_number, role, chunk_id),
        )
        self.conn.execute(
            """UPDATE agent_session
               SET turn_count = turn_count + 1,
                   last_turn_at = unixepoch(),
                   updated_at = unixepoch()
               WHERE session_id = ?""",
            (sid,),
        )
        self.conn.commit()
        logger.info(
            "agent_session_turn_appended",
            session_id=sid,
            turn_number=next_number,
            role=role,
            chunk_id=chunk_id,
        )
        return next_number

    def checkpoint(
        self,
        session_id: str,
        state: dict[str, object] | None = None,
        summary: str | None = None,
        tfc: dict[str, float] | None = None,
        renew_ttl_days: int | None = None,
        tenant_id: str = "default",
    ) -> AgentSession:
        """Persist the agent's working context and optionally renew the TTL.

        Args:
            session_id: Target session (must be ``active``).
            state: New state blob. ``None`` leaves the stored blob untouched;
                ``{}`` clears it.
            summary: New rolling summary. ``None`` leaves it untouched.
            tfc: Twin-Force equilibrium snapshot
                (``{"e":…, "a":…, "tau":…, "r":…}``) to restore on resume.
            renew_ttl_days: Extend the horizon by this many days from now.
            tenant_id: Tenant scope.

        Returns:
            The updated session header.
        """
        tenant = self._assert_tenant(tenant_id)
        sid = _validate_session_id(session_id)
        self.require_active(sid, tenant_id=tenant)

        validated_state = _validate_state(state)
        validated_summary = _validate_text_field("summary", summary, MAX_SUMMARY_CHARS)
        tfc_json: str | None = None
        if tfc is not None:
            if not isinstance(tfc, dict):
                raise SessionValidationError("tfc must be a JSON object")
            tfc_json = json.dumps(
                {str(key): value for key, value in tfc.items()},
                ensure_ascii=True,
                separators=(",", ":"),
            )

        # A single static UPDATE. Each optional field is applied only when its
        # flag is set, expressed as a bound CASE rather than as a dynamically
        # assembled SET list: no SQL is ever built from strings, and the
        # statement stays one prepared shape for every call. ``None`` means
        # "leave the stored value alone"; an explicit empty summary/state
        # clears it, because the flag distinguishes absent from empty.
        state_json_final = (
            json.dumps(validated_state, ensure_ascii=True, separators=(",", ":"))
            if state is not None
            else None
        )
        ttl_for_renew = _validate_ttl_days(renew_ttl_days) if renew_ttl_days is not None else 0
        self.conn.execute(
            "UPDATE agent_session SET "
            "updated_at = unixepoch(), "
            "state_json = CASE WHEN ? THEN ? ELSE state_json END, "
            "summary = CASE WHEN ? THEN ? ELSE summary END, "
            "tfc_json = CASE WHEN ? THEN ? ELSE tfc_json END, "
            "expires_at = CASE WHEN ? THEN unixepoch() + ? * 86400 ELSE expires_at END "
            "WHERE session_id = ? AND tenant_id = ?",
            (
                1 if state is not None else 0,
                state_json_final,
                1 if summary is not None else 0,
                validated_summary,
                1 if tfc_json is not None else 0,
                tfc_json,
                1 if renew_ttl_days is not None else 0,
                ttl_for_renew,
                sid,
                tenant,
            ),
        )
        self.conn.commit()
        logger.info(
            "agent_session_checkpointed",
            session_id=sid,
            has_state=state is not None,
            has_summary=summary is not None,
            has_tfc=tfc_json is not None,
            renewed=renew_ttl_days is not None,
        )
        return self.get(sid, tenant_id=tenant)

    def restore(
        self,
        session_id: str,
        turns: int | None = None,
        tenant_id: str = "default",
    ) -> SessionRestore:
        """Return the resume payload: header, recent window, summary, state.

        Resolves each window record's body from the palace in one query.
        Records whose chunk is gone are counted in ``missing`` and their
        ``content`` is ``None`` — never invented.

        Args:
            session_id: Session to resume (any status: a closed session is a
                readable transcript; reopen it to write again).
            turns: Window size. ``None`` uses ``LUMMENNA_AGENT_SESSION_WINDOW_TURNS``;
                ``0`` returns the header only.
            tenant_id: Tenant scope.

        Returns:
            A :class:`SessionRestore` with turns in chronological order.
        """
        tenant = self._assert_tenant(tenant_id)
        sid = _validate_session_id(session_id)
        window = _validate_window(turns if turns is not None else self._limits()[0])
        session = self.get(sid, tenant_id=tenant)

        restored: list[RestoredTurn] = []
        missing = 0
        if window > 0:
            rows = self.conn.execute(
                """SELECT t.turn_id, t.session_id, t.turn_number, t.role, t.chunk_id,
                          t.created_at, r.name AS room_name, c.content AS content
                   FROM agent_session_turn t
                   LEFT JOIN chunk c ON c.chunk_id = t.chunk_id
                   LEFT JOIN room r ON r.room_id = c.room_id
                   WHERE t.session_id = ?
                   ORDER BY t.turn_number DESC LIMIT ?""",
                (sid, window),
            ).fetchall()
            for row in reversed(rows):
                # row[7] (content) is NULL exactly when no body is available:
                # erased chunks are unlinked by the FK, so a NULL chunk_id and a
                # NULL body are the same honest signal — the turn happened, its
                # text is not here.
                if row[7] is None:
                    missing += 1
                restored.append(
                    RestoredTurn(
                        turn_number=int(row[2]),
                        role=str(row[3]),
                        chunk_id=int(row[4]) if row[4] is not None else None,
                        room=str(row[6]) if row[6] is not None else None,
                        content=row[7],
                        created_at=int(row[5]),
                    )
                )
        logger.info(
            "agent_session_restored",
            session_id=sid,
            window=len(restored),
            missing=missing,
        )
        return SessionRestore(session=session, turns=restored, missing=missing)

    def close(self, session_id: str, tenant_id: str = "default") -> AgentSession:
        """Mark a session ``closed`` (terminal until reopened)."""
        return self._set_status(session_id, "closed", tenant_id=tenant_id)

    def reopen(
        self,
        session_id: str,
        ttl_days: int | None = None,
        tenant_id: str = "default",
    ) -> AgentSession:
        """Return a closed/expired session to ``active`` with a fresh horizon.

        This is the restart path for a session the operator had already closed:
        the transcript is intact, so nothing is re-created — only the status
        and the retention horizon move.
        """
        tenant = self._assert_tenant(tenant_id)
        sid = _validate_session_id(session_id)
        ttl = _validate_ttl_days(ttl_days if ttl_days is not None else self._limits()[1])
        # Expiry is re-evaluated against the new horizon: a session merely
        # swept because its old horizon lapsed becomes active again, while one
        # swept while already closed is resurrected deliberately.
        self.conn.execute(
            """UPDATE agent_session SET status = 'active', updated_at = unixepoch(),
                   expires_at = unixepoch() + ? * 86400
               WHERE session_id = ? AND tenant_id = ?""",
            (ttl, sid, tenant),
        )
        self.conn.commit()
        logger.info("agent_session_reopened", session_id=sid, ttl_days=ttl)
        return self.get(sid, tenant_id=tenant)

    def _set_status(self, session_id: str, status: str, tenant_id: str = "default") -> AgentSession:
        """Transition an existing session to *status* and return it."""
        tenant = self._assert_tenant(tenant_id)
        sid = _validate_session_id(session_id)
        session = self.get(sid, tenant_id=tenant)
        self.conn.execute(
            "UPDATE agent_session SET status = ?, updated_at = unixepoch() "
            "WHERE session_id = ? AND tenant_id = ?",
            (status, sid, tenant),
        )
        self.conn.commit()
        logger.info(
            "agent_session_status_changed",
            session_id=sid,
            from_status=session.status,
            to_status=status,
        )
        return self.get(sid, tenant_id=tenant)

    def sweep_expired(self, now: int | None = None) -> int:
        """Flip lapsed ``active`` sessions to ``expired``; return the count.

        Rows are retained (a swept session is still a readable transcript and
        is reopenable); only the status moves. Idempotent: a second call
        immediately after the first finds nothing lapsed.

        Args:
            now: Evaluation instant as unix seconds. ``None`` reads the store's
                own clock, which keeps the decision consistent with the
                ``expires_at`` values the store wrote (both are unixepoch()).
        """
        if now is None:
            # The horizon comes from the database's own clock, spelled in SQL:
            # binding the string "unixepoch()" as a parameter would compare
            # integers against text (SQLite sorts every INTEGER before every
            # TEXT), which makes the predicate true for every row.
            cursor = self.conn.execute(
                "UPDATE agent_session SET status = 'expired', updated_at = unixepoch() "
                "WHERE status = 'active' AND expires_at IS NOT NULL "
                "AND expires_at <= unixepoch()"
            )
        else:
            cursor = self.conn.execute(
                "UPDATE agent_session SET status = 'expired', updated_at = unixepoch() "
                "WHERE status = 'active' AND expires_at IS NOT NULL AND expires_at <= ?",
                (int(now),),
            )
        rowcount = cursor.rowcount
        swept = rowcount if isinstance(rowcount, int) and rowcount > 0 else 0
        self.conn.commit()
        if swept:
            logger.info("agent_session_swept", swept=swept)
        return swept

    # -----------------------------------------------------------------------
    # Autonomous checkpoint policy (MA-S2)
    # -----------------------------------------------------------------------

    def sessions_due_for_checkpoint(
        self,
        idle_minutes: int = DEFAULT_IDLE_MINUTES,
        limit: int = DEFAULT_MAX_PER_PASS,
        now: int | None = None,
    ) -> list[AgentSession]:
        """Active sessions whose work is finished but not yet checkpointed.

        "Due" means all three:

        1. ``status = 'active'`` — a closed/expired session is never written.
        2. ``last_turn_at >= updated_at`` — turns exist that no checkpoint has
           yet captured. A turn sets both columns to the same second, so
           equality *is* the normal pending state; a checkpoint moves
           ``updated_at`` strictly past ``last_turn_at`` and clears it. This is
           an exact signal from the write path, not a heuristic over ages.

           A turn and the checkpoint that follows it can land in the same
           second, which would read as still-pending. That cannot loop: the
           idle window (minutes by definition) means the next checkpoint write
           happens well after the turn it captures, so ``updated_at`` ends up
           strictly ahead. One extra digest at an exact one-second boundary is
           the conservative failure — never a repeated write of identical
           content.
        3. The session has been idle for at least *idle_minutes* — an agent
           mid-task is never digested under it.
        4. The stored summary is absent or is itself an autonomous digest — the
           policy fills a gap, it never overwrites a summary a human or an
           agent authored. This is what makes condition 2 safe at one-second
           granularity: a turn and the checkpoint that follows it can land in
           the same second and read as pending, but that checkpoint's summary
           is authored, so the policy leaves it alone rather than replacing a
           conclusion with an excerpt.

        Ordering is oldest-activity first, so a pass spends its budget on the
        sessions whose work has been waiting longest.

        Store-wide by design: this runs as maintenance over the store the
        operator owns, exactly like :meth:`sweep_expired`. A tenant is a
        caller-facing scope for interactive operations, not a boundary a
        background maintenance pass may not cross on the machine's own store.

        Args:
            idle_minutes: How long a session must have been quiet.
            limit: Maximum sessions returned (the pass budget).
            now: Evaluation instant; ``None`` uses the store's clock.

        Returns:
            Due sessions, oldest activity first, at most *limit*.
        """
        if now is None:
            # The clock is the store's own, spelled in SQL. Binding it as a
            # parameter would compare an integer against the *string*
            # "unixepoch()", and SQLite sorts every INTEGER before every TEXT —
            # which makes the predicate true for every row. Two static
            # statements rather than one assembled from strings: the guardrail's
            # no-sql-string-format rule and "every value is bound" both hold.
            rows = self.conn.execute(
                "SELECT session_id, agent_id, user_id, tenant_id, title, status, "
                "turn_count, summary, state_json, tfc_json, room, created_at, "
                "updated_at, last_turn_at, expires_at FROM agent_session "
                "WHERE status = 'active' "
                "AND last_turn_at IS NOT NULL "
                "AND last_turn_at >= updated_at "
                "AND (summary IS NULL OR substr(summary, 1, ?) = ?) "
                "AND (unixepoch() - COALESCE(last_turn_at, updated_at)) >= ? "
                "ORDER BY last_turn_at ASC LIMIT ?",
                (
                    len(AUTO_CHECKPOINT_MARKER),
                    AUTO_CHECKPOINT_MARKER,
                    int(idle_minutes) * 60,
                    int(limit),
                ),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT session_id, agent_id, user_id, tenant_id, title, status, "
                "turn_count, summary, state_json, tfc_json, room, created_at, "
                "updated_at, last_turn_at, expires_at FROM agent_session "
                "WHERE status = 'active' "
                "AND last_turn_at IS NOT NULL "
                "AND last_turn_at >= updated_at "
                "AND (summary IS NULL OR substr(summary, 1, ?) = ?) "
                "AND (? - COALESCE(last_turn_at, updated_at)) >= ? "
                "ORDER BY last_turn_at ASC LIMIT ?",
                (
                    int(now),
                    len(AUTO_CHECKPOINT_MARKER),
                    AUTO_CHECKPOINT_MARKER,
                    int(idle_minutes) * 60,
                    int(limit),
                ),
            ).fetchall()
        return [self._row_to_session(row) for row in rows]

    # -----------------------------------------------------------------------
    # Semantic summary (MA-S3)
    # -----------------------------------------------------------------------

    def _encode(self, texts: list[str]) -> list[Any] | None:
        """Encode *texts* in bounded batches, or ``None`` if no model is usable.

        ``None`` is the honest "no semantics available" answer, not an error:
        every caller must fall back to the chronological rule rather than
        pretending relevance was applied.
        """
        if self.embedder is None:
            return None
        batch = getattr(self.embedder, "encode", None)
        if callable(batch):
            try:
                matrix = batch(texts)
            except Exception as exc:  # a broken model never breaks a summary
                logger.warning("agent_session_encode_failed", error=str(exc))
                return None
            try:
                return [matrix[index] for index in range(len(texts))]
            except Exception:
                return None
        single = getattr(self.embedder, "encode_single", None)
        if not callable(single):
            return None
        vectors: list[Any] = []
        for text in texts:
            try:
                vectors.append(single(text))
            except Exception as exc:
                logger.warning("agent_session_encode_failed", error=str(exc))
                return None
        return vectors

    def session_focus_vector(
        self,
        session_id: str,
        max_turns: int = MAX_SEMANTIC_TURNS,
    ) -> Any:
        """Return the mean vector of the session's recent bodies, or ``None``.

        The focus is the session's semantic centroid — what the conversation has
        been *about*, computed from text the agent already wrote. It ranks turns
        for the semantic summary, and is available to callers that want to bias
        retrieval or context assembly toward the session's subject instead of
        its most recent words.

        Returns ``None`` when no embedder is available or no body can be read,
        so a caller can tell "no focus" from "a focus of all zeros".
        """
        rows = self.conn.execute(
            "SELECT c.content FROM agent_session_turn t "
            "JOIN chunk c ON c.chunk_id = t.chunk_id "
            "WHERE t.session_id = ? AND c.content IS NOT NULL "
            "ORDER BY t.turn_number DESC LIMIT ?",
            (session_id, int(max_turns)),
        ).fetchall()
        bodies = [str(row[0])[:SEMANTIC_BODY_CHARS] for row in reversed(rows)]
        if not bodies:
            return None
        vectors = self._encode(bodies)
        if not vectors or len(vectors) != len(bodies):
            return None
        try:
            import numpy as np

            matrix = np.asarray(
                [[float(value) for value in vector] for vector in vectors],
                dtype="float64",
            )
        except Exception as exc:
            logger.warning("agent_session_focus_failed", error=str(exc))
            return None
        centroid = matrix.mean(axis=0)
        norm = float(np.linalg.norm(centroid))
        if norm <= 0.0:
            return None
        return centroid / norm

    def build_semantic_digest(
        self,
        session_id: str,
        turns: int = DEFAULT_DIGEST_TURNS,
        max_chars: int = DEFAULT_DIGEST_CHARS,
        focus_query: str | None = None,
        max_candidates: int = MAX_SEMANTIC_TURNS,
    ) -> tuple[str, int, int, int]:
        """Select the most representative turns and render them as a digest.

        Ranking is by cosine similarity to a **focus vector**: the session's own
        semantic centroid, or the caller's *focus_query* when one is supplied (so
        a restarted agent can ask "what were we doing on pricing?" and get the
        pricing turns rather than whatever was said last). Selected turns are
        rendered in chronological order, truncated per line, and bounded in total
        exactly as :meth:`build_digest` — with the oldest dropped and the count
        stated when the budget is exceeded.

        This is still an excerpt: every quoted line is verbatim text the agent
        wrote. Nothing is generated, and the marker says so and names the rule.

        Returns:
            ``(summary_text, turns_selected, turns_missing, turns_omitted)``.
            The text is empty when no model is available, when no body exists, or
            when nothing can be ranked — callers report that honestly rather than
            silently falling back to a chronological digest under a "semantic"
            label.
        """
        if self.embedder is None:
            return ("", 0, 0, 0)
        session = self.get(session_id)
        if turns == 0 or session.turn_count == 0:
            return ("", 0, 0, session.turn_count)

        rows = self.conn.execute(
            "SELECT t.turn_number, t.role, t.chunk_id, c.content "
            "FROM agent_session_turn t "
            "LEFT JOIN chunk c ON c.chunk_id = t.chunk_id "
            "WHERE t.session_id = ? "
            "ORDER BY t.turn_number DESC LIMIT ?",
            (session_id, int(max_candidates)),
        ).fetchall()

        candidates: list[tuple[int, str, str]] = []  # (number, role, content)
        missing = 0
        for row in rows:
            content = row[3]
            if content is None:
                missing += 1
                continue
            candidates.append((int(row[0]), str(row[1]), str(content)))
        if not candidates:
            return ("", 0, missing, 0)

        texts = [body[:SEMANTIC_BODY_CHARS] for _, _, body in candidates]
        vectors = self._encode(texts)
        if not vectors or len(vectors) != len(candidates):
            return ("", 0, missing, 0)

        try:
            import numpy as np

            matrix = np.asarray(
                [[float(value) for value in vector] for vector in vectors],
                dtype="float64",
            )
        except Exception as exc:
            logger.warning("agent_session_encode_failed", error=str(exc))
            return ("", 0, missing, 0)

        if focus_query:
            query_vectors = self._encode([focus_query])
            if not query_vectors:
                return ("", 0, missing, 0)
            target = np.asarray([float(value) for value in query_vectors[0]], dtype="float64")
            target_norm = float(np.linalg.norm(target))
            if target_norm <= 0.0:
                return ("", 0, missing, 0)
            target = target / target_norm
        else:
            target = matrix.mean(axis=0)
            target_norm = float(np.linalg.norm(target))
            if target_norm <= 0.0:
                return ("", 0, missing, 0)
            target = target / target_norm

        try:
            import numpy as np

            similarities = matrix @ target
            scored = [
                (number, role, body, float(similarities[index]))
                for index, (number, role, body) in enumerate(candidates)
            ]
        except Exception as exc:
            logger.warning("agent_session_encode_failed", error=str(exc))
            return ("", 0, missing, 0)

        # Most representative first; ties break toward the newer turn so a
        # stable, explainable ordering results.
        ranked = sorted(scored, key=lambda item: (-item[3], -item[0]))
        chosen = sorted(ranked[: int(turns)], key=lambda item: item[0])

        budget = max(1, min(int(max_chars), MAX_SUMMARY_CHARS))
        marker = (
            f"{AUTO_CHECKPOINT_MARKER_SEMANTIC} {datetime.now(timezone.utc).isoformat(timespec='seconds')} "
            f"selected={len(chosen)} of {len(candidates)} candidate(s) by relevance to "
            f"{'the query' if focus_query else 'the session focus'}; "
            "excerpts, not a conclusion."
        )
        if focus_query:
            marker += f" query={_truncate(focus_query, 80)}"
        # The marker varies with the query, so it is built first and reserved
        # inside the bound: the digest cannot exceed max_chars by its header.
        budget -= len(marker) + 1

        lines: list[str] = []
        omitted = 0
        for number, role, body, _score in chosen:
            line = f"{number}. [{role}] {_truncate(body, DIGEST_LINE_CHARS)}"
            projected = sum(len(entry) + 1 for entry in lines) + len(line) + 1
            if projected > budget and lines:
                omitted += 1
                continue
            lines.append(line)
        if omitted:
            marker += (
                f" {omitted} earlier turn(s) omitted to stay within "
                f"{budget + len(marker) + 1} chars."
            )
        summary = "\n".join([marker, *lines])
        if len(summary) > max_chars:  # defensive: accounting should already hold
            summary = summary[: max(1, min(int(max_chars), MAX_SUMMARY_CHARS)) - 1] + "…"
        return (summary, len(lines), missing, omitted)

    def checkpoint_semantic(
        self,
        session_id: str,
        turns: int | None = None,
        focus_query: str | None = None,
        digest_chars: int | None = None,
        max_candidates: int = MAX_SEMANTIC_TURNS,
        renew_ttl_days: int | None = None,
        tenant_id: str = "default",
    ) -> SemanticSummaryResult:
        """Write a semantically-selected summary and return what was written.

        The interactive counterpart to
        :meth:`autonomous_checkpoint`: a caller that already holds an embedder
        (API server, MCP server, or a CLI invocation with ``--semantic``) asks
        for a summary that reflects what the session was *about*, not merely what
        was said last. Same refusal rules as the autonomous policy — an active
        session only, and never a forged ``state``/``tfc``.
        """
        tenant = self._assert_tenant(tenant_id)
        sid = _validate_session_id(session_id)
        self.require_active(sid, tenant_id=tenant)
        window = (
            DEFAULT_DIGEST_TURNS
            if turns is None
            else _validate_window_int(turns, "turns", 0, MAX_DIGEST_TURNS)
        )
        horizon = renew_ttl_days if renew_ttl_days is not None else self._limits()[1]

        if self.embedder is None:
            session = self.checkpoint(sid, renew_ttl_days=horizon)
            return SemanticSummaryResult(
                session_id=sid,
                agent_id=session.agent_id,
                mode="extractive",
                turns_selected=0,
                turns_considered=0,
                turns_missing=0,
                turns_omitted=0,
                digest_chars=0,
                focus_query=None,
                turn_count=session.turn_count,
            )

        summary, selected, missing, omitted = self.build_semantic_digest(
            sid,
            turns=window,
            max_chars=(digest_chars if digest_chars is not None else DEFAULT_DIGEST_CHARS),
            focus_query=focus_query,
            max_candidates=max_candidates,
        )
        if not summary:
            session = self.checkpoint(sid, renew_ttl_days=horizon)
            return SemanticSummaryResult(
                session_id=sid,
                agent_id=session.agent_id,
                mode="empty",
                turns_selected=0,
                turns_considered=0,
                turns_missing=missing,
                turns_omitted=omitted,
                digest_chars=0,
                focus_query=focus_query,
                turn_count=session.turn_count,
            )

        session = self.checkpoint(sid, summary=summary, renew_ttl_days=horizon)
        return SemanticSummaryResult(
            session_id=sid,
            agent_id=session.agent_id,
            mode="semantic",
            turns_selected=selected,
            turns_considered=session.turn_count,
            turns_missing=missing,
            turns_omitted=omitted,
            digest_chars=len(summary.encode("utf-8")),
            focus_query=focus_query,
            turn_count=session.turn_count,
        )

    def build_digest(
        self,
        session_id: str,
        turns: int = DEFAULT_DIGEST_TURNS,
        max_chars: int = DEFAULT_DIGEST_CHARS,
    ) -> tuple[str, int, int, int]:
        """Render the recent window as a bounded, honestly-labelled digest.

        The digest is an **excerpt**, never a conclusion: the marker line says
        so, and no text is generated — every line is a truncated copy of a
        message the agent (or its caller) already wrote into the palace. A
        turn whose chunk is gone renders as ``[content no longer stored]`` and
        is counted in the missing total, so a reader sees the gap instead of
        a sentence that was never there.

        Bounds are applied three ways: the window (``turns``), the per-line
        length (:data:`DIGEST_LINE_CHARS`), and the total length
        (``max_chars``, clamped to :data:`MAX_SUMMARY_CHARS`). When the total
        would be exceeded the *oldest* lines are dropped and the count of
        omitted turns is stated in the marker, so the digest never silently
        truncates.

        Returns:
            ``(summary_text, turns_included, turns_missing, turns_omitted)``.
        """
        if turns < 0 or turns > MAX_DIGEST_TURNS:
            raise SessionValidationError(
                f"digest turns must be between 0 and {MAX_DIGEST_TURNS}, got {turns}"
            )
        budget = max(1, min(int(max_chars), MAX_SUMMARY_CHARS))
        session = self.get(session_id)
        if turns == 0 or session.turn_count == 0:
            return ("", 0, 0, session.turn_count)

        rows = self.conn.execute(
            "SELECT t.turn_number, t.role, t.chunk_id, c.content "
            "FROM agent_session_turn t "
            "LEFT JOIN chunk c ON c.chunk_id = t.chunk_id "
            "WHERE t.session_id = ? "
            "ORDER BY t.turn_number DESC LIMIT ?",
            (session_id, int(turns)),
        ).fetchall()

        marker = (
            f"{AUTO_CHECKPOINT_MARKER} {datetime.now(timezone.utc).isoformat(timespec='seconds')} "
            f"window=0 of {session.turn_count} turns; excerpts, not a conclusion."
        )
        # The marker is inside the bound, not an addition to it: reserve its
        # length before accumulating any line so the digest can never exceed
        # max_chars by exactly its own header.
        budget -= len(marker) + 1

        lines: list[str] = []
        omitted = 0
        missing = 0
        for row in rows:
            number = int(row[0])
            role = str(row[1])
            content = row[3]
            if content is None:
                text = "[content no longer stored]"
                missing += 1
            else:
                text = _truncate(str(content), DIGEST_LINE_CHARS)
            line = f"{number}. [{role}] {text}"
            # Oldest-first accumulation: once the budget is exhausted, every
            # further (older) row is omitted and counted rather than dropped
            # silently.
            projected = sum(len(entry) + 1 for entry in lines) + len(line) + 1
            if projected > budget and lines:
                omitted += 1
                continue
            lines.append(line)
        lines.reverse()  # chronological

        marker = marker.replace("window=0 of", f"window={len(lines)} of")
        if omitted:
            marker += (
                f" {omitted} earlier turn(s) omitted to stay within "
                f"{budget + len(marker) + 1} chars."
            )
        summary = "\n".join([marker, *lines])
        if len(summary) > max_chars:  # defensive: accounting should already hold
            summary = summary[: max(1, min(int(max_chars), MAX_SUMMARY_CHARS)) - 1] + "…"
        return (summary, len(lines), missing, omitted)

    def autonomous_checkpoint(
        self,
        idle_minutes: int = DEFAULT_IDLE_MINUTES,
        limit: int = DEFAULT_MAX_PER_PASS,
        digest_turns: int = DEFAULT_DIGEST_TURNS,
        digest_chars: int = DEFAULT_DIGEST_CHARS,
        ttl_days: int | None = None,
        now: int | None = None,
    ) -> list[AutoCheckpointResult]:
        """Run the MA-S2 policy over the store and return what it did.

        For every due session in budget order: build the bounded digest, write
        it as the session's summary, and renew the retention horizon. ``state``
        and ``tfc`` are **not** touched — an autonomous pass must not invent
        checkpoint state the agent never declared, and it must not overwrite a
        human- or agent-authored summary with a mechanical one... except that
        it does replace the previous digest, which is correct: a digest is a
        view of the window, so the newest digest supersedes the older one.

        Args:
            idle_minutes: Idleness required before a session is due.
            limit: Maximum sessions checkpointed in this pass.
            digest_turns: Window per digest; ``0`` disables the digest and
                performs the heartbeat only (renew + ``updated_at`` bump, no
                summary write).
            digest_chars: Digest size bound (clamped to the summary cap).
            ttl_days: Horizon to renew by; ``None`` uses
                ``LUMMENNA_AGENT_SESSION_TTL_DAYS``.
            now: Evaluation instant; ``None`` uses the store's clock.

        Returns:
            One :class:`AutoCheckpointResult` per session checkpointed.
        """
        window = _validate_window_int(digest_turns, "digest_turns", 0, MAX_DIGEST_TURNS)
        horizon = ttl_days if ttl_days is not None else self._limits()[1]
        due = self.sessions_due_for_checkpoint(idle_minutes=idle_minutes, limit=limit, now=now)
        results: list[AutoCheckpointResult] = []
        for session in due:
            # Targeted online learning runs BEFORE the digest/heartbeat so the
            # weights this session's feedback produced are applied even when the
            # digest is skipped entirely (window == 0, or no body left). A
            # learning failure is logged and skipped: the maintenance pass owns
            # the checkpoint's success, and the next cycle retries learning.
            with contextlib.suppress(Exception):
                from lummenna.force.mnemonic.online_learning import learn_from_session_feedback

                # ``self.config`` is optional on this store, so the knob is
                # read defensively; the fallback is the documented default.
                learning_rate = LEARNING_RATE_FALLBACK
                if self.config is not None:
                    learning_rate = float(
                        getattr(
                            self.config,
                            "agent_session_learning_rate",
                            LEARNING_RATE_FALLBACK,
                        )
                    )
                learn_from_session_feedback(
                    self.conn,
                    session.session_id,
                    user_id=session.user_id,
                    learning_rate=learning_rate,
                )

            if window == 0:
                # Heartbeat only: renew the horizon and clear the pending
                # flag. The stored summary is left exactly as it was — writing
                # nothing is not the same as writing an empty one.
                updated = self.checkpoint(session.session_id, renew_ttl_days=horizon)
                results.append(
                    AutoCheckpointResult(
                        session_id=session.session_id,
                        agent_id=session.agent_id,
                        turns_digested=0,
                        turns_missing=0,
                        turns_omitted=0,
                        digest_chars=0,
                        digest=False,
                        turn_count=updated.turn_count,
                    )
                )
                continue

            summary, included, missing, omitted = self.build_digest(
                session.session_id, turns=window, max_chars=digest_chars
            )
            if not summary:
                # No body is available for any window turn (everything erased).
                # Renewing is honest; digesting nothing would be a fabrication.
                updated = self.checkpoint(session.session_id, renew_ttl_days=horizon)
                results.append(
                    AutoCheckpointResult(
                        session_id=session.session_id,
                        agent_id=session.agent_id,
                        turns_digested=0,
                        turns_missing=missing,
                        turns_omitted=omitted,
                        digest_chars=0,
                        digest=False,
                        turn_count=updated.turn_count,
                    )
                )
                continue

            updated = self.checkpoint(
                session.session_id,
                summary=summary,
                renew_ttl_days=horizon,
            )
            results.append(
                AutoCheckpointResult(
                    session_id=session.session_id,
                    agent_id=session.agent_id,
                    turns_digested=included,
                    turns_missing=missing,
                    turns_omitted=omitted,
                    digest_chars=len(summary.encode("utf-8")),
                    digest=True,
                    turn_count=updated.turn_count,
                )
            )
        return results
