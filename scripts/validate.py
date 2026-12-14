#!/usr/bin/env python3
"""Offline repository validator for the vstack multi-platform plugin."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO_ROOT / "skills"

EXPECTED_NAME = "vstack"

MANIFEST_PATHS = [
    ".claude-plugin/plugin.json",
    ".claude-plugin/marketplace.json",
    ".codex-plugin/plugin.json",
    ".agents/plugins/marketplace.json",
    ".cursor-plugin/plugin.json",
    ".cursor-plugin/marketplace.json",
    ".antigravity-plugin/plugin.json",
    ".devin-plugin/plugin.json",
]

PLUGIN_MANIFESTS = [
    ".claude-plugin/plugin.json",
    ".codex-plugin/plugin.json",
    ".cursor-plugin/plugin.json",
    ".antigravity-plugin/plugin.json",
    ".devin-plugin/plugin.json",
]

HARDCODED_PATH_RE = re.compile(
    r"(~/\.(?:claude|agents|codex|cursor|zcode)/skills|/Users/[a-zA-Z0-9._-]+)", re.I
)
MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def fail(errors: list[str], msg: str) -> None:
    errors.append(msg)


def parse_frontmatter(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end = idx
            break
    if end is None:
        return {}
    data: dict[str, str] = {}
    current_key: str | None = None
    for line in lines[1:end]:
        if re.match(r"^[a-zA-Z0-9_-]+:\s*", line):
            key, val = line.split(":", 1)
            current_key = key.strip()
            data[current_key] = val.strip()
        elif current_key and line.startswith((" ", "\t")):
            data[current_key] = (data[current_key] + " " + line.strip()).strip()
    return data


def validate() -> list[str]:
    errors: list[str] = []

    # 1. No root AGENTS.md (Devin injects root AGENTS.md as always-on rule in user sessions)
    if (REPO_ROOT / "AGENTS.md").exists():
        fail(
            errors,
            "Root AGENTS.md exists; omit it so Devin does not inject repo rules into user sessions.",
        )

    # 2. README.md must exist with >= 40 words (Claude plugin directory requirement)
    readme = REPO_ROOT / "README.md"
    if not readme.is_file():
        fail(errors, "README.md is missing.")
    elif len(readme.read_text(encoding="utf-8").split()) < 40:
        fail(errors, "README.md must contain at least 40 words.")

    # 3. Validate JSON manifests & version consistency
    loaded: dict[str, dict] = {}
    for rel in MANIFEST_PATHS:
        path = REPO_ROOT / rel
        if not path.is_file():
            fail(errors, f"Missing manifest: {rel}")
            continue
        try:
            loaded[rel] = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            fail(errors, f"Invalid JSON in {rel}: {exc}")

    versions: dict[str, str] = {}
    descriptions: dict[str, str] = {}
    for rel in PLUGIN_MANIFESTS:
        data = loaded.get(rel)
        if not data:
            continue
        if data.get("name") != EXPECTED_NAME:
            fail(errors, f"{rel}: expected name={EXPECTED_NAME!r}, got {data.get('name')!r}")
        if "version" in data:
            versions[rel] = str(data["version"])
        if "description" in data:
            descriptions[rel] = str(data["description"])

    # Check plugin.yaml version & name
    plugin_yaml = REPO_ROOT / "plugin.yaml"
    if not plugin_yaml.is_file():
        fail(errors, "Missing Hermes manifest: plugin.yaml")
    else:
        yaml_text = plugin_yaml.read_text(encoding="utf-8")
        m_name = re.search(r"^name:\s*(\S+)", yaml_text, re.M)
        m_ver = re.search(r'^version:\s*["\']?([^"\'\n]+)["\']?', yaml_text, re.M)
        if not m_name or m_name.group(1) != EXPECTED_NAME:
            fail(errors, "plugin.yaml: name does not match vstack")
        if m_ver:
            versions["plugin.yaml"] = m_ver.group(1).strip()
        else:
            fail(errors, "plugin.yaml: missing version")

    if len(set(versions.values())) != 1:
        fail(errors, f"Version drift across manifests: {versions}")
    if len(set(descriptions.values())) != 1:
        fail(errors, f"Description drift across plugin manifests: {list(descriptions.keys())}")

    # 4. Discover skills and validate SKILL.md, links, and path hygiene
    if not SKILLS_DIR.is_dir():
        fail(errors, "Missing skills/ directory.")
        return errors

    skill_dirs = sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir())
    if not skill_dirs:
        fail(errors, "No skills found in skills/.")

    discovered_skill_paths: list[str] = []
    for sdir in skill_dirs:
        skill_md = sdir / "SKILL.md"
        if not skill_md.is_file():
            fail(errors, f"skills/{sdir.name}: missing SKILL.md")
            continue
        discovered_skill_paths.append(f"./skills/{sdir.name}")
        fm = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
        if fm.get("name") != sdir.name:
            fail(
                errors,
                f"skills/{sdir.name}/SKILL.md: frontmatter name {fm.get('name')!r} != folder {sdir.name!r}",
            )
        if not fm.get("description"):
            fail(errors, f"skills/{sdir.name}/SKILL.md: missing description")

        # Check links and hardcoded paths across all text files in skill
        for item in sorted(sdir.rglob("*")):
            if not item.is_file():
                continue
            rel_item = item.relative_to(REPO_ROOT).as_posix()
            if "__pycache__" in item.parts or item.suffix == ".pyc":
                continue
            if item.name == ".DS_Store" or item.suffix in {".zip", ".skill"}:
                fail(errors, f"Unwanted artifact in skill tree: {rel_item}")
                continue
            if item.suffix in {".md", ".py", ".rb", ".sh", ".json"}:
                content = item.read_text(encoding="utf-8", errors="ignore")
                for match in HARDCODED_PATH_RE.finditer(content):
                    fail(errors, f"Hardcoded personal path in {rel_item}: {match.group(0)}")
                if item.suffix == ".md":
                    for match in MD_LINK_RE.finditer(content):
                        link = match.group(1).split("#", 1)[0].strip()
                        if not link or link.startswith(("http://", "https://", "mailto:")):
                            continue
                        target = (item.parent / link).resolve()
                        if not target.exists():
                            fail(errors, f"Broken relative link in {rel_item} -> {link}")

        # Check scripts executable
        scripts_dir = sdir / "scripts"
        if scripts_dir.is_dir():
            for script in sorted(scripts_dir.iterdir()):
                if script.is_file() and script.suffix in {".py", ".rb", ".sh"}:
                    if not os.access(script, os.X_OK):
                        fail(errors, f"Script is not executable (0755): {script.relative_to(REPO_ROOT)}")

    # 5. Verify Devin manifest skills array matches discovered skills
    devin_data = loaded.get(".devin-plugin/plugin.json") or {}
    if sorted(devin_data.get("skills", [])) != sorted(discovered_skill_paths):
        fail(
            errors,
            f".devin-plugin/plugin.json skills list {devin_data.get('skills')} "
            f"does not match discovered {discovered_skill_paths}",
        )

    # 6. Verify Hermes __init__.py registers every discovered skill
    init_py = REPO_ROOT / "__init__.py"
    if not init_py.is_file():
        fail(errors, "Missing Hermes entry point: __init__.py")
    else:
        spec = importlib.util.spec_from_file_location("vstack_hermes_plugin", init_py)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        registered: list[tuple[str, str]] = []

        class _FakeCtx:
            def register_skill(self, *, name: str, path: str) -> None:
                registered.append((name, path))

        mod.register(_FakeCtx())
        reg_names = sorted(name for name, _ in registered)
        expected_names = sorted(p.name for p in skill_dirs)
        if reg_names != expected_names:
            fail(errors, f"Hermes register(ctx) registered {reg_names}, expected {expected_names}")

    # 7. Verify logo asset exists
    if not (REPO_ROOT / "assets" / "logo.svg").is_file():
        fail(errors, "Missing assets/logo.svg")

    return errors


def main() -> int:
    errors = validate()
    if errors:
        print(f"Validation FAILED ({len(errors)} issue(s)):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    skills = sorted(p.name for p in SKILLS_DIR.iterdir() if p.is_dir())
    print(f"Validation PASSED: {len(skills)} skills ({', '.join(skills)}), {len(MANIFEST_PATHS) + 1} manifests.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
