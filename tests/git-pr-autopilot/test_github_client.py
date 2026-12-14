"""Tests for GitHub client behavior (CI status, GraphQL, owner/repo)."""

from __future__ import annotations

import json
from typing import Any

import pytest

import git_pr_autopilot as gpa


class TestCheckCiStatus:
    def _setup_pr(self, autopilot_factory, fake_command_runner, checks_payload):
        fake_command_runner.set("gh pr checks", 0, json.dumps(checks_payload), "")
        return autopilot_factory()

    def test_all_passed(self, autopilot_factory, fake_command_runner):
        payload = [
            {"name": "ci", "state": "SUCCESS", "link": "u1", "workflow": "w"},
            {"name": "lint", "state": "SUCCESS", "link": "u2", "workflow": "w"},
        ]
        ap = self._setup_pr(autopilot_factory, fake_command_runner, payload)
        passed, status, summary, failures = ap._check_ci_status(42)
        assert passed is True
        assert status == gpa.CI_PASSED
        assert failures == []

    def test_failed(self, autopilot_factory, fake_command_runner):
        payload = [
            {"name": "ci", "state": "FAILURE", "link": "u1", "workflow": "w"},
            {"name": "lint", "state": "SUCCESS", "link": "u2", "workflow": "w"},
        ]
        ap = self._setup_pr(autopilot_factory, fake_command_runner, payload)
        passed, status, summary, failures = ap._check_ci_status(42)
        assert passed is False
        assert status == gpa.CI_FAILED
        assert len(failures) == 1
        assert failures[0]["name"] == "ci"

    def test_pending(self, autopilot_factory, fake_command_runner):
        payload = [
            {"name": "ci", "state": "IN_PROGRESS", "link": "u1", "workflow": "w"},
            {"name": "lint", "state": "SUCCESS", "link": "u2", "workflow": "w"},
        ]
        ap = self._setup_pr(autopilot_factory, fake_command_runner, payload)
        passed, status, summary, failures = ap._check_ci_status(42)
        # ci_passed folds pending into False for backwards compat
        assert passed is False
        assert status == gpa.CI_PENDING
        assert len(failures) == 1

    def test_no_checks_configured(self, autopilot_factory, fake_command_runner):
        ap = self._setup_pr(autopilot_factory, fake_command_runner, [])
        passed, status, summary, failures = ap._check_ci_status(42)
        assert passed is True
        assert status == gpa.CI_PASSED
        assert "No CI checks" in summary

    def test_gh_command_failure_returns_unknown(self, autopilot_factory, fake_command_runner):
        fake_command_runner.set("gh pr checks", 1, "", "gh error")
        ap = autopilot_factory()
        passed, status, summary, failures = ap._check_ci_status(42)
        assert passed is False
        assert status == gpa.CI_UNKNOWN
        assert "gh error" in summary
        assert failures == []

    def test_invalid_json_returns_unknown(self, autopilot_factory, fake_command_runner):
        fake_command_runner.set("gh pr checks", 0, "not json", "")
        ap = autopilot_factory()
        passed, status, summary, failures = ap._check_ci_status(42)
        assert passed is True  # _safe_json_load returns None -> [] -> "no checks"
        assert status == gpa.CI_PASSED


class TestResolveDiffBaseRef:
    def test_origin_branch_exists(self, autopilot_factory, fake_command_runner):
        # git rev-parse --verify origin/main succeeds
        fake_command_runner.set(("git", "rev-parse", "--verify", "origin/main"), 0, "abc123\n", "")
        # git merge-base succeeds
        fake_command_runner.set(("git", "merge-base", "HEAD", "origin/main"), 0, "mergebase123\n", "")
        ap = autopilot_factory()
        assert ap._resolve_diff_base_ref("main") == "mergebase123"

    def test_falls_back_to_local_branch(self, autopilot_factory, fake_command_runner):
        # origin/main fails, local main succeeds
        def runner(cmd, capture_output=True, check=True):
            cmd_str = " ".join(cmd)
            if "origin/main" in cmd_str and "merge-base" not in cmd_str:
                return (1, "", "unknown ref")
            if "rev-parse" in cmd_str and " main" in cmd_str:
                return (0, "abc123\n", "")
            if "merge-base" in cmd_str:
                return (0, "localbase\n", "")
            return (0, "", "")

        fake_command_runner.responses.clear()
        # The factory pre-seeds rev-parse --show-toplevel; preserve it via a wrapper.
        toplevel_response = (0, "/tmp/repo", "")

        def smart_runner(cmd, capture_output=True, check=True):
            if cmd == ["git", "rev-parse", "--show-toplevel"]:
                return toplevel_response
            return runner(cmd, capture_output, check)

        ap = autopilot_factory()
        ap.run_command = smart_runner  # type: ignore[assignment]
        result = ap._resolve_diff_base_ref("main")
        assert result == "localbase"

    def test_total_fallback(self, autopilot_factory, fake_command_runner):
        # Neither origin/main nor main resolve; merge-base fails.
        ap = autopilot_factory()
        ap.run_command = lambda cmd, capture_output=True, check=True: (1, "", "err")  # type: ignore[assignment]
        result = ap._resolve_diff_base_ref("main")
        assert result == "origin/main"


class TestRunGraphql:
    def test_success(self, autopilot_factory, fake_command_runner):
        fake_command_runner.set(
            "gh api graphql", 0, json.dumps({"data": {"viewer": {"login": "x"}}}), ""
        )
        ap = autopilot_factory()
        result = ap._run_graphql("query { viewer { login } }")
        assert result["data"]["viewer"]["login"] == "x"

    def test_graphql_errors_raise(self, autopilot_factory, fake_command_runner):
        fake_command_runner.set(
            "gh api graphql",
            0,
            json.dumps({"errors": [{"message": "field 'x' missing"}]}),
            "",
        )
        ap = autopilot_factory()
        with pytest.raises(RuntimeError, match="GraphQL errors"):
            ap._run_graphql("query { x }")

    def test_command_failure_raises(self, autopilot_factory, fake_command_runner):
        fake_command_runner.set("gh api graphql", 1, "", "network error")
        ap = autopilot_factory()
        with pytest.raises(RuntimeError, match="network error"):
            ap._run_graphql("query { x }")

    def test_invalid_json_raises(self, autopilot_factory, fake_command_runner):
        fake_command_runner.set("gh api graphql", 0, "not json", "")
        ap = autopilot_factory()
        with pytest.raises(RuntimeError):
            ap._run_graphql("query { x }")

    def test_variables_passed_as_dash_f(self, autopilot_factory, fake_command_runner):
        captured: list[list[str]] = []

        def runner(cmd, capture_output=True, check=True):
            captured.append(cmd)
            return (0, json.dumps({"data": {}}), "")

        ap = autopilot_factory()
        ap.run_command = runner  # type: ignore[assignment]
        ap.run_command_with_retry = lambda cmd, max_retries=None: runner(cmd)  # type: ignore[assignment]
        ap._run_graphql("query($n:Int!){ x }", {"owner": "acme", "number": 42})
        flat = " ".join(captured[0])
        assert "-F" in captured[0]
        assert "owner=acme" in flat
        assert "number=42" in flat


class TestIsValidNodeIdIntegration:
    """Node-id validation gates GraphQL thread resolution."""

    def test_resolve_thread_rejects_invalid_node_id(self, autopilot_factory):
        ap = autopilot_factory()
        # Should short-circuit and return False without calling GraphQL.
        result = ap._resolve_github_thread_by_node_id("invalid with space")
        assert result is False

    def test_resolve_thread_rejects_empty(self, autopilot_factory):
        ap = autopilot_factory()
        assert ap._resolve_github_thread_by_node_id(None) is False  # type: ignore[arg-type]
        assert ap._resolve_github_thread_by_node_id("") is False
