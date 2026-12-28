# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2025-2026 QuantumindSSI. All rights reserved.
"""S1: Community cryptography primitives.

Provides the process-local replay-nonce store and its interface. These are
Community infrastructure — nothing here is Pro-gated.
"""

from __future__ import annotations

import base64
import hashlib
import heapq
from typing import Protocol


class ReplayStoreError(RuntimeError):
    """A replay-nonce store could not answer a replay question.

    Raised instead of returning a verdict when the backing store is unreachable
    or refuses a write. Verification treats this as fatal for the frame: an
    unanswerable replay check must reject, never accept, because accepting would
    silently downgrade the transport to timestamp-window-only protection at the
    exact moment the operator has least visibility.

    Deliberately not a ``ValueError``: callers distinguish "this frame is bad"
    (``ValueError``) from "this node cannot currently police replays"
    (``ReplayStoreError``), because the two need different operational responses.
    """


class ReplayNonceStore(Protocol):
    """A set of recently-seen frame nonces with a bounded retention horizon.

    Implementations must make :meth:`record_if_unseen` atomic with respect to
    concurrent callers: two callers presenting the same nonce must not both
    receive ``True``, or a replayed frame is accepted by both.
    """

    def record_if_unseen(self, nonce: bytes, expires_at: int) -> bool:
        """Record *nonce* and report whether it was previously unseen.

        Args:
            nonce: Opaque nonce bytes identifying one frame.
            expires_at: Unix timestamp after which the nonce may be discarded,
                because the frame carrying it can no longer be accepted anyway.

        Returns:
            True if the nonce was not present (the frame is fresh), False if it
            was already recorded (the frame is a replay).

        Raises:
            ReplayStoreError: If the store cannot service the request.
        """
        ...

    def prune(self, now: int) -> int:
        """Drop every nonce whose ``expires_at`` is at or before *now*.

        Returns:
            The number of nonces dropped.

        Raises:
            ReplayStoreError: If the store cannot service the request.
        """
        ...


#: Hard ceiling on the process-local nonce set. Retention is normally driven by
#: expiry (see :class:`InMemoryNonceStore`), so this only binds when frames
#: arrive faster than the replay window can retire them — i.e. under flood.
DEFAULT_MAX_NONCES: int = 100_000


class InMemoryNonceStore:
    """Process-local replay-nonce store. Fast, and lost on restart.

    This is the Community default and satisfies the threat model Beam is scoped
    to: a trusted LAN where an attacker capturing a frame must replay it inside
    the signing window. It does **not** survive a restart, so a frame captured
    seconds before a crash can be replayed once after it, for the remainder of
    its window.

    Eviction is expiry-first: nonces are retired once the frames that carry them
    have aged out of the replay window, which is exactly when they stop being
    useful to an attacker. Only if that leaves the set above ``max_entries`` are
    live nonces dropped, nearest-expiry first.
    """

    def __init__(self, max_entries: int = DEFAULT_MAX_NONCES):
        if max_entries < 1:
            raise ValueError("max_entries must be >= 1")
        self._max_entries = max_entries
        self._expiry: dict[bytes, int] = {}
        # Min-heap of (expires_at, nonce) used to find eviction candidates
        # without sorting the whole set. It may hold stale entries for nonces
        # already removed; those are skipped when popped.
        self._heap: list[tuple[int, bytes]] = []

    def __len__(self) -> int:
        return len(self._expiry)

    def record_if_unseen(self, nonce: bytes, expires_at: int) -> bool:
        if nonce in self._expiry:
            return False
        self._expiry[nonce] = expires_at
        heapq.heappush(self._heap, (expires_at, nonce))
        self._enforce_capacity()
        return True

    def prune(self, now: int) -> int:
        dropped = 0
        while self._heap and self._heap[0][0] <= now:
            _expires_at, nonce = heapq.heappop(self._heap)
            # Skip heap entries whose nonce was already evicted, and entries
            # that are stale duplicates of a still-live nonce.
            if self._expiry.get(nonce) == _expires_at:
                del self._expiry[nonce]
                dropped += 1
        return dropped

    def _enforce_capacity(self) -> None:
        """Drop nearest-expiry nonces until the set is back within its ceiling."""
        while len(self._expiry) > self._max_entries and self._heap:
            expires_at, nonce = heapq.heappop(self._heap)
            if self._expiry.get(nonce) == expires_at:
                del self._expiry[nonce]

