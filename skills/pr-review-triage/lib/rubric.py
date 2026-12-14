"""Rule definitions for pr-review-triage.

The 3 verdicts:
  RESOLVABLE — bot is right, code change is needed before close.
  DEFENSIBLE — bot has a valid concern, current code is correct, but
               evidence must be inline in the code (explicit check, comment,
               test, type annotation). NOT a "intentional" hand-wave.
  OVERRULE   — bot is factually wrong or out of scope. Requires
               explicit human confirmation.

Each verdict has:
  - label: short identifier
  - description: one-line summary
  - close_criteria: what must be true before resolving the thread
  - evidence_types: what counts as inline evidence (for DEFENSIBLE)
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VerdictRule:
    label: str
    description: str
    close_criteria: str
    evidence_types: tuple[str, ...] = ()


RESOLVABLE = VerdictRule(
    label="RESOLVABLE",
    description="Bot is right. Code change is needed before close.",
    close_criteria=(
        "1. Apply the code change (or a substantively equivalent fix).\n"
        "2. Run local CI/lint to confirm no regression.\n"
        "3. Commit + push.\n"
        "4. Reply to the thread citing the commit SHA + the specific change.\n"
        "5. Resolve the thread only AFTER the reply is posted."
    ),
)


DEFENSIBLE = VerdictRule(
    label="DEFENSIBLE",
    description=(
        "Bot has a valid concern but the current code is correct. "
        "Inline evidence is required."
    ),
    close_criteria=(
        "1. Add at least one piece of inline evidence in the code:\n"
        "   - explicit check that raises (e.g. `if event_id is None: raise ValueError(...)`);\n"
        "     never `assert`, which `python -O` strips\n"
        "   - type narrowing (e.g. `x: str = ... if isinstance(x, str) else \"\"`)\n"
        "   - explicit code comment explaining the trade-off\n"
        "   - test that exercises the path the bot worried about\n"
        "2. A 'intentional' / 'won\\'t fix' reply with no inline evidence is NOT defensible.\n"
        "3. Reply to the thread citing the specific line that proves the concern is handled.\n"
        "4. Resolve the thread only AFTER the reply is posted."
    ),
    evidence_types=("explicit_check", "type_narrowing", "comment", "test"),
)


OVERRULE = VerdictRule(
    label="OVERRULE",
    description="Bot is factually wrong or the concern is out of scope.",
    close_criteria=(
        "1. Show the bot's claim and the evidence it's wrong (file listing, "
        "test output, docs link, etc.).\n"
        "2. Get explicit human confirmation before closing.\n"
        "3. If the bot's premise is wrong but the spirit has a point, downgrade "
        "to DEFENSIBLE and add inline evidence instead of overrule."
    ),
)


VERDICTS: dict[str, VerdictRule] = {
    v.label: v for v in (RESOLVABLE, DEFENSIBLE, OVERRULE)
}


# Patterns that hint at the verdict (heuristic only — agent must still apply
# adversarial analysis). These are SHORT-CIRCUITS for obvious cases, not a
# substitute for reading the comment.
HINT_PATTERNS: dict[str, tuple[str, ...]] = {
    "RESOLVABLE": (
        "won't compile",
        "syntax error",
        "import error",
        "missing import",
        "undefined name",
        "type error",
        "ruff",
        "mypy",
        "broken",
        "doesn't work",
        "crashes",
        "test failure",
    ),
    "OVERRULE": (
        "file does not exist",
        "ghost entry",
        "out of scope",
        "wrong repo",
        "wrong file",
        "not applicable",
    ),
    "DEFENSIBLE": (
        "race condition",
        "toctou",
        "timezone",
        "n+1",
        "performance",
        "defensive coding",
        "cardinal sin",
        "footgun",
        "broad except",
    ),
}
