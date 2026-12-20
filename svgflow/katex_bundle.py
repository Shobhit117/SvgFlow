"""On-demand self-contained KaTeX bundling, currency-safe math parsing, and upstream sync.

KaTeX is MIT-licensed (https://github.com/KaTeX/KaTeX). Vendor assets live in
``svgflow/vendor/katex/`` (compressed ``katex.min.js.gz``, ``katex.min.css.gz``,
``fonts/*.woff2``, ``LICENSE``, and ``VERSION.json``) and are injected into
generated HTML reports and presentations **only** when math delimiters or
equation blocks are actually used.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from functools import lru_cache
import gzip
import hashlib
import html
import io
import json
import os
from pathlib import Path
import re
import tarfile
from typing import Callable, Iterable, Sequence
import urllib.error
import urllib.request
from xml.sax.saxutils import escape as xml_escape

KATEX_GITHUB_LATEST_API = "https://api.github.com/repos/KaTeX/KaTeX/releases/latest"
KATEX_GITHUB_TAG_API = "https://api.github.com/repos/KaTeX/KaTeX/releases/tags/{tag}"
KATEX_NPM_META_URL = "https://registry.npmjs.org/katex/{version}"

_VENDOR_DIR = Path(__file__).resolve().parent / "vendor" / "katex"

_KATEX_MIT_LICENSE = """\
The MIT License (MIT)

Copyright (c) 2013-2026 Khan Academy and other contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

# Font families that are only needed when specific TeX commands appear in math expressions.
_OPTIONAL_FONT_TRIGGERS: dict[str, tuple[str, ...]] = {
    "KaTeX_Fraktur": ("\\mathfrak", "\\frak"),
    "KaTeX_Script": ("\\mathscr",),
    "KaTeX_SansSerif": ("\\mathsf", "\\textsf", "\\sf"),
    "KaTeX_Typewriter": ("\\mathtt", "\\texttt", "\\tt", "\\verb"),
}

_FONT_FACE_RE = re.compile(r"@font-face\s*\{[^}]*\}", re.DOTALL)
_FONT_FAMILY_RE = re.compile(r"font-family\s*:\s*['\"]?([A-Za-z0-9_-]+)['\"]?")
_WOFF2_URL_RE = re.compile(r"url\((['\"]?)fonts/([A-Za-z0-9_.-]+\.woff2)\1\)")
_SRC_DECL_RE = re.compile(r"src\s*:[^;}]+")


@dataclass(frozen=True)
class MathSegment:
    """One parsed segment of text: either plain text or a TeX math expression."""

    text: str
    is_math: bool = False
    display: bool = False


def vendor_dir() -> Path:
    """Return the path to the packaged ``svgflow/vendor/katex`` directory."""
    return _VENDOR_DIR


def katex_version_info() -> dict[str, str]:
    """Return metadata from ``svgflow/vendor/katex/VERSION.json`` (or empty dict if absent)."""
    meta_path = _VENDOR_DIR / "VERSION.json"
    if not meta_path.is_file():
        return {}
    with open(meta_path, "r", encoding="utf-8") as f:
        return json.load(f)


def is_katex_vendored() -> bool:
    """Return True when the compressed KaTeX JS, CSS and WOFF2 fonts are present on disk."""
    return (
        (_VENDOR_DIR / "katex.min.js.gz").is_file()
        and (_VENDOR_DIR / "katex.min.css.gz").is_file()
        and (_VENDOR_DIR / "fonts").is_dir()
    )


def _deterministic_gzip(raw: bytes) -> bytes:
    """Gzip ``raw`` at level 9 with ``mtime=0`` for reproducible package artifacts."""
    return gzip.compress(raw, compresslevel=9, mtime=0)


def _http_get_bytes(url: str, *, accept: str = "*/*") -> bytes:
    """Download ``url`` over HTTPS with a standard User-Agent header."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "svgflow-katex-sync/1.0 (+https://github.com/Shobhit117/SvgFlow)",
            "Accept": accept,
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def _resolve_katex_tarball(version: str = "latest") -> tuple[str, str, str]:
    """Resolve ``(clean_version, tarball_url, source_kind)`` from GitHub Releases or npm."""
    ver = version.strip()
    if not ver or ver.lower() == "latest":
        gh_url = KATEX_GITHUB_LATEST_API
        npm_ver = "latest"
    else:
        tag = ver if ver.startswith("v") else f"v{ver}"
        gh_url = KATEX_GITHUB_TAG_API.format(tag=tag)
        npm_ver = ver.lstrip("v")

    # Prefer official GitHub release tarball (KaTeX/KaTeX), falling back to npm registry tarball.
    try:
        raw_meta = _http_get_bytes(gh_url, accept="application/vnd.github+json")
        meta = json.loads(raw_meta.decode("utf-8"))
        tag_name = str(meta.get("tag_name", "")).strip()
        clean_ver = tag_name.lstrip("v") or npm_ver
        for asset in meta.get("assets", ()):
            name = str(asset.get("name", ""))
            dl_url = str(asset.get("browser_download_url", ""))
            if name == "katex.tar.gz" and dl_url:
                return clean_ver, dl_url, "github-release"
    except (urllib.error.URLError, ValueError, KeyError):
        pass

    raw_npm = _http_get_bytes(KATEX_NPM_META_URL.format(version=npm_ver), accept="application/json")
    npm_meta = json.loads(raw_npm.decode("utf-8"))
    clean_ver = str(npm_meta["version"]).strip()
    tarball_url = str(npm_meta["dist"]["tarball"]).strip()
    return clean_ver, tarball_url, "npm-registry"


def sync_katex(version: str = "latest", *, target_dir: str | os.PathLike[str] | None = None) -> dict[str, str]:
    """Download an official KaTeX release and update ``svgflow/vendor/katex/``.

    Extracts ``katex.min.js``, ``katex.min.css``, ``fonts/*.woff2``, and
    ``LICENSE`` from the official release archive, stores JS/CSS deterministically
    gzipped alongside the ``.woff2`` fonts, clears in-memory caches, and writes
    ``VERSION.json``. Returns the written version metadata dictionary.
    """
    dest = Path(target_dir) if target_dir is not None else _VENDOR_DIR
    clean_ver, tarball_url, source_kind = _resolve_katex_tarball(version)
    archive_bytes = _http_get_bytes(tarball_url)
    archive_sha256 = hashlib.sha256(archive_bytes).hexdigest()

    js_bytes: bytes | None = None
    css_bytes: bytes | None = None
    license_bytes: bytes | None = None
    woff2_files: dict[str, bytes] = {}

    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            norm = member.name.replace("\\", "/").lstrip("./")
            parts = norm.split("/")
            rel = "/".join(parts[1:]) if len(parts) > 1 else norm
            # npm tarball puts built files under package/dist/..., GitHub tarball under katex/...
            if rel.startswith("dist/"):
                dist_rel = rel[len("dist/") :]
            else:
                dist_rel = rel

            if dist_rel == "katex.min.js":
                f = tf.extractfile(member)
                if f is not None:
                    js_bytes = f.read()
            elif dist_rel == "katex.min.css":
                f = tf.extractfile(member)
                if f is not None:
                    css_bytes = f.read()
            elif dist_rel.startswith("fonts/") and dist_rel.endswith(".woff2"):
                fname = os.path.basename(dist_rel)
                if fname and "/" not in fname and "\\" not in fname:
                    f = tf.extractfile(member)
                    if f is not None:
                        woff2_files[fname] = f.read()
            elif os.path.basename(rel).upper().startswith("LICENSE"):
                f = tf.extractfile(member)
                if f is not None:
                    license_bytes = f.read()

    if not js_bytes or not css_bytes or not woff2_files:
        raise RuntimeError(
            f"KaTeX archive from {tarball_url} was missing expected assets "
            f"(js={bool(js_bytes)}, css={bool(css_bytes)}, woff2_count={len(woff2_files)})"
        )

    fonts_dir = dest / "fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    # Remove stale woff2 files before writing new ones.
    for old_f in fonts_dir.glob("*.woff2"):
        old_f.unlink()

    (dest / "katex.min.js.gz").write_bytes(_deterministic_gzip(js_bytes))
    (dest / "katex.min.css.gz").write_bytes(_deterministic_gzip(css_bytes))
    (dest / "LICENSE").write_bytes(license_bytes if license_bytes else _KATEX_MIT_LICENSE.encode("utf-8"))
    for fname, data in sorted(woff2_files.items()):
        (fonts_dir / fname).write_bytes(data)

    info = {
        "version": clean_ver,
        "tag": f"v{clean_ver}",
        "license": "MIT",
        "repository": "https://github.com/KaTeX/KaTeX",
        "source": source_kind,
        "tarball_url": tarball_url,
        "tarball_sha256": archive_sha256,
        "woff2_fonts": str(len(woff2_files)),
    }
    (dest / "VERSION.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")

    _load_katex_js.cache_clear()
    _load_katex_raw_css.cache_clear()
    _load_woff2_b64.cache_clear()
    return info


@lru_cache(maxsize=1)
def _load_katex_js() -> str:
    """Decompress and cache the vendored ``katex.min.js`` bundle."""
    js_gz = _VENDOR_DIR / "katex.min.js.gz"
    if not js_gz.is_file():
        raise FileNotFoundError(
            "Bundled KaTeX assets not found in svgflow/vendor/katex; run `python -m svgflow --sync-katex`."
        )
    return gzip.decompress(js_gz.read_bytes()).decode("utf-8")


@lru_cache(maxsize=1)
def _load_katex_raw_css() -> str:
    """Decompress and cache the vendored ``katex.min.css`` stylesheet."""
    css_gz = _VENDOR_DIR / "katex.min.css.gz"
    if not css_gz.is_file():
        raise FileNotFoundError(
            "Bundled KaTeX CSS not found in svgflow/vendor/katex; run `python -m svgflow --sync-katex`."
        )
    return gzip.decompress(css_gz.read_bytes()).decode("utf-8")


@lru_cache(maxsize=64)
def _load_woff2_b64(filename: str) -> str:
    """Return base64-encoded WOFF2 payload for one vendored KaTeX font file."""
    path = _VENDOR_DIR / "fonts" / filename
    if not path.is_file():
        return ""
    return base64.b64encode(path.read_bytes()).decode("ascii")


def build_katex_css(tex_expressions: Iterable[str] = ()) -> str:
    """Build a self-contained KaTeX stylesheet with inline ``data:font/woff2;base64,...`` fonts.

    Drops redundant ``.woff``/``.ttf`` fallback ``src`` declarations and omits
    specialty font families (``Fraktur``, ``Script``, ``SansSerif``, ``Typewriter``)
    unless their corresponding TeX macros appear in ``tex_expressions``.
    """
    joined_tex = "\n".join(tex_expressions)
    needed_optional: set[str] = set()
    for fam, triggers in _OPTIONAL_FONT_TRIGGERS.items():
        if any(tok in joined_tex for tok in triggers):
            needed_optional.add(fam)

    raw_css = _load_katex_raw_css()

    def replace_font_face(match: re.Match[str]) -> str:
        block = match.group(0)
        fam_m = _FONT_FAMILY_RE.search(block)
        if fam_m:
            fam = fam_m.group(1)
            if fam in _OPTIONAL_FONT_TRIGGERS and fam not in needed_optional:
                return ""
        w2_m = _WOFF2_URL_RE.search(block)
        if not w2_m:
            return block
        b64 = _load_woff2_b64(w2_m.group(2))
        if not b64:
            return ""
        inline_src = f"src:url(data:font/woff2;base64,{b64}) format('woff2')"
        return _SRC_DECL_RE.sub(lambda _: inline_src, block, count=1)

    return _FONT_FACE_RE.sub(replace_font_face, raw_css)


def load_katex_js() -> str:
    """Return the minified KaTeX JavaScript source safe for inline ``<script>`` embedding."""
    # Guard against literal "</script" or "<img src=" inside JS string literals so
    # single-file HTML scanners never mistake JS strings for external tags.
    return _load_katex_js().replace("</script", "<\\/script").replace("<img src=", "\\x3cimg src=")


# --------------------------------------------------------------------------- #
# Currency-safe math delimiter parsing
# --------------------------------------------------------------------------- #

def _find_unescaped(s: str, sub: str, start: int) -> int:
    """Find the next index of ``sub`` in ``s[start:]`` not preceded by an odd number of backslashes."""
    pos = start
    n = len(s)
    while pos < n:
        idx = s.find(sub, pos)
        if idx < 0:
            return -1
        bs = 0
        k = idx - 1
        while k >= 0 and s[k] == "\\":
            bs += 1
            k -= 1
        if bs % 2 == 0:
            return idx
        pos = idx + 1
    return -1


def _is_valid_inline_dollar_close(s: str, open_idx: int, close_idx: int) -> bool:
    """Apply Pandoc-style flanking & currency guards to a candidate ``$...$`` span."""
    inner = s[open_idx + 1 : close_idx]
    if not inner or inner[0].isspace() or inner[-1].isspace():
        return False
    if "\n\n" in inner or "\r\n\r\n" in inner:
        return False
    # Closing '$' must not be followed immediately by a digit (rejects "$140K/$235K", "from $10 to $20").
    after_idx = close_idx + 1
    if after_idx < len(s) and (s[after_idx].isdigit() or s[after_idx] == "$"):
        return False
    # Pure numeric/currency token like "$100$" without math operators or letters is rare,
    # whereas "$0$", "$1$", "$0.95$" are valid math scalars; allow them unless preceded by word char.
    return True


def split_math_tokens(text: str) -> tuple[list[MathSegment], bool]:
    """Split ``text`` into plain and math segments with currency-safe ``$...$`` parsing.

    Recognizes:
    * ``$$...$$`` (display math)
    * ``\\[...\\]`` (display math)
    * ``\\(...\\)`` (inline math)
    * ``$...$`` (inline math, using Pandoc left/right flanking & currency guards)
    * ``\\$`` outside math -> unescaped literal ``$``

    Returns ``(segments, has_any_math)``.
    """
    if not text or ("$" not in text and "\\(" not in text and "\\[" not in text):
        return [MathSegment(text, is_math=False)], False

    segments: list[MathSegment] = []
    buf: list[str] = []
    has_math = False
    i = 0
    n = len(text)

    def flush_buf() -> None:
        if buf:
            segments.append(MathSegment("".join(buf), is_math=False))
            buf.clear()

    while i < n:
        ch = text[i]

        # Escaped \$ outside math -> literal '$'
        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "$":
                buf.append("$")
                i += 2
                continue
            if nxt == "(":
                end = _find_unescaped(text, "\\)", i + 2)
                if end >= 0:
                    inner = text[i + 2 : end].strip()
                    if inner:
                        flush_buf()
                        segments.append(MathSegment(inner, is_math=True, display=False))
                        has_math = True
                        i = end + 2
                        continue
            elif nxt == "[":
                end = _find_unescaped(text, "\\]", i + 2)
                if end >= 0:
                    inner = text[i + 2 : end].strip()
                    if inner:
                        flush_buf()
                        segments.append(MathSegment(inner, is_math=True, display=True))
                        has_math = True
                        i = end + 2
                        continue

        if ch == "$":
            # Display math: $$...$$
            if i + 1 < n and text[i + 1] == "$":
                end = _find_unescaped(text, "$$", i + 2)
                if end >= 0:
                    inner = text[i + 2 : end].strip()
                    if inner:
                        flush_buf()
                        segments.append(MathSegment(inner, is_math=True, display=True))
                        has_math = True
                        i = end + 2
                        continue
                buf.append("$$")
                i += 2
                continue

            # Inline math: $...$
            prev_ch = text[i - 1] if i > 0 else ""
            can_open = (
                i + 1 < n
                and not text[i + 1].isspace()
                and text[i + 1] != "$"
                and not (prev_ch.isalnum())
            )
            if can_open:
                search_from = i + 2
                matched_end = -1
                while search_from < n:
                    cand = _find_unescaped(text, "$", search_from)
                    if cand < 0:
                        break
                    # Stop searching across paragraph breaks
                    if "\n\n" in text[i + 1 : cand]:
                        break
                    if _is_valid_inline_dollar_close(text, i, cand):
                        matched_end = cand
                        break
                    # If cand was followed by a digit (e.g. "from $140K in Q1 to $235K"),
                    # abort opening at `i` so "$140K ... $235K ..." doesn't bridge to a third '$'!
                    if cand + 1 < n and (text[cand + 1].isdigit() or text[cand + 1] == "$"):
                        break
                    search_from = cand + 1
                if matched_end >= 0:
                    inner = text[i + 1 : matched_end].strip()
                    if inner:
                        flush_buf()
                        segments.append(MathSegment(inner, is_math=True, display=False))
                        has_math = True
                        i = matched_end + 1
                        continue

        buf.append(ch)
        i += 1

    flush_buf()
    return segments, has_math


def has_math_tokens(text: str) -> bool:
    """Return True if ``text`` contains at least one currency-safe inline or display math span."""
    return split_math_tokens(text)[1]


def strip_outer_math_delimiters(tex: str) -> str:
    """Strip optional surrounding ``$$...$$``, ``\\[...\\]``, ``\\(...\\)`` or ``$...$`` from raw TeX."""
    s = tex.strip()
    if len(s) >= 4 and s.startswith("$$") and s.endswith("$$"):
        return s[2:-2].strip()
    if len(s) >= 4 and s.startswith("\\[") and s.endswith("\\]"):
        return s[2:-2].strip()
    if len(s) >= 4 and s.startswith("\\(") and s.endswith("\\)"):
        return s[2:-2].strip()
    if len(s) >= 2 and s.startswith("$") and s.endswith("$") and not s.startswith("$$"):
        return s[1:-1].strip()
    return s


def _approx_tex_to_plain(tex: str) -> str:
    """Collapse raw TeX syntax into an approximate rendered-width plain string for line-wrap estimation."""
    s = tex
    # Remove sizing / spacing commands that occupy negligible horizontal width:
    s = re.sub(r"\\(?:left|right|bigl|bigr|Bigl|Bigr|biggl|biggr|Biggl|Biggr|limits|nolimits|displaystyle|textstyle|scriptstyle)\b", "", s)
    s = re.sub(r"\\[,;:!]", " ", s)
    # Unwrap font/accent wrappers (\mathrm{DDLT} -> DDLT, \hat{\mu} -> \mu):
    for _ in range(3):
        nxt = re.sub(
            r"\\(?:text|mathrm|mathbf|mathit|mathsf|mathtt|mathcal|mathbb|mathfrak|mathscr|operatorname|hat|widehat|tilde|widetilde|bar|overline|underline|vec|dot|ddot|sqrt)\s*\{([^{}]*)\}",
            r"\1",
            s,
        )
        if nxt == s:
            break
        s = nxt
    # Collapse \frac{num}{den} to the wider of numerator / denominator:
    for _ in range(3):
        def _frac_repl(m: re.Match[str]) -> str:
            a, b = m.group(1), m.group(2)
            return a if len(a) >= len(b) else b
        nxt = re.sub(r"\\(?:d|t|c)?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", _frac_repl, s)
        if nxt == s:
            break
        s = nxt
    # Subscripts / superscripts render smaller (~60% width), and stacked sub+sup share horizontal x:
    s = re.sub(r"_\{([^{}]*)\}\s*\^\{([^{}]*)\}|\^\{([^{}]*)\}\s*_\{([^{}]*)\}", lambda m: (m.group(1) or m.group(3) or "")[: max(1, (max(len(m.group(1) or m.group(3) or ""), len(m.group(2) or m.group(4) or "")) + 1) // 2)], s)
    s = re.sub(r"[_^]\{([^{}]*)\}", lambda m: m.group(1)[: max(1, (len(m.group(1)) + 1) // 2)], s)
    s = re.sub(r"[_^]\\[A-Za-z]+", "x", s)
    s = re.sub(r"[_^][A-Za-z0-9+-]", "x", s)
    # Remaining \macro names (\alpha, \sigma, \sum, \otimes, \Phi, ...) render as ~1 glyph:
    s = re.sub(r"\\[A-Za-z]+", "M", s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"\s+", " ", s).strip()
    return s or "M"


def approx_math_plain_text(text: str, *, enable_math: bool = True) -> str:
    """Replace inline/display math tokens in ``text`` with compact rendered-width placeholders for wrapping."""
    if not enable_math:
        return text
    segments, has_m = split_math_tokens(text)
    if not has_m:
        return text
    return "".join(_approx_tex_to_plain(seg.text) if seg.is_math else seg.text for seg in segments)


def format_html_segments(
    text: str,
    plain_formatter: Callable[[str], str],
    *,
    enable_math: bool = True,
    tex_sink: list[str] | None = None,
    xhtml: bool = False,
) -> str:
    """Format ``text`` by applying ``plain_formatter`` to non-math parts and KaTeX spans to math parts."""
    if not enable_math:
        return plain_formatter(text)
    segments, has_m = split_math_tokens(text)
    if not has_m:
        # Still honor escaped \$ -> $ if split_math_tokens unescaped it!
        if "\\$" in text:
            return "".join(plain_formatter(seg.text) for seg in segments)
        return plain_formatter(text)

    esc_attr: Callable[[str], str] = (
        (lambda s: xml_escape(s, {'"': "&quot;"})) if xhtml else (lambda s: html.escape(s, quote=True))
    )
    esc_body: Callable[[str], str] = xml_escape if xhtml else html.escape

    out: list[str] = []
    for seg in segments:
        if not seg.is_math:
            if seg.text:
                out.append(plain_formatter(seg.text))
            continue
        if tex_sink is not None:
            tex_sink.append(seg.text)
        attr_tex = esc_attr(seg.text)
        fallback = esc_body(f"$${seg.text}$$" if seg.display else f"${seg.text}$")
        if seg.display:
            out.append(f'<span class="sf-math sf-math-disp" data-sf-display="1" data-sf-tex="{attr_tex}">{fallback}</span>')
        else:
            out.append(f'<span class="sf-math" data-sf-tex="{attr_tex}">{fallback}</span>')
    return "".join(out)
