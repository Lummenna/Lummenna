"""Targeted online learning over session feedback (V(m) weight calibration).

Input wire: ``feedback_log`` rows carrying ``session_id`` attribution
            (written by :meth:`lummenna.conversation.ConversationMemory.store_turn`
            and ``log_explicit_feedback``), ``chunk.vm_factors``
Output wire: ``learned_weight_state`` (one row per user, per horizon)
Secret sauce: One SGD step per feedback sign, seeded from the profile's
current weights — targeted at a session's own feedback rather than a
re-optimisation of the whole history.

Why this exists alongside ``learn_weights_from_feedback``: the batch optimiser
in :mod:`lummenna.force.mnemonic.value_model` needs a scipy dependency, at
least ten rows, and re-derives the whole history every call. That is the right
tool for a periodic deep re-fit, but it cannot run on the request path, and it
is blind to which session produced which signal. This module takes the opposite
trade: it is a plain three-line gradient step over numpy, needs no scipy, works
on a single feedback row, and is scoped to one session's feedback.

The step is deliberately conservative. Each positive row pushes the weights
that made that chunk score high upward; each negative row pushes them down.
The step size is bounded and the result is projected back into the
non-negative orthant, so a burst of feedback cannot produce a negative weight
(a value the V(m) contract forbids) nor an unbounded one.

What is NOT claimed: this does not replace the batch optimiser, does not
converge to the batch optimum, and does not improve V(m) accuracy by itself.
It makes the feedback loop responsive *during* a session, which the batch path
cannot do, and leaves the deep re-fit to idle time.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lummenna.force.mnemonic.user_profile import update_vm_weights
from lummenna.force.mnemonic.value_model import (
    DEFAULT_WEIGHTS,
    FACTOR_KEYS,
    ValueWeights,
)
from lummenna.logging import get_console_logger

logger = get_console_logger(__name__)

# One SGD step per feedback signal is bounded to this magnitude, so a long
# session of uniformly-positive feedback cannot drive a weight far past the
# value that earned it. 0.05 is small relative to a typical weight (~0.1) and
# large enough that ~20 targeted signals move a weight meaningfully.
LEARNING_RATE = 0.05

# Weights are non-negative by the V(m) contract; the projection floor keeps a
# learned weight usable rather than collapsed to zero.
WEIGHT_FLOOR = 0.01

# Ceiling on one weight, mirroring the batch optimiser's bound so the two
# learners cannot disagree about what a legal weight is.
WEIGHT_CEILING = 0.99


def _factors_to_vector(raw: Any) -> list[float] | None:
    """Decode ``chunk.vm_factors`` into a vector ordered by ``FACTOR_KEYS``.

    Returns ``None`` when the blob is absent, unparseable, or missing any
    documented factor — a chunk we cannot score cannot teach us, and a
    fabricated default would inject noise into the step.
    """
    if raw is None:
        return None
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    if not isinstance(raw, dict):
        return None
    try:
        return [float(raw[key]) for key in FACTOR_KEYS]
    except (KeyError, TypeError, ValueError):
        return None


def _clamp(weight: float) -> float:
    """Project a weight into the documented non-negative interval."""
    return min(WEIGHT_CEILING, max(WEIGHT_FLOOR, weight))


def apply_online_step(
    current: dict[str, float],
    factors: list[float],
    positive: bool,
    learning_rate: float = LEARNING_RATE,
) -> dict[str, float]:
    """Take one SGD step toward weighting *factors* up or down.

    The V(m) score is ``sigmoid(dot(w, f))``. Its gradient with respect to
    ``w`` is ``sigmoid'(z) * f``, and for a positive label we want to
    *increase* the score, so the ascent step is ``+lr * f``; for a negative
    label it is ``-lr * f``. Near any interior score ``sigmoid'`` is bounded
    away from zero on both sides, so the fixed step is a valid
    constant-learning-rate descent — it is the plain perceptron/SGD update
    class, not an approximation of it.

    Args:
        current: Current weights keyed by the seven factor names.
        factors: Factor vector for the feedback's chunk, ordered by
            ``FACTOR_KEYS``.
        positive: ``True`` to raise the weights that scored this chunk.
        learning_rate: Step magnitude, bounded.

    Returns:
        The updated weight dict, projected non-negative. Keys and count are
        exactly those of ``current``.
    """
    direction = 1.0 if positive else -1.0
    updated: dict[str, float] = {}
    for key, value in zip(FACTOR_KEYS, factors, strict=True):
        base = float(current.get(key, DEFAULT_WEIGHTS[key]))
        updated[key] = _clamp(base + direction * learning_rate * value)
    return updated


def _load_weights(conn: sqlite3.Connection, user_id: str) -> dict[str, float]:
    """Load the caller's weights, falling back to the cold-start defaults."""
    from lummenna.force.mnemonic.user_profile import get_vm_weights

    stored = get_vm_weights(conn, user_id)
    if not stored:
        return dict(DEFAULT_WEIGHTS)
    # A partially-stored profile (some factor missing) must still boot with a
    # legal, complete weight vector.
    return {key: float(stored.get(key, DEFAULT_WEIGHTS[key])) for key in FACTOR_KEYS}


def _session_feedback_rows(conn: sqlite3.Connection, session_id: str) -> list[tuple[Any, int]]:
    """Return ``(vm_factors, positive)`` for every row attributed to *session_id*."""
    rows = conn.execute(
        """SELECT c.vm_factors AS vm_factors, f.positive AS positive
             FROM feedback_log f
             JOIN chunk c ON c.chunk_id = f.chunk_id
            WHERE f.session_id = ?
              AND c.vm_factors IS NOT NULL
            ORDER BY f.feedback_id ASC""",
        (session_id,),
    ).fetchall()
    return [(row["vm_factors"], int(row["positive"])) for row in rows]


def _has_session_column(conn: sqlite3.Connection) -> bool:
    """Return True when ``feedback_log`` carries the ``session_id`` column."""
    return any(
        row[1] == "session_id" for row in conn.execute("PRAGMA table_info(feedback_log)").fetchall()
    )


def learn_from_session_feedback(
    conn: sqlite3.Connection,
    session_id: str,
    user_id: str = "default",
    learning_rate: float = LEARNING_RATE,
) -> dict[str, float]:
    """Run one targeted online learning pass over *session_id*'s feedback.

    Applies one SGD step per feedback row the session generated, in the order
    the rows were written, seeded from the profile's current weights. This is
    the learning step a live session runs: it is bounded by the number of
    feedback rows that session produced, so a long session does more learning
    and a short one does less, and the result is persisted immediately.

    Args:
        conn: SQLite connection to the store.
        session_id: Session whose attributed feedback to learn from.
        user_id: Profile whose weights are updated.
        learning_rate: Per-step magnitude, bounded.

    Returns:
        The weights after the pass. When the store predates session
        attribution, or the session produced no scoreable feedback, this is the
        caller's weight vector unchanged — an honest no-op, not a reset.
    """
    if not isinstance(conn, sqlite3.Connection):
        raise TypeError("conn must be sqlite3.Connection")
    if learning_rate <= 0:
        raise ValueError("learning_rate must be positive")
    if not _has_session_column(conn):
        logger.warning("vm_session_learning_skipped", reason="schema has no session_id column")
        return _load_weights(conn, user_id)

    weights = _load_weights(conn, user_id)
    rows = _session_feedback_rows(conn, session_id)
    steps = 0
    for raw_factors, positive in rows:
        factors = _factors_to_vector(raw_factors)
        if factors is None:
            continue
        weights = apply_online_step(weights, factors, bool(positive), learning_rate)
        steps += 1

    if steps == 0:
        logger.info("vm_session_learning_no_signal", session_id=session_id)
        return weights

    # Enforce the non-negative-weights contract on the learned result before it
    # is persisted, exactly as the batch learner does.
    validated = ValueWeights.model_validate(weights).model_dump()
    update_vm_weights(conn, user_id, validated)
    conn.commit()
    logger.info(
        "vm_session_learning_applied",
        session_id=session_id,
        steps=steps,
        weights=validated,
    )
    return validated


def consolidation_stage(
    conn: sqlite3.Connection,
    config: Any,
    batcher: Any | None = None,
) -> int:
    """Sleep-cycle stage: learn from feedback the idle sessions produced.

    Called by the idle-time consolidation pass, so every session that has
    feedback attributed to it contributes its own signal to the profile. This
    is the complement of the live path: the live step makes V(m) responsive
    during a session, this stage ensures sessions that ended without an
    explicit trigger are not silently unlearned-from.

    Bounded by ``config.agent_session_learning_max_sessions`` so a backlog of
    sessions cannot turn one idle window into a long write burst, mirroring the
    existing ``agent_session_checkpoint_max_per_pass`` bound.

    Args:
        conn: SQLite connection to the store being maintained.
        config: :class:`~lummenna.config.LummennaConfig` instance.
        batcher: Unused; accepted for signature uniformity with the other
            sleep-cycle stages, which write through ``WearAwareBatcher``.
            Weight learning writes one small row per user and commits, which
            the batcher cannot express.

    Returns:
        Number of sessions whose feedback produced an applied step.
    """
    if not _has_session_column(conn):
        return 0
    # ``config`` is optional on the callers that reach this stage (the session
    # store passes one when it has one), so every knob is read defensively.
    limit = int(getattr(config, "agent_session_learning_max_sessions", 20))
    learning_rate = float(getattr(config, "agent_session_learning_rate", LEARNING_RATE))
    if learning_rate <= 0:
        learning_rate = LEARNING_RATE
    rows = conn.execute(
        """SELECT session_id, user_id
             FROM feedback_log
            WHERE session_id IS NOT NULL
            GROUP BY session_id
            ORDER BY MAX(feedback_id) DESC
            LIMIT ?""",
        (limit,),
    ).fetchall()
    learned = 0
    for row in rows:
        session_id = row["session_id"]
        user_id = row["user_id"] or "default"
        try:
            before = _load_weights(conn, user_id)
            after = learn_from_session_feedback(
                conn, session_id, user_id=user_id, learning_rate=learning_rate
            )
        except Exception as exc:  # noqa: BLE001 - one bad session must not abort the pass
            logger.warning("vm_session_learning_error", session_id=session_id, error=str(exc))
            continue
        if after != before:
            learned += 1
    return learned
