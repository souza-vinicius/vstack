"""Tests for module-level pure helpers."""

from __future__ import annotations

import pytest

import git_pr_autopilot as gpa


class TestIsAutopilotComment:
    def test_detects_stable_marker(self):
        assert gpa.is_autopilot_comment(f"prefix {gpa.AUTOPILOT_BOT_MARKER} suffix") is True

    def test_detects_legacy_prefix(self):
        body = "🤖 **[Some Tool Model Agent]** texto"
        assert gpa.is_autopilot_comment(body) is True

    def test_rejects_plain_comment(self):
        assert gpa.is_autopilot_comment("looks fine to me") is False

    def test_rejects_empty(self):
        assert gpa.is_autopilot_comment("") is False
        assert gpa.is_autopilot_comment(None) is False  # type: ignore[arg-type]


class TestIsBotLogin:
    @pytest.mark.parametrize(
        "login",
        [
            "dependabot[bot]",
            "renovate[bot]",
            "github-actions[bot]",
            "coderabbitai[bot]",
            "coderabbit[bot]",
            "copilot-pull-request-reviewer[bot]",
            "bugbot[bot]",
        ],
    )
    def test_known_bot_logins(self, login):
        assert gpa.is_bot_login(login) is True

    @pytest.mark.parametrize(
        "login",
        [
            "dependabot",
            "renovate-preview",
            "coderabbit-foo",
            "copilot-something",
            "github-actions-runner",
        ],
    )
    def test_known_prefixes(self, login):
        assert gpa.is_bot_login(login) is True

    def test_generic_bot_suffix(self):
        assert gpa.is_bot_login("somecustom[bot]") is True

    def test_human_login(self):
        assert gpa.is_bot_login("alice") is False
        assert gpa.is_bot_login("Bob") is False

    def test_empty(self):
        assert gpa.is_bot_login("") is False
        assert gpa.is_bot_login(None) is False  # type: ignore[arg-type]

    def test_case_insensitive(self):
        assert gpa.is_bot_login("Dependabot[Bot]") is True


class TestSafeJsonLoad:
    def test_valid_json(self):
        assert gpa._safe_json_load('{"a": 1}') == {"a": 1}

    def test_invalid_json_returns_none(self):
        assert gpa._safe_json_load("not json") is None

    def test_empty_returns_none(self):
        assert gpa._safe_json_load("") is None
        assert gpa._safe_json_load("   ") is None


class TestIsValidNodeId:
    def test_valid_node_id(self):
        assert gpa._is_valid_node_id("PRRT_kwADABCDEF123") is True

    @pytest.mark.parametrize("bad", ["", None, "short", "x" * 600])
    def test_invalid_length(self, bad):
        assert gpa._is_valid_node_id(bad) is False

    @pytest.mark.parametrize("bad", ['has"quote', "has space", "has'quote", "<bracket>"])
    def test_rejects_unsafe_chars(self, bad):
        assert gpa._is_valid_node_id(bad) is False


class TestClassifySeverity:
    def test_security_keyword(self):
        assert gpa._classify_severity("this is a security issue") == "high"

    def test_vulnerability_keyword(self):
        assert gpa._classify_severity("possible vulnerability here") == "high"

    def test_critical_keyword(self):
        assert gpa._classify_severity("this is critical") == "high"

    def test_cve_keyword(self):
        assert gpa._classify_severity("see CVE-2024-1234") == "high"

    def test_severity_label(self):
        assert gpa._classify_severity("Severity: High") == "high"

    def test_normal(self):
        assert gpa._classify_severity("rename this variable") == "normal"

    def test_empty(self):
        assert gpa._classify_severity("") == "info"
        assert gpa._classify_severity(None) == "info"  # type: ignore[arg-type]


class TestReferencesSecurityRule:
    def test_agents_md(self):
        assert gpa._references_security_rule("violation of AGENTS.md rules") is True

    def test_claude_md(self):
        assert gpa._references_security_rule("see CLAUDE.md") is True

    def test_skill_path(self):
        assert gpa._references_security_rule("violation of skills/my-skill") is True

    def test_no_reference(self):
        assert gpa._references_security_rule("just a nit") is False

    def test_empty(self):
        assert gpa._references_security_rule("") is False


class TestEnforceAdrRule:
    def test_no_feedback_is_noop(self):
        # Should not raise
        gpa._enforce_adr_rule(None, "any reply")

    def test_normal_severity_no_adr_needed(self):
        feedback = {"severity": "normal", "body": "typo here"}
        gpa._enforce_adr_rule(feedback, "fixed the typo")  # no raise

    def test_security_high_requires_adr_or_url(self):
        feedback = {"severity": "high", "body": "security issue"}
        with pytest.raises(SystemExit) as exc:
            gpa._enforce_adr_rule(feedback, "not pertinent")
        assert exc.value.code == gpa.EXIT_CONFIG

    def test_security_high_with_adr_passes(self):
        feedback = {"severity": "high", "body": "security issue"}
        gpa._enforce_adr_rule(feedback, "see ADR-042 for reasoning")  # no raise

    def test_security_high_with_url_passes(self):
        feedback = {"severity": "high", "body": "security issue"}
        gpa._enforce_adr_rule(feedback, "see https://example.com/adr")  # no raise

    def test_references_agents_requires_adr_even_if_normal(self):
        feedback = {"severity": "normal", "body": "violation of AGENTS.md"}
        with pytest.raises(SystemExit) as exc:
            gpa._enforce_adr_rule(feedback, "not pertinent")
        assert exc.value.code == gpa.EXIT_CONFIG

    def test_references_skill_requires_adr(self):
        feedback = {"severity": "normal", "body": "see skills/auth-check"}
        with pytest.raises(SystemExit) as exc:
            gpa._enforce_adr_rule(feedback, "not pertinent")
        assert exc.value.code == gpa.EXIT_CONFIG


class TestEnvMaxRetries:
    def test_default(self, monkeypatch):
        monkeypatch.delenv("GIT_PR_AUTOPILOT_MAX_RETRIES", raising=False)
        assert gpa._env_max_retries() == gpa.DEFAULT_MAX_RETRIES

    def test_valid(self, monkeypatch):
        monkeypatch.setenv("GIT_PR_AUTOPILOT_MAX_RETRIES", "5")
        assert gpa._env_max_retries() == 5

    def test_invalid_falls_back(self, monkeypatch):
        monkeypatch.setenv("GIT_PR_AUTOPILOT_MAX_RETRIES", "abc")
        assert gpa._env_max_retries() == gpa.DEFAULT_MAX_RETRIES

    def test_negative_clamped_to_zero(self, monkeypatch):
        monkeypatch.setenv("GIT_PR_AUTOPILOT_MAX_RETRIES", "-3")
        assert gpa._env_max_retries() == 0


class TestGraphqlFValue:
    def test_string(self):
        assert gpa._graphql_f_value("owner") == "owner"

    def test_int(self):
        assert gpa._graphql_f_value(42) == "42"

    def test_bool_true(self):
        assert gpa._graphql_f_value(True) == "true"

    def test_bool_false(self):
        assert gpa._graphql_f_value(False) == "false"

    def test_none(self):
        assert gpa._graphql_f_value(None) == ""
