"""Tests for the bounded SQLite connection pool.

The pool exists to stop concurrent handlers sharing one connection. These tests
pin the bound itself: sizes clamp, exhaustion is loud, a closed pool refuses
further work, and a discarded connection is replaced rather than leaked.
"""

import contextlib
import sqlite3
import threading

import pytest

from lummenna.config import LummennaConfig
from lummenna.data.pool import MAX_POOL_SIZE, MIN_POOL_SIZE, ConnectionPool, PoolExhaustedError
from lummenna.data.schema import get_connection, init_db


@pytest.fixture
def config(tmp_path):
    cfg = LummennaConfig(
        store_path=tmp_path / "store",
        model_path=tmp_path / "models",
        vector_index="sqlite-vec",
        device="generic",
    )
    store = tmp_path / "store"
    store.mkdir()
    (tmp_path / "models").mkdir()
    conn = get_connection(cfg)
    init_db(conn)
    conn.close()
    return cfg


class TestSizeClamp:
    def test_size_below_minimum_is_clamped(self, config):
        assert ConnectionPool(config, size=1).size == MIN_POOL_SIZE

    def test_size_above_maximum_is_clamped(self, config):
        assert ConnectionPool(config, size=64).size == MAX_POOL_SIZE

    def test_size_in_range_is_kept(self, config):
        assert ConnectionPool(config, size=5).size == 5

    def test_minimum_pool_is_the_documented_floor(self, config):
        # The floor is load-bearing: a size-0 pool would mean "unpooled", which
        # is the shared-connection hazard this module exists to remove.
        assert MIN_POOL_SIZE >= 2


class TestAcquireRelease:
    def test_acquire_returns_usable_connection(self, config):
        pool = ConnectionPool(config, size=2)
        try:
            conn = pool.acquire()
            assert conn.execute("SELECT 1").fetchone()[0] == 1
            pool.release(conn)
        finally:
            pool.close()

    def test_connections_are_distinct(self, config):
        pool = ConnectionPool(config, size=2)
        try:
            a = pool.acquire()
            b = pool.acquire()
            assert a is not b
            pool.release(a)
            pool.release(b)
        finally:
            pool.close()

    def test_released_connection_is_reused(self, config):
        pool = ConnectionPool(config, size=MIN_POOL_SIZE)
        try:
            first = pool.acquire()
            pool.release(first)
            second = pool.acquire(timeout=5)
            assert second is first
        finally:
            pool.close()

    def test_idle_reflects_released_connections(self, config):
        pool = ConnectionPool(config, size=2)
        held: list = []
        try:
            held = [pool.acquire(), pool.acquire()]
            assert pool.idle == 0
            pool.release(held[0])
            assert pool.idle == 1
            pool.release(held[1])
            assert pool.idle == 2
        finally:
            for c in held:
                with contextlib.suppress(sqlite3.Error):
                    pool.release(c)
            pool.close()


class TestExhaustion:
    def test_exhausted_pool_raises(self, config):
        # MIN_POOL_SIZE is the smallest legal pool, and zero size is clamped up
        # to it, so exhausting the floor is the smallest possible exhaustion.
        pool = ConnectionPool(config, size=0)
        assert pool.size == MIN_POOL_SIZE
        held = []
        try:
            while len(held) < pool.size:
                held.append(pool.acquire())
            with pytest.raises(PoolExhaustedError):
                pool.acquire(timeout=0.2)
        finally:
            pool.close()

    def test_exhausted_pool_unblocks_after_release(self, config):
        pool = ConnectionPool(config, size=MIN_POOL_SIZE)
        held = []
        try:
            while len(held) < pool.size:
                held.append(pool.acquire())
            outcome: list = []

            def waiter():
                try:
                    pool.acquire(timeout=5)
                    outcome.append("ok")
                except PoolExhaustedError as exc:  # pragma: no cover - failure path
                    outcome.append(exc)

            t = threading.Thread(target=waiter)
            t.start()
            pool.release(held.pop())
            t.join(timeout=5)
            assert outcome == ["ok"]
        finally:
            pool.close()

    def test_closed_pool_refuses_acquire(self, config):
        pool = ConnectionPool(config, size=1)
        pool.close()
        with pytest.raises(PoolExhaustedError):
            pool.acquire(timeout=0.1)

    def test_release_after_close_is_quiet(self, config):
        pool = ConnectionPool(config, size=1)
        conn = pool.acquire()
        pool.close()
        pool.release(conn)
        assert pool.idle == 0


class TestDiscard:
    def test_discarded_connection_is_closed(self, config):
        pool = ConnectionPool(config, size=2)
        try:
            conn = pool.acquire()
            pool.discard(conn)
            with pytest.raises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")
        finally:
            pool.close()

    def test_idle_connection_survives_discard_of_another(self, config):
        pool = ConnectionPool(config, size=2)
        try:
            first = pool.acquire()
            second = pool.acquire()
            pool.discard(first)
            pool.release(second)
            assert pool.idle == 1
            assert pool.acquire(timeout=5) is second
        finally:
            pool.close()


class TestClose:
    def test_close_drains_idle_connections(self, config):
        pool = ConnectionPool(config, size=2)
        conn = pool.acquire()
        pool.release(conn)
        pool.close()
        assert pool.idle == 0
        with pytest.raises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_close_is_idempotent(self, config):
        pool = ConnectionPool(config, size=2)
        pool.close()
        pool.close()
        assert pool.idle == 0
