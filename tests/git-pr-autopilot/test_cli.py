"""Smoke tests for CLI dispatch and exit codes."""

from __future__ import annotations

import json

import pytest

import git_pr_autopilot as gpa


class TestParser:
    def test_validate_args(self):
        parser = gpa._build_parser()
        args = parser.parse_args(["validate", "--strict-lint", "--json"])
        assert args.command == "validate"
        assert args.strict_lint is True
        assert args.json is True

    def test_ship_args(self):
        parser = gpa._build_parser()
        args = parser.parse_args(["ship", "--title", "T", "--body", "B", "--yes-push"])
        assert args.title == "T"
        assert args.yes_push is True

    def test_resolve_pertinent_choices(self):
        parser = gpa._build_parser()
        args = parser.parse_args(
            ["resolve", "--thread-id", "1", "--reply", "r", "--pertinent", "true"]
        )
        assert args.pertinent == "true"

    def test_resolve_pertinent_invalid_choice_rejected(self):
        parser = gpa._build_parser()
        with pytest.raises(SystemExit):
            parser.parse_args(
                ["resolve", "--thread-id", "1", "--reply", "r", "--pertinent", "maybe"]
            )

    def test_resolve_skip_adr_flag(self):
        parser = gpa._build_parser()
        args = parser.parse_args(
            [
                "resolve", "--thread-id", "1", "--reply", "r",
                "--pertinent", "false", "--skip-adr-check",
            ]
        )
        assert args.skip_adr_check is True


class TestDispatchTable:
    def test_all_commands_have_handlers(self):
        expected = {"validate", "prepare-pr", "ship", "wait-and-review", "check-once", "resolve"}
        assert set(gpa._COMMAND_DISPATCH.keys()) == expected


class TestExitCodeConstants:
    def test_distinct_values(self):
        codes = [
            gpa.EXIT_OK,
            gpa.EXIT_RECOVERABLE,
            gpa.EXIT_CONFLICT,
            gpa.EXIT_NO_PERMISSION,
            gpa.EXIT_NETWORK,
            gpa.EXIT_CONFIG,
        ]
        assert len(set(codes)) == 6
        assert gpa.EXIT_OK == 0

    def test_expected_ordering(self):
        assert gpa.EXIT_OK < gpa.EXIT_RECOVERABLE < gpa.EXIT_CONFLICT
        assert gpa.EXIT_CONFLICT < gpa.EXIT_NO_PERMISSION < gpa.EXIT_NETWORK < gpa.EXIT_CONFIG


class TestExitWith:
    def test_exit_with_message_and_code(self, capsys):
        with pytest.raises(SystemExit) as exc:
            gpa.exit_with(gpa.EXIT_CONFIG, "bad config")
        assert exc.value.code == gpa.EXIT_CONFIG

    def test_exit_without_message(self):
        with pytest.raises(SystemExit) as exc:
            gpa.exit_with(gpa.EXIT_OK)
        assert exc.value.code == gpa.EXIT_OK


class TestCheckOnceOutput:
    """check_once should emit JSON with the new ci_status/ci_blocked fields."""

    def test_json_schema(self, autopilot_factory, fake_command_runner, monkeypatch, capsys):
        # Stub network/command bits
        fake_command_runner.set("gh pr checks", 0, json.dumps([]), "")
        fake_command_runner.set("gh api graphql", 0, json.dumps({"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": [], "pageInfo": {"hasNextPage": False}}}}}}), "")
        fake_command_runner.set("gh pr view", 0, json.dumps({"number": 5, "mergeable": "MERGEABLE", "baseRefName": "main"}), "")

        monkeypatch.setattr(gpa.GitPRAutopilot, "check_git_status", lambda self: None)
        monkeypatch.setattr(gpa.GitPRAutopilot, "_resolve_pr_number", lambda self, n: 5)

        ap = autopilot_factory()
        ap.check_once(pr_number=5)
        out = capsys.readouterr().out
        data = json.loads(out)
        assert "ci_status" in data
        assert "ci_blocked" in data
        assert "ci_passed" in data
        assert "has_new_activity" in data
        assert data["ci_status"] in {gpa.CI_PASSED, gpa.CI_FAILED, gpa.CI_PENDING, gpa.CI_UNKNOWN}
