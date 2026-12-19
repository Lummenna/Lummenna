"""C6: Sleep-Phase Consolidation Scheduler.

Idle-time palace maintenance with zero latency impact.
"""

from __future__ import annotations

import contextlib
import json
from typing import Any

import psutil

from lummenna.config import LummennaConfig
from lummenna.data.locks import maintenance_guard
from lummenna.force.mnemonic.consolidation import run_consolidation_pass
from lummenna.logging import get_console_logger

logger = get_console_logger(__name__)

# Sentinel distinguishing "argument not injected" from an explicit None
# (None is a legitimate battery reading: desktops have no battery).
_UNSET: Any = object()


class SleepScheduler:
    """Background scheduler that runs consolidation during idle periods."""

    def __init__(self, config: LummennaConfig):
        # Background scheduler gate — Pro feature
        config.assert_licensed("background_scheduler")
        try:
            from apscheduler.schedulers.background import BackgroundScheduler
            from apscheduler.triggers.cron import CronTrigger
        except Exception as exc:
            raise RuntimeError(
                "apscheduler is required for SleepScheduler but is not installed. "
                "Install it with: pip install 'apscheduler>=3.10'"
            ) from exc

        self.config = config
        self.scheduler = BackgroundScheduler()
        self.scheduler.add_job(
            self._maybe_consolidate,
            trigger=CronTrigger(hour=3, minute=0),
            id="sleep_consolidation",
            replace_existing=True,
        )
        self.scheduler.add_job(
            self._opportunistic_check,
            trigger="interval",
            seconds=self.config.scheduler_granularity,
            id="opportunistic",
        )

    def start(self) -> None:
        """Start the background scheduler."""
        self.scheduler.start()

    def stop(self) -> None:
        """Shut down the scheduler gracefully."""
        self.scheduler.shutdown(wait=True)

    @property
    def is_running(self) -> bool:
        """Return whether the scheduler is currently running."""
        return bool(self.scheduler.running)

    def run_now(self) -> None:
        """Trigger a manual consolidation pass immediately."""
        self._maybe_consolidate()

    def _maybe_consolidate(self) -> None:
        """Run consolidation if conditions are met, catching all exceptions."""
        if not self._should_run():
            return
        logger.info("sleep_consolidation_start")
        conn = None
        batcher = None
        try:
            from lummenna.data.schema import get_connection

            conn = get_connection(self.config)
        except Exception as exc:
            logger.error("sleep_consolidation_error", stage="connect", error=str(exc))
            return

        try:
            from lummenna.sovereign.wear import WearAwareBatcher

            batcher = WearAwareBatcher(conn)
        except Exception as exc:
            logger.error("sleep_consolidation_error", stage="batcher_init", error=str(exc))
            conn.close()
            return

        # Hold one lock across the whole window. Each pass also takes it (the
        # lock is re-entrant within a process), but locking per pass alone
        # would let another process slip a pass in between ours, so decay and
        # eviction could still interleave across processes.
        with maintenance_guard(conn, "sleep_cycle") as acquired:
            if not acquired:
                conn.close()
                return

            try:
                run_consolidation_pass(self.config, batcher=batcher)
            except Exception as exc:
                logger.error("sleep_consolidation_error", stage="consolidation", error=str(exc))
                conn.close()
                return

            try:
                from lummenna.force.mnemonic.forgetting_l1_decay import ebbinghaus_decay

                ebbinghaus_decay(conn, batcher=batcher)
            except Exception as exc:
                logger.error("sleep_consolidation_error", stage="l1_decay", error=str(exc))
                conn.close()
                return

            try:
                from lummenna.force.mnemonic.forgetting_l3_budget import budget_curated_eviction

                budget_curated_eviction(conn, self.config, batcher=batcher)
            except Exception as exc:
                logger.error("sleep_consolidation_error", stage="l3_eviction", error=str(exc))
                conn.close()
                return

            try:
                from lummenna.curiosity import curiosity_probe

                curiosity_probe(conn, limit=10)
            except Exception as exc:
                logger.error("sleep_consolidation_error", stage="curiosity", error=str(exc))

            try:
                # Agent-session retention: a session whose TTL lapsed with no
                # turn and no renewal is expired here rather than accumulating
                # forever. Rows are retained (a swept session stays readable and
                # reopenable); only the status moves.
                from lummenna.sessions import AgentSessionStore

                swept = AgentSessionStore(conn).sweep_expired()
                if swept:
                    logger.info("agent_session_sweep_completed", swept=swept)
            except Exception as exc:
                logger.error("sleep_consolidation_error", stage="session_sweep", error=str(exc))

            try:
                # MA-S2 autonomous checkpoint policy, AFTER the sweep so an
                # expired session is never resurrected by a checkpoint, and
                # inside the same idle window the rest of the pass uses: a digest
                # is a bounded write of excerpts the agent already authored, so
                # it belongs with idle-time maintenance rather than on any
                # request path. Bounded by max_per_pass, so a backlog of due
                # sessions is drained across passes rather than in one burst.
                #
                # Deliberately EXTRACTIVE here: this pass is model-free by
                # design. Loading a 33 MB ONNX embedder (and its runtime) in a
                # background maintenance pass on a single-board device is a
                # standing memory cost for a summary, and the API server, the
                # MCP server, and an explicit CLI invocation already hold a
                # resident embedder. Semantic summaries are therefore available
                # on those paths (POST /v1/sessions/{id}/summarize,
                # lummenna_session_summarize, lummenna session summarize) rather
                # than silently made expensive here.
                from lummenna.sessions import AgentSessionStore

                outcomes = AgentSessionStore(conn).autonomous_checkpoint(
                    idle_minutes=self.config.agent_session_checkpoint_idle_minutes,
                    limit=self.config.agent_session_checkpoint_max_per_pass,
                    digest_turns=self.config.agent_session_digest_turns,
                    digest_chars=self.config.agent_session_digest_chars,
                    ttl_days=self.config.agent_session_ttl_days,
                )
                for outcome in outcomes:
                    logger.info(
                        "agent_session_auto_checkpointed",
                        session_id=outcome.session_id,
                        agent_id=outcome.agent_id,
                        digest=outcome.digest,
                        turns_digested=outcome.turns_digested,
                        turns_missing=outcome.turns_missing,
                        turns_omitted=outcome.turns_omitted,
                        digest_chars=outcome.digest_chars,
                    )
                    with contextlib.suppress(Exception):
                        # An audit failure must never abort a maintenance pass:
                        # the checkpoint has already committed.
                        from lummenna.audit import log_audit_event

                        log_audit_event(
                            conn=conn,
                            event_type="session_auto_checkpointed",
                            actor=outcome.agent_id,
                            resource_type="agent_session",
                            resource_id=None,
                            action="auto_checkpoint",
                            metadata_json=json.dumps(
                                {
                                    "session_id": outcome.session_id,
                                    "digest": outcome.digest,
                                    "turns_digested": outcome.turns_digested,
                                    "turns_missing": outcome.turns_missing,
                                    "turns_omitted": outcome.turns_omitted,
                                }
                            ),
                            client_ip=None,
                            request_id="sleep-cycle",
                        )
            except Exception as exc:
                logger.error(
                    "sleep_consolidation_error",
                    stage="session_auto_checkpoint",
                    error=str(exc),
                )

            try:
                # Targeted online learning over session feedback. The
                # autonomous checkpoint above already replays each due
                # session's own feedback (sessions.autonomous_checkpoint), so
                # this stage covers the remainder: sessions whose feedback was
                # logged while the process was down, or that were never due for
                # a checkpoint at all. It writes at most one small weight row
                # per user, and 0 (config) disables it outright.
                from lummenna.force.mnemonic.online_learning import consolidation_stage

                learned_sessions = consolidation_stage(conn, self.config, batcher=batcher)
                if learned_sessions:
                    logger.info("sleep_session_learning_completed", sessions=learned_sessions)
            except Exception as exc:
                logger.error(
                    "sleep_consolidation_error",
                    stage="session_online_learning",
                    error=str(exc),
                )

            try:
                # AML evaluation-data retention. The Agent Memory Leaderboard
                # contract requires stored evaluation data be deleted within 30
                # days of the run and never used for training, so the deadline
                # is enforced by the scheduler rather than by an operator
                # remembering. Deliberately runs LAST among the content stages
                # and BEFORE the batcher flush: nothing downstream may re-learn
                # from data that is being erased, and erasure is a committed
                # write rather than a queued one, so it must not be batched.
                #
                # A licence without the `compliance` entitlement cannot
                # complete the erasure path, and the stage then fails loudly
                # instead of reporting a retention it cannot prove (AGENTS.md
                # Rule 2). A deployment with nothing stored never calls it.
                from lummenna.aml import purge_expired_samples

                purged = purge_expired_samples(conn, max_age_days=self.config.aml_purge_days)
                if purged:
                    logger.warning("aml_retention_swept", purged=purged)
            except Exception as exc:
                logger.error("sleep_consolidation_error", stage="aml_retention", error=str(exc))

            try:
                if batcher and batcher.queue:
                    batcher.flush_sync(list(batcher.queue))
                    batcher.queue.clear()
            except Exception as exc:
                logger.error("sleep_consolidation_error", stage="flush", error=str(exc))

        # Backup and log rotation (wired orphaned modules)
        try:
            from lummenna.data.backup import backup_database

            backup_database(self.config.db_path)
            logger.info("backup_completed")
        except Exception as exc:
            logger.error("sleep_consolidation_error", stage="backup", error=str(exc))

        try:
            from lummenna.sovereign.log_rotation import rotate_jsonl_logs

            rotate_jsonl_logs()
            logger.info("log_rotation_completed")
        except Exception as exc:
            logger.error("sleep_consolidation_error", stage="log_rotation", error=str(exc))

        with contextlib.suppress(Exception):
            conn.close()

        logger.info("sleep_consolidation_end")

    def _opportunistic_check(
        self,
        cpu_percent: float | None = None,
        battery: Any = _UNSET,
    ) -> None:
        """Check system load and battery; trigger consolidation if idle.

        Args:
            cpu_percent: Optional injected CPU reading for testing.
            battery: Optional injected battery object for testing. Pass
                ``None`` explicitly to simulate a machine without a battery;
                leave unset to read the real sensor.
        """
        if cpu_percent is None:
            cpu_percent = psutil.cpu_percent(interval=None)
        if battery is _UNSET:
            battery = psutil.sensors_battery()
        on_ac = battery is None or battery.power_plugged
        threshold = getattr(self.config, "consolidation_cpu_percent", 10.0)
        if cpu_percent < threshold and on_ac:
            self._maybe_consolidate()

    def _should_run(self, battery: Any = _UNSET) -> bool:
        """Return True if battery state permits consolidation.

        Args:
            battery: Optional injected battery object for testing. Pass
                ``None`` explicitly to simulate a machine without a battery
                (always permitted); leave unset to read the real sensor.
        """
        if battery is _UNSET:
            battery = psutil.sensors_battery()
        threshold = getattr(self.config, "consolidation_battery_threshold", 50)
        return battery is None or battery.power_plugged or battery.percent >= threshold
