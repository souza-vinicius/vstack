#!/usr/bin/env python3
"""Inventory open Dependabot PRs and classify them by upgrade risk and next action.

Read-only: only calls `gh pr list` / `gh pr view`.

Usage:
    inventory.py [--repo OWNER/NAME] [--limit N] [--format markdown|json]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

LIST_FIELDS = (
    "number,title,url,headRefName,baseRefName,isDraft,mergeable,mergeStateStatus,createdAt,statusCheckRollup"
)
# `commits` is fetched per PR: requesting it in `gh pr list` exceeds GitHub's GraphQL node limit.
DETAIL_FIELDS = "commits,mergeable,mergeStateStatus"
FAILED = {"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"}
PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}
RISK_ORDER = {"high": 0, "medium": 1, "low": 2}
ACTION_ORDER = {"rebase": 0, "fix-ci": 1, "wait-ci": 2, "review": 3, "draft": 4}
UPDATE_LINE = re.compile(
    r"^(?:Updates|Bumps) \[?`?(?P<name>[^`\]\s]+)`?\]?(?:\([^)]*\))? from (?P<old>\S+) to (?P<new>\S+?)\.?$"
)


def gh(args: list[str]) -> str:
    result = subprocess.run(["gh", *args], check=False, capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"gh {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout


def parse_metadata(message: str) -> list[dict[str, str]]:
    """Parse the `updated-dependencies` YAML block Dependabot appends to its commits."""
    match = re.search(r"^updated-dependencies:\n(.*?)^\.\.\.$", message, re.DOTALL | re.MULTILINE)
    if not match:
        return []
    deps: list[dict[str, str]] = []
    for line in match.group(1).splitlines():
        entry = re.match(r"^\s*(-\s+)?([\w-]+):\s*(.*)$", line)
        if not entry:
            continue
        if entry.group(1):
            deps.append({})
        if deps:
            deps[-1][entry.group(2)] = entry.group(3).strip().strip("'\"")
    return deps


def parse_versions(text: str) -> dict[str, tuple[str, str]]:
    versions = {}
    for line in text.splitlines():
        match = UPDATE_LINE.match(line.strip())
        if match:
            versions[match["name"]] = (match["old"].lstrip("v"), match["new"].lstrip("v"))
    return versions


def numeric_parts(version: str) -> list[int]:
    return [int(p) for p in re.findall(r"\d+", version)[:3]]


def classify_bump(update_type: str, old: str | None, new: str | None) -> str:
    """Return major/minor/patch, treating 0.x minor bumps as major (semver allows breaks there)."""
    kind = update_type.rsplit("-", 1)[-1] if update_type else ""
    old_parts, new_parts = numeric_parts(old or ""), numeric_parts(new or "")
    if not kind and old_parts and new_parts:
        for label, a, b in zip(("major", "minor", "patch"), old_parts, new_parts):
            if a != b:
                kind = label
                break
    if kind == "minor" and old_parts and old_parts[0] == 0:
        return "major (0.x)"
    return kind or "unknown"


def dependency_risk(bump: str, dep_type: str) -> str:
    if bump.startswith("major") or bump == "unknown":
        return "high"
    if bump == "minor" and "development" not in dep_type:
        return "medium"
    return "low"


def ci_state(rollup: list[dict]) -> tuple[str, list[str]]:
    failing, pending = [], False
    for check in rollup or []:
        name = check.get("name") or check.get("context") or "?"
        result = check.get("conclusion") or check.get("state") or ""
        status = check.get("status") or ""
        if result in FAILED:
            failing.append(name)
        elif result not in PASSED or status not in {"", "COMPLETED"}:
            pending = True
    if failing:
        return "failing", failing
    if pending:
        return "pending", []
    return ("passing" if rollup else "none"), []


def ecosystem_and_dir(branch: str) -> tuple[str, str]:
    parts = branch.split("/")
    if len(parts) < 3 or parts[0] != "dependabot":
        return "?", "?"
    return parts[1], "/" + "/".join(parts[2:-1])


def next_action(pr: dict, ci: str) -> str:
    if pr["isDraft"]:
        return "draft"
    if pr["mergeable"] == "CONFLICTING" or pr["mergeStateStatus"] in {"DIRTY", "BEHIND"}:
        return "rebase"
    if ci == "failing":
        return "fix-ci"
    if ci == "pending":
        return "wait-ci"
    return "review"


def summarize(pr: dict) -> dict:
    messages = [c.get("messageHeadline", "") + "\n" + c.get("messageBody", "") for c in pr["commits"]]
    first = messages[0] if messages else ""
    versions = parse_versions(first)
    deps, seen = [], set()
    for meta in parse_metadata(first) or [{"dependency-name": n} for n in versions]:
        name = meta.get("dependency-name", "?")
        old, new = versions.get(name, (None, meta.get("dependency-version")))
        # Multi-module builds (e.g. Gradle) repeat the same update once per manifest.
        if (name, new) in seen:
            continue
        seen.add((name, new))
        bump = classify_bump(meta.get("update-type", ""), old, new)
        dep_type = meta.get("dependency-type", "unknown")
        deps.append(
            {
                "name": name,
                "from": old,
                "to": new,
                "bump": bump,
                "type": dep_type,
                "risk": dependency_risk(bump, dep_type),
            }
        )
    ci, failing = ci_state(pr["statusCheckRollup"])
    ecosystem, directory = ecosystem_and_dir(pr["headRefName"])
    created = datetime.fromisoformat(pr["createdAt"].replace("Z", "+00:00"))
    return {
        "number": pr["number"],
        "title": pr["title"],
        "url": pr["url"],
        "branch": pr["headRefName"],
        "base": pr["baseRefName"],
        "ecosystem": ecosystem,
        "directory": directory,
        "age_days": (datetime.now(timezone.utc) - created).days,
        "mergeable": pr["mergeable"],
        "merge_state": pr["mergeStateStatus"],
        "ci": ci,
        "failing_checks": failing,
        "foreign_commits": len(messages) > 1,
        "risk": min((d["risk"] for d in deps), key=RISK_ORDER.get, default="high"),
        "action": next_action(pr, ci),
        "dependencies": deps,
    }


def load_details(prs: list[dict], repo_args: list[str]) -> None:
    # The list query triggers GitHub's lazy mergeability computation; the pause lets it
    # finish so the per-PR query returns MERGEABLE/CONFLICTING instead of UNKNOWN.
    if any(pr["mergeable"] == "UNKNOWN" for pr in prs):
        time.sleep(3)
    for pr in prs:
        pr.update(json.loads(gh(["pr", "view", str(pr["number"]), *repo_args, "--json", DETAIL_FIELDS])))


def overlaps(items: list[dict]) -> dict[str, list[int]]:
    seen: dict[str, list[int]] = {}
    for item in items:
        for dep in item["dependencies"]:
            key = f"{item['ecosystem']}{item['directory']}:{dep['name']}"
            seen.setdefault(key, []).append(item["number"])
    return {k: v for k, v in seen.items() if len(v) > 1}


def render_markdown(items: list[dict]) -> str:
    lines = [
        f"Open Dependabot PRs: {len(items)}",
        "",
        "| PR | Action | Risk | CI | Ecosystem:dir | Age | Updates |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in items:
        risky = [d for d in item["dependencies"] if d["risk"] != "low"]
        low = len(item["dependencies"]) - len(risky)
        deps = ", ".join(
            f"{d['name']} {d['from'] or '?'}→{d['to'] or '?'} ({d['bump']}, {d['type']})" for d in risky
        )
        if low:
            deps += (", " if deps else "") + f"+{low} low"
        deps = deps or item["title"]
        ci = item["ci"] + (f" [{', '.join(item['failing_checks'])}]" if item["failing_checks"] else "")
        flags = " ⚠ non-Dependabot commits" if item["foreign_commits"] else ""
        lines.append(
            f"| #{item['number']} | {item['action']} | {item['risk']} | {ci} | "
            f"{item['ecosystem']}:{item['directory']} | {item['age_days']}d | {deps}{flags} |"
        )
    dupes = overlaps(items)
    if dupes:
        lines += ["", "Same dependency in more than one PR:"]
        lines += [f"- {key}: " + ", ".join(f"#{n}" for n in nums) for key, nums in dupes.items()]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--repo", help="OWNER/NAME (default: repo of the current directory)")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    args = parser.parse_args()

    repo_args = ["--repo", args.repo] if args.repo else []
    raw = gh(
        [
            "pr",
            "list",
            *repo_args,
            "--author",
            "app/dependabot",
            "--state",
            "open",
            "--limit",
            str(args.limit),
            "--json",
            LIST_FIELDS,
        ]
    )
    prs = json.loads(raw)
    load_details(prs, repo_args)
    items = sorted(
        (summarize(pr) for pr in prs),
        key=lambda i: (ACTION_ORDER[i["action"]], RISK_ORDER[i["risk"]], i["number"]),
    )
    if args.format == "json":
        print(json.dumps({"prs": items, "overlaps": overlaps(items)}, indent=2, ensure_ascii=False))
    else:
        print(render_markdown(items))


if __name__ == "__main__":
    main()
