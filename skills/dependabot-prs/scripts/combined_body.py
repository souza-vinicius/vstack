#!/usr/bin/env python3
"""Build the body of a combined Dependabot PR from inventory.py JSON output.

`Closes #N` is emitted only for PRs whose updates were all kept: closing a PR whose
update was dropped would discard that update, since Dependabot treats a PR closed
without merge as a dismissed version.

Usage:
    inventory.py --format json > inventory.json
    combined_body.py --inventory inventory.json --include 615,617,624 \
        --drop "624:@sentry/core=quebra o build: <erro>" \
        --skip "618=CI da base quebrado" \
        [--extra notes.md]
"""

from __future__ import annotations

import argparse
import json
import sys


def parse_drops(values: list[str]) -> dict[int, dict[str, str]]:
    drops: dict[int, dict[str, str]] = {}
    for value in values:
        target, _, reason = value.partition("=")
        number, _, dependency = target.partition(":")
        if not dependency or not reason:
            sys.exit(f"--drop must be PR:dependency=reason, got {value!r}")
        drops.setdefault(int(number), {})[dependency] = reason
    return drops


def parse_skips(values: list[str]) -> dict[int, str]:
    skips = {}
    for value in values:
        number, _, reason = value.partition("=")
        if not reason:
            sys.exit(f"--skip must be PR=reason, got {value!r}")
        skips[int(number)] = reason
    return skips


def update_label(dep: dict) -> str:
    return f"{dep['name']} {dep['from'] or '?'}→{dep['to'] or '?'}"


def validate(prs: dict[int, dict], include: list[int], drops: dict, skips: dict) -> None:
    for number in [*include, *drops, *skips]:
        if number not in prs:
            sys.exit(f"#{number} is not in the inventory")
    for number, deps in drops.items():
        if number not in include:
            sys.exit(f"--drop targets #{number}, which is not in --include")
        names = {d["name"] for d in prs[number]["dependencies"]}
        unknown = set(deps) - names
        if unknown:
            sys.exit(f"#{number} has no update named {', '.join(sorted(unknown))}")
        if names <= set(deps):
            sys.exit(f"every update of #{number} was dropped; use --skip {number}=reason instead")
    overlap = set(include) & set(skips)
    if overlap:
        sys.exit(f"PR in both --include and --skip: {sorted(overlap)}")


def render(prs: dict[int, dict], include: list[int], drops: dict, skips: dict) -> str:
    rows, closes, left_out = [], [], []
    kept_count = 0
    for number in include:
        dropped = drops.get(number, {})
        for dep in prs[number]["dependencies"]:
            if dep["name"] in dropped:
                left_out.append(f"- #{number} {update_label(dep)}: {dropped[dep['name']]}")
                continue
            kept_count += 1
            rows.append(
                f"| #{number} | {update_label(dep)} | {dep['bump']} | {dep['type']} | {dep['risk']} |"
            )
        if dropped:
            left_out.append(f"- #{number} fica aberto: só parte das atualizações entrou neste PR.")
        else:
            closes.append(f"Closes #{number}")
    for number, reason in skips.items():
        left_out.append(f"- #{number} {prs[number]['title']}: {reason}")

    lines = [
        "## Resumo",
        f"Combina {kept_count} atualizações de {len(include)} PRs do Dependabot.",
        "",
        "| PR original | Atualização | Bump | Tipo | Risco |",
        "| --- | --- | --- | --- | --- |",
        *rows,
    ]
    if left_out:
        lines += ["", "## Fora deste PR", *left_out]
    if closes:
        lines += ["", "## PRs substituídos", *closes]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--inventory", required=True, help="JSON from inventory.py --format json")
    parser.add_argument("--include", required=True, help="comma-separated PR numbers merged into the branch")
    parser.add_argument("--drop", action="append", default=[], help="PR:dependency=reason (repeatable)")
    parser.add_argument("--skip", action="append", default=[], help="PR=reason for PRs left out (repeatable)")
    parser.add_argument("--extra", help="markdown file appended verbatim (code changes, validation)")
    args = parser.parse_args()

    with open(args.inventory, encoding="utf-8") as fh:
        prs = {pr["number"]: pr for pr in json.load(fh)["prs"]}
    include = [int(n) for n in args.include.split(",") if n.strip()]
    drops, skips = parse_drops(args.drop), parse_skips(args.skip)
    validate(prs, include, drops, skips)

    body = render(prs, include, drops, skips)
    if args.extra:
        with open(args.extra, encoding="utf-8") as fh:
            body += "\n\n" + fh.read().strip()
    print(body)


if __name__ == "__main__":
    main()
