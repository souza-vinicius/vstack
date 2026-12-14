#!/usr/bin/env python3
"""triage.py — format check-once JSON into a Markdown triage table.

Reads the JSON output of `git-pr-autopilot check-once --pr <N>` and emits
a Markdown table with one row per pending review comment. The agent
applies the pr-review-triage rubric to fill the Verdict column.

Usage:
  # 1. Capture check-once JSON (using git-pr-autopilot or equivalent JSON payload)
  git-pr-autopilot check-once --pr <N> > /tmp/check-once.json

  # 2. Format as triage table
  python3 <skill-dir>/scripts/triage.py --input /tmp/check-once.json

  # Or via stdin
  cat /tmp/check-once.json | python3 <skill-dir>/scripts/triage.py

The output table is a TEMPLATE. The agent fills the Verdict + Evidence
columns by applying the rubric (lib/rubric.py). Empty Verdict means
the agent hasn't classified yet — do not resolve threads in that state.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Allow `from lib.rubric import ...` when run as a script, from any
# cwd. The rubric module lives at <skill>/lib/rubric.py — resolve
# relative to this file, not the cwd.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from rubric import HINT_PATTERNS, VERDICTS  # noqa: E402


def _truncate(text: str | None, n: int = 120) -> str:
    if not text:
        return ""
    text = text.replace("\n", " ").strip()
    if len(text) <= n:
        return text
    return text[: n - 1] + "…"


def _hint_verdict(body: str | None) -> str | None:
    """Heuristic verdict hint based on body keywords. Agent must still apply adversarial analysis."""
    if not body:
        return None
    body_lower = body.lower()
    # Score each verdict by keyword matches; highest wins.
    scores: dict[str, int] = {}
    for verdict, patterns in HINT_PATTERNS.items():
        score = sum(1 for p in patterns if p in body_lower)
        if score:
            scores[verdict] = score
    if not scores:
        return None
    # Tiebreak order = insertion order of HINT_PATTERNS (RESOLVABLE,
    # OVERRULE, DEFENSIBLE). On a tie, `max` returns the first match
    # with the highest score, which is RESOLVABLE. This biases the hint
    # toward "patch it" rather than "wave it through" — explicit and
    # overridable by the agent's adversarial analysis.
    return max(scores, key=lambda v: scores[v])


def _is_self_reply(body: str) -> bool:
    """Heuristic: detect the agent's own reply patterns.

    The check-once JSON exposes only the LAST comment per thread, and
    that comment is almost always the agent's own reply (because the
    thread is now in "pending reply" state).  Bot critiques have
    distinct signatures: Kilo's "🔥 The Roast", CodeRabbit's
    "Actionable comments", Copilot's emoji-prefixed lines, etc.
    """
    bot_signatures = (
        "🔥 **The Roast**",
        "**The Roast**",
        "Actionable comments",
        "🤖",
    )
    if any(sig in body[:200] for sig in bot_signatures):
        return False
    # If none of the bot signatures match, assume it's a self-reply
    # (the agent's reply is the last comment per check-once design).
    return True


def _fetch_full_thread(thread_id: str) -> list[dict[str, Any]]:
    """Fetch all comments in a review thread using GraphQL."""
    query = f"""
    {{
      node(id: "{thread_id}") {{
        ... on PullRequestReviewThread {{
          isResolved
          comments(first: 50) {{
            nodes {{
              databaseId
              body
              author {{ login }}
              createdAt
            }}
          }}
        }}
      }}
    }}
    """
    import subprocess

    result = subprocess.run(
        ["gh", "api", "graphql", "-f", f"query={query}"],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(result.stdout)
    thread = (data.get("data") or {}).get("node") or {}
    if not thread:
        return []
    return thread.get("comments", {}).get("nodes", [])


def _is_bot_login(login: str) -> bool:
    """Heuristic: bot accounts have [bot] suffix or known bot names."""
    return login.endswith("[bot]") or login in {
        "kilocode-bot",
        "kilo-code-bot",
        "coderabbitai",
        "github-actions[bot]",
        "copilot-pull-request-reviewer[bot]",
    }


def format_triage(data: dict[str, Any], *, fetch_threads: bool = True) -> str:
    """Render the check-once JSON as a Markdown triage table.

    If `fetch_threads` is True (default), re-fetch each thread from
    GitHub to get the original bot critique. This is required when
    the agent has already replied — the check-once JSON only shows
    the last comment.
    """
    pr_number = data.get("pr_number", "?")
    ci_summary = data.get("ci_summary", "unknown")
    feedbacks = data.get("pending_feedbacks", [])

    lines: list[str] = []
    lines.append(f"# PR #{pr_number} review triage")
    lines.append("")
    lines.append(f"**CI:** {ci_summary}")
    lines.append("")
    lines.append(f"**Pending comments:** {len(feedbacks)}")
    lines.append("")

    if not feedbacks:
        lines.append("_No pending comments. PR is ready to merge._")
        lines.append("")
        return "\n".join(lines)

    lines.append("## Triage table")
    lines.append("")
    lines.append("| # | Verdict (hint) | Bot | Path:Line | Critique (truncated) | Evidence needed |")
    lines.append("|---|---|---|---|---|---|")
    for i, fb in enumerate(feedbacks, start=1):
        body = fb.get("body", "")
        # Try to get the original bot critique.
        critique_body = body
        critique_author = fb.get("author", "?")
        critique_source = "cached"
        if fetch_threads and _is_self_reply(body) and fb.get("thread_node_id"):
            try:
                comments = _fetch_full_thread(fb["thread_node_id"])
                # First non-self-reply comment = the original bot critique.
                for c in comments:
                    if not _is_self_reply(c.get("body", "")):
                        critique_body = c.get("body", "")
                        critique_author = (
                            (c.get("author") or {}).get("login", "?")
                        )
                        critique_source = "fetched"
                        break
            except Exception as e:  # pragma: no cover
                print(
                    f"WARN: failed to fetch thread {fb['thread_node_id']}: {e}",
                    file=sys.stderr,
                )
        # If we still have a self-reply cached (fetch failed or no
        # thread_node_id), do NOT silently substitute it as the bot
        # critique — that defeats the entire purpose of this skill.
        # Emit an explicit placeholder so the agent knows the original
        # critique is missing and must resolve manually.
        if critique_source == "cached" and _is_self_reply(critique_body):
            critique_body = (
                "_(original bot critique unavailable — thread_node_id "
                "missing or fetch failed; resolve manually before closing)_\n\n"
                f"Last comment cached:\n{critique_body}"
            )

        hint = _hint_verdict(critique_body) or "—"
        hint_display = f"**{hint}**" if hint != "—" else "—"
        path = fb.get("path") or "—"
        line = fb.get("line") or "—"
        path_line = f"`{path}:{line}`" if path != "—" else "—"
        critique_display = _truncate(critique_body, 120)
        if hint == "RESOLVABLE":
            evidence = "Apply code change + commit SHA"
        elif hint == "DEFENSIBLE":
            evidence = "Inline: explicit check / type narrowing / comment / test"
        elif hint == "OVERRULE":
            evidence = "Show evidence bot is wrong + human OK"
        else:
            evidence = "Apply rubric"
        lines.append(
            f"| {i} | {hint_display} | {critique_author} | {path_line} | {critique_display} | {evidence} |"
        )
    lines.append("")

    lines.append("## Verdict rules (single source of truth)")
    lines.append("")
    for v in VERDICTS.values():
        lines.append(f"### {v.label}")
        lines.append(f"_{v.description}_")
        lines.append("")
        for line_v in v.close_criteria.splitlines():
            lines.append(line_v)
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Format check-once JSON as a triage table.")
    parser.add_argument(
        "--input",
        "-i",
        type=Path,
        default=None,
        help="Path to check-once JSON. Reads from stdin if omitted.",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help="Write Markdown to this file. Defaults to stdout.",
    )
    parser.add_argument(
        "--no-fetch",
        action="store_true",
        help="Skip re-fetching threads from GitHub (use cached last-comment body).",
    )
    args = parser.parse_args()

    if args.input:
        data = json.loads(args.input.read_text())
    else:
        data = json.loads(sys.stdin.read())

    md = format_triage(data, fetch_threads=not args.no_fetch)
    if args.output:
        args.output.write_text(md)
        print(f"Wrote {args.output}", file=sys.stderr)
    else:
        print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
