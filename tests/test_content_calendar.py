"""Tests for the 200-day multiplatform content calendar generator.

These defend the four rules the generator promises, not its internals:

1. **Cadence** — every platform's weekly budget comes from ``WEEKLY_TEMPLATE``
   and is never exceeded in any calendar week.
2. **Hook fairness** — the ten hook formats appear in proportion to their reach
   multipliers, and no platform repeats a format on consecutive posts.
3. **Claim grounding** — every post's claim id resolves against the ledger, and
   every source path the ledger names exists in the repository.
4. **Determinism** — regeneration is byte-identical, so the committed CSV cannot
   silently drift from the rules in ``marketing/CONTENT-CALENDAR-SPEC.md``.
"""

from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

import pytest

from scripts import generate_content_calendar as cal

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def rows() -> list[dict[str, str]]:
    """Every calendar row, built once per test module."""
    return cal.build_rows()


@pytest.fixture(scope="module")
def committed() -> list[dict[str, str]]:
    """The committed CSV, parsed. Skips the run when it has not been generated."""
    if not cal.DEFAULT_OUTPUT.exists():
        pytest.skip(f"{cal.DEFAULT_OUTPUT.name} not generated; run the generator")
    with cal.DEFAULT_OUTPUT.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def by_platform(rows: list[dict[str, str]], platform: str) -> list[dict[str, str]]:
    """Return a platform's rows in calendar order."""
    return [row for row in rows if row["platform"] == platform]


# --------------------------------------------------------------------------- #
# 1. Cadence
# --------------------------------------------------------------------------- #


class TestCadence:
    def test_calendar_covers_exactly_200_days(self, rows):
        assert sorted({int(row["day"]) for row in rows}) == list(range(1, cal.CALENDAR_DAYS + 1))

    def test_every_day_has_at_least_one_post(self, rows):
        per_day = Counter(row["day"] for row in rows)
        assert set(per_day) == {str(day) for day in range(1, cal.CALENDAR_DAYS + 1)}
        assert min(per_day.values()) >= 1

    def test_dates_are_consecutive_from_the_start_date(self, rows):
        seen = sorted({date.fromisoformat(row["date"]) for row in rows})
        assert seen[0] == cal.START_DATE
        assert seen[-1] == cal.START_DATE + timedelta(days=cal.CALENDAR_DAYS - 1)
        for earlier, later in zip(seen, seen[1:], strict=False):
            assert (later - earlier).days == 1

    def test_no_platform_posts_twice_in_one_day(self, rows):
        posted = defaultdict(set)
        for row in rows:
            day = date.fromisoformat(row["date"])
            assert row["platform"] not in posted[day], f"double post on {day}"
            posted[day].add(row["platform"])

    @pytest.mark.parametrize("platform", cal.PLATFORMS, ids=lambda p: p.id)
    def test_weekly_budget_is_never_exceeded(self, rows, platform):
        budget = cal.weekly_budget(platform.id)
        per_week = defaultdict(int)
        for row in by_platform(rows, platform.name):
            per_week[row["iso_week"]] += 1
        over = {week: count for week, count in per_week.items() if count > budget}
        assert over == {}

    @pytest.mark.parametrize("platform", cal.PLATFORMS, ids=lambda p: p.id)
    def test_a_platform_appears_only_on_its_scheduled_weekdays(self, rows, platform):
        allowed = {index for index, day in enumerate(cal.WEEKLY_TEMPLATE) if platform.id in day}
        for row in by_platform(rows, platform.name):
            assert date.fromisoformat(row["date"]).weekday() in allowed

    def test_weekly_budget_matches_the_template(self):
        """A platform's budget must be derived from the template, never declared."""
        for platform in cal.PLATFORMS:
            expected = sum(1 for day in cal.WEEKLY_TEMPLATE if platform.id in day)
            assert cal.weekly_budget(platform.id) == expected

    def test_no_week_exceeds_the_template_size(self, rows):
        """An ISO week may be short (boundary weeks), never longer than a full week.

        200 days spans 29 ISO weeks plus a partial final one, so every week is
        either the full-run size or a boundary partial.
        """
        weeks = Counter(row["iso_week"] for row in rows)
        full = cal.posts_per_week()
        assert all(count <= full for count in weeks.values())
        assert len(weeks) == 29  # 200 days spans 28 full weeks plus a partial boundary week


# --------------------------------------------------------------------------- #
# 2. Hook fairness
# --------------------------------------------------------------------------- #


class TestHookFairness:
    def test_all_ten_formats_are_used(self, rows):
        assert {row["hook_format"] for row in rows} == set(cal.HOOK_ORDER)

    @pytest.mark.parametrize("platform", cal.PLATFORMS, ids=lambda p: p.id)
    def test_every_platform_uses_all_ten_formats(self, rows, platform):
        assert {row["hook_format"] for row in by_platform(rows, platform.name)} == set(
            cal.HOOK_ORDER
        )

    def test_hook_mix_tracks_reach_multipliers(self, rows):
        """Within 0.6 percentage points per format of its exact multiplier share.

        The smooth weighted round robin is exact over long horizons; the bound
        absorbs the per-platform seeding and the phase-independent draw. The
        meaningful assertion is the ordering: an 11.0x format never gets fewer
        posts than an 8.4x one.
        """
        counts = Counter(row["hook_format"] for row in rows)
        total = sum(counts.values())
        for hook in cal.HOOK_FORMATS:
            share = counts[hook.code] / total
            exact = hook.reach_multiplier / sum(h.reach_multiplier for h in cal.HOOK_FORMATS)
            assert abs(share - exact) < 0.006, hook.code

    def test_higher_multiplier_never_scores_fewer_posts(self, rows):
        counts = Counter(row["hook_format"] for row in rows)
        ordered = sorted(cal.HOOK_FORMATS, key=lambda hook: (-hook.reach_multiplier, hook.code))
        for heavier, lighter in zip(ordered, ordered[1:], strict=False):
            assert counts[heavier.code] >= counts[lighter.code], (heavier.code, lighter.code)

    @pytest.mark.parametrize("platform", cal.PLATFORMS, ids=lambda p: p.id)
    def test_no_platform_repeats_a_hook_on_consecutive_posts(self, rows, platform):
        sequence = [row["hook_format"] for row in by_platform(rows, platform.name)]
        repeats = [(a, b) for a, b in zip(sequence, sequence[1:], strict=False) if a == b]
        assert repeats == []

    @pytest.mark.parametrize("platform", cal.PLATFORMS, ids=lambda p: p.id)
    def test_reach_multiplier_column_matches_the_hook(self, rows, platform):
        for row in by_platform(rows, platform.name):
            hook = cal.HOOK_BY_CODE[row["hook_format"]]
            assert float(row["reach_multiplier"]) == pytest.approx(hook.reach_multiplier)

    def test_hook_order_is_sorted_by_descending_multiplier(self):
        multipliers = [cal.HOOK_BY_CODE[code].reach_multiplier for code in cal.HOOK_ORDER]
        assert multipliers == sorted(multipliers, reverse=True)


# --------------------------------------------------------------------------- #
# 3. Claim grounding
# --------------------------------------------------------------------------- #


class TestClaimGrounding:
    def test_every_post_has_a_claim(self, rows):
        assert all(row["claim_id"] for row in rows)

    def test_every_claim_id_resolves_against_the_ledger(self, rows):
        unresolved = {row["claim_id"] for row in rows} - set(cal.CLAIMS)
        assert unresolved == set()

    def test_claim_text_and_scope_are_copied_from_the_ledger(self, rows):
        for row in rows:
            text, scope = cal.CLAIMS[row["claim_id"]]
            assert row["claim_text"] == text
            assert row["claim_scope"] == scope

    @pytest.mark.parametrize("claim_id", sorted(cal.CLAIMS), ids=lambda c: c)
    def test_ledger_source_paths_exist_in_the_repository(self, claim_id):
        """Every path a scope line names must exist, so no claim is orphaned."""
        _, scope = cal.CLAIMS[claim_id]
        named = set(re.findall(r"[\w./-]+\.(?:py|sql|json|md|toml|bicep)", scope))
        unresolved = [path for path in named if not (ROOT / path).exists()]
        assert unresolved == [], f"{claim_id} names files that do not exist: {unresolved}"

    def test_no_ledger_claim_is_left_unused(self, rows):
        used = {row["claim_id"] for row in rows}
        assert set(cal.CLAIMS) - used == set()

    def test_every_angle_is_used_at_least_once(self, rows):
        assert {row["angle_code"] for row in rows} == {angle.code for angle in cal.ANGLES}

    def test_no_unbuilt_feature_is_advertised(self, rows):
        """The calendar must not promise anything in ``PLANNED_PRO_FEATURES``."""
        for row in rows:
            body = f"{row['headline']} {row['post_body']}"
            for feature in (
                "advanced_auth",
                "scale_out",
                "team_analytics",
                "key_vault",
                "compliance_reporting",
                "sso_directory_sync",
                "backup_pitr",
                "ha_topology",
            ):
                assert feature not in body.casefold()


# --------------------------------------------------------------------------- #
# 4. Determinism
# --------------------------------------------------------------------------- #


class TestDeterminism:
    def test_regeneration_is_byte_identical(self):
        assert cal.render_csv(cal.build_rows()) == cal.render_csv(cal.build_rows())

    def test_each_day_schedules_exactly_its_template_weekday(self, rows):
        """A day's platform list must equal that weekday's template row, in order."""
        by_day: dict[str, list[str]] = {}
        for row in rows:
            by_day.setdefault(row["date"], []).append(row["platform"])
        for stated_day, platforms in by_day.items():
            weekday = date.fromisoformat(stated_day).weekday()
            expected = [cal.PLATFORM_BY_ID[pid].name for pid in cal.WEEKLY_TEMPLATE[weekday]]
            assert platforms == expected, stated_day

    def test_committed_csv_matches_regeneration(self, committed):
        assert committed == cal.build_rows()

    def test_committed_csv_header_matches_the_generator(self):
        with cal.DEFAULT_OUTPUT.open(encoding="utf-8", newline="") as handle:
            header = next(csv.reader(handle))
        assert header == list(cal.CSV_FIELDS)


# --------------------------------------------------------------------------- #
# CLI contract
# --------------------------------------------------------------------------- #


class TestCliContract:
    def test_print_mode_writes_no_file(self, tmp_path):
        target = tmp_path / "calendar.csv"
        exit_code = cal.main(["-o", str(target), "--print"])
        assert exit_code == 0
        assert not target.exists()  # --print must not also write the file

    def test_generate_creates_the_target(self, tmp_path):
        target = tmp_path / "calendar.csv"
        assert cal.main(["-o", str(target)]) == 0
        assert target.exists()
        assert len(target.read_text(encoding="utf-8").splitlines()) == len(cal.build_rows()) + 1

    def test_check_passes_immediately_after_generate(self, tmp_path):
        target = tmp_path / "calendar.csv"
        assert cal.main(["-o", str(target)]) == 0
        assert cal.main(["-o", str(target), "--check"]) == 0

    def test_check_fails_on_a_stale_file(self, tmp_path):
        target = tmp_path / "calendar.csv"
        assert cal.main(["-o", str(target)]) == 0
        target.write_text("day,date\n", encoding="utf-8")
        assert cal.main(["-o", str(target), "--check"]) == 1

    def test_check_fails_when_the_target_is_missing(self, tmp_path):
        assert cal.main(["-o", str(tmp_path / "absent.csv"), "--check"]) == 1
