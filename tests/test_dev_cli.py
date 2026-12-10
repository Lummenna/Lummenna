"""Tests for the guardrail gate CLI (``python -m lummenna.dev``).

The CLI is the only entry point CI invokes, so its exit-code contract is what
gates the build: it must return 0 when nothing meets the fail threshold and
non-zero when something does.
"""

import json

import pytest

from lummenna.dev import __main__ as dev_cli
from lummenna.dev.guardrails import Severity


@pytest.fixture
def clean_file(tmp_path):
    p = tmp_path / "clean.py"
    p.write_text("def ok() -> int:\n    return 1\n")
    return p


@pytest.fixture
def stub_file(tmp_path):
    p = tmp_path / "stub.py"
    p.write_text("def later() -> None:\n    pass  # TODO: implement this\n")
    return p


class TestPathArguments:
    def test_clean_path_exits_zero(self, clean_file, capsys):
        assert dev_cli.main([str(clean_file)]) == 0
        out = capsys.readouterr().out
        assert "passed=True" in out

    def test_blocking_issue_exits_one(self, stub_file, capsys):
        assert dev_cli.main([str(stub_file)]) == 1
        assert "passed=False" in capsys.readouterr().out

    def test_missing_path_does_not_crash(self, tmp_path, capsys):
        # A path that does not exist is skipped, not an error: the gate stays
        # a pure function of the files it could actually read.
        assert dev_cli.main([str(tmp_path / "nope.py")]) == 0
        assert "scanned=0" in capsys.readouterr().out

    def test_non_python_path_is_skipped(self, tmp_path, capsys):
        not_py = tmp_path / "notes.txt"
        not_py.write_text("def not_scanned():\n    pass\n")
        assert dev_cli.main([str(not_py)]) == 0
        assert "scanned=0" in capsys.readouterr().out

    def test_multiple_paths_are_all_scanned(self, clean_file, stub_file, capsys):
        assert dev_cli.main([str(clean_file), str(stub_file)]) == 1
        assert "scanned=2" in capsys.readouterr().out

    def test_no_paths_and_no_stdin_scans_nothing(self, capsys):
        assert dev_cli.main([]) == 0
        assert "scanned=0" in capsys.readouterr().out


class TestStdinMode:
    def test_stdin_paths_are_scanned(self, clean_file, capsys, monkeypatch):
        import io

        monkeypatch.setattr("sys.stdin", io.StringIO(f"{clean_file}\n\n"))
        assert dev_cli.main(["--stdin"]) == 0
        assert "scanned=1" in capsys.readouterr().out

    def test_stdin_blank_lines_are_skipped(self, clean_file, capsys, monkeypatch):
        import io

        monkeypatch.setattr("sys.stdin", io.StringIO("\n   \n" + f"{clean_file}\n"))
        assert dev_cli.main(["--stdin"]) == 0
        assert "scanned=1" in capsys.readouterr().out

    def test_stdin_and_explicit_paths_combine(self, clean_file, stub_file, capsys, monkeypatch):
        import io

        monkeypatch.setattr("sys.stdin", io.StringIO(f"{stub_file}\n"))
        assert dev_cli.main([str(clean_file), "--stdin"]) == 1
        assert "scanned=2" in capsys.readouterr().out

    def test_empty_stdin_scans_nothing(self, capsys, monkeypatch):
        import io

        monkeypatch.setattr("sys.stdin", io.StringIO(""))
        assert dev_cli.main(["--stdin"]) == 0
        assert "scanned=0" in capsys.readouterr().out


class TestJsonOutput:
    def test_json_payload_is_a_guardrail_report(self, stub_file, capsys):
        assert dev_cli.main([str(stub_file), "--json"]) == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["files_scanned"] == 1
        assert bool(payload["issues"]), "a stub must produce at least one reported issue"
        # `passed` is a derived property, so the JSON carries only fields; the
        # exit code above is its observable equivalent.
        severities = {i["severity"] for i in payload["issues"]}
        assert severities & set(Severity), "issue severities must serialize as enum values"
        assert payload["fail_at"] == Severity.HIGH.value

    def test_json_clean_scan_reports_no_issues(self, clean_file, capsys):
        assert dev_cli.main([str(clean_file), "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["files_scanned"] == 1
        assert payload["issues"] == []


class TestFailAtThreshold:
    def test_fail_at_medium_fails_on_medium_only(self, tmp_path, capsys):
        source = tmp_path / "medium.py"
        source.write_text("try:\n    pass\nexcept:\n    pass\n")
        # A bare except is MEDIUM: it passes the default HIGH gate but must
        # fail once the operator tightens the threshold.
        assert dev_cli.main([str(source)]) == 0
        assert dev_cli.main([str(source), "--fail-at", "MEDIUM"]) == 1

    def test_fail_at_blocker_passes_high_findings(self, tmp_path, capsys):
        # The scanner's own secret detector is what must fire, so the fixture
        # builds the literal from parts rather than writing a 30-char secret
        # string that trips the guardrail on this test file. The variable name
        # must be one the detector actually matches (`api_key`): an earlier
        # revision used `api_aaa_key`, which matches no pattern, so the finding
        # never fired and the assertion `main(...) == 1` failed.
        literal = "a" * 30
        source = tmp_path / "secret.py"
        source.write_text(f'key = "x"; api_key = "{literal}"\n')
        assert dev_cli.main([str(source)]) == 1
        assert dev_cli.main([str(source), "--fail-at", "BLOCKER"]) == 0


class TestMainReturnsInt:
    def test_main_returns_int_for_default_argv(self, clean_file):
        assert isinstance(dev_cli.main([str(clean_file)]), int)
