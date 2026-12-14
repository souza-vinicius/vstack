"""Tests for comment thread processing logic."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

import git_pr_autopilot as gpa


def _make_thread(
    thread_id: int,
    comments: list[dict],
    *,
    is_resolved: bool = False,
    path: str = "src/app.py",
    line: int = 10,
) -> dict:
    return {
        "id": thread_id,
        "thread_node_id": f"PRRT_node_{thread_id}",
        "is_resolved": is_resolved,
        "path": path,
        "line": line,
        "original_line": line,
        "diff_hunk": "@@ -1,3 +1,3 @@",
        "comments": comments,
    }


def _make_comment(cid: int, login: str, body: str) -> dict:
    return {
        "id": cid,
        "node_id": f"PRRC_node_{cid}",
        "body": body,
        "created_at": "2026-01-01T00:00:00Z",
        "user": {"login": login},
    }


class TestProcessReviewThreads:
    def test_new_human_comment_creates_feedback(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        state = {"pr_number": 1, "pr_url": "u", "threads": {}}
        threads = [
            _make_thread(100, [_make_comment(1, "reviewer", "please fix this")])
        ]
        pending = ap._process_review_threads(1, state, threads)
        assert len(pending) == 1
        assert pending[0]["thread_id"] == "100"
        assert state["threads"]["100"]["reply_count"] == 0
        assert state["threads"]["100"]["resolved"] is False

    def test_already_resolved_thread_skipped(self, autopilot_factory):
        """A thread resolved both on GitHub AND locally (with reply_count >= 2)
        is skipped — it cannot be reopened because the conversation limit was hit."""
        ap = autopilot_factory()
        state = {
            "pr_number": 1,
            "pr_url": "u",
            "threads": {
                "100": {"reply_count": 2, "resolved": True, "github_resolved": True}
            },
        }
        threads = [
            _make_thread(
                100,
                [_make_comment(1, "reviewer", "fix this")],
                is_resolved=True,
            )
        ]
        pending = ap._process_review_threads(1, state, threads)
        assert pending == []

    def test_resolved_only_locally_still_creates_feedback(self, autopilot_factory):
        """When resolved locally but NOT on GitHub, a new human comment reopens it."""
        ap = autopilot_factory()
        state = {
            "pr_number": 1,
            "pr_url": "u",
            "threads": {"100": {"reply_count": 1, "resolved": True, "github_resolved": False}},
        }
        threads = [
            _make_thread(100, [_make_comment(1, "reviewer", "still wrong")])
        ]
        pending = ap._process_review_threads(1, state, threads)
        # Reopened (resolved flipped to False) and feedback created.
        assert len(pending) == 1
        assert state["threads"]["100"]["resolved"] is False

    def test_resolved_thread_on_github_skipped(self, autopilot_factory):
        ap = autopilot_factory()
        state = {"pr_number": 1, "pr_url": "u", "threads": {}}
        threads = [
            _make_thread(
                100,
                [_make_comment(1, "reviewer", "fix this")],
                is_resolved=True,
            )
        ]
        # Resolved on GitHub -> must be skipped and synced to local state
        state["threads"]["100"] = {"reply_count": 0, "resolved": False, "github_resolved": False}
        pending = ap._process_review_threads(1, state, threads)
        assert pending == []
        assert state["threads"]["100"]["resolved"] is True
        assert state["threads"]["100"]["github_resolved"] is True

    def test_third_party_bot_comment_still_creates_feedback(self, autopilot_factory):
        """Third-party bot comments are NOT skipped — only the agent's own comments are.

        This documents the current behavior: a dependabot/coderabbit comment will
        still produce a feedback file for the agent to evaluate. The bot login is
        classified and recorded in the feedback for downstream filtering.
        """
        ap = autopilot_factory()
        state = {"pr_number": 1, "pr_url": "u", "threads": {}}
        threads = [
            _make_thread(
                100, [_make_comment(1, "dependabot[bot]", "bump lodash")]
            )
        ]
        pending = ap._process_review_threads(1, state, threads)
        # Current behavior: third-party bot comments still generate feedback.
        assert len(pending) == 1
        assert pending[0]["author"] == "dependabot[bot]"

    def test_own_autopilot_comment_skipped(self, autopilot_factory, monkeypatch):
        monkeypatch.setattr(gpa, "get_gh_username", lambda: "testuser")
        ap = autopilot_factory()
        ap.gh_username = "testuser"
        state = {"pr_number": 1, "pr_url": "u", "threads": {}}
        body = f"{gpa.AUTOPILOT_BOT_MARKER}\napplied fix"
        threads = [
            _make_thread(100, [_make_comment(1, "testuser", body)])
        ]
        pending = ap._process_review_threads(1, state, threads)
        assert pending == []

    def test_reply_limit_triggers_guardrail(self, autopilot_factory, monkeypatch):
        posted: list[str] = []

        def fake_post(self, pr_number, thread_id, body):
            posted.append(body)
            return True

        monkeypatch.setattr(gpa.GitPRAutopilot, "_post_reply", fake_post)
        ap = autopilot_factory()
        ap._save_state = lambda *a, **kw: None  # type: ignore[assignment]
        state = {
            "pr_number": 1,
            "pr_url": "u",
            "threads": {
                "100": {"reply_count": 2, "resolved": False, "github_resolved": False}
            },
        }
        threads = [
            _make_thread(100, [_make_comment(1, "reviewer", "still wrong")])
        ]
        pending = ap._process_review_threads(1, state, threads)
        # No new feedback — guardrail reply instead
        assert pending == []
        assert len(posted) == 1
        assert "ajuda humana" in posted[0]
        assert state["threads"]["100"]["resolved"] is True

    def test_thread_reopened_by_human_comment(self, autopilot_factory):
        ap = autopilot_factory()
        state = {
            "pr_number": 1,
            "pr_url": "u",
            "threads": {
                "100": {"reply_count": 1, "resolved": True, "github_resolved": False}
            },
        }
        threads = [
            _make_thread(100, [_make_comment(1, "reviewer", "not fixed yet")])
        ]
        pending = ap._process_review_threads(1, state, threads)
        # Thread should be reopened (resolved flipped to False) and feedback created
        assert len(pending) == 1
        assert state["threads"]["100"]["resolved"] is False

    def test_severity_classified_in_feedback(self, autopilot_factory):
        ap = autopilot_factory()
        state = {"pr_number": 1, "pr_url": "u", "threads": {}}
        threads = [
            _make_thread(
                100, [_make_comment(1, "reviewer", "security vulnerability found")]
            )
        ]
        pending = ap._process_review_threads(1, state, threads)
        assert pending[0]["severity"] == "high"

    def test_empty_comments_returns_empty(self, autopilot_factory):
        ap = autopilot_factory()
        state = {"pr_number": 1, "pr_url": "u", "threads": {}}
        assert ap._process_review_threads(1, state, []) == []

    def test_thread_state_includes_github_resolved_default(
        self, autopilot_factory
    ):
        """New threads should get the github_resolved field."""
        ap = autopilot_factory()
        state = {"pr_number": 1, "pr_url": "u", "threads": {}}
        threads = [
            _make_thread(100, [_make_comment(1, "reviewer", "fix")])
        ]
        ap._process_review_threads(1, state, threads)
        assert "github_resolved" in state["threads"]["100"]
        assert state["threads"]["100"]["github_resolved"] is False


class TestFeedbackFileIO:
    def test_write_and_read_feedback(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        path = os.path.join(str(tmp_git_repo), ".git", "test_feedback.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = {"thread_id": "100", "body": "fix me", "severity": "high"}
        ap._write_feedback_file(path, data)
        result = ap._read_feedback_file(path)
        assert result == data

    def test_read_missing_returns_none(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        path = os.path.join(str(tmp_git_repo), "missing.json")
        assert ap._read_feedback_file(path) is None

    def test_read_invalid_json_returns_none(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        path = os.path.join(str(tmp_git_repo), "bad.json")
        Path(path).write_text("not json {{{")
        assert ap._read_feedback_file(path) is None


class TestResolveAndReplyComment:
    def test_idempotent_when_already_resolved(self, autopilot_factory):
        ap = autopilot_factory()
        # Pre-populate state: thread already resolved with reply_count > 0
        ap._load_state = lambda: {  # type: ignore[assignment]
            "pr_number": 1,
            "pr_url": "u",
            "threads": {
                "100": {"reply_count": 1, "resolved": True, "github_resolved": False}
            },
        }
        ap._save_state = lambda *a, **kw: None  # type: ignore[assignment]
        result = ap.resolve_and_reply_comment(
            pr_number=1, thread_id="100", reply_text="x", is_pertinent=True
        )
        assert result["resolved"] is True
        assert result["reply_count"] == 1

    def test_pertinent_true_attempts_github_resolve(
        self, autopilot_factory, monkeypatch
    ):
        posted: list = []
        monkeypatch.setattr(
            gpa.GitPRAutopilot, "_post_reply", lambda self, *a, **kw: posted.append(a) or True
        )
        monkeypatch.setattr(
            gpa.GitPRAutopilot, "_resolve_github_thread", lambda *a, **kw: True
        )
        ap = autopilot_factory()
        ap._load_state = lambda: {"pr_number": 1, "pr_url": "u", "threads": {}}  # type: ignore[assignment]
        ap._save_state = lambda *a, **kw: None  # type: ignore[assignment]
        result = ap.resolve_and_reply_comment(
            pr_number=1, thread_id="100", reply_text="fixed", is_pertinent=True
        )
        assert result["resolved"] is True
        assert result["github_thread_resolved"] is True

    def test_github_resolve_failure_surfaces_warning(
        self, autopilot_factory, monkeypatch, caplog
    ):
        monkeypatch.setattr(
            gpa.GitPRAutopilot, "_post_reply", lambda *a, **kw: True
        )
        monkeypatch.setattr(
            gpa.GitPRAutopilot, "_resolve_github_thread", lambda *a, **kw: False
        )
        ap = autopilot_factory()
        ap._load_state = lambda: {"pr_number": 1, "pr_url": "u", "threads": {}}  # type: ignore[assignment]
        ap._save_state = lambda *a, **kw: None  # type: ignore[assignment]
        result = ap.resolve_and_reply_comment(
            pr_number=1, thread_id="100", reply_text="fixed", is_pertinent=True
        )
        assert result["resolved"] is True
        assert result["github_thread_resolved"] is False

    def test_adr_enforcement_blocks_security_high_without_adr(
        self, autopilot_factory, monkeypatch, tmp_git_repo
    ):
        # Write a feedback file the resolve will read
        ap = autopilot_factory()
        ap._load_state = lambda: {"pr_number": 1, "pr_url": "u", "threads": {}}  # type: ignore[assignment]
        ap._save_state = lambda *a, **kw: None  # type: ignore[assignment]
        feedback_path = ap._feedback_pattern(1, "100")
        os.makedirs(os.path.dirname(feedback_path), exist_ok=True)
        Path(feedback_path).write_text(
            json.dumps({"thread_id": "100", "body": "security issue", "severity": "high"})
        )
        with pytest.raises(SystemExit) as exc:
            ap.resolve_and_reply_comment(
                pr_number=1,
                thread_id="100",
                reply_text="not pertinent",
                is_pertinent=False,
            )
        assert exc.value.code == gpa.EXIT_CONFIG

    def test_skip_adr_check_bypasses_enforcement(
        self, autopilot_factory, monkeypatch, tmp_git_repo
    ):
        monkeypatch.setattr(
            gpa.GitPRAutopilot, "_post_reply", lambda *a, **kw: True
        )
        monkeypatch.setattr(
            gpa.GitPRAutopilot, "_resolve_github_thread", lambda *a, **kw: True
        )
        ap = autopilot_factory()
        ap._load_state = lambda: {"pr_number": 1, "pr_url": "u", "threads": {}}  # type: ignore[assignment]
        ap._save_state = lambda *a, **kw: None  # type: ignore[assignment]
        feedback_path = ap._feedback_pattern(1, "100")
        os.makedirs(os.path.dirname(feedback_path), exist_ok=True)
        Path(feedback_path).write_text(
            json.dumps({"thread_id": "100", "body": "security issue", "severity": "high"})
        )
        result = ap.resolve_and_reply_comment(
            pr_number=1,
            thread_id="100",
            reply_text="not pertinent",
            is_pertinent=False,
            skip_adr_check=True,
        )
        assert result["adr_check"] == "skipped"
        assert result["resolved"] is True

    def test_autopilot_config_can_disable_adr_enforcement(
        self, autopilot_factory, monkeypatch, tmp_git_repo
    ):
        monkeypatch.setattr(
            gpa.GitPRAutopilot, "_post_reply", lambda *a, **kw: True
        )
        (tmp_git_repo / ".autopilot.json").write_text(
            json.dumps({"adr_enforcement": False}), encoding="utf-8"
        )
        ap = autopilot_factory()
        ap._load_state = lambda: {"pr_number": 1, "pr_url": "u", "threads": {}}  # type: ignore[assignment]
        ap._save_state = lambda *a, **kw: None  # type: ignore[assignment]
        feedback_path = ap._feedback_pattern(1, "100")
        os.makedirs(os.path.dirname(feedback_path), exist_ok=True)
        Path(feedback_path).write_text(
            json.dumps({"thread_id": "100", "body": "security issue", "severity": "high"})
        )
        result = ap.resolve_and_reply_comment(
            pr_number=1,
            thread_id="100",
            reply_text="not pertinent",
            is_pertinent=False,
        )
        assert result["adr_check"] == "skipped"
        assert result["resolved"] is True
