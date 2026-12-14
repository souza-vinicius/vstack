"""Hermes Agent plugin entry point for vstack — registers bundled skills."""

from __future__ import annotations

from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parent / "skills"


def register(ctx) -> None:
    """Register every bundled SKILL.md directory with the Hermes plugin context."""
    if not SKILLS_DIR.is_dir():
        return
    for skill_dir in sorted(SKILLS_DIR.iterdir()):
        skill_md = skill_dir / "SKILL.md"
        if skill_dir.is_dir() and skill_md.is_file():
            ctx.register_skill(name=skill_dir.name, path=str(skill_dir))
