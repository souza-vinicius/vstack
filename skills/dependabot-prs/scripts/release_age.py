#!/usr/bin/env python3
"""Report publish date, age and maturity date of each update listed by inventory.py.

Read-only: queries the public npm and PyPI registries, and `gh api` for GitHub Actions
release tags. Only covers the direct updates Dependabot lists; a repository's own
release-age checker also sees transitive lockfile entries and takes precedence.

Usage:
    inventory.py --format json > inventory.json
    release_age.py --inventory inventory.json [--min-age 7] [--pr 817,818]
                   [--now 2026-11-22] [--format markdown|json]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

TIMEOUT = 60


def fetch_json(url: str) -> dict | None:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.load(response)
    except Exception as err:  # registry outage or missing version: report as unknown
        print(f"warning: {url}: {err}", file=sys.stderr)
        return None


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def npm_published(name: str, version: str) -> datetime | None:
    doc = fetch_json("https://registry.npmjs.org/" + urllib.parse.quote(name, safe="@"))
    stamp = (doc or {}).get("time", {}).get(version)
    return parse_time(stamp) if stamp else None


def pypi_published(name: str, version: str) -> datetime | None:
    doc = fetch_json(f"https://pypi.org/pypi/{urllib.parse.quote(name)}/{urllib.parse.quote(version)}/json")
    stamps = [f["upload_time_iso_8601"] for f in (doc or {}).get("urls", []) if f.get("upload_time_iso_8601")]
    return min(map(parse_time, stamps)) if stamps else None


def action_published(name: str, version: str) -> datetime | None:
    repo = "/".join(name.split("/")[:2])
    for tag in (f"v{version}", version):
        result = subprocess.run(
            ["gh", "api", f"repos/{repo}/releases/tags/{tag}", "-q", ".published_at"],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            return parse_time(result.stdout.strip())
    return None


RESOLVERS = {
    "npm_and_yarn": npm_published,
    "pip": pypi_published,
    "uv": pypi_published,
    "github_actions": action_published,
}


def assess(pr: dict, dep: dict, min_age: int, now: datetime) -> dict:
    row = {
        "pr": pr["number"],
        "ecosystem": pr["ecosystem"],
        "name": dep["name"],
        "version": dep["to"],
        "published": None,
        "age_days": None,
        "matures_on": None,
        "status": "unknown",
    }
    resolver = RESOLVERS.get(pr["ecosystem"])
    published = resolver(dep["name"], dep["to"]) if resolver and dep.get("to") else None
    if published:
        matures = published + timedelta(days=min_age)
        row.update(
            published=published.date().isoformat(),
            age_days=(now - published).days,
            matures_on=matures.date().isoformat(),
            status="ok" if matures <= now else "young",
        )
    return row


def render_markdown(rows: list[dict], min_age: int) -> str:
    lines = [
        f"Idade mínima: {min_age} dias",
        "",
        "| PR | Ecosystem | Update | Published (UTC) | Age | Matures on | Status |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        age = "?" if r["age_days"] is None else f"{r['age_days']}d"
        lines.append(
            f"| #{r['pr']} | {r['ecosystem']} | {r['name']} {r['version']} | "
            f"{r['published'] or '?'} | {age} | {r['matures_on'] or '?'} | {r['status']} |"
        )
    young = [r["matures_on"] for r in rows if r["status"] == "young"]
    if young:
        lines += ["", f"Última maturidade entre as jovens: {max(young)}"]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--inventory", required=True, help="JSON from inventory.py --format json")
    parser.add_argument("--min-age", type=int, default=7, help="minimum release age in days")
    parser.add_argument("--pr", help="comma-separated PR numbers (default: all)")
    parser.add_argument("--now", help="reference date YYYY-MM-DD (default: now, UTC)")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    args = parser.parse_args()

    with open(args.inventory, encoding="utf-8") as fh:
        prs = json.load(fh)["prs"]
    if args.pr:
        wanted = {int(n) for n in args.pr.split(",") if n.strip()}
        prs = [pr for pr in prs if pr["number"] in wanted]
    now = (
        datetime.fromisoformat(args.now).replace(tzinfo=timezone.utc)
        if args.now
        else datetime.now(timezone.utc)
    )

    rows = [assess(pr, dep, args.min_age, now) for pr in prs for dep in pr["dependencies"]]
    if args.format == "json":
        young = [r["matures_on"] for r in rows if r["status"] == "young"]
        print(json.dumps({"min_age": args.min_age, "updates": rows, "latest_maturity": max(young, default=None)}, indent=2))
    else:
        print(render_markdown(rows, args.min_age))


if __name__ == "__main__":
    main()
