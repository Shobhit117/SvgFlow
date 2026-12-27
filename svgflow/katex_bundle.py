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
    _katex_metrics_tables.cache_clear()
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
        """Inline base64 WOFF2 data URIs for required KaTeX ``@font-face`` blocks and strip unused ones."""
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

# Unambiguous currency amounts: "$14,285,900", "$1,000.50", "$140K", "$235K", "$14.29M", "$2.5bn"
# (not followed immediately by '$', '\', '^', '_', '{', or an identifier character).
_DEFINITE_CURRENCY_RE = re.compile(
    r"\$(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?\s?(?:[KkMmBbTt]|[Bb]n|[Mm]n|[Tt]rn)\b)(?![\w$\\^_{])"
)
# Leading bare number followed by prose words (e.g. "$50 to $75 alongside ($p < 0.05$)"):
_CURRENCY_PROSE_START_RE = re.compile(
    r"^\d[\d,]*(?:\.\d+)?(?:[/\-–—][A-Za-z]{2,}|[\s),.;:!?/\-–—]+[A-Za-z]{2,})"
)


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
    # An opening bracket immediately before '$' (e.g. "($p < 0.05$)") marks an opening '$', never a close.
    if inner[-1] in "([{":
        return False
    if "\n\n" in inner or "\r\n\r\n" in inner:
        return False
    # Reject currency numbers running into plain English words ("$50 in Q1", "$235K) alongside").
    if _CURRENCY_PROSE_START_RE.match(inner):
        return False
    # Closing '$' must not be followed immediately by a digit, '$', '\', or identifier char.
    after_idx = close_idx + 1
    if after_idx < len(s) and (s[after_idx].isdigit() or s[after_idx] == "$" or s[after_idx] == "\\" or s[after_idx].isalpha()):
        return False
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
        """Append accumulated plain-text characters in ``buf`` as a non-math ``MathSegment``."""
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

            # Inline math: $...$ (skip unambiguous currency tokens like "$140K", "$235K", "$14,285,900" upfront)
            prev_ch = text[i - 1] if i > 0 else ""
            if not prev_ch.isalnum():
                m_curr = _DEFINITE_CURRENCY_RE.match(text, i)
                if m_curr is not None:
                    buf.append(m_curr.group(0))
                    i = m_curr.end()
                    continue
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
                    # If cand is itself a left-flanking '$' (preceded by space or opening bracket and
                    # followed by non-space, e.g. "from $50 to $75" or "$235K) alongside ($p < 0.05$)"),
                    # abort opening at `i` so a bare currency '$' never bridges across a later math span!
                    before_cand = text[cand - 1] if cand > 0 else " "
                    if cand + 1 < n and (
                        text[cand + 1].isdigit()
                        or text[cand + 1] == "$"
                        or ((before_cand.isspace() or before_cand in "([{") and not text[cand + 1].isspace())
                    ):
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


def collect_math_tex(text: str | None, tex_sink: list[str] | None) -> bool:
    """Extract all currency-safe math expressions from ``text`` into ``tex_sink``, returning True if any were found."""
    if not text:
        return False
    segments, has_m = split_math_tokens(str(text))
    if not has_m:
        return False
    if tex_sink is not None:
        for seg in segments:
            if seg.is_math and seg.text:
                tex_sink.append(seg.text)
    return True


_MARKUP_TEX_OR_TIP_RE = re.compile(r'data-sf-(tex|tip|h)="([^"]*)"')


def scan_markup_math_and_tips(
    markup: str,
    tex_sink: list[str] | None,
    *,
    include_tips: bool = True,
) -> None:
    """Record ``data-sf-tex`` attributes and (when ``include_tips=True``) math tokens inside ``data-sf-tip`` / ``data-sf-h``."""
    if tex_sink is None or "data-sf-" not in markup:
        return
    for m in _MARKUP_TEX_OR_TIP_RE.finditer(markup):
        kind, raw_val = m.group(1), html.unescape(m.group(2))
        if kind == "tex":
            if raw_val:
                tex_sink.append(raw_val)
        elif include_tips:
            collect_math_tex(raw_val, tex_sink)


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


_TALL_TEX_RE = re.compile(
    r"\\(?:d|t|c)?frac\b|\\binom\b|\\overset\b|\\underset\b|\\substack\b|\\begin\s*\{|"
    r"\\(?:sum|prod|coprod|int|iint|iiint|oint|bigcup|bigcap|bigoplus|bigotimes|lim|sup|inf|max|min|argmax|argmin)\s*[_^]"
)


def _approx_tex_to_plain(tex: str) -> str:
    """Collapse raw TeX syntax into an approximate rendered-width plain string for line-wrap estimation."""
    s = tex
    # Remove sizing / spacing commands that occupy negligible horizontal width:
    s = re.sub(r"\\(?:left|right|bigl|bigr|Bigl|Bigr|biggl|biggr|Biggl|Biggr|limits|nolimits|displaystyle|textstyle|scriptstyle)\b", "", s)
    s = re.sub(r"\\[,;:!]", " ", s)

    def _frac_repl(m: re.Match[str]) -> str:
        """Approximate fraction width by keeping the wider of numerator or denominator."""
        a, b = m.group(1), m.group(2)
        return a if len(a) >= len(b) else b

    def _subsup_pair_repl(m: re.Match[str]) -> str:
        """Collapse simultaneous subscript/superscript pairs to the wider script's scaled span."""
        sub_a = m.group(1) if m.group(1) is not None else (m.group(3) or "")
        sup_b = m.group(2) if m.group(2) is not None else (m.group(4) or "")
        longer = sub_a if len(sub_a) >= len(sup_b) else sup_b
        return longer[: max(1, (len(longer) + 1) // 2)]

    # Iteratively unwrap font/accent wrappers, scripts, and \frac{num}{den} from inside out:
    for _ in range(5):
        prev = s
        s = re.sub(
            r"\\(?:text|mathrm|mathbf|mathit|mathsf|mathtt|mathcal|mathbb|mathfrak|mathscr|operatorname|hat|widehat|tilde|widetilde|bar|overline|underline|vec|dot|ddot|sqrt)\s*\{([^{}]*)\}",
            r"\1",
            s,
        )
        s = re.sub(r"_\{([^{}]*)\}\s*\^\{([^{}]*)\}|\^\{([^{}]*)\}\s*_\{([^{}]*)\}", _subsup_pair_repl, s)
        s = re.sub(r"[_^]\{([^{}]*)\}", lambda m: m.group(1)[: max(1, (len(m.group(1)) + 1) // 2)], s)
        s = re.sub(r"\\(?:d|t|c)?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", _frac_repl, s)
        if s == prev:
            break
    s = re.sub(r"[_^]\\[A-Za-z]+", "x", s)
    s = re.sub(r"[_^][A-Za-z0-9+-]", "x", s)
    # Remaining \macro names (\alpha, \sigma, \sum, \otimes, \Phi, ...) render as ~1 glyph:
    s = re.sub(r"\\[A-Za-z]+", "M", s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"\s+", " ", s).strip()
    return s or "M"


def has_tall_math(text: str) -> bool:
    """Return True if ``text`` contains display math or vertically tall inline constructs (fractions, stacked limits)."""
    segments, has_m = split_math_tokens(text)
    if not has_m:
        return False
    return any(seg.is_math and (seg.display or bool(_TALL_TEX_RE.search(seg.text))) for seg in segments)


# --------------------------------------------------------------------------- #
# Exact KaTeX Font-Metric & Recursive TeX Box Layout Estimator
# --------------------------------------------------------------------------- #

# KaTeX's default stylesheet scales .katex by 1.21em relative to surrounding text.
_KATEX_CSS_EM = 1.21

_KATEX_FONT_BLOCK_RE = re.compile(r'"([A-Za-z0-9]+-[A-Za-z0-9]+)":\{((?:\d+:\[[^\]]+\],?)+)\}')
_KATEX_METRIC_ENTRY_RE = re.compile(r"(\d+):\[([-0-9.eE]+),([-0-9.eE]+),([-0-9.eE]+),([-0-9.eE]+),([-0-9.eE]+)\]")
_KATEX_CONST_DECL_RE = re.compile(
    r'([A-Za-z_$][\w$]*)="(math|text|main|ams|accent-token|bin|close|inner|mathord|op-token|open|punct|rel|spacing|textord)"'
)

_NAMED_MATH_OPS: frozenset[str] = frozenset({
    "arcsin", "arccos", "arctan", "arctg", "arcctg", "arg", "argmin", "argmax",
    "ch", "cos", "cosec", "cosh", "cot", "cotg", "coth", "csc", "ctg", "cth",
    "deg", "det", "dim", "exp", "gcd", "hom", "inf", "injlim", "ker", "lg",
    "lim", "liminf", "limsup", "ln", "log", "max", "min", "Pr", "projlim",
    "sec", "sin", "sinh", "sh", "sup", "tan", "tanh", "tg", "th",
    "Var", "Cov", "erf", "erfc", "diag", "tr", "rank", "sgn", "supp",
})
_DISPLAY_LIMIT_OPS: frozenset[str] = frozenset({
    "det", "gcd", "inf", "injlim", "lim", "liminf", "limsup", "max", "min",
    "Pr", "projlim", "sup", "argmin", "argmax",
    "sum", "prod", "coprod", "bigcup", "bigcap", "bigoplus", "bigotimes", "bigsqcup", "biguplus", "bigvee", "bigwedge",
})
_FONT_SWITCH_MAP: dict[str, tuple[str, bool]] = {
    "mathrm": ("Main-Regular", False),
    "textrm": ("Main-Regular", True),
    "textup": ("Main-Regular", True),
    "text": ("Main-Regular", True),
    "mbox": ("Main-Regular", True),
    "operatorname": ("Main-Regular", False),
    "operatorname*": ("Main-Regular", False),
    "mathbf": ("Main-Bold", False),
    "textbf": ("Main-Bold", True),
    "boldsymbol": ("Math-BoldItalic", False),
    "bm": ("Math-BoldItalic", False),
    "mathit": ("Main-Italic", False),
    "textit": ("Main-Italic", True),
    "emph": ("Main-Italic", True),
    "mathcal": ("Caligraphic-Regular", False),
    "mathbb": ("AMS-Regular", False),
    "mathsf": ("SansSerif-Regular", False),
    "textsf": ("SansSerif-Regular", True),
    "mathtt": ("Typewriter-Regular", False),
    "texttt": ("Typewriter-Regular", True),
    "mathfrak": ("Fraktur-Regular", False),
    "frak": ("Fraktur-Regular", False),
    "mathscr": ("Script-Regular", False),
}
_ACCENT_CMDS: frozenset[str] = frozenset({
    "hat", "widehat", "check", "tilde", "widetilde", "acute", "grave",
    "dot", "ddot", "breve", "bar", "vec", "overline", "overleftarrow", "overrightarrow",
})
_BIG_DELIM_CMDS: dict[str, float] = {
    "big": 1.2, "bigl": 1.2, "bigr": 1.2, "bigm": 1.2,
    "Big": 1.6, "Bigl": 1.6, "Bigr": 1.6, "Bigm": 1.6,
    "bigg": 2.1, "biggl": 2.1, "biggr": 2.1, "biggm": 2.1,
    "Bigg": 2.6, "Biggl": 2.6, "Biggr": 2.6, "Biggm": 2.6,
}
_SPACE_CMD_EMS: dict[str, float] = {
    ",": 3.0 / 18.0,
    "thinspace": 3.0 / 18.0,
    ":": 4.0 / 18.0,
    ">": 4.0 / 18.0,
    "medspace": 4.0 / 18.0,
    ";": 5.0 / 18.0,
    "thickspace": 5.0 / 18.0,
    "!": -3.0 / 18.0,
    "negthinspace": -3.0 / 18.0,
    " ": 0.33333,
    "enspace": 0.5,
    "quad": 1.0,
    "qquad": 2.0,
}


@lru_cache(maxsize=1)
def _katex_metrics_tables() -> tuple[
    dict[str, dict[int, tuple[float, float, float, float]]],
    dict[str, tuple[str, str, int]],
]:
    """Extract all 18 KaTeX font metric tables and math symbol mappings from vendored ``katex.min.js.gz``."""
    fonts: dict[str, dict[int, tuple[float, float, float, float]]] = {}
    symbols: dict[str, tuple[str, str, int]] = {}
    try:
        js = _load_katex_js()
    except FileNotFoundError:
        return fonts, symbols

    for fname, body in _KATEX_FONT_BLOCK_RE.findall(js):
        tbl: dict[int, tuple[float, float, float, float]] = {}
        for m in _KATEX_METRIC_ENTRY_RE.finditer(body):
            # (depth, height, italic_correction, advance_width)
            tbl[int(m.group(1))] = (
                float(m.group(2)),
                float(m.group(3)),
                float(m.group(4)),
                float(m.group(6)),
            )
        fonts[fname] = tbl

    # Dynamically resolve minified defineSymbol constant identifiers right around '"math"'..'defineSymbol'
    var_to_val = {var: val for var, val in _KATEX_CONST_DECL_RE.findall(js)}
    math_vars = [k for k, v in var_to_val.items() if v == "math"]
    fn_names: set[str] = set()
    for mv in math_vars:
        for fm in re.finditer(rf"([A-Za-z_$][\w$]*)\({re.escape(mv)},", js):
            fn_names.add(fm.group(1))
    if fn_names:
        fn_alt = "|".join(re.escape(fn) for fn in sorted(fn_names))
        sym_re = re.compile(
            rf'(?:{fn_alt})\(([A-Za-z_$][\w$]*),([A-Za-z_$][\w$]*),([A-Za-z_$][\w$]*),"((?:[^"\\]|\\.)*)","((?:[^"\\]|\\.)*)"'
        )
        grp_norm = {
            "accent-token": "accent",
            "op-token": "op",
            "mathord": "mathord",
            "textord": "ord",
            "bin": "bin",
            "rel": "rel",
            "open": "open",
            "close": "close",
            "punct": "punct",
            "inner": "inner",
            "spacing": "spacing",
        }
        for mode_v, font_v, grp_v, repl_raw, macro_raw in sym_re.findall(js):
            if var_to_val.get(mode_v) != "math":
                continue
            try:
                repl = repl_raw.encode("utf-8").decode("unicode_escape")
                macro = macro_raw.encode("utf-8").decode("unicode_escape")
            except UnicodeDecodeError:
                continue
            if not repl:
                continue
            f_kind = var_to_val.get(font_v, "main")
            g_kind = grp_norm.get(var_to_val.get(grp_v, "ord"), "ord")
            symbols[macro] = (f_kind, g_kind, ord(repl[0]))

    # Ensure core ASCII math punctuation/operators are always present
    symbols.setdefault("+", ("main", "bin", 43))
    symbols.setdefault("-", ("main", "bin", 8722))
    symbols.setdefault("=", ("main", "rel", 61))
    symbols.setdefault("<", ("main", "rel", 60))
    symbols.setdefault(">", ("main", "rel", 62))
    symbols.setdefault("(", ("main", "open", 40))
    symbols.setdefault("[", ("main", "open", 91))
    symbols.setdefault(")", ("main", "close", 41))
    symbols.setdefault("]", ("main", "close", 93))
    symbols.setdefault(",", ("main", "punct", 44))
    symbols.setdefault(";", ("main", "punct", 59))
    symbols.setdefault(":", ("main", "rel", 58))
    symbols.setdefault("/", ("main", "ord", 47))
    symbols.setdefault("|", ("main", "ord", 124))
    symbols.setdefault("*", ("main", "bin", 8727))
    return fonts, symbols


def _lookup_katex_glyph(
    cp: int,
    font_name: str,
    fonts: dict[str, dict[int, tuple[float, float, float, float]]],
    *,
    is_display: bool = False,
    is_op: bool = False,
) -> tuple[float, float, float]:
    """Return ``(width_em, ascent_em, descent_em)`` for Unicode codepoint ``cp`` in ``font_name``."""
    if is_op:
        sz_tbl = fonts.get("Size2-Regular" if is_display else "Size1-Regular", {})
        if cp in sz_tbl:
            d, h, it, w = sz_tbl[cp]
            return (w + it, h, d)
    for cand in (font_name, "Main-Regular", "Math-Italic", "AMS-Regular"):
        tbl = fonts.get(cand)
        if tbl and cp in tbl:
            d, h, it, w = tbl[cp]
            return (w + it, h, d)
    return (0.56, 0.69, 0.05)


def _inter_atom_space_em(prev_grp: str | None, cur_grp: str, scale: float) -> float:
    """Return Knuth TeX inter-atom horizontal glue (in KaTeX ``em``) between ``prev_grp`` and ``cur_grp``."""
    if prev_grp is None:
        return 0.0
    if scale < 0.99:
        # TeX suppresses medmuskip/thickmuskip in script/scriptscript styles, keeping thin op glue.
        if (prev_grp == "op" and cur_grp in ("ord", "op")) or (prev_grp == "ord" and cur_grp == "op"):
            return (3.0 / 18.0) * scale
        return 0.0
    if prev_grp == "rel" and cur_grp == "rel":
        return 0.0
    if prev_grp == "rel":
        return 0.0 if cur_grp in ("close", "punct") else 5.0 / 18.0
    if cur_grp == "rel":
        return 0.0 if prev_grp == "open" else 5.0 / 18.0
    if prev_grp == "bin" or cur_grp == "bin":
        return 4.0 / 18.0
    if prev_grp == "punct" and cur_grp != "close":
        return 3.0 / 18.0
    if prev_grp == "op" and cur_grp in ("ord", "op"):
        return 3.0 / 18.0
    if prev_grp in ("ord", "close", "inner") and cur_grp == "op":
        return 3.0 / 18.0
    if prev_grp == "inner" and cur_grp != "close":
        return 3.0 / 18.0
    return 0.0


def _read_tex_group(s: str, pos: int, end: int) -> tuple[int, int, int]:
    """Read one braced ``{...}`` group or single TeX token at ``s[pos:end]``, returning ``(g_start, g_end, next_pos)``."""
    while pos < end and s[pos].isspace():
        pos += 1
    if pos >= end:
        return (end, end, end)
    if s[pos] == "{":
        depth = 1
        i = pos + 1
        while i < end and depth > 0:
            if s[i] == "\\" and i + 1 < end:
                i += 2
                continue
            if s[i] == "{":
                depth += 1
            elif s[i] == "}":
                depth -= 1
            i += 1
        g_end = (i - 1) if depth == 0 else i
        return (pos + 1, g_end, i)
    if s[pos] == "\\":
        i = pos + 1
        if i < end and not s[i].isalpha():
            return (pos, i + 1, i + 1)
        while i < end and s[i].isalpha():
            i += 1
        return (pos, i, i)
    return (pos, pos + 1, pos + 1)


def _read_optional_bracket(s: str, pos: int, end: int) -> tuple[int, int, int] | None:
    """Read an optional ``[...]`` argument at ``s[pos:end]`` if present."""
    i = pos
    while i < end and s[i].isspace():
        i += 1
    if i >= end or s[i] != "[":
        return None
    depth = 1
    j = i + 1
    while j < end and depth > 0:
        if s[j] == "\\" and j + 1 < end:
            j += 2
            continue
        if s[j] == "[":
            depth += 1
        elif s[j] == "]":
            depth -= 1
        j += 1
    if depth != 0:
        return None
    return (i + 1, j - 1, j)


def measure_katex_tex_em(tex: str, *, display: bool = False) -> tuple[float, float, float]:
    """Estimate rendered ``(width_em, ascent_em, descent_em)`` of ``tex`` in parent CSS font-size ``em`` units.

    Uses the exact glyph metric tables embedded in vendored ``katex.min.js.gz``
    (scaled by KaTeX's ``1.21em`` CSS multiplier) together with recursive TeX
    box layout for fractions, radicals, scripts, operators, delimiters, matrices,
    and Knuth inter-atom spacing.
    """
    if not tex or not tex.strip():
        return (0.0, 0.0, 0.0)
    fonts, symbols = _katex_metrics_tables()

    def _next_script_scale(sc: float) -> float:
        """Return script font scale (`0.70` for first-level scripts, `0.50` for nested scripts)."""
        return 0.70 if sc >= 0.99 else 0.50

    def _measure_delim_token(s: str, pos: int, end: int) -> tuple[float, int]:
        """Consume a single delimiter token after \\left, \\right, \\bigl, etc."""
        while pos < end and s[pos].isspace():
            pos += 1
        if pos >= end:
            return (0.0, end)
        if s[pos] == ".":
            return (0.0, pos + 1)
        if s[pos] == "\\":
            i = pos + 1
            if i < end and not s[i].isalpha():
                tok = s[pos : i + 1]
                pos_out = i + 1
            else:
                while i < end and s[i].isalpha():
                    i += 1
                tok = s[pos:i]
                pos_out = i
            if tok in ("\\{", "\\}", "\\lbrace", "\\rbrace"):
                return (0.50, pos_out)
            if tok in ("\\|", "\\Vert"):
                return (0.556, pos_out)
            if tok in ("\\langle", "\\rangle", "\\lfloor", "\\rfloor", "\\lceil", "\\rceil"):
                return (0.444, pos_out)
            if tok in symbols:
                fk, _, cp = symbols[tok]
                fn = "AMS-Regular" if fk == "ams" else "Main-Regular"
                w_d, _, _ = _lookup_katex_glyph(cp, fn, fonts)
                return (w_d, pos_out)
            return (0.45, pos_out)
        ch = s[pos]
        w_c, _, _ = _lookup_katex_glyph(ord(ch), "Main-Regular", fonts)
        return (w_c, pos + 1)

    def _measure_seq(
        s: str,
        pos: int,
        end: int,
        *,
        scale: float,
        is_disp: bool,
        font_ov: str | None = None,
        text_mode: bool = False,
        stop_on_right: bool = False,
        rec_depth: int = 0,
    ) -> tuple[tuple[float, float, float], int]:
        """Measure ``(width_em, ascent_em, descent_em)`` of TeX substring ``s[pos:end]``."""
        if rec_depth > 24:
            return ((0.5 * scale, 0.7 * scale, 0.1 * scale), end)

        # List of (group, width, ascent, descent) atoms before horizontal glue reduction
        atoms: list[tuple[str, float, float, float]] = []
        i = pos

        while i < end:
            ch = s[i]
            if ch.isspace():
                if text_mode:
                    atoms.append(("space", 0.33333 * scale, 0.0, 0.0))
                    while i < end and s[i].isspace():
                        i += 1
                else:
                    i += 1
                continue

            if ch == "{":
                gs, ge, nxt = _read_tex_group(s, i, end)
                (gw, gasc, gdesc), _ = _measure_seq(
                    s, gs, ge, scale=scale, is_disp=is_disp, font_ov=font_ov, text_mode=text_mode, rec_depth=rec_depth + 1
                )
                atom_grp, aw, aasc, adesc, limits_op = ("ord", gw, gasc, gdesc, False)
                i = nxt
            elif ch == "}":
                i += 1
                break
            elif ch in ("_", "^"):
                # Orphan script with empty base
                atom_grp, aw, aasc, adesc, limits_op = ("ord", 0.0, 0.0, 0.0, False)
            elif ch == "~":
                atoms.append(("space", 0.33333 * scale, 0.0, 0.0))
                i += 1
                continue
            elif ch == "&":
                atoms.append(("space", 0.5 * scale, 0.0, 0.0))
                i += 1
                continue
            elif ch == "\\":
                j = i + 1
                if j >= end:
                    break
                if not s[j].isalpha():
                    cmd_char = s[j]
                    i = j + 1
                    if cmd_char == "\\":
                        # Line break \\ inside inline/matrix expression
                        atoms.append(("space", 0.35 * scale, 0.0, 0.0))
                        continue
                    if cmd_char in _SPACE_CMD_EMS:
                        atoms.append(("space", _SPACE_CMD_EMS[cmd_char] * scale, 0.0, 0.0))
                        continue
                    tok = "\\" + cmd_char
                    if tok in ("\\{", "\\}"):
                        w_b, h_b, d_b = _lookup_katex_glyph(123 if cmd_char == "{" else 125, "Main-Regular", fonts)
                        grp_b = "open" if cmd_char == "{" else "close"
                        atom_grp, aw, aasc, adesc, limits_op = (grp_b, w_b * scale, h_b * scale, d_b * scale, False)
                    elif tok == "\\|":
                        w_v, h_v, d_v = _lookup_katex_glyph(8741, "Main-Regular", fonts)
                        atom_grp, aw, aasc, adesc, limits_op = ("ord", w_v * scale, h_v * scale, d_v * scale, False)
                    elif cmd_char in ("$", "%", "#", "&", "_"):
                        w_c, h_c, d_c = _lookup_katex_glyph(ord(cmd_char), "Main-Regular", fonts)
                        atom_grp, aw, aasc, adesc, limits_op = ("ord", w_c * scale, h_c * scale, d_c * scale, False)
                    else:
                        atom_grp, aw, aasc, adesc, limits_op = ("ord", 0.45 * scale, 0.69 * scale, 0.05 * scale, False)
                else:
                    while j < end and s[j].isalpha():
                        j += 1
                    if j < end and s[j] == "*" and s[i + 1 : j] == "operatorname":
                        j += 1
                    cmd = s[i + 1 : j]
                    i = j

                    if cmd == "right" and stop_on_right:
                        rw, i = _measure_delim_token(s, i, end)
                        atoms.append(("close", rw * scale, 0.75 * scale, 0.25 * scale))
                        break
                    if cmd == "right":
                        rw, i = _measure_delim_token(s, i, end)
                        atom_grp, aw, aasc, adesc, limits_op = ("close", rw * scale, 0.75 * scale, 0.25 * scale, False)
                    elif cmd == "left":
                        lw, i = _measure_delim_token(s, i, end)
                        (iw, iasc, idesc), i = _measure_seq(
                            s,
                            i,
                            end,
                            scale=scale,
                            is_disp=is_disp,
                            font_ov=font_ov,
                            text_mode=text_mode,
                            stop_on_right=True,
                            rec_depth=rec_depth + 1,
                        )
                        axis = 0.25 * scale
                        half_span = max(iasc - axis, idesc + axis, 0.50 * scale) + 0.06 * scale
                        delim_pad = (0.10 * scale) if lw > 0 else 0.0
                        atom_grp, aw, aasc, adesc, limits_op = (
                            "inner",
                            lw * scale + delim_pad + iw,
                            max(iasc, axis + half_span),
                            max(idesc, half_span - axis),
                            False,
                        )
                    elif cmd in _BIG_DELIM_CMDS:
                        mult = _BIG_DELIM_CMDS[cmd]
                        dw, i = _measure_delim_token(s, i, end)
                        axis = 0.25 * scale
                        half_s = 0.5 * mult * scale
                        grp_d = "open" if cmd.endswith("l") else ("close" if cmd.endswith("r") else "ord")
                        atom_grp, aw, aasc, adesc, limits_op = (
                            grp_d,
                            max(dw, 0.42) * scale,
                            axis + half_s,
                            half_s - axis,
                            False,
                        )
                    elif cmd in ("displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle"):
                        if cmd == "displaystyle":
                            is_disp, scale = True, 1.0
                        elif cmd == "textstyle":
                            is_disp, scale = False, 1.0
                        elif cmd == "scriptstyle":
                            is_disp, scale = False, 0.70
                        else:
                            is_disp, scale = False, 0.50
                        continue
                    elif cmd in ("limits", "nolimits", "relax", "noindent"):
                        continue
                    elif cmd in _SPACE_CMD_EMS:
                        atoms.append(("space", _SPACE_CMD_EMS[cmd] * scale, 0.0, 0.0))
                        continue
                    elif cmd in ("frac", "dfrac", "tfrac", "cfrac", "binom", "dbinom", "tbinom"):
                        is_bin_c = cmd.endswith("binom")
                        if cmd.startswith("d") or cmd == "cfrac":
                            c_sc, c_disp = 1.0, (cmd == "cfrac")
                        elif cmd.startswith("t"):
                            c_sc, c_disp = _next_script_scale(scale), False
                        else:
                            c_sc = 1.0 if is_disp else _next_script_scale(scale)
                            c_disp = False
                        ns, ne, i = _read_tex_group(s, i, end)
                        ds, de, i = _read_tex_group(s, i, end)
                        (nw, nasc, ndesc), _ = _measure_seq(s, ns, ne, scale=c_sc, is_disp=c_disp, rec_depth=rec_depth + 1)
                        (dw, dasc, ddesc), _ = _measure_seq(s, ds, de, scale=c_sc, is_disp=c_disp, rec_depth=rec_depth + 1)
                        side_pad = (0.86 if is_bin_c else 0.24) * scale
                        gap_half = (0.28 if (is_disp or cmd.startswith("d")) else 0.17) * scale
                        axis = 0.25 * scale
                        f_asc = axis + gap_half + nasc + ndesc
                        f_desc = max(0.32 * scale, (dasc + ddesc) + gap_half - axis)
                        atom_grp, aw, aasc, adesc, limits_op = ("inner", max(nw, dw) + side_pad, f_asc, f_desc, False)
                    elif cmd == "sqrt":
                        opt = _read_optional_bracket(s, i, end)
                        deg_w = 0.0
                        if opt is not None:
                            os_i, oe_i, i = opt
                            (deg_w, _, _), _ = _measure_seq(s, os_i, oe_i, scale=0.50, is_disp=False, rec_depth=rec_depth + 1)
                        bs, be, i = _read_tex_group(s, i, end)
                        (bw, basc, bdesc), _ = _measure_seq(s, bs, be, scale=scale, is_disp=is_disp, rec_depth=rec_depth + 1)
                        surd_w = (0.83334 if (basc + bdesc) <= 1.05 * scale else 1.0) * scale
                        deg_extra = max(0.0, deg_w - 0.45 * scale)
                        atom_grp, aw, aasc, adesc, limits_op = (
                            "ord",
                            deg_extra + surd_w + bw + 0.06 * scale,
                            basc + 0.22 * scale,
                            max(bdesc, 0.16 * scale),
                            False,
                        )
                    elif cmd in ("overset", "underset", "stackrel"):
                        as1, ae1, i = _read_tex_group(s, i, end)
                        as2, ae2, i = _read_tex_group(s, i, end)
                        sc_a = _next_script_scale(scale)
                        (w1, asc1, desc1), _ = _measure_seq(s, as1, ae1, scale=sc_a, is_disp=False, rec_depth=rec_depth + 1)
                        (w2, asc2, desc2), _ = _measure_seq(s, as2, ae2, scale=scale, is_disp=is_disp, rec_depth=rec_depth + 1)
                        if cmd == "underset":
                            o_asc = asc2
                            o_desc = desc2 + asc1 + desc1 + 0.12 * scale
                        else:
                            o_asc = asc2 + asc1 + desc1 + 0.12 * scale
                            o_desc = desc2
                        atom_grp, aw, aasc, adesc, limits_op = ("rel" if cmd == "stackrel" else "ord", max(w1, w2), o_asc, o_desc, False)
                    elif cmd in _FONT_SWITCH_MAP:
                        f_target, is_txt = _FONT_SWITCH_MAP[cmd]
                        gs, ge, i = _read_tex_group(s, i, end)
                        (gw, gasc, gdesc), _ = _measure_seq(
                            s,
                            gs,
                            ge,
                            scale=scale,
                            is_disp=is_disp,
                            font_ov=f_target,
                            text_mode=is_txt,
                            rec_depth=rec_depth + 1,
                        )
                        is_op_cmd = cmd.startswith("operatorname")
                        atom_grp = "op" if is_op_cmd else "ord"
                        atom_grp, aw, aasc, adesc, limits_op = (atom_grp, gw, gasc, gdesc, cmd == "operatorname*")
                    elif cmd in _ACCENT_CMDS or cmd == "underline":
                        gs, ge, i = _read_tex_group(s, i, end)
                        (gw, gasc, gdesc), _ = _measure_seq(
                            s, gs, ge, scale=scale, is_disp=is_disp, font_ov=font_ov, text_mode=text_mode, rec_depth=rec_depth + 1
                        )
                        if cmd == "underline":
                            atom_grp, aw, aasc, adesc, limits_op = ("ord", gw, gasc, gdesc + 0.18 * scale, False)
                        else:
                            min_aw = (0.55 * scale) if cmd.startswith("wide") else 0.0
                            atom_grp, aw, aasc, adesc, limits_op = ("ord", max(gw, min_aw), gasc + 0.20 * scale, gdesc, False)
                    elif cmd in ("color", "textcolor"):
                        _, _, i = _read_tex_group(s, i, end)
                        if cmd == "textcolor":
                            gs, ge, i = _read_tex_group(s, i, end)
                            (gw, gasc, gdesc), _ = _measure_seq(
                                s, gs, ge, scale=scale, is_disp=is_disp, font_ov=font_ov, text_mode=text_mode, rec_depth=rec_depth + 1
                            )
                            atom_grp, aw, aasc, adesc, limits_op = ("ord", gw, gasc, gdesc, False)
                        else:
                            continue
                    elif cmd == "begin":
                        es, ee, i = _read_tex_group(s, i, end)
                        env_name = s[es:ee].strip()
                        end_tag = f"\\end{{{env_name}}}"
                        end_idx = s.find(end_tag, i, end)
                        body_end = end_idx if end_idx >= 0 else end
                        body_str = s[i:body_end]
                        i = (end_idx + len(end_tag)) if end_idx >= 0 else end
                        rows_raw = re.split(r"\\\\", body_str)
                        col_max_w: list[float] = []
                        tot_env_h = 0.0
                        for r_str in rows_raw:
                            if not r_str.strip():
                                continue
                            cols_raw = r_str.split("&")
                            while len(col_max_w) < len(cols_raw):
                                col_max_w.append(0.0)
                            r_asc, r_desc = 0.5 * scale, 0.2 * scale
                            for c_idx, c_str in enumerate(cols_raw):
                                (cw_e, casc_e, cdesc_e), _ = _measure_seq(
                                    c_str, 0, len(c_str), scale=scale, is_disp=False, rec_depth=rec_depth + 1
                                )
                                col_max_w[c_idx] = max(col_max_w[c_idx], cw_e)
                                r_asc = max(r_asc, casc_e)
                                r_desc = max(r_desc, cdesc_e)
                            tot_env_h += r_asc + r_desc + 0.24 * scale
                        delim_w = (1.0 * scale) if any(k in env_name for k in ("pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix", "cases")) else 0.2 * scale
                        env_w = sum(col_max_w) + max(0, len(col_max_w) - 1) * 0.8 * scale + delim_w
                        axis = 0.25 * scale
                        half_e = max(0.5 * tot_env_h, 0.6 * scale)
                        atom_grp, aw, aasc, adesc, limits_op = ("inner", env_w, axis + half_e, half_e - axis, False)
                    elif cmd in _NAMED_MATH_OPS:
                        op_w = 0.0
                        op_asc = 0.0
                        op_desc = 0.0
                        for oc in cmd:
                            wc, hc, dc = _lookup_katex_glyph(ord(oc), "Main-Regular", fonts)
                            op_w += wc
                            op_asc = max(op_asc, hc)
                            op_desc = max(op_desc, dc)
                        atom_grp, aw, aasc, adesc, limits_op = (
                            "op",
                            op_w * scale,
                            op_asc * scale,
                            op_desc * scale,
                            cmd in _DISPLAY_LIMIT_OPS,
                        )
                    else:
                        tok = "\\" + cmd
                        if tok in symbols:
                            fk, gk, cp = symbols[tok]
                            is_op_sym = gk == "op"
                            if font_ov is not None:
                                fn = font_ov
                            elif fk == "ams":
                                fn = "AMS-Regular"
                            elif gk == "mathord":
                                fn = "Math-Italic"
                            else:
                                fn = "Main-Regular"
                            ws, hs, ds = _lookup_katex_glyph(cp, fn, fonts, is_display=is_disp, is_op=is_op_sym)
                            atom_grp, aw, aasc, adesc, limits_op = (
                                "ord" if gk == "mathord" else gk,
                                ws * scale,
                                hs * scale,
                                ds * scale,
                                cmd in _DISPLAY_LIMIT_OPS,
                            )
                        else:
                            # Unknown macro fallback (~1 symbol glyph)
                            atom_grp, aw, aasc, adesc, limits_op = ("ord", 0.60 * scale, 0.69 * scale, 0.08 * scale, False)
            else:
                # Single literal character
                i += 1
                if ch == "'":
                    atom_grp, aw, aasc, adesc, limits_op = ("ord", 0.278 * scale, 0.75 * scale, 0.0, False)
                elif font_ov is not None:
                    wc, hc, dc = _lookup_katex_glyph(ord(ch), font_ov, fonts)
                    atom_grp, aw, aasc, adesc, limits_op = ("ord", wc * scale, hc * scale, dc * scale, False)
                elif ch.isalpha():
                    wc, hc, dc = _lookup_katex_glyph(ord(ch), "Math-Italic", fonts)
                    atom_grp, aw, aasc, adesc, limits_op = ("ord", wc * scale, hc * scale, dc * scale, False)
                elif ch.isdigit() or ch == ".":
                    wc, hc, dc = _lookup_katex_glyph(ord(ch), "Main-Regular", fonts)
                    atom_grp, aw, aasc, adesc, limits_op = ("ord", wc * scale, hc * scale, dc * scale, False)
                elif ch in symbols:
                    fk, gk, cp = symbols[ch]
                    fn = "AMS-Regular" if fk == "ams" else "Main-Regular"
                    wc, hc, dc = _lookup_katex_glyph(cp, fn, fonts)
                    atom_grp, aw, aasc, adesc, limits_op = ("ord" if gk == "mathord" else gk, wc * scale, hc * scale, dc * scale, False)
                else:
                    wc, hc, dc = _lookup_katex_glyph(ord(ch), "Main-Regular", fonts)
                    atom_grp, aw, aasc, adesc, limits_op = ("ord", wc * scale, hc * scale, dc * scale, False)

            # Attach trailing primes ('), subscripts (_), and superscripts (^) to this atom
            has_sub = False
            has_sup = False
            sub_w = sub_asc = sub_desc = 0.0
            sup_w = sup_asc = sup_desc = 0.0
            sc_script = _next_script_scale(scale)

            while i < end:
                k = i
                while k < end and s[k].isspace():
                    k += 1
                if k >= end:
                    break
                if s[k] == "'":
                    n_pr = 0
                    while k < end and s[k] == "'":
                        n_pr += 1
                        k += 1
                    has_sup = True
                    sup_w += 0.278 * sc_script * n_pr
                    sup_asc = max(sup_asc, 0.69 * sc_script)
                    i = k
                elif s[k] == "_" and not has_sub:
                    has_sub = True
                    gs, ge, i = _read_tex_group(s, k + 1, end)
                    (sub_w, sub_asc, sub_desc), _ = _measure_seq(
                        s, gs, ge, scale=sc_script, is_disp=False, rec_depth=rec_depth + 1
                    )
                elif s[k] == "^" and not has_sup:
                    has_sup = True
                    gs, ge, i = _read_tex_group(s, k + 1, end)
                    (mw, masc, mdesc), _ = _measure_seq(
                        s, gs, ge, scale=sc_script, is_disp=False, rec_depth=rec_depth + 1
                    )
                    sup_w += mw
                    sup_asc = max(sup_asc, masc)
                    sup_desc = max(sup_desc, mdesc)
                else:
                    break

            if has_sub or has_sup:
                if limits_op and is_disp:
                    aw = max(aw, sub_w, sup_w)
                    if has_sup:
                        aasc += sup_asc + sup_desc + 0.14 * scale
                    if has_sub:
                        adesc += sub_asc + sub_desc + 0.14 * scale
                else:
                    aw += max(sub_w, sup_w) + 0.05 * scale
                    if has_sup:
                        sup_shift = max(0.41 * scale, aasc - 0.24 * scale + sup_desc)
                        aasc = max(aasc, sup_shift + sup_asc)
                    if has_sub:
                        sub_shift = max(0.16 * scale, adesc + 0.10 * scale + max(0.0, sub_asc - 0.36 * scale))
                        adesc = max(adesc, sub_shift + sub_desc)

            atoms.append((atom_grp, aw, aasc, adesc))

        if not atoms:
            return ((0.0, 0.0, 0.0), i)

        # Resolve unary binary operators ("bin" -> "ord") and sum widths + Knuth TeX inter-atom glue
        non_space_indices = [idx for idx, a in enumerate(atoms) if a[0] != "space"]
        last_ns = non_space_indices[-1] if non_space_indices else -1
        total_w = 0.0
        max_asc = 0.0
        max_desc = 0.0
        prev_grp: str | None = None
        for idx, (grp, w_a, asc_a, desc_a) in enumerate(atoms):
            if grp == "space":
                total_w += w_a
                continue
            eff_grp = grp
            if eff_grp == "bin" and (
                prev_grp in (None, "bin", "op", "rel", "open", "punct") or idx == last_ns
            ):
                eff_grp = "ord"
            total_w += _inter_atom_space_em(prev_grp, eff_grp, scale) + w_a
            if asc_a > max_asc:
                max_asc = asc_a
            if desc_a > max_desc:
                max_desc = desc_a
            prev_grp = eff_grp

        return ((max(0.0, total_w), max_asc, max_desc), i)

    (w_k, asc_k, desc_k), _ = _measure_seq(tex, 0, len(tex), scale=1.0, is_disp=display)
    return (w_k * _KATEX_CSS_EM, asc_k * _KATEX_CSS_EM, desc_k * _KATEX_CSS_EM)


def measure_mixed_line_metrics(
    text: str,
    size: float,
    plain_width_fn: Callable[[str], float],
) -> tuple[float, float, float]:
    """Return ``(width_px, ascent_px, descent_px)`` for a single line mixing plain text and KaTeX math."""
    sz = float(size)
    if not text:
        return (0.0, 0.80 * sz, 0.22 * sz)
    if "$" not in text and "\\(" not in text and "\\[" not in text:
        return (float(plain_width_fn(text)), 0.80 * sz, 0.22 * sz)
    segments, has_m = split_math_tokens(text)
    if not has_m:
        plain = "".join(seg.text for seg in segments) if "\\$" in text else text
        return (float(plain_width_fn(plain)), 0.80 * sz, 0.22 * sz)

    tot_w = 0.0
    max_asc = 0.80 * sz
    max_desc = 0.22 * sz
    for seg in segments:
        if not seg.is_math:
            if seg.text:
                tot_w += float(plain_width_fn(seg.text))
            continue
        w_em, asc_em, desc_em = measure_katex_tex_em(seg.text, display=seg.display)
        # 3% horizontal cushion absorbs minor kerning/rounding differences across browsers
        tot_w += w_em * sz * 1.03
        max_asc = max(max_asc, asc_em * sz)
        max_desc = max(max_desc, desc_em * sz)
    return (tot_w, max_asc, max_desc)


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


# --------------------------------------------------------------------------- #
# Inline Markdown (**bold**, *italic*, `code`) + currency-safe KaTeX formatting
# --------------------------------------------------------------------------- #

def _find_closing_backticks(s: str, start: int, bt_len: int) -> int:
    """Find a matching run of exactly ``bt_len`` backticks in ``s[start:]`` before any ``\\n\\n`` break."""
    n = len(s)
    target = "`" * bt_len
    pos = start
    while pos < n:
        idx = s.find(target, pos)
        if idx < 0:
            return -1
        span = s[start:idx]
        if "\n\n" in span or "\r\n\r\n" in span:
            return -1
        before_ok = idx == start or s[idx - 1] != "`"
        after_end = idx + bt_len
        after_ok = after_end >= n or s[after_end] != "`"
        if before_ok and after_ok:
            return idx
        # Skip past the entire oversized backtick run so we never match a suffix of it.
        k = idx
        while k < n and s[k] == "`":
            k += 1
        pos = k
    return -1


def _extract_inline_atoms(
    text: str,
    *,
    enable_math: bool = True,
    enable_markdown: bool = True,
) -> tuple[str, str, list[tuple[Literal["code", "math"], str, bool]]]:
    """Extract inline `` `code` `` and currency-safe KaTeX math spans in a single left-to-right pass.

    Returns ``(skeleton, sentinel_prefix, atoms)`` where each extracted span in
    ``atoms`` is replaced in ``skeleton`` by ``f"{sentinel_prefix}{idx}\\x02"`` so
    outer ``**bold**`` / ``*italic*`` emphasis can wrap cleanly across inline code
    and inline math tokens without parsing characters inside them.
    """
    sentinel = "\x01SF"
    while sentinel in text:
        sentinel += "_"

    atoms: list[tuple[Literal["code", "math"], str, bool]] = []
    buf: list[str] = []
    i = 0
    n = len(text)

    def push_atom(kind: Literal["code", "math"], body: str, disp: bool = False) -> None:
        """Register an extracted code or math atom and emit its sentinel into ``buf``."""
        idx = len(atoms)
        atoms.append((kind, body, disp))
        buf.append(f"{sentinel}{idx}\x02")

    while i < n:
        ch = text[i]

        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            if enable_markdown and nxt == "`":
                buf.append("`")
                i += 2
                continue
            if enable_markdown and nxt == "*":
                buf.append("\\*")
                i += 2
                continue
            if enable_math:
                if nxt == "$":
                    buf.append("$")
                    i += 2
                    continue
                if nxt in ("(", "["):
                    close_tok = "\\)" if nxt == "(" else "\\]"
                    end_p = _find_unescaped(text, close_tok, i + 2)
                    if end_p >= 0:
                        inner_p = text[i + 2 : end_p].strip()
                        if inner_p:
                            push_atom("math", inner_p, nxt == "[")
                            i = end_p + 2
                            continue

        if enable_markdown and ch == "`":
            k = i
            while k < n and text[k] == "`":
                k += 1
            bt_len = k - i
            close_bt = _find_closing_backticks(text, k, bt_len)
            if close_bt >= 0:
                inner_c = text[k:close_bt]
                if len(inner_c) >= 2 and inner_c[0] == " " and inner_c[-1] == " " and inner_c.strip():
                    inner_c = inner_c[1:-1]
                push_atom("code", inner_c, False)
                i = close_bt + bt_len
                continue
            buf.append("`" * bt_len)
            i = k
            continue

        if enable_math and ch == "$":
            if i + 1 < n and text[i + 1] == "$":
                end_d = _find_unescaped(text, "$$", i + 2)
                if end_d >= 0:
                    inner_d = text[i + 2 : end_d].strip()
                    if inner_d:
                        push_atom("math", inner_d, True)
                        i = end_d + 2
                        continue
                buf.append("$$")
                i += 2
                continue

            prev_ch = text[i - 1] if i > 0 else ""
            if not prev_ch.isalnum():
                m_curr = _DEFINITE_CURRENCY_RE.match(text, i)
                if m_curr is not None:
                    buf.append(m_curr.group(0))
                    i = m_curr.end()
                    continue
            can_open = (
                i + 1 < n
                and not text[i + 1].isspace()
                and text[i + 1] != "$"
                and not prev_ch.isalnum()
            )
            if can_open:
                search_from = i + 2
                matched_end = -1
                while search_from < n:
                    cand = _find_unescaped(text, "$", search_from)
                    if cand < 0:
                        break
                    if "\n\n" in text[i + 1 : cand]:
                        break
                    if _is_valid_inline_dollar_close(text, i, cand):
                        matched_end = cand
                        break
                    before_cand = text[cand - 1] if cand > 0 else " "
                    if cand + 1 < n and (
                        text[cand + 1].isdigit()
                        or text[cand + 1] == "$"
                        or ((before_cand.isspace() or before_cand in "([{") and not text[cand + 1].isspace())
                    ):
                        break
                    search_from = cand + 1
                if matched_end >= 0:
                    inner_m = text[i + 1 : matched_end].strip()
                    if inner_m:
                        push_atom("math", inner_m, False)
                        i = matched_end + 1
                        continue

        buf.append(ch)
        i += 1

    return "".join(buf), sentinel, atoms


def _find_emphasis_close(s: str, start: int, d_len: int) -> int:
    """Find a right-flanking closing ``'*' * d_len`` in ``s[start:]`` before ``\\n\\n``."""
    delim = "*" * d_len
    n = len(s)
    pos = start
    while pos < n:
        idx = s.find(delim, pos)
        if idx < 0:
            return -1
        span = s[start:idx]
        if "\n\n" in span or "\r\n\r\n" in span:
            return -1
        bs = 0
        k = idx - 1
        while k >= 0 and s[k] == "\\":
            bs += 1
            k -= 1
        if bs % 2 == 1:
            pos = idx + 1
            continue
        if idx <= start or s[idx - 1].isspace() or s[idx - 1] == "*":
            pos = idx + 1
            continue
        after_idx = idx + d_len
        if d_len == 1 and after_idx < n and (s[after_idx] == "*" or s[after_idx].isalnum()):
            pos = idx + 1
            continue
        return idx
    return -1


def _format_inline_emphasis(
    s: str,
    leaf_formatter: Callable[[str], str],
    *,
    strip_only: bool = False,
) -> str:
    """Format ``***bold-italic***``, ``**bold**``, and ``*italic*`` spans while avoiding arithmetic ``*``."""
    if not s or "*" not in s:
        return leaf_formatter(s) if s else ""
    out: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(s)

    def flush() -> None:
        """Format and flush accumulated literal characters in ``buf``."""
        if buf:
            out.append(leaf_formatter("".join(buf)))
            buf.clear()

    while i < n:
        if s[i] == "\\" and i + 1 < n and s[i + 1] == "*":
            buf.append("*")
            i += 2
            continue
        if s[i] == "*":
            k = i
            while k < n and s[k] == "*":
                k += 1
            run_len = k - i
            can_open = run_len in (1, 2, 3) and k < n and not s[k].isspace()
            if can_open and run_len == 1 and i > 0 and s[i - 1].isalnum():
                can_open = False
            if can_open:
                close_idx = _find_emphasis_close(s, k, run_len)
                if close_idx >= 0:
                    flush()
                    inner = _format_inline_emphasis(s[k:close_idx], leaf_formatter, strip_only=strip_only)
                    if strip_only:
                        out.append(inner)
                    elif run_len == 3:
                        out.append(f"<strong><em>{inner}</em></strong>")
                    elif run_len == 2:
                        out.append(f"<strong>{inner}</strong>")
                    else:
                        out.append(f"<em>{inner}</em>")
                    i = close_idx + run_len
                    continue
            buf.append("*" * run_len)
            i = k
            continue
        buf.append(s[i])
        i += 1

    flush()
    return "".join(out)


def format_markdown_html_segments(
    text: str,
    plain_formatter: Callable[[str], str],
    *,
    enable_math: bool = True,
    enable_markdown: bool = True,
    tex_sink: list[str] | None = None,
    xhtml: bool = False,
) -> str:
    """Format ``text`` with optional inline Markdown (``**bold**``, ``*italic*``, `` `code` ``) and KaTeX math."""
    if not text:
        return ""
    if not enable_markdown:
        return format_html_segments(
            text,
            plain_formatter,
            enable_math=enable_math,
            tex_sink=tex_sink,
            xhtml=xhtml,
        )
    skeleton, sentinel, atoms = _extract_inline_atoms(
        text,
        enable_math=enable_math,
        enable_markdown=True,
    )
    rendered = _format_inline_emphasis(skeleton, plain_formatter, strip_only=False)
    if not atoms:
        return rendered

    esc_attr: Callable[[str], str] = (
        (lambda v: xml_escape(v, {'"': "&quot;"})) if xhtml else (lambda v: html.escape(v, quote=True))
    )
    esc_body: Callable[[str], str] = xml_escape if xhtml else html.escape

    for idx, (kind, body, is_disp) in enumerate(atoms):
        token = f"{sentinel}{idx}\x02"
        if kind == "code":
            repl = f'<code class="sf-code">{esc_body(body)}</code>'
        else:
            if tex_sink is not None:
                tex_sink.append(body)
            attr_tex = esc_attr(body)
            fallback = esc_body(f"$${body}$$" if is_disp else f"${body}$")
            if is_disp:
                repl = f'<span class="sf-math sf-math-disp" data-sf-display="1" data-sf-tex="{attr_tex}">{fallback}</span>'
            else:
                repl = f'<span class="sf-math" data-sf-tex="{attr_tex}">{fallback}</span>'
        rendered = rendered.replace(token, repl)
    return rendered


def strip_inline_code_spans(text: str, *, enable_math: bool = True) -> str:
    """Remove backtick `` `code` `` spans from ``text`` so code literals are not scanned for ``{cite:...}``."""
    if not text or "`" not in text:
        return text
    skeleton, sentinel, atoms = _extract_inline_atoms(text, enable_math=enable_math, enable_markdown=True)
    for idx, (kind, body, is_disp) in enumerate(atoms):
        token = f"{sentinel}{idx}\x02"
        repl = "" if kind == "code" else (f"$${body}$$" if is_disp else f"${body}$")
        skeleton = skeleton.replace(token, repl)
    return skeleton


def strip_inline_markdown(text: str, *, enable_math: bool = True, approx_math: bool = False) -> str:
    """Strip inline Markdown ``**``, ``*``, and `` ` `` delimiters from ``text`` for plain titles and TOC labels."""
    if not text:
        return ""
    skeleton, sentinel, atoms = _extract_inline_atoms(text, enable_math=enable_math, enable_markdown=True)
    stripped = _format_inline_emphasis(skeleton, lambda leaf: leaf, strip_only=True)
    for idx, (kind, body, is_disp) in enumerate(atoms):
        token = f"{sentinel}{idx}\x02"
        if kind == "code":
            repl = body
        elif approx_math:
            repl = _approx_tex_to_plain(body)
        else:
            repl = f"$${body}$$" if is_disp else f"${body}$"
        stripped = stripped.replace(token, repl)
    return stripped


# --------------------------------------------------------------------------- #
# HTML-only SVG <text> -> XHTML <foreignObject> KaTeX upgrader
# --------------------------------------------------------------------------- #

_FO_BLOCK_RE = re.compile(r"<foreignObject\b[^>]*>.*?</foreignObject>", re.DOTALL | re.IGNORECASE)
_SVG_TEXT_EL_RE = re.compile(r"<text\b([^>]*)>(.*?)</text>", re.DOTALL)
_SVG_ATTR_RE = re.compile(r'([A-Za-z_:][A-Za-z0-9_.:-]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
_TSPAN_EL_RE = re.compile(r"<tspan\b([^>]*)>(.*?)</tspan>", re.DOTALL)
_TRANSLATE_RE = re.compile(r"translate\(\s*([-+0-9.eE]+)(?:[\s,]+([-+0-9.eE]+))?\s*\)")
_ROTATE_RE = re.compile(r"rotate\(\s*([-+0-9.eE]+)(?:[\s,]+([-+0-9.eE]+)[\s,]+([-+0-9.eE]+))?\s*\)")


def _parse_xml_attrs(attr_text: str) -> dict[str, str]:
    """Parse XML attributes into a ``{name: unescaped_value}`` mapping."""
    out: dict[str, str] = {}
    for m in _SVG_ATTR_RE.finditer(attr_text):
        val = m.group(2) if m.group(2) is not None else (m.group(3) or "")
        out[m.group(1)] = html.unescape(val)
    return out


def _halo_css_for_color(halo_col: str) -> str:
    """Build subtle CSS knockout halo declarations for an edge or contour label over strokes."""
    col = halo_col.strip()
    if not col or col.lower() == "none":
        return ""
    safe_c = xml_escape(col, {'"': "&quot;"})
    bg_rgba = ""
    low = col.lower()
    if low in ("white", "#fff", "#ffffff"):
        bg_rgba = "rgba(255,255,255,0.86)"
    elif low in ("black", "#000", "#000000"):
        bg_rgba = "rgba(0,0,0,0.82)"
    elif low.startswith("#") and len(low) in (4, 7):
        try:
            if len(low) == 4:
                r, g, b = int(low[1] * 2, 16), int(low[2] * 2, 16), int(low[3] * 2, 16)
            else:
                r, g, b = int(low[1:3], 16), int(low[3:5], 16), int(low[5:7], 16)
            bg_rgba = f"rgba({r},{g},{b},0.86)"
        except ValueError:
            bg_rgba = ""
    shadow = (
        f"text-shadow:-1.2px -1.2px 0 {safe_c},1.2px -1.2px 0 {safe_c},"
        f"-1.2px 1.2px 0 {safe_c},1.2px 1.2px 0 {safe_c},0 0 3.5px {safe_c},0 0 3.5px {safe_c};"
    )
    if bg_rgba:
        return f"{shadow}background-color:{bg_rgba};border-radius:3px;padding:0 2.5px;"
    return shadow


def _format_inline_svg_fragment_xhtml(
    raw_xml: str,
    *,
    tex_sink: list[str] | None = None,
) -> tuple[str, str]:
    """Convert an SVG text/inline-tspan fragment into ``(plain_text, xhtml_with_katex)``."""
    if "<tspan" not in raw_xml:
        plain = html.unescape(re.sub(r"<[^>]+>", "", raw_xml))
        xhtml_out = format_html_segments(plain, xml_escape, enable_math=True, tex_sink=tex_sink, xhtml=True)
        return plain, xhtml_out

    plain_parts: list[str] = []
    xhtml_parts: list[str] = []
    pos = 0
    for m in _TSPAN_EL_RE.finditer(raw_xml):
        if m.start() > pos:
            chunk = html.unescape(re.sub(r"<[^>]+>", "", raw_xml[pos : m.start()]))
            if chunk:
                plain_parts.append(chunk)
                xhtml_parts.append(
                    format_html_segments(chunk, xml_escape, enable_math=True, tex_sink=tex_sink, xhtml=True)
                )
        t_attrs = _parse_xml_attrs(m.group(1))
        t_plain = html.unescape(re.sub(r"<[^>]+>", "", m.group(2)))
        plain_parts.append(t_plain)
        t_inner = format_html_segments(t_plain, xml_escape, enable_math=True, tex_sink=tex_sink, xhtml=True)
        span_attrs: list[str] = []
        styles: list[str] = []
        if "class" in t_attrs:
            span_attrs.append(f'class="{xml_escape(t_attrs["class"], {chr(34): "&quot;"})}"')
        for k, v in t_attrs.items():
            if k.startswith("data-sf-"):
                span_attrs.append(f'{k}="{xml_escape(v, {chr(34): "&quot;"})}"')
        if t_attrs.get("font-weight"):
            styles.append(f'font-weight:{xml_escape(t_attrs["font-weight"], {chr(34): "&quot;"})}')
        if t_attrs.get("font-style"):
            styles.append(f'font-style:{xml_escape(t_attrs["font-style"], {chr(34): "&quot;"})}')
        if t_attrs.get("fill"):
            styles.append(f'color:{xml_escape(t_attrs["fill"], {chr(34): "&quot;"})}')
        if styles:
            span_attrs.append(f'style="{";".join(styles)}"')
        attr_s = (" " + " ".join(span_attrs)) if span_attrs else ""
        xhtml_parts.append(f"<span{attr_s}>{t_inner}</span>")
        pos = m.end()
    if pos < len(raw_xml):
        tail = html.unescape(re.sub(r"<[^>]+>", "", raw_xml[pos:]))
        if tail:
            plain_parts.append(tail)
            xhtml_parts.append(
                format_html_segments(tail, xml_escape, enable_math=True, tex_sink=tex_sink, xhtml=True)
            )
    return "".join(plain_parts), "".join(xhtml_parts)


def upgrade_svg_math_text(svg: str, *, tex_sink: list[str] | None = None) -> str:
    """Upgrade SVG ``<text>`` elements containing KaTeX math into XHTML ``<foreignObject>`` blocks.

    Called exclusively when serializing SVGs for browser-rendered :class:`HtmlReport`
    and :class:`Presentation` HTML documents so standalone ``.toSvg()`` / ``.save()`` /
    Inkscape PDF & PNG exports remain 100% pure vector SVG. Plain and currency-only
    ``<text>`` elements are left untouched as native SVG ``<text>``.
    """
    if not svg or ("$" not in svg and "\\(" not in svg and "\\[" not in svg):
        return svg

    def _upgrade_text_match(match: re.Match[str]) -> str:
        """Convert one SVG ``<text>`` element containing math tokens into a ``<foreignObject>`` block."""
        raw_attrs, raw_inner = match.group(1), match.group(2)
        if "$" not in raw_inner and "\\(" not in raw_inner and "\\[" not in raw_inner:
            return match.group(0)

        attrs = _parse_xml_attrs(raw_attrs)
        tspans = list(_TSPAN_EL_RE.finditer(raw_inner))
        has_block_tspans = bool(tspans) and all("dy" in _parse_xml_attrs(ts.group(1)) for ts in tspans)

        # Parse geometry: either transform="translate(tx ty) rotate(rot)" or x="tx" y="ty"
        tx, ty, rot = 0.0, 0.0, 0.0
        tf_str = attrs.get("transform", "")
        m_tr = _TRANSLATE_RE.search(tf_str)
        if m_tr:
            tx = float(m_tr.group(1))
            ty = float(m_tr.group(2)) if m_tr.group(2) is not None else 0.0
            m_rot = _ROTATE_RE.search(tf_str)
            if m_rot:
                rot = float(m_rot.group(1))
        else:
            tx = float(attrs.get("x", "0") or 0.0)
            ty = float(attrs.get("y", "0") or 0.0)
            m_rot = _ROTATE_RE.search(tf_str)
            if m_rot:
                rot = float(m_rot.group(1))
                if m_rot.group(2) is not None and m_rot.group(3) is not None:
                    rcx, rcy = float(m_rot.group(2)), float(m_rot.group(3))
                    if abs(rcx - tx) > 0.5 or abs(rcy - ty) > 0.5:
                        return match.group(0)

        try:
            sz = float(re.sub(r"[A-Za-z%]+$", "", attrs.get("font-size", "16").strip()) or 16.0)
        except ValueError:
            sz = 16.0

        fam_raw = attrs.get("font-family", "sans-serif").replace('"', "'")
        fam_esc = xml_escape(fam_raw, {'"': "&quot;"})
        fill_col = xml_escape(attrs.get("fill", "#0f172a"), {'"': "&quot;"})
        wt_esc = xml_escape(attrs.get("font-weight", "400"), {'"': "&quot;"})
        fst_esc = xml_escape(attrs.get("font-style", "normal"), {'"': "&quot;"})
        anchor = attrs.get("text-anchor", "start").strip().lower()
        dom_base = attrs.get("dominant-baseline", "auto").strip().lower()

        halo_css = ""
        if attrs.get("stroke") and attrs.get("stroke", "").lower() != "none" and (
            "paint-order" in attrs or "paint-order" in attrs.get("style", "")
        ):
            halo_css = _halo_css_for_color(attrs["stroke"])

        # Preserve group-level attributes (data-sf-s, opacity, class)
        g_extra: list[str] = ['class="sf-fo-math-g"']
        if "data-sf-s" in attrs:
            g_extra.append(f'data-sf-s="{xml_escape(attrs["data-sf-s"], {chr(34): "&quot;"})}"')
        op_val = attrs.get("opacity") or attrs.get("fill-opacity")
        if op_val and op_val != "1":
            g_extra.append(f'opacity="{xml_escape(op_val, {chr(34): "&quot;"})}"')

        rot_part = f" rotate({rot:.2f})" if abs(rot) > 1e-4 else ""
        g_tf = f'transform="translate({tx:.2f} {ty:.2f}){rot_part}"'

        just_h = "flex-start" if anchor == "start" else ("flex-end" if anchor == "end" else "center")
        t_align = "left" if anchor == "start" else ("right" if anchor == "end" else "center")

        # Pattern 1: Plot / Figure legend column rows (preserve exact row_h alignment & data-sf-leg-txt)
        is_leg_single = ("data-sf-leg-txt" in attrs) or ("data-sf-fleg-txt" in attrs)
        is_leg_multi = has_block_tspans and any(
            ("data-sf-leg-txt" in _parse_xml_attrs(ts.group(1)))
            or ("data-sf-fleg-txt" in _parse_xml_attrs(ts.group(1)))
            for ts in tspans
        )
        if is_leg_single or is_leg_multi:
            leg_rows: list[tuple[str, str, str, float]] = []
            default_rh = 1.48 * sz
            if is_leg_multi:
                if len(tspans) >= 2:
                    dy1 = _parse_xml_attrs(tspans[1].group(1)).get("dy", "1.48em")
                    try:
                        default_rh = float(dy1.replace("em", "").strip()) * sz
                    except ValueError:
                        default_rh = 1.48 * sz
                for ts in tspans:
                    ta = _parse_xml_attrs(ts.group(1))
                    l_attr = ""
                    if "data-sf-leg-txt" in ta:
                        l_attr = f' data-sf-leg-txt="{xml_escape(ta["data-sf-leg-txt"], {chr(34): "&quot;"})}"'
                    elif "data-sf-fleg-txt" in ta:
                        l_attr = f' data-sf-fleg-txt="{xml_escape(ta["data-sf-fleg-txt"], {chr(34): "&quot;"})}"'
                    try:
                        rh_i = float(ta["data-sf-rh"]) if "data-sf-rh" in ta else default_rh
                    except ValueError:
                        rh_i = default_rh
                    p_txt, xh_txt = _format_inline_svg_fragment_xhtml(ts.group(2), tex_sink=None)
                    leg_rows.append((p_txt, xh_txt, l_attr, rh_i))
            else:
                l_attr = ""
                if "data-sf-leg-txt" in attrs:
                    l_attr = f' data-sf-leg-txt="{xml_escape(attrs["data-sf-leg-txt"], {chr(34): "&quot;"})}"'
                elif "data-sf-fleg-txt" in attrs:
                    l_attr = f' data-sf-fleg-txt="{xml_escape(attrs["data-sf-fleg-txt"], {chr(34): "&quot;"})}"'
                try:
                    rh_0 = float(attrs["data-sf-rh"]) if "data-sf-rh" in attrs else default_rh
                except ValueError:
                    rh_0 = default_rh
                body_src = tspans[0].group(2) if (has_block_tspans and len(tspans) == 1) else raw_inner
                p_txt, _ = _format_inline_svg_fragment_xhtml(body_src, tex_sink=None)
                leg_rows.append((p_txt, "", l_attr, rh_0))

            if not any(has_math_tokens(r[0]) for r in leg_rows):
                return match.group(0)

            # Re-run with real tex_sink now that math presence is confirmed
            row_divs: list[str] = []
            max_w_est = 160.0
            if is_leg_multi:
                for ts, (_, _, l_attr, rh_i) in zip(tspans, leg_rows):
                    p_txt, xh_txt = _format_inline_svg_fragment_xhtml(ts.group(2), tex_sink=tex_sink)
                    w_est_i, _, _ = measure_mixed_line_metrics(p_txt, sz, lambda s: len(s) * 0.62 * sz)
                    max_w_est = max(max_w_est, w_est_i)
                    row_divs.append(
                        f'<div{l_attr} style="height:{rh_i:.2f}px;display:flex;align-items:center;'
                        f'justify-content:{just_h};white-space:nowrap;"><span>{xh_txt}</span></div>'
                    )
            else:
                body_src = tspans[0].group(2) if (has_block_tspans and len(tspans) == 1) else raw_inner
                p_txt, xh_txt = _format_inline_svg_fragment_xhtml(body_src, tex_sink=tex_sink)
                w_est_0, _, _ = measure_mixed_line_metrics(p_txt, sz, lambda s: len(s) * 0.62 * sz)
                max_w_est = max(max_w_est, w_est_0)
                l_attr, rh_0 = leg_rows[0][2], leg_rows[0][3]
                row_divs.append(
                    f'<div{l_attr} style="height:{rh_0:.2f}px;display:flex;align-items:center;'
                    f'justify-content:{just_h};white-space:nowrap;"><span>{xh_txt}</span></div>'
                )

            fo_w = max(240.0, max_w_est * 1.35 + 48.0)
            fo_h = max(default_rh, sum(r[3] for r in leg_rows))
            fo_x = 0.0 if anchor == "start" else (-fo_w if anchor == "end" else -0.5 * fo_w)
            fo_y = -0.5 * leg_rows[0][3]
            return (
                f'<g {" ".join(g_extra)} {g_tf}>'
                f'<foreignObject x="{fo_x:.2f}" y="{fo_y:.2f}" width="{fo_w:.2f}" height="{fo_h:.2f}" '
                f'pointer-events="none" style="overflow:visible;">'
                f'<div xmlns="http://www.w3.org/1999/xhtml" class="sf-fo-math" '
                f'style="font-family:{fam_esc};font-size:{sz:.2f}px;font-weight:{wt_esc};font-style:{fst_esc};'
                f'color:{fill_col};line-height:1.15;text-align:{t_align};">'
                f'{"".join(row_divs)}</div></foreignObject></g>'
            )

        # Pattern 2: Multi-line <text> with block <tspan dy="..."> lines
        if has_block_tspans:
            raw_bodies = [ts.group(2) for ts in tspans]
            plain_probe = [html.unescape(re.sub(r"<[^>]+>", "", b)) for b in raw_bodies]
            if not any(has_math_tokens(p_ln) for p_ln in plain_probe):
                return match.group(0)

            dy0_str = _parse_xml_attrs(tspans[0].group(1)).get("dy", "0em")
            try:
                first_dy_em = float(dy0_str.replace("em", "").strip())
            except ValueError:
                first_dy_em = 0.0
            lh = 1.2
            if len(tspans) >= 2:
                dy1_str = _parse_xml_attrs(tspans[1].group(1)).get("dy", "1.2em")
                try:
                    lh = max(1.0, float(dy1_str.replace("em", "").strip()))
                except ValueError:
                    lh = 1.2

            line_divs: list[str] = []
            max_chars = 8
            tall_cnt = 0
            for b in raw_bodies:
                p_ln, xh_ln = _format_inline_svg_fragment_xhtml(b, tex_sink=tex_sink)
                max_chars = max(max_chars, len(approx_math_plain_text(p_ln)))
                if has_tall_math(p_ln):
                    tall_cnt += 1
                line_divs.append(f'<div style="white-space:nowrap;{halo_css}">{xh_ln}</div>')

            n_ln = len(line_divs)
            eff_lh = max(lh, 1.26)
            est_h = n_ln * eff_lh * sz + tall_cnt * 0.85 * sz
            fo_w = max(260.0, (max_chars * 0.9 + 8.0) * sz)
            fo_h = max(120.0, 2.6 * est_h + 24.0)
            fo_x = 0.0 if anchor == "start" else (-fo_w if anchor == "end" else -0.5 * fo_w)

            if dom_base == "hanging" and abs(first_dy_em) < 0.08:
                align_v = "flex-start"
                fo_y = 0.0
            elif dom_base in ("auto", "text-top") and first_dy_em <= -(n_ln - 1) * lh * 0.85:
                align_v = "flex-end"
                fo_y = -fo_h + 0.22 * sz
            else:
                align_v = "center"
                center_shift_em = first_dy_em + 0.5 * (n_ln - 1) * lh
                fo_y = -0.5 * fo_h + center_shift_em * sz

            return (
                f'<g {" ".join(g_extra)} {g_tf}>'
                f'<foreignObject x="{fo_x:.2f}" y="{fo_y:.2f}" width="{fo_w:.2f}" height="{fo_h:.2f}" '
                f'pointer-events="none" style="overflow:visible;">'
                f'<div xmlns="http://www.w3.org/1999/xhtml" class="sf-fo-math" '
                f'style="display:flex;flex-direction:column;justify-content:{align_v};align-items:{just_h};'
                f'width:100%;height:100%;font-family:{fam_esc};font-size:{sz:.2f}px;font-weight:{wt_esc};'
                f'font-style:{fst_esc};line-height:{eff_lh:.2f};color:{fill_col};text-align:{t_align};">'
                f'{"".join(line_divs)}</div></foreignObject></g>'
            )

        # Pattern 3: Single-line <text> (including caption lines with inline <tspan font-weight="bold">)
        plain_probe_s = html.unescape(re.sub(r"<[^>]+>", "", raw_inner))
        if not has_math_tokens(plain_probe_s):
            return match.group(0)

        p_txt, xh_txt = _format_inline_svg_fragment_xhtml(raw_inner, tex_sink=tex_sink)
        max_chars = max(8, len(approx_math_plain_text(p_txt)))
        is_tall = has_tall_math(p_txt)
        est_h = (2.1 if is_tall else 1.3) * sz
        fo_w = max(260.0, (max_chars * 0.9 + 8.0) * sz)
        fo_h = max(96.0, 2.8 * est_h + 20.0)
        fo_x = 0.0 if anchor == "start" else (-fo_w if anchor == "end" else -0.5 * fo_w)

        if dom_base in ("middle", "central"):
            align_v = "center"
            fo_y = -0.5 * fo_h
        elif dom_base == "hanging":
            align_v = "flex-start"
            fo_y = 0.0
        else:
            align_v = "flex-end"
            fo_y = -fo_h + 0.22 * sz

        return (
            f'<g {" ".join(g_extra)} {g_tf}>'
            f'<foreignObject x="{fo_x:.2f}" y="{fo_y:.2f}" width="{fo_w:.2f}" height="{fo_h:.2f}" '
            f'pointer-events="none" style="overflow:visible;">'
            f'<div xmlns="http://www.w3.org/1999/xhtml" class="sf-fo-math" '
            f'style="display:flex;align-items:{align_v};justify-content:{just_h};'
            f'width:100%;height:100%;font-family:{fam_esc};font-size:{sz:.2f}px;font-weight:{wt_esc};'
            f'font-style:{fst_esc};line-height:1.22;color:{fill_col};text-align:{t_align};">'
            f'<span style="white-space:nowrap;{halo_css}">{xh_txt}</span></div></foreignObject></g>'
        )

    # Preserve existing <foreignObject> blocks untouched; upgrade math <text> outside them
    out_chunks: list[str] = []
    cursor = 0
    for fo_m in _FO_BLOCK_RE.finditer(svg):
        if fo_m.start() > cursor:
            out_chunks.append(_SVG_TEXT_EL_RE.sub(_upgrade_text_match, svg[cursor : fo_m.start()]))
        out_chunks.append(fo_m.group(0))
        cursor = fo_m.end()
    if cursor < len(svg):
        out_chunks.append(_SVG_TEXT_EL_RE.sub(_upgrade_text_match, svg[cursor:]))
    return "".join(out_chunks)
