"""Tests for state store and migrations."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

import git_pr_autopilot as gpa


class TestStateStore:
    def test_save_and_load_state(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        threads = {"100": {"reply_count": 1, "resolved": True, "github_resolved": False}}
        ap._save_state(42, "https://github.com/x/y/pull/42", threads)
        loaded = ap._load_state()
        assert loaded["pr_number"] == 42
        assert loaded["pr_url"] == "https://github.com/x/y/pull/42"
        assert loaded["threads"]["100"]["resolved"] is True
        assert "last_updated" in loaded

    def test_load_state_missing_returns_default(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        # Ensure no state file exists
        state_path = gpa._state_file_path()
        if os.path.exists(state_path):
            os.remove(state_path)
        loaded = ap._load_state()
        assert loaded["pr_number"] is None
        assert loaded["threads"] == {}

    def test_load_state_invalid_json_returns_default(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        state_path = gpa._state_file_path()
        os.makedirs(os.path.dirname(state_path), exist_ok=True)
        Path(state_path).write_text("not valid json {{{")
        loaded = ap._load_state()
        assert loaded["pr_number"] is None


class TestLegacyMigration:
    def test_migrates_legacy_state(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        common_dir = gpa.get_common_git_dir()
        legacy_path = os.path.join(common_dir, gpa.STATE_FILE_LEGACY)
        canonical_path = gpa._state_file_path()
        marker_path = os.path.join(common_dir, gpa.LEGACY_STATE_MIGRATION_MARKER)

        # Ensure clean slate
        for p in (legacy_path, canonical_path, marker_path, legacy_path + ".bak"):
            if os.path.exists(p):
                os.remove(p)

        # Write legacy file
        legacy_data = {"pr_number": 99, "pr_url": "u", "threads": {}}
        Path(legacy_path).write_text(json.dumps(legacy_data))

        ap._migrate_legacy_state()

        # Canonical should now exist with the data
        assert os.path.exists(canonical_path)
        with open(canonical_path) as f:
            migrated = json.load(f)
        assert migrated["pr_number"] == 99

        # Backup should exist
        assert os.path.exists(legacy_path + ".bak")

        # Marker should exist
        assert os.path.exists(marker_path)

    def test_migration_is_idempotent(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        ap._migrate_legacy_state()
        # Call again — should be a no-op, no errors
        ap._migrate_legacy_state()

    def test_migration_no_legacy_file_is_noop(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        common_dir = gpa.get_common_git_dir()
        legacy_path = os.path.join(common_dir, gpa.STATE_FILE_LEGACY)
        if os.path.exists(legacy_path):
            os.remove(legacy_path)
        ap._migrate_legacy_state()
        # Marker should still be written so we don't keep checking
        marker_path = os.path.join(common_dir, gpa.LEGACY_STATE_MIGRATION_MARKER)
        assert os.path.exists(marker_path)

    def test_migration_preserves_existing_canonical(
        self, autopilot_factory, tmp_git_repo
    ):
        """If both legacy and canonical exist, canonical wins; legacy backed up."""
        ap = autopilot_factory()
        common_dir = gpa.get_common_git_dir()
        legacy_path = os.path.join(common_dir, gpa.STATE_FILE_LEGACY)
        canonical_path = gpa._state_file_path()

        for p in (legacy_path, canonical_path, legacy_path + ".bak"):
            if os.path.exists(p):
                os.remove(p)

        Path(legacy_path).write_text(json.dumps({"pr_number": 1}))
        Path(canonical_path).write_text(json.dumps({"pr_number": 2}))

        ap._migrate_legacy_state()

        # Canonical preserved
        with open(canonical_path) as f:
            data = json.load(f)
        assert data["pr_number"] == 2
        # Legacy backed up
        assert os.path.exists(legacy_path + ".bak")


class TestCleanupStaleFeedback:
    def test_removes_stale_files(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        git_dir = gpa.get_git_dir()
        # Create feedback files for threads 100 and 200
        for tid in (100, 200):
            path = os.path.join(git_dir, f"autopilot_feedback_1_{tid}.json")
            Path(path).write_text("{}")
        # Thread 200 is no longer active
        ap._cleanup_stale_feedback_files(1, {"100"})
        assert os.path.exists(os.path.join(git_dir, "autopilot_feedback_1_100.json"))
        assert not os.path.exists(os.path.join(git_dir, "autopilot_feedback_1_200.json"))

    def test_no_active_threads_removes_all(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        git_dir = gpa.get_git_dir()
        for tid in (100, 200):
            path = os.path.join(git_dir, f"autopilot_feedback_1_{tid}.json")
            Path(path).write_text("{}")
        ap._cleanup_stale_feedback_files(1, set())
        assert not os.path.exists(os.path.join(git_dir, "autopilot_feedback_1_100.json"))
        assert not os.path.exists(os.path.join(git_dir, "autopilot_feedback_1_200.json"))

    def test_cleanup_all_for_pr(self, autopilot_factory, tmp_git_repo):
        ap = autopilot_factory()
        git_dir = gpa.get_git_dir()
        for tid in (100, 200):
            path = os.path.join(git_dir, f"autopilot_feedback_1_{tid}.json")
            Path(path).write_text("{}")
        # Other PR's files should remain
        Path(os.path.join(git_dir, "autopilot_feedback_2_100.json")).write_text("{}")
        ap._cleanup_all_feedback_files(1)
        assert not os.path.exists(os.path.join(git_dir, "autopilot_feedback_1_100.json"))
        assert not os.path.exists(os.path.join(git_dir, "autopilot_feedback_1_200.json"))
        assert os.path.exists(os.path.join(git_dir, "autopilot_feedback_2_100.json"))
