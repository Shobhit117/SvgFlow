#!/usr/bin/env python3
"""Sync svgflow's bundled KaTeX assets (svgflow/vendor/katex/) with the upstream KaTeX repository.

Usage:
    python scripts/sync_katex.py                 # sync latest official KaTeX release
    python scripts/sync_katex.py --version 0.16.22
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from svgflow.katex_bundle import sync_katex, vendor_dir


def main() -> int:
    parser = argparse.ArgumentParser(description="Download and vendor the official MIT-licensed KaTeX release.")
    parser.add_argument(
        "--version",
        default="latest",
        help="KaTeX release version or tag (default: 'latest', e.g. '0.16.22' or 'v0.16.22').",
    )
    args = parser.parse_args()
    info = sync_katex(args.version)
    print(
        f"Synced KaTeX {info['version']} ({info['source']}) -> {vendor_dir()} "
        f"[{info['woff2_fonts']} WOFF2 fonts, sha256={info['tarball_sha256'][:12]}...]"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
