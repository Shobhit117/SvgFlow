"""Tests for the bundled SvgFlow AI-agent skill, CLI installer, and setuptools package data."""

from __future__ import annotations

import ast
import datetime as dt
import io
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap
import tomllib
import unittest
from unittest.mock import patch
import warnings

import svgflow
from svgflow import get_skill_text, install_skill, skill_path
from svgflow.__main__ import main as cli_main
from svgflow.agent_skill import _default_skill_dest


class AgentSkillTests(unittest.TestCase):
    """Validate bundled SKILL.md structure, references, installer, CLI, and wheel inclusion."""

    def test_bundled_skill_structure_links_and_python_snippets(self) -> None:
        """SKILL.md has valid frontmatter, existing reference links, and syntax-valid Python blocks."""
        main_md = skill_path()
        self.assertTrue(main_md.is_file())
        text = main_md.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: svgflow\ndescription:"))

        # Every relative link in SKILL.md must resolve to an existing bundled reference file.
        prose = re.sub(r"```.*?```", "", text, flags=re.S)
        links = re.findall(r"\[[^\]]+\]\(([^)]+)\)", prose)
        self.assertGreaterEqual(len(links), 2)
        for rel in links:
            if "://" in rel:
                continue
            target = (main_md.parent / rel).resolve()
            self.assertTrue(target.is_file(), f"broken link in SKILL.md: {rel} -> {target}")

        # Every fenced ```python block across SKILL.md and references/*.md must parse cleanly.
        all_files = [main_md, *sorted((main_md.parent / "references").glob("*.md"))]
        self.assertEqual(len(all_files), 3)
        snippet_count = 0
        for md_file in all_files:
            md_text = md_file.read_text(encoding="utf-8")
            for idx, code in enumerate(re.findall(r"```python\n(.*?)```", md_text, flags=re.S), 1):
                ast.parse(textwrap.dedent(code), filename=f"{md_file.name}:block{idx}")
                snippet_count += 1
        self.assertGreaterEqual(snippet_count, 8)

        # Execute both canonical templates (HtmlReport + Presentation) from SKILL.md with zero warnings.
        blocks = re.findall(r"```python\n(.*?)```", text, flags=re.S)
        report_block = next(b for b in blocks if "q4_inventory_review.html" in b)
        deck_block = next(b for b in blocks if "policy_review_deck.html" in b)
        with tempfile.TemporaryDirectory() as tmp:
            out_html = Path(tmp) / "q4_inventory_review.html"
            out_deck = Path(tmp) / "policy_review_deck.html"
            run_report = textwrap.dedent(report_block).replace(
                '"q4_inventory_review.html"', repr(str(out_html))
            )
            run_deck = textwrap.dedent(deck_block).replace(
                '"policy_review_deck.html"', repr(str(out_deck))
            )
            ns = {
                "weekly_df": {
                    "region": ["North", "North", "Coastal", "Coastal"],
                    "horizon": [1, 2, 1, 2],
                    "week": ["W1", "W1", "W1", "W1"],
                    "instock_p10": [91.0, 89.0, 88.5, 87.0],
                    "instock_p90": [98.5, 97.5, 96.8, 95.5],
                    "orders": [120, 115, 90, 85],
                },
                "sku_df": {
                    "region": ["North", "North"],
                    "sku": ["SKU-1", "SKU-1"],
                    "date": [dt.date(2026, 10, 1), dt.date(2026, 10, 8)],
                    "actual": [42.0, 51.0],
                    "forecast": [40.0, 49.0],
                },
            }
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                exec(compile(run_report, "SKILL.md:canonical_report", "exec"), ns)
                exec(compile(run_deck, "SKILL.md:canonical_deck", "exec"), {})
            self.assertEqual(caught, [], [str(w.message) for w in caught])
            self.assertTrue(out_html.is_file())
            self.assertGreater(out_html.stat().st_size, 1000)
            self.assertTrue(out_deck.is_file())
            self.assertGreater(out_deck.stat().st_size, 1000)

    def test_get_skill_text_and_install_skill(self) -> None:
        """get_skill_text and install_skill support progressive and combined modes and overwrite protection."""
        short_text = get_skill_text(include_references=False)
        full_text = get_skill_text(include_references=True)
        self.assertIn("# SvgFlow Agent Guide", short_text)
        self.assertNotIn("## 2. Multi-Panel Grids (`Figure`)", short_text)
        self.assertIn("## 2. Multi-Panel Grids (`Figure`)", full_text)
        self.assertIn("## 2. Single-File HTML Slide Decks (`Presentation` & `Slide`)", full_text)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            # Passing a .agents root automatically nests skills/svgflow/SKILL.md.
            installed = install_skill(tmp_path / ".agents")
            self.assertEqual(installed, (tmp_path / ".agents" / "skills" / "svgflow" / "SKILL.md").resolve())
            self.assertTrue(installed.is_file())
            self.assertTrue((installed.parent / "references" / "plots-and-figures.md").is_file())
            self.assertTrue((installed.parent / "references" / "flows-and-presentations.md").is_file())

            with self.assertRaises(FileExistsError):
                install_skill(tmp_path / ".agents", overwrite=False)

            # Passing a 'skills' folder nests svgflow/SKILL.md.
            skills_installed = install_skill(tmp_path / "custom" / "skills")
            self.assertEqual(skills_installed, (tmp_path / "custom" / "skills" / "svgflow" / "SKILL.md").resolve())

    def test_agent_path_resolution_and_cli(self) -> None:
        """Agent-specific global/workspace destinations and python -m svgflow CLI work cleanly."""
        home = Path.home()
        self.assertEqual(
            _default_skill_dest("antigravity", global_install=True),
            home / ".gemini" / "config" / "skills" / "svgflow",
        )
        self.assertEqual(
            _default_skill_dest("claude", global_install=True),
            home / ".claude" / "skills" / "svgflow",
        )
        self.assertEqual(
            _default_skill_dest("agents", global_install=False),
            Path.cwd() / ".agents" / "skills" / "svgflow",
        )
        with self.assertRaises(ValueError):
            _default_skill_dest("unknown-ide", global_install=False)

        # CLI --skill-path, --skill, and --install-skill
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "my_skill"
            buf = io.BytesIO()
            fake_out = io.TextIOWrapper(buf, encoding="cp1252")
            with patch.object(sys, "stdout", fake_out):
                rc1 = cli_main(["--skill", "--full"])
                rc2 = cli_main(["--skill-path"])
                rc3 = cli_main(["--install-skill", "--target", str(dest)])
            self.assertEqual((rc1, rc2, rc3), (0, 0, 0))
            out_str = buf.getvalue().decode("utf-8")
            self.assertIn("# SvgFlow Agent Guide", out_str)
            self.assertIn("Installed SvgFlow skill to", out_str)
            self.assertTrue((dest / "SKILL.md").is_file())

        # Subprocess smoke test of `python -m svgflow --skill-path`
        proc = subprocess.run(
            [sys.executable, "-m", "svgflow", "--skill-path"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        self.assertEqual(Path(proc.stdout.strip()).resolve(), skill_path().resolve())

    def test_pyproject_bundles_skill_package_data(self) -> None:
        """pyproject.toml declares package-data patterns matching all bundled skill Markdown files."""
        root = Path(svgflow.__file__).resolve().parents[1]
        cfg = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        patterns = cfg["tool"]["setuptools"]["package-data"]["svgflow"]
        pkg_dir = Path(svgflow.__file__).resolve().parent
        matched: set[Path] = set()
        for pat in patterns:
            matched.update(p.resolve() for p in pkg_dir.glob(pat))
        expected = {
            (pkg_dir / "skill" / "SKILL.md").resolve(),
            (pkg_dir / "skill" / "references" / "plots-and-figures.md").resolve(),
            (pkg_dir / "skill" / "references" / "flows-and-presentations.md").resolve(),
        }
        self.assertTrue(expected.issubset(matched))
        self.assertEqual(cfg["project"]["scripts"]["svgflow"], "svgflow.__main__:main")


if __name__ == "__main__":
    unittest.main()
