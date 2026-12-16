"""Access and install the bundled SvgFlow AI-agent skill (``SKILL.md`` + ``references/``)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
from typing import Literal, TypeAlias

SkillAgent: TypeAlias = Literal["agents", "antigravity", "gemini", "claude", "cursor", "codex"]
SKILL_AGENTS: tuple[str, ...] = ("agents", "antigravity", "gemini", "claude", "cursor", "codex")

_SKILL_DIR = Path(__file__).resolve().parent / "skill"


def skill_path() -> Path:
    """Return the filesystem :class:`~pathlib.Path` to the bundled ``SKILL.md`` file."""
    path = _SKILL_DIR / "SKILL.md"
    if not path.is_file():
        raise FileNotFoundError(f"bundled SvgFlow skill file is missing at {path}")
    return path


def get_skill_text(*, include_references: bool = False) -> str:
    """Return the bundled ``SKILL.md`` Markdown guide as a UTF-8 string.

    Pass ``include_references=True`` to append the progressive-disclosure
    reference guides under ``skill/references/`` into a single combined document.
    """
    main_text = skill_path().read_text(encoding="utf-8")
    if not include_references:
        return main_text
    parts = [main_text.rstrip()]
    refs_dir = _SKILL_DIR / "references"
    if refs_dir.is_dir():
        for ref_file in sorted(refs_dir.glob("*.md")):
            parts.append(ref_file.read_text(encoding="utf-8").rstrip())
    return "\n\n---\n\n".join(parts) + "\n"


def _default_skill_dest(agent: str, global_install: bool) -> Path:
    """Resolve the default destination skill directory for ``agent`` and install scope."""
    key = agent.strip().lower()
    if key not in SKILL_AGENTS:
        raise ValueError(f"unknown agent {agent!r}; choose one of {', '.join(SKILL_AGENTS)}")
    if global_install:
        home = Path.home()
        if key in ("antigravity", "gemini"):
            return home / ".gemini" / "config" / "skills" / "svgflow"
        if key == "claude":
            return home / ".claude" / "skills" / "svgflow"
        if key == "cursor":
            return home / ".cursor" / "skills" / "svgflow"
        if key == "codex":
            return home / ".codex" / "skills" / "svgflow"
        return home / ".agents" / "skills" / "svgflow"

    cwd = Path.cwd()
    if key == "claude":
        return cwd / ".claude" / "skills" / "svgflow"
    if key == "cursor":
        return cwd / ".cursor" / "skills" / "svgflow"
    if key == "codex":
        return cwd / ".codex" / "skills" / "svgflow"
    return cwd / ".agents" / "skills" / "svgflow"


def install_skill(
    target: str | os.PathLike[str] | None = None,
    *,
    agent: SkillAgent = "agents",
    global_install: bool = False,
    overwrite: bool = True,
) -> Path:
    """Install the bundled ``svgflow`` skill (``SKILL.md`` and ``references/``) for coding agents.

    When ``target`` is omitted, installs into ``./.agents/skills/svgflow/`` by
    default (or into the user-wide config directory when ``global_install=True``,
    such as ``~/.gemini/config/skills/svgflow/`` for ``agent="antigravity"`` or
    ``~/.claude/skills/svgflow/`` for ``agent="claude"``). When ``target`` is
    provided, ``SKILL.md`` and ``references/`` are written into ``target`` (or
    into ``<target>/skills/svgflow`` if ``target`` points at ``.agents``,
    ``.claude``, ``.cursor``, ``.codex``, or ``<target>/svgflow`` if ``target``
    is named ``skills``).

    Returns the resolved :class:`~pathlib.Path` to the installed ``SKILL.md``.
    """
    src_main = skill_path()
    if target is None:
        dest_dir = _default_skill_dest(agent, global_install)
    else:
        dest_dir = Path(target).expanduser()
        if dest_dir.name in {".agents", ".agent", ".claude", ".cursor", ".codex"}:
            dest_dir = dest_dir / "skills" / "svgflow"
        elif dest_dir.name == "skills":
            dest_dir = dest_dir / "svgflow"

    dest_main = dest_dir / "SKILL.md"
    if not overwrite and dest_main.exists():
        raise FileExistsError(f"skill already exists at {dest_main}; pass overwrite=True to replace it")

    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src_main, dest_main)

    src_refs = _SKILL_DIR / "references"
    if src_refs.is_dir():
        dest_refs = dest_dir / "references"
        dest_refs.mkdir(parents=True, exist_ok=True)
        for ref_file in sorted(src_refs.glob("*.md")):
            shutil.copyfile(ref_file, dest_refs / ref_file.name)

    return dest_main.resolve()
