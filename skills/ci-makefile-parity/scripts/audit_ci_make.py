#!/usr/bin/env python3
"""Audit how CI pipeline jobs use the root Makefile, for any supported provider.

Providers are auto-detected from the repository: CircleCI (.circleci/config.yml),
GitHub Actions (.github/workflows/*.yml) and GitLab CI (.gitlab-ci.yml).

For every job it reports:

FAIL — breaks "the Makefile is the single definition of each check":
  * a make step names a target that no audited Makefile defines;
  * that target is missing from .PHONY;
  * a make step runs outside the repo root (working directory set);
  * the job runs make and has a path filter that does not match every audited
    Makefile — a recipe change would not trigger the job.
CANDIDATE — a shell step that does not invoke make: a bootstrap step (install,
  cache, checkout helper) or a check still to convert.
INFO — something the script cannot verify (in-job path filters, reusable
  workflows, make -C/-f, extends/include) and a human must check.

Exit 0 when there is no FAIL, 1 otherwise. Needs PyYAML:

    uv run --no-project --with pyyaml python <skill>/scripts/audit_ci_make.py
    ... --provider github --workflow ci --makefile Makefile --makefile mk/ci.mk
"""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

RULE_RE = re.compile(r"^([A-Za-z0-9_./-]+)\s*:(?![=])\s*(.*)$")
INCLUDE_RE = re.compile(r"^-?include\s+(.+)$")
MAKE_RE = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*(?:g?make|\$\(MAKE\))(?:\s|$)")
FLAGS_WITH_VALUE = {"-I", "-o", "-W"}
OTHER_MAKEFILE_RE = re.compile(r"^(-C|-f|--directory|--file)")
CIRCLECI_PATH_KEYS = ("patterns", "pattern", "paths", "path_patterns", "path-patterns")
GITLAB_RESERVED = {
    "default", "include", "stages", "variables", "workflow", "image", "services",
    "cache", "before_script", "after_script", "pages",
}  # fmt: skip
PREVIEW_CHARS = 90


@dataclass
class Step:
    label: str
    command: str
    workdir: str | None = None


@dataclass
class PathFilter:
    kind: str  # "regex" or "glob"
    include: list[str]
    exclude: list[str] = field(default_factory=list)
    origin: str = ""


@dataclass
class Job:
    provider: str
    group: str
    name: str
    steps: list[Step] = field(default_factory=list)
    filters: list[PathFilter] = field(default_factory=list)
    infos: list[str] = field(default_factory=list)


@dataclass
class Makefiles:
    paths: list[str]
    rules: set[str]
    phony: set[str]


# --------------------------------------------------------------------------- Makefile


def load_makefiles(root: Path, entries: list[Path]) -> Makefiles:
    queue, seen = list(entries), []
    rules: set[str] = set()
    phony: set[str] = set()
    while queue:
        path = queue.pop(0).resolve()
        if path in seen or not path.is_file():
            continue
        seen.append(path)
        text = path.read_text(encoding="utf-8")
        rules |= {m.group(1) for line in text.splitlines() if (m := RULE_RE.match(line))}
        phony |= phony_targets(text)
        queue += included_makefiles(path, text)
    rel = [str(p.relative_to(root)) if p.is_relative_to(root) else str(p) for p in seen]
    return Makefiles(rel, rules, phony)


def phony_targets(text: str) -> set[str]:
    targets: set[str] = set()
    for chunk in text.split(".PHONY:")[1:]:
        targets |= set(chunk.split("\n\n", 1)[0].split("\n.", 1)[0].replace("\\", " ").split())
    return targets


def included_makefiles(path: Path, text: str) -> list[Path]:
    found = []
    for line in text.splitlines():
        match = INCLUDE_RE.match(line.strip())
        if match and "$" not in match.group(1):
            found += [path.parent / name for name in match.group(1).split()]
    return found


# --------------------------------------------------------------------------- providers


def circleci_jobs(root: Path) -> Iterator[Job]:
    config_path = root / ".circleci" / "config.yml"
    if not config_path.is_file():
        return
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    jobs = config.get("jobs", {})
    for workflow, spec in (config.get("workflows") or {}).items():
        if not isinstance(spec, dict) or "jobs" not in spec:
            continue
        for entry in spec["jobs"]:
            name = entry if isinstance(entry, str) else next(iter(entry))
            job = Job("circleci", workflow, name)
            body = jobs.get(name)
            if isinstance(body, dict):
                fill_circleci_job(job, body)
            else:
                job.infos.append("not a job of this config (approval or orb job)")
            yield job


def fill_circleci_job(job: Job, body: dict[str, Any]) -> None:
    # A job-level working_directory is where `checkout` puts the repo, i.e. the root;
    # only a step-level one moves make away from it.
    for index, step in enumerate(body.get("steps", [])):
        if not isinstance(step, dict):
            continue
        kind, value = next(iter(step.items()))
        if kind == "run":
            run = {"command": value} if isinstance(value, str) else value
            label = str(run.get("name") or f"run[{index}]")
            workdir = run.get("working_directory")
            job.steps.append(Step(label, str(run.get("command", "")), workdir))
        elif isinstance(value, dict):
            for key in CIRCLECI_PATH_KEYS:
                if isinstance(value.get(key), str):
                    job.filters.append(PathFilter("regex", [value[key]], origin=f"{kind}.{key}"))


def github_jobs(root: Path) -> Iterator[Job]:
    folder = root / ".github" / "workflows"
    if not folder.is_dir():
        return
    for path in sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")]):
        spec = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        triggers = spec.get("on", spec.get(True))  # YAML 1.1 parses `on` as True
        filters = github_filters(triggers)
        wf_dir = ((spec.get("defaults") or {}).get("run") or {}).get("working-directory")
        for job_id, body in (spec.get("jobs") or {}).items():
            job = Job("github", path.stem, job_id, filters=list(filters))
            fill_github_job(job, body or {}, wf_dir)
            yield job


def github_filters(triggers: Any) -> list[PathFilter]:
    filters: list[PathFilter] = []
    if not isinstance(triggers, dict):
        return filters
    for event in ("push", "pull_request", "pull_request_target"):
        spec = triggers.get(event)
        if not isinstance(spec, dict):
            continue
        include = [p for p in spec.get("paths", []) if not p.startswith("!")]
        exclude = [p[1:] for p in spec.get("paths", []) if p.startswith("!")]
        exclude += list(spec.get("paths-ignore", []))
        if include or exclude:
            filters.append(PathFilter("glob", include or ["**"], exclude, f"on.{event}"))
    return filters


def fill_github_job(job: Job, body: dict[str, Any], wf_dir: str | None) -> None:
    if "uses" in body:
        job.infos.append(f"reusable workflow job (uses: {body['uses']}): audit it separately")
        return
    job_dir = ((body.get("defaults") or {}).get("run") or {}).get("working-directory", wf_dir)
    for index, step in enumerate(body.get("steps", [])):
        label = str(step.get("name") or step.get("id") or f"step[{index}]")
        if "run" in step:
            workdir = step.get("working-directory", job_dir)
            job.steps.append(Step(label, str(step["run"]), workdir))
        elif "paths-filter" in str(step.get("uses", "")):
            job.infos.append(
                f"in-job path filter ({step['uses']}): check that it covers the Makefile"
            )


def gitlab_jobs(root: Path) -> Iterator[Job]:
    path = root / ".gitlab-ci.yml"
    if not path.is_file():
        return
    spec = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for name, body in spec.items():
        if name in GITLAB_RESERVED or name.startswith(".") or not isinstance(body, dict):
            continue
        job = Job("gitlab", "pipeline", name, filters=gitlab_filters(body))
        if "extends" in body or "include" in spec:
            job.infos.append("extends/include not resolved: inherited scripts are not audited")
        for key in ("before_script", "script"):
            lines = body.get(key) or []
            for index, line in enumerate([lines] if isinstance(lines, str) else lines):
                job.steps.append(Step(f"{key}[{index}]", str(line)))
        yield job


def gitlab_filters(body: dict[str, Any]) -> list[PathFilter]:
    changes: list[str] = []
    for rule in body.get("rules") or []:
        value = rule.get("changes") if isinstance(rule, dict) else None
        changes += value.get("paths", []) if isinstance(value, dict) else (value or [])
    only = body.get("only")
    if isinstance(only, dict):
        changes += only.get("changes", [])
    return [PathFilter("glob", changes, origin="rules.changes")] if changes else []


PROVIDERS = {"circleci": circleci_jobs, "github": github_jobs, "gitlab": gitlab_jobs}


# --------------------------------------------------------------------------- checks


def logical_lines(command: str) -> list[str]:
    joined = re.sub(r"\\\n\s*", " ", command)
    return [
        line.strip()
        for line in joined.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


# Provider templates (CircleCI `<< x >>`, GitHub `${{ x }}`) hold spaces; mask
# them so `VAR=<< pipeline.parameters.x >>` stays one token, not fake targets.
TEMPLATE_RE = re.compile(r"<<.*?>>|\$\{\{.*?\}\}", re.DOTALL)


def make_args(line: str) -> list[str]:
    line = TEMPLATE_RE.sub("TEMPLATE", line)
    try:
        tokens = shlex.split(line)
    except ValueError:
        tokens = line.split()
    while tokens and "=" in tokens[0] and not tokens[0].startswith("-"):
        tokens.pop(0)
    return tokens[1:]


def check_targets(label: str, args: list[str], makefiles: Makefiles) -> tuple[list[str], list[str]]:
    fails: list[str] = []
    if any(OTHER_MAKEFILE_RE.match(token) for token in args):
        return fails, [f"{label}: make -C/-f uses another Makefile; targets not checked"]
    skip_next = False
    for token in args:
        if skip_next:
            skip_next = False
            continue
        skip_next = token in FLAGS_WITH_VALUE
        if token.startswith("-") or "=" in token or token.isdigit():
            continue
        if token not in makefiles.rules:
            fails.append(
                f"{label}: target {token!r} is not defined in {', '.join(makefiles.paths)}"
            )
        elif token not in makefiles.phony:
            fails.append(f"{label}: target {token!r} is missing from .PHONY")
    return fails, []


def filter_matches(path_filter: PathFilter, path: str) -> bool:
    if path_filter.kind == "regex":
        return any(re.search(pattern, path) for pattern in path_filter.include)
    included = any(glob_regex(g).match(path) for g in path_filter.include)
    return included and not any(glob_regex(g).match(path) for g in path_filter.exclude)


def glob_regex(glob: str) -> re.Pattern[str]:
    out, index = "", 0
    while index < len(glob):
        if glob.startswith("**/", index):
            out, index = out + "(?:.*/)?", index + 3
        elif glob.startswith("**", index):
            out, index = out + ".*", index + 2
        else:
            char = glob[index]
            out += {"*": "[^/]*", "?": "[^/]"}.get(char, re.escape(char))
            index += 1
    return re.compile(f"^{out}$")


def check_filters(job: Job, makefiles: Makefiles) -> list[str]:
    fails = []
    for path_filter in job.filters:
        try:
            missing = [p for p in makefiles.paths if not filter_matches(path_filter, p)]
        except re.error as exc:
            fails.append(f"path filter {path_filter.origin} does not compile: {exc}")
            continue
        if missing:
            fails.append(
                f"path filter {path_filter.origin} does not match {', '.join(missing)}: "
                "a recipe change would not run this job"
            )
    return fails


@dataclass
class Report:
    fails: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)
    infos: list[str] = field(default_factory=list)
    make_steps: int = 0


def audit(job: Job, makefiles: Makefiles) -> Report:
    report = Report(infos=list(job.infos))
    for step in job.steps:
        lines = logical_lines(step.command)
        if not lines or not all(MAKE_RE.match(line) for line in lines):
            preview = next((line for line in lines if not MAKE_RE.match(line)), "")
            report.candidates.append(f"{step.label!r}: {preview[:PREVIEW_CHARS]}")
            continue
        report.make_steps += 1
        if step.workdir not in (None, ".", "./"):
            report.fails.append(f"{step.label!r}: make runs in {step.workdir!r}, not the repo root")
        for line in lines:
            fails, infos = check_targets(repr(step.label), make_args(line), makefiles)
            report.fails += fails
            report.infos += infos
    if report.make_steps:
        report.fails += check_filters(job, makefiles)
    return report


# --------------------------------------------------------------------------- CLI


def repo_root() -> Path:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return Path.cwd()
    return Path(out)


def print_report(job: Job, report: Report) -> None:
    print(f"\n## {job.name} ({report.make_steps} make step(s))")
    for prefix, lines in (("FAIL", report.fails), ("INFO", report.infos)):
        for line in lines:
            print(f"  {prefix} {line}")
    for line in report.candidates:
        print(f"  CANDIDATE {line}")
    if not (report.fails or report.candidates or report.infos):
        print("  OK")


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n", 1)[0])
    parser.add_argument("--root", type=Path, default=None, help="repository root")
    parser.add_argument("--provider", action="append", choices=sorted(PROVIDERS))
    parser.add_argument("--workflow", action="append", help="workflow/file name to audit")
    parser.add_argument("--makefile", action="append", type=Path, help="default: <root>/Makefile")
    args = parser.parse_args()

    root = (args.root or repo_root()).resolve()
    makefiles = load_makefiles(root, args.makefile or [root / "Makefile"])
    total, seen = 0, set()
    for provider in args.provider or sorted(PROVIDERS):
        for job in PROVIDERS[provider](root):
            if args.workflow and job.group not in args.workflow:
                continue
            if (job.provider, job.group) not in seen:
                seen.add((job.provider, job.group))
                print(f"\n# {job.provider} · {job.group}")
            report = audit(job, makefiles)
            print_report(job, report)
            total += len(report.fails)
    if not seen:
        print("no CI configuration found (CircleCI, GitHub Actions, GitLab CI)")
    print(f"\n{total} FAIL(s) · makefiles: {', '.join(makefiles.paths) or 'none found'}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
