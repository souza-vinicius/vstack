"""Unit tests for _hint_verdict tiebreak behavior."""

import sys
from pathlib import Path

# Setup path
SKILL_ROOT = Path(__file__).resolve().parents[2] / "skills" / "pr-review-triage"
sys.path.insert(0, str(SKILL_ROOT / "scripts"))
sys.path.insert(0, str(SKILL_ROOT / "lib"))

from triage import _hint_verdict  # noqa: E402


def test_empty_body_returns_none() -> None:
    assert _hint_verdict(None) is None
    assert _hint_verdict("") is None


def test_single_verdict_match() -> None:
    # "won't compile" → RESOLVABLE
    assert _hint_verdict("This won't compile") == "RESOLVABLE"
    # "file does not exist" → OVERRULE
    assert _hint_verdict("The file does not exist in this repo") == "OVERRULE"
    # "race condition" → DEFENSIBLE
    assert _hint_verdict("This is a race condition") == "DEFENSIBLE"


def test_tiebreak_favors_resolvable() -> None:
    """When RESOLVABLE and DEFENSIBLE have equal scores, RESOLVABLE wins."""
    # "broken" (RESOLVABLE) + "race condition" (DEFENSIBLE) = 1 each
    body = "This is broken due to a race condition"
    assert _hint_verdict(body) == "RESOLVABLE"


def test_higher_score_wins() -> None:
    """Higher keyword count wins regardless of insertion order."""
    # 2 DEFENSIBLE keywords vs 1 RESOLVABLE
    body = "race condition and broad except, but also broken"
    assert _hint_verdict(body) == "DEFENSIBLE"


def test_no_match_returns_none() -> None:
    assert _hint_verdict("Looks good to me, nice work!") is None


def test_defensible_evidence_never_recommends_assert():
    """`assert` is stripped by `python -O`, so the rubric must require explicit
    checks that raise instead of runtime asserts."""
    from rubric import DEFENSIBLE

    assert "assert " not in DEFENSIBLE.close_criteria
    assert "assertion" not in DEFENSIBLE.evidence_types
    assert "explicit_check" in DEFENSIBLE.evidence_types


def test_triage_table_evidence_hint_matches_rubric():
    import triage

    source = Path(triage.__file__).read_text(encoding="utf-8")
    assert "assertion /" not in source
    assert "explicit check / type narrowing / comment / test" in source
