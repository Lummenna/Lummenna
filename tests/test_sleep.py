"""Tests for lummenna.sleep."""

import time
from unittest.mock import MagicMock, patch

import pytest

from lummenna.config import LummennaConfig
from lummenna.sleep import SleepScheduler


@pytest.fixture
def scheduler(tmp_path):
    """Return a SleepScheduler with a default test config."""
    config = LummennaConfig(
        vector_index="sqlite-vec",
        device="generic",
        store_path=str(tmp_path / ".lummenna-test"),
        consolidation_cpu_percent=10.0,
        consolidation_battery_threshold=50,
    )
    return SleepScheduler(config=config)


def test_scheduler_starts_and_stops(scheduler):
    """SleepScheduler should start and stop without error."""
    scheduler.start()
    assert scheduler.is_running
    scheduler.stop()
    assert not scheduler.is_running


def test_should_run_false_on_low_battery(scheduler):
    """_should_run should return False when battery is low and unplugged."""
    mock_battery = MagicMock()
    mock_battery.power_plugged = False
    mock_battery.percent = 30
    assert not scheduler._should_run(battery=mock_battery)


def test_should_run_true_on_ac_power(scheduler):
    """_should_run should return True when on AC power."""
    mock_battery = MagicMock()
    mock_battery.power_plugged = True
    mock_battery.percent = 30
    assert scheduler._should_run(battery=mock_battery)


def test_should_run_true_when_no_battery(scheduler):
    """_should_run should return True when there is no battery (desktop)."""
    assert scheduler._should_run(battery=None)


def test_opportunistic_check_triggers_when_idle(scheduler):
    """_opportunistic_check should trigger consolidation when CPU low and on AC."""
    mock_battery = MagicMock()
    mock_battery.power_plugged = True
    mock_battery.percent = 100

    with patch.object(scheduler, "_maybe_consolidate") as mock_maybe:
        scheduler._opportunistic_check(cpu_percent=5.0, battery=mock_battery)
        mock_maybe.assert_called_once()


def test_opportunistic_check_skips_when_cpu_high(scheduler):
    """_opportunistic_check should NOT trigger when CPU is above threshold."""
    mock_battery = MagicMock()
    mock_battery.power_plugged = True
    mock_battery.percent = 100

    with patch.object(scheduler, "_maybe_consolidate") as mock_maybe:
        scheduler._opportunistic_check(cpu_percent=15.0, battery=mock_battery)
        mock_maybe.assert_not_called()


def test_opportunistic_check_skips_when_on_battery(scheduler):
    """_opportunistic_check should NOT trigger when running on battery."""
    mock_battery = MagicMock()
    mock_battery.power_plugged = False
    mock_battery.percent = 100

    with patch.object(scheduler, "_maybe_consolidate") as mock_maybe:
        scheduler._opportunistic_check(cpu_percent=5.0, battery=mock_battery)
        mock_maybe.assert_not_called()


def test_run_now_calls_consolidation(scheduler):
    """run_now should manually trigger a consolidation pass.

    The battery sensor is patched to None (desktop) so the test does not
    depend on the CI/dev machine's real charge state.
    """
    with (
        patch("lummenna.sleep.run_consolidation_pass") as mock_run,
        patch("lummenna.data.schema._enforce_permissions"),
        patch("lummenna.sleep.psutil.sensors_battery", return_value=None),
    ):
        scheduler.run_now()
        mock_run.assert_called_once()
        assert mock_run.call_args.args[0] == scheduler.config


def test_exception_in_consolidation_caught_and_logged(scheduler):
    """An exception in run_consolidation_pass should be caught and logged.

    Battery sensor patched to None (desktop) for determinism.
    """
    with (
        patch("lummenna.sleep.run_consolidation_pass") as mock_run,
        patch("lummenna.data.schema._enforce_permissions"),
        patch("lummenna.sleep.psutil.sensors_battery", return_value=None),
        patch("lummenna.sleep.logger") as mock_logger,
    ):
        mock_run.side_effect = RuntimeError("boom")
        scheduler._maybe_consolidate()
        mock_logger.error.assert_called_once()
        call_kwargs = mock_logger.error.call_args.kwargs
        assert call_kwargs.get("error") == "boom"
    # The scheduler thread must not have raised


def test_scheduler_has_expected_jobs(scheduler):
    """Scheduler should have exactly the two predefined jobs."""
    job_ids = {job.id for job in scheduler.scheduler.get_jobs()}
    assert "sleep_consolidation" in job_ids
    assert "opportunistic" in job_ids


def test_sleep_cycle_sweeps_expired_agent_sessions(scheduler):
    """The sleep cycle expires lapsed agent sessions autonomously.

    Session retention is part of the maintenance pass, not an operator chore:
    a session past its TTL is swept to 'expired' (retained and reopenable —
    only the status moves) while the rest of the pass runs.
    """
    from lummenna.data.schema import get_connection
    from lummenna.sessions import AgentSessionStore

    seed = get_connection(scheduler.config)
    try:
        store = AgentSessionStore(seed)
        session = store.create(agent_id="sleep-sweep")
        seed.execute("UPDATE agent_session SET expires_at = 1")
        seed.commit()
    finally:
        seed.close()

    with (
        patch("lummenna.sleep.run_consolidation_pass"),
        patch("lummenna.data.schema._enforce_permissions"),
        patch("lummenna.sleep.psutil.sensors_battery", return_value=None),
    ):
        scheduler._maybe_consolidate()

    after = get_connection(scheduler.config)
    try:
        assert AgentSessionStore(after).get(session.session_id).status == "expired"
    finally:
        after.close()


def _seed_idle_session_with_turns(config, agent_id="sleep-checkpoint"):
    """Create a session with turns, then age it past the idle window."""
    from lummenna.data.schema import get_connection
    from lummenna.sessions import AgentSessionStore

    conn = get_connection(config)
    try:
        store = AgentSessionStore(conn)
        session = store.create(agent_id=agent_id)
        conn.execute("INSERT INTO room(name, room_type) VALUES ('r','domain')")
        cur = conn.execute(
            "INSERT INTO chunk(room_id, content, content_hash) "
            "SELECT room_id, 'decided to cap the discount', 'sleep-h' FROM room WHERE name='r'"
        )
        store.append_turn(session.session_id, role="user", chunk_id=cur.lastrowid)
        # 60 minutes of quiet. The horizon is left just clear of now: a lapsed
        # one would let the sweep (which runs before the checkpoint stage) expire
        # the session first, which is a different and separately tested rule.
        conn.execute(
            "UPDATE agent_session SET last_turn_at = last_turn_at - 3600, "
            "updated_at = updated_at - 3600, expires_at = unixepoch() + 10 "
            "WHERE session_id = ?",
            (session.session_id,),
        )
        conn.commit()
        return session.session_id
    finally:
        conn.close()


def test_sleep_cycle_runs_autonomous_checkpoint(scheduler):
    """The sleep cycle checkpoints idle, un-checkpointed work without a caller.

    This is MA-S2's whole claim: no agent, no API request, no CLI invocation —
    the maintenance pass alone writes the digest and renews the horizon.
    """
    from lummenna.data.schema import get_connection
    from lummenna.sessions import AgentSessionStore

    session_id = _seed_idle_session_with_turns(scheduler.config)

    with (
        patch("lummenna.sleep.run_consolidation_pass"),
        patch("lummenna.data.schema._enforce_permissions"),
        patch("lummenna.sleep.psutil.sensors_battery", return_value=None),
    ):
        scheduler._maybe_consolidate()

    after = get_connection(scheduler.config)
    try:
        session = AgentSessionStore(after).restore(session_id).session
        assert session.summary is not None
        assert session.summary.startswith("[auto-digest]")
        assert "excerpts, not a conclusion" in session.summary
        assert "cap the discount" in session.summary
        assert session.expires_at > int(time.time()) + 86400  # horizon renewed
        assert session.state == {}  # state is never invented by the policy
    finally:
        after.close()


def test_sleep_cycle_checkpoint_survives_stage_failure(scheduler):
    """A failing checkpoint stage logs and continues; the pass still completes."""

    _seed_idle_session_with_turns(scheduler.config)

    with (
        patch("lummenna.sleep.run_consolidation_pass"),
        patch("lummenna.data.schema._enforce_permissions"),
        patch("lummenna.sleep.psutil.sensors_battery", return_value=None),
        patch("lummenna.sleep.AgentSessionStore")
        if False
        else patch.object(
            __import__("lummenna.sessions", fromlist=["AgentSessionStore"]).AgentSessionStore,
            "autonomous_checkpoint",
            side_effect=RuntimeError("boom"),
        ),
        patch("lummenna.sleep.logger") as mock_logger,
    ):
        scheduler._maybe_consolidate()
        stages = [c.kwargs.get("stage") for c in mock_logger.error.call_args_list]
        assert "session_auto_checkpoint" in stages


def test_sweep_runs_before_checkpoint_so_lapsed_work_is_not_resurrected(scheduler):
    """Ordering guarantee: expiry is decided before any checkpoint write.

    A session that is both past its TTL *and* idle with pending turns is
    expired by the sweep and then invisible to the checkpoint stage. Reversing
    the two stages would renew a session the operator's retention policy had
    already decided to retire.
    """
    from lummenna.data.schema import get_connection
    from lummenna.sessions import AgentSessionStore

    conn = get_connection(scheduler.config)
    try:
        store = AgentSessionStore(conn)
        session = store.create(agent_id="sleep-both")
        conn.execute("INSERT INTO room(name, room_type) VALUES ('r3','domain')")
        cur = conn.execute(
            "INSERT INTO chunk(room_id, content, content_hash) "
            "SELECT room_id, 'body', 'sleep-h3' FROM room WHERE name='r3'"
        )
        store.append_turn(session.session_id, role="user", chunk_id=cur.lastrowid)
        # Lapsed TTL *and* idle: the two conditions the ordering decides between.
        conn.execute(
            "UPDATE agent_session SET expires_at = 1 WHERE session_id = ?", (session.session_id,)
        )
        conn.commit()
    finally:
        conn.close()

    with (
        patch("lummenna.sleep.run_consolidation_pass"),
        patch("lummenna.data.schema._enforce_permissions"),
        patch("lummenna.sleep.psutil.sensors_battery", return_value=None),
    ):
        scheduler._maybe_consolidate()

    after = get_connection(scheduler.config)
    try:
        session = AgentSessionStore(after).get(session.session_id)
        assert session.status == "expired"
        assert session.summary is None  # not resurrected, not digested
    finally:
        after.close()


def test_autonomous_checkpoint_never_touches_authored_summary(scheduler):
    """The policy refuses to overwrite a summary the agent wrote itself."""
    from lummenna.data.schema import get_connection
    from lummenna.sessions import AgentSessionStore

    conn = get_connection(scheduler.config)
    try:
        store = AgentSessionStore(conn)
        session = store.create(agent_id="sleep-manual")
        conn.execute("INSERT INTO room(name, room_type) VALUES ('r2','domain')")
        cur = conn.execute(
            "INSERT INTO chunk(room_id, content, content_hash) "
            "SELECT room_id, 'turn body', 'sleep-h2' FROM room WHERE name='r2'"
        )
        store.append_turn(session.session_id, role="user", chunk_id=cur.lastrowid)
        store.checkpoint(session.session_id, summary="authored conclusion")
        conn.execute(
            "UPDATE agent_session SET last_turn_at = last_turn_at - 3600, "
            "updated_at = updated_at - 3600, expires_at = unixepoch() + 10 "
            "WHERE session_id = ?",
            (session.session_id,),
        )
        conn.commit()
    finally:
        conn.close()

    with (
        patch("lummenna.sleep.run_consolidation_pass"),
        patch("lummenna.data.schema._enforce_permissions"),
        patch("lummenna.sleep.psutil.sensors_battery", return_value=None),
    ):
        scheduler._maybe_consolidate()

    after = get_connection(scheduler.config)
    try:
        session = AgentSessionStore(after).get(session.session_id)
        assert session.summary == "authored conclusion"
        assert session.status == "active"
    finally:
        after.close()


def test_opportunistic_uses_configurable_cpu_threshold():
    """_opportunistic_check should respect config.consolidation_cpu_percent."""
    config = LummennaConfig(
        vector_index="sqlite-vec",
        device="generic",
        store_path="/tmp/.lummenna-test",
        consolidation_cpu_percent=20.0,
    )
    scheduler = SleepScheduler(config=config)
    mock_battery = MagicMock()
    mock_battery.power_plugged = True

    with patch.object(scheduler, "_maybe_consolidate") as mock_maybe:
        scheduler._opportunistic_check(cpu_percent=15.0, battery=mock_battery)
        mock_maybe.assert_called_once()


def test_should_run_uses_configurable_battery_threshold():
    """_should_run should respect config.consolidation_battery_threshold."""
    config = LummennaConfig(
        vector_index="sqlite-vec",
        device="generic",
        store_path="/tmp/.lummenna-test",
        consolidation_battery_threshold=30,
    )
    scheduler = SleepScheduler(config=config)
    mock_battery = MagicMock()
    mock_battery.power_plugged = False
    mock_battery.percent = 40
    assert scheduler._should_run(battery=mock_battery)
