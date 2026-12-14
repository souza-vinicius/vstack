#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Git PR Autopilot helper script.

Provides programmatic validation, branch syncing, pre-push hook detection,
PR creation, CI check polling, and automated comment thread processing.

This is a single-file module organized into clearly delineated sections:
    1. Constants & Types
    2. Logging & Output
    3. Exit-code helpers
    4. Git Utilities
    5. GitHub Client
    6. Validators
    7. State Store
    8. Comment Processing
    9. CLI
"""

from __future__ import annotations

import argparse
import fcntl
import glob
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from typing import Any

__version__ = "2.0.0"


# =============================================================================
# 1. Constants & Types
# =============================================================================

LOG = logging.getLogger("git_pr_autopilot")

STATE_FILE_PRIMARY = "git-pr-autopilot.json"
STATE_FILE_LEGACY = "antigravity-pr-autopilot.json"
LEGACY_STATE_MIGRATION_MARKER = ".autopilot-legacy-migrated"

AUTOPILOT_BOT_MARKER = "<!-- git-pr-autopilot -->"
_AGENT_PREFIX_START = "🤖 **["

DEFAULT_AGENT_TOOL = "Coding Agent"

# Exit code scheme (semantic). See SKILL.md / README.md for the full table.
EXIT_OK = 0
EXIT_RECOVERABLE = 1
EXIT_CONFLICT = 2
EXIT_NO_PERMISSION = 3
EXIT_NETWORK = 4
EXIT_CONFIG = 5

# CI status enum values.
CI_PASSED = "passed"
CI_FAILED = "failed"
CI_PENDING = "pending"
CI_UNKNOWN = "unknown"

# Rate-limit / retry configuration.
DEFAULT_MAX_RETRIES = 3
RATE_LIMIT_MARKERS = (
    "rate limit",
    "secondary rate limit",
    "throttle",
    "HTTP 429",
)
RETRY_BACKOFF_BASE = 2  # seconds; exponential: 2, 4, 8, ...

KNOWN_BOT_LOGINS = frozenset({
    "dependabot[bot]",
    "renovate[bot]",
    "github-actions[bot]",
    "coderabbitai[bot]",
    "coderabbit[bot]",
    "copilot-pull-request-reviewer[bot]",
    "bugbot[bot]",
})

KNOWN_BOT_LOGIN_PREFIXES = (
    "dependabot",
    "renovate",
    "coderabbit",
    "copilot",
    "github-actions",
)

# ADR enforcement: feedback referencing AGENTS.md / CLAUDE.md / skill paths
# with security-high severity must include an ADR token or URL in the reply.
SECURITY_HIGH_KEYWORDS = (
    "security",
    "vulnerability",
    "severity: high",
    "severity:high",
    "severity: critical",
    "severity:critical",
    "critical",
    "cve-",
)
SECURITY_RULE_REFERENCES = ("agents.md", "claude.md", "skills/")
ADR_PATTERN = re.compile(r"ADR[-\s]?\d+", re.IGNORECASE)
URL_PATTERN = re.compile(r"https?://", re.IGNORECASE)

# Workspace detection: project marker files per workspace type.
# Order matters only for combined "python+node" detection; otherwise independent.
WORKSPACE_MARKERS: dict[str, tuple[str, ...]] = {
    "python": ("pyproject.toml", "requirements.txt", "pytest.ini"),
    "node": ("package.json",),
    "go": ("go.mod",),
    "rust": ("Cargo.toml",),
    "ruby": ("Gemfile",),
    "maven": ("pom.xml",),
    "gradle": ("build.gradle", "build.gradle.kts"),
}

# Default lint/test commands per workspace type (used when no override is set
# in .autopilot.json).
WORKSPACE_DEFAULTS: dict[str, dict[str, list[str] | None]] = {
    "python": {"lint": ["ruff", "check", "."], "test": ["pytest"]},
    "node": {"lint": None, "test": None},  # resolved via package manager
    "go": {"lint": ["golangci-lint", "run"], "test": ["go", "test", "./..."]},
    "rust": {"lint": ["cargo", "clippy"], "test": ["cargo", "test"]},
    "ruby": {"lint": ["rubocop"], "test": ["rspec"]},
    "maven": {"lint": ["mvn", "-q", "compile"], "test": ["mvn", "-q", "test"]},
    "gradle": {"lint": ["./gradlew", "lint"], "test": ["./gradlew", "test"]},
}

_SKIP_DIRS = {
    "node_modules", ".git", ".venv", "venv", "__pycache__", ".next",
    "build", "dist", "out", ".tox", ".mypy_cache", ".ruff_cache",
    "vendor", "coverage", ".nyc_output", ".pytest_cache", "eggs",
    ".eggs", "CompilationCache.noindex", "ModuleCache.noindex",
    "SDKStatCaches.noindex", "Index.noindex",
}

# GraphQL query/mutation templates (parameterized via -F variables, never
# f-string interpolation of untrusted values).
GRAPHQL_REVIEW_THREADS_QUERY = """
query ReviewThreads($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id
          isResolved
          path
          line
          originalLine
          comments(first: 50) {
            nodes {
              id
              databaseId
              body
              createdAt
              author { login }
            }
          }
        }
      }
    }
  }
}
"""

GRAPHQL_THREAD_FOR_COMMENT_QUERY = """
query ThreadForComment($id: ID!) {
  node(id: $id) {
    ... on PullRequestReviewComment {
      pullRequestReviewThread {
        id
        isResolved
      }
    }
  }
}
"""

GRAPHQL_REPLY_THREAD_MUTATION = """
mutation AddThreadReply($threadId: ID!, $body: String!) {
  addPullRequestReviewThreadReply(input: {pullRequestReviewThreadId: $threadId, body: $body}) {
    comment { id }
  }
}
"""

GRAPHQL_RESOLVE_THREAD_MUTATION = """
mutation ResolveThread($threadId: ID!) {
  resolveReviewThread(input: {threadId: $threadId}) {
    thread { isResolved }
  }
}
"""


# =============================================================================
# 2. Logging & Output
# =============================================================================

def _configure_logging() -> None:
    """Configures stderr logging with message-only format for CLI readability."""
    if LOG.handlers:
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(message)s"))
    LOG.addHandler(handler)
    LOG.setLevel(logging.INFO)


def log_info(message: str) -> None:
    _configure_logging()
    LOG.info(message)


def log_error(message: str) -> None:
    _configure_logging()
    LOG.error(message)


def log_warning(message: str) -> None:
    _configure_logging()
    LOG.warning(message)


def emit_json(payload: dict[str, Any]) -> None:
    """Writes structured JSON to stdout (for agent consumption)."""
    print(json.dumps(payload, indent=2))


# =============================================================================
# 3. Exit-code helpers
# =============================================================================

def exit_with(code: int, message: str | None = None) -> None:
    """Logs an optional error message and exits with the given semantic code."""
    if message:
        if code == EXIT_OK:
            log_info(message)
        else:
            log_error(message)
    sys.exit(code)


# =============================================================================
# 4. Git Utilities
# =============================================================================

def get_git_dir() -> str:
    """Returns the absolute path to the git directory.

    Uses ``git rev-parse --git-dir`` so worktrees and submodules resolve
    correctly. Falls back to ``.git`` only when not inside a repo (which is
    rejected later by ``check_git_status``).
    """
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--git-dir"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            git_dir = result.stdout.strip()
            if not os.path.isabs(git_dir):
                git_dir = os.path.abspath(git_dir)
            return git_dir
    except (OSError, ValueError):
        pass
    return ".git"


def get_common_git_dir() -> str:
    """Returns the common git dir (shared across worktrees), absolute."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            git_dir = result.stdout.strip()
            if not os.path.isabs(git_dir):
                git_dir = os.path.abspath(git_dir)
            return git_dir
    except (OSError, ValueError):
        pass
    return get_git_dir()


class GitPRAutopilot:
    """Main orchestrator. Owns git, GitHub, validation, and state logic."""

    def __init__(self, target_branch=None):
        self._repo_root: str | None = None
        self._pr_info_cache: dict[str, Any] | None = None
        self.target_branch = target_branch or self._detect_default_base_branch()
        self.owner_repo = self._get_owner_repo()
        self.gh_username = get_gh_username()

    # --- owner/repo resolution --------------------------------------------

    def _get_owner_repo(self) -> str | None:
        """Resolves ``owner/repo`` in a host-agnostic way.

        Prefers ``gh repo view --json owner,name`` (works for github.com and
        self-hosted GitHub Enterprise). Falls back to parsing the origin remote
        URL. Returns ``None`` if it cannot be determined.

        Unlike the previous URL-split approach, this never assumes a specific
        host (``github.com``) and therefore supports GHE.
        """
        # Primary: ask gh directly (canonical, host-agnostic).
        try:
            ret, out, _ = self.run_command(
                ["gh", "repo", "view", "--json", "owner,name"], check=False
            )
            if ret == 0 and out.strip():
                data = _safe_json_load(out)
                if isinstance(data, dict):
                    owner = (data.get("owner") or {}).get("login") or data.get("owner")
                    name = data.get("name")
                    if owner and name:
                        return f"{owner}/{name}"
        except Exception:
            pass

        # Fallback: parse the origin remote URL (best-effort, any host).
        try:
            url = subprocess.check_output(
                ["git", "remote", "get-url", "origin"],
                stderr=subprocess.DEVNULL,
            ).decode("utf-8").strip()
            return _parse_owner_repo_from_url(url)
        except Exception:
            return None

    # --- path / repo helpers ----------------------------------------------

    def run_command(self, cmd, capture_output=True, check=True):
        """Helper to run system commands."""
        try:
            res = subprocess.run(
                cmd,
                capture_output=capture_output,
                text=True,
                check=check,
            )
            return res.returncode, res.stdout, res.stderr
        except subprocess.CalledProcessError as e:
            if check:
                log_error(
                    f"Error running command {' '.join(cmd)}:\n"
                    f"STDOUT: {e.stdout}\nSTDERR: {e.stderr}"
                )
                raise e
            return e.returncode, e.stdout, e.stderr

    def run_command_with_retry(
        self, cmd, *, max_retries: int | None = None
    ) -> tuple[int, str, str]:
        """Run a gh/network command with exponential backoff on rate limits.

        Returns the (returncode, stdout, stderr) of the final attempt.
        Non-rate-limit failures are returned immediately without retry.
        """
        max_retries = (
            max_retries
            if max_retries is not None
            else _env_max_retries()
        )
        attempt = 0
        while True:
            ret, stdout, stderr = self.run_command(cmd, check=False)
            if ret == 0:
                return ret, stdout, stderr
            combined = f"{stdout}\n{stderr}".lower()
            is_rate_limit = any(m in combined for m in RATE_LIMIT_MARKERS)
            if not is_rate_limit or attempt >= max_retries:
                return ret, stdout, stderr
            delay = RETRY_BACKOFF_BASE * (2 ** attempt)
            log_warning(
                f"⏳ Rate limited (attempt {attempt + 1}/{max_retries + 1}); "
                f"retrying in {delay}s..."
            )
            time.sleep(delay)
            attempt += 1

    def check_git_status(self):
        """Verifies git and gh exist in PATH, and we are in a Git repository."""
        if not shutil.which("git"):
            exit_with(
                EXIT_NO_PERMISSION,
                "❌ Error: 'git' command not found in PATH. "
                "Please install Git and ensure it is in your PATH.",
            )
        if not shutil.which("gh"):
            exit_with(
                EXIT_NO_PERMISSION,
                "❌ Error: 'gh' (GitHub CLI) command not found in PATH. "
                "Please install gh CLI and ensure it is in your PATH.",
            )
        ret, _, err = self.run_command(
            ["git", "rev-parse", "--show-toplevel"], check=False
        )
        if ret != 0:
            log_error("❌ Error: This script must be run inside a Git repository.")
            if err.strip():
                log_info(err.strip())
            sys.exit(EXIT_CONFIG)
        _ensure_gh_authenticated()
        self._ensure_repo_root()

    def _ensure_repo_root(self):
        """Changes cwd to the repository root for consistent relative paths."""
        root = self._get_repo_root()
        if os.getcwd() != root:
            os.chdir(root)
        self._repo_root = root

    def _get_repo_root(self) -> str:
        """Returns the absolute path to the repository root."""
        ret, out, _ = self.run_command(
            ["git", "rev-parse", "--show-toplevel"], check=False
        )
        if ret == 0 and out.strip():
            return out.strip()
        return os.getcwd()

    # --- config ------------------------------------------------------------

    def _load_autopilot_config(self):
        """Loads optional .autopilot.json from the repository root."""
        config_path = os.path.join(self._get_repo_root(), ".autopilot.json")
        if not os.path.exists(config_path):
            return {}
        try:
            with open(config_path, encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _detect_default_base_branch(self):
        """Detects the default base branch from config, origin/HEAD, or common names."""
        config = self._load_autopilot_config()
        configured = config.get("default_base")
        if configured:
            return str(configured)

        ret, out, _ = self.run_command(
            ["git", "symbolic-ref", "refs/remotes/origin/HEAD"], check=False
        )
        if ret == 0 and out.strip():
            ref = out.strip()
            if ref.startswith("refs/remotes/origin/"):
                return ref.split("/", 3)[-1]

        for candidate in ("production", "main", "master"):
            ret, _, _ = self.run_command(
                ["git", "rev-parse", "--verify", f"origin/{candidate}"], check=False
            )
            if ret == 0:
                return candidate
        return "main"

    # --- PR detection ------------------------------------------------------

    def _detect_pr_number(self):
        """Auto-detects the active PR number for the current branch using gh CLI."""
        return self._detect_pr_info().get("number")

    def _detect_pr_info(self):
        """Detects open PR info for current branch: number, mergeable, baseRefName.

        Returns dict with keys or empty dict if no open PR. Cached per instance.
        """
        if self._pr_info_cache is not None:
            return self._pr_info_cache
        try:
            _, out, _ = self.run_command(
                ["gh", "pr", "view", "--json", "number,mergeable,baseRefName"],
                check=False,
            )
            data = json.loads(out)
            if data.get("number"):
                self._pr_info_cache = data
                return data
        except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
            pass
        self._pr_info_cache = {}
        return {}

    def _get_base_branch(self):
        """Resolves the target branch: auto-detect from PR or fall back to configured target."""
        pr_info = self._detect_pr_info()
        if pr_info.get("baseRefName"):
            return pr_info["baseRefName"]
        return self.target_branch

    # --- hooks -------------------------------------------------------------

    def _get_core_hooks_path(self):
        """Resolves core.hooksPath when configured (relative paths are repo-root relative)."""
        ret, out, _ = self.run_command(["git", "config", "core.hooksPath"], check=False)
        if ret != 0 or not out.strip():
            return None
        hooks_path = out.strip()
        if not os.path.isabs(hooks_path):
            hooks_path = os.path.join(self._get_repo_root(), hooks_path)
        return os.path.normpath(hooks_path)

    def _is_noop_pre_push_hook(self, hook_path):
        """Returns True for placeholder hooks that exit immediately without running gates."""
        try:
            with open(hook_path, encoding="utf-8") as f:
                content = f.read()
        except OSError:
            return True
        meaningful_lines = []
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            meaningful_lines.append(stripped)
        if not meaningful_lines:
            return True
        noop_commands = {"exit 0", "true", ":"}
        return all(line in noop_commands for line in meaningful_lines)

    def _check_pre_push_hook(self, hook_path):
        """Returns (found, message) when hook exists, is executable, and is not a noop stub."""
        if not os.path.exists(hook_path) or not os.access(hook_path, os.X_OK):
            return False, None
        if self._is_noop_pre_push_hook(hook_path):
            return False, f"Ignoring noop pre-push hook at {hook_path}"
        return True, f"Found executable pre-push hook at {hook_path}"

    def detect_git_hooks(self):
        """Checks if there is an active pre-push hook that handles validations."""
        self.check_git_status()

        # 1. Prefer core.hooksPath (Git ignores .git/hooks when this is set)
        hooks_path = self._get_core_hooks_path()
        if hooks_path:
            found, msg = self._check_pre_push_hook(os.path.join(hooks_path, "pre-push"))
            if found:
                return True, msg
        else:
            pre_push_hook = os.path.join(get_git_dir(), "hooks", "pre-push")
            found, msg = self._check_pre_push_hook(pre_push_hook)
            if found:
                return True, msg

        # 2. Check Husky configuration
        if os.path.exists(".husky/pre-push"):
            return True, "Found Husky pre-push hook in .husky/pre-push"
        if os.path.exists("package.json"):
            try:
                with open("package.json", "r", encoding="utf-8") as f:
                    pkg = json.load(f)
                    if "husky" in pkg or "pre-commit" in pkg:
                        return True, "Found husky/pre-commit reference in package.json"
            except (OSError, json.JSONDecodeError):
                pass

        # 3. Check pre-commit configuration
        if os.path.exists(".pre-commit-config.yaml"):
            try:
                with open(".pre-commit-config.yaml", "r", encoding="utf-8") as f:
                    content = f.read()
                    if "push" in content or "pre-push" in content:
                        return True, "Found pre-commit push-stage hook configuration"
            except OSError:
                pass

        return False, "No active pre-push hooks detected"

    # --- sync / rebase -----------------------------------------------------

    def _has_dirty_working_tree(self):
        """Returns True when there are uncommitted changes."""
        ret, out, _ = self.run_command(["git", "status", "--porcelain"], check=False)
        return ret == 0 and bool(out.strip())

    def _rebase_in_progress(self):
        """Returns True when a rebase operation is active."""
        git_dir = get_git_dir()
        return os.path.isdir(os.path.join(git_dir, "rebase-merge")) or os.path.isdir(
            os.path.join(git_dir, "rebase-apply")
        )

    def _handle_rebase_failure(self, stdout, stderr):
        """Distinguishes merge conflicts from other rebase failures."""
        combined = f"{stdout}\n{stderr}".lower()
        _, diff_u, _ = self.run_command(
            ["git", "diff", "--name-only", "--diff-filter=U"], check=False
        )
        if diff_u.strip():
            log_error("🚨 Merge conflict detected during rebase!")
            log_error(f"Conflicted files:\n{diff_u.strip()}")
            if self._rebase_in_progress():
                log_info("🔄 Aborting rebase to preserve original state safely...")
                self.run_command(["git", "rebase", "--abort"], check=False)
            exit_with(
                EXIT_CONFLICT,
                "❌ Rebase failed due to merge conflicts. "
                "Resolve manually or use --no-sync.",
            )

        dirty_markers = (
            "unstaged changes",
            "uncommitted changes",
            " unstaged ",
            "please commit or stash",
        )
        if any(marker in combined for marker in dirty_markers):
            log_error("❌ Cannot rebase: working tree has uncommitted changes.")
            log_error("   Commit or stash your changes, then re-run validate.")
            sys.exit(EXIT_RECOVERABLE)

        if combined.strip():
            log_error(combined.strip())
        log_error("❌ Rebase failed. Resolve the issue manually or use --no-sync.")
        if self._rebase_in_progress():
            self.run_command(["git", "rebase", "--abort"], check=False)
        sys.exit(EXIT_CONFLICT)

    def sync_branches(self, no_sync=False):
        """Syncs the local branch with remote.

        Skips if PR already exists and is mergeable. Halts with EXIT_CONFLICT
        if complex conflicts occur during rebase for new PRs.
        """
        self.check_git_status()

        if no_sync:
            log_info("⏭️  Sync skipped (--no-sync). Running validation only.")
            return

        pr_info = self._detect_pr_info()
        pr_number = pr_info.get("number")

        if pr_number:
            mergeable = pr_info.get("mergeable", "")
            if mergeable == "CONFLICTING":
                log_info(f"⚠️  PR #{pr_number} exists but has merge conflicts on GitHub.")
                log_error("   Resolve conflicts on GitHub first, or use --no-sync to validate anyway.")
                return
            # MERGEABLE or UNKNOWN — PR exists, don't risk a destructive rebase
            log_info(f"✅ PR #{pr_number} already exists (mergeable: {mergeable}). Skipping sync.")
            return

        log_info("🔍 Syncing branches with origin...")
        ret, _, err = self.run_command_with_retry(["git", "fetch", "origin"])
        if ret != 0:
            log_error(f"❌ Failed to fetch from origin: {err.strip()}")
            log_error("   Check your network connection and try again.")
            sys.exit(EXIT_NETWORK)

        # Auto-detect base branch from PR, fall back to configured target
        base_branch = self._get_base_branch()
        tracking_branch = f"origin/{base_branch}"

        # Check if local is behind
        ret, ahead_behind, err = self.run_command(
            ["git", "rev-list", "--left-right", "--count", f"HEAD...{tracking_branch}"],
            check=False,
        )
        if ret != 0:
            log_error(f"❌ Could not compare HEAD with {tracking_branch}: {err.strip()}")
            log_error("   Run with --no-sync to validate without syncing.")
            sys.exit(EXIT_CONFLICT)

        try:
            ahead, behind = map(int, ahead_behind.strip().split())
        except ValueError:
            log_error(f"❌ Unexpected output from git rev-list: {ahead_behind.strip()}")
            sys.exit(EXIT_CONFLICT)

        if behind > 0:
            if self._has_dirty_working_tree():
                log_error("❌ Cannot rebase: working tree has uncommitted changes.")
                log_info("   Commit or stash your changes, then re-run validate.")
                sys.exit(EXIT_RECOVERABLE)

            log_info(
                f"⚠️  Branch is behind {tracking_branch} by {behind} commits. "
                "Attempting rebase..."
            )
            ret_code, stdout, stderr = self.run_command(
                ["git", "rebase", tracking_branch], check=False
            )
            if ret_code != 0:
                self._handle_rebase_failure(stdout, stderr)
            else:
                log_info("✅ Successfully rebased and synchronized branches.")
        else:
            log_info("✅ Branches are already up to date with remote origin.")

    # --- PR preparation ----------------------------------------------------

    def _resolve_diff_base_ref(self, base_branch: str) -> str:
        """Resolves merge-base ref for diff/log against the target branch."""
        for candidate in (f"origin/{base_branch}", base_branch):
            ret, _, _ = self.run_command(
                ["git", "rev-parse", "--verify", candidate], check=False
            )
            if ret != 0:
                continue
            ret, merge_base, _ = self.run_command(
                ["git", "merge-base", "HEAD", candidate], check=False
            )
            if ret == 0 and merge_base.strip():
                return merge_base.strip()
        return f"origin/{base_branch}"

    def prepare_pr(self) -> dict[str, Any]:
        """Collects git context for PR title/body drafting (no network writes)."""
        self.check_git_status()
        base_branch = self._get_base_branch()
        base_ref = self._resolve_diff_base_ref(base_branch)

        _, branch_name, _ = self.run_command(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], check=False
        )
        _, status_out, _ = self.run_command(["git", "status", "--porcelain"], check=False)
        _, log_out, _ = self.run_command(
            ["git", "log", f"{base_ref}..HEAD", "--oneline"], check=False
        )
        _, stat_out, _ = self.run_command(
            ["git", "diff", f"{base_ref}..HEAD", "--stat"], check=False
        )
        _, files_out, _ = self.run_command(
            ["git", "diff", f"{base_ref}..HEAD", "--name-only"], check=False
        )

        commits = [line for line in log_out.strip().splitlines() if line.strip()]
        changed_files = [line for line in files_out.strip().splitlines() if line.strip()]
        uncommitted = [line for line in status_out.strip().splitlines() if line.strip()]
        pr_info = self._detect_pr_info()

        return {
            "branch": branch_name.strip(),
            "base_branch": base_branch,
            "base_ref": base_ref,
            "dirty": bool(uncommitted),
            "uncommitted_files": uncommitted,
            "commits": commits,
            "commit_count": len(commits),
            "diff_stat": stat_out.strip(),
            "changed_files": changed_files,
            "changed_file_count": len(changed_files),
            "existing_pr": pr_info if pr_info.get("number") else None,
        }

    def ship_pr(
        self,
        title: str,
        body: str,
        draft: bool = False,
        dry_run: bool = False,
        yes_push: bool = False,
    ) -> dict[str, Any]:
        """Pushes current branch and creates a pull request."""
        self.check_git_status()

        plan = self.prepare_pr()
        base_branch = plan["base_branch"]
        branch_name = plan["branch"]

        if branch_name == base_branch:
            exit_with(
                EXIT_CONFIG,
                f"❌ Error: Cannot open a PR from the target branch ({base_branch}) itself.",
            )

        if plan["dirty"]:
            exit_with(
                EXIT_RECOVERABLE,
                "❌ Working tree has uncommitted changes. Commit or stash before ship.",
            )

        payload: dict[str, Any] = {
            "dry_run": dry_run,
            "branch": branch_name,
            "base_branch": base_branch,
            "title": title,
            "body": body,
            "draft": draft,
            "pushed": False,
            "created": False,
            "plan": plan,
        }

        if dry_run:
            log_info("🔍 Dry run — no push or PR creation.")
            return payload

        allow_push = yes_push or os.environ.get("GIT_PR_AUTOPILOT_ALLOW_PUSH") == "1"
        if not allow_push:
            exit_with(
                EXIT_NO_PERMISSION,
                "❌ Push blocked. Ship requires explicit approval: pass --yes-push or set "
                "GIT_PR_AUTOPILOT_ALLOW_PUSH=1 (only when the user asked to push/create PR).",
            )

        log_info(f"🚀 Pushing branch '{branch_name}' to origin...")
        ret, _, err = self.run_command_with_retry(
            ["git", "push", "-u", "origin", branch_name]
        )
        if ret != 0:
            log_error(f"❌ Failed to push branch '{branch_name}': {err.strip()}")
            sys.exit(EXIT_NETWORK)
        payload["pushed"] = True

        _, existing_pr_json, _ = self.run_command(
            ["gh", "pr", "view", "--json", "number,url"], check=False
        )
        pr_info = _safe_json_load(existing_pr_json)
        if pr_info and pr_info.get("number"):
            log_info(
                f"ℹ️ Pull Request already exists: "
                f"#{pr_info['number']} - {pr_info['url']}"
            )
            self._save_state(pr_info["number"], pr_info["url"])
            payload["pr"] = pr_info
            payload["created"] = False
            return payload

        log_info("📝 Creating Pull Request on GitHub...")
        cmd = ["gh", "pr", "create", "--base", base_branch, "--title", title, "--body", body]
        if draft:
            cmd.append("--draft")

        ret, stdout, stderr = self.run_command_with_retry(cmd)
        if ret != 0:
            combined = f"{stderr}\n{stdout}"
            if "already exists" in combined:
                log_info("ℹ️ Pull Request already exists. Retrieving details...")
                _, pr_view, _ = self.run_command(
                    ["gh", "pr", "view", "--json", "number,url"], check=False
                )
                pr_info = _safe_json_load(pr_view)
                if not pr_info:
                    exit_with(EXIT_NETWORK, "❌ Could not retrieve existing PR details.")
                payload["created"] = False
            else:
                # Distinguish permission vs network errors heuristically.
                lower = combined.lower()
                code = (
                    EXIT_NO_PERMISSION
                    if any(s in lower for s in ("permission", "forbidden", "403", "401"))
                    else EXIT_NETWORK
                )
                exit_with(code, f"❌ Failed to create PR: {stderr.strip()}")
        else:
            _, pr_view, _ = self.run_command(
                ["gh", "pr", "view", "--json", "number,url"], check=False
            )
            pr_info = _safe_json_load(pr_view)
            if not pr_info:
                exit_with(EXIT_NETWORK, "❌ PR created but could not retrieve details.")
            payload["created"] = True

        log_info(
            f"✅ Pull Request successfully active! "
            f"PR #{pr_info['number']} - {pr_info['url']}"
        )
        self._save_state(pr_info["number"], pr_info["url"])
        payload["pr"] = pr_info
        return payload

    # --- state store -------------------------------------------------------

    def _save_state(self, pr_number, pr_url, thread_state=None):
        """Persists tracking state to a local JSON file inside .git."""
        if thread_state is None:
            thread_state = {}
        state = {
            "pr_number": pr_number,
            "pr_url": pr_url,
            "threads": thread_state,
            "last_updated": time.time(),
        }
        state_file = _state_file_path()
        with open(state_file, "w", encoding="utf-8") as f:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                json.dump(state, f, indent=2)
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def _load_state(self) -> dict[str, Any]:
        """Loads tracking state from the canonical file.

        Legacy ``antigravity-pr-autopilot.json`` is migrated once on startup
        (see ``_migrate_legacy_state``) and is not read here anymore.
        """
        state_file = _state_file_path()
        if os.path.exists(state_file):
            try:
                with open(state_file, encoding="utf-8") as f:
                    try:
                        fcntl.flock(f.fileno(), fcntl.LOCK_SH)
                        return json.load(f)
                    finally:
                        fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except (OSError, json.JSONDecodeError):
                pass
        return {"pr_number": None, "pr_url": None, "threads": {}}

    def _resolve_pr_number(self, pr_number):
        """Resolves PR number: uses explicit value, auto-detects, or exits."""
        if pr_number:
            return pr_number
        log_info(
            "🔍 No PR number specified. Attempting to auto-detect active PR "
            "for the current branch..."
        )
        detected = self._detect_pr_number()
        if not detected:
            exit_with(
                EXIT_CONFIG,
                "❌ Error: Could not auto-detect active PR for current branch. "
                "Please specify --pr <number>.",
            )
        log_info(f"✅ Detected active Pull Request: #{detected}")
        return detected

    # --- feedback files ----------------------------------------------------

    def _feedback_pattern(self, pr_number, thread_id=None):
        """Returns glob pattern for feedback files, optionally scoped by PR and thread."""
        if thread_id:
            return os.path.join(
                get_git_dir(), f"autopilot_feedback_{pr_number}_{thread_id}.json"
            )
        return os.path.join(get_git_dir(), f"autopilot_feedback_{pr_number}_*.json")

    def _write_feedback_file(self, path: str, data: dict[str, Any]) -> None:
        """Writes a feedback JSON file under an exclusive lock."""
        with open(path, "w", encoding="utf-8") as f:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                json.dump(data, f, indent=2)
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def _read_feedback_file(self, path: str) -> dict[str, Any] | None:
        """Reads a feedback JSON file under a shared lock. Returns None if missing/invalid."""
        if not os.path.exists(path):
            return None
        try:
            with open(path, encoding="utf-8") as f:
                try:
                    fcntl.flock(f.fileno(), fcntl.LOCK_SH)
                    return json.load(f)
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except (OSError, json.JSONDecodeError):
            return None

    def _cleanup_stale_feedback_files(self, pr_number, active_thread_ids):
        """Removes feedback files for threads no longer active in the current PR."""
        removed = 0
        for f in glob.glob(self._feedback_pattern(pr_number)):
            # Extract thread_id from filename: autopilot_feedback_{pr_number}_{thread_id}.json
            parts = os.path.basename(f).replace(".json", "").split("_")
            file_thread_id = parts[-1]
            if file_thread_id not in active_thread_ids:
                try:
                    os.remove(f)
                    removed += 1
                except OSError:
                    pass
        if removed:
            log_info(f"🧹 Cleaned {removed} stale feedback file(s) for PR #{pr_number}.")

    def _cleanup_all_feedback_files(self, pr_number):
        """Removes all feedback files scoped to a single PR."""
        for f in glob.glob(self._feedback_pattern(pr_number)):
            try:
                os.remove(f)
            except OSError:
                pass

    # --- migrations --------------------------------------------------------

    def _migrate_legacy_state(self) -> None:
        """One-shot migration of the legacy state file to the canonical name.

        Keeps a ``.bak`` copy of the legacy file. Idempotent via a marker file.
        Safe to call multiple times.
        """
        marker = os.path.join(get_common_git_dir(), LEGACY_STATE_MIGRATION_MARKER)
        if os.path.exists(marker):
            return
        legacy = os.path.join(get_common_git_dir(), STATE_FILE_LEGACY)
        canonical = _state_file_path()
        if os.path.exists(legacy):
            try:
                if os.path.exists(canonical):
                    # Both exist: prefer canonical, back up legacy for safety.
                    shutil.copy2(legacy, legacy + ".bak")
                else:
                    shutil.copy2(legacy, legacy + ".bak")
                    shutil.move(legacy, canonical)
                    log_info(
                        "📦 Migrated legacy state file "
                        f"{STATE_FILE_LEGACY} → {STATE_FILE_PRIMARY} (backup kept)."
                    )
            except OSError as e:
                log_warning(f"⚠️ Legacy state migration skipped: {e}")
        # Write marker so we never retry.
        try:
            with open(marker, "w", encoding="utf-8") as f:
                f.write("1\n")
        except OSError:
            pass

    # --- CI / reviews ------------------------------------------------------

    def _check_ci_status(self, pr_number):
        """Fetches CI check statuses via GitHub CLI.

        Returns ``(ci_passed, ci_status, ci_summary, ci_failures)`` where
        ``ci_status`` is one of ``passed|failed|pending|unknown`` and
        ``ci_passed`` folds pending into False for backwards compatibility.
        """
        try:
            ret, checks_json, err = self.run_command_with_retry(
                ["gh", "pr", "checks", str(pr_number), "--json", "name,state,link,workflow"]
            )
            if ret != 0:
                return (
                    False,
                    CI_UNKNOWN,
                    f"Error checking CI: {err.strip() or 'unknown error'}",
                    [],
                )
            checks = _safe_json_load(checks_json) or []
            if not checks:
                return True, CI_PASSED, "No CI checks configured.", []

            total = len(checks)
            pending_states = ("IN_PROGRESS", "QUEUED", "PENDING")
            failed_states = ("FAILING", "FAILURE", "ERROR")
            pending = sum(1 for c in checks if c.get("state") in pending_states)
            failed = sum(1 for c in checks if c.get("state") in failed_states)
            passed = sum(1 for c in checks if c.get("state") == "SUCCESS")
            ci_failures = [
                {
                    "name": c.get("name"),
                    "state": c.get("state"),
                    "link": c.get("link"),
                    "workflow": c.get("workflow"),
                }
                for c in checks
                if c.get("state") in failed_states + pending_states
            ]

            if failed > 0:
                return (
                    False,
                    CI_FAILED,
                    f"🚨 {failed}/{total} checks FAILING. {passed} passed, {pending} pending.",
                    ci_failures,
                )
            if pending > 0:
                return (
                    False,
                    CI_PENDING,
                    f"⏳ {pending}/{total} checks pending. {passed} passed.",
                    ci_failures,
                )
            return (
                True,
                CI_PASSED,
                f"✅ All {passed}/{total} CI checks passed successfully!",
                [],
            )
        except Exception as e:
            return False, CI_UNKNOWN, f"Error checking CI: {e}", []

    # --- GitHub client (GraphQL / REST) -----------------------------------

    def _run_graphql(
        self, query: str, variables: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Executes a parameterized GitHub GraphQL query via gh api graphql.

        Variables are passed with ``-F`` (typed) — never interpolated into the
        query string — to avoid injection and malformed requests.
        """
        cmd = ["gh", "api", "graphql", "-F", f"query={query}"]
        if variables:
            for key, value in variables.items():
                cmd.extend(["-F", f"{key}={_graphql_f_value(value)}"])
        ret, stdout, stderr = self.run_command_with_retry(cmd)
        if ret != 0:
            raise RuntimeError(stderr.strip() or stdout.strip() or "GraphQL request failed")
        data = _safe_json_load(stdout)
        if data is None:
            raise RuntimeError("GraphQL returned non-JSON response")
        if data.get("errors"):
            messages = "; ".join(
                str(err.get("message", err)) for err in data["errors"]
            )
            raise RuntimeError(f"GraphQL errors: {messages}")
        return data

    def _fetch_review_comments(self, pr_number):
        """Fetches PR review threads via GraphQL (with REST fallback)."""
        try:
            threads = self._fetch_review_threads_graphql(pr_number)
            if threads is not None:
                return threads
        except Exception as e:
            log_info(f"GraphQL thread fetch failed, falling back to REST: {e}")
        return self._fetch_review_comments_rest(pr_number)

    def _fetch_review_threads_graphql(self, pr_number):
        """Fetches review threads using GitHub GraphQL reviewThreads."""
        if not self.owner_repo or "/" not in self.owner_repo:
            return None
        owner, name = self.owner_repo.split("/", 1)
        threads: list[dict[str, Any]] = []
        cursor: str | None = None

        while True:
            variables: dict[str, Any] = {
                "owner": owner,
                "name": name,
                "number": int(pr_number),
            }
            if cursor:
                variables["after"] = cursor
            data = self._run_graphql(GRAPHQL_REVIEW_THREADS_QUERY, variables)
            pr_data = data.get("data", {}).get("repository", {}).get("pullRequest")
            if not pr_data:
                return None

            review_threads = pr_data.get("reviewThreads", {})
            for node in review_threads.get("nodes", []):
                comment_nodes = node.get("comments", {}).get("nodes", [])
                if not comment_nodes:
                    continue
                comment_nodes.sort(key=lambda c: c.get("createdAt", ""))
                first = comment_nodes[0]
                rest_comments = []
                for c in comment_nodes:
                    rest_comments.append(
                        {
                            "id": c.get("databaseId"),
                            "node_id": c.get("id"),
                            "body": c.get("body", ""),
                            "created_at": c.get("createdAt", ""),
                            "user": {"login": (c.get("author") or {}).get("login", "")},
                        }
                    )
                threads.append(
                    {
                        "id": first.get("databaseId"),
                        "thread_node_id": node.get("id"),
                        "is_resolved": node.get("isResolved", False),
                        "path": node.get("path"),
                        "line": node.get("line"),
                        "original_line": node.get("originalLine"),
                        "diff_hunk": None,
                        "comments": rest_comments,
                    }
                )

            page_info = review_threads.get("pageInfo", {})
            if page_info.get("hasNextPage"):
                cursor = page_info.get("endCursor")
                if not cursor:
                    break
            else:
                break

        return threads

    def _fetch_review_comments_rest(self, pr_number):
        """REST fallback for review comment threads."""
        try:
            if not self.owner_repo:
                return []
            ret, comments_json, _ = self.run_command_with_retry(
                [
                    "gh", "api", "--paginate",
                    f"repos/{self.owner_repo}/pulls/{pr_number}/comments?per_page=100",
                ]
            )
            if ret != 0:
                return []
            comments = _safe_json_load(comments_json) or []
            if not comments:
                return []

            threads: dict[int, dict[str, Any]] = {}
            for c in comments:
                thread_root = c.get("in_reply_to_id", c["id"])
                if thread_root not in threads:
                    threads[thread_root] = {
                        "id": thread_root,
                        "thread_node_id": None,
                        "is_resolved": False,
                        "node_id": c.get("node_id"),
                        "path": c.get("path"),
                        "line": c.get("line"),
                        "original_line": c.get("original_line"),
                        "diff_hunk": c.get("diff_hunk"),
                        "comments": [],
                    }
                threads[thread_root]["comments"].append(c)

            for t_id in threads:
                threads[t_id]["comments"].sort(key=lambda x: x.get("created_at", ""))

            return list(threads.values())
        except Exception as e:
            log_error(f"Error fetching comments: {e}")
            return []

    def _post_reply(self, pr_number, comment_id, body, thread_node_id=None):
        """Posts a reply to a specific review comment thread."""
        target_thread_id = thread_node_id or (comment_id if _is_valid_node_id(str(comment_id)) else None)
        if target_thread_id:
            try:
                data = self._run_graphql(
                    GRAPHQL_REPLY_THREAD_MUTATION,
                    {"threadId": target_thread_id, "body": body},
                )
                if data and data.get("data", {}).get("addPullRequestReviewThreadReply"):
                    log_info(f"✅ Successfully replied to thread {target_thread_id} via GraphQL.")
                    return True
            except Exception as e:
                log_warning(f"GraphQL reply failed ({e}), falling back to REST...")

        try:
            cmd = [
                "gh", "api",
                f"repos/{self.owner_repo}/pulls/{pr_number}/comments",
                "-f", f"in_reply_to={comment_id}",
                "-f", f"body={body}",
            ]
            ret, _, err = self.run_command_with_retry(cmd)
            if ret == 0:
                log_info(f"✅ Successfully replied to comment thread {comment_id}.")
                return True
            log_error(f"Error posting reply: {err.strip()}")
            return False
        except Exception as e:
            log_error(f"Error posting reply: {e}")
            return False

    def _resolve_github_thread(self, pr_number, comment_id, thread_node_id=None):
        """Resolves a review thread on GitHub via GraphQL. Returns True on success."""
        if thread_node_id:
            if not _is_valid_node_id(thread_node_id):
                log_warning(
                    f"⚠️ thread_node_id {thread_node_id!r} does not look like a valid "
                    "GraphQL node id; skipping GitHub resolution."
                )
                return False
            return self._resolve_github_thread_by_node_id(thread_node_id)

        if not self.owner_repo:
            return False
        try:
            _, comment_json, _ = self.run_command(
                [
                    "gh", "api",
                    f"repos/{self.owner_repo}/pulls/comments/{comment_id}",
                    "--jq", ".node_id",
                ],
                check=False,
            )
            comment_node_id = comment_json.strip()
            if not comment_node_id or not _is_valid_node_id(comment_node_id):
                log_error(f"⚠️ Could not fetch valid node_id for comment {comment_id}.")
                return False

            data = self._run_graphql(
                GRAPHQL_THREAD_FOR_COMMENT_QUERY, {"id": comment_node_id}
            )
            thread = (
                data.get("data", {})
                .get("node", {})
                .get("pullRequestReviewThread")
            )
            if not thread:
                log_info(f"ℹ️ Thread for comment {comment_id} not found.")
                return False
            if thread.get("isResolved"):
                log_info(f"ℹ️ Thread for comment {comment_id} already resolved.")
                return True
            return self._resolve_github_thread_by_node_id(thread.get("id"))
        except Exception as e:
            log_error(f"⚠️ Could not resolve GitHub thread: {e}")
            return False

    def _resolve_github_thread_by_node_id(self, thread_node_id):
        """Resolves a review thread when the GraphQL thread node id is known."""
        if not thread_node_id or not _is_valid_node_id(thread_node_id):
            return False
        try:
            self._run_graphql(
                GRAPHQL_RESOLVE_THREAD_MUTATION, {"threadId": thread_node_id}
            )
            log_info(f"✅ Thread {thread_node_id} resolved on GitHub.")
            return True
        except Exception as e:
            log_error(f"⚠️ Failed to resolve thread on GitHub: {e}")
            return False

    # --- comment processing ------------------------------------------------

    def _post_guardrail_reply(self, pr_number, thread_id, thread_state, state):
        """Posts the human-help guardrail reply; only marks resolved on success."""
        prefix = get_agent_attribution_prefix()
        body = (
            f"{prefix}Atingi o limite de 2 tentativas de correção automática para esta thread. "
            f"Solicito ajuda humana de @{self.gh_username} para avaliar a melhor solução."
        )
        if self._post_reply(pr_number, thread_id, body):
            thread_state["resolved"] = True
            self._save_state(pr_number, state["pr_url"], state["threads"])
        else:
            log_info(
                f"⚠️ Failed to post guardrail reply for thread {thread_id}; "
                "thread remains unresolved for retry."
            )

    def _process_review_threads(self, pr_number, state, active_comments):
        """Evaluates review threads and writes pending feedback files."""
        pending_feedbacks = []
        if not active_comments:
            return pending_feedbacks

        for thread in active_comments:
            thread_id = str(thread["id"])
            thread_comments = thread["comments"]
            last_comment = thread_comments[-1]
            last_comment_user = last_comment["user"]["login"]
            last_comment_body = last_comment["body"]

            if thread_id not in state["threads"]:
                state["threads"][thread_id] = {
                    "reply_count": 0,
                    "resolved": False,
                    "github_resolved": False,
                }
            thread_state = state["threads"][thread_id]
            thread_state.setdefault("github_resolved", False)

            is_bot = is_bot_login(last_comment_user) or is_autopilot_comment(
                last_comment_body
            )
            if last_comment_user != self.gh_username and not is_bot:
                if thread_state["resolved"] and thread_state["reply_count"] < 2:
                    thread_state["resolved"] = False

            if thread.get("is_resolved"):
                thread_state["resolved"] = True
                thread_state["github_resolved"] = True
                continue

            if thread_state["resolved"]:
                continue
            if last_comment_user == self.gh_username and is_autopilot_comment(
                last_comment_body
            ):
                continue

            if thread_state["reply_count"] >= 2:
                self._post_guardrail_reply(pr_number, thread_id, thread_state, state)
                continue

            feedback_file = self._feedback_pattern(pr_number, thread_id)
            severity = _classify_severity(last_comment_body)
            feedback_data = {
                "thread_id": thread_id,
                "thread_node_id": thread.get("thread_node_id"),
                "comment_id": last_comment["id"],
                "comment_node_id": last_comment.get("node_id"),
                "author": last_comment_user,
                "body": last_comment_body,
                "path": thread.get("path"),
                "line": thread.get("line"),
                "original_line": thread.get("original_line"),
                "diff_hunk": thread.get("diff_hunk"),
                "reply_count": thread_state["reply_count"],
                "severity": severity,
            }
            self._write_feedback_file(feedback_file, feedback_data)
            pending_feedbacks.append(feedback_data)

        return pending_feedbacks

    # --- top-level check ---------------------------------------------------

    def check_once(self, pr_number=None) -> dict[str, Any]:
        """Single non-blocking check of CI status and review comments. Returns JSON result."""
        self.check_git_status()
        self._migrate_legacy_state()
        pr_number = self._resolve_pr_number(pr_number)

        state = self._load_state()
        if state.get("pr_number") != pr_number:
            state = {
                "pr_number": pr_number,
                "pr_url": f"https://github.com/{self.owner_repo}/pull/{pr_number}",
                "threads": {},
            }

        ci_passed, ci_status, ci_summary, ci_failures = self._check_ci_status(pr_number)
        active_comments = self._fetch_review_comments(pr_number)
        active_thread_ids = {str(thread["id"]) for thread in active_comments}
        self._cleanup_stale_feedback_files(pr_number, active_thread_ids)

        pending_feedbacks = self._process_review_threads(
            pr_number, state, active_comments
        )
        self._save_state(pr_number, state["pr_url"], state["threads"])

        result = {
            "pr_number": pr_number,
            "ci_passed": ci_passed,
            "ci_status": ci_status,
            "ci_blocked": ci_status == CI_FAILED,
            "ci_summary": ci_summary,
            "ci_failures": ci_failures,
            "pending_feedbacks": pending_feedbacks,
            "has_new_activity": len(pending_feedbacks) > 0,
        }
        emit_json(result)
        return result

    def wait_and_review(self, pr_number=None, max_idle_polls=5, interval=120):
        """Polling loop for CI status and review comments. Prefer check_once for non-blocking use."""
        log_warning(
            "⚠️ DEPRECATED: `wait-and-review` is deprecated and will be removed in a "
            "future version (planned: v2.1.0). Use `check-once` for agent workflows."
        )
        self.check_git_status()
        self._migrate_legacy_state()
        pr_number = self._resolve_pr_number(pr_number)

        log_info(f"🕰️ Starting Autopilot Polling for PR #{pr_number}...")
        log_info(f"Parameters: min_polls={max_idle_polls}, interval={interval}s, limit=2 replies/thread.")
        state = self._load_state()
        if state.get("pr_number") != pr_number:
            state = {
                "pr_number": pr_number,
                "pr_url": f"https://github.com/{self.owner_repo}/pull/{pr_number}",
                "threads": {},
            }

        idle_count = 0
        iteration = 0

        while idle_count < max_idle_polls:
            iteration += 1
            log_info(
                f"\n🔄 --- Polling Iteration {iteration} "
                f"(Idle streak: {idle_count}/{max_idle_polls}) ---"
            )
            ci_passed, ci_status, ci_summary, _ = self._check_ci_status(pr_number)
            log_info(f"CI Status: {ci_status} — {ci_summary}")
            active_comments = self._fetch_review_comments(pr_number)
            active_thread_ids = {str(thread["id"]) for thread in active_comments}
            self._cleanup_stale_feedback_files(pr_number, active_thread_ids)

            pending_feedbacks = self._process_review_threads(
                pr_number, state, active_comments
            )
            self._save_state(pr_number, state["pr_url"], state["threads"])

            if pending_feedbacks:
                idle_count = 0
                for feedback in pending_feedbacks:
                    feedback_file = self._feedback_pattern(
                        pr_number, feedback["thread_id"]
                    )
                    log_info(
                        f"🔔 New feedback in thread {feedback['thread_id']} "
                        f"by @{feedback['author']}: '{feedback['body'][:100]}...'"
                    )
                    log_info(f"💡 Action required! Feedback written to: {feedback_file}")
                log_info("🛑 Pausing polling loop to allow the agent to process the feedback file(s).")
                return True

            idle_count += 1
            if idle_count < max_idle_polls:
                log_info(f"💤 No new review comments. Sleeping for {interval} seconds...")
                time.sleep(interval)

        log_info("\n🏁 Polling completed. No new comments or events detected over the monitored period.")
        return False

    # --- resolve -----------------------------------------------------------

    def resolve_and_reply_comment(
        self,
        pr_number,
        thread_id,
        reply_text,
        is_pertinent,
        skip_adr_check: bool = False,
    ) -> dict[str, Any]:
        """Replies to a thread, updates reply counts, and marks the state resolved.

        Returns a JSON-serializable dict with the outcome.
        """
        self.check_git_status()
        self._migrate_legacy_state()
        pr_number = self._resolve_pr_number(pr_number)

        state = self._load_state()
        thread_id = str(thread_id)

        if thread_id not in state["threads"]:
            state["threads"][thread_id] = {
                "reply_count": 0,
                "resolved": False,
                "github_resolved": False,
            }
        thread_state = state["threads"][thread_id]
        thread_state.setdefault("github_resolved", False)

        result: dict[str, Any] = {
            "thread_id": thread_id,
            "reply_count": thread_state.get("reply_count", 0),
            "resolved": False,
            "github_thread_resolved": False,
            "adr_check": "skipped" if skip_adr_check else "passed",
        }

        if thread_state.get("resolved") and thread_state.get("reply_count", 0) > 0:
            log_info(
                f"ℹ️ Thread {thread_id} already resolved locally "
                f"(reply_count={thread_state['reply_count']}/2). Skipping duplicate resolve."
            )
            result["resolved"] = True
            result["github_thread_resolved"] = thread_state.get("github_resolved", False)
            return result

        thread_node_id = None
        feedback_file = self._feedback_pattern(pr_number, thread_id)
        feedback = self._read_feedback_file(feedback_file)
        if feedback:
            thread_node_id = feedback.get("thread_node_id")

        # --- ADR enforcement (security-high + AGENTS/skill reference) -------
        config = self._load_autopilot_config()
        adr_enabled = config.get("adr_enforcement", True)
        if skip_adr_check or not adr_enabled:
            result["adr_check"] = "skipped"
        else:
            _enforce_adr_rule(feedback, reply_text)

        prefix = get_agent_attribution_prefix()
        reply_body = f"{prefix}{reply_text}"
        if not is_pertinent:
            reply_body += "\n\n*(Thread marcada como respondida/justificada)*"
        else:
            reply_body += "\n\n*(Alterações aplicadas e nova versão enviada)*"

        # Post the comment
        success = self._post_reply(
            pr_number, thread_id, reply_body, thread_node_id=thread_node_id
        )
        if success:
            thread_state["reply_count"] += 1
            thread_state["resolved"] = True
            result["reply_count"] = thread_state["reply_count"]
            result["resolved"] = True

            # Resolve the thread on GitHub when code was changed
            if is_pertinent:
                github_resolved = self._resolve_github_thread(
                    pr_number, thread_id, thread_node_id=thread_node_id
                )
                thread_state["github_resolved"] = github_resolved
                result["github_thread_resolved"] = github_resolved
                if not github_resolved:
                    log_warning(
                        "⚠️ Thread marcada como resolvida localmente, mas o GitHub "
                        "reportou falha ao resolver — intervenção manual pode ser necessária."
                    )
            else:
                thread_state["github_resolved"] = False
                result["github_thread_resolved"] = False

            self._save_state(pr_number, state["pr_url"], state["threads"])

            # Clean up temp file
            if os.path.exists(feedback_file):
                try:
                    os.remove(feedback_file)
                except OSError:
                    pass
            log_info(
                f"✅ Resolved thread {thread_id} with reply count "
                f"{thread_state['reply_count']}/2."
            )
        else:
            log_error(f"❌ Failed to resolve thread {thread_id}.")
        return result


# =============================================================================
# GitHub auth helpers (module-level)
# =============================================================================

def _ensure_gh_authenticated() -> None:
    """Fails fast when gh is installed but not authenticated."""
    result = subprocess.run(
        ["gh", "auth", "status"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        log_error("❌ Error: GitHub CLI is not authenticated. Run: gh auth login")
        if result.stderr.strip():
            log_error(result.stderr.strip())
        sys.exit(EXIT_NO_PERMISSION)


def _detect_gh_username() -> str:
    """Detects the authenticated GitHub username via gh CLI."""
    _ensure_gh_authenticated()
    try:
        out = subprocess.check_output(
            ["gh", "api", "user", "--jq", ".login"],
            stderr=subprocess.DEVNULL,
        ).decode("utf-8").strip()
        if not out:
            exit_with(
                EXIT_NO_PERMISSION,
                "❌ Error: Could not detect GitHub username from gh api user.",
            )
        return out
    except subprocess.CalledProcessError:
        exit_with(
            EXIT_NO_PERMISSION,
            "❌ Error: Failed to fetch GitHub user. Check gh auth login.",
        )


_GH_USERNAME_CACHE: str | None = None


def get_gh_username() -> str:
    global _GH_USERNAME_CACHE
    if _GH_USERNAME_CACHE is None:
        _GH_USERNAME_CACHE = _detect_gh_username()
    return _GH_USERNAME_CACHE


def _detect_agent_label():
    """Detects the agent tool and model from environment variables."""
    tool = os.environ.get("AGENT_TOOL", os.environ.get("COMMANDCODE_TOOL", DEFAULT_AGENT_TOOL))
    model = os.environ.get("AGENT_MODEL", os.environ.get("COMMANDCODE_MODEL", ""))
    if model:
        return f"{tool} {model} Agent"
    return f"{tool} Agent"


def get_agent_attribution_prefix():
    label = _detect_agent_label()
    return (
        f"{AUTOPILOT_BOT_MARKER}\n"
        f"🤖 **[{label}]** *Esta resposta e/ou ação foi gerada de forma autônoma "
        f"pelo assistente de IA [{label}] em nome de @{get_gh_username()}.*\n\n"
    )


# =============================================================================
# Pure helper functions (module-level, easily unit-testable)
# =============================================================================

def is_autopilot_comment(body: str) -> bool:
    """Detects agent-authored comments via stable marker (with legacy prefix fallback)."""
    if not body:
        return False
    if AUTOPILOT_BOT_MARKER in body:
        return True
    return body.startswith(_AGENT_PREFIX_START)


def is_bot_login(login: str) -> bool:
    """Returns True for known automation/bot review accounts."""
    if not login:
        return False
    lower = login.lower()
    if lower in KNOWN_BOT_LOGINS:
        return True
    if lower.endswith("[bot]"):
        return True
    return any(lower.startswith(prefix) for prefix in KNOWN_BOT_LOGIN_PREFIXES)


def _state_file_path() -> str:
    """Returns the path to the persistent state file (canonical name)."""
    return os.path.join(get_git_dir(), STATE_FILE_PRIMARY)


def _safe_json_load(raw: str) -> Any:
    """Loads JSON defensively. Returns None on empty/invalid input instead of raising."""
    if not raw or not raw.strip():
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _env_max_retries() -> int:
    """Reads GIT_PR_AUTOPILOT_MAX_RETRIES from env with validation."""
    raw = os.environ.get("GIT_PR_AUTOPILOT_MAX_RETRIES")
    if not raw:
        return DEFAULT_MAX_RETRIES
    try:
        value = int(raw)
        return max(0, value)
    except ValueError:
        return DEFAULT_MAX_RETRIES


def _graphql_f_value(value: Any) -> str:
    """Formats a Python value for gh's ``-F key=value`` GraphQL variable passing.

    gh ``-F`` treats the value as a string; GraphQL coerces based on the query's
    variable types (String!, Int!, ID!, ...).
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    return str(value)


# Remote-URL parsing for the _get_owner_repo fallback.
# Matches the final two path components of a git remote URL, supporting:
#   https://github.com/owner/repo.git
#   https://ghe.empresa.com/org/repo.git
#   git@github.com:owner/repo.git
#   ssh://git@ghe.example.com:2222/owner/repo.git
_REMOTE_URL_RE = re.compile(
    r"""
    (?:git@|ssh://git@|https?://)
    [^/:]+ (?::\d+)?      # host[:port]
    [:/]                  # separator: ':' for scp-style, '/' for URL
    (?P<owner>[^/]+)/     # owner segment
    (?P<repo>[^/]+?)      # repo segment (non-greedy)
    (?:\.git)?            # optional .git suffix
    /?$                   # end of string (optional trailing slash)
    """,
    re.VERBOSE,
)


def _parse_owner_repo_from_url(url: str) -> str | None:
    """Best-effort extraction of ``owner/repo`` from a git remote URL (any host).

    Returns ``None`` if the URL does not look like a GitHub-style remote.
    """
    if not url:
        return None
    match = _REMOTE_URL_RE.match(url.strip())
    if not match:
        return None
    owner = match.group("owner")
    repo = match.group("repo")
    if not owner or not repo or "/" in owner or "/" in repo:
        return None
    return f"{owner}/{repo}"


def _is_valid_node_id(node_id: str | None) -> bool:
    """Heuristic check for a GitHub GraphQL global node id.

    Real node ids look like ``PRRT_kwADAA...`` (base64-ish). We reject obviously
    bogus values (empty, with spaces, with quote chars) before sending them in a
    GraphQL variable, as a defense against corrupted JSON feedback files.
    """
    if not node_id or not isinstance(node_id, str):
        return False
    if len(node_id) < 8 or len(node_id) > 512:
        return False
    # Disallow whitespace and quotes — real node ids never contain them.
    if re.search(r"[\s\"'<>]", node_id):
        return False
    return True


def _classify_severity(body: str) -> str:
    """Classifies a comment body into a coarse severity bucket.

    Returns ``"high"``, ``"normal"``, or ``"info"``. Used by ADR enforcement
    and surfaced in the feedback JSON.
    """
    if not body:
        return "info"
    lower = body.lower()
    if any(k in lower for k in SECURITY_HIGH_KEYWORDS):
        return "high"
    return "normal"


def _references_security_rule(body: str) -> bool:
    """Returns True if the comment body references AGENTS.md, CLAUDE.md, or a skill path."""
    if not body:
        return False
    lower = body.lower()
    return any(ref in lower for ref in SECURITY_RULE_REFERENCES)


def _enforce_adr_rule(feedback: dict[str, Any] | None, reply_text: str) -> None:
    """Enforces the ADR rule for security-high feedback referencing AGENTS/skill.

    If the feedback is high-severity AND references AGENTS.md/CLAUDE.md/skills/,
    the reply must contain an ``ADR-NNN`` token or a URL. Otherwise exits with
    ``EXIT_CONFIG``.

    No-op when there is no feedback file (e.g. resolve called manually without
    a prior check-once).
    """
    if not feedback:
        return
    severity = str(feedback.get("severity", "")).lower()
    body = feedback.get("body", "") or ""
    is_security_high = severity == "high" or _references_security_rule(body)
    if not is_security_high:
        return
    has_adr = bool(ADR_PATTERN.search(reply_text or ""))
    has_url = bool(URL_PATTERN.search(reply_text or ""))
    if not (has_adr or has_url):
        exit_with(
            EXIT_CONFIG,
            "❌ security-high feedback que cita AGENTS.md/CLAUDE.md/skill exige "
            "um token ADR-NNN ou URL no reply. "
            "Corrija o código, aplique um ADR explícito, ou use --skip-adr-check "
            "(use com cautela).",
        )


# =============================================================================
# Validators section (methods on GitPRAutopilot, grouped here for readability)
# =============================================================================

def _detect_workspace(path: str) -> dict[str, Any] | None:
    """Detects workspace type(s) for a given directory.

    Module-level function (not a method) so it can be unit-tested without
    instantiating GitPRAutopilot.
    """
    found_types: list[str] = []
    for ws_type, markers in WORKSPACE_MARKERS.items():
        if any(os.path.exists(os.path.join(path, marker)) for marker in markers):
            found_types.append(ws_type)
    if not found_types:
        return None
    return {"path": path, "type": "+".join(found_types)}


def _python_tool_prefix(workspace_path: str, repo_root: str) -> list[str]:
    """Returns a command prefix for Python tools: uv/poetry/pipenv, or [] for venv/system."""
    abs_workspace = os.path.abspath(workspace_path)
    for directory in (abs_workspace, repo_root):
        if os.path.exists(os.path.join(directory, "uv.lock")):
            return ["uv", "run"]
    if os.path.exists(os.path.join(abs_workspace, "poetry.lock")):
        return ["poetry", "run"]
    if os.path.exists(os.path.join(abs_workspace, "Pipfile.lock")) or os.path.exists(
        os.path.join(abs_workspace, "Pipfile")
    ):
        return ["pipenv", "run"]
    return []


def _detect_node_package_manager(workspace_path: str = ".", repo_root: str = ".") -> str:
    """Detects npm/pnpm/yarn from workspace or monorepo root lockfiles."""
    abs_workspace = os.path.abspath(workspace_path)
    for directory in (abs_workspace, repo_root):
        if os.path.exists(os.path.join(directory, "pnpm-lock.yaml")):
            return "pnpm"
        if os.path.exists(os.path.join(directory, "yarn.lock")):
            return "yarn"
        if os.path.exists(os.path.join(directory, "package-lock.json")):
            return "npm"
    return "npm"


# Attach validator methods to GitPRAutopilot via assignment, keeping them
# grouped with the rest of the validator helpers above.

def _load_workspaces(self):
    """Loads workspaces from .autopilot.json (if present) or auto-detects recursively."""
    config = self._load_autopilot_config()
    overrides = config.get("workspaces")
    if overrides:
        log_info(f"📋 Loaded {len(overrides)} workspace(s) from .autopilot.json")
        return overrides
    return _discover_workspaces(".", max_depth=3)


def _discover_workspaces(root, max_depth=3):
    """Recursively discovers project workspaces, skipping non-project directories."""
    found: list[dict[str, Any]] = []
    _walk_for_workspaces(root, 0, max_depth, found)
    if not found:
        # Last resort: try root itself
        ws = _detect_workspace(root)
        if ws:
            found.append(ws)
    return found


def _walk_for_workspaces(path, depth, max_depth, found):
    """DFS to find workspaces. Stops descending into a dir once it's identified as a workspace."""
    if depth > max_depth:
        return
    ws = _detect_workspace(path)
    if ws and depth > 0:
        # Found a workspace in a subdirectory — don't descend further
        found.append(ws)
        return
    # If root has project markers AND subdirectories also have them,
    # we prefer the subdirectories (monorepo pattern). Only use root
    # if no children are found (checked in _discover_workspaces).
    try:
        entries = sorted(os.listdir(path))
    except OSError:
        return
    for entry in entries:
        if entry in _SKIP_DIRS or entry.startswith("."):
            continue
        child = os.path.join(path, entry)
        if os.path.isdir(child):
            _walk_for_workspaces(child, depth + 1, max_depth, found)


def _run_pre_push_gates_if_available(self) -> bool | None:
    """Runs repo pre-push gates script. Returns True/False if run, None if unavailable."""
    config = self._load_autopilot_config()
    if config.get("pre_push_gates") is False:
        return None

    gates_setting = config.get("pre_push_gates", "scripts/pre-push-gates.sh")
    if not gates_setting:
        return None

    root = self._get_repo_root()
    script_path = (
        gates_setting
        if os.path.isabs(gates_setting)
        else os.path.join(root, gates_setting)
    )
    if not os.path.isfile(script_path):
        return None

    base_branch = self._get_base_branch()
    base_ref = base_branch
    if not base_ref.startswith("origin/"):
        candidate = f"origin/{base_branch}"
        ret, _, _ = self.run_command(
            ["git", "rev-parse", "--verify", candidate], check=False
        )
        if ret == 0:
            base_ref = candidate

    ret_mb, mb_out, _ = self.run_command(
        ["git", "merge-base", "HEAD", base_ref], check=False
    )
    if ret_mb == 0 and mb_out.strip():
        base_ref = mb_out.strip()

    log_info(f"🚦 Running pre-push gates: {script_path} ({base_ref})")
    ret, stdout, stderr = self.run_command(
        ["bash", script_path, base_ref], check=False
    )
    if stdout.strip():
        log_info(stdout.strip())
    if ret != 0:
        if stderr.strip():
            log_error(stderr.strip())
        log_error("❌ Pre-push gates failed.")
        return False
    log_info("✅ Pre-push gates passed.")
    return True


def _run_workspace_validation(self, ws):
    """Runs lint + tests for a single workspace. Returns (lint_ok, test_ok, lint_output)."""
    ws_path = ws.get("path", ".")
    ws_type = ws.get("type", "")
    lint_cmd = ws.get("lint")
    test_cmd = ws.get("test")
    original_dir = os.getcwd()
    lint_ok, test_ok, lint_output = True, True, ""

    types = ws_type.split("+") if "+" in ws_type else [ws_type]
    repo_root = self._get_repo_root()

    try:
        if ws_path != ".":
            os.chdir(ws_path)

        # --- Lint ---
        lint_commands: list[list[str]] = []
        if lint_cmd:
            lint_commands.append(shlex.split(lint_cmd))
        else:
            for t in types:
                if t == "python":
                    py_prefix = _python_tool_prefix(ws_path, repo_root)
                    lint_commands.append(py_prefix + ["ruff", "check", "."])
                elif t == "node":
                    pm = _detect_node_package_manager(ws_path, repo_root)
                    lint_commands.append([pm, "run", "lint"])
                else:
                    default = WORKSPACE_DEFAULTS.get(t, {}).get("lint")
                    if default:
                        lint_commands.append(list(default))
                    else:
                        log_info(
                            f"⚠️ Workspace type '{t}' detected at [{ws_path}] but no "
                            "default lint runner — configure lint in .autopilot.json."
                        )

        for parts in lint_commands:
            ret, stdout, stderr = self.run_command(parts, check=False)
            if ret != 0:
                lint_ok = False
                lint_output += (stdout + stderr).strip() + "\n"
                log_info(
                    f"⚠️  LINT WARNING [{ws_path}] ({' '.join(parts[:2])}): "
                    f"{len((stdout + stderr).strip().splitlines())} issue(s) found. "
                    "The agent MUST fix these before proceeding."
                )
            else:
                log_info(f"✅ Lint passed [{ws_path}] ({' '.join(parts[:2])}).")

        # --- Tests ---
        test_commands: list[list[str]] = []
        if test_cmd:
            test_commands.append(shlex.split(test_cmd))
        else:
            for t in types:
                if t == "python":
                    py_prefix = _python_tool_prefix(ws_path, repo_root)
                    pytest_bin = "pytest"
                    if not py_prefix and os.path.exists(".venv/bin/pytest"):
                        pytest_bin = ".venv/bin/pytest"
                    test_commands.append(py_prefix + [pytest_bin])
                elif t == "node":
                    pm = _detect_node_package_manager(ws_path, repo_root)
                    test_commands.append([pm, "test"])
                else:
                    default = WORKSPACE_DEFAULTS.get(t, {}).get("test")
                    if default:
                        test_commands.append(list(default))
                    else:
                        log_info(
                            f"⚠️ Workspace type '{t}' detected at [{ws_path}] but no "
                            "default test runner — configure test in .autopilot.json."
                        )

        for parts in test_commands:
            ret, stdout, stderr = self.run_command(parts, check=False)
            if ret != 0:
                test_ok = False
                log_error(
                    f"❌ Tests FAILED [{ws_path}] ({' '.join(parts[:2])}): "
                    f"{(stdout + stderr).strip()[:500]}"
                )
            else:
                log_info(f"✅ Tests passed [{ws_path}] ({' '.join(parts[:2])}).")
    finally:
        os.chdir(original_dir)

    return lint_ok, test_ok, lint_output.strip()


def validate_code(
    self, force: bool = False, strict_lint: bool = False
) -> dict[str, Any]:
    """Runs linting and unit tests. Returns structured result for --json output."""
    self.check_git_status()
    result: dict[str, Any] = {
        "passed": True,
        "lint_ok": True,
        "tests_ok": True,
        "lint_warnings": [],
        "mode": "none",
    }

    if not force:
        gates_result = self._run_pre_push_gates_if_available()
        if gates_result is True:
            result["mode"] = "pre_push_gates"
            return result
        if gates_result is False:
            result["passed"] = False
            result["mode"] = "pre_push_gates_failed"
            return result

    if not force:
        hook_exists, hook_msg = self.detect_git_hooks()
        if hook_exists:
            log_info(
                f"✨ {hook_msg}. Skipping full-repo manual validation "
                "(gates run on git push)."
            )
            result["mode"] = "hooks_skip"
            return result

    workspaces = self._load_workspaces()
    if not workspaces:
        log_info("⚠️ No workspaces detected. Continuing without manual validation.")
        result["mode"] = "no_workspaces"
        return result

    result["mode"] = "manual"
    log_info(f"🧪 Validating {len(workspaces)} workspace(s)...")
    all_tests_ok = True
    lint_warnings: list[dict[str, str]] = []

    for ws in workspaces:
        ws_path = ws.get("path", ".")
        log_info(f"\n--- Workspace: {ws_path} ({ws.get('type', 'unknown')}) ---")
        lint_ok, test_ok, lint_output = self._run_workspace_validation(ws)
        if not lint_ok:
            lint_warnings.append({"path": ws_path, "output": lint_output})
        if not test_ok:
            all_tests_ok = False

    if lint_warnings:
        result["lint_ok"] = False
        result["lint_warnings"] = lint_warnings
        log_info(
            f"\n⚠️  LINT WARNINGS in {len(lint_warnings)} workspace(s). "
            "Agent must resolve these."
        )
        if strict_lint:
            result["passed"] = False
            log_error("❌ Strict lint enabled: aborting due to lint warnings.")
            return result

    if not all_tests_ok:
        result["passed"] = False
        result["tests_ok"] = False
        log_error("\n❌ One or more workspaces have failing tests. Aborting.")
        return result

    return result


# Bind validator methods onto the class.
GitPRAutopilot._load_workspaces = _load_workspaces  # type: ignore[attr-defined]
GitPRAutopilot._run_pre_push_gates_if_available = _run_pre_push_gates_if_available  # type: ignore[attr-defined]
GitPRAutopilot._run_workspace_validation = _run_workspace_validation  # type: ignore[attr-defined]
GitPRAutopilot.validate_code = validate_code  # type: ignore[attr-defined]


# =============================================================================
# 9. CLI
# =============================================================================

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="git-pr-autopilot",
        description="Git PR Autopilot CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # validate subcommand
    p_val = subparsers.add_parser(
        "validate", help="Sync branches and run local linting/tests"
    )
    p_val.add_argument("--target", default=None, help="Target branch (auto-detected from PR if omitted)")
    p_val.add_argument("--force", action="store_true", help="Force local validation tests even if hooks exist")
    p_val.add_argument("--no-sync", action="store_true", help="Skip branch sync/rebase")
    p_val.add_argument(
        "--json", action="store_true", help="Emit structured JSON result on stdout (validate only)"
    )
    p_val.add_argument(
        "--strict-lint",
        action="store_true",
        help="Exit with code 1 when lint warnings are found (enforces SKILL.md lint rule)",
    )

    # prepare-pr subcommand
    subparsers.add_parser(
        "prepare-pr",
        help="Collect git diff/log context for PR title and body (read-only)",
    )

    # ship subcommand
    p_ship = subparsers.add_parser("ship", help="Push branch and create Pull Request")
    p_ship.add_argument("--title", required=True, help="PR Title")
    p_ship.add_argument("--body", required=True, help="PR Description")
    p_ship.add_argument(
        "--target",
        default=None,
        help="Target branch (auto-detected from existing PR if omitted)",
    )
    p_ship.add_argument("--draft", action="store_true", help="Create as a draft PR")
    p_ship.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be pushed/created without network writes",
    )
    p_ship.add_argument(
        "--yes-push",
        action="store_true",
        help="Explicitly allow git push (required unless GIT_PR_AUTOPILOT_ALLOW_PUSH=1)",
    )
    p_ship.add_argument(
        "--json",
        action="store_true",
        help="Emit structured JSON result on stdout",
    )

    # wait subcommand (deprecated)
    p_wait = subparsers.add_parser(
        "wait-and-review",
        help="[DEPRECATED] Blocking polling of CI and reviews — use check-once",
        allow_abbrev=False,
    )
    p_wait.add_argument("--pr", type=int, default=None, help="PR Number (optional, will auto-detect)")
    p_wait.add_argument("--polls", type=int, default=5, help="Number of idle polling iterations")
    p_wait.add_argument("--interval", type=int, default=120, help="Interval in seconds between polls")

    # check-once subcommand
    p_check = subparsers.add_parser(
        "check-once", help="Single non-blocking check of CI and reviews (returns JSON)"
    )
    p_check.add_argument("--pr", type=int, default=None, help="PR Number (optional, will auto-detect)")

    # resolve subcommand
    p_res = subparsers.add_parser("resolve", help="Reply and resolve review comment")
    p_res.add_argument("--pr", type=int, default=None, help="PR Number (optional, will auto-detect for current branch if omitted)")
    p_res.add_argument("--thread-id", required=True, help="Target comment thread ID")
    p_res.add_argument("--reply", required=True, help="Reply explanation / justification")
    p_res.add_argument("--pertinent", choices=["true", "false"], required=True, help="Whether changes were applied")
    p_res.add_argument(
        "--skip-adr-check",
        action="store_true",
        help="Skip ADR enforcement for security-high feedback (use with caution).",
    )
    p_res.add_argument(
        "--json",
        action="store_true",
        help="Emit structured JSON result on stdout",
    )

    return parser


# --- subcommand handlers ---------------------------------------------------

def _cmd_validate(autopilot: GitPRAutopilot, args) -> int:
    json_mode = args.json
    if not json_mode:
        pr_base = autopilot._detect_pr_info().get("baseRefName")
        if pr_base:
            autopilot.target_branch = pr_base
            log_info(f"🔍 Auto-detected base branch from PR: {pr_base}")
        else:
            log_info(f"🔍 Using default base branch: {autopilot.target_branch}")
    autopilot.sync_branches(no_sync=args.no_sync)
    validation = autopilot.validate_code(force=args.force, strict_lint=args.strict_lint)
    if json_mode:
        emit_json(validation)
    return EXIT_OK if validation.get("passed", True) else EXIT_RECOVERABLE


def _cmd_prepare_pr(autopilot: GitPRAutopilot, args) -> int:
    emit_json(autopilot.prepare_pr())
    return EXIT_OK


def _cmd_ship(autopilot: GitPRAutopilot, args) -> int:
    explicit_target = args.target
    if not explicit_target:
        pr_base = autopilot._detect_pr_info().get("baseRefName")
        if pr_base:
            autopilot.target_branch = pr_base
            log_info(f"🔍 Auto-detected base branch from PR: {pr_base}")
    result = autopilot.ship_pr(
        title=args.title,
        body=args.body,
        draft=args.draft,
        dry_run=args.dry_run,
        yes_push=args.yes_push,
    )
    if args.json or args.dry_run:
        emit_json(result)
    return EXIT_OK


def _cmd_wait_and_review(autopilot: GitPRAutopilot, args) -> int:
    autopilot.wait_and_review(pr_number=args.pr, max_idle_polls=args.polls, interval=args.interval)
    return EXIT_OK


def _cmd_check_once(autopilot: GitPRAutopilot, args) -> int:
    autopilot.check_once(pr_number=args.pr)
    return EXIT_OK


def _cmd_resolve(autopilot: GitPRAutopilot, args) -> int:
    is_pertinent = args.pertinent == "true"
    result = autopilot.resolve_and_reply_comment(
        pr_number=args.pr,
        thread_id=args.thread_id,
        reply_text=args.reply,
        is_pertinent=is_pertinent,
        skip_adr_check=args.skip_adr_check,
    )
    if args.json:
        emit_json(result)
    return EXIT_OK


# Dispatch table — replaces the long if/elif chain.
_COMMAND_DISPATCH: dict[str, Any] = {
    "validate": _cmd_validate,
    "prepare-pr": _cmd_prepare_pr,
    "ship": _cmd_ship,
    "wait-and-review": _cmd_wait_and_review,
    "check-once": _cmd_check_once,
    "resolve": _cmd_resolve,
}


def main():
    parser = _build_parser()
    args = parser.parse_args()
    _configure_logging()

    explicit_target = getattr(args, "target", None)
    autopilot = GitPRAutopilot(target_branch=explicit_target or None)

    handler = _COMMAND_DISPATCH.get(args.command)
    if handler is None:  # pragma: no cover - argparse enforces choices
        parser.error(f"Unknown command: {args.command}")

    exit_code = handler(autopilot, args)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
