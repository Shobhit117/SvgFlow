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

from dataclasses import dataclass, field
from functools import lru_cache
import os
import struct
from typing import Callable
import zlib

from ._base14_metrics import BASE14_ALIASES, BASE14_FACES, base14_width

DEFAULT_FONT_NAME = "helv"
DEFAULT_FONT_FAMILY = "Helvetica, Arial, sans-serif"
DEFAULT_FONT = "default"

# Variant keys used throughout the module.
REGULAR, BOLD, ITALIC, BOLD_ITALIC = "regular", "bold", "italic", "bold_italic"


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
        """Family string for the SVG ``font-family`` attribute (quoted if needed)."""
        if self.embed and self.file_faces():
            # Embedded fonts are declared under their registry name; keep the
            # user-supplied family as a fallback chain.
            primary = f"'{self.name}'"
            return primary if self.family == self.name else f"{primary}, {self.family}"
        return self.family

    def file_faces(self) -> dict[str, str]:
        """Faces backed by real files (as opposed to built-in Base-14 faces)."""
        return {k: v for k, v in self.faces.items() if os.path.isfile(v)}


_REGISTRY: dict[str, FontSpec] = {}


def register_font(
    name: str,
    regular: str,
    bold: str | None = None,
    italic: str | None = None,
    bold_italic: str | None = None,
    *,
    family: str | None = None,
    embed: bool = True,
) -> FontSpec:
    """Register a font so it can be used via ``addText(..., font=name)``.

    ``regular``/``bold``/``italic``/``bold_italic`` are paths to TTF/OTF/TTC/WOFF
    files (or built-in Base-14 names). ``family`` is the CSS family written into
    the SVG; it defaults to ``name``. Re-registering a name replaces it.
    Registration is process-wide and returns the resulting ``FontSpec``.
    Faces are loaded immediately; invalid files or unknown built-in names raise
    ``ValueError`` or ``FileNotFoundError``. Missing variants fall back towards
    regular. Only file-backed faces can be embedded; ``embed=False`` relies on
    viewer fonts for SVG display. Inkscape export exposes file faces separately.
    """
    faces = {REGULAR: str(regular)}
    for key, value in ((BOLD, bold), (ITALIC, italic), (BOLD_ITALIC, bold_italic)):
        if value is not None:
            faces[key] = str(value)
    for path in faces.values():
        # Validate early: this raises if the file/built-in can't be loaded.
        _load_measurer(path)
    spec = FontSpec(name=name, family=family or name, faces=faces, embed=embed)
    _REGISTRY[name] = spec
    return spec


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
    if os.path.sep in face or face.lower().endswith((".ttf", ".otf", ".ttc", ".woff", ".woff2")):
        raise FileNotFoundError(f"font file not found: {face}")
    raise ValueError(f"unknown built-in font face {face!r}")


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


def text_width(text: object, size: float, font: str = DEFAULT_FONT, bold: bool = False, italic: bool = False) -> float:
    """Return the advance width of *text* at *size* in SVG user units.

    ``font`` is a registered font name; for backwards compatibility a raw
    Base-14 built-in name (e.g. ``"helv"``) is also accepted.
    ``text`` is converted to str; this helper measures one line, not a block.
    ``bold``/``italic`` choose registered face variants. Negative sizes raise
    ``ValueError``. Invalid unregistered font names raise ``ValueError``.
    The result is glyph advance width, not a tight ink bounding box.
    """
    if size < 0:
        raise ValueError("font size must be non-negative")
    face = _REGISTRY[font].face(bold, italic) if font in _REGISTRY else font
    return _load_measurer(face)(str(text), float(size))


def wrap_text(text: object, size: float, max_width: float, font: str = DEFAULT_FONT, bold: bool = False, italic: bool = False) -> list[str]:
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
    for paragraph in str(text).split("\n"):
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
