"""Shared pytest fixtures for git_pr_autopilot tests."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

# Make the script importable without packaging it.
SKILL_ROOT = Path(__file__).resolve().parents[2] / "skills" / "git-pr-autopilot"
import sys  # noqa: E402

sys.path.insert(0, str(SKILL_ROOT))

import git_pr_autopilot as gpa  # noqa: E402


@pytest.fixture
def tmp_git_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a temporary git repo and chdir into it.

    Initializes a real git repo so commands like ``git rev-parse`` work, but
    network/gh calls are mocked separately by other fixtures.
    """
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True, cwd=tmp_path)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"], check=True, cwd=tmp_path
    )
    subprocess.run(["git", "config", "user.name", "Test"], check=True, cwd=tmp_path)
    subprocess.run(
        ["git", "commit", "--allow-empty", "-m", "init", "-q"], check=True, cwd=tmp_path
    )
    return tmp_path


@pytest.fixture
def reset_module_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reset module-level singletons (_GH_USERNAME_CACHE) between tests."""
    monkeypatch.setattr(gpa, "_GH_USERNAME_CACHE", None, raising=False)


@pytest.fixture
def fake_command_runner(monkeypatch: pytest.MonkeyPatch):
    """Replace GitPRAutopilot.run_command with a scriptable fake.

    Returns a ``FakeRunner`` whose ``responses`` dict maps either a full
    command tuple or a substring key to (returncode, stdout, stderr).
    """
    runner = FakeRunner()
    monkeypatch.setattr(gpa.GitPRAutopilot, "run_command", runner, raising=False)
    monkeypatch.setattr(gpa.GitPRAutopilot, "run_command_with_retry", runner.run_with_retry, raising=False)
    return runner


class FakeRunner:
    """Scriptable replacement for run_command / run_command_with_retry."""

    def __init__(self) -> None:
        # key: callable matcher or tuple -> (returncode, stdout, stderr)
        self.responses: dict[Any, tuple[int, str, str]] = {}
        self.calls: list[list[str]] = []

    def set(self, key: Any, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.responses[key] = (returncode, stdout, stderr)

    def _match(self, cmd: list[str]) -> tuple[int, str, str]:
        self.calls.append(cmd)
        cmd_str = " ".join(cmd)
        # Exact tuple match first
        cmd_tuple = tuple(cmd)
        if cmd_tuple in self.responses:
            return self.responses[cmd_tuple]
        for key, value in self.responses.items():
            if isinstance(key, str) and key in cmd_str:
                return value
            if isinstance(key, tuple) and list(key) == cmd:
                return value
        return (0, "", "")

    def __call__(self, cmd, capture_output=True, check=True) -> tuple[int, str, str]:
        return self._match(cmd)

    def run_with_retry(self, cmd, max_retries=None) -> tuple[int, str, str]:
        return self._match(cmd)


@pytest.fixture
def autopilot_factory(tmp_git_repo, fake_command_runner, reset_module_caches, monkeypatch):
    """Factory that builds a GitPRAutopilot with gh auth/username stubbed out."""
    monkeypatch.setattr(gpa, "_ensure_gh_authenticated", lambda: None)
    monkeypatch.setattr(gpa, "_detect_gh_username", lambda: "testuser")
    monkeypatch.setattr(gpa, "get_gh_username", lambda: "testuser")

    def _make(target_branch=None) -> gpa.GitPRAutopilot:
        # Pre-seed common successful git commands.
        fake_command_runner.set(("git", "rev-parse", "--show-toplevel"), 0, str(tmp_git_repo), "")
        return gpa.GitPRAutopilot(target_branch=target_branch)

    return _make


@pytest.fixture
def write_json_file(tmp_path):
    """Helper to write a JSON file under tmp_path."""

    def _write(rel: str, data: Any) -> Path:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    return _write
