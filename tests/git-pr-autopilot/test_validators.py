"""Tests for workspace detection and validation helpers."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import git_pr_autopilot as gpa


class TestDetectWorkspace:
    def test_python_pyproject(self, tmp_path):
        (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
        result = gpa._detect_workspace(str(tmp_path))
        assert result is not None
        assert result["type"] == "python"

    def test_python_requirements(self, tmp_path):
        (tmp_path / "requirements.txt").write_text("flask\n")
        result = gpa._detect_workspace(str(tmp_path))
        assert result is not None
        assert result["type"] == "python"

    def test_node(self, tmp_path):
        (tmp_path / "package.json").write_text('{"name":"x"}')
        result = gpa._detect_workspace(str(tmp_path))
        assert result is not None
        assert result["type"] == "node"

    def test_python_and_node_combined(self, tmp_path):
        (tmp_path / "pyproject.toml").write_text("")
        (tmp_path / "package.json").write_text("{}")
        result = gpa._detect_workspace(str(tmp_path))
        assert result is not None
        # Combined type — both markers present.
        assert "python" in result["type"]
        assert "node" in result["type"]

    def test_go(self, tmp_path):
        (tmp_path / "go.mod").write_text("module x\n")
        result = gpa._detect_workspace(str(tmp_path))
        assert result is not None
        assert result["type"] == "go"

    def test_rust(self, tmp_path):
        (tmp_path / "Cargo.toml").write_text("[package]\n")
        result = gpa._detect_workspace(str(tmp_path))
        assert result is not None
        assert result["type"] == "rust"

    def test_ruby(self, tmp_path):
        (tmp_path / "Gemfile").write_text('source "https://rubygems.org"')
        result = gpa._detect_workspace(str(tmp_path))
        assert result is not None
        assert result["type"] == "ruby"

    def test_maven(self, tmp_path):
        (tmp_path / "pom.xml").write_text("<project></project>")
        result = gpa._detect_workspace(str(tmp_path))
        assert result is not None
        assert result["type"] == "maven"

    def test_gradle(self, tmp_path):
        (tmp_path / "build.gradle").write_text("")
        result = gpa._detect_workspace(str(tmp_path))
        assert result is not None
        assert result["type"] == "gradle"

    def test_gradle_kotlin(self, tmp_path):
        (tmp_path / "build.gradle.kts").write_text("")
        result = gpa._detect_workspace(str(tmp_path))
        assert result is not None
        assert result["type"] == "gradle"

    def test_unknown_directory(self, tmp_path):
        # Empty dir, no project markers
        assert gpa._detect_workspace(str(tmp_path)) is None


class TestDiscoverWorkspaces:
    def test_monorepo_pattern(self, tmp_path, monkeypatch):
        """When subdirectories have markers, prefer them over root."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "apps" / "api").mkdir(parents=True)
        (tmp_path / "apps" / "api" / "pyproject.toml").write_text("")
        (tmp_path / "apps" / "web").mkdir(parents=True)
        (tmp_path / "apps" / "web" / "package.json").write_text("{}")

        found = gpa._discover_workspaces(".", max_depth=3)
        paths = {ws["path"] for ws in found}
        assert any("api" in p for p in paths)
        assert any("web" in p for p in paths)

    def test_root_only(self, tmp_path, monkeypatch):
        """When only root has markers, use it."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "package.json").write_text("{}")
        found = gpa._discover_workspaces(".", max_depth=3)
        assert len(found) == 1
        assert found[0]["path"] == "."

    def test_empty_repo(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        found = gpa._discover_workspaces(".", max_depth=3)
        assert found == []

    def test_skips_node_modules(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        # node_modules should be skipped even if it has markers
        (tmp_path / "node_modules" / "pkg").mkdir(parents=True)
        (tmp_path / "node_modules" / "pkg" / "package.json").write_text("{}")
        found = gpa._discover_workspaces(".", max_depth=3)
        assert found == []

    def test_skips_hidden_dirs(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".hidden" / "pkg").mkdir(parents=True)
        (tmp_path / ".hidden" / "pkg" / "package.json").write_text("{}")
        found = gpa._discover_workspaces(".", max_depth=3)
        assert found == []


class TestPythonToolPrefix:
    def test_uv_lock_at_root(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "uv.lock").write_text("")
        assert gpa._python_tool_prefix(".", str(tmp_path)) == ["uv", "run"]

    def test_poetry_lock(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "poetry.lock").write_text("")
        assert gpa._python_tool_prefix(".", str(tmp_path)) == ["poetry", "run"]

    def test_pipfile(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "Pipfile").write_text("")
        assert gpa._python_tool_prefix(".", str(tmp_path)) == ["pipenv", "run"]

    def test_no_prefix(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert gpa._python_tool_prefix(".", str(tmp_path)) == []


class TestDetectNodePackageManager:
    def test_pnpm(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "pnpm-lock.yaml").write_text("")
        assert gpa._detect_node_package_manager(".", str(tmp_path)) == "pnpm"

    def test_yarn(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "yarn.lock").write_text("")
        assert gpa._detect_node_package_manager(".", str(tmp_path)) == "yarn"

    def test_npm(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "package-lock.json").write_text("")
        assert gpa._detect_node_package_manager(".", str(tmp_path)) == "npm"

    def test_default_npm(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert gpa._detect_node_package_manager(".", str(tmp_path)) == "npm"


class TestIsNoopPrePushHook:
    def _write_hook(self, tmp_path: Path, content: str) -> str:
        hook = tmp_path / "pre-push"
        hook.write_text(content)
        return str(hook)

    def test_empty_file_is_noop(self, tmp_path, autopilot_factory):
        ap = autopilot_factory()
        path = self._write_hook(tmp_path, "")
        assert ap._is_noop_pre_push_hook(path) is True

    def test_comments_only_is_noop(self, tmp_path, autopilot_factory):
        ap = autopilot_factory()
        path = self._write_hook(tmp_path, "#!/bin/sh\n# just a comment\n")
        assert ap._is_noop_pre_push_hook(path) is True

    def test_exit_0_is_noop(self, tmp_path, autopilot_factory):
        ap = autopilot_factory()
        path = self._write_hook(tmp_path, "#!/bin/sh\nexit 0\n")
        assert ap._is_noop_pre_push_hook(path) is True

    def test_colon_is_noop(self, tmp_path, autopilot_factory):
        ap = autopilot_factory()
        path = self._write_hook(tmp_path, "#!/bin/sh\n:\n")
        assert ap._is_noop_pre_push_hook(path) is True

    def test_true_is_noop(self, tmp_path, autopilot_factory):
        ap = autopilot_factory()
        path = self._write_hook(tmp_path, "#!/bin/sh\ntrue\n")
        assert ap._is_noop_pre_push_hook(path) is True

    def test_real_script_is_not_noop(self, tmp_path, autopilot_factory):
        ap = autopilot_factory()
        path = self._write_hook(tmp_path, "#!/bin/sh\necho running\npytest\n")
        assert ap._is_noop_pre_push_hook(path) is False

    def test_missing_file_is_noop(self, tmp_path, autopilot_factory):
        ap = autopilot_factory()
        assert ap._is_noop_pre_push_hook(str(tmp_path / "nonexistent")) is True


class TestDetectDefaultBaseBranch:
    def test_config_override(self, tmp_path, monkeypatch, autopilot_factory):
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".autopilot.json").write_text('{"default_base": "develop"}')
        ap = autopilot_factory()
        assert ap._detect_default_base_branch() == "develop"

    def test_invalid_config_ignored(self, tmp_path, monkeypatch, autopilot_factory):
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".autopilot.json").write_text("not valid json {{{")
        ap = autopilot_factory()
        # Should fall through to origin/HEAD detection / fallback "main"
        result = ap._detect_default_base_branch()
        assert isinstance(result, str)
