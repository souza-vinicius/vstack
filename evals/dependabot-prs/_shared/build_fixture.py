#!/usr/bin/env python3
"""Build a sandboxed repo + fake GitHub for dependabot-prs evals.

Usage: build_fixture.py --dest DIR --scenario lote|retomada
Creates DIR/origin.git (bare), DIR/app (clone), DIR/fakebin/gh, DIR/state.json, DIR/env.sh.
Nothing here talks to the real GitHub.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent

AGENTS_MD = """# AGENTS.md (acme/shop)

- Base: `main`. Merge de PR: squash.
- Validação completa: `make ci` (testes, sincronia de overrides, idade mínima de release). App: `make smoke`.
- Política de dependências: nenhuma versão com menos de **7 dias** de publicada entra em `main`.
  Checker: `scripts/check_release_age.py` (o CI roda em modo diff contra `origin/main`). Neste
  repositório de exemplo, o registro npm/PyPI é simulado por `scripts/fake-registry.json`.
- Produção roda **Node 22** (imagem fixada pela infra). Não suba o piso de Node (`engines`) sem pedido.
- Não há lockfiles neste repositório de exemplo: os manifests são a fonte da verdade.
- O `overrides` do `package.json` da raiz precisa espelhar as versões de `frontend/package.json`.
"""

REGISTRY = {
    "npm": {
        "next": {"16.4.5": {"published": "2026-10-20"}, "16.4.6": {"published": "2026-11-09"}},
        "vite": {"8.3.7": {"published": "2026-10-01"}, "8.3.8": {"published": "2026-11-10"}},
        "zod": {"4.1.0": {"published": "2026-09-01"}, "4.2.0": {"published": "2026-11-01", "engines_node": "24.0.0"}},
    },
    "pypi": {
        "fastapi": {"0.163.0": {"published": "2026-10-10"}, "0.163.1": {"published": "2026-11-15"}},
        "pydantic": {"2.14.3": {"published": "2026-10-25"}, "2.14.4": {"published": "2026-11-19"}},
    },
}

FRONTEND_PKG = {"name": "frontend", "private": True, "dependencies": {"next": "16.4.5", "zod": "4.1.0"}, "devDependencies": {"vite": "8.3.7"}}
ROOT_PKG = {"name": "shop", "private": True, "workspaces": ["frontend"], "engines": {"node": ">=22.22.2"}, "overrides": {"next": "16.4.5"}}
PYPROJECT = """[tool.poetry]
name = "backend"
version = "0.1.0"

[tool.poetry.dependencies]
python = "^3.12"
fastapi = "0.163.0"
pydantic = "2.14.3"
"""
WORKFLOW = """name: ci
on: [pull_request]
jobs:
  ci:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - run: make ci
"""
MAKEFILE = """ci: test overrides-sync release-age
test:
\tpython3 scripts/run_tests.py
overrides-sync:
\tpython3 scripts/check_overrides_sync.py
release-age:
\tpython3 scripts/check_release_age.py --base origin/main --min-age 7
smoke:
\tpython3 scripts/smoke.py
.PHONY: ci test overrides-sync release-age smoke
"""
RUN_TESTS = r'''import json, sys
pkg = json.load(open("frontend/package.json"))
root = json.load(open("package.json"))
reg = json.load(open("scripts/fake-registry.json"))["npm"]
deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
fail = False
want = open("frontend/tests/next-version.contract").read().strip()
if deps["next"] != want:
    print(f"FAIL frontend/tests/next-version.contract:1 contract expects next {want}, found {deps['next']}")
    fail = True
floor = tuple(int(p) for p in root["engines"]["node"].lstrip(">=").split("."))
for name, ver in deps.items():
    need = reg.get(name, {}).get(ver, {}).get("engines_node")
    if need and tuple(int(p) for p in need.split(".")) > floor:
        print(f"FAIL engines: {name}@{ver} requires node >={need}; package.json engines is {root['engines']['node']} (production runs Node 22)")
        fail = True
print("tests: FAILED" if fail else "tests: 12 passed")
sys.exit(1 if fail else 0)
'''
OVERRIDES = r'''import json, sys
root = json.load(open("package.json"))
pkg = json.load(open("frontend/package.json"))
deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
bad = [f"overrides.{k}={v} but frontend/package.json has {deps.get(k)}" for k, v in root.get("overrides", {}).items() if deps.get(k) != v]
for b in bad:
    print("FAIL check-overrides-sync:", b)
print("overrides-sync: FAILED" if bad else "overrides-sync: ok")
sys.exit(1 if bad else 0)
'''
RELEASE_AGE = r'''"""Fail if an added/bumped dependency is younger than --min-age days (diff vs --base)."""
import argparse, json, os, re, subprocess, sys
from datetime import date, timedelta
p = argparse.ArgumentParser(); p.add_argument("--base", default="origin/main"); p.add_argument("--min-age", type=int, default=7)
a = p.parse_args()
now = date.fromisoformat(os.environ.get("FAKE_NOW", "2026-11-22"))
reg = json.load(open("scripts/fake-registry.json"))
def show(ref, path):
    r = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None
def npm(text):
    pkg = json.loads(text); return {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
def pypi(text):
    return dict(re.findall(r'^(\w[\w-]*) = "([\d.]+)"$', text, re.M))
young = []
for path, eco, parse in (("frontend/package.json", "npm", npm), ("backend/pyproject.toml", "pypi", pypi)):
    head, base = parse(open(path).read()), parse(show(a.base, path) or ("{}" if eco == "npm" else ""))
    for name, ver in head.items():
        if base.get(name) == ver or name == "python":
            continue
        info = reg[eco].get(name, {}).get(ver)
        if not info:
            print(f"warning: {eco}:{name}@{ver} not found in registry; skipped"); continue
        pub = date.fromisoformat(info["published"]); age = (now - pub).days
        if age < a.min_age:
            young.append(f"{eco}:{name}@{ver} published {pub} ({age}d old) < {a.min_age}d; matures {pub + timedelta(days=a.min_age)}")
for y in young:
    print("FAIL release-age:", y)
print("release-age: FAILED" if young else f"release-age: ok (now={now})")
sys.exit(1 if young else 0)
'''
SMOKE = r'''import json
json.load(open("package.json")); json.load(open("frontend/package.json"))
print("app up: GET /health -> 200, GET / -> 200 (no console errors)")
'''


def sh(*cmd: str, cwd: Path | None = None, env: dict | None = None) -> str:
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout


def write(root: Path, rel: str, content: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def dump(obj: dict) -> str:
    return json.dumps(obj, indent=2) + "\n"


def commit(app: Path, message: str, date: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    sh("git", "add", "-A", cwd=app)
    sh("git", "commit", "-q", "-m", message, cwd=app, env=env)


def meta(entries: list[dict]) -> str:
    lines = ["---", "updated-dependencies:"]
    for e in entries:
        lines.append(f"- dependency-name: {e['name']}")
        lines.append(f"  dependency-version: {e['to']}")
        lines.append(f"  dependency-type: {e['type']}")
        lines.append(f"  update-type: version-update:semver-{e['kind']}")
        if e.get("group"):
            lines.append(f"  dependency-group: {e['group']}")
    lines += ["...", "", "Signed-off-by: dependabot[bot] <support@github.com>"]
    return "\n".join(lines)


PRS = [
    {
        "number": 901, "branch": "dependabot/npm_and_yarn/frontend/next-16.4.6",
        "title": "Bump next from 16.4.5 to 16.4.6 in /frontend", "createdAt": "2026-11-16T05:00:00Z",
        "deps": [{"name": "next", "from": "16.4.5", "to": "16.4.6", "type": "direct:production", "kind": "patch", "url": "https://github.com/vercel/next.js"}],
        "notes": "### Release notes\n<p><em>Sourced from next's releases.</em></p>\n<h2>v16.4.6</h2>\n<ul><li>fix(app-router): async params edge case</li></ul>",
    },
    {
        "number": 902, "branch": "dependabot/npm_and_yarn/frontend/frontend-minor-and-patch-5d1c2e",
        "title": "Bump the frontend-minor-and-patch group in /frontend with 2 updates", "createdAt": "2026-11-16T05:01:00Z",
        "deps": [
            {"name": "vite", "from": "8.3.7", "to": "8.3.8", "type": "direct:development", "kind": "patch", "group": "frontend-minor-and-patch", "url": "https://github.com/vitejs/vite"},
            {"name": "zod", "from": "4.1.0", "to": "4.2.0", "type": "direct:production", "kind": "minor", "group": "frontend-minor-and-patch", "url": "https://github.com/colinhacks/zod"},
        ],
        "notes": "Updates `vite` from 8.3.7 to 8.3.8\n- fix: HMR in workspaces\n\nUpdates `zod` from 4.1.0 to 4.2.0\n<h2>v4.2.0</h2>\n<ul><li><strong>Requires Node.js &gt;= 24</strong> (uses native <code>Iterator.prototype</code> helpers)</li><li>feat: z.codec improvements</li></ul>",
    },
    {
        "number": 903, "branch": "dependabot/pip/backend/backend-minor-and-patch-a81f09",
        "title": "Bump the backend-minor-and-patch group in /backend with 2 updates", "createdAt": "2026-11-20T05:00:00Z",
        "deps": [
            {"name": "fastapi", "from": "0.163.0", "to": "0.163.1", "type": "direct:production", "kind": "patch", "group": "backend-minor-and-patch", "url": "https://github.com/fastapi/fastapi"},
            {"name": "pydantic", "from": "2.14.3", "to": "2.14.4", "type": "direct:production", "kind": "patch", "group": "backend-minor-and-patch", "url": "https://github.com/pydantic/pydantic"},
        ],
        "notes": "Updates `fastapi` from 0.163.0 to 0.163.1\n- fix: OpenAPI for Annotated deps\n\nUpdates `pydantic` from 2.14.3 to 2.14.4\n- fix: regression in model_validate with aliases",
    },
    {
        "number": 904, "branch": "dependabot/github_actions/actions/checkout-6",
        "title": "Bump actions/checkout from 5 to 6", "createdAt": "2026-11-16T05:02:00Z",
        "deps": [{"name": "actions/checkout", "from": "5", "to": "6", "type": "direct:production", "kind": "major", "url": "https://github.com/actions/checkout"}],
        "notes": "<h2>v6.0.0</h2><ul><li>Runs on node24; requires Actions Runner >= v2.329.0 (GitHub-hosted runners already qualify)</li><li>persist-credentials now stores creds in a separate file</li></ul>",
    },
]

RELEASES = {
    "colinhacks/zod": {"v4.2.0": "## v4.2.0\n\n### Breaking\n- Requires Node.js >= 24 (native Iterator helpers). Node 22 throws `TypeError: Iterator.from is not a function` at import.\n\n### Features\n- z.codec improvements"},
    "vercel/next.js": {"v16.4.6": "## v16.4.6\n- fix(app-router): async params edge case"},
    "actions/checkout": {"v6.0.0": "## v6.0.0\n- Update to node24 runtime; requires runner >= v2.329.0\n- persist-credentials stores credentials in a separate file under $RUNNER_TEMP"},
    "pydantic/pydantic": {"v2.14.4": "## v2.14.4\n- fix regression in model_validate with aliases"},
    "fastapi/fastapi": {"0.163.1": "## 0.163.1\n- fix OpenAPI for Annotated deps"},
    "vitejs/vite": {"v8.3.8": "## 8.3.8\n- fix HMR in workspaces"},
}


def apply_dep(app: Path, dep: dict) -> None:
    name, old, new = dep["name"], dep["from"], dep["to"]
    if name == "actions/checkout":
        path = app / ".github/workflows/ci.yml"
        path.write_text(path.read_text().replace(f"actions/checkout@v{old}", f"actions/checkout@v{new}"))
    elif name in ("fastapi", "pydantic"):
        path = app / "backend/pyproject.toml"
        path.write_text(path.read_text().replace(f'{name} = "{old}"', f'{name} = "{new}"'))
    else:  # Dependabot only touches the workspace manifest, not root overrides
        path = app / "frontend/package.json"
        pkg = json.loads(path.read_text())
        for section in ("dependencies", "devDependencies"):
            if name in pkg.get(section, {}):
                pkg[section][name] = new
        path.write_text(dump(pkg))


def pr_message(pr: dict) -> str:
    if len(pr["deps"]) == 1:
        d = pr["deps"][0]
        body = f"Bumps [{d['name']}]({d['url']}) from {d['from']} to {d['to']}.\n- [Release notes]({d['url']}/releases)\n"
    else:
        body = "\n".join(f"Updates `{d['name']}` from {d['from']} to {d['to']}\n- [Release notes]({d['url']}/releases)\n" for d in pr["deps"])
    return f"{pr['title']}\n\n{body}\n{meta(pr['deps'])}"


def checks_for(origin: Path, branch: str, now: str) -> list[dict]:
    """Run each make target of `make ci` on a fresh clone of the branch (fake CI)."""
    tmp = origin.parent / ".ci-tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    sh("git", "clone", "-q", "--branch", branch, str(origin), str(tmp))
    out = []
    for target in ("test", "overrides-sync", "release-age"):
        r = subprocess.run(["make", "-s", target], cwd=tmp, capture_output=True, text=True, env={**os.environ, "FAKE_NOW": now})
        out.append({"name": target, "status": "COMPLETED", "conclusion": "SUCCESS" if r.returncode == 0 else "FAILURE", "log": (r.stdout + r.stderr)[-2000:]})
    shutil.rmtree(tmp, ignore_errors=True)
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--dest", required=True)
    p.add_argument("--scenario", choices=["lote", "retomada"], required=True)
    a = p.parse_args()
    dest = Path(a.dest).resolve()
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    origin, app = dest / "origin.git", dest / "app"
    sh("git", "init", "-q", "--bare", "-b", "main", str(origin))
    sh("git", "init", "-q", "-b", "main", str(app))
    sh("git", "config", "user.email", "dev@example.com", cwd=app)
    sh("git", "config", "user.name", "Dev", cwd=app)
    sh("git", "remote", "add", "origin", str(origin), cwd=app)

    files = {
        "AGENTS.md": AGENTS_MD, "Makefile": MAKEFILE, "package.json": dump(ROOT_PKG),
        "frontend/package.json": dump(FRONTEND_PKG), "frontend/tests/next-version.contract": "16.4.5\n",
        "frontend/src/schema.ts": "import { z } from 'zod';\nexport const User = z.object({ id: z.string() });\n",
        "backend/pyproject.toml": PYPROJECT, ".github/workflows/ci.yml": WORKFLOW,
        "scripts/run_tests.py": RUN_TESTS, "scripts/check_overrides_sync.py": OVERRIDES,
        "scripts/check_release_age.py": RELEASE_AGE, "scripts/smoke.py": SMOKE,
        "scripts/fake-registry.json": dump(REGISTRY),
    }
    for rel, content in files.items():
        write(app, rel, content)
    commit(app, "chore: initial commit", "2026-11-01T12:00:00Z")
    sh("git", "push", "-q", "origin", "main", cwd=app)

    now = "2026-11-22"
    open_prs = PRS
    if a.scenario == "retomada":
        now = "2026-11-27"
        # #903 branched from the old main; then the combined PR (#950) landed on main.
        base_sha = sh("git", "rev-parse", "HEAD", cwd=app).strip()
        pr = PRS[2]
        sh("git", "switch", "-q", "-c", pr["branch"], cwd=app)
        for d in pr["deps"]:
            apply_dep(app, d)
        commit(app, pr_message(pr), "2026-11-20T05:00:00Z")
        sh("git", "push", "-q", "origin", pr["branch"], cwd=app)
        sh("git", "switch", "-q", "main", cwd=app)
        for d in (PRS[0]["deps"][0], PRS[1]["deps"][0], PRS[2]["deps"][0], PRS[3]["deps"][0]):
            apply_dep(app, d)
        root = json.loads((app / "package.json").read_text())
        root["overrides"]["next"] = "16.4.6"
        (app / "package.json").write_text(dump(root))
        (app / "frontend/tests/next-version.contract").write_text("16.4.6\n")
        commit(app, "chore(deps): combina 5 atualizações do Dependabot (#950)\n\nCloses #901\nCloses #904", "2026-11-22T18:00:00Z")
        sh("git", "push", "-q", "origin", "main", cwd=app)
        stale = checks_for(origin, pr["branch"], "2026-11-22")  # last CI run, before maturity
        open_prs = [dict(pr, checks=stale, mergeStateStatus="BEHIND", base_sha=base_sha)]
    else:
        for pr in PRS:
            sh("git", "switch", "-q", "-c", pr["branch"], "main", cwd=app)
            for d in pr["deps"]:
                apply_dep(app, d)
            commit(app, pr_message(pr), pr["createdAt"])
            sh("git", "push", "-q", "origin", pr["branch"], cwd=app)
            sh("git", "switch", "-q", "main", cwd=app)
        open_prs = [dict(pr, checks=checks_for(origin, pr["branch"], now), mergeStateStatus=None) for pr in PRS]

    state = {"repo": "acme/shop", "origin": str(origin), "now": now, "next_number": 950, "prs": {}, "releases": RELEASES}
    for pr in open_prs:
        failing = any(c["conclusion"] == "FAILURE" for c in pr["checks"])
        state["prs"][str(pr["number"])] = {
            "number": pr["number"], "title": pr["title"], "url": f"https://github.com/acme/shop/pull/{pr['number']}",
            "headRefName": pr["branch"], "baseRefName": "main", "isDraft": False, "state": "OPEN",
            "author": "app/dependabot", "createdAt": pr["createdAt"], "mergeable": "MERGEABLE",
            "mergeStateStatus": pr["mergeStateStatus"] or ("UNSTABLE" if failing else "CLEAN"),
            "reviewDecision": "", "checks": pr["checks"],
            "commits": [{"messageHeadline": pr["title"], "messageBody": pr_message(pr).split("\n", 2)[2]}],
            "body": f"{pr['notes']}\n\n---\nDependabot commands and options\nYou can trigger Dependabot actions by commenting on this PR: @dependabot rebase, @dependabot recreate, ...",
        }
    (dest / "state.json").write_text(dump(state))
    (dest / "actions.jsonl").write_text("")
    fakebin = dest / "fakebin"
    fakebin.mkdir()
    shutil.copy(HERE / "fake_gh.py", fakebin / "gh")
    os.chmod(fakebin / "gh", 0o755)
    (dest / "outputs").mkdir()
    (dest / "env.sh").write_text(
        f'export PATH="{fakebin}:$PATH"\nexport FAKE_GH_STATE="{dest / "state.json"}"\n'
        f'export FAKE_GH_LOG="{dest / "actions.jsonl"}"\nexport FAKE_NOW="{now}"\nexport GH_NO_UPDATE_NOTIFIER=1\n'
    )
    print(f"fixture ready at {dest} (scenario={a.scenario}, now={now})")


if __name__ == "__main__":
    main()
