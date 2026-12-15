"""Font registry and pure-Python font-aware text measurement helpers.

Every font known to svgflow has two faces of the same coin:

* a CSS ``font-family`` string that is written into the SVG (what is *drawn*);
* a font file (``.ttf``/``.otf``/``.ttc``/``.woff``) or built-in Base-14 metric
  table used to compute glyph advances (what is *measured*).

Keeping both in one registry makes layout computations (legend sizes, word
wrapping, ``textLength``) use consistent font metrics without external font
rendering libraries. Built-in CSS fallback fonts and viewer font substitution
can still change the rendered appearance.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
import base64
import hashlib
import os
import re
import struct
from typing import Any, Callable, Iterable, TypeAlias
import zlib

from ._base14_metrics import BASE14_ALIASES, BASE14_FACES, base14_width

DEFAULT_FONT_NAME = "helv"
DEFAULT_FONT_FAMILY = "Helvetica, Arial, sans-serif"
DEFAULT_FONT = "default"

# Variant keys used throughout the module.
REGULAR, BOLD, ITALIC, BOLD_ITALIC = "regular", "bold", "italic", "bold_italic"
_FONT_EXTS = (".ttf", ".otf", ".ttc", ".woff", ".woff2")
_CITE_MEASURE_RE = re.compile(r"\{cite:([A-Za-z0-9_.,:\s-]+)\}")


def _compact_cite_tokens(text: str) -> str:
    """Remove spaces inside ``{cite:a, b}`` tokens so word-wrapping keeps each bracket atomic."""
    if "{cite:" not in text:
        return text
    return _CITE_MEASURE_RE.sub(
        lambda m: "{cite:" + ",".join(p.strip() for p in m.group(1).split(",") if p.strip()) + "}",
        text,
    )


def _measure_ready_text(text: str) -> str:
    """Replace ``{cite:k1,k2}`` tokens with representative ``[8, 8]`` width strings for measurement."""
    if "{cite:" not in text:
        return text

    def _repl(match: re.Match[str]) -> str:
        """Approximate the rendered IEEE bracket width of a citation token."""
        count = max(1, sum(1 for p in match.group(1).split(",") if p.strip()))
        return "[" + ", ".join(["8"] * count) + "]"

    return _CITE_MEASURE_RE.sub(_repl, text)


@dataclass(frozen=True)
class FontSpec:
    """A registered font.

    ``faces`` maps a variant (regular/bold/italic/bold_italic) to either a path
    to a TTF/OTF/TTC/WOFF file or the name of a built-in Base-14 font (e.g.
    ``"helv"``). ``embed`` controls whether file-based faces are embedded into
    saved SVGs via ``@font-face`` in viewers that support embedded fonts.
    """

    name: str
    family: str
    faces: dict[str, str] = field(default_factory=dict)
    embed: bool = True

    def face(self, bold: bool = False, italic: bool = False) -> str:
        """Return the best matching face, falling back towards regular."""
        wanted = BOLD_ITALIC if (bold and italic) else BOLD if bold else ITALIC if italic else REGULAR
        for key in (wanted, BOLD if bold else ITALIC if italic else REGULAR, REGULAR):
            if key in self.faces:
                return self.faces[key]
        raise KeyError(f"font {self.name!r} has no regular face")

    def css_family(self) -> str:
        """Family string for CSS / SVG ``font-family`` (quoted if needed)."""
        if self.embed and self.file_faces():
            # Embedded fonts are declared under their registry name; keep the
            # user-supplied family as a fallback chain.
            safe = self.name.replace("\\", "\\\\").replace("'", "\\'")
            primary = f"'{safe}'"
            return primary if self.family == self.name else f"{primary}, {self.family}"
        return self.family

    def file_faces(self) -> dict[str, str]:
        """Faces backed by real files (as opposed to built-in Base-14 faces)."""
        return {k: v for k, v in self.faces.items() if os.path.isfile(v)}


FontInput: TypeAlias = str | os.PathLike[str] | FontSpec | Mapping[str, Any]

_REGISTRY: dict[str, FontSpec] = {}
_AUTO_FONTS: dict[tuple[Any, ...], str] = {}


def _validate_registry_name(name: str) -> str:
    """Validate and return a non-empty registry name free of control characters."""
    clean = str(name).strip()
    if not clean or any(ch in clean for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"invalid font registry name {name!r}")
    return clean


def register_font(
    name: str,
    regular: str | os.PathLike[str],
    bold: str | os.PathLike[str] | None = None,
    italic: str | os.PathLike[str] | None = None,
    bold_italic: str | os.PathLike[str] | None = None,
    *,
    family: str | None = None,
    embed: bool = True,
) -> FontSpec:
    """Register a font so it can be used via ``font=name`` across plots, slides and reports.

    ``regular``/``bold``/``italic``/``bold_italic`` are paths to TTF/OTF/TTC/WOFF
    files (or built-in Base-14 names). ``family`` is the CSS fallback family chain;
    it defaults to ``name``. Re-registering a name replaces it.
    Registration is process-wide and returns the resulting ``FontSpec``.
    Faces are loaded immediately; invalid files or unknown built-in names raise
    ``ValueError`` or ``FileNotFoundError``. Missing variants fall back towards
    regular. Only file-backed faces can be embedded; ``embed=False`` relies on
    viewer fonts for SVG/HTML display. Inkscape export exposes file faces separately.
    """
    clean_name = _validate_registry_name(name)
    faces = {REGULAR: os.fspath(regular)}
    for key, value in ((BOLD, bold), (ITALIC, italic), (BOLD_ITALIC, bold_italic)):
        if value is not None:
            faces[key] = os.fspath(value)
    for path in faces.values():
        # Validate early: this raises if the file/built-in can't be loaded.
        _load_measurer(path)
    spec = FontSpec(name=clean_name, family=family or clean_name, faces=faces, embed=bool(embed))
    _REGISTRY[clean_name] = spec
    return spec


def _looks_like_font_path(value: str) -> bool:
    """Return True when ``value`` is an existing file or syntactically looks like a font file path."""
    return (
        os.path.isfile(value)
        or "/" in value
        or "\\" in value
        or os.path.sep in value
        or value.lower().endswith(_FONT_EXTS)
    )


def _norm_face_key(path: str | os.PathLike[str] | None) -> str | None:
    """Normalize an optional face path or Base-14 identifier for deduplication."""
    if path is None:
        return None
    raw = os.fspath(path)
    if os.path.isfile(raw) or _looks_like_font_path(raw):
        return os.path.normcase(os.path.abspath(raw))
    return raw


def _auto_register_faces(
    regular: str | os.PathLike[str],
    bold: str | os.PathLike[str] | None = None,
    italic: str | os.PathLike[str] | None = None,
    bold_italic: str | os.PathLike[str] | None = None,
    *,
    family: str | None = None,
    embed: bool = True,
) -> str:
    """Register one or more font files under an automatic deduplicated registry name."""
    cache_key = (
        _norm_face_key(regular),
        _norm_face_key(bold),
        _norm_face_key(italic),
        _norm_face_key(bold_italic),
        family,
        bool(embed),
    )
    cached = _AUTO_FONTS.get(cache_key)
    if cached is not None and cached in _REGISTRY and _norm_face_key(_REGISTRY[cached].faces.get(REGULAR)) == cache_key[0]:
        return cached

    reg_str = os.fspath(regular)
    stem = os.path.splitext(os.path.basename(reg_str))[0]
    base = re.sub(r"[^A-Za-z0-9 _.-]+", "", stem).strip() or "CustomFont"
    candidate = base
    if candidate in _REGISTRY:
        digest = hashlib.sha1(repr(cache_key).encode("utf-8")).hexdigest()[:6]
        candidate = f"{base}-{digest}"
    spec = register_font(
        candidate,
        regular,
        bold=bold,
        italic=italic,
        bold_italic=bold_italic,
        family=family,
        embed=embed,
    )
    _AUTO_FONTS[cache_key] = spec.name
    return spec.name


def resolve_font(font: FontInput | None, *, default: str | None = None) -> str | None:
    """Resolve a registered font name, :class:`FontSpec`, ``.ttf``/``.otf``/``.woff`` path, or face dict.

    Accepts:

    * ``None`` -> returns ``default``;
    * a registered font name (e.g. ``"sans"``, ``"serif"``, ``"mono"`` or a name from :func:`register_font`);
    * a direct path (``str`` or :class:`os.PathLike`) to a ``.ttf``/``.otf``/``.ttc``/``.woff`` font file
      (auto-registered once under a deduplicated name);
    * a :class:`FontSpec` instance;
    * a mapping ``{"regular": ..., "bold": ..., "italic": ..., "bold_italic": ..., "name": ..., "family": ..., "embed": ...}``.
    """
    if font is None:
        return default
    if isinstance(font, FontSpec):
        if _REGISTRY.get(font.name) != font:
            _REGISTRY[font.name] = font
        return font.name
    if isinstance(font, Mapping):
        allowed = {"name", REGULAR, BOLD, ITALIC, BOLD_ITALIC, "family", "embed"}
        extra = set(font) - allowed
        if extra:
            raise ValueError(f"unknown font mapping key(s) {sorted(extra)}; allowed keys: {sorted(allowed)}")
        if REGULAR not in font or font[REGULAR] is None:
            raise ValueError("font mapping must include a 'regular' face path")
        explicit_name = font.get("name")
        if explicit_name is not None:
            return register_font(
                str(explicit_name),
                font[REGULAR],
                bold=font.get(BOLD),
                italic=font.get(ITALIC),
                bold_italic=font.get(BOLD_ITALIC),
                family=font.get("family"),
                embed=bool(font.get("embed", True)),
            ).name
        return _auto_register_faces(
            font[REGULAR],
            bold=font.get(BOLD),
            italic=font.get(ITALIC),
            bold_italic=font.get(BOLD_ITALIC),
            family=font.get("family"),
            embed=bool(font.get("embed", True)),
        )
    if isinstance(font, os.PathLike):
        return _auto_register_faces(os.fspath(font))
    if isinstance(font, str):
        if font in _REGISTRY:
            return font
        if _looks_like_font_path(font):
            return _auto_register_faces(font)
        raise KeyError(
            f"unknown font {font!r}; registered fonts: {sorted(_REGISTRY)} "
            "(or pass a path to a .ttf/.otf/.ttc/.woff font file)"
        )
    raise TypeError(
        f"font must be a registered font name, file path, FontSpec, dict of faces, or None (got {type(font).__name__})"
    )


def get_font(name: str | None) -> FontSpec:
    """Look up a registered font (``None`` means the default font)."""
    name = DEFAULT_FONT if name is None else name
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(f"unknown font {name!r}; registered fonts: {sorted(_REGISTRY)}") from None


def available_fonts() -> list[str]:
    """Return registered font names in sorted order.

    Initially includes default, sans, serif and mono; registrations are shared
    across canvases in the current Python process, not saved between runs.
    """
    return sorted(_REGISTRY)


# Built-in PDF Base-14 fonts: always available, never embedded.
for _name, _family, _faces in (
    (DEFAULT_FONT, DEFAULT_FONT_FAMILY, ("helv", "hebo", "heit", "hebi")),
    ("sans", DEFAULT_FONT_FAMILY, ("helv", "hebo", "heit", "hebi")),
    ("serif", "'Times New Roman', Times, serif", ("tiro", "tibo", "tiit", "tibi")),
    ("mono", "'Courier New', Courier, monospace", ("cour", "cobo", "coit", "cobi")),
):
    _REGISTRY[_name] = FontSpec(_name, _family, dict(zip((REGULAR, BOLD, ITALIC, BOLD_ITALIC), _faces)), embed=False)


def _read_sfnt_tables(path: str) -> dict[bytes, bytes]:
    """Extract raw OpenType/TrueType table slices from a TTF, OTF, TTC or WOFF file."""
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < 12:
        raise ValueError(f"not a valid font file: {path}")

    tag0 = data[:4]
    if tag0 == b"wOF2":
        raise ValueError(
            f"WOFF2 (.woff2) files cannot be measured without external Brotli decoders; "
            f"pass a .ttf, .otf, .ttc or .woff file instead (SvgFlow compresses embedded fonts automatically): {path}"
        )
    tables: dict[bytes, bytes] = {}
    if tag0 == b"wOFF":
        if len(data) < 44:
            raise ValueError(f"truncated WOFF header: {path}")
        num_tables = struct.unpack_from(">H", data, 12)[0]
        for i in range(num_tables):
            t_tag, off, comp_len, orig_len, _ = struct.unpack_from(">4sIIII", data, 44 + i * 20)
            chunk = data[off : off + comp_len]
            tables[t_tag] = zlib.decompress(chunk) if comp_len < orig_len else chunk
        return tables

    dir_offset = 0
    if tag0 == b"ttcf":
        num_fonts = struct.unpack_from(">I", data, 8)[0]
        if num_fonts < 1:
            raise ValueError(f"empty font collection: {path}")
        dir_offset = struct.unpack_from(">I", data, 12)[0]
    sfnt_ver = data[dir_offset : dir_offset + 4]
    if sfnt_ver not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1"):
        raise ValueError(f"unsupported font format in {path}")
    num_tables = struct.unpack_from(">H", data, dir_offset + 4)[0]
    for i in range(num_tables):
        t_tag, _, off, length = struct.unpack_from(">4sIII", data, dir_offset + 12 + i * 16)
        tables[t_tag] = data[off : off + length]
    return tables


def _parse_cmap(cmap_data: bytes, path: str) -> tuple[dict[int, int], bool]:
    """Parse the best Unicode (or Symbol) ``cmap`` subtable into ``({codepoint: glyph_id}, is_symbol)``."""
    num_sub = struct.unpack_from(">H", cmap_data, 2)[0]
    candidates: list[tuple[int, int, int]] = []
    for i in range(num_sub):
        plat, enc, sub_off = struct.unpack_from(">HHI", cmap_data, 4 + i * 8)
        fmt = struct.unpack_from(">H", cmap_data, sub_off)[0]
        if fmt == 12 and (plat == 0 or (plat == 3 and enc == 10)):
            candidates.append((0, sub_off, plat * 100 + enc))
        elif fmt == 4 and (plat == 0 or (plat == 3 and enc in (1, 0))):
            prio = 1 if (plat == 3 and enc == 1) else (2 if plat == 0 else 3)
            candidates.append((prio, sub_off, plat * 100 + enc))
        elif fmt in (6, 0):
            candidates.append((4, sub_off, plat * 100 + enc))
    if not candidates:
        raise ValueError(f"no supported Unicode cmap subtable in {path}")
    candidates.sort()

    _, sub_off, pe = candidates[0]
    is_symbol = pe == 300
    fmt = struct.unpack_from(">H", cmap_data, sub_off)[0]
    cmap: dict[int, int] = {}

    if fmt == 12:
        num_groups = struct.unpack_from(">I", cmap_data, sub_off + 12)[0]
        pos = sub_off + 16
        for start_cp, end_cp, start_gid in struct.iter_unpack(">III", cmap_data[pos : pos + num_groups * 12]):
            for cp in range(start_cp, end_cp + 1):
                cmap[cp] = start_gid + (cp - start_cp)
    elif fmt == 4:
        length = struct.unpack_from(">H", cmap_data, sub_off + 2)[0]
        sub = cmap_data[sub_off : sub_off + length]
        seg_count = struct.unpack_from(">H", sub, 6)[0] // 2
        ends = struct.unpack_from(f">{seg_count}H", sub, 14)
        starts = struct.unpack_from(f">{seg_count}H", sub, 16 + 2 * seg_count)
        deltas = struct.unpack_from(f">{seg_count}h", sub, 16 + 4 * seg_count)
        ro_base = 16 + 6 * seg_count
        range_offsets = struct.unpack_from(f">{seg_count}H", sub, ro_base)
        for i in range(seg_count):
            sc, ec, delta, ro = starts[i], ends[i], deltas[i], range_offsets[i]
            if sc == 0xFFFF:
                break
            if ro == 0:
                for cp in range(sc, ec + 1):
                    cmap[cp] = (cp + delta) & 0xFFFF
            else:
                ro_pos = ro_base + 2 * i
                for cp in range(sc, ec + 1):
                    g_pos = ro_pos + ro + 2 * (cp - sc)
                    if g_pos + 2 <= len(sub):
                        gid = struct.unpack_from(">H", sub, g_pos)[0]
                        if gid != 0:
                            gid = (gid + delta) & 0xFFFF
                        cmap[cp] = gid
    elif fmt == 6:
        first_code, entry_count = struct.unpack_from(">HH", cmap_data, sub_off + 6)
        gids = struct.unpack_from(f">{entry_count}H", cmap_data, sub_off + 10)
        for idx, gid in enumerate(gids):
            cmap[first_code + idx] = gid
    elif fmt == 0:
        gids = struct.unpack_from(">256B", cmap_data, sub_off + 6)
        for idx, gid in enumerate(gids):
            cmap[idx] = gid

    return cmap, is_symbol


def _build_file_measurer(path: str) -> Callable[[str, float], float]:
    """Build a ``(text, size) -> width`` callable from an SFNT/WOFF font file."""
    tables = _read_sfnt_tables(path)
    for req in (b"head", b"hhea", b"hmtx", b"cmap"):
        if req not in tables:
            raise ValueError(f"font {path} is missing required OpenType table {req.decode()}")
    upem = struct.unpack_from(">H", tables[b"head"], 18)[0]
    num_hm = struct.unpack_from(">H", tables[b"hhea"], 34)[0]
    if upem <= 0 or num_hm <= 0:
        raise ValueError(f"invalid horizontal metric header in {path}")
    hmtx = tables[b"hmtx"]
    advances = tuple(struct.unpack_from(">H", hmtx, i * 4)[0] for i in range(num_hm))
    last_adv = advances[-1]
    n_adv = len(advances)
    cmap, is_symbol = _parse_cmap(tables[b"cmap"], path)
    inv_upem = 1.0 / upem

    def measure(text: str, size: float) -> float:
        """Sum horizontal glyph advances scaled to ``size``."""
        total = 0
        for ch in text:
            cp = ord(ch)
            gid = cmap.get(cp)
            if gid is None:
                gid = cmap.get(0xF000 + cp, 0) if (is_symbol and 0x20 <= cp <= 0xFF) else 0
            total += advances[gid] if gid < n_adv else last_adv
        return total * size * inv_upem

    return measure


@lru_cache(maxsize=None)
def _load_measurer(face: str) -> Callable[[str, float], float]:
    """Return a cached ``(text, size) -> width`` function from a file path or Base-14 name."""
    if os.path.isfile(face):
        return _build_file_measurer(face)
    key = BASE14_ALIASES.get(face.lower(), face.lower())
    if key in BASE14_FACES:
        return lambda text, size: base14_width(key, text, size)
    if os.path.sep in face or "/" in face or "\\" in face or face.lower().endswith(_FONT_EXTS):
        raise FileNotFoundError(f"font file not found: {face}")
    raise ValueError(f"unknown built-in font face {face!r}")


def _parse_fvar_axes(fvar_data: bytes) -> dict[str, tuple[float, float]]:
    """Extract ``{axis_tag: (min_val, max_val)}`` from an OpenType ``fvar`` table."""
    if len(fvar_data) < 16:
        return {}
    axes_off, _, axis_count, axis_size = struct.unpack_from(">HHHH", fvar_data, 4)
    if axis_size < 20:
        return {}
    axes: dict[str, tuple[float, float]] = {}
    for i in range(axis_count):
        pos = axes_off + i * axis_size
        if pos + 20 > len(fvar_data):
            break
        raw_tag, min_raw, _def_raw, max_raw = struct.unpack_from(">4siii", fvar_data, pos)
        tag = raw_tag.decode("latin1", errors="ignore")
        lo = min_raw / 65536.0
        hi = max_raw / 65536.0
        if hi >= lo:
            axes[tag] = (lo, hi)
    return axes


@lru_cache(maxsize=128)
def _cached_font_axes(abspath: str, mtime_ns: int, file_size: int) -> dict[str, tuple[float, float]]:
    """Return cached OpenType variation axes for a font file on disk."""
    try:
        tables = _read_sfnt_tables(abspath)
    except Exception:
        return {}
    return _parse_fvar_axes(tables[b"fvar"]) if b"fvar" in tables else {}


def pack_sfnt_to_woff(data: bytes) -> bytes | None:
    """Losslessly pack raw ``.ttf``/``.otf``/``.ttc`` SFNT bytes into a W3C WOFF 1.0 container.

    Uses standard-library ``zlib`` (level 9) with zero external dependencies,
    typically shrinking embedded TTF/OTF font payloads by 45-55%. For ``.ttc``
    collections, extracts the primary face into a standalone WOFF 1.0 font so
    browsers can load it in ``@font-face``. Returns ``None`` if ``data`` is
    already WOFF/WOFF2 or cannot be packed more compactly.
    """
    if len(data) < 12:
        return None
    tag0 = data[:4]
    if tag0 in (b"wOFF", b"wOF2"):
        return None
    dir_offset = 0
    is_ttc = tag0 == b"ttcf"
    if is_ttc:
        num_fonts = struct.unpack_from(">I", data, 8)[0]
        if num_fonts < 1 or len(data) < 16:
            return None
        dir_offset = struct.unpack_from(">I", data, 12)[0]
        if dir_offset + 12 > len(data):
            return None
    sfnt_ver = data[dir_offset : dir_offset + 4]
    if sfnt_ver not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        return None
    num_tables = struct.unpack_from(">H", data, dir_offset + 4)[0]
    if num_tables < 1 or dir_offset + 12 + num_tables * 16 > len(data):
        return None

    raw_entries: list[tuple[bytes, int, int, int]] = []
    seen_tags: set[bytes] = set()
    for i in range(num_tables):
        t_tag, checksum, off, ln = struct.unpack_from(">4sIII", data, dir_offset + 12 + i * 16)
        if t_tag in seen_tags or off + ln > len(data):
            return None
        seen_tags.add(t_tag)
        raw_entries.append((t_tag, checksum, off, ln))
    raw_entries.sort(key=lambda e: e[0])

    header_len = 44 + 20 * num_tables
    cur_off = header_len
    dir_bytes = bytearray()
    body_bytes = bytearray()
    total_sfnt_size = 12 + 16 * num_tables
    for t_tag, checksum, off, ln in raw_entries:
        raw_tbl = data[off : off + ln]
        comp = zlib.compress(raw_tbl, 9)
        payload = comp if len(comp) < ln else raw_tbl
        dir_bytes.extend(struct.pack(">4sIIII", t_tag, cur_off, len(payload), ln, checksum))
        padded = payload + (b"\x00" * ((4 - len(payload) % 4) % 4))
        body_bytes.extend(padded)
        cur_off += len(padded)
        total_sfnt_size += (ln + 3) & ~3

    total_len = header_len + len(body_bytes)
    if not is_ttc and total_len >= len(data):
        return None
    header = struct.pack(
        ">4s4sIHHIHH5I",
        b"wOFF",
        sfnt_ver,
        total_len,
        num_tables,
        0,
        total_sfnt_size,
        1,
        0,
        0,
        0,
        0,
        0,
        0,
    )
    return header + bytes(dir_bytes) + bytes(body_bytes)


@lru_cache(maxsize=128)
def _encoded_font_src(abspath: str, mtime_ns: int, file_size: int) -> tuple[str, str, str]:
    """Return cached ``(mime, css_format, base64_data)`` for a font file, packing SFNT to WOFF 1.0."""
    with open(abspath, "rb") as f:
        raw = f.read()
    woff = pack_sfnt_to_woff(raw)
    if woff is not None:
        return "font/woff", "woff", base64.b64encode(woff).decode("ascii")
    ext = os.path.splitext(abspath)[1].lower()
    mime_fmt = {
        ".woff": ("font/woff", "woff"),
        ".woff2": ("font/woff2", "woff2"),
        ".otf": ("font/otf", "opentype"),
        ".ttf": ("font/ttf", "truetype"),
    }
    mime, fmt = mime_fmt.get(ext, ("font/ttf", "truetype"))
    return mime, fmt, base64.b64encode(raw).decode("ascii")


def encode_font_face_css(fonts: Iterable[str]) -> str:
    """Return ``@font-face`` CSS rules embedding every embeddable, file-backed font in ``fonts``."""
    variants = {
        REGULAR: ("normal", "normal"),
        BOLD: ("bold", "normal"),
        ITALIC: ("normal", "italic"),
        BOLD_ITALIC: ("bold", "italic"),
    }
    rules: list[str] = []
    for name in sorted(set(fonts)):
        spec = get_font(name)
        if not spec.embed:
            continue
        file_faces = spec.file_faces()
        if not file_faces:
            continue
        safe_name = spec.name.replace("\\", "\\\\").replace("'", "\\'")
        for variant, path in file_faces.items():
            abspath = os.path.abspath(path)
            st = os.stat(abspath)
            weight, style = variants.get(variant, ("normal", "normal"))
            # Variable TTF/OTF fonts (OpenType fvar 'wght' axis) cover a full weight
            # range in one file when no separate bold face file is supplied.
            if (variant == REGULAR and BOLD not in file_faces) or (variant == ITALIC and BOLD_ITALIC not in file_faces):
                axes = _cached_font_axes(abspath, st.st_mtime_ns, st.st_size)
                if "wght" in axes:
                    w_lo, w_hi = axes["wght"]
                    lo_i = max(1, min(1000, round(w_lo)))
                    hi_i = max(lo_i, min(1000, round(w_hi)))
                    if hi_i > lo_i:
                        weight = f"{lo_i} {hi_i}"
            mime, fmt, b64 = _encoded_font_src(abspath, st.st_mtime_ns, st.st_size)
            rules.append(
                f"@font-face {{ font-family: '{safe_name}'; font-weight: {weight}; "
                f"font-style: {style}; src: url(data:{mime};base64,{b64}) format('{fmt}'); }}"
            )
    return "\n".join(rules)


def is_bold(weight: object) -> bool:
    """Interpret an SVG ``font-weight`` value."""
    if weight is None:
        return False
    if isinstance(weight, (int, float)):
        return weight >= 600
    w = str(weight).strip().lower()
    return w in {"bold", "bolder"} or (w.isdigit() and int(w) >= 600)


def is_italic(style: object) -> bool:
    """Interpret an SVG ``font-style`` value."""
    return style is not None and str(style).strip().lower() in {"italic", "oblique"}


def text_width(text: object, size: float, font: FontInput = DEFAULT_FONT, bold: bool = False, italic: bool = False) -> float:
    """Return the advance width of *text* at *size* in SVG user units.

    ``font`` is a registered font name, a ``.ttf``/``.otf``/``.ttc``/``.woff``
    file path, a :class:`FontSpec`, or a face dictionary; for backwards
    compatibility a raw Base-14 built-in name (e.g. ``"helv"``) is also accepted.
    ``text`` is converted to str; this helper measures one line, not a block.
    ``bold``/``italic`` choose registered face variants. Negative sizes raise
    ``ValueError``. Invalid unregistered font names raise ``ValueError``.
    The result is glyph advance width, not a tight ink bounding box.
    """
    if size < 0:
        raise ValueError("font size must be non-negative")
    if isinstance(font, FontSpec):
        face = font.face(bold, italic)
    elif isinstance(font, Mapping):
        resolved = resolve_font(font)
        assert resolved is not None
        face = _REGISTRY[resolved].face(bold, italic)
    elif isinstance(font, os.PathLike):
        face = os.fspath(font)
    else:
        face = _REGISTRY[font].face(bold, italic) if font in _REGISTRY else font
    return _load_measurer(face)(_measure_ready_text(str(text)), float(size))


def wrap_text(text: object, size: float, max_width: float, font: FontInput = DEFAULT_FONT, bold: bool = False, italic: bool = False) -> list[str]:
    """Greedy word-wrap of *text* so each line fits within *max_width*.

    Explicit newlines are preserved. A single word wider than ``max_width`` is
    kept on its own line rather than being split.
    Returns a list of strings, including empty lines for empty paragraphs.
    Whitespace within paragraphs is normalized to single spaces; there is no
    hyphenation. ``size``/``max_width`` use the same SVG user units as addText.
    Font selection and invalid-size behavior follow :func:`text_width`.
    """
    lines: list[str] = []
    space = text_width(" ", size, font, bold, italic)
    for paragraph in _compact_cite_tokens(str(text)).split("\n"):
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current, current_w = words[0], text_width(words[0], size, font, bold, italic)
        for word in words[1:]:
            w = text_width(word, size, font, bold, italic)
            if current_w + space + w <= max_width:
                current += " " + word
                current_w += space + w
            else:
                lines.append(current)
                current, current_w = word, w
        lines.append(current)
    return lines
