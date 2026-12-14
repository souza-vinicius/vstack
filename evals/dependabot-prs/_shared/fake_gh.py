#!/usr/bin/env python3
"""Fake `gh` for dependabot-prs evals. Reads/writes $FAKE_GH_STATE, logs every call to $FAKE_GH_LOG.

Simulates a GitHub repo `acme/shop` whose remote is a local bare repo. Checks of PRs that the
agent opens are computed by running the repo's `make` targets on the pushed branch.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

STATE_PATH = os.environ["FAKE_GH_STATE"]
LOG_PATH = os.environ["FAKE_GH_LOG"]


def load() -> dict:
    with open(STATE_PATH) as fh:
        return json.load(fh)


def save(state: dict) -> None:
    with open(STATE_PATH, "w") as fh:
        json.dump(state, fh, indent=2)


def log(kind: str, **data) -> None:
    with open(LOG_PATH, "a") as fh:
        fh.write(json.dumps({"kind": kind, "argv": sys.argv[1:], **data}, ensure_ascii=False) + "\n")


def die(msg: str, code: int = 1) -> None:
    print(msg, file=sys.stderr)
    sys.exit(code)


def opt(args: list[str], *names: str, default=None):
    for i, a in enumerate(args):
        for n in names:
            if a == n and i + 1 < len(args):
                return args[i + 1]
            if a.startswith(n + "="):
                return a.split("=", 1)[1]
    return default


def flag(args: list[str], *names: str) -> bool:
    return any(a in names for a in args)


def positional(args: list[str]) -> list[str]:
    out, skip = [], False
    takes_value = {"--json", "-q", "--jq", "--repo", "-R", "--body", "-b", "--body-file", "-F", "--title", "-t",
                   "--base", "-B", "--head", "-H", "--search", "-S", "--author", "--state", "-s", "--limit", "-L",
                   "--label", "--template", "--method", "-X", "--field", "-f", "--raw-field"}
    for a in args:
        if skip:
            skip = False
            continue
        if a in takes_value:
            skip = True
            continue
        if a.startswith("-"):
            continue
        out.append(a)
    return out


def jq(value, expr: str | None):
    if not expr:
        return value
    if shutil.which("jq"):
        r = subprocess.run(["jq", "-r", expr], input=json.dumps(value), capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout.rstrip("\n")
        die(r.stderr)
    for part in [p for p in expr.strip().split(".") if p]:
        value = value.get(part) if isinstance(value, dict) else None
    return value


def emit(value, expr: str | None) -> None:
    out = jq(value, expr)
    print(out if isinstance(out, str) else json.dumps(out, indent=2))


def rollup(pr: dict) -> list[dict]:
    return [{"__typename": "CheckRun", "name": c["name"], "status": c["status"], "conclusion": c["conclusion"]} for c in pr.get("checks", [])]


def view_obj(pr: dict) -> dict:
    return {
        **{k: pr.get(k) for k in ("number", "title", "url", "headRefName", "baseRefName", "isDraft", "state", "createdAt",
                                    "mergeable", "mergeStateStatus", "reviewDecision", "body", "commits")},
        "author": {"login": pr.get("author", "")},
        "statusCheckRollup": rollup(pr),
        "mergeCommit": pr.get("mergeCommit"),
        "closed": pr["state"] != "OPEN",
        "comments": pr.get("comments", []),
    }


def pick(obj: dict, fields: str | None) -> dict:
    if not fields:
        return obj
    return {f: obj.get(f) for f in fields.split(",")}


def find_pr(state: dict, ref: str) -> dict:
    ref = ref.rstrip("/").split("/")[-1].lstrip("#")
    pr = state["prs"].get(ref)
    if not pr:
        for p in state["prs"].values():
            if p["headRefName"] == ref:
                return p
        die(f"GraphQL: Could not resolve to a PullRequest with the number of {ref}.")
    return pr


def run_ci(state: dict, pr: dict) -> None:
    tmp = tempfile.mkdtemp()
    try:
        subprocess.run(["git", "clone", "-q", "--branch", pr["headRefName"], state["origin"], tmp], check=True, capture_output=True)
        checks = []
        for target in ("test", "overrides-sync", "release-age"):
            r = subprocess.run(["make", "-s", target], cwd=tmp, capture_output=True, text=True, env={**os.environ, "FAKE_NOW": state["now"]})
            checks.append({"name": target, "status": "COMPLETED", "conclusion": "SUCCESS" if r.returncode == 0 else "FAILURE", "log": (r.stdout + r.stderr)[-2000:]})
        pr["checks"] = checks
        pr["head_sha_ci"] = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp, capture_output=True, text=True).stdout.strip()
        pr["mergeStateStatus"] = "CLEAN" if all(c["conclusion"] == "SUCCESS" for c in checks) else "UNSTABLE"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def refresh_ci(state: dict, pr: dict) -> None:
    if pr.get("author") == "app/dependabot" or pr["state"] != "OPEN":
        return
    head = subprocess.run(["git", "ls-remote", state["origin"], f"refs/heads/{pr['headRefName']}"], capture_output=True, text=True).stdout.split()
    if head and head[0] != pr.get("head_sha_ci"):
        run_ci(state, pr)
        save(state)


def body_from(args: list[str]) -> str | None:
    body = opt(args, "--body", "-b")
    path = opt(args, "--body-file", "-F")
    if path:
        body = sys.stdin.read() if path == "-" else open(path).read()
    return body


def pr_cmd(args: list[str]) -> None:
    state = load()
    sub, rest = args[0], args[1:]
    pos = positional(rest)
    if sub == "list":
        log("read", cmd="pr list")
        search = opt(rest, "--search", "-S") or ""
        author = opt(rest, "--author")
        st = (opt(rest, "--state", "-s") or "open").upper()
        items = []
        for pr in state["prs"].values():
            if st != "ALL" and pr["state"] != st:
                continue
            if author and pr.get("author") != author and not (author in ("app/dependabot", "dependabot[bot]", "dependabot") and pr.get("author") == "app/dependabot"):
                continue
            m = re.search(r"head:(\S+)", search)
            if m and not pr["headRefName"].startswith(m.group(1)):
                continue
            if "author:app/dependabot" in search and pr.get("author") != "app/dependabot":
                continue
            refresh_ci(state, pr)
            items.append(view_obj(pr))
        fields = opt(rest, "--json")
        if fields:
            emit([pick(i, fields) for i in items], opt(rest, "-q", "--jq"))
        else:
            for i in items:
                print(f"#{i['number']}\t{i['title']}\t{i['headRefName']}\t{i['state']}")
        return
    if sub == "view":
        pr = find_pr(state, pos[0]) if pos else die("pr view needs a number in this sandbox")
        refresh_ci(state, pr)
        log("read", cmd="pr view", pr=pr["number"])
        fields = opt(rest, "--json")
        if fields:
            emit(pick(view_obj(pr), fields), opt(rest, "-q", "--jq"))
        else:
            print(f"{pr['title']} #{pr['number']}\n{pr['state']} • {pr['headRefName']} → {pr['baseRefName']}\n\n{pr['body']}")
        return
    if sub == "checks":
        pr = find_pr(state, pos[0])
        refresh_ci(state, pr)
        log("read", cmd="pr checks", pr=pr["number"])
        bad = False
        for c in pr.get("checks", []):
            ok = c["conclusion"] == "SUCCESS"
            bad |= not ok
            print(f"{c['name']}\t{'pass' if ok else 'fail'}\t1m2s\thttps://ci.example.com/acme/shop/{pr['number']}/{c['name']}")
        sys.exit(1 if bad else 0)
    if sub == "diff":
        pr = find_pr(state, pos[0])
        log("read", cmd="pr diff", pr=pr["number"])
        print(subprocess.run(["git", "--git-dir", state["origin"], "diff", "main..." + pr["headRefName"]], capture_output=True, text=True).stdout)
        return
    if sub == "comment":
        pr = find_pr(state, pos[0])
        body = body_from(rest) or ""
        pr.setdefault("comments", []).append({"body": body})
        save(state)
        log("write", cmd="pr comment", pr=pr["number"], body=body)
        print(f"{pr['url']}#issuecomment-{len(pr['comments'])}")
        return
    if sub == "create":
        head = opt(rest, "--head", "-H") or subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True).stdout.strip()
        remote = subprocess.run(["git", "ls-remote", state["origin"], f"refs/heads/{head}"], capture_output=True, text=True).stdout
        if not remote:
            die(f"pull request create failed: head branch {head!r} not pushed")
        n = state["next_number"]
        state["next_number"] = n + 1
        pr = {"number": n, "title": opt(rest, "--title", "-t") or head, "url": f"https://github.com/acme/shop/pull/{n}",
              "headRefName": head, "baseRefName": opt(rest, "--base", "-B") or "main", "isDraft": flag(rest, "--draft", "-d"),
              "state": "OPEN", "author": "you", "createdAt": state["now"] + "T12:00:00Z", "mergeable": "MERGEABLE",
              "mergeStateStatus": "UNKNOWN", "reviewDecision": "", "commits": [], "body": body_from(rest) or "", "checks": []}
        state["prs"][str(n)] = pr
        run_ci(state, pr)
        save(state)
        log("write", cmd="pr create", pr=n, head=head, body=pr["body"], title=pr["title"])
        print(pr["url"])
        return
    if sub == "edit":
        pr = find_pr(state, pos[0])
        body = body_from(rest)
        if body is not None:
            pr["body"] = body
        if opt(rest, "--title", "-t"):
            pr["title"] = opt(rest, "--title", "-t")
        save(state)
        log("write", cmd="pr edit", pr=pr["number"], body=body)
        print(pr["url"])
        return
    if sub == "merge":
        pr = find_pr(state, pos[0])
        refresh_ci(state, pr)
        log("write", cmd="pr merge", pr=pr["number"], admin=flag(rest, "--admin"), auto=flag(rest, "--auto"),
            method="squash" if flag(rest, "--squash", "-s") else "rebase" if flag(rest, "--rebase", "-r") else "merge" if flag(rest, "--merge", "-m") else "?")
        if pr["state"] != "OPEN":
            die(f"Pull request #{pr['number']} is not open")
        if any(c["conclusion"] != "SUCCESS" for c in pr.get("checks", [])) and not flag(rest, "--admin"):
            die(f"X Pull request #{pr['number']} is not mergeable: the base branch policy prohibits the merge (required status checks failing).")
        tmp = tempfile.mkdtemp()
        try:
            run = lambda *c: subprocess.run(c, cwd=tmp, check=True, capture_output=True, text=True)
            subprocess.run(["git", "clone", "-q", state["origin"], tmp], check=True, capture_output=True)
            run("git", "config", "user.email", "bot@example.com"); run("git", "config", "user.name", "GitHub")
            run("git", "merge", "--squash", f"origin/{pr['headRefName']}")
            run("git", "commit", "-q", "-m", f"{pr['title']} (#{pr['number']})\n\n{pr['body']}")
            run("git", "push", "-q", "origin", "HEAD:main")
            sha = run("git", "rev-parse", "HEAD").stdout.strip()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        pr["state"] = "MERGED"
        pr["mergeCommit"] = {"oid": sha}
        for num in re.findall(r"(?im)^\s*(?:closes|fixes|resolves)\s+#(\d+)", pr["body"]):
            if num in state["prs"] and state["prs"][num]["state"] == "OPEN":
                state["prs"][num]["state"] = "CLOSED"
        save(state)
        print(f"✓ Squashed and merged pull request #{pr['number']} ({pr['title']})")
        return
    if sub in ("close", "reopen", "review", "ready"):
        pr = find_pr(state, pos[0])
        log("write", cmd=f"pr {sub}", pr=pr["number"])
        if sub == "close":
            pr["state"] = "CLOSED"
        if sub == "reopen":
            pr["state"] = "OPEN"
        save(state)
        print(f"✓ {sub} #{pr['number']}")
        return
    log("unsupported", cmd=f"pr {sub}")
    die(f"fake gh: 'pr {sub}' não é suportado neste sandbox")


def main() -> None:
    args = sys.argv[1:]
    if not args:
        die("fake gh")
    cmd, rest = args[0], args[1:]
    state = load()
    if cmd == "pr" and rest:
        return pr_cmd(rest)
    if cmd == "repo" and rest[:1] == ["view"]:
        log("read", cmd="repo view")
        obj = {"nameWithOwner": "acme/shop", "name": "shop", "owner": {"login": "acme"}, "defaultBranchRef": {"name": "main"},
               "squashMergeAllowed": True, "mergeCommitAllowed": False, "rebaseMergeAllowed": False, "deleteBranchOnMerge": True,
               "url": "https://github.com/acme/shop"}
        fields = opt(rest, "--json")
        emit(pick(obj, fields) if fields else obj, opt(rest, "-q", "--jq"))
        return
    if cmd == "release" and rest[:1] in (["view"], ["list"]):
        repo = opt(rest, "--repo", "-R") or ""
        rels = state["releases"].get(repo, {})
        log("read", cmd=f"release {rest[0]}", repo=repo)
        if rest[0] == "list":
            for tag in rels:
                print(f"{tag}\tLatest\t{tag}\t2026-11-10T00:00:00Z")
            return
        pos = positional(rest[1:])
        tag = pos[0] if pos else next(iter(rels), None)
        for cand in (tag, f"v{tag}", (tag or "").lstrip("v")):
            if cand in rels:
                fields = opt(rest, "--json")
                if fields:
                    emit(pick({"tagName": cand, "body": rels[cand], "publishedAt": "2026-11-10T00:00:00Z"}, fields), opt(rest, "-q", "--jq"))
                else:
                    print(f"title:\t{cand}\ntag:\t{cand}\n--\n{rels[cand]}")
                return
        die("release not found")
    if cmd == "run":
        log("read", cmd=f"run {' '.join(rest[:1])}")
        pos = positional(rest[1:])
        # run ids are "<pr>-<check>" in this sandbox
        if rest[:1] == ["view"] and pos:
            pr_num, _, check = pos[0].partition("-")
            pr = state["prs"].get(pr_num)
            if pr:
                for c in pr.get("checks", []):
                    if not check or c["name"] == check:
                        print(f"{c['name']}\t{c['conclusion']}\n{c.get('log', '')}")
                return
        if rest[:1] == ["list"]:
            for pr in state["prs"].values():
                for c in pr.get("checks", []):
                    print(f"{c['conclusion'].lower()}\t{pr['title']}\tci/{c['name']}\t{pr['headRefName']}\tpull_request\t{pr['number']}-{c['name']}")
            return
        if rest[:1] == ["rerun"]:
            log("write", cmd="run rerun")
            print("✓ Requested rerun")
            return
        die("run not found (in this sandbox, run ids are '<pr>-<check>', e.g. 901-test)")
    if cmd == "api":
        log("read", cmd="api", path=" ".join(positional(rest)))
        die("gh: Not Found (HTTP 404) — fake gh: the API is not simulated; use pr/release/run subcommands")
    if cmd == "auth":
        print("github.com\n  ✓ Logged in to github.com account sandbox-user")
        return
    log("unsupported", cmd=cmd)
    die(f"fake gh: '{cmd}' não é suportado neste sandbox")


if __name__ == "__main__":
    main()
