"""Command-line interface for printing or installing the bundled SvgFlow AI-agent skill."""

from __future__ import annotations

import argparse
import sys
from typing import Sequence

from . import __version__
from .agent_skill import SKILL_AGENTS, get_skill_text, install_skill, skill_path


def _write_utf8(text: str) -> None:
    """Write UTF-8 text to stdout cleanly even on legacy Windows console encodings."""
    line = text if text.endswith("\n") else text + "\n"
    buf = getattr(sys.stdout, "buffer", None)
    if buf is not None:
        buf.write(line.encode("utf-8"))
        buf.flush()
    else:
        sys.stdout.write(line)


def build_parser() -> argparse.ArgumentParser:
    """Construct the ``python -m svgflow`` argument parser."""
    parser = argparse.ArgumentParser(
        prog="python -m svgflow",
        description="SvgFlow utilities: print or install the bundled AI-agent SKILL.md guide.",
    )
    parser.add_argument("--version", action="version", version=f"svgflow {__version__}")
    parser.add_argument(
        "--skill",
        action="store_true",
        help="Print the bundled SvgFlow SKILL.md guide to stdout.",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Include skill/references/*.md when printing with --skill.",
    )
    parser.add_argument(
        "--skill-path",
        action="store_true",
        help="Print the filesystem path to the packaged SKILL.md file.",
    )
    parser.add_argument(
        "--install-skill",
        action="store_true",
        help="Install the SvgFlow skill (SKILL.md + references/) into a workspace or global agent directory.",
    )
    parser.add_argument(
        "--agent",
        choices=SKILL_AGENTS,
        default="agents",
        help="Target agent directory layout for --install-skill (default: 'agents' -> .agents/skills/svgflow).",
    )
    parser.add_argument(
        "--global",
        dest="global_install",
        action="store_true",
        help="Install into the user's home config directory (e.g. ~/.gemini/config/skills/svgflow for antigravity).",
    )
    parser.add_argument(
        "--target",
        default=None,
        help="Explicit destination directory for --install-skill.",
    )
    parser.add_argument(
        "--no-overwrite",
        action="store_true",
        help="Fail instead of overwriting an existing SKILL.md.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``svgflow`` CLI entry point and return an exit status code."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.install_skill:
        installed = install_skill(
            args.target,
            agent=args.agent,  # type: ignore[arg-type]
            global_install=args.global_install,
            overwrite=not args.no_overwrite,
        )
        _write_utf8(f"Installed SvgFlow skill to {installed}")
        return 0

    if args.skill_path:
        _write_utf8(str(skill_path()))
        return 0

    if args.skill:
        _write_utf8(get_skill_text(include_references=args.full))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
