#!/usr/bin/env python3
"""Install or package vstack skills for Manus and other supported agent clients.

Usage:
  # Package clean ZIP archives for Manus (Settings -> Skills -> + Add -> Upload)
  python3 scripts/install.py --target manus --zip

  # Copy skills into local Manus user-skills (~/.manus/user-skills/)
  python3 scripts/install.py --target manus

  # Symlink skills into any supported local client directory
  python3 scripts/install.py --target cursor|devin|claude|codex|antigravity|hermes|agents [--copy]
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO_ROOT / "skills"
DIST_DIR = REPO_ROOT / "dist"

IGNORE_NAMES = {".DS_Store", "__pycache__", ".pytest_cache", ".git"}

SKILL_TARGETS: dict[str, Path] = {
    "agents": Path.home() / ".agents" / "skills",
    "claude": Path.home() / ".claude" / "skills",
    "codex": Path.home() / ".codex" / "skills",
    "cursor": Path.home() / ".cursor" / "skills",
    "devin": Path.home() / ".devin" / "skills",
    "hermes": Path.home() / ".hermes" / "skills",
    "manus": Path.home() / ".manus" / "user-skills",
    "antigravity": Path.home() / ".gemini" / "skills",
}

PLUGIN_LINK_TARGETS: dict[str, Path] = {
    "cursor-plugin": Path.home() / ".cursor" / "plugins" / "local" / "vstack",
    "antigravity-plugin": Path.home() / ".gemini" / "config" / "plugins" / "vstack",
    "hermes-plugin": Path.home() / ".hermes" / "plugins" / "vstack",
}


def discover_skills() -> list[Path]:
    return sorted(
        p for p in SKILLS_DIR.iterdir() if p.is_dir() and (p / "SKILL.md").is_file()
    )


def _should_skip(path: Path) -> bool:
    return any(part in IGNORE_NAMES or part.endswith(".pyc") for part in path.parts)


def build_manus_zips(output_dir: Path) -> list[Path]:
    """Create individual skill zips and one combined bundle zip for Manus upload."""
    output_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []
    skills = discover_skills()

    bundle_path = output_dir / "vstack-manus-skills.zip"
    with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for skill in skills:
            single_path = output_dir / f"{skill.name}.zip"
            with zipfile.ZipFile(
                single_path, "w", compression=zipfile.ZIP_DEFLATED
            ) as single:
                for item in sorted(skill.rglob("*")):
                    if not item.is_file() or _should_skip(item.relative_to(skill)):
                        continue
                    arcname = (Path(skill.name) / item.relative_to(skill)).as_posix()
                    single.write(item, arcname)
                    bundle.write(item, arcname)
            created.append(single_path)
    created.append(bundle_path)
    return created


def install_skills(target_dir: Path, *, copy: bool = False) -> list[Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    installed: list[Path] = []
    for skill in discover_skills():
        dest = target_dir / skill.name
        if dest.is_symlink() or dest.exists():
            if dest.is_symlink() or dest.is_file():
                dest.unlink()
            else:
                shutil.rmtree(dest)
        if copy:
            shutil.copytree(
                skill,
                dest,
                ignore=shutil.ignore_patterns(".DS_Store", "__pycache__", "*.pyc"),
            )
        else:
            os.symlink(skill, dest)
        installed.append(dest)
    return installed


def install_plugin_link(dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_symlink() or dest.exists():
        if dest.is_symlink() or dest.is_file():
            dest.unlink()
        else:
            shutil.rmtree(dest)
    os.symlink(REPO_ROOT, dest)
    return dest


def main() -> int:
    all_targets = sorted(list(SKILL_TARGETS.keys()) + list(PLUGIN_LINK_TARGETS.keys()))
    parser = argparse.ArgumentParser(
        description="Install or package vstack skills across supported AI coding clients."
    )
    parser.add_argument(
        "--target",
        required=True,
        choices=all_targets,
        help="Target client or plugin directory.",
    )
    parser.add_argument(
        "--zip",
        action="store_true",
        help="Build clean ZIP archives in dist/ (for Manus web upload).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DIST_DIR,
        help="Output directory for --zip archives (default: dist/).",
    )
    parser.add_argument(
        "--copy",
        action="store_true",
        help="Copy skill folders instead of symlinking.",
    )
    args = parser.parse_args()

    if args.zip:
        archives = build_manus_zips(args.output_dir)
        for archive in archives:
            print(f"Created {archive}")
        return 0

    if args.target in PLUGIN_LINK_TARGETS:
        linked = install_plugin_link(PLUGIN_LINK_TARGETS[args.target])
        print(f"Linked plugin at {linked} -> {REPO_ROOT}")
        return 0

    # Manus user-skills defaults to copy for portability; others symlink unless --copy.
    use_copy = args.copy or args.target == "manus"
    installed = install_skills(SKILL_TARGETS[args.target], copy=use_copy)
    mode = "Copied" if use_copy else "Linked"
    for item in installed:
        print(f"{mode} {item}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
