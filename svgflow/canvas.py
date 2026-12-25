# Author: Shobhit Bhatnagar
# email: shb.bhatnagar.96@gmail.com
# Optional external tools are configured through ExecutablePaths.

"""Small SVG generation library for drawings, plots, and flow diagrams."""

from __future__ import annotations

import base64
from bisect import bisect_left, bisect_right
import contextlib
import heapq
import math
import os
import re
import tempfile
import warnings
from xml.sax.saxutils import escape as xml_escape
import numpy as np
from .external_figures import ExecutablePaths, import_svg_from_file, tex2svg, uniquify_svg_ids
from .images import image_data_uri
from .inkscape_fonts import inkscape_font_env
from .katex_bundle import (
    approx_math_plain_text,
    has_math_tokens,
    has_tall_math,
    measure_mixed_line_metrics,
    split_math_tokens,
)
from .numbering import BibEntry, CaptionPosition, NumberingMode, RefBook, RefEntry
from ._scientific_plots import (
    auto_contour_levels,
    gaussian_kde_1d,
    marching_squares_bands,
    marching_squares_lines,
)
from subprocess import run, CalledProcessError
from .tables import (
    TableAlign,
    TableLines,
    TableStyle,
    _svg_caption_lines,
    _wrap_cell,
    normalize_table,
    render_svg_table,
    resolve_table_style,
)
from typing import Any, Iterable, Iterator, Literal, Mapping, Sequence, TypeAlias
from .text_metrics import (
    BOLD,
    BOLD_ITALIC,
    DEFAULT_FONT,
    ITALIC,
    FontInput,
    FontSpec,
    encode_font_face_css,
    get_font,
    is_bold,
    is_italic,
    register_font,
    resolve_font,
    text_width,
    wrap_text,
)

Number: TypeAlias = int | float | np.number
Point: TypeAlias = tuple[Number, Number]
Color: TypeAlias = str
TextBaseline: TypeAlias = Literal["hanging", "middle", "text-top", "auto"]
PositionBaseline: TypeAlias = Literal["hanging", "middle", "text-top"]
TextAnchor: TypeAlias = Literal["start", "middle", "end"]
SvgBackend: TypeAlias = Literal["inkscape", "dvisvgm", "pdf2svg"]
MarkerType: TypeAlias = Literal["circle", "cross", "square"]
LegendAnchor: TypeAlias = Literal[
    "auto", "inside", "overlay",
    "NE", "N", "NW", "W", "E", "SW", "S", "SE",
    "right", "outside-right",
    "bottom", "outside-bottom",
    "top", "outside-top",
]
ExportType: TypeAlias = Literal["png", "pdf"]
GradientSpread: TypeAlias = Literal["pad", "reflect", "repeat"]
ImageFit: TypeAlias = Literal["contain", "cover", "stretch"]
NodeShape: TypeAlias = tuple[Any, ...] | str
Port: TypeAlias = Literal["N", "S", "E", "W"]
ArrowStyle: TypeAlias = Literal["curved", "open", "triangle", "stealth"]
Directed: TypeAlias = bool | Literal["start", "end", "both"]
AxisScale: TypeAlias = Literal["linear", "log"]
_SUPERSCRIPT_MAP = str.maketrans("-0123456789", "\u207b\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079")
PaletteName: TypeAlias = Literal[
    "default", "vibrant", "pastel", "colorblind", "ocean", "warm", "monochrome",
    "forest", "lavender", "rose", "sunset", "nord", "earth", "solarized", "neon",
]
ColormapName: TypeAlias = Literal[
    "viridis", "plasma", "inferno", "magma", "cividis",
    "blues", "greens", "oranges", "reds", "purples", "ylgnbu", "ylorrd",
    "coolwarm", "rdbu", "bwr", "grayscale",
]
TooltipSpec: TypeAlias = bool | str | Sequence[Any] | Any | None
FlowThemeName: TypeAlias = Literal[
    "default", "ocean", "forest", "sunset", "slate", "lavender", "minimal",
    "rose", "nord", "earth", "solarized", "midnight", "carbon", "dracula",
]

PALETTES: dict[str, tuple[Color, ...]] = {
    "default": ("#2563eb", "#c2410c", "#0f766e", "#7c3aed", "#d97706", "#db2777", "#16a34a", "#475569"),
    "vibrant": ("#e63946", "#1d3557", "#2a9d8f", "#f4a261", "#8338ec", "#3a86ff", "#fb5607", "#06d6a0"),
    "pastel": ("#60a5fa", "#f87171", "#34d399", "#fbbf24", "#a78bfa", "#f472b6", "#38bdf8", "#a3e635"),
    "colorblind": ("#0072b2", "#d55e00", "#009e73", "#cc79a7", "#f0e442", "#56b4e9", "#e69f00", "#000000"),
    "ocean": ("#03045e", "#0077b6", "#00b4d8", "#48cae4", "#0f766e", "#2dd4bf", "#1d4ed8", "#64748b"),
    "warm": ("#9b2226", "#ae2012", "#bb3e03", "#ca6702", "#ee9b00", "#e9d8a6", "#7f5539", "#bc6c25"),
    "monochrome": ("#111827", "#374151", "#6b7280", "#9ca3af", "#4b5563", "#d1d5db"),
    "forest": ("#15803d", "#0f766e", "#65a30d", "#047857", "#b45309", "#0284c7", "#4d7c0f", "#334155"),
    "lavender": ("#6d28d9", "#db2777", "#4f46e5", "#9333ea", "#0d9488", "#e11d48", "#2563eb", "#64748b"),
    "rose": ("#e11d48", "#9f1239", "#db2777", "#c2410c", "#7c3aed", "#0284c7", "#be185d", "#64748b"),
    "sunset": ("#c2410c", "#e11d48", "#d97706", "#7c2d12", "#9333ea", "#ea580c", "#0284c7", "#57534e"),
    "nord": ("#5e81ac", "#bf616a", "#a3be8c", "#ebcb8b", "#b48ead", "#88c0d0", "#d08770", "#4c566a"),
    "earth": ("#8c4a27", "#2f5d62", "#6b705c", "#b5838d", "#c99700", "#4a5759", "#7f5539", "#3d405b"),
    "solarized": ("#268bd2", "#dc322f", "#859900", "#b58900", "#6c71c4", "#2aa198", "#cb4b16", "#d33682"),
    "neon": ("#38bdf8", "#f472b6", "#34d399", "#fbbf24", "#a78bfa", "#fb7185", "#22d3ee", "#a3e635"),
}

COLORMAPS: dict[str, tuple[Color, ...]] = {
    "viridis": ("#440154", "#482878", "#3e4989", "#31688e", "#26828e", "#1f9e89", "#35b779", "#6ece58", "#b5de2b", "#fde725"),
    "plasma": ("#0d0887", "#46039f", "#7201a8", "#9c179e", "#bd3786", "#d8576b", "#ed7953", "#fb9f3a", "#fdca26", "#f0f921"),
    "inferno": ("#000004", "#1b0c41", "#4a0c6b", "#781c6d", "#a52c60", "#cf4446", "#ed6925", "#fb9b06", "#f7d13d", "#fcffa4"),
    "magma": ("#000004", "#180f3d", "#440f76", "#721f81", "#9e2f7f", "#cd4071", "#f1605d", "#fd9668", "#feca8d", "#fcfdbf"),
    "cividis": ("#00224e", "#123570", "#3b496c", "#575d6d", "#707173", "#8a8678", "#a59c74", "#c3b369", "#e1cc55", "#fee838"),
    "blues": ("#f7fbff", "#deebf7", "#c6dbef", "#9ecae1", "#6baed6", "#4292c6", "#2171b5", "#08519c", "#08306b"),
    "greens": ("#f7fcf5", "#e5f5e0", "#c7e9c0", "#a1d99b", "#74c476", "#41ab5d", "#238b45", "#006d2c", "#00441b"),
    "oranges": ("#fff5eb", "#fee6ce", "#fdd0a2", "#fdae6b", "#fd8d3c", "#f16913", "#d94801", "#a63603", "#7f2704"),
    "reds": ("#fff5f0", "#fee0d2", "#fcbba1", "#fc9272", "#fb6a4a", "#ef3b2c", "#cb181d", "#a50f15", "#67000d"),
    "purples": ("#fcfbfd", "#efedf5", "#dadaeb", "#bcbddc", "#9e9ac8", "#807dba", "#6a51a3", "#54278f", "#3f007d"),
    "ylgnbu": ("#ffffd9", "#edf8b1", "#c7e9b4", "#7fcdbb", "#41b6c4", "#1d91c0", "#225ea8", "#253494", "#081d58"),
    "ylorrd": ("#ffffcc", "#ffeda0", "#fed976", "#feb24c", "#fd8d3c", "#fc4e2a", "#e31a1c", "#bd0026", "#800026"),
    "coolwarm": ("#3b4cc0", "#6788ee", "#9abbff", "#c9d7f0", "#edd1c2", "#f7a889", "#e26952", "#b40426"),
    "rdbu": ("#67001f", "#b2182b", "#d6604d", "#f4a582", "#fddbc7", "#f7f7f7", "#d1e5f0", "#92c5de", "#4393c3", "#2166ac", "#053061"),
    "bwr": ("#0000ff", "#8080ff", "#ffffff", "#ff8080", "#ff0000"),
    "grayscale": ("#111827", "#4b5563", "#9ca3af", "#e5e7eb", "#ffffff"),
}

_NAMED_RGB: dict[str, tuple[int, int, int]] = {
    "black": (0, 0, 0), "white": (255, 255, 255), "red": (220, 38, 38),
    "blue": (37, 99, 235), "green": (22, 163, 74), "navy": (15, 23, 82),
    "gold": (255, 215, 0), "orange": (249, 115, 22), "purple": (124, 58, 237),
    "teal": (13, 148, 136), "gray": (107, 114, 128), "grey": (107, 114, 128),
    "crimson": (220, 20, 60), "royalblue": (65, 105, 225), "steelblue": (70, 130, 180),
    "tomato": (255, 99, 71), "aliceblue": (240, 248, 255), "yellow": (250, 204, 21),
}


def _parse_rgb_stop(color: str) -> tuple[int, int, int]:
    """Parse a ``#rrggbb``, ``#rgb`` or common named SVG color into an ``(r, g, b)`` triple."""
    c = str(color).strip().lower()
    if c in _NAMED_RGB:
        return _NAMED_RGB[c]
    if c.startswith("#"):
        hx = c[1:]
        if len(hx) == 3:
            hx = "".join(ch * 2 for ch in hx)
        if len(hx) == 6:
            try:
                return int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
            except ValueError:
                pass
    raise ValueError(f"unsupported colormap stop {color!r}; pass '#rrggbb' hex colors or a named colormap from COLORMAPS")


def _resolve_colormap(cmap: ColormapName | Sequence[Color]) -> list[tuple[int, int, int]]:
    """Resolve a colormap preset name or sequence of >= 2 colors to RGB control stops."""
    if isinstance(cmap, str):
        key = cmap.strip().lower()
        if key == "greys":
            key = "grayscale"
        if key not in COLORMAPS:
            raise ValueError(f"unknown colormap {cmap!r}; available colormaps: {', '.join(COLORMAPS)}")
        return [_parse_rgb_stop(c) for c in COLORMAPS[key]]
    stops = [_parse_rgb_stop(c) for c in cmap]
    if len(stops) < 2:
        raise ValueError("a custom colormap sequence must contain at least 2 colors")
    return stops


def _sample_colormap(stops: Sequence[tuple[int, int, int]], t: float) -> tuple[str, float]:
    """Interpolate ``stops`` at ``t`` in ``[0, 1]`` and return ``('#rrggbb', luminance)``."""
    tc = 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else float(t))
    pos = tc * (len(stops) - 1)
    lo = min(int(pos), len(stops) - 2)
    frac = pos - lo
    r0, g0, b0 = stops[lo]
    r1, g1, b1 = stops[lo + 1]
    r = round(r0 + (r1 - r0) * frac)
    g = round(g0 + (g1 - g0) * frac)
    b = round(b0 + (b1 - b0) * frac)
    lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
    return f"#{r:02x}{g:02x}{b:02x}", lum

FLOW_THEMES: dict[str, dict[str, Any]] = {
    "default": {},
    "ocean": {
        "node_color": "aliceblue",
        "node_border": "#2563eb",
        "text_color": "#1e3a8a",
        "edge_color": "#0f766e",
        "edge_text_color": "#0f172a",
        "arrow_style": "stealth",
    },
    "forest": {
        "node_color": "honeydew",
        "node_border": "#15803d",
        "text_color": "#14532d",
        "edge_color": "#3f6212",
        "edge_text_color": "#1a2e05",
        "arrow_style": "stealth",
    },
    "sunset": {
        "node_color": "lemonchiffon",
        "node_border": "#c2410c",
        "text_color": "#7c2d12",
        "edge_color": "#9a3412",
        "edge_text_color": "#431407",
        "arrow_style": "triangle",
    },
    "slate": {
        "node_color": "whitesmoke",
        "node_border": "#334155",
        "text_color": "#0f172a",
        "edge_color": "#475569",
        "edge_text_color": "#334155",
        "arrow_style": "stealth",
    },
    "lavender": {
        "node_color": "lavender",
        "node_border": "#6d28d9",
        "text_color": "#4c1d95",
        "edge_color": "#7c3aed",
        "edge_text_color": "#2e1065",
        "arrow_style": "stealth",
    },
    "minimal": {
        "node_color": "white",
        "node_border": "black",
        "text_color": "black",
        "edge_color": "dimgray",
        "edge_text_color": "black",
        "arrow_style": "open",
    },
    "rose": {
        "node_color": "#fff1f2",
        "node_border": "#e11d48",
        "text_color": "#881337",
        "edge_color": "#be123c",
        "edge_text_color": "#4c0519",
        "arrow_style": "stealth",
    },
    "nord": {
        "node_color": "#eceff4",
        "node_border": "#5e81ac",
        "text_color": "#2e3440",
        "edge_color": "#4c566a",
        "edge_text_color": "#2e3440",
        "arrow_style": "stealth",
    },
    "earth": {
        "node_color": "#faf6f0",
        "node_border": "#8c4a27",
        "text_color": "#3e2723",
        "edge_color": "#5c4033",
        "edge_text_color": "#292524",
        "arrow_style": "stealth",
    },
    "solarized": {
        "node_color": "#eee8d5",
        "node_border": "#268bd2",
        "text_color": "#073642",
        "edge_color": "#586e75",
        "edge_text_color": "#073642",
        "arrow_style": "stealth",
    },
    "midnight": {
        "node_color": "#1e293b",
        "node_border": "#38bdf8",
        "text_color": "#f8fafc",
        "edge_color": "#94a3b8",
        "edge_text_color": "#e2e8f0",
        "arrow_style": "stealth",
    },
    "carbon": {
        "node_color": "#27272a",
        "node_border": "#10b981",
        "text_color": "#fafafa",
        "edge_color": "#a1a1aa",
        "edge_text_color": "#e4e4e7",
        "arrow_style": "stealth",
    },
    "dracula": {
        "node_color": "#2a2640",
        "node_border": "#c084fc",
        "text_color": "#f8f8f2",
        "edge_color": "#bdb6d8",
        "edge_text_color": "#f8f8f2",
        "arrow_style": "stealth",
    },
}

# Unit arrowheads: tip at the origin pointing along +x, length 10.
# Maps style -> (path data, filled?). Stroked heads take the line's thickness.
ARROW_SHAPES: dict[str, tuple[str, bool]] = {
    'curved': ('M-10 -5 Q-5 -0.5 0 0 Q-5 0.5 -10 5', False),
    'open': ('M-10 -5 L0 0 L-10 5', False),
    'triangle': ('M0 0 L-10 -4 L-10 4 Z', True),
    'stealth': ('M0 0 L-10 -4.5 L-7 0 L-10 4.5 Z', True),
}

NAMED_COLORS = {'none', 'aliceblue', 'antiquewhite', 'aqua', 'aquamarine', 'azure', 'beige', 'bisque', 'black', 'blanchedalmond', 'blue', 'blueviolet', 'brown', 'burlywood', 'cadetblue', 'chartreuse', 'chocolate', 'coral', 'cornflowerblue', 'cornsilk', 'crimson', 'cyan', 'darkblue', 'darkcyan', 'darkgoldenrod', 'darkgray', 'darkgreen', 'darkgrey', 'darkkhaki', 'darkmagenta', 'darkolivegreen', 'darkorange', 'darkorchid', 'darkred', 'darksalmon', 'darkseagreen', 'darkslateblue', 'darkslategray', 'darkslategrey', 'darkturquoise', 'darkviolet', 'deeppink', 'deepskyblue', 'dimgray', 'dimgrey', 'dodgerblue', 'firebrick', 'floralwhite', 'forestgreen', 'fuchsia', 'gainsboro', 'ghostwhite', 'gold', 'goldenrod', 'gray', 'green', 'greenyellow', 'grey', 'honeydew', 'hotpink', 'indianred', 'indigo', 'ivory', 'khaki', 'lavender', 'lavenderblush', 'lawngreen', 'lemonchiffon', 'lightblue', 'lightcoral', 'lightcyan', 'lightgoldenrodyellow', 'lightgray', 'lightgreen', 'lightgrey', 'lightpink', 'lightsalmon', 'lightseagreen', 'lightskyblue', 'lightslategray', 'lightslategrey', 'lightsteelblue', 'lightyellow', 'lime', 'limegreen', 'linen', 'magenta', 'maroon', 'mediumaquamarine', 'mediumblue', 'mediumorchid', 'mediumpurple', 'mediumseagreen', 'mediumslateblue', 'mediumspringgreen', 'mediumturquoise', 'mediumvioletred', 'midnightblue', 'mintcream', 'mistyrose', 'moccasin', 'navajowhite', 'navy', 'oldlace', 'olive', 'olivedrab', 'orange', 'orangered', 'orchid', 'palegoldenrod', 'palegreen', 'paleturquoise', 'palevioletred', 'papayawhip', 'peachpuff', 'peru', 'pink', 'plum', 'powderblue', 'purple', 'red', 'rosybrown', 'royalblue', 'saddlebrown', 'salmon', 'sandybrown', 'seagreen', 'seashell', 'sienna', 'silver', 'skyblue', 'slateblue', 'slategray', 'slategrey', 'snow', 'springgreen', 'steelblue', 'tan', 'teal', 'thistle', 'tomato', 'turquoise', 'violet', 'wheat', 'white', 'whitesmoke', 'yellow', 'yellowgreen'}

def font_face_css(fonts: Iterable[str]) -> str:
    """Return ``@font-face`` rules embedding every embeddable, file-backed font in ``fonts``."""
    return encode_font_face_css(fonts)


def _apply_tick_format(val: Any, fmt: Any) -> str:
    """Format an axis tick or tooltip value using a format string or callable."""
    if callable(fmt):
        return str(fmt(val))
    if isinstance(fmt, str):
        if hasattr(val, "strftime") and "%" in fmt and "{" not in fmt:
            return val.strftime(fmt)
        return fmt.format(val) if "{" in fmt else format(val, fmt)
    raise TypeError(f"tick format must be a format string or callable, got {type(fmt).__name__}")


def _normalize_legend_anchor(anchor: Any) -> str | None:
    """Normalize a legend anchor alias to a canonical anchor string (or ``None``)."""
    if anchor is None or anchor is False:
        return None
    if anchor is True:
        return "auto"
    raw = str(anchor).strip()
    low = raw.lower().replace("_", "-").replace(" ", "-")
    if low in ("auto", "inside", "overlay", "on-top"):
        return "auto"
    if low in ("right", "outside-right"):
        return "right"
    if low in ("bottom", "outside-bottom"):
        return "bottom"
    if low in ("top", "outside-top"):
        return "top"
    up = raw.upper()
    if up in ("NE", "N", "NW", "W", "E", "SW", "S", "SE"):
        return up
    raise ValueError(
        f"invalid legend anchor: {anchor}. supported anchor types are: "
        "'auto', 'NE', 'N', 'NW', 'W', 'E', 'SW', 'S', 'SE', 'right', 'bottom', 'top'"
    )


_LEGEND_PAD_LEFT = 7.0
_LEGEND_LINE_LEN = 32.0
_LEGEND_TEXT_GAP = 7.5
_LEGEND_SWATCH_W = _LEGEND_PAD_LEFT + _LEGEND_LINE_LEN + _LEGEND_TEXT_GAP
_LEGEND_ROW_LH = 1.32


def _legend_dash_spec(dashed: bool | str, span_len: float, *, has_marker: bool) -> bool | str:
    """Normalize ``dashed`` into a legend-scaled SVG dasharray legible across ``span_len``."""
    if not dashed:
        return False
    if dashed is True:
        return "3.8,2.4" if has_marker else "5.4,3.2"
    if isinstance(dashed, str):
        parts = [p for p in re.split(r"[\s,]+", dashed.strip()) if p]
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            return dashed
        if not nums or sum(nums) <= 0:
            return False
        # Compress long dash cycles (e.g. "7,3,2,3" or "10,5") to fit within
        # the visible legend wing so a full dash+gap(+dot) cycle always shows.
        max_cycle = (0.96 * span_len) if has_marker else (0.56 * span_len)
        cycle = sum(nums)
        if cycle > max_cycle and max_cycle > 3.0:
            scale = max(0.5, max_cycle / cycle)
            nums = [max(1.3, round(v * scale, 2)) for v in nums]
        return ",".join(f"{v:g}" for v in nums)
    return False


def _layout_legend_columns(
    line_widths: Sequence[float],
    text_size: float,
    marker_scale: float,
    ncols: int,
    *,
    title_width: float = 0.0,
    has_title: bool = False,
    row_heights: Sequence[float] | None = None,
    title_height: float | None = None,
    has_math: bool = False,
) -> tuple[int, int, list[float], float, float, float]:
    """Compute multi-column legend geometry: ``(eff_ncols, nrows, col_offsets, width, height, title_h)``."""
    n = len(line_widths)
    c_req = max(1, min(int(ncols), max(n, 1)))
    nrows = math.ceil(n / c_req) if n > 0 else 0
    eff_ncols = math.ceil(n / nrows) if nrows > 0 else 1
    swatch_w = _LEGEND_SWATCH_W * float(marker_scale)
    right_pad = 0.56 * float(text_size)
    col_gap = 1.1 * float(text_size)
    col_offsets: list[float] = []
    cursor = 0.0
    max_col_h = 0.0
    def_rh = _LEGEND_ROW_LH * float(text_size)
    for c in range(eff_ncols):
        col_slice = line_widths[c * nrows : (c + 1) * nrows]
        col_w = swatch_w + max(col_slice, default=0.0)
        col_offsets.append(cursor)
        cursor += col_w + (col_gap if c + 1 < eff_ncols else 0.0)
        if row_heights is not None:
            rh_slice = row_heights[c * nrows : (c + 1) * nrows]
            max_col_h = max(max_col_h, sum(rh_slice))
        else:
            max_col_h = max(max_col_h, len(col_slice) * def_rh)
    leg_w = cursor + right_pad
    title_h = (max(1.5 * float(text_size), float(title_height or 0.0)) if has_title else 0.0)
    if has_title:
        leg_w = max(leg_w, title_width + 2.0 * max(right_pad, _LEGEND_PAD_LEFT * float(marker_scale)))
    v_pad = ((0.32 if has_math else 0.16) * float(text_size)) if nrows > 0 else 0.0
    body_h = max_col_h if row_heights is not None else (nrows * def_rh)
    leg_h = title_h + body_h + v_pad
    return eff_ncols, nrows, col_offsets, leg_w, leg_h, title_h


def _measure_line_metrics(
    line: str,
    size: Number,
    font: str,
    bold: bool = False,
    italic: bool = False,
) -> tuple[float, float, float]:
    """Return ``(width_px, ascent_px, descent_px)`` using exact font + vendored KaTeX glyph metrics."""
    sz = float(size)
    if not line:
        return (0.0, 0.80 * sz, 0.22 * sz)
    if "$" not in line and "\\(" not in line and "\\[" not in line:
        return (text_width(line, size, font, bold, italic), 0.80 * sz, 0.22 * sz)
    return measure_mixed_line_metrics(line, sz, lambda seg_s: text_width(seg_s, size, font, bold, italic))


def _measure_text_width(
    line: str,
    size: Number,
    font: str,
    bold: bool = False,
    italic: bool = False,
) -> float:
    """Measure ``line`` width, using exact vendored KaTeX ``1.21em`` box metrics when math is present."""
    return _measure_line_metrics(line, size, font, bold, italic)[0]


def _measure_legend_entries(
    lines: Sequence[str],
    text_size: float,
    font: str,
    title: str | None = None,
) -> tuple[list[float], list[float], float, float, bool]:
    """Return ``(line_widths, row_heights, title_width, title_height, any_math)`` for legend layout."""
    t_sz = float(text_size)
    def_rh = _LEGEND_ROW_LH * t_sz
    l_widths: list[float] = []
    r_heights: list[float] = []
    any_m = False
    for ln in lines:
        is_m = ("$" in ln or "\\(" in ln or "\\[" in ln) and has_math_tokens(ln)
        w_i, asc_i, desc_i = _measure_line_metrics(ln, t_sz, font)
        l_widths.append(w_i)
        if is_m:
            any_m = True
            r_heights.append(max(def_rh, asc_i + desc_i + 0.44 * t_sz))
        else:
            r_heights.append(def_rh)
    t_w = 0.0
    t_h = 0.0
    if title:
        t_str = str(title)
        if ("$" in t_str or "\\(" in t_str or "\\[" in t_str) and has_math_tokens(t_str):
            any_m = True
        tw_m, tasc_m, tdesc_m = _measure_line_metrics(t_str, t_sz, font, bold=True)
        t_w = tw_m
        t_h = max(1.5 * t_sz, tasc_m + tdesc_m + 0.48 * t_sz)
    return (l_widths, r_heights, t_w, t_h, any_m)


def _wrap_text_math_aware(
    text: str,
    size: Number,
    max_width: Number,
    font: str,
    bold: bool = False,
    italic: bool = False,
) -> list[str]:
    """Wrap ``text`` to ``max_width`` without splitting inline/display KaTeX math spans across line breaks."""
    if not text or ("$" not in text and "\\(" not in text and "\\[" not in text) or not has_math_tokens(text):
        return wrap_text(text, size, max_width, font, bold, italic)
    limit = float(max_width)
    out_lines: list[str] = []
    for raw_ln in text.split("\n"):
        segs, has_m = split_math_tokens(raw_ln)
        if not has_m:
            out_lines.extend(wrap_text(raw_ln, size, limit, font, bold, italic))
            continue
        math_map: dict[str, str] = {}
        masked_parts: list[str] = []
        for idx, seg in enumerate(segs):
            if seg.is_math:
                key = f"\x01SFM{idx}\x02"
                math_map[key] = f"$${seg.text}$$" if seg.display else f"${seg.text}$"
                masked_parts.append(key)
            else:
                masked_parts.append(seg.text)
        masked = "".join(masked_parts)
        raw_tokens = masked.split()
        if not raw_tokens:
            out_lines.append("")
            continue
        words: list[str] = []
        for tok in raw_tokens:
            restored = tok
            for k, v in math_map.items():
                if k in restored:
                    restored = restored.replace(k, v)
            words.append(restored)
        cur = words[0]
        for w in words[1:]:
            cand = f"{cur} {w}"
            if _measure_text_width(cand, size, font, bold, italic) <= limit + 0.5:
                cur = cand
            else:
                out_lines.append(cur)
                cur = w
        out_lines.append(cur)
    return out_lines or [""]


def _format_tooltip_number(v: Any, decimals: int = 2) -> str:
    """Format a scalar value cleanly for hover tooltips (defaulting to at most 2 decimal places)."""
    if v is None:
        return "(missing)"
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    if isinstance(v, (float, np.floating)):
        f = 0.0 if v == 0.0 else float(v)
        if not np.isfinite(f):
            return str(f)
        if f.is_integer() and abs(f) < 1e15:
            return str(int(f))
        low_cutoff = 10.0 ** (-decimals) if decimals > 0 else 1.0
        if low_cutoff <= abs(f) < 1e12:
            s = f"{round(f, decimals):.{decimals}f}"
            if "." in s:
                s = s.rstrip("0").rstrip(".")
            return "0" if s in ("", "-0") else s
        return f"{f:.{max(1, decimals)}g}"
    return str(v)


def _tooltip_attrs(
    tip: str,
    *,
    header: str | None = None,
    color: Color | None = None,
    cls: str = "sf-mark",
    series_id: int | None = None,
    xy: tuple[float, float] | None = None,
) -> str:
    """Serialize XML-safe ``data-sf-*`` hover attributes (preserving newlines via ``&#10;``)."""
    def esc(s: str) -> str:
        """Escape XML attribute characters and encode line breaks as ``&#10;``."""
        return xml_escape(s, {'"': "&quot;"}).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "&#10;")

    parts = [f'class="{cls}"', f'data-sf-tip="{esc(tip)}"']
    if header:
        parts.append(f'data-sf-h="{esc(header)}"')
    if color and color != "none" and not str(color).startswith("url("):
        parts.append(f'data-sf-c="{esc(str(color))}"')
    if series_id is not None:
        parts.append(f'data-sf-s="{series_id}"')
    if xy is not None:
        parts.append(f'data-sf-xy="{xy[0]:.2f},{xy[1]:.2f}"')
    return " " + " ".join(parts)


class Canvas:
    """Mutable SVG canvas.

    Coordinates are expressed in SVG user units with the origin in the top-left
    corner. Drawing methods append SVG snippets to the canvas; call :meth:`save`
    to write the SVG file or :meth:`export` to rasterize/convert with Inkscape.
    """

    def __init__(self, height: Number, width: Number, *, background: Color | None = None, font: FontInput | None = None, executables: ExecutablePaths | None = None) -> None:
        """Create a blank canvas, passing ``height`` before ``width``.

        Dimensions, positions, stroke widths and font sizes use SVG user units
        (normally CSS pixels). The background is transparent by default; pass
        ``background`` (e.g. ``"white"``) for an opaque canvas fill. ``font``
        sets the default font (a registered name, a ``.ttf``/``.otf``/``.woff``
        file path, a :class:`FontSpec`, or a face mapping).
        ``executables`` configures optional LaTeX/export commands; ordinary SVG
        needs no tools.
        """
        # self.arrowLen = 10 # Default arrow size
        self.gap = 7.5
        self.height = height
        self.width = width
        self.background = background
        self.executables = executables or ExecutablePaths()
        self.contents = []
        self.defs = []
        self.is_arrow_def_included = False
        self._arrow_defs: set[str] = set()
        # Default arrowhead shape for every directed stroke on this canvas:
        # "curved" (classic), "open" (straight chevron), "triangle" or "stealth".
        self.arrow_style: ArrowStyle = "curved"
        self._default_font: str = DEFAULT_FONT
        self.default_font = font
        self.used_fonts = set()
        self.curr_latex_eq_num = 0
        self.gradients = set()
        self.sub_figs = set()
        self.sub_fig_dims = dict()
        self.capture_rgb = re.compile(r'rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)$', re.IGNORECASE)
        self.capture_url = re.compile(r'^url\(\s*#([^\s]+)\s*\)$', re.IGNORECASE)

    def _isValidColor(self, color: Color) -> bool:
        # Check if the color is one of the named colors:
        """Recognize supported named/rgb paints and registered gradient references."""
        if color in NAMED_COLORS:
            return True
        # Check if color is specified in rgb format:
        match = self.capture_rgb.fullmatch(color)
        if match:
            r_str, g_str, b_str = match.groups()
            try:
                r = int(r_str)
                g = int(g_str)
                b = int(b_str)
                return (0 <= r <= 255) and (0 <= g <= 255) and (0 <= b <= 255)
            except ValueError:
                return False
        # Check if color is a url to a gradient:
        match = self.capture_url.fullmatch(color)
        if match:
            grad_id = match.group(1)
            if grad_id.startswith('grad_'):
                if grad_id[5:] in self.gradients:
                    return True
                else:
                    return False
            else:
                return False # invalid gradient reference
        return False

    @property
    def default_font(self) -> str:
        """Default registered font name used for text measurement and drawing on this canvas."""
        return self._default_font

    @default_font.setter
    def default_font(self, value: FontInput | None) -> None:
        """Resolve and set the default font name (auto-registering file paths or face dicts)."""
        resolved = resolve_font(value, default=DEFAULT_FONT)
        self._default_font = DEFAULT_FONT if resolved is None else resolved

    def registerFont(self, name: str, regular: str | os.PathLike[str], bold: str | os.PathLike[str] | None = None, italic: str | os.PathLike[str] | None = None, bold_italic: str | os.PathLike[str] | None = None, *, family: str | None = None, embed: bool = True, make_default: bool = False) -> FontSpec:
        """Register a TTF/OTF/WOFF font for use with ``addText(..., font=name)``.

        Fonts are measured with the actual font file, and (if ``embed``) the
        font data is embedded into saved SVGs and HTML reports/presentations via
        ``@font-face``. Registration is process-wide; ``make_default`` changes
        this canvas's default only. Missing variants fall back towards regular.
        """
        spec = register_font(name, regular, bold, italic, bold_italic, family=family, embed=embed)
        if make_default:
            self.default_font = spec.name
        return spec

    def _textLines(self, text: Any, size: Number, font: str, bold: bool, italic: bool, max_width: Number | None) -> list[str]:
        """Normalize a value or line sequence and optionally wrap using font metrics (keeping inline math tokens atomic)."""
        if isinstance(text, (list, tuple)):
            text = '\n'.join(str(t) for t in text)
        text = str(text)
        if max_width is not None:
            return _wrap_text_math_aware(text, size, max_width, font, bold, italic)
        return text.split('\n')

    def addText(self, text: Any, x: Number, y: Number, color: Color = "black", rotation: Number = 0, baseline: TextBaseline = "middle", anchor: TextAnchor = "middle", size: Number = 16, style: str | None = None, weight: str | Number | None = None, *, font: FontInput | None = None, line_height: Number = 1.2, max_width: Number | None = None, fit_width: bool = False, valign: Literal["top", "center", "bottom"] | None = None) -> tuple[float, float]:
        """Add (possibly multi-line) text at ``(x, y)``.

        ``text`` may contain ``\n`` or be a list of lines. ``max_width`` enables
        automatic word wrapping. The block is aligned as a whole according to
        ``baseline``: ``"middle"`` centres it on ``y``, ``"hanging"`` grows
        downward from ``y`` and ``"text-top"``/``"auto"`` grow upward so the
        last line sits at ``y`` (``"text-top"`` emits ``dominant-baseline="auto"`` for cross-browser consistency). Pass ``valign`` (top/center/bottom) to place
        the block independently of the per-line ``baseline``. ``font`` is a
        registered font name (see
        :meth:`registerFont`); ``fit_width`` forces each rendered line to the
        measured width via ``textLength``. Text is XML-escaped automatically.

        Returns the measured ``(width, height)`` of the text block.

        ``anchor`` selects the start, middle or end of each line at ``x``;
        ``rotation`` is clockwise degrees about ``(x, y)``. ``line_height``
        is baseline spacing in multiples of ``size``. Overlong words are not
        split. The returned height is ``line_count * line_height * size``;
        width is the maximum line advance, not a tight glyph bounding box.
        """
        # dominant-baseline: hanging, middle, text-top, auto
        # text-anchor: start, middle, end
        font_name = self.default_font if font is None else (resolve_font(font) or self.default_font)
        spec = get_font(font_name)
        bold, italic = is_bold(weight), is_italic(style)
        self.used_fonts.add(font_name)

        lines = self._textLines(text, size, font_name, bold, italic, max_width)
        widths = [_measure_text_width(line, size, font_name, bold, italic) for line in lines]
        n = len(lines)

        text_options = [f'font-family="{xml_escape(spec.css_family(), {chr(34): "&quot;"})}"', f'font-size="{size}"']
        if style is not None:
            text_options.append(f'font-style="{style}"')
        if weight is not None:
            text_options.append(f'font-weight="{weight}"')
        text_options = ' '.join(text_options)

        def length_options(i: int) -> str:
            """Return SVG textLength constraints when measured-width fitting is enabled."""
            if not fit_width or "{ref:" in lines[i] or "{cite:" in lines[i] or has_math_tokens(lines[i]):
                return ''
            return f' textLength="{widths[i]:.2f}" lengthAdjust="spacingAndGlyphs"'

        if n == 1:
            body = f'<text{length_options(0)}'
            inner = xml_escape(lines[0])
        else:
            if valign is None:
                valign = {'middle': 'center', 'hanging': 'top'}.get(baseline, 'bottom')
            if valign == 'center':
                first_dy = -(n - 1) / 2 * line_height
            elif valign == 'bottom':
                first_dy = -(n - 1) * line_height
            else:  # top
                first_dy = 0
            spans = [f'<tspan x="0" dy="{first_dy:.2f}em"{length_options(0)}>{xml_escape(lines[0])}</tspan>']
            spans += [f'<tspan x="0" dy="{line_height}em"{length_options(i)}>{xml_escape(lines[i])}</tspan>' for i in range(1, n)]
            body = '<text'
            inner = ''.join(spans)
        dom_baseline = "auto" if baseline == "text-top" else baseline
        self.contents.append(f'{body} fill="{color}" transform="translate({x:.2f} {y:.2f}) rotate({rotation:.2f})" dominant-baseline="{dom_baseline}" text-anchor="{anchor}" {text_options}>{inner}</text>')
        return (max(widths, default=0.0), n * line_height * size)

    def addMultiLineText(self, lines: Sequence[Any], x: Number, y: Number, color: Color = "black", rotation: Number = 0, baseline: TextBaseline = "middle", anchor: TextAnchor = "middle", size: Number = 16, style: str | None = None, weight: str | Number | None = None, **kwargs: Any) -> tuple[float, float]:
        """Deprecated: :meth:`addText` now accepts lists and ``\\n`` directly."""
        if not lines:
            return (0.0, 0.0)
        return self.addText(list(lines), x, y, color, rotation, baseline, anchor, size, style, weight, **kwargs)

    def _fontFaceCss(self, fonts: Iterable[str] | None = None) -> str:
        """Return embedding CSS for used file-backed faces whose embed flag is set."""
        return font_face_css(self.used_fonts if fonts is None else fonts)

    # ------------------------------------------------------------------ #
    # Strokes and arrowheads
    # ------------------------------------------------------------------ #
    #
    # Every stroked primitive (lines, curves, paths, arcs, edges) goes through
    # the same pipeline:
    #   1. `_arrowEnds` decodes `directed` into (start, end) flags;
    #   2. `_arrowMetrics` sizes the head from the line thickness and style;
    #   3. the geometry is trimmed so the stroke ends *inside* the head (a butt
    #      line end would otherwise poke out past a pointed tip);
    #   4. `_emitStroke` writes the stroke and heads, grouping them when
    #      translucent so overlaps are not darkened twice.

    def _arrowEnds(self, directed: Directed) -> tuple[bool, bool]:
        # Decodes the `directed` argument into (arrow at start, arrow at end).
        """Decode directed into start/end flags, rejecting unsupported values."""
        if directed is True or directed == 'end':
            return (False, True)
        if directed is False or directed is None:
            return (False, False)
        if directed == 'start':
            return (True, False)
        if directed == 'both':
            return (True, True)
        raise ValueError(f"invalid directed value {directed!r}: use True/False, 'start', 'end' or 'both'")

    def _arrowMetrics(self, thickness: Number, arrow_size: Number, arrow_style: ArrowStyle | None) -> tuple[str, float, float, float]:
        # Returns (style, scale, tip_back, line_back): the head is the unit shape
        # scaled by `scale`; its tip is moved back by `tip_back` so stroked heads
        # don't overshoot the target point; the stroke is shortened by `line_back`.
        """Return head style, scale, tip setback and stroke setback in user units."""
        style = self.arrow_style if arrow_style is None else arrow_style
        if style not in ARROW_SHAPES:
            raise ValueError(f"invalid arrow style {style!r}: supported styles are {', '.join(ARROW_SHAPES)}")
        scale = float(arrow_size) * max(1.0, float(thickness) / 2)
        if ARROW_SHAPES[style][1]:  # filled: tip exact, stroke ends mid-head
            return style, scale, 0.0, 5.0 * scale
        return style, scale, float(thickness) / 2, float(thickness)

    def _arrowLength(self, thickness: Number, arrow_size: Number = 1, arrow_style: ArrowStyle | None = None) -> float:
        """Distance from the target point back to the rear of the drawn head.

        Includes the round stroke caps of stroked heads, so nothing placed
        further than this behind the tip can touch the arrowhead.
        """
        style, scale, tip_back, _ = self._arrowMetrics(thickness, arrow_size, arrow_style)
        length = 10.0 * scale
        return length if ARROW_SHAPES[style][1] else length + 2 * tip_back

    def _arrowheadMarkup(self, x: Number, y: Number, theta: Number, thickness: Number, color: Color, opacity: Number, style: str, scale: float, tip_back: float) -> str:
        """Build a reusable arrowhead instance, defining its outline on first use."""
        def_id = 'arrow' if style == 'curved' else f'arrow_{style}'
        if def_id not in self._arrow_defs:
            self.defs.append(f'<path id="{def_id}" d="{ARROW_SHAPES[style][0]}"/>')
            self._arrow_defs.add(def_id)
            self.is_arrow_def_included = True
        rad = np.deg2rad(theta)
        x, y = x - tip_back * np.cos(rad), y - tip_back * np.sin(rad)
        if ARROW_SHAPES[style][1]:
            paint = f'fill="{color}" stroke="none"'
        else:
            paint = f'stroke="{color}" stroke-width="{thickness / scale:.4f}" stroke-linejoin="round" stroke-linecap="round" fill="none"'
        return f'<use xlink:href="#{def_id}" transform="translate({x:.2f} {y:.2f}) rotate({theta:.2f}) scale({scale:.4f} {scale:.4f})" {paint} opacity="{opacity}"/>'

    def addArrowhead(self, x: Number, y: Number, angle: Number, color: Color = 'black', thickness: Number = 1, opacity: Number = 1, arrow_size: Number = 1, arrow_style: ArrowStyle | None = None) -> None:
        """Draw a standalone arrowhead with its tip at ``(x, y)``.

        ``angle`` is the direction the arrow points, in degrees clockwise from
        the +x axis (SVG convention). The head is sized for a line of the given
        ``thickness`` (see :attr:`arrow_style` for the available shapes).
        """
        style, scale, tip_back, _ = self._arrowMetrics(thickness, arrow_size, arrow_style)
        self.contents.append(self._arrowheadMarkup(x, y, angle, thickness, color, opacity, style, scale, tip_back))

    def _addArrow(self, x: Number, y: Number, theta: Number, thickness: Number = 2, color: Color = 'black', opacity: Number = 1, size: Number = 1) -> None:
        # Kept for backwards compatibility; use addArrowhead.
        """Legacy wrapper for addArrowhead using the canvas default head style."""
        self.addArrowhead(x, y, theta, color, thickness, opacity, size)

    def _emitStroke(self, shape: str, color: Color, thickness: Number, opacity: Number, dashed: bool | str = False, fill: Color = 'none', heads: Sequence[tuple[Number, Number, Number]] = (), arrow: tuple[str, float, float] | None = None) -> None:
        # `shape` is an unterminated SVG element, e.g. '<path d="..."'.
        """Append a styled SVG stroke and optional heads, sharing group opacity."""
        grouped = bool(heads) and opacity < 1
        op = 1 if grouped else opacity
        if isinstance(dashed, str):
            dash = f' stroke-dasharray="{dashed}"' if dashed else ''
        else:
            dash = ' stroke-dasharray="4"' if dashed else ''
        elements = [f'{shape} stroke="{color}" stroke-width="{thickness}" fill="{fill}" opacity="{op}"{dash}/>']
        if heads:
            style, scale, tip_back = arrow
            elements += [self._arrowheadMarkup(x, y, theta, thickness, color, op, style, scale, tip_back) for (x, y, theta) in heads]
        if grouped:
            self.contents.append(f'<g opacity="{opacity}">' + ''.join(elements) + '</g>')
        else:
            self.contents.extend(elements)

    @staticmethod
    def _deCasteljau(ctrl: Sequence[Point], t: float) -> tuple[list[Point], list[Point]]:
        # Splits a Bezier curve of any degree at parameter t.
        """Split Bezier controls at t and return the left and right control lists."""
        pts = [np.asarray(p, dtype=float) for p in ctrl]
        left, right = [pts[0]], [pts[-1]]
        while len(pts) > 1:
            pts = [(1 - t) * a + t * b for a, b in zip(pts[:-1], pts[1:])]
            left.append(pts[0])
            right.append(pts[-1])
        return [tuple(p) for p in left], [tuple(p) for p in reversed(right)]

    @classmethod
    def _trimBezier(cls, ctrl: Sequence[Point], distance: float, at_end: bool = True) -> list[Point]:
        # Shortens a Bezier segment (degree >= 1) by `distance` of arc length at
        # one end, never removing more than 45% of the segment.
        """Shorten one Bezier end by approximate arc length, capped at 45 percent."""
        if distance <= 0:
            return list(ctrl)
        ts = np.linspace(0, 1, 65)
        samples = np.array([cls._deCasteljau(ctrl, t)[0][-1] for t in ts])
        cum = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(samples, axis=0).T))])
        total = cum[-1]
        if total == 0:
            return list(ctrl)
        distance = min(distance, 0.45 * total)
        if at_end:
            t = float(np.interp(total - distance, cum, ts))
            return cls._deCasteljau(ctrl, t)[0]
        t = float(np.interp(distance, cum, ts))
        return cls._deCasteljau(ctrl, t)[1]

    def _tangentAngle(self, ctrl: Sequence[Point], at_end: bool = True, lookback: float = 0.0) -> Number:
        # Direction (degrees) in which a Bezier segment leaves its end (or start)
        # point. When `lookback > 0` on a curved segment, returns the secant angle
        # from the point `lookback` in arc length behind the tip to the tip so an
        # arrowhead of that length sits symmetrically around the entering curve.
        """Return a Bezier endpoint secant or tangent angle, reversed at the start."""
        pts = list(ctrl) if at_end else list(ctrl)[::-1]
        tip = pts[-1]
        if lookback > 0 and len(ctrl) > 2:
            trimmed = self._trimBezier(ctrl, lookback, at_end=at_end)
            back = trimmed[-1] if at_end else trimmed[0]
            if np.hypot(tip[0] - back[0], tip[1] - back[1]) > 1e-9:
                return self._getRot(back[0], back[1], tip[0], tip[1])
        for p in reversed(pts[:-1]):
            if np.hypot(tip[0] - p[0], tip[1] - p[1]) > 1e-9:
                return self._getRot(p[0], p[1], tip[0], tip[1])
        return 0

    def _strokeSegments(self, segments: list[list[Point]], color: Color, thickness: Number, closed: bool, fill: Color, opacity: Number, directed: Directed, dashed: bool, arrow_size: Number, arrow_style: ArrowStyle | None) -> None:
        # Draws a chain of Bezier segments (2 points = line, 3 = quadratic,
        # 4 = cubic) with optional arrowheads at either end.
        """Serialize line/quadratic/cubic segments, trimming open ends for arrows."""
        start, end = self._arrowEnds(directed)
        heads: list[tuple[Number, Number, Number]] = []
        arrow = None
        if start or end:
            style, scale, tip_back, line_back = self._arrowMetrics(thickness, arrow_size, arrow_style)
            head_len = 10.0 * scale + tip_back
            arrow = (style, scale, tip_back)
            segments = [list(s) for s in segments]
            end_seg, start_seg = segments[-1], segments[0]
            if end:
                heads.append((*end_seg[-1], self._tangentAngle(end_seg, at_end=True, lookback=head_len)))
                if not closed:
                    segments[-1] = self._trimBezier(segments[-1], line_back, at_end=True)
            if start:
                heads.append((*start_seg[0], self._tangentAngle(start_seg, at_end=False, lookback=head_len)))
                if not closed:
                    segments[0] = self._trimBezier(segments[0], line_back, at_end=False)
        commands = {2: 'L', 3: 'Q', 4: 'C'}
        d = [f'M{segments[0][0][0]:.2f} {segments[0][0][1]:.2f}']
        for seg in segments:
            if len(seg) not in commands:
                raise ValueError("path segments must have 2, 3 or 4 points")
            d.append(commands[len(seg)] + ' '.join(f'{float(px):.2f} {float(py):.2f}' for (px, py) in seg[1:]))
        if closed:
            d.append('Z')
        self._emitStroke(f'<path d="{" ".join(d)}"', color, thickness, opacity, dashed, fill, heads, arrow)

    def addLine(self, x1: Number, y1: Number, x2: Number, y2: Number, color: Color = "black", thickness: Number = 1, dashed: bool = False, directed: Directed = False, opacity: Number = 1, label: Any | None = None, text_color: Color = "black", text_size: Number = 16, text_style: str | None = None, arrow_size: Number = 1, latex: bool = False, *, arrow_style: ArrowStyle | None = None, label_gap: Number = 0.4) -> Number:
        """Draw a straight line and optionally add arrowheads and a label.

        ``directed`` is ``True``/``"end"`` (arrow at ``(x2, y2)``), ``"start"``,
        ``"both"`` or ``False``. ``arrow_size`` scales the head relative to its
        default size for this ``thickness``; ``arrow_style`` overrides the
        canvas-wide :attr:`arrow_style`. ``label_gap`` is the label offset from the
        line in units of ``text_size``. Returns the line angle in degrees.
        """
        theta = self._getRot(x1, y1, x2, y2)
        start, end = self._arrowEnds(directed)
        (a1, b1), (a2, b2) = (x1, y1), (x2, y2)
        heads: list[tuple[Number, Number, Number]] = []
        arrow = None
        if start or end:
            style, scale, tip_back, line_back = self._arrowMetrics(thickness, arrow_size, arrow_style)
            arrow = (style, scale, tip_back)
            if end:
                heads.append((x2, y2, theta))
                (a2, b2) = self._trimBezier([(a1, b1), (a2, b2)], line_back, at_end=True)[-1]
            if start:
                heads.append((x1, y1, theta + 180))
                (a1, b1) = self._trimBezier([(a1, b1), (a2, b2)], line_back, at_end=False)[0]
        self._emitStroke(f'<line x1="{a1:.2f}" y1="{b1:.2f}" x2="{a2:.2f}" y2="{b2:.2f}"', color, thickness, opacity, dashed, 'none', heads, arrow)

        if label is not None:
            # Keep the text upright-ish and offset it along *its own* "up"
            # direction; the block grows that way, away from the line.
            rot = theta if -90 < theta < 90 else theta - 180
            ux, uy = np.sin(np.deg2rad(rot)), -np.cos(np.deg2rad(rot))
            gap = float(text_size) * float(label_gap)
            (x3, y3) = ((x1 + x2) / 2 + gap * ux, (y1 + y2) / 2 + gap * uy)
            if latex:
                self.addLaTeX(label, x3, y3, scale=(text_size)/16, rot=rot, baseline="text-top", anchor="middle", color=text_color)
            else:
                self.addText(label, x3, y3, text_color, rot, "auto", "middle", text_size, text_style)

        return theta

    def addCurvedLine(self, x1: Number, y1: Number, x2: Number, y2: Number, curvature: Number, color: Color = "black", thickness: Number = 1, dashed: bool = False, directed: Directed = False, opacity: Number = 1, label: Any | None = None, text_color: Color = "black", text_size: Number = 16, text_style: str | None = None, arrow_size: Number = 1, latex: bool = False, *, arrow_style: ArrowStyle | None = None, label_gap: Number = 0.4) -> Point:
        """Draw a quadratic Bezier curve and return its control point.

        ``curvature`` offsets the control point from the chord midpoint in user
        units; the curve midpoint moves half that distance. For a horizontal
        chord positive curvature bends upward; for a vertical chord it bends
        right. Zero draws a straight line. Stroke, label and arrow options
        have the same meaning as in :meth:`addLine`.
        """
        (cx, cy) = self._getControlPoint(x1, y1, x2, y2, curvature)
        if curvature == 0:
            self.addLine(x1, y1, x2, y2, color, thickness, dashed, directed, opacity, label, text_color, text_size, text_style, arrow_size, latex, arrow_style=arrow_style, label_gap=label_gap)
        else:
            self._strokeSegments([[(x1, y1), (cx, cy), (x2, y2)]], color, thickness, False, 'none', opacity, directed, dashed, arrow_size, arrow_style)
            if label is not None:
                self._curvedLabel(x1, y1, x2, y2, curvature, label, text_color, text_size, text_style, latex, label_gap)
        return (cx, cy)

    def _curvedLabel(self, x1: Number, y1: Number, x2: Number, y2: Number, curvature: Number, label: Any, text_color: Color, text_size: Number, text_style: str | None, latex: bool, label_gap: Number) -> None:
        # Places a label just outside the apex of a quadratic curve whose
        # control point is offset `curvature` from the chord midpoint.
        """Place a label beyond a quadratic apex with outward block growth."""
        nx, ny = self._perpUnit(x1, y1, x2, y2)
        side = 1 if curvature > 0 else -1
        ox, oy = side * nx, side * ny                     # outward from the apex
        alpha = self._getRot(x1, y1, x2, y2)
        rot = alpha if -90 < alpha < 90 else alpha - 180
        ux, uy = np.sin(np.deg2rad(rot)), -np.cos(np.deg2rad(rot))  # text "up"
        # Grow the (possibly multi-line) block away from the curve: upward in
        # the text's frame if "outward" is the text's up, otherwise downward.
        baseline = "text-top" if ox * ux + oy * uy > 0 else "hanging"
        extra = float(text_size) * float(label_gap)
        x3 = (x1 + x2) / 2 + nx * curvature / 2 + ox * extra
        y3 = (y1 + y2) / 2 + ny * curvature / 2 + oy * extra
        if latex:
            self.addLaTeX(label, x3, y3, scale=(text_size)/16, rot=rot, baseline=baseline, anchor="middle", color=text_color)
        else:
            self.addText(label, x3, y3, text_color, rot, "auto" if baseline == "text-top" else baseline, "middle", text_size, text_style)

    @staticmethod
    def _perpUnit(x1: Number, y1: Number, x2: Number, y2: Number) -> Point:
        # Unit normal used for curvature offsets (positive curvature bends
        # towards this side of the chord from (x1, y1) to (x2, y2)).
        """Return the curvature normal: upward for nonvertical chords, right for vertical."""
        if x2 - x1 != 0:
            m = (y2 - y1) / (x2 - x1)
            return (m / np.sqrt(1 + m**2), -1 / np.sqrt(1 + m**2))
        return (1.0, 0.0)

    def _getControlPoint(self, x1: Number, y1: Number, x2: Number, y2: Number, c: Number) -> Point:
        """Offset a chord midpoint by c along the library curvature normal."""
        nx, ny = self._perpUnit(x1, y1, x2, y2)
        return ((x1 + x2) / 2 + c * nx, (y1 + y2) / 2 + c * ny)

    def _getRot(self, x1: Number, y1: Number, x2: Number, y2: Number) -> Number:
        """Return the SVG direction from one point to another in clockwise degrees."""
        if x2 - x1 == 0:
            theta = 90 * np.sign(y2 - y1)
        elif x2 - x1 > 0:
            theta = np.arctan((y2 - y1) / (x2 - x1)) * 180 / np.pi
        else:
            theta = 180 + np.arctan((y2 - y1) / (x2 - x1)) * 180 / np.pi
        return theta # -90 <= theta <= 270

    def addRectangle(self, height: Number, width: Number, x: Number, y: Number, color: Color = "none", border: Color = "black", thickness: Number = 1, rotation: Number = 0, opacity: Number = 1, corner_radius: Number = 0) -> None:
        """Add a rectangle with its local top-left corner at ``(x, y)``.

        ``height`` precedes ``width``. ``rotation`` is clockwise in degrees
        about that corner; ``corner_radius`` rounds the corners. ``color``
        is the fill, ``border`` the stroke (``"none"`` disables either),
        ``thickness`` is in user units and ``opacity`` normally lies in [0, 1].
        """
        self.contents.append(f'<rect width="{width}" height="{height}" fill="{color}" stroke="{border}" stroke-width="{thickness}" transform="translate({x:.2f} {y:.2f}) rotate({rotation:.2f})" opacity="{opacity}" rx="{corner_radius}"/>')

    def addCircle(self, x: Number, y: Number, radius: Number, color: Color = "none", border: Color = "black", thickness: Number = 1, opacity: Number = 1) -> None:
        """Add a circle centered at ``(x, y)`` with a user-unit radius.

        ``color`` fills the shape; ``border`` and ``thickness`` set its outline.
        Use ``"none"`` for no fill or stroke. ``opacity`` applies to both.
        """
        self.contents.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{radius:.2f}" fill="{color}" stroke="{border}" stroke-width="{thickness}" opacity="{opacity}"/>')

    def addEllipse(self, x: Number, y: Number, a: Number, b: Number, color: Color = "none", border: Color = "black", thickness: Number = 1, rotation: Number = 0, opacity: Number = 1) -> None:
        """Add an ellipse centered at ``(x, y)`` with radii ``a`` and ``b``.

        ``a`` is the horizontal radius and ``b`` the vertical radius before
        clockwise ``rotation`` (degrees about the center). Fill/outline options
        match :meth:`addCircle`; dimensions are radii, not diameters.
        """
        self.contents.append(f'<ellipse transform="translate({x:.2f} {y:.2f}) rotate({rotation:.2f})" rx="{a:.2f}" ry="{b:.2f}" fill="{color}" stroke="{border}" stroke-width="{thickness}" opacity="{opacity}"/>')

    def addPolygon(self, points: Sequence[Point], color: Color = "none", border: Color = "black", thickness: Number = 1, opacity: Number = 1) -> None:
        """Add a polygon through canvas-space ``(x, y)`` pairs in order.

        The last point is joined to the first automatically. ``color`` sets
        the fill, ``border`` the outline, and ``opacity`` applies to both.
        """
        p_str = [f'{float(p[0]):.2f},{float(p[1]):.2f}' for p in points]
        p_str = ' '.join(p_str)
        self.contents.append(f'<polygon points="{p_str}" fill="{color}" stroke="{border}" stroke-width="{thickness}" opacity="{opacity}"/>')

    def addImage(self, source: Any, x: Number, y: Number, width: Number | None = None, height: Number | None = None, *, anchor: TextAnchor = "start", baseline: PositionBaseline = "hanging", rotation: Number = 0, opacity: Number = 1, fit: ImageFit = "contain", smooth: bool = True, mime: str | None = None) -> tuple[float, float]:
        """Embed a raster image (base64 ``data:`` URI) and return its ``(width, height)`` box.

        ``source`` may be a file path (PNG, JPEG, GIF, WebP, BMP or SVG), raw
        image ``bytes``, an existing ``data:`` URI, a NumPy array (``(H, W)``,
        ``(H, W, 3)`` or ``(H, W, 4)``; floats are 0..1) or a PIL image. The
        bytes are inlined, so the SVG and any HTML report/presentation built
        from it stay a single self-contained file; remote URLs are rejected.

        With neither ``width`` nor ``height`` the image is drawn at its pixel
        size (1 px = 1 user unit); with only one, the other follows the aspect
        ratio. When both are given, ``fit`` decides how the picture fills the
        box: ``"contain"`` letterboxes, ``"cover"`` crops, ``"stretch"``
        distorts. ``anchor`` (start/middle/end) and ``baseline``
        (hanging=top, middle, text-top=bottom) choose which point of the box
        sits at ``(x, y)``; ``rotation`` is clockwise degrees about it.
        ``smooth=False`` keeps hard pixel edges (useful for small arrays).
        ``mime`` overrides format detection for unusual inputs.
        """
        uri, px = image_data_uri(source, mime)
        aspect = (px[0] / px[1]) if px and px[1] else None
        if width is None and height is None:
            if px is None:
                raise ValueError("image size is unknown (e.g. SVG); pass width and/or height")
            w, h = float(px[0]), float(px[1])
        elif width is None:
            h = float(height)
            if aspect is None:
                raise ValueError("image size is unknown (e.g. SVG); pass both width and height")
            w = h * aspect
        elif height is None:
            w = float(width)
            if aspect is None:
                raise ValueError("image size is unknown (e.g. SVG); pass both width and height")
            h = w / aspect
        else:
            w, h = float(width), float(height)
        if w <= 0 or h <= 0:
            raise ValueError("image width and height must be positive")
        par = {"contain": "xMidYMid meet", "cover": "xMidYMid slice", "stretch": "none"}.get(fit)
        if par is None:
            raise ValueError(f"invalid fit: {fit}. supported values are: contain, cover, stretch.")
        dx, dy = self._getRotShift(w, h, 1, rotation, baseline, anchor)
        href = xml_escape(uri, {'"': '&quot;'})
        render = '' if smooth else ' image-rendering="optimizeSpeed" style="image-rendering:pixelated"'
        alpha = '' if opacity == 1 else f' opacity="{opacity}"'
        self.contents.append(
            f'<image x="0" y="0" width="{w:.2f}" height="{h:.2f}" preserveAspectRatio="{par}"'
            f' transform="translate({float(x) + dx:.2f} {float(y) + dy:.2f}) rotate({float(rotation):.2f})"'
            f'{alpha}{render} xlink:href="{href}"/>'
        )
        return w, h
    
    def addLinePath(self, points: Sequence[Point], color: Color = "black", thickness: Number = 1, closed: bool = False, fill: Color = "none", opacity: Number = 1, directed: Directed = False, dashed: bool = False, arrow_size: Number = 1, *, arrow_style: ArrowStyle | None = None) -> None:
        """Draw a polyline through at least two canvas-space ``points``.

        ``closed=True`` adds a straight closing segment. ``color`` is the
        stroke and ``fill`` the interior paint; SVG implicitly closes an open
        path for filling. Arrow options match :meth:`addLine`. Raises
        ``ValueError`` for fewer than two points.
        """
        n = len(points)
        if n < 2:
            raise ValueError("failed to add line path. number of points should be >= 2.")
        segments = [[points[i], points[i + 1]] for i in range(n - 1)]
        self._strokeSegments(segments, color, thickness, closed, fill, opacity, directed, dashed, arrow_size, arrow_style)

    def addQuadraticPath(self, points: Sequence[Point], control_points: Sequence[Point], color: Color = 'black', thickness: Number = 1, closed: bool = False, fill: Color = 'none', opacity: Number = 1, directed: Directed = False, dashed: bool = False, arrow_size: Number = 1, *, arrow_style: ArrowStyle | None = None) -> None:
        """Draw quadratic Bezier segments through canvas-space ``points``.

        Segment i joins ``points[i]`` to ``points[i+1]`` using
        ``control_points[i]``. At least two points and exactly
        ``len(points)-1`` controls are required, otherwise ``ValueError``
        is raised. ``closed=True`` adds a straight closing segment.
        Stroke/fill/arrow options match :meth:`addLinePath`.
        """
        num_points = len(points)
        num_control_points = len(control_points)
        if num_points - 1 != num_control_points or num_points < 2:
            raise ValueError("failed to add quadratic path")
        segments = [[points[i], control_points[i], points[i + 1]] for i in range(num_points - 1)]
        self._strokeSegments(segments, color, thickness, closed, fill, opacity, directed, dashed, arrow_size, arrow_style)
    
    def addCubicPath(self, points: Sequence[Point], control_points_1: Sequence[Point], control_points_2: Sequence[Point], color: Color = 'black', thickness: Number = 1, closed: bool = False, fill: Color = 'none', opacity: Number = 1, directed: Directed = False, dashed: bool = False, arrow_size: Number = 1, *, arrow_style: ArrowStyle | None = None) -> None:
        """Draw cubic Bezier segments through canvas-space ``points``.

        Segment i uses ``control_points_1[i]`` near its start and
        ``control_points_2[i]`` near its end. Each control list must contain
        ``len(points)-1`` entries and at least two points are required;
        mismatches raise ``ValueError``. ``closed=True`` adds a straight
        closing segment. Other options match :meth:`addLinePath`.
        """
        num_points = len(points)
        num_control_points_1 = len(control_points_1)
        num_control_points_2 = len(control_points_2)

        if (num_points - 1 != num_control_points_1) or (num_points - 1 != num_control_points_2) \
            or num_control_points_1 != num_control_points_2 or num_points < 2:
            raise ValueError("failed to add cubic path")
        segments = [[points[i], control_points_1[i], control_points_2[i], points[i + 1]] for i in range(num_points - 1)]
        self._strokeSegments(segments, color, thickness, closed, fill, opacity, directed, dashed, arrow_size, arrow_style)

    def addCurve(self, points: Sequence[Point], color: Color = 'black', thickness: Number = 1, closed: bool = False, fill: Color = 'none', opacity: Number = 1, directed: Directed = False, dashed: bool = False, arrow_size: Number = 1, *, arrow_style: ArrowStyle | None = None) -> None:
        """Interpolate canvas-space points with a smooth cubic Bezier spline.

        Open curves need at least two points and use natural end conditions;
        ``closed=True`` needs at least three and fits a periodic smooth seam.
        Do not repeat the first point to close the curve. Insufficient points
        raise ``ValueError``. Interpolation may overshoot between samples.
        Stroke/fill/arrow options match :meth:`addLinePath`.
        """
        curve_points = list(points)
        a, b = self._fitBezierCurve(curve_points, closed=closed)
        if closed:
            self.addCubicPath(curve_points + [curve_points[0]], a, b, color=color, thickness=thickness, directed=directed, fill=fill, opacity=opacity, dashed=dashed, arrow_size=arrow_size, arrow_style=arrow_style)
        else:
            self.addCubicPath(curve_points, a, b, color=color, thickness=thickness, directed=directed, fill=fill, opacity=opacity, dashed=dashed, arrow_size=arrow_size, arrow_style=arrow_style)
    
    def addCircularArc(self, x: Number, y: Number, r: Number, theta1: Number, theta2: Number, color: Color = 'black', thickness: Number = 1, fill: Color = 'none', opacity: Number = 1, directed: Directed = False, dashed: bool = False, arrow_size: Number = 1, *, arrow_style: ArrowStyle | None = None) -> None:
        """Draw an arc centered at ``(x, y)`` with user-unit radius ``r``.

        Angles are clockwise degrees from +x: 0 is right and 90 is down.
        Increasing angles sweep clockwise; decreasing angles reverse it.
        Use a sweep smaller than 360 degrees; draw a circle or multiple arcs
        for a full revolution. ``fill`` closes the interior with a chord,
        not radii. Other options match :meth:`addLinePath`.
        """
        def point(theta: Number) -> Point:
            """Convert a clockwise circle angle in degrees to a canvas point."""
            return (x + r * np.cos(theta * np.pi / 180), y + r * np.sin(theta * np.pi / 180))
        sgn = -1 if theta1 > theta2 else 1
        start, end = self._arrowEnds(directed)
        heads: list[tuple[Number, Number, Number]] = []
        arrow = None
        t1, t2 = theta1, theta2
        if start or end:
            style, scale, tip_back, line_back = self._arrowMetrics(thickness, arrow_size, arrow_style)
            head_len = 10.0 * scale + tip_back
            arrow = (style, scale, tip_back)
            # Trim by arc length, keeping at least 10% of the sweep.
            max_trim = 0.45 * abs(theta2 - theta1)
            trim = min(line_back / r * 180 / np.pi, max_trim) if r > 0 else 0
            head_sweep = min(head_len / r * 180 / np.pi, max_trim) if r > 0 else 0
            if end:
                heads.append((*point(theta2), theta2 + 90 * sgn - sgn * head_sweep / 2))
                t2 = theta2 - sgn * trim
            if start:
                heads.append((*point(theta1), theta1 - 90 * sgn + sgn * head_sweep / 2))
                t1 = theta1 + sgn * trim
        (x1, y1), (x2, y2) = point(t1), point(t2)
        largeArcFlag = 1 if abs(t2 - t1) > 180 else 0
        sweepFlag = 0 if sgn < 0 else 1
        self._emitStroke(f'<path d="M {x1:.2f} {y1:.2f} A {r:.2f} {r:.2f} 0 {largeArcFlag} {sweepFlag} {x2:.2f} {y2:.2f}"', color, thickness, opacity, dashed, fill, heads, arrow)
    
    def _getRotShift(self, W: Number, H: Number, scale: Number, rot: Number, baseline: PositionBaseline, anchor: TextAnchor) -> Point:
        # Outputs how much we should shift a rectangle before applying rotation in order to obtain the same effect as changing the axis of rotation.
        # Useful for rotating latex equations.
        """Return the scaled/rotated translation for a chosen rectangle alignment."""
        p = [0, 0]
        if baseline == "middle":
            p[1] = H/2
        elif baseline == "text-top":
            p[1] = H
        elif baseline == 'hanging':
            p[1] = 0
        else:
            raise ValueError(f"invalid baseline: {baseline}. supported baselines are: middle, text-top, hanging.")

        if anchor == "start":
            p[0] = 0
        elif anchor == "middle":
            p[0] = W/2
        elif anchor == "end":
            p[0] = W
        else:
            raise ValueError(f"invalid anchor: {anchor}. supported anchors are: start, middle, end.")

        if rot == 0:
            dx, dy = -p[0] * scale, -p[1] * scale
        else:
            if (p[0] != 0):
                angle = np.arctan(p[1] / p[0]) + rot * np.pi / 180
            else:
                angle = np.pi/2 + rot * np.pi / 180
            r = np.sqrt(p[0]**2 + p[1]**2)
            dx, dy = -r * np.cos(angle) * scale, -r * np.sin(angle) * scale
        return dx, dy

    @staticmethod
    def _recolorLatexSvg(svg: str, color: Color) -> str:
        """Replace non-``none`` fill and stroke paints inside compiled LaTeX SVG markup."""
        return re.sub(
            r'\b(fill|stroke)=(["\'])(?!none\2)(.+?)\2',
            lambda m: f"{m.group(1)}={m.group(2)}{color}{m.group(2)}",
            svg,
        )

    def addLaTeX(self, tex: str, x: Number, y: Number, scale: Number = 1, rot: Number = 0, baseline: PositionBaseline = "middle", anchor: TextAnchor = "middle", color: Color = "black", backend: SvgBackend = "inkscape") -> None:
        """Render LaTeX math at ``(x, y)`` using external commands.

        Pass math source without dollar delimiters, using raw Python strings
        for backslashes. Requires pdflatex (standalone, amsmath, amssymb) and
        the selected backend: inkscape, dvisvgm or pdf2svg. ``scale`` multiplies
        the rendered dimensions; ``rot`` is clockwise degrees. ``baseline``
        selects top (hanging), center (middle) or bottom (text-top); ``anchor``
        selects left/start, center/middle or right/end before rotation.

        Temporary conversion files are removed automatically. Missing commands
        raise ``FileNotFoundError``; failing conversions raise ``RuntimeError``.
        Compiled expressions are cached in memory for the current process.
        """
        # baseline: hanging, middle, text-top
        # anchor: start, middle, end
        svg, W, H = tex2svg(tex, self.curr_latex_eq_num, backend=backend, executables=self.executables)
        self.curr_latex_eq_num += 1
        dx, dy = self._getRotShift(W, H, scale, rot, baseline, anchor)
        if color == 'black':
            latex_color = ''
        else:
            latex_color = f'fill="{color}"'
            svg = self._recolorLatexSvg(svg, color)
        self.contents.append(f'<g transform="translate({x+dx} {y+dy}) rotate({rot}) scale({scale})" {latex_color}>\n<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{W}" height="{H}" viewBox="0 0 {W} {H}">\n{svg}\n</svg>\n</g>')

    def addTable(
        self,
        data: Any,
        x: Number,
        y: Number,
        *,
        width: Number | None = None,
        height: Number | None = None,
        headers: Sequence[str] | bool | None = None,
        columns: Sequence[str] | None = None,
        col_widths: Sequence[Number] | None = None,
        align: TableAlign | Sequence[TableAlign] | Mapping[Any, TableAlign] | None = None,
        decimals: int | None = 2,
        formats: Mapping[Any, Any] | Sequence[Any] | None = None,
        missing: str = "\u2014",
        scale: Number = 1,
        rot: Number = 0,
        baseline: PositionBaseline = "middle",
        anchor: TextAnchor = "middle",
        style: TableStyle | None = None,
        lines: TableLines | None = None,
        header_fill: Color | None = None,
        header_color: Color | None = None,
        row_fill: Color | None = None,
        stripe_fill: Color | None = None,
        text_color: Color | None = None,
        line_color: Color | None = None,
        header_line_color: Color | None = None,
        outer_border: Color | None = None,
        thickness: Number | None = None,
        header_thickness: Number | None = None,
        outer_thickness: Number | None = None,
        corner_radius: Number | None = None,
        row_lines: bool | None = None,
        col_lines: bool | None = None,
        outer_lines: bool | None = None,
        header_line: bool | None = None,
        font_size: Number | None = None,
        header_size: Number | None = None,
        font: FontInput | None = None,
        pad_x: Number | None = None,
        pad_y: Number | None = None,
        bold_rows: Sequence[int] | None = None,
        row_fills: Mapping[int, Color] | None = None,
        caption: str | None = None,
        caption_position: CaptionPosition = "top",
        caption_size: Number | None = None,
        caption_color: Color | None = None,
    ) -> tuple[float, float]:
        """Draw a customizable vector SVG table at ``(x, y)`` and return ``(width, height)``.

        ``data`` may be a pandas/polars DataFrame, a column ``dict``, a sequence
        of row ``dict`` mappings, or a 2D sequence / NumPy array. Positioning
        follows :meth:`addLaTeX` and :meth:`addSubFig`: ``anchor`` selects
        ``"start"`` (left), ``"middle"`` (center) or ``"end"`` (right);
        ``baseline`` selects ``"hanging"`` (top), ``"middle"`` (center) or
        ``"text-top"`` (bottom); ``scale`` multiplies the rendered dimensions and
        ``rot`` rotates clockwise in degrees about ``(x, y)``.

        Pass a :class:`~svgflow.TableStyle` via ``style=`` or override individual
        rule/color/padding options directly (``lines="booktabs" | "horizontal" |
        "grid" | "outer" | "none"``, ``header_fill``, ``stripe_fill``,
        ``line_color``, ``thickness``, ``corner_radius``, ``bold_rows``, etc.).
        Numeric columns default to right alignment and ``decimals=2``.
        """
        norm = normalize_table(
            data,
            headers=headers,
            columns=columns,
            align=align,
            decimals=decimals,
            formats=formats,
            missing=missing,
        )
        resolved_style = resolve_table_style(
            style,
            {
                "lines": lines,
                "header_fill": header_fill,
                "header_color": header_color,
                "row_fill": row_fill,
                "stripe_fill": stripe_fill,
                "text_color": text_color,
                "line_color": line_color,
                "header_line_color": header_line_color,
                "outer_border": outer_border,
                "thickness": thickness,
                "header_thickness": header_thickness,
                "outer_thickness": outer_thickness,
                "corner_radius": corner_radius,
                "row_lines": row_lines,
                "col_lines": col_lines,
                "outer_lines": outer_lines,
                "header_line": header_line,
                "font_size": font_size,
                "header_size": header_size,
                "font": font,
                "pad_x": pad_x,
                "pad_y": pad_y,
            },
        )
        return render_svg_table(
            self,
            norm,
            float(x),
            float(y),
            width=None if width is None else float(width),
            height=None if height is None else float(height),
            col_widths=col_widths,
            scale=float(scale),
            rot=float(rot),
            baseline=baseline,
            anchor=anchor,
            style=resolved_style,
            bold_rows=bold_rows,
            row_fills=row_fills,
            caption=caption,
            caption_position=caption_position,
            caption_size=None if caption_size is None else float(caption_size),
            caption_color=caption_color,
        )
    
    def defineLinearGradient(self, grad_id: int | str, x1: Number = 0, y1: Number = 0, x2: Number = 1, y2: Number = 0, spread_method: GradientSpread = 'pad', stop_points: Sequence[Number] = (0, 1), stop_colors: Sequence[Color] = ('yellow', 'red'), stop_opacities: Sequence[Number] | None = None) -> None:
        """Define a linear gradient; use :meth:`getGradient` for its paint value.

        ``grad_id`` must be unique per canvas (integers become strings).
        Endpoints and stop offsets are fractions in [0, 1] of the painted
        object's bounding box. Supply at least two matching stop points/colors,
        ordered by offset, and optionally one opacity per stop. Duplicate IDs
        raise ``KeyError``; invalid dimensions/counts raise ``ValueError``.

        ``spread_method`` sets the SVG ``spreadMethod`` attribute (``"pad"``,
        ``"reflect"`` or ``"repeat"``).
        """
        # some basic checks:
        grad_id = str(grad_id)
        if grad_id in self.gradients:
            raise KeyError(f'a gradient with id {grad_id} is already defined')
        if len(stop_points) <= 1 or len(stop_colors) <= 1:
            raise ValueError('there should be atleast 2 stop points and stop colors')
        if len(stop_points) != len(stop_colors):
            raise ValueError('length of stop points and stop colors do not match')
        if (x1 > 1) or (y1 > 1) or (x2 > 1) or (y2 > 1) or (x1 < 0) or (x2 < 0) or (y1 < 0) or (y2 < 0):
            raise ValueError('x1, y1, x2, y2 should be >= 0 and <= 1')        
        for i, sp in enumerate(stop_points):
            if (sp > 1) or (sp < 0):
                raise ValueError(f'invalid stop point {sp} at index {i}: all stop points should be >= 0 and <= 1')
        if spread_method not in {"pad", "reflect", "repeat"}:
            raise ValueError(f'invalid spread method: {spread_method}, allowed spread methods are: pad, reflect and repeat')
        if stop_opacities is not None:
            if len(stop_opacities) != len(stop_points):
                raise ValueError('length of stop points and stop opacities do not match')
            for i, op in enumerate(stop_opacities):
                if (op > 1) or (op < 0):
                    raise ValueError(f'invalid opacity {op} at index {i}: all opacities should be >= 0 and <= 1')

        # define the gradient:
        x1, y1, x2, y2 = 100 * x1, 100 * y1, 100 * x2, 100 * y2
        grad = [f'<linearGradient id="grad_{grad_id}" x1="{x1:.2f}%" y1="{y1:.2f}%" x2="{x2:.2f}%" y2="{y2:.2f}%" spreadMethod="{spread_method}">\n']
        if stop_opacities is None:
            for (stop_point, stop_color) in zip(stop_points, stop_colors):
                grad.append(f'<stop offset="{100*stop_point:.2f}%" stop-color="{stop_color}"/>\n')
        else:
            for (stop_point, stop_color, stop_opacity) in zip(stop_points, stop_colors, stop_opacities):
                grad.append(f'<stop offset="{100*stop_point:.2f}%" stop-color="{stop_color}" stop-opacity="{stop_opacity:.2f}"/>\n')
        
        grad.append('</linearGradient>')
        grad = ''.join(grad)
        self.defs.append(grad)
        self.gradients.add(grad_id)

    def defineRadialGradient(self, grad_id: int | str, cx: Number = 0.5, cy: Number = 0.5, fx: Number = 0.5, fy: Number = 0.5, r: Number = 0.5, spread_method: GradientSpread = 'pad', stop_points: Sequence[Number] = (0, 1), stop_colors: Sequence[Color] = ('yellow', 'red'), stop_opacities: Sequence[Number] | None = None) -> None:
        """Define a radial gradient; retrieve its paint with :meth:`getGradient`.

        ``cx, cy`` give the center, ``fx, fy`` the focus and ``r`` the radius,
        all as fractions in [0, 1] of the object bounding box. Stops follow
        :meth:`defineLinearGradient`; radial stop opacities must be in [0, 1].
        Duplicate IDs raise ``KeyError`` and invalid inputs ``ValueError``.
        ``spread_method`` sets the SVG ``spreadMethod`` attribute (``"pad"``,
        ``"reflect"`` or ``"repeat"``).
        """
        # some basic checks:
        grad_id = str(grad_id)
        if grad_id in self.gradients:
            raise KeyError(f'a gradient with id {grad_id} is already defined')
        if len(stop_points) <= 1 or len(stop_colors) <= 1:
            raise ValueError('there should be atleast 2 stop points and stop colors')
        if len(stop_points) != len(stop_colors):
            raise ValueError('length of stop points and stop colors do not match')
        if (cx > 1) or (cy > 1) or (fx > 1) or (fy > 1) or (cx < 0) or (cy < 0) or (fx < 0) or (fy < 0) or (r > 1) or (r < 0):
            raise ValueError('cx, cy, fx, fy, r should be >= 0 and <= 1')
        for i, sp in enumerate(stop_points):
            if (sp > 1) or (sp < 0):
                raise ValueError(f'invalid stop point {sp} at index {i}: all stop points should be >= 0 and <= 1')
        if spread_method not in {"pad", "reflect", "repeat"}:
            raise ValueError(f'invalid spread method: {spread_method}, allowed spread methods are: pad, reflect and repeat')
        if stop_opacities is not None:
            if len(stop_opacities) != len(stop_points):
                raise ValueError('length of stop points and stop opacities do not match')
            for i, op in enumerate(stop_opacities):
                if (op > 1) or (op < 0):
                    raise ValueError(f'invalid opacity {op} at index {i}: all opacities should be >= 0 and <= 1')

        # define the gradient:
        cx, cy, fx, fy, r = 100*cx, 100*cy, 100*fx, 100*fy, 100*r
        grad = [f'<radialGradient id="grad_{grad_id}" cx="{cx:.2f}%" cy="{cy:.2f}%" r="{r:.2f}%" fx="{fx:.2f}%" fy="{fy:.2f}%" spreadMethod="{spread_method}">']
        if stop_opacities is None:
            for (stop_point, stop_color) in zip(stop_points, stop_colors):
                grad.append(f'<stop offset="{100*stop_point:.2f}%" stop-color="{stop_color}"/>\n')
        else:
            for (stop_point, stop_color, stop_opacity) in zip(stop_points, stop_colors, stop_opacities):
                grad.append(f'<stop offset="{100*stop_point:.2f}%" stop-color="{stop_color}" stop-opacity="{stop_opacity:.2f}"/>\n')
        
        grad.append('</radialGradient>')
        grad = ''.join(grad)
        self.defs.append(grad)
        self.gradients.add(grad_id)

    def getGradient(self, grad_id: int | str) -> Color:
        """Return ``url(#grad_ID)`` for a gradient, or raise ``KeyError``.

        Pass the result as a fill or stroke on this canvas. Integer IDs and
        their string forms refer to the same gradient.
        """
        grad_id = str(grad_id)
        if grad_id not in self.gradients:
            raise KeyError(f'no gradient defined with id: {grad_id}')
        return f'url(#grad_{grad_id})'

    def _tagAttrRange(self, start_idx: int, attr_str: str) -> None:
        """Inject raw XML attribute text in-place onto ``self.contents[start_idx:]``."""
        if not attr_str:
            return
        for idx in range(max(0, start_idx), len(self.contents)):
            elem = self.contents[idx]
            if not isinstance(elem, str):
                continue
            if elem.endswith("/>"):
                self.contents[idx] = elem[:-2] + attr_str + "/>"
            else:
                close = elem.find(">")
                if close > 0:
                    self.contents[idx] = elem[:close] + attr_str + elem[close:]

    def _drawMarkerShape(self, x: Number, y: Number, marker_type: MarkerType = "circle", size: Number = 1, color: Color = "red") -> None:
        """Draw a raw canvas-space circle, cross or square marker at ``(x, y)``."""
        if marker_type == "circle":
            self.addCircle(x, y, 5 * size, color, "none")
        elif marker_type == "cross":
            if not getattr(self, "is_cross_def_included", False):
                self.defs.append('<path id="cross" d="M-5 5 L5 -5 M5 5 L-5 -5"/>')
                self.is_cross_def_included = True
            self.contents.append(f'<use xlink:href="#cross" transform="translate({x:.2f} {y:.2f}) scale({size:.2f} {size:.2f})" stroke="{color}" stroke-width="2" fill="none"/>')
        elif marker_type == "square":
            if not getattr(self, "is_square_def_included", False):
                self.defs.append('<rect id="square" height="9" width="9" x="-4.5" y="-4.5"/>')
                self.is_square_def_included = True
            self.contents.append(f'<use xlink:href="#square" transform="translate({x:.2f} {y:.2f}) scale({size:.2f} {size:.2f})" stroke="none" fill="{color}"/>')
        else:
            raise ValueError(f"invalid marker type {marker_type}: supported markers are: circle, cross, square")

    def _drawLegendBox(
        self,
        items: Sequence[tuple[str, dict[str, Any]]],
        x: float,
        y: float,
        *,
        text_size: float,
        text_color: Color,
        marker_scale: float,
        box_color: Color,
        box_border_color: Color,
        box_opacity: Number,
        ncols: int = 1,
        title: str | None = None,
        id_key: str = "sid",
        txt_attr: str = "data-sf-leg-txt",
        sw_attr: str = "data-sf-leg-sw",
        hits_out: list[tuple[float, float, float, float, int]] | None = None,
    ) -> tuple[float, float]:
        """Render a single- or multi-column legend box and return ``(legend_width, legend_height)``."""
        lines = [it[0] for it in items]
        has_title = bool(title)
        line_widths, item_row_heights, title_w, title_req_h, any_leg_math = _measure_legend_entries(
            lines, float(text_size), self.default_font, title=title if has_title else None
        )
        eff_ncols, nrows, col_offsets, legend_width, legend_height, title_h = _layout_legend_columns(
            line_widths,
            float(text_size),
            float(marker_scale),
            ncols,
            title_width=title_w,
            has_title=has_title,
            row_heights=item_row_heights if any_leg_math else None,
            title_height=title_req_h if any_leg_math else None,
            has_math=any_leg_math,
        )
        m_scale_f = float(marker_scale)
        t_size_f = float(text_size)
        box_x = float(x) - _LEGEND_PAD_LEFT * m_scale_f
        box_y = float(y)
        self.addRectangle(
            legend_height,
            legend_width,
            box_x,
            box_y,
            color=box_color,
            border=box_border_color,
            thickness=2,
            opacity=box_opacity,
            corner_radius=10,
        )
        if has_title:
            pad_x = max(0.56 * t_size_f, _LEGEND_PAD_LEFT * m_scale_f)
            title_cy = box_y + (0.5 * title_h if any_leg_math else 0.78 * t_size_f)
            self.addText(
                str(title),
                box_x + pad_x,
                title_cy,
                text_color,
                size=text_size,
                anchor="start",
                baseline="middle",
                weight="bold",
            )

        row_h = _LEGEND_ROW_LH * t_size_f
        top_v_pad = (0.16 if any_leg_math else 0.08) * t_size_f
        line_len = _LEGEND_LINE_LEN * m_scale_f
        text_factor = max(0.94, min(1.24, t_size_f / 13.0))
        max_ms_for_row = (0.78 * row_h) / 10.0

        def _draw_legend_marker(cx: float, cy: float, m_type: str, m_sc: float, col: Color, op: Number = 1) -> None:
            """Emit a circle, square, or cross legend swatch glyph centered at ``(cx, cy)``."""
            op_attr = f' opacity="{op}"' if float(op) < 1.0 else ""
            if m_type == "cross":
                arm = 4.65 * m_sc
                sw = 2.35 * m_sc
                self.contents.append(
                    f'<path d="M{cx - arm:.2f} {cy + arm:.2f} L{cx + arm:.2f} {cy - arm:.2f} '
                    f'M{cx + arm:.2f} {cy + arm:.2f} L{cx - arm:.2f} {cy - arm:.2f}" '
                    f'stroke="{col}" stroke-width="{sw:.2f}" stroke-linecap="round" fill="none"{op_attr}/>'
                )
            elif m_type == "square":
                side = 9.0 * m_sc
                half = 0.5 * side
                self.contents.append(
                    f'<rect x="{cx - half:.2f}" y="{cy - half:.2f}" width="{side:.2f}" height="{side:.2f}" '
                    f'rx="{max(0.8, 0.9 * m_sc):.2f}" fill="{col}" stroke="none"{op_attr}/>'
                )
            else:
                self._drawMarkerShape(cx, cy, marker_type=m_type, size=m_sc, color=col)  # type: ignore[arg-type]
                if op_attr:
                    self._tagAttrLast(op_attr)

        for c in range(eff_ncols):
            c_items = list(items[c * nrows : (c + 1) * nrows])
            if not c_items:
                continue
            c_rh = list(item_row_heights[c * nrows : (c + 1) * nrows])
            col_any_math = any(
                ("$" in it[0] or "\\(" in it[0] or "\\[" in it[0]) and has_math_tokens(it[0])
                for it in c_items
            )
            row_tops: list[float] = []
            row_centers: list[float] = []
            cur_ry = box_y + title_h + top_v_pad
            for rh_val in c_rh:
                row_tops.append(cur_ry)
                row_centers.append(cur_ry + 0.5 * rh_val)
                cur_ry += rh_val

            col_x = float(x) + col_offsets[c]
            x_text = col_x + (_LEGEND_LINE_LEN + _LEGEND_TEXT_GAP) * m_scale_f
            y_text = row_centers[0]
            c_lines = [it[0] for it in c_items]
            self.addText(
                c_lines,
                x_text,
                y_text,
                text_color,
                size=text_size,
                anchor="start",
                line_height=_LEGEND_ROW_LH,
                fit_width=True,
                valign="top",
            )
            text_idx = len(self.contents) - 1
            text_elem = self.contents[text_idx]
            if len(c_items) == 1:
                sid0 = c_items[0][1].get(id_key)
                extra_a = ""
                if sid0 is not None:
                    extra_a += f' {txt_attr}="{sid0}"'
                if col_any_math:
                    extra_a += f' data-sf-rh="{c_rh[0]:.2f}"'
                if extra_a:
                    close = text_elem.find(">")
                    if close > 0:
                        self.contents[text_idx] = text_elem[:close] + extra_a + text_elem[close:]
            else:
                parts = text_elem.split("<tspan ")
                if len(parts) == len(c_items) + 1:
                    rebuilt = [parts[0]]
                    for i, (_, pinfo) in enumerate(c_items):
                        lsid = pinfo.get(id_key)
                        attr_bits: list[str] = []
                        if lsid is not None:
                            attr_bits.append(f'{txt_attr}="{lsid}"')
                        if col_any_math:
                            attr_bits.append(f'data-sf-rh="{c_rh[i]:.2f}"')
                        attr = (" ".join(attr_bits) + " ") if attr_bits else ""
                        seg_part = parts[i + 1]
                        if col_any_math and i >= 1:
                            step_em = (row_centers[i] - row_centers[i - 1]) / max(t_size_f, 1e-6)
                            seg_part = re.sub(r'dy="[^"]*"', f'dy="{step_em:.4f}em"', seg_part, count=1)
                        rebuilt.append(f"<tspan {attr}" + seg_part)
                    self.contents[text_idx] = "".join(rebuilt)

            col_hit_x = box_x + col_offsets[c]
            if eff_ncols == 1:
                col_hit_w = float(legend_width)
            elif c + 1 < eff_ncols:
                col_hit_w = col_offsets[c + 1] - col_offsets[c]
            else:
                col_hit_w = float(legend_width) - col_offsets[c]

            for i, (_, plot_info) in enumerate(c_items):
                y_item = row_centers[i]
                lsid = plot_info.get(id_key)
                before_sw = len(self.contents)
                cx = col_x + 0.5 * line_len
                if plot_info["type"] == "plot":
                    x1 = col_x + line_len
                    m_type = plot_info.get("marker_type")
                    raw_th = float(plot_info.get("thickness", 2.0))
                    leg_th = min(max(raw_th, 2.1 * m_scale_f), 4.5 * m_scale_f) if raw_th > 0 else 0.0
                    op_val = plot_info.get("opacity", 1)
                    if m_type:
                        raw_ms = float(plot_info.get("marker_scale", 1.0))
                        m_sc = min(
                            max(1.04, min(1.32, 0.50 + 0.72 * raw_ms)) * text_factor * m_scale_f,
                            max_ms_for_row,
                        )
                        if m_type == "cross":
                            wing_clear = 4.65 * m_sc + 1.65 * m_scale_f
                        elif m_type == "square":
                            wing_clear = 4.5 * m_sc + 1.2 * m_scale_f
                        else:
                            wing_clear = 5.0 * m_sc + 1.2 * m_scale_f
                        wing_len = max(0.0, 0.5 * line_len - wing_clear)
                        if wing_len >= 2.0 and leg_th > 0:
                            leg_dash = _legend_dash_spec(plot_info.get("dashed", False), wing_len, has_marker=True)
                            self.addLine(
                                col_x,
                                y_item,
                                cx - wing_clear,
                                y_item,
                                color=plot_info["color"],
                                thickness=leg_th,
                                dashed=leg_dash,  # type: ignore[arg-type]
                                opacity=op_val,
                            )
                            self.addLine(
                                cx + wing_clear,
                                y_item,
                                x1,
                                y_item,
                                color=plot_info["color"],
                                thickness=leg_th,
                                dashed=leg_dash,  # type: ignore[arg-type]
                                opacity=op_val,
                            )
                        _draw_legend_marker(cx, y_item, str(m_type), m_sc, plot_info["color"], op_val)
                    else:
                        leg_dash = _legend_dash_spec(plot_info.get("dashed", False), line_len, has_marker=False)
                        self.addLine(
                            col_x,
                            y_item,
                            x1,
                            y_item,
                            color=plot_info["color"],
                            thickness=leg_th,
                            dashed=leg_dash,  # type: ignore[arg-type]
                            opacity=op_val,
                        )
                elif plot_info["type"] == "bar":
                    bw = min(20.0 * m_scale_f, 0.68 * line_len)
                    bh = min(9.8 * min(text_factor, 1.16) * m_scale_f, 0.72 * row_h)
                    self.addRectangle(
                        bh,
                        bw,
                        cx - 0.5 * bw,
                        y_item - 0.5 * bh,
                        color=plot_info["color"],
                        border="none",
                        corner_radius=2.2 * m_scale_f,
                    )
                elif plot_info["type"] == "scatter":
                    raw_ms = float(plot_info.get("marker_scale", 1.0))
                    m_sc = min(
                        max(1.04, min(1.34, 0.48 + 0.72 * raw_ms)) * text_factor * m_scale_f,
                        max_ms_for_row,
                    )
                    _draw_legend_marker(cx, y_item, str(plot_info["marker_type"]), m_sc, plot_info["color"])

                sw_count = len(self.contents) - before_sw
                if sw_count > 1:
                    sw_group = "".join(self.contents[before_sw:])
                    del self.contents[before_sw:]
                    sw_tag_attr = f' {sw_attr}="{lsid}"' if lsid is not None else ""
                    self.contents.append(f"<g{sw_tag_attr}>{sw_group}</g>")
                elif lsid is not None and sw_count == 1:
                    self._tagAttrRange(before_sw, f' {sw_attr}="{lsid}"')

                if lsid is not None and hits_out is not None:
                    hits_out.append((col_hit_x, row_tops[i], col_hit_w, c_rh[i], int(lsid)))
        return float(legend_width), float(legend_height)

    def _renderParts(self) -> tuple[list[str], list[str], set[str]]:
        # Returns (defs, contents, used_fonts). Subclasses that compose other
        # canvases (e.g. Figure) override this to splice in their children.
        """Collect definitions, drawing markup and used fonts for final serialization."""
        bg = [f'<rect width="{self.width}" height="{self.height}" fill="{self.background}" stroke="none"/>'] if self.background and self.background != "none" else []
        return list(self.defs), bg + list(self.contents), set(self.used_fonts)

    def toSvg(self, *, embed_fonts: bool = True) -> str:
        """Return a complete SVG document without clearing the drawing.

        Includes definitions, embedded file-backed fonts and any subplots.
        No file is written; the string can be embedded in a web page or passed
        to another SVG consumer. The background remains transparent unless
        ``background`` was set. ``embed_fonts=False`` omits the ``@font-face``
        rules (e.g. when a host page declares them once for many SVGs).
        """
        return self._svgDocument(embed_fonts)[0]

    def _svgDocument(self, embed_fonts: bool = True) -> tuple[str, set[str]]:
        """Serialize the canvas and return ``(svg_markup, used_font_names)``."""
        defs, contents, fonts = self._renderParts()
        file_contents = [f'<svg width="{self.width}" height="{self.height}" viewBox="0 0 {self.width} {self.height}" xmlns:xlink="http://www.w3.org/1999/xlink" xmlns="http://www.w3.org/2000/svg">']
        font_css = self._fontFaceCss(fonts) if embed_fonts else ''
        if len(defs) > 0 or font_css:
            file_contents.append('<defs>')
            if font_css:
                file_contents.append(f'<style>\n{font_css}\n</style>')
            file_contents.extend(defs)
            file_contents.append('</defs>')
        file_contents.extend(contents)
        file_contents.append('</svg>')
        return '\n'.join(file_contents), fonts

    def save(self, filename: str | os.PathLike[str]) -> None:
        """Write :meth:`toSvg` to a UTF-8 file, replacing existing contents.

        Accepts strings and path-like objects. Parent directories must already
        exist. Saving does not clear the canvas and needs no external program.
        """
        with open(filename, 'w', encoding="utf-8") as f:
            f.write(self.toSvg())
    
    def _findAttribute(self, svg_text: str, attribute: str) -> str:
        """Return the first quoted attribute value; assumes a matching attribute exists."""
        result = re.search(rf'{attribute}=(["\'])(.+?)\1', svg_text)
        return result.group(2)
    
    def _replaceAttribute(self, svg_text: str, attribute: str, new_value: Any) -> str:
        """Replace quoted attribute values throughout an SVG fragment using a regex."""
        pattern = rf'({attribute}=["\'])(.+?)(["\'])'
        replacement = r"\1" + str(new_value) + r"\3"
        new_svg_text = re.sub(pattern, replacement, svg_text)
        return new_svg_text

    def export(self, filename: str | os.PathLike[str], export_type: ExportType = 'png', dpi: int = 200) -> None:
        """Export the canvas to PNG or PDF via Inkscape.

        Registered file-backed fonts are exposed to Inkscape through a
        temporary fontconfig setup (Inkscape ignores ``@font-face``), so the
        exported text uses the same fonts that were used to measure it.

        ``export_type`` explicitly selects png/pdf (not inferred from the
        filename); ``dpi`` affects PNG only. No prior :meth:`save` is needed.
        Parent directories must exist. Unsupported types raise ``ValueError``;
        missing commands raise ``FileNotFoundError`` and a failing Inkscape
        process raises ``RuntimeError``. Temporary files are cleaned up.
        """
        if export_type not in {'png', 'pdf'}:
            raise ValueError(f'unexpected export type: {export_type}. supported export types are: png, pdf')

        _, _, fonts = self._renderParts()
        args = [f'--export-type={export_type}', f'--export-filename={os.fspath(filename)}']
        if export_type == 'png':
            args.append(f'--export-dpi={dpi}')
        with tempfile.TemporaryDirectory() as temp_dir:
            svg_path = os.path.join(temp_dir, 'tmp.svg')
            with open(svg_path, 'w', encoding='utf-8') as f:
                f.write(self.toSvg())
            with inkscape_font_env([get_font(name) for name in sorted(fonts)], self.executables.inkscape) as env:
                try:
                    run([self.executables.inkscape, svg_path, *args], check=True, capture_output=True, env=env)
                except CalledProcessError as e:
                    raise RuntimeError(f"inkscape failed to export the figure : {e.stderr.decode(errors='ignore')}")

    def _computeIntersection(self, x: Number, y: Number, theta: Number, x1: Number, y1: Number, x2: Number, y2: Number) -> tuple[Number | None, Number | None]:
        # computes the point of intersection of two lines: (1) <x + r*cos(theta), y + r*sin(theta)> ; (2) <t*x1 + (1-t)*x2, t*y1 + (1-t)*y2>
        # returns r, t
        """Solve ray/line parameters (r, t), or (None, None) for parallel lines."""
        theta *= np.pi/180
        det = -np.cos(theta) * (y1-y2) + np.sin(theta) * (x1-x2)
        if det == 0:
            return (None, None)
        r = ((x-x2) * (y1-y2) - (y-y2) * (x1-x2)) / det
        t = (-np.cos(theta) * (y-y2) + np.sin(theta) * (x-x2)) / det
        return (r, t)
    
    def _isConvexPolygon(self, points: Sequence[Point]) -> bool:
        # checks whether a polygon specified by a list of points is convex
        """Check ordered vertices for a consistent nonzero cross-product direction."""
        if len(points) < 3:
            return False
        n = len(points)
        signs = [0] * n
        for i in range(n):
            A = points[(i-1)%n]
            B = points[i]
            C = points[(i+1)%n]
            cross_prod = (B[0] - A[0]) * (C[1] - B[1]) - (B[1] - A[1]) * (C[0] - B[0])
            signs[i] = np.sign(cross_prod)
        first = 0
        for i in range(n):
            if (signs[i] != 0):
                if (first == 0):
                    first = signs[i]
                else:
                    if (first != signs[i]):
                        return False
        if (first == 0):
            return False
        else:
            return True
    
    def _defSubFigure(self, sub_fig_id: int | str, sub_fig_view_box: Sequence[Number], sub_fig_svg: str) -> None:
        """Register inner SVG markup and its viewBox under a unique subfigure ID."""
        sub_fig_id = str(sub_fig_id)
        if sub_fig_id in self.sub_figs:
            raise KeyError(f"sub figure id {sub_fig_id} already exists")
        self.sub_figs.add(sub_fig_id)
        (w1, h1, W, H) = sub_fig_view_box
        vb = f"{w1} {h1} {W} {H}"
        self.sub_fig_dims[sub_fig_id] = (W, H)
        self.defs.append(f'<g id="fig_{sub_fig_id}">\n<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{W}" height="{H}" viewBox="{vb}">\n{sub_fig_svg}\n</svg>\n</g>')
    
    def importSvgFromFile(self, file_name: str | os.PathLike[str], fig_id: int | str) -> None:
        """Register a UTF-8 SVG file for reuse with :meth:`addSubFig`.

        The file must contain a whitespace-separated ``viewBox``. Its inner
        markup is copied and internal IDs/references are prefixed. ``fig_id``
        must be unique on this canvas; duplicates raise ``KeyError``. Missing
        SVG/viewBox structure raises ``RuntimeError``. External image or font
        resources are not bundled; prefer self-contained SVGs.
        """
        (svg, vb) = import_svg_from_file(file_name, fig_id)
        self._defSubFigure(fig_id, vb, svg)
    
    def addSubFig(self, fig_id: int | str, x: Number, y: Number, scale: Number = 1, rot: Number = 0, baseline: PositionBaseline = "middle", anchor: TextAnchor = "middle", flip: bool = False) -> None:
        """Place a registered SVG at ``(x, y)``; unknown IDs raise ``KeyError``.

        ``scale`` multiplies both dimensions and ``rot`` is clockwise degrees.
        ``anchor`` selects left/start, center/middle or right/end; ``baseline``
        selects top/hanging, center/middle or bottom/text-top. Alignment uses
        the imported viewBox rectangle. ``flip=True`` mirrors horizontally in
        local coordinates before rotation. Repeated placements share one
        definition instead of duplicating imported markup.
        """
        # baseline: hanging, middle, text-top
        # anchor: start, middle, end
        fig_id = str(fig_id)
        if fig_id not in self.sub_figs:
            raise KeyError(f"sub figure {fig_id} is not defined")
        
        (W, H) = self.sub_fig_dims[fig_id]
        dx, dy = self._getRotShift(W, H, scale, rot, baseline, anchor)
        x += dx
        y += dy
        
        if flip:
            scale_x = -scale
            scale_y = scale
            x += W * np.cos(rot * np.pi / 180) * scale
            y += W * np.sin(rot * np.pi / 180) * scale
        else:
            scale_x = scale
            scale_y = scale
        
        self.contents.append(f'<use xlink:href="#fig_{fig_id}" transform="translate({x:.2f} {y:.2f}) rotate({rot:.2f}) scale({scale_x:.4f} {scale_y:.4f})"/>')
    
    def _computeInteresctionWithConvexPolygon(self, x: Number, y: Number, theta: Number, points: Sequence[Point]) -> Point:
        # Computes the point of intersection of the ray: <x+r*cos(theta), y+r*sin(theta) | r >= 0> with the polygon defined by the given points.
        # Returns the point of intersection:
        """Intersect an interior-origin ray with a convex polygon boundary."""
        angles = {p : self._getRot(x, y, p[0], p[1]) for p in points}
        points = sorted(points, key=lambda x: angles[x])

        # check if the polygon is convex
        if not self._isConvexPolygon(points):
            raise ValueError('not a convex polygon')
        
        theta = (theta + 90) % (360) - 90
        n = len(points)
        for i in range(n):
            if (angles[points[i]] <= theta <= angles[points[(i+1)%n]]):
                break
        (_, t) = self._computeIntersection(x, y, theta, *points[i], *points[(i+1)%n])
        a = t * points[i][0] + (1-t) * points[(i+1)%n][0]
        b = t * points[i][1] + (1-t) * points[(i+1)%n][1]
        return (a, b)

    def _fitBezierCurve(self, points: Sequence[Point], closed: bool = False) -> tuple[list[Point], list[Point]]:
        # Control points (a_i, b_i) of a C2-continuous cubic Bezier spline whose
        # i-th segment runs P_i -> a_i -> b_i -> P_{i+1}.
        #   C1 at each knot:  a_i + b_{i-1} = 2 P_i
        #   C2 at each knot:  a_{i-1} + 4 a_i + a_{i+1} = 4 P_i + 2 P_{i+1}
        # Open curves use natural end conditions (zero curvature at both ends);
        # closed curves are periodic, so the seam is as smooth as any other knot.
        """Return paired cubic controls for a natural or periodic C2 interpolating spline."""
        P = np.asarray([(float(x), float(y)) for (x, y) in points])
        m = len(P)
        if closed:
            if m < 3:
                raise ValueError("a closed curve needs at least 3 points")
            A = 4 * np.identity(m)
            for i in range(m):
                A[i, (i - 1) % m] = 1
                A[i, (i + 1) % m] = 1
            P_next = np.roll(P, -1, axis=0)
            a = np.linalg.solve(A, 4 * P + 2 * P_next)
            b = 2 * P_next - np.roll(a, -1, axis=0)
        else:
            if m < 2:
                raise ValueError("a curve needs at least 2 points")
            n = m - 1  # number of segments
            if n == 1:
                a = P[:1] + (P[1:] - P[:1]) / 3
                b = P[:1] + 2 * (P[1:] - P[:1]) / 3
            else:
                A = 4 * np.identity(n)
                np.fill_diagonal(A[1:], 1)
                np.fill_diagonal(A[:, 1:], 1)
                A[0, 0] = 2
                A[n-1, n-1] = 7
                A[n-1, n-2] = 2
                rhs = 4 * P[:n] + 2 * P[1:]
                rhs[0] = P[0] + 2 * P[1]
                rhs[n-1] = 8 * P[n-1] + P[n]
                a = np.linalg.solve(A, rhs)
                b = np.empty_like(a)
                b[:n-1] = 2 * P[1:n] - a[1:]
                b[n-1] = (a[n-1] + P[n]) / 2
        return [tuple(p) for p in a], [tuple(p) for p in b]

class PlotStyle:
    """Font sizes and font-relative spacing shared by a plot's text elements.

    Every gap is expressed as a fraction of the font size of the text it
    separates, so layouts stay balanced when font sizes change:

    * ``tick_pad``: gap between the outer end of a tick notch and its label,
      in units of ``tick_size``.
    * ``label_pad``: gap between the outer edge of the tick labels and the
      axis label, in units of ``label_size``.
    * ``title_pad``: gap between the top of the plot area and the title, in
      units of ``title_size``.
    * ``outer_pad``: blank border (user units) kept around the content when
      margins are computed automatically (``origin="auto"`` / ``margins="auto"``).
    * ``tick_length``: total length of a tick notch (drawn centred on the axis).
    * ``axis_gap``: clearance (user units) between the edge of the plot area
      and the back of an axis arrowhead (or the end of an undirected axis), so
      the last tick and its grid line never touch the arrowhead.
    """

    def __init__(self, tick_size: Number = 16, label_size: Number = 16, title_size: Number = 18, *, tick_length: Number = 10, tick_pad: Number = 0.35, label_pad: Number = 0.5, title_pad: Number = 0.6, outer_pad: Number = 8, line_height: Number = 1.2, axis_gap: Number = 6, palette: PaletteName | Sequence[Color] = "default", ink_color: Color = "black", grid_color: Color = "gray", legend_bg: Color = "white", legend_border: Color = "silver", font: FontInput | None = None) -> None:
        """Set text sizes, notch length, colors and outer padding in user units.

        ``tick_pad``, ``label_pad`` and ``title_pad`` are font-size multipliers;
        ``line_height`` is used in text extent and automatic margin estimates.
        ``ink_color``, ``grid_color``, ``legend_bg`` and ``legend_border`` supply
        default axis/text, gridline and legend-box colors (for dark or tinted themes).
        See :class:`PlotStyle` for the spacing conventions.
        """
        self.tick_size = tick_size
        self.label_size = label_size
        self.title_size = title_size
        self.tick_length = tick_length
        self.tick_pad = tick_pad
        self.label_pad = label_pad
        self.title_pad = title_pad
        self.outer_pad = outer_pad
        self.line_height = line_height
        self.axis_gap = axis_gap
        self.palette = self._resolvePalette(palette)
        self.ink_color = ink_color
        self.grid_color = grid_color
        self.legend_bg = legend_bg
        self.legend_border = legend_border
        self.font: str | None = resolve_font(font)

    @staticmethod
    def _resolvePalette(palette: PaletteName | Sequence[Color]) -> tuple[Color, ...]:
        """Resolve a palette preset name or non-empty color sequence into a tuple."""
        if isinstance(palette, str):
            if palette not in PALETTES:
                raise ValueError(f"unknown palette {palette!r}; available palettes: {', '.join(PALETTES)}")
            return PALETTES[palette]
        colors = tuple(palette)
        if not colors:
            raise ValueError("palette must contain at least one color")
        return colors

    @classmethod
    def themes(cls) -> list[str]:
        """Return all built-in plot palette preset names."""
        return list(PALETTES)

    @classmethod
    def theme(cls, name: PaletteName = "default", base_size: Number | None = None, **overrides: Any) -> "PlotStyle":
        """Build a style using a named color palette preset (optionally scaled to ``base_size``).

        Available presets in :data:`PALETTES`: ``"default"``, ``"vibrant"``,
        ``"pastel"``, ``"colorblind"``, ``"ocean"``, ``"warm"``, ``"monochrome"``,
        ``"forest"``, ``"lavender"``, ``"rose"``, ``"sunset"``, ``"nord"``,
        ``"earth"``, ``"solarized"``, ``"neon"``.
        """
        if name not in PALETTES:
            raise ValueError(f"unknown theme {name!r}; available themes: {', '.join(PALETTES)}")
        overrides = dict(palette=PALETTES[name], **overrides)
        if base_size is not None:
            return cls.scaled(base_size, **overrides)
        return cls(**overrides)

    @classmethod
    def scaled(cls, base_size: Number = 16, **overrides: Any) -> "PlotStyle":
        """Build a style from one base font size (ticks = base, labels = base, title = 1.15 x base)."""
        sizes = dict(tick_size=base_size, label_size=base_size, title_size=round(1.15 * base_size, 2), tick_length=round(0.625 * base_size, 2), axis_gap=round(0.375 * base_size, 2))
        sizes.update(overrides)
        return cls(**sizes)

    def copy(self, **overrides: Any) -> "PlotStyle":
        """Return a copy with some attributes replaced."""
        values = dict(self.__dict__)
        values.update(overrides)
        return PlotStyle(**values)

    def __repr__(self) -> str:
        """Return the style class name and current keyword field values."""
        args = ', '.join(f'{k}={v!r}' for k, v in self.__dict__.items())
        return f'PlotStyle({args})'


class Plot(Canvas):
    """A Canvas with linear data mapping, axes, series and legends.

    Series/ticks use data coordinates; inherited Canvas primitives use
    canvas coordinates. Ranges are explicit: there is no autoscaling,
    log-axis transform or plot-area clipping. Use :meth:`mapToCanvas`
    for data annotations.
    """

    def __init__(self, height: Number, width: Number, origin: Point | Literal["auto"] | None = "auto", margins: Point | Literal["auto"] | None = "auto", x_range: Point | Literal["auto"] | None = "auto", y_range: Point | Literal["auto"] | None = "auto", *, style: PlotStyle | None = None, font: FontInput | None = None, extra_margins: Sequence[Number] = (0, 0, 0, 0), xformat: Any = None, yformat: Any = None, xscale: AxisScale = "linear", yscale: AxisScale = "linear", xbase: Number = 10, ybase: Number = 10, background: Color | None = None, tooltips: bool = True, executables: ExecutablePaths | None = None) -> None:
        """Create a plotting canvas with linear or logarithmic data-to-canvas coordinate mapping.

        ``origin`` and ``margins`` default to ``"auto"`` (sized from font metrics).
        ``x_range`` and ``y_range`` also default to ``"auto"``, inferring clean
        rounded axis bounds from plotted series; pass explicit ``(min, max)`` tuples
        to pin either axis. Set ``xscale="log"`` and/or ``yscale="log"`` (with
        optional ``xbase`` / ``ybase``, default ``10``) for logarithmic axes.
        ``None`` on ``origin``/``margins`` restores legacy percentage margins.
        """
        norm_xs = self._normalizeAxisScale(xscale, "xscale")
        norm_ys = self._normalizeAxisScale(yscale, "yscale")
        fx_base = float(xbase)
        fy_base = float(ybase)
        if not (math.isfinite(fx_base) and fx_base > 1.0):
            raise ValueError(f"xbase must be a finite number > 1, got {xbase!r}")
        if not (math.isfinite(fy_base) and fy_base > 1.0):
            raise ValueError(f"ybase must be a finite number > 1, got {ybase!r}")
        resolved_style = style if style is not None else PlotStyle()
        eff_font = resolve_font(font) if font is not None else resolved_style.font
        Canvas.__init__(self, height, width, background=background, font=eff_font, executables=executables)
        self.style = resolved_style
        self.tooltips = bool(tooltips)
        self.xscale: AxisScale = norm_xs
        self.yscale: AxisScale = norm_ys
        self.xbase: float = fx_base
        self.ybase: float = fy_base
        self._auto_x: bool = self._isAutoRangeSpec(x_range)
        self._auto_y: bool = self._isAutoRangeSpec(y_range)
        if self._auto_x:
            (self._x, self.x_) = (1.0, fx_base) if norm_xs == "log" else (0.0, 1.0)
        else:
            if norm_xs == "log" and (float(x_range[0]) <= 0.0 or float(x_range[1]) <= 0.0):  # type: ignore[index]
                raise ValueError(f"logarithmic x_range endpoints must be strictly positive, got {x_range!r}")
            (self._x, self.x_) = (x_range[0], x_range[1])  # type: ignore[index]
        if self._auto_y:
            (self._y, self.y_) = (1.0, fy_base) if norm_ys == "log" else (0.0, 1.0)
        else:
            if norm_ys == "log" and (float(y_range[0]) <= 0.0 or float(y_range[1]) <= 0.0):  # type: ignore[index]
                raise ValueError(f"logarithmic y_range endpoints must be strictly positive, got {y_range!r}")
            (self._y, self.y_) = (y_range[0], y_range[1])  # type: ignore[index]
        self._extra_margins = tuple(extra_margins)
        self._axis_format: dict[str, Any] = {'x': xformat, 'y': yformat}
        self._init_height: float = float(height)
        self._init_width: float = float(width)
        self._origin_spec: Point | Literal["auto"] | None = origin
        self._margins_spec: Point | Literal["auto"] | None = margins
        self._harmonized_min: dict[str, float] = {}
        self._pre_legend_margins: tuple[float, float, float, float] | None = None
        self._auto_origin: bool = False
        self._auto_margins: bool = False
        self._setup_calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self._setup_content_end: int = 0
        self._replaying_setup: bool = False
        self._replay_pending_bounds: dict[str, float] = {}
        self._reserved_xlabel_band: float | None = None
        self._reserved_ylabel_band: float | None = None
        self._parent_figure: Figure | None = None
        self._left_shift_x: float = 0.0
        self._top_shift_y: float = 0.0
        self._title_indices: list[int] = []
        self._last_xtick_rotation: float = 0.0
        self._internal_depth: int = 0
        self._replaying_plot_ops: bool = False
        self._plot_ops: list[dict[str, Any]] = []
        self._managed_content_len: int = 0
        self._managed_legend_len: int = 0
        self._external_legend_items: list[tuple[str, dict[str, Any]]] = []
        self._has_raw_canvas: bool = False
        self._data_x_bounds: list[tuple[float, float, bool]] = []
        self._data_y_bounds: list[tuple[float, float, bool, bool]] = []
        self._auto_bar_series_xs: list[tuple[float, ...]] = []
        self._combined_bar_min_dx: float | None = None
        self._setLayout(origin, margins)
        self._bottom_ink_y: float = float(self.O_y)
        self.is_cross_def_included = False
        self.is_square_def_included = False
        self.legend_items = []
        # Distance from each axis line to the outer edge of its tick labels;
        # used to place axis labels automatically. None until ticks are drawn.
        self._tick_extent: dict[str, float | None] = {'x': None, 'y': None}
        self._tick_labels: dict[str, list[tuple[float, str]]] = {'x': [], 'y': []}
        self._in_easy_ticks = False
        self._drew_easy_ticks_x: bool = False
        self._drew_easy_ticks_y: bool = False
        self._color_index = 0
        self._series_seq = 0
        self._active_series_id: int | None = None
        self._line_markers = False
        self._legend_hits: list[tuple[float, float, float, float, int]] = []
        self._legend_obstacles: list[tuple[Any, ...]] = []
        self._last_legend_anchor: str | None = None

    @staticmethod
    def _normalizeAxisScale(scale: Any, name: str) -> AxisScale:
        """Validate and normalize ``'linear'`` or ``'log'`` axis scale specifiers."""
        if isinstance(scale, str):
            low = scale.strip().lower()
            if low in ("linear", "log"):
                return low  # type: ignore[return-value]
        raise ValueError(f"{name} must be 'linear' or 'log', got {scale!r}")

    @staticmethod
    def _resolveNiceLogAutoSpan(
        lo: float,
        hi: float,
        *,
        base: float = 10.0,
        exact: bool = False,
    ) -> tuple[float, float]:
        """Snap strictly positive ``(lo, hi)`` to clean logarithmic power/sub-decade bounds."""
        lo_p = max(float(lo), 1e-300)
        hi_p = max(float(hi), lo_p)
        lb = math.log(base)
        e_lo = math.log(lo_p) / lb
        e_hi = math.log(hi_p) / lb
        if exact and (e_hi - e_lo) > 1e-9:
            return (lo_p, hi_p)
        if (e_hi - e_lo) <= 1e-9:
            k = math.floor(e_lo + 1e-9)
            return (round(base ** k, 14), round(base ** (k + 1), 14))
        if abs(base - 10.0) < 1e-9 and (e_hi - e_lo) < 1.35:
            # Tight sub-2-decade span: snap to clean 1, 2, 5 x 10^k bounds
            k0 = math.floor(e_lo) - 1
            k1 = math.ceil(e_hi) + 1
            grid = sorted(m * (10.0 ** k) for k in range(k0, k1 + 1) for m in (1.0, 2.0, 5.0))
            slo = max((g for g in grid if g <= lo_p * (1.0 + 1e-9)), default=10.0 ** math.floor(e_lo))
            shi = min((g for g in grid if g >= hi_p * (1.0 - 1e-9)), default=10.0 ** math.ceil(e_hi))
            if shi > slo * (1.0 + 1e-9):
                return (slo, shi)
        slo = base ** math.floor(e_lo + 1e-9)
        shi = base ** math.ceil(e_hi - 1e-9)
        if shi <= slo * (1.0 + 1e-9):
            shi = slo * base
        return (slo, shi)

    def _makeXBounds(
        self,
        vals: Iterable[Any],
        *,
        exact: bool = False,
        bar_pad: bool = False,
    ) -> tuple[float, float, bool] | None:
        """Build ``(lo, hi, exact)`` x-bounds from ``vals``, filtering ``<= 0`` when ``xscale='log'``."""
        is_log = self.xscale == "log"
        fin = [float(v) for v in vals if np.isfinite(float(v)) and (not is_log or float(v) > 0.0)]
        if not fin:
            return None
        if bar_pad:
            if is_log:
                ux = sorted(set(fin))
                if len(ux) >= 2:
                    min_rat = min((b / a for a, b in zip(ux[:-1], ux[1:]) if b / a > 1.0 + 1e-8), default=1.5)
                    fac = min_rat ** 0.6
                    return (ux[0] / fac, ux[-1] * fac, True)
                return (ux[0] / 1.5, ux[0] * 1.5, True)
            ux = sorted({round(v, 9) for v in fin})
            if len(ux) >= 2:
                step_x = min((b - a for a, b in zip(ux[:-1], ux[1:]) if b - a > 1e-8), default=1.0)
                return (ux[0] - 0.6 * step_x, ux[-1] + 0.6 * step_x, True)
            half_s = 0.35 if 0.0 <= ux[0] <= 1.0 else 0.5
            return (ux[0] - half_s, ux[0] + half_s, True)
        return (min(fin), max(fin), exact)

    def _makeYBounds(
        self,
        vals: Iterable[Any],
        *,
        include_zero: bool = False,
        exact: bool = False,
    ) -> tuple[float, float, bool, bool] | None:
        """Build ``(lo, hi, include_zero, exact)`` y-bounds from ``vals``, filtering ``<= 0`` when ``yscale='log'``."""
        is_log = self.yscale == "log"
        fin = [float(v) for v in vals if np.isfinite(float(v)) and (not is_log or float(v) > 0.0)]
        if not fin:
            return None
        return (min(fin), max(fin), False if is_log else include_zero, exact)

    @staticmethod
    def _isAutoRangeSpec(spec: Any) -> bool:
        """Return True if ``spec`` requests automatic data range inference."""
        if spec is None:
            return True
        if isinstance(spec, str):
            if spec.strip().lower() == "auto":
                return True
            raise ValueError(f"range must be a (min, max) pair or 'auto', got {spec!r}")
        if isinstance(spec, Sequence) and len(spec) == 2:
            return False
        raise ValueError(f"range must be a (min, max) pair or 'auto', got {spec!r}")

    @staticmethod
    def _isAutoSizeSpec(val: Any) -> bool:
        """Return True when a bar/box width or height should be computed automatically."""
        if val is None:
            return True
        if isinstance(val, str):
            if val.strip().lower() == "auto":
                return True
            raise ValueError(f"size must be a positive number or 'auto', got {val!r}")
        return False

    @staticmethod
    def _resolveNiceAutoSpan(
        lo: float,
        hi: float,
        *,
        include_zero: bool = False,
        exact: bool = False,
        pad_frac: float = 0.0,
    ) -> tuple[float, float]:
        """Snap ``(lo, hi)`` to clean ``1/2/2.5/5 x 10^k`` endpoints (or keep ``exact`` domain)."""
        if exact:
            if hi - lo <= 1e-12 * max(1.0, abs(lo), abs(hi)):
                return (lo - 0.5, hi + 0.5)
            return (lo, hi)
        if include_zero:
            lo, hi = min(lo, 0.0), max(hi, 0.0)
        if hi - lo <= 1e-12 * max(1.0, abs(lo), abs(hi)):
            if 0.0 < lo < 1.0 and not include_zero:
                return (0.0, 1.0)
            if abs(lo) <= 1e-12:
                return (0.0, 1.0) if include_zero else (-1.0, 1.0)
            pad = abs(lo) * 0.1 or 1.0
            lo, hi = lo - pad, hi + pad
        elif pad_frac > 0.0:
            span0 = hi - lo
            if include_zero:
                if lo >= 0.0:
                    hi += pad_frac * span0
                elif hi <= 0.0:
                    lo -= pad_frac * span0
                else:
                    lo -= pad_frac * span0
                    hi += pad_frac * span0
            else:
                lo -= pad_frac * span0
                hi += pad_frac * span0

        span = hi - lo
        target = 5
        raw = span / target
        base_exp = math.floor(math.log10(raw))
        mult_pen = {1.0: 0.0, 2.0: 0.05, 5.0: 0.10, 2.5: 0.20}
        best_score: float | None = None
        best_pair = (lo, hi)
        for exp in (base_exp - 1, base_exp, base_exp + 1):
            mag = 10.0 ** exp
            for mult in (1.0, 2.0, 2.5, 5.0):
                s = mult * mag
                slo = math.floor(lo / s + 1e-9) * s
                shi = math.ceil(hi / s - 1e-9) * s
                if abs(slo) < 1e-12 * s:
                    slo = 0.0
                if abs(shi) < 1e-12 * s:
                    shi = 0.0
                n_int = max(1, round((shi - slo) / s))
                if n_int < 4:
                    err = (4 - n_int) * 1.45 + 0.20
                else:
                    err = max(0.0, (n_int - 6) * 0.72) + 0.18 * abs(n_int - 5)
                if n_int < 2:
                    err += 10.0
                waste = ((shi - slo) - span) / span
                score = err + 3.6 * waste + mult_pen[mult]
                if best_score is None or score < best_score:
                    best_score = score
                    best_pair = (round(slo, 10), round(shi, 10))
        return best_pair

    def _computeCurrentAutoRanges(self) -> tuple[float, float, float, float]:
        """Compute updated ``(_x, x_, _y, y_)`` from accumulated series bounds."""
        nx0, nx1 = float(self._x), float(self.x_)
        ny0, ny1 = float(self._y), float(self.y_)
        if self._auto_x and self._data_x_bounds:
            x_lo = min(b[0] for b in self._data_x_bounds)
            x_hi = max(b[1] for b in self._data_x_bounds)
            exact_xs = [b for b in self._data_x_bounds if b[2]]
            tol_x = 1e-9 * max(1.0, abs(x_hi - x_lo))
            use_exact_x = bool(exact_xs) and (
                min(b[0] for b in exact_xs) <= x_lo + tol_x
                and max(b[1] for b in exact_xs) >= x_hi - tol_x
            )
            if self.xscale == "log":
                nx0, nx1 = self._resolveNiceLogAutoSpan(x_lo, x_hi, base=self.xbase, exact=use_exact_x)
            else:
                nx0, nx1 = self._resolveNiceAutoSpan(x_lo, x_hi, exact=use_exact_x)
        if self._auto_y and self._data_y_bounds:
            y_lo = min(b[0] for b in self._data_y_bounds)
            y_hi = max(b[1] for b in self._data_y_bounds)
            exact_ys = [b for b in self._data_y_bounds if b[3]]
            tol_y = 1e-9 * max(1.0, abs(y_hi - y_lo))
            use_exact_y = bool(exact_ys) and (
                min(b[0] for b in exact_ys) <= y_lo + tol_y
                and max(b[1] for b in exact_ys) >= y_hi - tol_y
            )
            if self.yscale == "log":
                ny0, ny1 = self._resolveNiceLogAutoSpan(y_lo, y_hi, base=self.ybase, exact=use_exact_y)
            else:
                inc_zero_y = any(b[2] for b in self._data_y_bounds)
                pad_f = 0.04 if inc_zero_y else 0.0
                ny0, ny1 = self._resolveNiceAutoSpan(
                    y_lo, y_hi, include_zero=inc_zero_y, exact=use_exact_y, pad_frac=pad_f
                )
        return (nx0, nx1, ny0, ny1)

    @staticmethod
    def _poolMinDx(series_pool: Sequence[Sequence[float]]) -> float | None:
        """Compute minimum positive spacing across pooled bar x-positions."""
        ux = sorted({round(float(v), 9) for seq in series_pool for v in seq if np.isfinite(float(v))})
        if len(ux) < 2:
            return None
        diffs = [b - a for a, b in zip(ux[:-1], ux[1:]) if b - a > 1e-8]
        return min(diffs) if diffs else None

    def _resolveAutoBarWidth(
        self,
        xs: Sequence[Number],
        *,
        frac: float = 0.68,
        max_px: float = 68.0,
        min_px: float = 1.5,
        use_grouped_pool: bool = False,
    ) -> float:
        """Compute an automatic canvas-unit bar or box width from adjacent data spacing."""
        plot_w = max(20.0, abs(float(self.width - self.m_x) - float(self.O_x)))
        if self.xscale == "log":
            pool_vals = (
                [v for seq in self._auto_bar_series_xs for v in seq if np.isfinite(v) and v > 0]
                if (use_grouped_pool and self._auto_bar_series_xs)
                else [float(v) for v in xs if np.isfinite(float(v)) and float(v) > 0]
            )
            cxs = sorted({round(float(self.mapToCanvas(v, self._y)[0]), 4) for v in pool_vals})
            if len(cxs) >= 2:
                px_diffs = [b - a for a, b in zip(cxs[:-1], cxs[1:]) if b - a > 0.25]
                if px_diffs:
                    pitch_px = min(px_diffs)
                    lo_c = min(min_px, 0.84 * pitch_px)
                    hi_c = max(lo_c, min(max_px, 0.28 * plot_w))
                    return round(max(lo_c, min(hi_c, frac * pitch_px)), 2)
            return round(min(44.0, max(12.0, 0.14 * plot_w)), 2)
        min_dx: float | None = None
        if use_grouped_pool and self._combined_bar_min_dx is not None:
            min_dx = self._combined_bar_min_dx
        else:
            ux = sorted({round(float(v), 9) for v in xs if np.isfinite(float(v))})
            if len(ux) >= 2:
                diffs = [b - a for a, b in zip(ux[:-1], ux[1:]) if b - a > 1e-8]
                if diffs:
                    min_dx = min(diffs)
        if min_dx is not None and abs(float(self.x_) - float(self._x)) > 1e-12:
            pitch_px = abs(float(self.mapToCanvas(float(self._x) + min_dx, self._y)[0]) - float(self.mapToCanvas(self._x, self._y)[0]))
            lo_c = min(min_px, 0.84 * pitch_px)
            hi_c = max(lo_c, min(max_px, 0.28 * plot_w))
            return round(max(lo_c, min(hi_c, frac * pitch_px)), 2)
        return round(min(44.0, max(12.0, 0.14 * plot_w)), 2)

    def _opsHaveCustomTicks(self) -> tuple[bool, bool]:
        """Return ``(has_custom_x, has_custom_y)`` across recorded top-level plot ops."""
        cx = False
        cy = False
        for rec in self._plot_ops:
            nm = rec["name"]
            kw = rec["kwargs"]
            if nm == "addTicksX":
                cx = True
            elif nm == "addTicksY":
                cy = True
            elif nm in ("addBoxPlot", "addViolinPlot", "addCandlestick") and kw.get("labels") is not None:
                cx = True
            elif nm == "addHeatmap":
                if kw.get("x_labels") is not None:
                    cx = True
                if kw.get("y_labels") is not None:
                    cy = True
            elif nm == "addGantt" and kw.get("show_labels", True):
                cy = True
        return (cx, cy)

    def _beginPlotOp(
        self,
        name: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        *,
        x_bounds: tuple[float, float, bool] | None = None,
        y_bounds: tuple[float, float, bool, bool] | None = None,
        auto_bar_xs: Sequence[float] | None = None,
    ) -> bool:
        """Record a top-level Plot op; return True if a full replay already executed it."""
        if self._internal_depth > 0 or self._replaying_plot_ops or self._replaying_setup:
            return False
        if len(self.contents) != self._managed_content_len:
            self._has_raw_canvas = True
        if len(self.legend_items) > self._managed_legend_len:
            self._external_legend_items.extend(self.legend_items[self._managed_legend_len:])
            self._managed_legend_len = len(self.legend_items)

        op_state = (
            self._color_index,
            self._active_series_id,
            self._line_markers,
            self._series_seq,
            dict(self._axis_format),
        )
        needs_replay = False

        if auto_bar_xs is not None:
            had_prev_bars = len(self._auto_bar_series_xs) > 0
            old_dx = self._combined_bar_min_dx
            self._auto_bar_series_xs.append(tuple(float(v) for v in auto_bar_xs))
            new_dx = self._poolMinDx(self._auto_bar_series_xs)
            self._combined_bar_min_dx = new_dx
            if had_prev_bars and new_dx is not None and (old_dx is None or new_dx < old_dx - 1e-8):
                needs_replay = True

        range_changed = False
        if self._auto_x and x_bounds is not None and np.isfinite(x_bounds[0]) and np.isfinite(x_bounds[1]):
            xb_lo, xb_hi = min(x_bounds[0], x_bounds[1]), max(x_bounds[0], x_bounds[1])
            if self.xscale == "log":
                if xb_hi > 0.0:
                    self._data_x_bounds.append((xb_lo if xb_lo > 0.0 else xb_hi * 0.1, xb_hi, x_bounds[2]))
                    range_changed = True
            else:
                self._data_x_bounds.append((xb_lo, xb_hi, x_bounds[2]))
                range_changed = True
        if self._auto_y and y_bounds is not None and np.isfinite(y_bounds[0]) and np.isfinite(y_bounds[1]):
            yb_lo, yb_hi = min(y_bounds[0], y_bounds[1]), max(y_bounds[0], y_bounds[1])
            if self.yscale == "log":
                if yb_hi > 0.0:
                    self._data_y_bounds.append((yb_lo if yb_lo > 0.0 else yb_hi * 0.1, yb_hi, False, y_bounds[3]))
                    range_changed = True
            else:
                self._data_y_bounds.append((yb_lo, yb_hi, y_bounds[2], y_bounds[3]))
                range_changed = True

        if range_changed:
            nx0, nx1, ny0, ny1 = self._computeCurrentAutoRanges()
            if (
                abs(nx0 - float(self._x)) > 1e-11
                or abs(nx1 - float(self.x_)) > 1e-11
                or abs(ny0 - float(self._y)) > 1e-11
                or abs(ny1 - float(self.y_)) > 1e-11
            ):
                self._x, self.x_, self._y, self.y_ = nx0, nx1, ny0, ny1
                if not self._plot_ops and not self._has_raw_canvas:
                    self._setLayout(self._origin_spec, self._margins_spec)
                elif not self._has_raw_canvas:
                    needs_replay = True

        self._plot_ops.append({"name": name, "args": args, "kwargs": kwargs, "state": op_state})
        cx_ticks, cy_ticks = self._opsHaveCustomTicks()
        if (cx_ticks and self._drew_easy_ticks_x) or (cy_ticks and self._drew_easy_ticks_y):
            needs_replay = True
        if needs_replay and not self._has_raw_canvas:
            self._replayPlotOps()
            return True
        return False

    def _endPlotOp(self) -> None:
        """Update managed content/legend watermarks after a top-level Plot op finishes."""
        if self._internal_depth == 0 and not self._replaying_plot_ops and not self._replaying_setup:
            self._managed_content_len = len(self.contents)
            self._managed_legend_len = len(self.legend_items)

    def _replayPlotOps(self, *, target_width: float | None = None, target_height: float | None = None) -> None:
        """Reset Plot drawing state and replay all recorded ops under updated ranges/margins."""
        if self._has_raw_canvas or not self._plot_ops:
            return
        self.defs = [d for d in self.defs if not d.startswith('<linearGradient id="grad_sf_cbar_')]
        self.gradients = {g for g in self.gradients if not str(g).startswith("sf_cbar_")}
        self._cbar_seq = 0
        self.curr_latex_eq_num = 0
        self.contents.clear()
        self.width = self._init_width if target_width is None else float(target_width)
        self.height = self._init_height if target_height is None else float(target_height)
        self._setup_calls.clear()
        self._setup_content_end = 0
        self._replay_pending_bounds.clear()
        self._reserved_xlabel_band = None
        self._reserved_ylabel_band = None
        self._left_shift_x = 0.0
        self._top_shift_y = 0.0
        self._title_indices.clear()
        self._last_xtick_rotation = 0.0
        self._pre_legend_margins = None
        self._setLayout(self._origin_spec, self._margins_spec, _keep_spec=True)
        self._bottom_ink_y = float(self.O_y)
        self.legend_items = list(self._external_legend_items)
        self._tick_extent = {'x': None, 'y': None}
        self._tick_labels = {'x': [], 'y': []}
        self._in_easy_ticks = False
        self._drew_easy_ticks_x = False
        self._drew_easy_ticks_y = False
        self._color_index = 0
        self._series_seq = 0
        self._active_series_id = None
        self._line_markers = False
        self._legend_hits.clear()
        self._legend_obstacles.clear()
        self._last_legend_anchor = None

        self._replaying_plot_ops = True
        try:
            for rec in self._plot_ops:
                c_idx, act_sid, lm_flag, s_seq, ax_fmt = rec["state"]
                self._color_index = c_idx
                self._active_series_id = act_sid
                self._line_markers = lm_flag
                self._series_seq = s_seq
                self._axis_format = dict(ax_fmt)
                getattr(self, rec["name"])(*rec["args"], **rec["kwargs"])
        finally:
            self._replaying_plot_ops = False
            self._active_series_id = None
            self._line_markers = False
            self._managed_content_len = len(self.contents)
            self._managed_legend_len = len(self.legend_items)
        if self._parent_figure is not None and not getattr(self._parent_figure, "_harmonizing", False):
            self._parent_figure._syncSubplotGrowth()

    def _measureLatexBox(self, tex: Any, size: Number) -> tuple[float, float]:
        """Measure rendered ``(width, height)`` of a LaTeX string at ``size`` (with safe fallback when mocked/missing)."""
        if "addLaTeX" not in self.__dict__ and type(self).addLaTeX is Canvas.addLaTeX:
            try:
                _, w, h = tex2svg(str(tex), self.curr_latex_eq_num, executables=self.executables)
                scale = float(size) / 16.0
                return (float(w) * scale, float(h) * scale)
            except (FileNotFoundError, RuntimeError):
                pass
        return self._blockSize(tex, size)

    def _nextSeriesId(self) -> int:
        """Return the active series override ID or allocate a new sequential series ID."""
        if self._active_series_id is not None:
            return self._active_series_id
        sid = self._series_seq
        self._series_seq += 1
        return sid

    def _tagAttrLast(self, attr_str: str, count: int = 1) -> None:
        """Inject raw XML attribute text in-place onto the last ``count`` SVG elements."""
        if not attr_str:
            return
        n = len(self.contents)
        for idx in range(max(0, n - count), n):
            elem = self.contents[idx]
            if not isinstance(elem, str):
                continue
            if elem.endswith("/>"):
                self.contents[idx] = elem[:-2] + attr_str + "/>"
            else:
                close = elem.find(">")
                if close > 0:
                    self.contents[idx] = elem[:close] + attr_str + elem[close:]

    def _renderParts(self) -> tuple[list[str], list[str], set[str]]:
        """Collect definitions, drawing markup (scoped to this plot's bounds) and used fonts."""
        defs, contents, fonts = Canvas._renderParts(self)
        if not self.contents:
            return defs, contents, fonts
        bx0 = min(float(self.O_x), float(self.width - self.m_x))
        by0 = min(float(self.m_y), float(self.O_y))
        bx1 = max(float(self.O_x), float(self.width - self.m_x))
        by1 = max(float(self.m_y), float(self.O_y))
        box_attr = f' data-sf-box="{bx0:.2f},{by0:.2f},{bx1:.2f},{by1:.2f}"' if self.tooltips else ""
        dx = float(self._left_shift_x)
        dy = float(self._top_shift_y)
        panel_x0_str = f"{-dx:.2f}" if abs(dx) > 1e-6 else "0"
        panel_y0_str = f"{-dy:.2f}" if abs(dy) > 1e-6 else "0"
        panel_x1 = float(self.width) - dx
        panel_y1 = float(self.height) - dy
        panel_attr = f' data-sf-panel="{panel_x0_str},{panel_y0_str},{panel_x1:.2f},{panel_y1:.2f}"'
        tf_attr = f' transform="translate({dx:.2f} {dy:.2f})"' if (abs(dx) > 1e-6 or abs(dy) > 1e-6) else ""
        leg_rects = [
            f'<rect class="sf-leg-hit" data-sf-leg="{sid}" x="{lx:.2f}" y="{ly:.2f}" width="{lw:.2f}" height="{lh:.2f}" rx="4" fill="#64748b" fill-opacity="0" stroke="none"><title>Click to toggle series \u00b7 Double-click or Alt-click to solo</title></rect>'
            for (lx, ly, lw, lh, sid) in self._legend_hits
        ]
        has_bg = bool(self.background and self.background != "none")
        prefix = contents[:1] if has_bg else []
        body = contents[1:] if has_bg else contents
        return defs, prefix + [f'<g class="sf-plot-scope"{tf_attr}{box_attr}{panel_attr}>', *body, *leg_rects, "</g>"], fonts

    def nextColor(self) -> Color:
        """Return the next color from ``self.style.palette`` and advance the cycle.

        Series methods (:meth:`addPlot`, :meth:`addScatterPlot`, :meth:`addBarPlot`)
        call this automatically when ``color`` is omitted (``None``). Call it
        directly when you want annotations, bands or markers to share the cycle.
        """
        palette = self.style.palette
        color = palette[self._color_index % len(palette)]
        self._color_index += 1
        return color

    def resetColors(self, index: int = 0) -> None:
        """Reset the automatic series color cycle to ``index`` (default 0)."""
        self._color_index = int(index)

    def _setLayout(self, origin: Point | Literal["auto"] | None, margins: Point | Literal["auto"] | None, *, _keep_spec: bool = False) -> None:
        """Resolve origin/margins and warn/fall back when automatic space is insufficient."""
        if not _keep_spec:
            self._origin_spec = origin
            self._margins_spec = margins
        width, height = self.width, self.height
        self._auto_origin = (origin == "auto")
        self._auto_margins = (margins == "auto")
        if origin == "auto" or margins == "auto":
            auto_left, auto_bottom, auto_right, auto_top = self._autoMargins()
        if origin is None:
            self.O_x = 0.15 * width
            self.O_y = 0.85 * height
        elif origin == "auto":
            self.O_x = auto_left
            self.O_y = height - auto_bottom
        else:
            (self.O_x, self.O_y) = origin # this is where the bottom left corner of our plot will be positioned on the canvas
        if margins is None:
            self.m_x = 0.1 * width
            self.m_y = 0.1 * height
        elif margins == "auto":
            self.m_x = auto_right
            self.m_y = auto_top
        else:
            (self.m_x, self.m_y) = margins # this is how much space will be left out on the right hand side and on the top
        if (origin == "auto" or margins == "auto") and (self.O_x >= width - self.m_x or self.m_y >= self.O_y):
            warnings.warn(f"the {width}x{height} canvas is too small for automatic margins with the current font sizes; falling back to percentage margins (pass origin/margins or a smaller PlotStyle)", stacklevel=3)
            self._setLayout(None if origin == "auto" else origin, None if margins == "auto" else margins, _keep_spec=True)
        self._bottom_ink_y = float(self.O_y)

    def _autoMargins(self) -> tuple[float, float, float, float]:
        # Estimates (left, bottom, right, top) margins that fit tick labels,
        # axis labels and a title, using the sizes in self.style. Tick label
        # widths are estimated from the axis range formatted like easyTicks.
        """Estimate left/bottom/right/top margins from endpoint labels, fonts and extras."""
        s = self.style
        font = self.default_font
        tick_out = s.tick_length / 2
        def label_width(v: Number, axis: str = "y") -> float:
            """Measure an endpoint tick label using any active axis formatter, log superscript, or 2-decimal default."""
            fmt = self._axis_format.get(axis)
            if fmt is not None:
                try:
                    return text_width(_apply_tick_format(v, fmt), s.tick_size, font)
                except Exception:
                    pass
            sc = self.yscale if axis == "y" else self.xscale
            if sc == "log":
                base = self.ybase if axis == "y" else self.xbase
                fv = max(float(v), 1e-300)
                exp_f = round(math.log(fv) / math.log(base))
                if abs(fv - (base ** exp_f)) <= 1e-6 * fv:
                    return text_width(self._formatLogPowerLabel(exp_f, base, wide_span=True), s.tick_size, font)
                return text_width(f"{fv:g}", s.tick_size, font)
            return text_width(f'{v:.2f}', s.tick_size, font)
        ytick_w = max(label_width(self._y, "y"), label_width(self.y_, "y"))
        left = s.outer_pad + s.label_size + s.label_pad * s.label_size + ytick_w + s.tick_pad * s.tick_size + tick_out
        bottom = s.outer_pad + s.label_size + s.label_pad * s.label_size + s.tick_size + s.tick_pad * s.tick_size + tick_out
        # Directed axes (easyAxes defaults: thickness 2) run past the plot area
        # by axis_gap + head length; keep that inside the canvas too.
        overhang = self._axisOverhang(True, 2)
        right = max(s.outer_pad + max(label_width(self.x_, "x") / 2, s.outer_pad), overhang + s.outer_pad / 2)
        top = max(s.outer_pad + s.line_height * s.title_size + s.title_pad * s.title_size, overhang + s.outer_pad / 2)
        extra_left, extra_bottom, extra_right, extra_top = getattr(self, '_extra_margins', (0, 0, 0, 0))
        out_l, out_b, out_r, out_t = left + extra_left, bottom + extra_bottom, right + extra_right, top + extra_top
        hmin = getattr(self, '_harmonized_min', None)
        if hmin:
            out_l = max(out_l, hmin.get("left", 0.0))
            out_b = max(out_b, hmin.get("bottom", 0.0))
            out_r = max(out_r, hmin.get("right", 0.0))
            out_t = max(out_t, hmin.get("top", 0.0))
        return out_l, out_b, out_r, out_t

    def _blockSize(self, text: Any, size: Number) -> tuple[float, float]:
        # Measured (width, height) of an unrotated text block. A single line is
        # taken to be ~1 em tall (ascender to descender of the glyphs).
        """Estimate unrotated text width and glyph-block height for plot spacing (using exact KaTeX box metrics)."""
        lines = self._textLines(text, size, self.default_font, False, False, None)
        sz = float(size)
        if not any(("$" in ln or "\\(" in ln or "\\[" in ln) and has_math_tokens(ln) for ln in lines):
            width = max((text_width(line, size, self.default_font) for line in lines), default=0.0)
            height = sz * (1 + self.style.line_height * (len(lines) - 1))
            return width, height
        metrics = [_measure_line_metrics(ln, sz, self.default_font) for ln in lines]
        width = max((m[0] for m in metrics), default=0.0)
        line_hs = [max(sz, m[1] + m[2]) for m in metrics]
        gap_h = max(0.0, (float(self.style.line_height) - 0.92) * sz) * max(0, len(lines) - 1)
        return width, sum(line_hs) + gap_h

    def _recordTickExtent(self, axis: str, extent: float) -> None:
        """Retain the maximum recorded outward tick-label extent for an axis."""
        prev = self._tick_extent[axis]
        self._tick_extent[axis] = extent if prev is None else max(prev, extent)

    def tickExtent(self, axis: Literal["x", "y"]) -> float:
        """Distance from the x or y axis to the outer edge of its tick labels.

        Falls back to the outward half of a default tick notch if no tick
        labels have been drawn on that axis yet.
        """
        extent = self._tick_extent[axis]
        return self.style.tick_length / 2 if extent is None else extent

    def mapToCanvas(self, x: Number, y: Number) -> Point:
        """Return the user-unit position of data point ``(x, y)`` under linear or logarithmic scaling."""
        if (
            self._internal_depth == 0
            and not self._replaying_plot_ops
            and not self._replaying_setup
            and self._parent_figure is not None
        ):
            self._parent_figure._harmonizePlotMargins()
        if self.xscale == "log":
            fx = max(float(x), min(float(self._x), float(self.x_)) * 1e-6, 1e-300)
            lx0, lx1 = math.log(float(self._x)), math.log(float(self.x_))
            alpha = (math.log(fx) - lx0) / (lx1 - lx0)
        else:
            alpha = (x - self._x) / (self.x_ - self._x)
        if self.yscale == "log":
            fy = max(float(y), min(float(self._y), float(self.y_)) * 1e-6, 1e-300)
            ly0, ly1 = math.log(float(self._y)), math.log(float(self.y_))
            beta = (math.log(fy) - ly0) / (ly1 - ly0)
        else:
            beta = (y - self._y) / (self.y_ - self._y)
        x_canvas = self.O_x * (1 - alpha) + (self.width - self.m_x) * alpha
        y_canvas = self.O_y * (1 - beta) + self.m_y * beta
        return (x_canvas, y_canvas)

    def _recordTickLabel(self, axis: str, value: Number, label: Any) -> None:
        """Remember explicit non-trivial tick labels so tooltips show category/custom names."""
        if self._in_easy_ticks:
            return
        fv = float(value)
        text = "\n".join(str(t) for t in label) if isinstance(label, (list, tuple)) else str(label)
        try:
            if abs(float(text) - fv) <= 1e-9 * max(1.0, abs(fv)):
                return
        except ValueError:
            pass
        self._tick_labels[axis].append((fv, text))

    def _formatAxisValue(self, axis: str, value: Number) -> str:
        """Format a data value along ``axis``, preferring a matching custom tick label or axis formatter."""
        fv = float(value)
        tol = 1e-9 * max(1.0, abs(fv))
        for tv, text in reversed(self._tick_labels[axis]):
            if abs(tv - fv) <= tol:
                return text
        fmt = self._axis_format.get(axis)
        if fmt is not None:
            return _apply_tick_format(self._unwrapNum(value), fmt)
        return _format_tooltip_number(fv)

    def _tagLast(
        self,
        tip: str | None,
        *,
        header: str | None = None,
        color: Color | None = None,
        cls: str = "sf-mark",
        count: int = 1,
        series_id: int | None = None,
        xy: tuple[float, float] | None = None,
    ) -> None:
        """Attach tooltip attributes in-place to the most recently appended ``count`` SVG elements."""
        if not tip:
            return
        attrs = _tooltip_attrs(tip, header=header, color=color, cls=cls, series_id=series_id, xy=xy)
        n = len(self.contents)
        for idx in range(max(0, n - count), n):
            elem = self.contents[idx]
            if not isinstance(elem, str):
                continue
            if elem.endswith("/>"):
                self.contents[idx] = elem[:-2] + attrs + "/>"
            else:
                close = elem.find(">")
                if close > 0:
                    self.contents[idx] = elem[:close] + attrs + elem[close:]

    @staticmethod
    def _materializeTooltipSeq(tooltip: Any) -> Any:
        """Materialize generator/iterable tooltip specs while leaving strings, bools and callables intact."""
        if tooltip is None or isinstance(tooltip, (bool, str, bytes)) or callable(tooltip):
            return tooltip
        if isinstance(tooltip, Iterable):
            return list(tooltip)
        raise TypeError("tooltip must be a bool, format string, sequence, callable, or None")

    @staticmethod
    def _unwrapNum(v: Number) -> int | float:
        """Unwrap NumPy scalar numbers while preserving Python ``int`` vs ``float``."""
        if isinstance(v, np.generic):
            return v.item()
        return v  # type: ignore[return-value]

    def _resolvePointTooltip(
        self,
        tooltip: Any,
        index: int,
        x_val: Number,
        y_val: Number,
        *,
        label: str | None = None,
        default_body: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> tuple[str | None, str | None]:
        """Resolve ``(header, body)`` tooltip strings for point ``index`` of a 2D series."""
        if tooltip is False or (tooltip is None and not self.tooltips):
            return (None, None)
        xv, yv = self._unwrapNum(x_val), self._unwrapNum(y_val)
        x_lbl = self._formatAxisValue("x", xv)
        y_lbl = self._formatAxisValue("y", yv)
        if tooltip is None or tooltip is True:
            body = default_body if default_body is not None else f"x: {x_lbl}\ny: {y_lbl}"
            return (label, body)
        if isinstance(tooltip, str):
            ctx: dict[str, Any] = {
                "x": xv,
                "y": yv,
                "x_label": x_lbl,
                "y_label": y_lbl,
                "label": label or "",
                "i": index,
            }
            if extra:
                ctx.update(extra)
            return (None, tooltip.format(**ctx))
        if callable(tooltip):
            res = tooltip(xv, yv)
            if res is None or res is False:
                return (None, None)
            if isinstance(res, tuple) and len(res) == 2:
                return (None if res[0] is None else str(res[0]), None if res[1] is None else str(res[1]))
            return (None, str(res))
        if isinstance(tooltip, Sequence):
            if index >= len(tooltip):
                return (None, None)
            entry = tooltip[index]
            if entry is None or entry is False:
                return (None, None)
            if isinstance(entry, tuple) and len(entry) == 2:
                return (None if entry[0] is None else str(entry[0]), None if entry[1] is None else str(entry[1]))
            return (None, str(entry))
        raise TypeError("tooltip must be a bool, format string, sequence, callable, or None")

    def _resolveItemTooltip(
        self,
        tooltip: Any,
        index: int,
        info: dict[str, Any],
        default_header: str | None,
        default_body: str,
    ) -> tuple[str | None, str | None]:
        """Resolve ``(header, body)`` tooltip strings for structured items (box plots, Gantt bars)."""
        if tooltip is False or (tooltip is None and not self.tooltips):
            return (None, None)
        if tooltip is None or tooltip is True:
            return (default_header, default_body)
        if isinstance(tooltip, str):
            return (None, tooltip.format(**info))
        if callable(tooltip):
            res = tooltip(info)
            if res is None or res is False:
                return (None, None)
            if isinstance(res, tuple) and len(res) == 2:
                return (None if res[0] is None else str(res[0]), None if res[1] is None else str(res[1]))
            return (None, str(res))
        if isinstance(tooltip, Sequence):
            if index >= len(tooltip):
                return (None, None)
            entry = tooltip[index]
            if entry is None or entry is False:
                return (None, None)
            if isinstance(entry, tuple) and len(entry) == 2:
                return (None if entry[0] is None else str(entry[0]), None if entry[1] is None else str(entry[1]))
            return (None, str(entry))
        raise TypeError("tooltip must be a bool, format string, sequence, callable, or None")

    def _recordObstacleRect(self, x0: Number, y0: Number, x1: Number, y1: Number) -> None:
        """Record a canvas-space rectangle obstacle for automatic legend placement."""
        fx0, fy0, fx1, fy1 = float(x0), float(y0), float(x1), float(y1)
        if np.isfinite(fx0) and np.isfinite(fy0) and np.isfinite(fx1) and np.isfinite(fy1):
            self._legend_obstacles.append(("rect", min(fx0, fx1), min(fy0, fy1), max(fx0, fx1), max(fy0, fy1)))

    def _recordObstacleCircle(self, cx: Number, cy: Number, r: Number) -> None:
        """Record a canvas-space circular marker obstacle for automatic legend placement."""
        fcx, fcy, fr = float(cx), float(cy), max(0.0, float(r))
        if np.isfinite(fcx) and np.isfinite(fcy) and np.isfinite(fr):
            self._legend_obstacles.append(("circle", fcx, fcy, fr))

    def _recordObstacleSeg(self, x1: Number, y1: Number, x2: Number, y2: Number, half_w: Number = 1.0) -> None:
        """Record a canvas-space line segment obstacle for automatic legend placement."""
        fx1, fy1, fx2, fy2, fhw = float(x1), float(y1), float(x2), float(y2), max(0.5, float(half_w))
        if np.isfinite(fx1) and np.isfinite(fy1) and np.isfinite(fx2) and np.isfinite(fy2):
            self._legend_obstacles.append(("seg", fx1, fy1, fx2, fy2, fhw))

    def putMarker(self, x: Number, y: Number, marker_type: MarkerType = 'circle', size: Number = 1, color: Color = 'red', on_canvas: bool = True, *, tooltip: bool | str | tuple[str | None, str | None] | None = None) -> None:
        """Draw a circle, cross or square marker; invalid types raise ``ValueError``.

        Despite its name, ``on_canvas=True`` maps ``(x, y)`` from DATA space.
        Pass ``False`` for raw canvas coordinates. ``size`` is a scale factor:
        circles have radius ``5*size``, squares side ``9*size``, crosses span
        ``10*size`` user units. Marker sizes do not scale with data ranges.
        """
        xb = (float(x), float(x), False) if on_canvas else None
        yb = (float(y), float(y), False, False) if on_canvas else None
        if self._beginPlotOp(
            "putMarker",
            (x, y, marker_type, size, color, on_canvas),
            {"tooltip": tooltip},
            x_bounds=xb,
            y_bounds=yb,
        ):
            return
        self._internal_depth += 1
        try:
            raw_x, raw_y = x, y
            if on_canvas:
                (x, y) = self.mapToCanvas(x, y)
            self._drawMarkerShape(x, y, marker_type, size, color)
            if on_canvas:
                self._recordObstacleCircle(x, y, 5.0 * float(size))

            if tooltip is False or (tooltip is None and (not on_canvas or not self.tooltips)):
                return
            mark_cls = "sf-mark sf-lpt" if self._line_markers else "sf-mark"
            pt_xy = (float(x), float(y))
            if tooltip is None or tooltip is True:
                self._tagLast(f"x: {self._formatAxisValue('x', raw_x)}\ny: {self._formatAxisValue('y', raw_y)}", color=color, cls=mark_cls, series_id=self._active_series_id, xy=pt_xy)
            elif isinstance(tooltip, tuple) and len(tooltip) == 2:
                self._tagLast(None if tooltip[1] is None else str(tooltip[1]), header=None if tooltip[0] is None else str(tooltip[0]), color=color, cls=mark_cls, series_id=self._active_series_id, xy=pt_xy)
            else:
                self._tagLast(str(tooltip), color=color, cls=mark_cls, series_id=self._active_series_id, xy=pt_xy)
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def _axisOverhang(self, directed: bool, thickness: Number, arrow_size: Number = 1, arrow_style: ArrowStyle | None = None) -> float:
        """How far an axis runs past the plot area: ``style.axis_gap`` plus the head length."""
        gap = self.style.axis_gap
        return gap + self._arrowLength(thickness, arrow_size, arrow_style) if directed else gap

    def _textBounds(
        self,
        text: Any,
        x: Number,
        y: Number,
        size: Number,
        *,
        rotation: Number = 0,
        anchor: TextAnchor = "middle",
        baseline: TextBaseline = "middle",
        latex: bool = False,
    ) -> tuple[float, float, float, float]:
        """Return ``(x_min, y_min, x_max, y_max)`` in plot-local coordinates for a rendered text or LaTeX block."""
        w, h = self._measureLatexBox(text, size) if latex else self._blockSize(text, size)
        if anchor == "start":
            lx0, lx1 = 0.0, w
        elif anchor == "end":
            lx0, lx1 = -w, 0.0
        else:
            lx0, lx1 = -w / 2.0, w / 2.0
        if baseline == "hanging":
            ly0, ly1 = 0.0, h
        elif baseline in ("text-top", "auto"):
            ly0, ly1 = -h, 0.0
        else:
            ly0, ly1 = -h / 2.0, h / 2.0
        theta = math.radians(float(rotation))
        ct, st = math.cos(theta), math.sin(theta)
        fx, fy = float(x), float(y)
        xs = [fx + lx * ct - ly * st for lx in (lx0, lx1) for ly in (ly0, ly1)]
        ys = [fy + lx * st + ly * ct for lx in (lx0, lx1) for ly in (ly0, ly1)]
        return (min(xs), min(ys), max(xs), max(ys))

    def _ensureCanvasBounds(
        self,
        *,
        x_min: float | None = None,
        x_max: float | None = None,
        y_min: float | None = None,
        y_max: float | None = None,
    ) -> None:
        """Expand canvas shifts/dimensions when post-data labels, ticks or colorbars exceed auto bounds."""
        if self._replaying_setup or not (self._auto_origin or self._auto_margins):
            return
        pad = float(self.style.outer_pad)
        guard = min(2.0, pad)
        grew = False

        vis_x0 = -float(self._left_shift_x)
        if self._auto_origin and x_min is not None and float(x_min) < vis_x0 + guard - 0.25:
            dx = round((vis_x0 + pad) - float(x_min), 2)
            if dx > 0.25:
                self._left_shift_x += dx
                self.width = round(float(self.width) + dx, 2)
                self.m_x = float(self.m_x) + dx
                grew = True

        vis_x1 = float(self.width) - float(self._left_shift_x)
        if self._auto_margins and x_max is not None and float(x_max) > vis_x1 - guard + 0.25:
            dw = round(float(x_max) - (vis_x1 - pad), 2)
            if dw > 0.25:
                self.width = round(float(self.width) + dw, 2)
                self.m_x = float(self.m_x) + dw
                grew = True

        vis_y0 = -float(self._top_shift_y)
        if self._auto_margins and y_min is not None and float(y_min) < vis_y0 + guard - 0.25:
            dy = round((vis_y0 + pad) - float(y_min), 2)
            if dy > 0.25:
                self._top_shift_y += dy
                self.height = round(float(self.height) + dy, 2)
                grew = True

        vis_y1 = float(self.height) - float(self._top_shift_y)
        if self._auto_origin and y_max is not None and float(y_max) > vis_y1 - guard + 0.25:
            dh = round(float(y_max) - (vis_y1 - pad), 2)
            if dh > 0.25:
                self.height = round(float(self.height) + dh, 2)
                grew = True

        if grew and self._parent_figure is not None:
            self._parent_figure._syncSubplotGrowth()

    def _canAdjustAutoLayout(self) -> bool:
        """Return True when auto margins can still expand safely before any data elements are drawn."""
        return (
            (self._auto_origin or self._auto_margins)
            and not self._replaying_setup
            and len(self.contents) == self._setup_content_end
        )

    def _requestOrExpandLayout(
        self,
        *,
        needed_left: float | None = None,
        needed_bottom: float | None = None,
        needed_right: float | None = None,
        needed_top: float | None = None,
    ) -> None:
        """Expand layout margins immediately or queue expanded bounds during setup replay."""
        if self._replaying_setup:
            for key, val in (
                ("left", needed_left),
                ("bottom", needed_bottom),
                ("right", needed_right),
                ("top", needed_top),
            ):
                if val is not None:
                    prev = self._replay_pending_bounds.get(key)
                    self._replay_pending_bounds[key] = float(val) if prev is None else max(prev, float(val))
        elif self._canAdjustAutoLayout():
            self._expandAutoLayout(
                needed_left=needed_left,
                needed_bottom=needed_bottom,
                needed_right=needed_right,
                needed_top=needed_top,
            )

    def _applyLayoutBounds(
        self,
        *,
        needed_left: float | None = None,
        needed_bottom: float | None = None,
        needed_right: float | None = None,
        needed_top: float | None = None,
    ) -> tuple[bool, bool]:
        """Update ``O_x``/``O_y``/``m_x``/``m_y`` (and ``width``/``height`` if ``min_box`` requires)."""
        old_Ox, old_Oy = float(self.O_x), float(self.O_y)
        old_mx, old_my = float(self.m_x), float(self.m_y)
        old_w, old_h = float(self.width), float(self.height)

        new_Ox = max(old_Ox, float(needed_left)) if (self._auto_origin and needed_left is not None) else old_Ox
        cur_bottom = old_h - old_Oy
        new_bottom = max(cur_bottom, float(needed_bottom)) if (self._auto_origin and needed_bottom is not None) else cur_bottom
        new_mx = max(old_mx, float(needed_right)) if (self._auto_margins and needed_right is not None) else old_mx
        new_my = max(old_my, float(needed_top)) if (self._auto_margins and needed_top is not None) else old_my

        min_box_w = min(110.0, 0.35 * self._init_width)
        min_box_h = min(85.0, 0.35 * self._init_height)
        new_w = old_w
        new_h = old_h

        if new_Ox + min_box_w + new_mx > new_w + 0.25 and (self._auto_origin or self._auto_margins):
            new_w = round(new_Ox + min_box_w + new_mx, 2)

        if self._auto_origin:
            if new_my + min_box_h + new_bottom > new_h + 0.25:
                new_h = round(new_my + min_box_h + new_bottom, 2)
            new_Oy = new_h - new_bottom
        else:
            new_Oy = old_Oy
            if self._auto_margins and new_my + min_box_h > new_Oy + 0.25:
                new_my = max(old_my, new_Oy - min_box_h)

        changed = (
            abs(new_Ox - old_Ox) > 0.25
            or abs(new_Oy - old_Oy) > 0.25
            or abs(new_mx - old_mx) > 0.25
            or abs(new_my - old_my) > 0.25
            or abs(new_w - old_w) > 0.25
            or abs(new_h - old_h) > 0.25
        )
        if not changed:
            return (False, False)
        dim_grew = (abs(new_w - old_w) > 0.25) or (abs(new_h - old_h) > 0.25)
        self.width = new_w
        self.height = new_h
        self.O_x = new_Ox
        self.O_y = new_Oy
        self.m_x = new_mx
        self.m_y = new_my
        return (True, dim_grew)

    def _expandAutoLayout(
        self,
        *,
        needed_left: float | None = None,
        needed_bottom: float | None = None,
        needed_right: float | None = None,
        needed_top: float | None = None,
    ) -> None:
        """Expand auto ``O_x``/``O_y``/``m_x``/``m_y`` if setup elements need more room, replaying setup calls."""
        changed, any_dim_grew = self._applyLayoutBounds(
            needed_left=needed_left,
            needed_bottom=needed_bottom,
            needed_right=needed_right,
            needed_top=needed_top,
        )
        if not changed:
            return

        self._bottom_ink_y = float(self.O_y)
        if self._setup_calls:
            order_rank = {"axes": 0, "ticks_x": 1, "ticks_y": 2, "axis_labels": 3, "title": 4}
            ordered_calls = sorted(self._setup_calls, key=lambda c: order_rank.get(c[0], 5))
            for _pass in range(2):
                del self.contents[: self._setup_content_end]
                self._title_indices.clear()
                self._tick_extent = {'x': None, 'y': None}
                self._tick_labels = {'x': [], 'y': []}
                self._bottom_ink_y = float(self.O_y)
                self._replay_pending_bounds = {}
                saved_easy = self._in_easy_ticks
                self._replaying_setup = True
                try:
                    for kind, args, kwargs in ordered_calls:
                        self._in_easy_ticks = kwargs.pop("_easy_flag", False)
                        try:
                            if kind == "axes":
                                self.addAxes(*args, **kwargs)
                            elif kind == "ticks_x":
                                self.addTicksX(*args, **kwargs)
                            elif kind == "ticks_y":
                                self.addTicksY(*args, **kwargs)
                            elif kind == "axis_labels":
                                self.addAxisLabels(*args, **kwargs)
                            elif kind == "title":
                                self.addTitle(*args, **kwargs)
                        finally:
                            kwargs["_easy_flag"] = self._in_easy_ticks
                finally:
                    self._in_easy_ticks = saved_easy
                    self._replaying_setup = False
                self._setup_content_end = len(self.contents)
                pend = self._replay_pending_bounds
                self._replay_pending_bounds = {}
                if not pend:
                    break
                p_changed, p_grew = self._applyLayoutBounds(
                    needed_left=pend.get("left"),
                    needed_bottom=pend.get("bottom"),
                    needed_right=pend.get("right"),
                    needed_top=pend.get("top"),
                )
                any_dim_grew = any_dim_grew or p_grew
                if not p_changed:
                    break
        if any_dim_grew and self._parent_figure is not None:
            self._parent_figure._syncSubplotGrowth()

    def _normXFrac(self, x_val: float) -> float | None:
        """Return normalized ``[0, 1]`` horizontal axis fraction for ``x_val`` (linear or log)."""
        x0, x1 = float(self._x), float(self.x_)
        if self.xscale == "log":
            if x_val <= 0.0 or x0 <= 0.0 or x1 <= 0.0:
                return None
            lx0, lx1 = math.log(x0), math.log(x1)
            denom = lx1 - lx0
            return None if abs(denom) <= 1e-12 else (math.log(x_val) - lx0) / denom
        denom = x1 - x0
        return None if abs(denom) <= 1e-12 else (x_val - x0) / denom

    def _normYFrac(self, y_val: float) -> float | None:
        """Return normalized ``[0, 1]`` vertical axis fraction for ``y_val`` (linear or log)."""
        y0, y1 = float(self._y), float(self.y_)
        if self.yscale == "log":
            if y_val <= 0.0 or y0 <= 0.0 or y1 <= 0.0:
                return None
            ly0, ly1 = math.log(y0), math.log(y1)
            denom = ly1 - ly0
            return None if abs(denom) <= 1e-12 else (math.log(y_val) - ly0) / denom
        denom = y1 - y0
        return None if abs(denom) <= 1e-12 else (y_val - y0) / denom

    def _measureXTicksForAngle(
        self,
        measured: Sequence[tuple[float, float, float]],
        offset: float,
        deg: float,
        text_anchor: TextAnchor | None,
    ) -> tuple[float, float, float]:
        """Return ``(probe_extent, needed_left, needed_right)`` for x-ticks at angle ``deg``."""
        s = self.style
        theta = math.radians(deg)
        sin_t, cos_t = math.sin(theta), abs(math.cos(theta))
        sin_abs = abs(sin_t)
        probe_extent = float(offset)
        reaches: list[tuple[float, float, float]] = []
        for x_val, w, h in measured:
            if sin_abs < 1e-9:
                anc = text_anchor or "middle"
                probe_extent = max(probe_extent, float(offset + h))
                left_reach = w / 2.0 if anc == "middle" else (w if anc == "end" else 0.0)
                right_reach = w / 2.0 if anc == "middle" else (w if anc == "start" else 0.0)
            else:
                anc = text_anchor or ("end" if sin_t < 0 else "start")
                probe_extent = max(probe_extent, float(offset + w * sin_abs + h * cos_t))
                if anc == "end":
                    left_reach = w * cos_t + 0.5 * h * sin_abs
                    right_reach = 0.5 * h * sin_abs
                elif anc == "start":
                    left_reach = 0.5 * h * sin_abs
                    right_reach = w * cos_t + 0.5 * h * sin_abs
                else:
                    left_reach = right_reach = 0.5 * (w * cos_t + h * sin_abs)
            alpha = self._normXFrac(x_val)
            if alpha is not None and (w > 0 or h > 0):
                reaches.append((alpha, left_reach, right_reach))

        needed_left = float(self.O_x)
        needed_right = float(self.m_x)
        op = float(s.outer_pad)
        cur_w = float(self.width)
        for _ in range(2):
            for alpha, l_reach, r_reach in reaches:
                if self._auto_origin and 0.0 <= alpha < 0.98 and l_reach > 0:
                    req_Ox = (l_reach + op - alpha * (cur_w - needed_right)) / (1.0 - alpha)
                    needed_left = max(needed_left, req_Ox)
                if self._auto_margins and 0.02 < alpha <= 1.0 and r_reach > 0:
                    req_mx = (r_reach + op - (1.0 - alpha) * (cur_w - needed_left)) / alpha
                    needed_right = max(needed_right, req_mx)
        return (probe_extent, needed_left, needed_right)

    def _resolveTickRotationX(
        self,
        labels_list: Sequence[tuple[Number, Any]],
        size: float,
        offset: float,
        text_anchor: TextAnchor | None,
    ) -> float:
        """Choose the shallowest non-overlapping x-tick rotation angle using font metrics."""
        measured: list[tuple[float, float, float]] = []
        for xv, lbl in labels_list:
            if lbl is None or str(lbl).strip() == "":
                continue
            w, h = self._blockSize(lbl, size)
            if w > 0:
                measured.append((float(xv), w, h))
        if len(measured) < 2:
            return 0.0
        if self._normXFrac(measured[0][0]) is None and self._normXFrac(measured[-1][0]) is None:
            return 0.0

        sign = 1.0 if text_anchor == "start" else -1.0
        candidates = (0.0, 30.0 * sign, 40.0 * sign, 45.0 * sign, 60.0 * sign, 75.0 * sign, 90.0 * sign)
        can_expand = self._in_setup_or_replay()
        min_box_w = min(110.0, 0.35 * self._init_width)
        gap_u = max(4.0, 0.30 * size)
        gap_v = max(2.5, 0.20 * size)

        best_deg = 0.0
        best_overlap = float("inf")
        for deg in candidates:
            if can_expand:
                _, n_left, n_right = self._measureXTicksForAngle(measured, offset, deg, text_anchor)
                eff_w = max(float(self.width), n_left + min_box_w + n_right) if (self._auto_origin or self._auto_margins) else float(self.width)
                eff_Ox = n_left if self._auto_origin else float(self.O_x)
                eff_right = eff_w - (n_right if self._auto_margins else float(self.m_x))
            else:
                eff_Ox = float(self.O_x)
                eff_right = float(self.width) - float(self.m_x)

            theta = math.radians(deg)
            ct, st = math.cos(theta), math.sin(theta)
            cos_abs, sin_abs = abs(ct), abs(st)

            boxes: list[tuple[float, float, float, float, float]] = []
            for xv, w, h in measured:
                alpha = self._normXFrac(xv)
                if alpha is None:
                    continue
                x_tick = eff_Ox * (1.0 - alpha) + eff_right * alpha
                if sin_abs < 1e-9:
                    anc = text_anchor or "middle"
                    y_center = offset + 0.5 * h
                else:
                    anc = text_anchor or ("end" if st < 0 else "start")
                    y_center = offset + cos_abs * 0.5 * h
                u_anc = x_tick * ct + y_center * st
                v_anc = -x_tick * st + y_center * ct
                if anc == "middle":
                    u0, u1 = u_anc - 0.5 * w, u_anc + 0.5 * w
                elif anc == "end":
                    u0, u1 = u_anc - w, u_anc
                else:
                    u0, u1 = u_anc, u_anc + w
                v0, v1 = v_anc - 0.5 * h, v_anc + 0.5 * h
                boxes.append((x_tick, u0, u1, v0, v1))

            boxes.sort(key=lambda b: b[0])
            overlap_area = 0.0
            n_b = len(boxes)
            for i in range(n_b):
                _, u0_i, u1_i, v0_i, v1_i = boxes[i]
                hi_j = min(n_b, i + 12)
                for j in range(i + 1, hi_j):
                    _, u0_j, u1_j, v0_j, v1_j = boxes[j]
                    ov_u = min(u1_i, u1_j) - max(u0_i, u0_j) + gap_u
                    if ov_u > 0.0:
                        ov_v = min(v1_i, v1_j) - max(v0_i, v0_j) + gap_v
                        if ov_v > 0.0:
                            overlap_area += ov_u * ov_v

            if overlap_area <= 0.0:
                return deg
            if overlap_area < best_overlap:
                best_overlap = overlap_area
                best_deg = deg

        return best_deg

    def _in_setup_or_replay(self) -> bool:
        """Return True when layout margins can still adjust within setup or replay."""
        return (self._auto_origin or self._auto_margins) and (
            self._replaying_setup or len(self.contents) == self._setup_content_end
        )

    def addAxes(self, color: Color | None = None, thickness: Number = 1, directed: bool = False, *, arrow_size: Number = 1, arrow_style: ArrowStyle | None = None) -> None:
        """Draw axes along the bottom and left plot boundaries."""
        if self._beginPlotOp(
            "addAxes",
            (color, thickness, directed),
            {"arrow_size": arrow_size, "arrow_style": arrow_style},
        ):
            return
        self._internal_depth += 1
        try:
            can_record = self._canAdjustAutoLayout()
            eff_color = self.style.ink_color if color is None else color
            overhang = self._axisOverhang(directed, thickness, arrow_size, arrow_style)
            tail = self.style.tick_length / 2
            x_end = self.width - self.m_x + overhang
            y_end = self.m_y - overhang
            if x_end > self.width + 0.5 or y_end < -0.5:
                warnings.warn(f"axis arrowheads extend past the canvas edge; increase the right/top margins by about {max(x_end - self.width, -y_end):.0f} or reduce style.axis_gap", stacklevel=2)
            self.addLine(x1 = self.O_x, x2 = self.O_x, y1 = self.O_y + tail, y2 = y_end, color = eff_color, thickness = thickness, directed=directed, arrow_size=arrow_size, arrow_style=arrow_style)
            self.addLine(y1 = self.O_y, y2 = self.O_y, x1 = self.O_x - tail, x2 = x_end, color = eff_color, thickness = thickness, directed=directed, arrow_size=arrow_size, arrow_style=arrow_style)
            self._bottom_ink_y = max(self._bottom_ink_y, float(self.O_y + tail))
            if can_record:
                self._setup_calls.append(("axes", (color, thickness, directed), {"arrow_size": arrow_size, "arrow_style": arrow_style, "_easy_flag": self._in_easy_ticks}))
                self._setup_content_end = len(self.contents)
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addTicksX(self, labels: Iterable[tuple[Number, Any]], color: Color | None = None, notch_thickness: Number = 2, notch_length: Number | None = None, rotation: Number | Literal["auto"] = "auto", text_anchor: TextAnchor | None = None, text_size: Number | None = None, grid: bool = True, *, pad: Number | None = None) -> None:
        """Add x-axis tick labels and optional vertical grid lines."""
        labels_list = list(labels)
        tx_vals = [float(xv) for xv, _ in labels_list if np.isfinite(float(xv))]
        xb = self._makeXBounds(tx_vals, exact=True) if (tx_vals and not self._in_easy_ticks) else None
        if self._beginPlotOp(
            "addTicksX",
            (labels_list, color, notch_thickness, notch_length, rotation, text_anchor, text_size, grid),
            {"pad": pad},
            x_bounds=xb,
        ):
            return
        self._internal_depth += 1
        try:
            s = self.style
            eff_color = s.ink_color if color is None else color
            size = float(s.tick_size if text_size is None else text_size)
            eff_notch = float(s.tick_length if notch_length is None else notch_length)
            eff_pad = float(s.tick_pad * size if pad is None else pad)
            offset = eff_notch / 2.0 + eff_pad

            if isinstance(rotation, str):
                if rotation.strip().lower() != "auto":
                    raise ValueError(f"invalid rotation {rotation!r}: pass a numeric angle in degrees or 'auto'")
                eff_rot = self._resolveTickRotationX(labels_list, size, offset, text_anchor)
            else:
                eff_rot = float(rotation)
            self._last_xtick_rotation = eff_rot

            theta = np.deg2rad(eff_rot)
            sin_t, cos_t = float(np.sin(theta)), float(abs(np.cos(theta)))
            sin_abs = abs(sin_t)

            can_adjust = self._canAdjustAutoLayout()
            if (can_adjust or self._replaying_setup) and labels_list:
                measured_all = [(float(xv), *self._blockSize(lbl, size)) for xv, lbl in labels_list]
                probe_extent, needed_left, needed_right = self._measureXTicksForAngle(measured_all, offset, eff_rot, text_anchor)
                extra_bottom = getattr(self, "_extra_margins", (0, 0, 0, 0))[1]
                xlabel_band = self._reserved_xlabel_band if self._reserved_xlabel_band is not None else float(s.label_size + s.label_pad * s.label_size)
                needed_bottom = float(s.outer_pad + xlabel_band + probe_extent + extra_bottom)
                self._requestOrExpandLayout(needed_left=needed_left, needed_bottom=needed_bottom, needed_right=needed_right)
                if isinstance(rotation, str) and not self._replaying_setup:
                    eff_rot = self._resolveTickRotationX(labels_list, size, offset, text_anchor)
                    self._last_xtick_rotation = eff_rot
                    theta = np.deg2rad(eff_rot)
                    sin_t, cos_t = float(np.sin(theta)), float(abs(np.cos(theta)))
                    sin_abs = abs(sin_t)

            extent = offset
            min_bx, max_bx = float("inf"), float("-inf")
            min_by, max_by = float("inf"), float("-inf")
            for x, label in labels_list:
                self._recordTickLabel('x', x, label)
                (x_tick, y_tick) = self.mapToCanvas(x, self._y)
                w, h = self._blockSize(label, size)
                if sin_abs < 1e-9:
                    anchor, baseline, y_text = (text_anchor or "middle"), "hanging", y_tick + offset
                    extent = max(extent, offset + h)
                else:
                    anchor = text_anchor or ("end" if sin_t < 0 else "start")
                    baseline, y_text = "middle", y_tick + offset + cos_t * h / 2
                    extent = max(extent, offset + w * sin_abs + h * cos_t)
                self.addText(label, x = x_tick, y = y_text, color = eff_color, rotation = eff_rot, baseline = baseline, anchor = anchor, size = size)
                if w > 0 or h > 0:
                    bx0, by0, bx1, by1 = self._textBounds(label, x_tick, y_text, size, rotation=eff_rot, anchor=anchor, baseline=baseline)
                    min_bx, max_bx = min(min_bx, bx0), max(max_bx, bx1)
                    min_by, max_by = min(min_by, by0), max(max_by, by1)
                if abs(float(x) - float(self._x)) > 1e-9 * max(1.0, abs(float(self.x_) - float(self._x))):
                    self.addLine(x1 = x_tick, x2 = x_tick, y1 = y_tick - eff_notch / 2, y2 = y_tick + eff_notch / 2, color = eff_color, thickness = notch_thickness)
                    if grid:
                        self.addLine(x1 = x_tick, x2 = x_tick, y1 = self.O_y, y2 = self.m_y, color = s.grid_color, thickness = 1, dashed = True, opacity = 0.45)
            self._recordTickExtent('x', extent)
            self._bottom_ink_y = max(self._bottom_ink_y, float(self.O_y + extent))
            if can_adjust:
                self._setup_calls.append(("ticks_x", (labels_list, color, notch_thickness, notch_length, rotation, text_anchor, text_size, grid), {"pad": pad, "_easy_flag": self._in_easy_ticks}))
                self._setup_content_end = len(self.contents)
            elif not self._replaying_setup and min_bx < max_bx:
                self._ensureCanvasBounds(x_min=min_bx, x_max=max_bx, y_min=min_by, y_max=max_by)
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addTicksY(self, labels: Iterable[tuple[Number, Any]], color: Color | None = None, notch_thickness: Number = 2, notch_length: Number | None = None, rotation: Number = 0, text_baseline: TextBaseline = "middle", text_size: Number | None = None, grid: bool = True, *, pad: Number | None = None) -> None:
        """Add y-axis tick labels and optional horizontal grid lines."""
        labels_list = list(labels)
        ty_vals = [float(yv) for yv, _ in labels_list if np.isfinite(float(yv))]
        yb = self._makeYBounds(ty_vals, exact=True) if (ty_vals and not self._in_easy_ticks) else None
        if self._beginPlotOp(
            "addTicksY",
            (labels_list, color, notch_thickness, notch_length, rotation, text_baseline, text_size, grid),
            {"pad": pad},
            y_bounds=yb,
        ):
            return
        self._internal_depth += 1
        try:
            s = self.style
            eff_color = s.ink_color if color is None else color
            size = s.tick_size if text_size is None else text_size
            eff_notch = s.tick_length if notch_length is None else notch_length
            eff_pad = s.tick_pad * size if pad is None else pad
            offset = eff_notch / 2 + eff_pad
            theta = np.deg2rad(rotation)
            sin_t, cos_t = float(abs(np.sin(theta))), float(abs(np.cos(theta)))

            can_adjust = self._canAdjustAutoLayout()
            if (can_adjust or self._replaying_setup) and labels_list:
                probe_extent = float(offset)
                needed_top = float(self.m_y)
                needed_bottom = float(self.height) - float(self.O_y)
                for y_val, lbl in labels_list:
                    w, h = self._blockSize(lbl, size)
                    box_w = w if sin_t < 1e-9 else (w * cos_t + h * sin_t)
                    box_h = h if sin_t < 1e-9 else (w * sin_t + h * cos_t)
                    probe_extent = max(probe_extent, float(offset + box_w))
                    beta = self._normYFrac(float(y_val))
                    if beta is not None and (w > 0 or h > 0):
                        if sin_t < 1e-9:
                            top_r = 0.0 if text_baseline == "hanging" else (box_h if text_baseline in ("text-top", "auto") else 0.5 * box_h)
                            bot_r = box_h if text_baseline == "hanging" else (0.0 if text_baseline in ("text-top", "auto") else 0.5 * box_h)
                        else:
                            top_r = bot_r = 0.5 * box_h
                        if self._auto_margins and 0.02 < beta <= 1.0 and top_r > 0:
                            req_my = (top_r + float(s.outer_pad) - (1.0 - beta) * float(self.O_y)) / beta
                            needed_top = max(needed_top, req_my)
                        if self._auto_origin and 0.0 <= beta < 0.98 and bot_r > 0:
                            req_bot = (bot_r + float(s.outer_pad) - beta * (float(self.height) - float(self.m_y))) / (1.0 - beta)
                            needed_bottom = max(needed_bottom, req_bot)
                extra_left = getattr(self, "_extra_margins", (0, 0, 0, 0))[0]
                ylabel_band = self._reserved_ylabel_band if self._reserved_ylabel_band is not None else float(s.label_size + s.label_pad * s.label_size)
                needed_left = float(s.outer_pad + ylabel_band + probe_extent + extra_left)
                self._requestOrExpandLayout(needed_left=needed_left, needed_top=needed_top, needed_bottom=needed_bottom)

            extent = offset
            min_bx, max_bx = float("inf"), float("-inf")
            min_by, max_by = float("inf"), float("-inf")
            for y, label in labels_list:
                self._recordTickLabel('y', y, label)
                (x_tick, y_tick) = self.mapToCanvas(self._x, y)
                w, h = self._blockSize(label, size)
                if sin_t < 1e-9:
                    tx_pos = x_tick - offset
                    t_base: TextBaseline = text_baseline
                    t_anc: TextAnchor = "end"
                    self.addText(label, y = y_tick, x = tx_pos, color = eff_color, rotation = rotation, baseline = t_base, anchor = t_anc, size = size)
                    extent = max(extent, offset + w)
                else:
                    box_w = w * cos_t + h * sin_t
                    tx_pos = x_tick - offset - box_w / 2
                    t_base = "middle"
                    t_anc = "middle"
                    self.addText(label, y = y_tick, x = tx_pos, color = eff_color, rotation = rotation, baseline = t_base, anchor = t_anc, size = size)
                    extent = max(extent, offset + box_w)
                if w > 0 or h > 0:
                    bx0, by0, bx1, by1 = self._textBounds(label, tx_pos, y_tick, size, rotation=rotation, anchor=t_anc, baseline=t_base)
                    min_bx, max_bx = min(min_bx, bx0), max(max_bx, bx1)
                    min_by, max_by = min(min_by, by0), max(max_by, by1)
                if abs(float(y) - float(self._y)) > 1e-9 * max(1.0, abs(float(self.y_) - float(self._y))):
                    self.addLine(y1 = y_tick, y2 = y_tick, x1 = x_tick - eff_notch / 2, x2 = x_tick + eff_notch / 2, color = eff_color, thickness = notch_thickness)
                    if grid:
                        self.addLine(y1 = y_tick, y2 = y_tick, x1 = self.O_x, x2 = self.width - self.m_x, color = s.grid_color, thickness = 1, dashed = True, opacity = 0.45)
            self._recordTickExtent('y', extent)
            if can_adjust:
                self._setup_calls.append(("ticks_y", (labels_list, color, notch_thickness, notch_length, rotation, text_baseline, text_size, grid), {"pad": pad, "_easy_flag": self._in_easy_ticks}))
                self._setup_content_end = len(self.contents)
            elif not self._replaying_setup and min_bx < max_bx:
                self._ensureCanvasBounds(x_min=min_bx, x_max=max_bx, y_min=min_by, y_max=max_by)
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addBar(self, x: Number, y: Number, bar_width: Number | Literal["auto"] = "auto", _y: Number = 0, bar_color: Color = "orange", opacity: Number = 1, border: Color = "none", thickness: Number = 1, corner_radius: Number = 0, *, tooltip: bool | str | tuple[str | None, str | None] | None = None) -> None:
        """Draw a vertical bar centered at data x, between data ``_y`` and ``y``.

        ``bar_width`` defaults to ``"auto"`` (or pass a fixed width in canvas units).
        """
        fx, fy, fbase = float(x), float(y), float(_y)
        is_auto_bw = self._isAutoSizeSpec(bar_width)
        xb = self._makeXBounds([fx], bar_pad=True)
        yb = self._makeYBounds([fy] if (self.yscale == "log" and fbase <= 0.0) else [fy, fbase], include_zero=(abs(fbase) <= 1e-12))
        if self._beginPlotOp(
            "addBar",
            (x, y, bar_width, _y, bar_color, opacity, border, thickness, corner_radius),
            {"tooltip": tooltip},
            x_bounds=xb,
            y_bounds=yb,
            auto_bar_xs=[fx] if is_auto_bw else None,
        ):
            return
        self._internal_depth += 1
        try:
            eff_bw = self._resolveAutoBarWidth([fx], use_grouped_pool=True) if is_auto_bw else float(bar_width)  # type: ignore[arg-type]
            eff_base = min(float(self._y), float(self.y_)) if (self.yscale == "log" and fbase <= 0.0) else _y
            (x1, y1) = self.mapToCanvas(x, eff_base)
            (_, y2) = self.mapToCanvas(x, y)
            top = min(y1, y2)
            height = abs(y1 - y2)
            self.addRectangle(height=height, width=eff_bw, x=(x1 - eff_bw / 2), y=top, color=bar_color, border=border, thickness=thickness, opacity=opacity, corner_radius=corner_radius)
            self._recordObstacleRect(x1 - eff_bw / 2, top, x1 + eff_bw / 2, top + height)
            if tooltip is False or (tooltip is None and not self.tooltips):
                return
            if tooltip is None or tooltip is True:
                x_lbl = self._formatAxisValue("x", x)
                y_lbl = self._formatAxisValue("y", y)
                base_f = float(_y)
                has_base = abs(base_f) > 1e-12 and abs(base_f - float(self._y)) > 1e-12
                body = f"x: {x_lbl}\ny: {y_lbl}\nbase: {_format_tooltip_number(base_f)}" if has_base else f"x: {x_lbl}\ny: {y_lbl}"
                self._tagLast(body, color=bar_color)
            elif isinstance(tooltip, tuple) and len(tooltip) == 2:
                self._tagLast(None if tooltip[1] is None else str(tooltip[1]), header=None if tooltip[0] is None else str(tooltip[0]), color=bar_color)
            else:
                self._tagLast(str(tooltip), color=bar_color)
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addHorizontalBar(self, y: Number, x_end: Number, bar_height: Number | Literal["auto"] = "auto", x_start: Number = 0, bar_color: Color = "orange", opacity: Number = 1, border: Color = "none", thickness: Number = 1, corner_radius: Number = 0, *, tooltip: bool | str | tuple[str | None, str | None] | None = None) -> None:
        """Draw a horizontal bar centered at data y, between data ``x_start`` and ``x_end``."""
        fy, fx0, fx1 = float(y), float(x_start), float(x_end)
        is_auto_bh = self._isAutoSizeSpec(bar_height)
        if self._beginPlotOp(
            "addHorizontalBar",
            (y, x_end, bar_height, x_start, bar_color, opacity, border, thickness, corner_radius),
            {"tooltip": tooltip},
            x_bounds=(min(fx0, fx1), max(fx0, fx1), False),
            y_bounds=(fy - 0.5, fy + 0.5, False, True),
        ):
            return
        self._internal_depth += 1
        try:
            plot_h = max(20.0, abs(float(self.O_y) - float(self.m_y)))
            eff_bh = round(min(32.0, max(8.0, 0.14 * plot_h)), 2) if is_auto_bh else float(bar_height)  # type: ignore[arg-type]
            (x1, y1) = self.mapToCanvas(x_start, y)
            (x2, _) = self.mapToCanvas(x_end, y)
            left = min(x1, x2)
            width = abs(x2 - x1)
            self.addRectangle(height=eff_bh, width=width, x=left, y=(y1 - eff_bh / 2), color=bar_color, border=border, thickness=thickness, opacity=opacity, corner_radius=corner_radius)
            self._recordObstacleRect(left, y1 - eff_bh / 2, left + width, y1 + eff_bh / 2)
            if tooltip is False or (tooltip is None and not self.tooltips):
                return
            if tooltip is None or tooltip is True:
                y_lbl = self._formatAxisValue("y", y)
                x1_lbl = self._formatAxisValue("x", x_start)
                x2_lbl = self._formatAxisValue("x", x_end)
                body = f"y: {y_lbl}\nx: {x1_lbl} \u2013 {x2_lbl}" if abs(float(x_start)) > 1e-12 else f"y: {y_lbl}\nx: {x2_lbl}"
                self._tagLast(body, color=bar_color)
            elif isinstance(tooltip, tuple) and len(tooltip) == 2:
                self._tagLast(None if tooltip[1] is None else str(tooltip[1]), header=None if tooltip[0] is None else str(tooltip[0]), color=bar_color)
            else:
                self._tagLast(str(tooltip), color=bar_color)
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addAxisLabels(self, xlabel: str | None = None, ylabel: str | None = None, xsize: Number | None = None, ysize: Number | None = None, color: Color | None = None, xpad: Number | None = None, ypad: Number | None = None, xrot: Number = 0, yrot: Number = 0, xlatex: bool = False, ylatex: bool = False) -> None:
        """Add optional x- and y-axis labels with automatic text and LaTeX margin sizing."""
        orig_args = (xlabel, ylabel, xsize, ysize, color, xpad, ypad, xrot, yrot, xlatex, ylatex)
        if self._beginPlotOp("addAxisLabels", orig_args, {}):
            return
        self._internal_depth += 1
        try:
            s = self.style
            eff_color = s.ink_color if color is None else color
            eff_xsize = float(s.label_size if xsize is None else xsize)
            eff_ysize = float(s.label_size if ysize is None else ysize)
            has_x = xlabel is not None and str(xlabel) != ""
            has_y = ylabel is not None and str(ylabel) != ""
            if not has_x and not has_y:
                return

            can_adjust = self._canAdjustAutoLayout()
            op = float(s.outer_pad)

            eff_xlabel = str(xlabel) if has_x else ""
            if has_x and not xlatex and (self._auto_origin or self._auto_margins):
                max_xw = max(120.0, float(self.width) - 2.0 * op)
                x_lines = self._textLines(eff_xlabel, eff_xsize, self.default_font, False, False, None)
                if any(_measure_text_width(ln, eff_xsize, self.default_font) > max_xw for ln in x_lines):
                    eff_xlabel = "\n".join(_wrap_text_math_aware(eff_xlabel, eff_xsize, max_xw, self.default_font))

            eff_ylabel = str(ylabel) if has_y else ""
            y_ang = math.radians(float(yrot) - 90.0)
            if has_y and not ylatex and (self._auto_origin or self._auto_margins) and abs(math.sin(y_ang)) > 0.5:
                max_yh = max(100.0, float(self.height) - 2.0 * op)
                y_lines = self._textLines(eff_ylabel, eff_ysize, self.default_font, False, False, None)
                if any(_measure_text_width(ln, eff_ysize, self.default_font) > max_yh for ln in y_lines):
                    eff_ylabel = "\n".join(_wrap_text_math_aware(eff_ylabel, eff_ysize, max_yh, self.default_font))

            req_bottom: float | None = None
            req_left: float | None = None
            if has_x:
                xw, xh = self._measureLatexBox(eff_xlabel, eff_xsize) if xlatex else self._blockSize(eff_xlabel, eff_xsize)
                xr_rad = math.radians(float(xrot))
                x_box_h = xh if abs(math.sin(xr_rad)) < 1e-9 else (xw * abs(math.sin(xr_rad)) + xh * abs(math.cos(xr_rad)))
                self._reserved_xlabel_band = float(s.label_pad * eff_xsize + x_box_h)
                eff_xpad_probe = float(self.tickExtent('x') + s.label_pad * eff_xsize) if xpad is None else float(xpad)
                extra_bottom = getattr(self, "_extra_margins", (0, 0, 0, 0))[1]
                req_bottom = float(op + eff_xpad_probe + x_box_h + extra_bottom)
            if has_y:
                yw, yh = self._measureLatexBox(eff_ylabel, eff_ysize) if ylatex else self._blockSize(eff_ylabel, eff_ysize)
                y_half_x = 0.5 * (yw * abs(math.cos(y_ang)) + yh * abs(math.sin(y_ang)))
                self._reserved_ylabel_band = float(s.label_pad * eff_ysize + 2.0 * y_half_x)
                eff_ypad_probe = float(self.tickExtent('y') + s.label_pad * eff_ysize + (0.5 * (2.0 * y_half_x))) if ypad is None else (float(ypad) + (0.0 if not ylatex else 0.0))
                extra_left = getattr(self, "_extra_margins", (0, 0, 0, 0))[0]
                if ylatex and ypad is not None:
                    req_left = float(op + float(ypad) + y_half_x + extra_left)
                else:
                    req_left = float(op + (self.tickExtent('y') + s.label_pad * eff_ysize if ypad is None else float(ypad) - y_half_x) + 2.0 * y_half_x + extra_left)

            if (can_adjust or self._replaying_setup) and (req_bottom is not None or req_left is not None):
                self._requestOrExpandLayout(needed_left=req_left, needed_bottom=req_bottom)

            min_bx, max_bx = float("inf"), float("-inf")
            min_by, max_by = float("inf"), float("-inf")

            if has_x:
                eff_xpad = (self.tickExtent('x') + s.label_pad * eff_xsize) if xpad is None else xpad
                (x_ax0, y_axis) = self.mapToCanvas(self._x, self._y)
                (x_ax1, _) = self.mapToCanvas(self.x_, self._y)
                x_mid = 0.5 * (x_ax0 + x_ax1)
                y = float(y_axis + eff_xpad)
                xw, lbl_h = self._measureLatexBox(eff_xlabel, eff_xsize) if xlatex else self._blockSize(eff_xlabel, eff_xsize)
                xr_rad = math.radians(float(xrot))
                x_half_w = 0.5 * (xw * abs(math.cos(xr_rad)) + lbl_h * abs(math.sin(xr_rad)))
                x_draw = float(x_mid)
                if self._auto_origin or self._auto_margins:
                    vis_x0 = -float(self._left_shift_x)
                    vis_x1 = float(self.width) - float(self._left_shift_x)
                    if 2.0 * x_half_w <= (vis_x1 - vis_x0) - 2.0 * op:
                        x_draw = min(max(x_draw, vis_x0 + op + x_half_w), vis_x1 - op - x_half_w)
                if xlatex:
                    self.addLaTeX(eff_xlabel, x_draw, y, baseline="hanging", anchor="middle", scale=(eff_xsize / 16), rot=xrot, color=eff_color)
                else:
                    if not self._auto_origin and y + lbl_h > self.height + 0.5:
                        warnings.warn(f"x axis label {xlabel!r} extends below the canvas; increase the bottom margin (e.g. extra_margins=(0, 30, 0, 0) with auto margins, or an explicit origin) or reduce font sizes", stacklevel=2)
                    self.addText(eff_xlabel, x_draw, y, color=eff_color, rotation=xrot, baseline="hanging", anchor="middle", size=eff_xsize)
                bx0, by0, bx1, by1 = self._textBounds(eff_xlabel, x_draw, y, eff_xsize, rotation=xrot, anchor="middle", baseline="hanging", latex=xlatex)
                min_bx, max_bx = min(min_bx, bx0), max(max_bx, bx1)
                min_by, max_by = min(min_by, by0), max(max_by, by1)
                self._bottom_ink_y = max(self._bottom_ink_y, float(y + lbl_h))

            if has_y:
                (x_axis, y_ax0) = self.mapToCanvas(self._x, self._y)
                (_, y_ax1) = self.mapToCanvas(self._x, self.y_)
                y_mid = 0.5 * (y_ax0 + y_ax1)
                edge = self.tickExtent('y') + s.label_pad * eff_ysize
                yw, yh = self._measureLatexBox(eff_ylabel, eff_ysize) if ylatex else self._blockSize(eff_ylabel, eff_ysize)
                y_half_x = 0.5 * (yw * abs(math.cos(y_ang)) + yh * abs(math.sin(y_ang)))
                y_half_y = 0.5 * (yw * abs(math.sin(y_ang)) + yh * abs(math.cos(y_ang)))
                y_draw = float(y_mid)
                if self._auto_origin or self._auto_margins:
                    vis_y0 = -float(self._top_shift_y)
                    vis_y1 = float(self.height) - float(self._top_shift_y)
                    if 2.0 * y_half_y <= (vis_y1 - vis_y0) - 2.0 * op:
                        y_draw = min(max(y_draw, vis_y0 + op + y_half_y), vis_y1 - op - y_half_y)
                if ylatex:
                    if ypad is None:
                        self.addLaTeX(eff_ylabel, x_axis - edge, y_draw, baseline="text-top", anchor="middle", scale=(eff_ysize / 16), rot=(yrot - 90), color=eff_color)
                        bx0, by0, bx1, by1 = self._textBounds(eff_ylabel, x_axis - edge - y_half_x, y_draw, eff_ysize, rotation=(yrot - 90), anchor="middle", baseline="middle", latex=True)
                    else:
                        self.addLaTeX(eff_ylabel, x_axis - ypad, y_draw, baseline="middle", anchor="middle", scale=(eff_ysize / 16), rot=(yrot - 90), color=eff_color)
                        bx0, by0, bx1, by1 = self._textBounds(eff_ylabel, x_axis - float(ypad), y_draw, eff_ysize, rotation=(yrot - 90), anchor="middle", baseline="middle", latex=True)
                else:
                    eff_ypad = (edge + y_half_x) if ypad is None else float(ypad)
                    if ypad is None and not self._auto_origin and x_axis - eff_ypad - y_half_x < -0.5:
                        warnings.warn(f"y axis label {ylabel!r} extends past the left edge of the canvas; increase the left margin (e.g. extra_margins=(30, 0, 0, 0) with auto margins, or an explicit origin) or reduce font sizes", stacklevel=2)
                    self.addText(eff_ylabel, x_axis - eff_ypad, y_draw, color=eff_color, rotation=(yrot - 90), baseline="middle", anchor="middle", size=eff_ysize)
                    bx0, by0, bx1, by1 = self._textBounds(eff_ylabel, x_axis - eff_ypad, y_draw, eff_ysize, rotation=(yrot - 90), anchor="middle", baseline="middle")
                min_bx, max_bx = min(min_bx, bx0), max(max_bx, bx1)
                min_by, max_by = min(min_by, by0), max(max_by, by1)

            if can_adjust:
                self._setup_calls.append(("axis_labels", orig_args, {"_easy_flag": self._in_easy_ticks}))
                self._setup_content_end = len(self.contents)
            elif not self._replaying_setup and min_bx < max_bx:
                self._ensureCanvasBounds(x_min=min_bx, x_max=max_bx, y_min=min_by, y_max=max_by)
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addTitle(self, title: str, size: Number | None = None, color: Color | None = None, pad: Number | None = None, latex: bool = False) -> None:
        """Add a title ``pad`` above the plot area (default: ``style.title_pad`` x size)."""
        if title is None or str(title) == "":
            return
        orig_args = (title, size, color, pad, latex)
        if self._beginPlotOp("addTitle", orig_args, {}):
            return
        self._internal_depth += 1
        try:
            s = self.style
            eff_color = s.ink_color if color is None else color
            eff_size = float(s.title_size if size is None else size)
            eff_pad = float(s.title_pad * eff_size if pad is None else pad)
            op = float(s.outer_pad)
            can_adjust = self._canAdjustAutoLayout()

            eff_title = str(title)
            if not latex and (self._auto_origin or self._auto_margins):
                max_tw = max(120.0, float(self.width) - 2.0 * op)
                t_lines = self._textLines(eff_title, eff_size, self.default_font, False, False, None)
                if any(_measure_text_width(ln, eff_size, self.default_font) > max_tw for ln in t_lines):
                    eff_title = "\n".join(_wrap_text_math_aware(eff_title, eff_size, max_tw, self.default_font))

            tw, th = self._measureLatexBox(eff_title, eff_size) if latex else self._blockSize(eff_title, eff_size)
            if can_adjust or self._replaying_setup:
                extra_top = getattr(self, "_extra_margins", (0, 0, 0, 0))[3]
                needed_top = float(op + th + eff_pad + extra_top)
                self._requestOrExpandLayout(needed_top=needed_top)

            (x_ax0, y_top) = self.mapToCanvas(self._x, self.y_)
            (x_ax1, _) = self.mapToCanvas(self.x_, self.y_)
            x_mid = 0.5 * (x_ax0 + x_ax1)
            x_draw = float(x_mid)
            if self._auto_origin or self._auto_margins:
                vis_x0 = -float(self._left_shift_x)
                vis_x1 = float(self.width) - float(self._left_shift_x)
                if tw <= (vis_x1 - vis_x0) - 2.0 * op:
                    x_draw = min(max(x_draw, vis_x0 + op + 0.5 * tw), vis_x1 - op - 0.5 * tw)

            y = float(y_top - eff_pad)
            before = len(self.contents)
            if latex:
                self.addLaTeX(eff_title, x_draw, y, scale=eff_size / 16, baseline="text-top", color=eff_color)
            else:
                self.addText(eff_title, x_draw, y, color=eff_color, size=eff_size, baseline="auto", anchor="middle")
            self._title_indices.extend(range(before, len(self.contents)))

            if can_adjust:
                self._setup_calls.append(("title", orig_args, {"_easy_flag": self._in_easy_ticks}))
                self._setup_content_end = len(self.contents)
            elif not self._replaying_setup:
                bx0, by0, bx1, by1 = self._textBounds(eff_title, x_draw, y, eff_size, anchor="middle", baseline="auto", latex=latex)
                self._ensureCanvasBounds(x_min=bx0, x_max=bx1, y_min=by0, y_max=by1)
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addPlot(self, x: Iterable[Number], y: Iterable[Number], color: Color | None = None, thickness: Number = 1, interp: bool = False, opacity: Number = 1, dashed: bool | str = False, label: str | None = None, *, step: Literal["post", "pre", "mid"] | None = None, marker: MarkerType | bool | None = None, marker_scale: Number = 0.85, tooltip: TooltipSpec = None) -> None:
        """Draw paired data with straight segments, steps or an interpolating spline."""
        if step is not None and interp:
            raise ValueError("step cannot be combined with interp=True")
        if step not in (None, "post", "pre", "mid"):
            raise ValueError(f"invalid step mode {step!r}: supported modes are 'post', 'pre', 'mid'")
        m_type: MarkerType | None = "circle" if marker is True else (None if not marker else marker)
        if m_type is not None and m_type not in ("circle", "cross", "square"):
            raise ValueError(f"invalid marker type {m_type!r}: supported markers are: circle, cross, square")
        tip_spec = self._materializeTooltipSeq(tooltip)
        orig_pairs = list(zip(x, y))
        xs_in = [p[0] for p in orig_pairs]
        ys_in = [p[1] for p in orig_pairs]
        xb = self._makeXBounds(xs_in)
        yb = self._makeYBounds(ys_in)
        if self._beginPlotOp(
            "addPlot",
            (xs_in, ys_in, color, thickness, interp, opacity, dashed, label),
            {"step": step, "marker": marker, "marker_scale": marker_scale, "tooltip": tip_spec},
            x_bounds=xb,
            y_bounds=yb,
        ):
            return
        self._internal_depth += 1
        try:
            color = self.nextColor() if color is None else color
            valid_orig: list[tuple[int, tuple[Number, Number], tuple[float, float]]] = []
            for idx_p, (oa, ob) in enumerate(orig_pairs):
                fa, fb = float(oa), float(ob)
                if not (np.isfinite(fa) and np.isfinite(fb)):
                    continue
                if (self.xscale == "log" and fa <= 0.0) or (self.yscale == "log" and fb <= 0.0):
                    continue
                valid_orig.append((idx_p, (oa, ob), (fa, fb)))
            if not valid_orig:
                return
            raw_pairs = [t[2] for t in valid_orig]
            pairs = raw_pairs
            if step is not None and len(raw_pairs) >= 2:
                expanded: list[tuple[float, float]] = []
                if step == "post":
                    for (x0, y0), (x1, _) in zip(raw_pairs[:-1], raw_pairs[1:]):
                        expanded.append((x0, y0))
                        expanded.append((x1, y0))
                    expanded.append(raw_pairs[-1])
                elif step == "pre":
                    expanded.append(raw_pairs[0])
                    for (x0, _), (x1, y1) in zip(raw_pairs[:-1], raw_pairs[1:]):
                        expanded.append((x0, y1))
                        expanded.append((x1, y1))
                elif step == "mid":
                    expanded.append(raw_pairs[0])
                    for (x0, y0), (x1, y1) in zip(raw_pairs[:-1], raw_pairs[1:]):
                        xm = 0.5 * (x0 + x1)
                        expanded.append((xm, y0))
                        expanded.append((xm, y1))
                    expanded.append(raw_pairs[-1])
                pairs = expanded

            arr = [self.mapToCanvas(a, b) for (a, b) in pairs]
            sid = self._nextSeriesId()
            before_stroke = len(self.contents)
            if interp:
                self.addCurve(arr, color, thickness, opacity=opacity, dashed=dashed)
                if len(arr) >= 2:
                    ctrl_a, ctrl_b = self._fitBezierCurve(arr, closed=False)
                    hw = float(thickness) / 2.0
                    for seg_i in range(len(arr) - 1):
                        p0, p3 = np.asarray(arr[seg_i], dtype=float), np.asarray(arr[seg_i + 1], dtype=float)
                        c1, c2 = np.asarray(ctrl_a[seg_i], dtype=float), np.asarray(ctrl_b[seg_i], dtype=float)
                        prev_pt = p0
                        for step_k in range(1, 5):
                            t = step_k / 4.0
                            mt = 1.0 - t
                            cur_pt = (mt ** 3) * p0 + 3 * (mt ** 2) * t * c1 + 3 * mt * (t ** 2) * c2 + (t ** 3) * p3
                            self._recordObstacleSeg(prev_pt[0], prev_pt[1], cur_pt[0], cur_pt[1], hw)
                            prev_pt = cur_pt
            else:
                self.addLinePath(arr, color, thickness, opacity=opacity, dashed=dashed)
                hw = float(thickness) / 2.0
                for (px0, py0), (px1, py1) in zip(arr[:-1], arr[1:]):
                    self._recordObstacleSeg(px0, py0, px1, py1, hw)
            self._tagAttrLast(f' data-sf-s="{sid}"', count=len(self.contents) - before_stroke)

            if m_type is not None:
                prev_sid = self._active_series_id
                prev_lm = self._line_markers
                self._active_series_id = sid
                self._line_markers = True
                try:
                    for idx_p, (ox, oy), (xi, yi) in valid_orig:
                        hdr, body = self._resolvePointTooltip(tip_spec, idx_p, ox, oy, label=label)
                        before_m = len(self.contents)
                        self.putMarker(xi, yi, m_type, marker_scale, color, tooltip=(hdr, body) if body else False)
                        if not body:
                            self._tagAttrLast(f' data-sf-s="{sid}"', count=len(self.contents) - before_m)
                finally:
                    self._active_series_id = prev_sid
                    self._line_markers = prev_lm
            elif tip_spec is not False and (tip_spec is not None or self.tooltips):
                hit_r = max(4.5, min(7.0, float(thickness) * 1.2 + 2.5))
                hit_fill = self.style.ink_color if color == "none" else color
                for idx_p, (ox, oy), (xi, yi) in valid_orig:
                    hdr, body = self._resolvePointTooltip(tip_spec, idx_p, ox, oy, label=label)
                    if body:
                        (cx, cy) = self.mapToCanvas(xi, yi)
                        attrs = _tooltip_attrs(body, header=hdr, color=color, cls="sf-hit", series_id=sid, xy=(float(cx), float(cy)))
                        self.contents.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{hit_r:.2f}" fill="{hit_fill}" fill-opacity="0" stroke="none"{attrs}/>')

            if label is not None:
                leg_entry: dict[str, Any] = {'type': 'plot', 'color': color, 'thickness': thickness, 'opacity': opacity, 'dashed': dashed, 'sid': sid}
                if m_type is not None:
                    leg_entry['marker_type'] = m_type
                    leg_entry['marker_scale'] = float(marker_scale)
                self.legend_items.append((label, leg_entry))
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addScatterPlot(self, x: Iterable[Number], y: Iterable[Number], color: Color | None = None, marker_type: MarkerType = "circle", marker_scale: Number = 1, label: str | None = None, *, tooltip: TooltipSpec = None) -> None:
        """Draw circle/cross/square markers at paired data coordinates."""
        tip_spec = self._materializeTooltipSeq(tooltip)
        orig_pairs = list(zip(x, y))
        xs_in = [p[0] for p in orig_pairs]
        ys_in = [p[1] for p in orig_pairs]
        xb = self._makeXBounds(xs_in)
        yb = self._makeYBounds(ys_in)
        if self._beginPlotOp(
            "addScatterPlot",
            (xs_in, ys_in, color, marker_type, marker_scale, label),
            {"tooltip": tip_spec},
            x_bounds=xb,
            y_bounds=yb,
        ):
            return
        self._internal_depth += 1
        try:
            color = self.nextColor() if color is None else color
            prev_sid = self._active_series_id
            sid = prev_sid if prev_sid is not None else self._nextSeriesId()
            self._active_series_id = sid
            try:
                for i, (a, b) in enumerate(orig_pairs):
                    fa, fb = float(a), float(b)
                    if (self.xscale == "log" and fa <= 0.0) or (self.yscale == "log" and fb <= 0.0):
                        continue
                    hdr, body = self._resolvePointTooltip(tip_spec, i, a, b, label=label)
                    before_m = len(self.contents)
                    self.putMarker(fa, fb, marker_type, marker_scale, color, tooltip=(hdr, body) if body else False)
                    if not body:
                        self._tagAttrLast(f' data-sf-s="{sid}"', count=len(self.contents) - before_m)
            finally:
                self._active_series_id = prev_sid

            if label is not None:
                self.legend_items.append((label, {'type': 'scatter', 'color': color, 'marker_type': marker_type, 'marker_scale': marker_scale, 'sid': sid}))
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addBarPlot(self, x: Iterable[Number], y: Iterable[Number], _y: Iterable[Number] | Number | None = None, color: Color | None = None, bar_width: Number | Literal["auto"] = "auto", label: str | None = None, *, opacity: Number = 1, border: Color = "none", thickness: Number = 1, corner_radius: Number = 0, tooltip: TooltipSpec = None) -> None:
        """Draw data-space bars with automatic (or fixed canvas-unit) ``bar_width``."""
        tip_spec = self._materializeTooltipSeq(tooltip)
        xs_list = list(x)
        ys_list = list(y)
        is_auto_bw = self._isAutoSizeSpec(bar_width)
        if _y is None or isinstance(_y, (int, float, np.number)):
            n_b = min(len(xs_list), len(ys_list))
            xs_list, ys_list = xs_list[:n_b], ys_list[:n_b]
            base_arg: Any = _y
            y_vals_all = [float(v) for v in ys_list if np.isfinite(float(v))]
            if isinstance(_y, (int, float, np.number)) and np.isfinite(float(_y)):
                y_vals_all.append(float(_y))
            inc_zero = (_y is None) or (isinstance(_y, (int, float, np.number)) and abs(float(_y)) <= 1e-12)
        else:
            bases_list = list(_y)
            n_b = min(len(xs_list), len(ys_list), len(bases_list))
            xs_list, ys_list, bases_list = xs_list[:n_b], ys_list[:n_b], bases_list[:n_b]
            base_arg = bases_list
            y_vals_all = [float(v) for v in ys_list if np.isfinite(float(v))] + [
                float(v) for v in bases_list if np.isfinite(float(v))
            ]
            inc_zero = any(abs(float(v)) <= 1e-12 for v in bases_list if np.isfinite(float(v)))

        xb = self._makeXBounds(xs_list, bar_pad=True)
        yb = self._makeYBounds(y_vals_all, include_zero=inc_zero)

        if self._beginPlotOp(
            "addBarPlot",
            (xs_list, ys_list, base_arg, color, bar_width, label),
            {"opacity": opacity, "border": border, "thickness": thickness, "corner_radius": corner_radius, "tooltip": tip_spec},
            x_bounds=xb,
            y_bounds=yb,
            auto_bar_xs=[float(v) for v in xs_list if np.isfinite(float(v))] if is_auto_bw else None,
        ):
            return
        self._internal_depth += 1
        try:
            eff_bw = self._resolveAutoBarWidth(xs_list, use_grouped_pool=True) if is_auto_bw else float(bar_width)  # type: ignore[arg-type]
            color = self.nextColor() if color is None else color
            sid = self._nextSeriesId()
            if base_arg is None:
                default_b = 0.0 if (min(float(self._y), float(self.y_)) <= 0.0 <= max(float(self._y), float(self.y_))) else self._y
                triples = [(a, b, default_b) for (a, b) in zip(xs_list, ys_list)]
            elif isinstance(base_arg, (int, float, np.number)):
                triples = [(a, b, base_arg) for (a, b) in zip(xs_list, ys_list)]
            else:
                triples = list(zip(xs_list, ys_list, base_arg))

            for i, (oa, ob, obase) in enumerate(triples):
                fa, fb, base = float(oa), float(ob), float(obase)
                x_lbl = self._formatAxisValue("x", fa)
                y_lbl = self._formatAxisValue("y", fb)
                has_base = abs(base) > 1e-12 and abs(base - float(self._y)) > 1e-12
                default_body = f"x: {x_lbl}\ny: {y_lbl}\nbase: {_format_tooltip_number(base)}" if has_base else f"x: {x_lbl}\ny: {y_lbl}"
                hdr, body = self._resolvePointTooltip(
                    tip_spec,
                    i,
                    oa,
                    ob,
                    label=label,
                    default_body=default_body,
                    extra={"base": self._unwrapNum(obase), "height": self._unwrapNum(ob) - self._unwrapNum(obase)},
                )
                before_b = len(self.contents)
                self.addBar(fa, fb, eff_bw, bar_color=color, _y=base, opacity=opacity, border=border, thickness=thickness, corner_radius=corner_radius, tooltip=(hdr, body) if body else False)
                self._tagAttrLast(f' data-sf-s="{sid}"', count=len(self.contents) - before_b)

            if label is not None:
                self.legend_items.append((label, {'type': 'bar', 'marker_type': 'square', 'marker_scale': 1, 'color': color, 'sid': sid}))
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addFillBetween(self, x: Iterable[Number], y1: Iterable[Number], y2: Iterable[Number] | Number = 0, color: Color | None = None, opacity: Number = 0.2, border: Color = "none", thickness: Number = 1, label: str | None = None, *, tooltip: bool | str | None = None) -> None:
        """Shade the data-space region between ``(x, y1)`` and ``(x, y2)``."""
        xs = [float(v) for v in x]
        y1s = [float(v) for v in y1]
        if isinstance(y2, (int, float, np.number)):
            n = min(len(xs), len(y1s))
            y2s = [float(y2)] * n
            y2_arg: Any = float(y2)
        else:
            y2s = [float(v) for v in y2]
            n = min(len(xs), len(y1s), len(y2s))
            y2_arg = y2s[:n]
        if n < 2:
            raise ValueError("addFillBetween requires at least 2 points")
        xs, y1s, y2s = xs[:n], y1s[:n], y2s[:n]
        xb = self._makeXBounds(xs)
        yb = self._makeYBounds(y1s + y2s)
        if self._beginPlotOp(
            "addFillBetween",
            (xs, y1s, y2_arg, color, opacity, border, thickness, label),
            {"tooltip": tooltip},
            x_bounds=xb,
            y_bounds=yb,
        ):
            return
        self._internal_depth += 1
        try:
            color = self.nextColor() if color is None else color
            sid = self._nextSeriesId()
            x_floor = min(float(self._x), float(self.x_))
            y_floor = min(float(self._y), float(self.y_))
            eff_xs = [max(v, x_floor) if self.xscale == "log" else v for v in xs]
            eff_y1s = [max(v, y_floor) if self.yscale == "log" else v for v in y1s]
            eff_y2s = [max(v, y_floor) if self.yscale == "log" else v for v in y2s]
            upper = [self.mapToCanvas(eff_xs[i], eff_y1s[i]) for i in range(n)]
            lower_fwd = [self.mapToCanvas(eff_xs[i], eff_y2s[i]) for i in range(n)]
            lower = list(reversed(lower_fwd))
            self.addPolygon(upper + lower, color=color, border=border, thickness=thickness, opacity=opacity)
            for i in range(n - 1):
                (ux0, uy0), (ux1, uy1) = upper[i], upper[i + 1]
                (lx0, ly0), (lx1, ly1) = lower_fwd[i], lower_fwd[i + 1]
                self._recordObstacleSeg(ux0, uy0, ux1, uy1, 1.0)
                self._recordObstacleSeg(lx0, ly0, lx1, ly1, 1.0)
                sub_n = max(1, min(16, int(abs(ux1 - ux0) / 24.0) + 1))
                for k in range(sub_n):
                    f0, f1 = k / sub_n, (k + 1) / sub_n
                    sx0 = ux0 + (ux1 - ux0) * f0
                    sx1 = ux0 + (ux1 - ux0) * f1
                    sy_u0, sy_u1 = uy0 + (uy1 - uy0) * f0, uy0 + (uy1 - uy0) * f1
                    sy_l0, sy_l1 = ly0 + (ly1 - ly0) * f0, ly0 + (ly1 - ly0) * f1
                    self._recordObstacleRect(sx0, min(sy_u0, sy_u1, sy_l0, sy_l1), sx1, max(sy_u0, sy_u1, sy_l0, sy_l1))
            if not (tooltip is False or (tooltip is None and not self.tooltips)):
                if isinstance(tooltip, str):
                    self._tagLast(tooltip, color=color, cls="sf-mark sf-band", series_id=sid)
                elif tooltip is True or label is not None:
                    lo_v = min(min(y1s[:n]), min(y2s[:n]))
                    hi_v = max(max(y1s[:n]), max(y2s[:n]))
                    self._tagLast(f"y: {_format_tooltip_number(lo_v)} \u2013 {_format_tooltip_number(hi_v)}", header=label, color=color, cls="sf-mark sf-band", series_id=sid)
                else:
                    self._tagAttrLast(f' data-sf-s="{sid}"')
            else:
                self._tagAttrLast(f' data-sf-s="{sid}"')
            if label is not None:
                self.legend_items.append((label, {'type': 'bar', 'marker_type': 'square', 'marker_scale': 1, 'color': color, 'sid': sid}))
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addHLine(self, y: Number, x_min: Number | None = None, x_max: Number | None = None, color: Color | None = None, thickness: Number = 1.5, dashed: bool = True, opacity: Number = 1, label: str | None = None, *, tooltip: bool | str | None = None) -> None:
        """Draw a horizontal data-space reference line at ``y``."""
        fy = float(y)
        xb_vals = [float(v) for v in (x_min, x_max) if v is not None and np.isfinite(float(v))]
        xb = (min(xb_vals), max(xb_vals), False) if xb_vals else None
        if self._beginPlotOp(
            "addHLine",
            (y, x_min, x_max, color, thickness, dashed, opacity, label),
            {"tooltip": tooltip},
            x_bounds=xb,
            y_bounds=(fy, fy, False, False),
        ):
            return
        self._internal_depth += 1
        try:
            color = self.style.ink_color if color is None else color
            sid = self._nextSeriesId()
            x0 = self._x if x_min is None else x_min
            x1 = self.x_ if x_max is None else x_max
            (cx0, cy) = self.mapToCanvas(x0, y)
            (cx1, _) = self.mapToCanvas(x1, y)
            self.addLine(cx0, cy, cx1, cy, color=color, thickness=thickness, dashed=dashed, opacity=opacity)
            self._recordObstacleSeg(cx0, cy, cx1, cy, float(thickness) / 2.0)
            if not (tooltip is False or (tooltip is None and not self.tooltips)):
                y_lbl = self._formatAxisValue("y", y)
                if tooltip is None or tooltip is True:
                    self._tagLast(f"y: {y_lbl}", header=label, color=color, series_id=sid)
                else:
                    self._tagLast(tooltip.format(y=self._unwrapNum(y), y_label=y_lbl, label=label or ""), color=color, series_id=sid)
            else:
                self._tagAttrLast(f' data-sf-s="{sid}"')
            if label is not None:
                self.legend_items.append((label, {'type': 'plot', 'color': color, 'thickness': thickness, 'opacity': opacity, 'dashed': dashed, 'sid': sid}))
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addVLine(self, x: Number, y_min: Number | None = None, y_max: Number | None = None, color: Color | None = None, thickness: Number = 1.5, dashed: bool = True, opacity: Number = 1, label: str | None = None, *, tooltip: bool | str | None = None) -> None:
        """Draw a vertical data-space reference line at ``x``."""
        fx = float(x)
        yb_vals = [float(v) for v in (y_min, y_max) if v is not None and np.isfinite(float(v))]
        yb = (min(yb_vals), max(yb_vals), False, False) if yb_vals else None
        if self._beginPlotOp(
            "addVLine",
            (x, y_min, y_max, color, thickness, dashed, opacity, label),
            {"tooltip": tooltip},
            x_bounds=(fx, fx, False),
            y_bounds=yb,
        ):
            return
        self._internal_depth += 1
        try:
            color = self.style.ink_color if color is None else color
            sid = self._nextSeriesId()
            y0 = self._y if y_min is None else y_min
            y1 = self.y_ if y_max is None else y_max
            (cx, cy0) = self.mapToCanvas(x, y0)
            (_, cy1) = self.mapToCanvas(x, y1)
            self.addLine(cx, cy0, cx, cy1, color=color, thickness=thickness, dashed=dashed, opacity=opacity)
            self._recordObstacleSeg(cx, cy0, cx, cy1, float(thickness) / 2.0)
            if not (tooltip is False or (tooltip is None and not self.tooltips)):
                x_lbl = self._formatAxisValue("x", x)
                if tooltip is None or tooltip is True:
                    self._tagLast(f"x: {x_lbl}", header=label, color=color, series_id=sid)
                else:
                    self._tagLast(tooltip.format(x=self._unwrapNum(x), x_label=x_lbl, label=label or ""), color=color, series_id=sid)
            else:
                self._tagAttrLast(f' data-sf-s="{sid}"')
            if label is not None:
                self.legend_items.append((label, {'type': 'plot', 'color': color, 'thickness': thickness, 'opacity': opacity, 'dashed': dashed, 'sid': sid}))
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addAbLine(self, slope: Number = 1.0, intercept: Number = 0.0, *, color: Color | None = None, thickness: Number = 1.5, dashed: bool | str = True, opacity: Number = 0.75, label: str | None = None, tooltip: bool | str | None = None) -> None:
        """Draw a data-space line ``y = slope * x + intercept`` clipped to ``x_range`` and ``y_range``."""
        if self._beginPlotOp(
            "addAbLine",
            (slope, intercept),
            {"color": color, "thickness": thickness, "dashed": dashed, "opacity": opacity, "label": label, "tooltip": tooltip},
        ):
            return
        self._internal_depth += 1
        try:
            color = self.style.ink_color if color is None else color
            m = float(slope)
            b = float(intercept)
            x_lo, x_hi = min(float(self._x), float(self.x_)), max(float(self._x), float(self.x_))
            y_lo, y_hi = min(float(self._y), float(self.y_)), max(float(self._y), float(self.y_))
            pts: tuple[tuple[float, float], tuple[float, float]] | None = None
            if abs(m) < 1e-12:
                if y_lo - 1e-12 <= b <= y_hi + 1e-12:
                    pts = ((float(self._x), b), (float(self.x_), b))
            else:
                xa = (y_lo - b) / m
                xb = (y_hi - b) / m
                c0 = max(x_lo, min(xa, xb))
                c1 = min(x_hi, max(xa, xb))
                if c0 <= c1 + 1e-12 * max(1.0, x_hi - x_lo):
                    if float(self._x) > float(self.x_):
                        c0, c1 = c1, c0
                    pts = ((c0, m * c0 + b), (c1, m * c1 + b))

            sid = self._nextSeriesId()
            if pts is not None:
                (cx0, cy0) = self.mapToCanvas(*pts[0])
                (cx1, cy1) = self.mapToCanvas(*pts[1])
                self.addLine(cx0, cy0, cx1, cy1, color=color, thickness=thickness, dashed=dashed, opacity=opacity)
                self._recordObstacleSeg(cx0, cy0, cx1, cy1, float(thickness) / 2.0)
                if not (tooltip is False or (tooltip is None and not self.tooltips)):
                    if tooltip is None or tooltip is True:
                        if abs(m - 1.0) <= 1e-12 and abs(b) <= 1e-12:
                            eq_txt = "y = x"
                        elif abs(b) <= 1e-12:
                            eq_txt = f"y = {_format_tooltip_number(m)}x"
                        else:
                            sgn = "+" if b >= 0 else "-"
                            eq_txt = f"y = {_format_tooltip_number(m)}x {sgn} {_format_tooltip_number(abs(b))}"
                        self._tagLast(eq_txt, header=label, color=color, series_id=sid)
                    else:
                        self._tagLast(str(tooltip).format(slope=m, intercept=b, label=label or ""), header=label, color=color, series_id=sid)
                else:
                    self._tagAttrLast(f' data-sf-s="{sid}"')
            if label is not None:
                self.legend_items.append((label, {'type': 'plot', 'color': color, 'thickness': thickness, 'opacity': opacity, 'dashed': dashed, 'sid': sid}))
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    @staticmethod
    def _normalizeErrors(err: Any, count: int) -> tuple[list[float], list[float]] | None:
        """Normalize a scalar, 1D sequence or (low, high) pair into lower/upper error lists."""
        if err is None:
            return None
        if isinstance(err, (int, float, np.number)):
            v = abs(float(err))
            return [v] * count, [v] * count
        err_list = list(err)
        if len(err_list) == 2 and isinstance(err_list[0], Iterable) and not isinstance(err_list[0], (str, bytes)):
            lo = [abs(float(v)) for v in err_list[0]][:count]
            hi = [abs(float(v)) for v in err_list[1]][:count]
            return lo, hi
        vals = [abs(float(v)) for v in err_list][:count]
        return vals, vals

    def addErrorBars(self, x: Iterable[Number], y: Iterable[Number], yerr: Iterable[Number] | Sequence[Iterable[Number]] | Number | None = None, xerr: Iterable[Number] | Sequence[Iterable[Number]] | Number | None = None, color: Color | None = None, thickness: Number = 1.5, cap_size: Number = 6, opacity: Number = 1, *, tooltip: TooltipSpec = None) -> None:
        """Draw vertical and/or horizontal error bars at paired data points ``(x, y)``."""
        tip_spec = self._materializeTooltipSeq(tooltip)
        orig_pts = list(zip(x, y))
        xs_in = [p[0] for p in orig_pts]
        ys_in = [p[1] for p in orig_pts]
        pts = [(float(a), float(b)) for (a, b) in orig_pts]
        n = len(pts)
        y_bounds = self._normalizeErrors(yerr, n)
        x_bounds = self._normalizeErrors(xerr, n)

        ex_xs: list[float] = []
        ex_ys: list[float] = []
        for i, (xi, yi) in enumerate(pts):
            if np.isfinite(xi):
                if x_bounds is not None and i < len(x_bounds[0]) and i < len(x_bounds[1]):
                    ex_xs.extend((xi - x_bounds[0][i], xi + x_bounds[1][i]))
                else:
                    ex_xs.append(xi)
            if np.isfinite(yi):
                if y_bounds is not None and i < len(y_bounds[0]) and i < len(y_bounds[1]):
                    ex_ys.extend((yi - y_bounds[0][i], yi + y_bounds[1][i]))
                else:
                    ex_ys.append(yi)
        if self._beginPlotOp(
            "addErrorBars",
            (xs_in, ys_in, y_bounds, x_bounds, color, thickness, cap_size, opacity),
            {"tooltip": tip_spec},
            x_bounds=self._makeXBounds(ex_xs),
            y_bounds=self._makeYBounds(ex_ys),
        ):
            return
        self._internal_depth += 1
        try:
            color = self.style.ink_color if color is None else color
            half_cap = cap_size / 2
            x_floor = min(float(self._x), float(self.x_))
            y_floor = min(float(self._y), float(self.y_))

            resolved_tips: list[tuple[str | None, str | None]] = []
            for i, ((ox, oy), (xi, yi)) in enumerate(zip(orig_pts, pts)):
                x_lbl = self._formatAxisValue("x", xi)
                y_lbl = self._formatAxisValue("y", yi)
                x_line = f"x: {x_lbl}"
                y_line = f"y: {y_lbl}"
                extra: dict[str, Any] = {}
                if x_bounds is not None and i < len(x_bounds[0]) and i < len(x_bounds[1]):
                    dx_lo, dx_hi = x_bounds[0][i], x_bounds[1][i]
                    extra["xerr_low"], extra["xerr_high"] = dx_lo, dx_hi
                    if abs(dx_lo - dx_hi) <= 1e-12:
                        x_line += f" \u00b1 {_format_tooltip_number(dx_lo)}"
                    else:
                        x_line += f" (-{_format_tooltip_number(dx_lo)}, +{_format_tooltip_number(dx_hi)})"
                if y_bounds is not None and i < len(y_bounds[0]) and i < len(y_bounds[1]):
                    dy_lo, dy_hi = y_bounds[0][i], y_bounds[1][i]
                    extra["yerr_low"], extra["yerr_high"] = dy_lo, dy_hi
                    if abs(dy_lo - dy_hi) <= 1e-12:
                        y_line += f" \u00b1 {_format_tooltip_number(dy_lo)}"
                    else:
                        y_line += f" (-{_format_tooltip_number(dy_lo)}, +{_format_tooltip_number(dy_hi)})"
                resolved_tips.append(self._resolvePointTooltip(tip_spec, i, ox, oy, default_body=f"{x_line}\n{y_line}", extra=extra))

            if y_bounds is not None:
                y_lo, y_hi = y_bounds
                for i, ((xi, yi), dlo, dhi) in enumerate(zip(pts, y_lo, y_hi)):
                    if (self.xscale == "log" and xi <= 0.0) or (self.yscale == "log" and yi + dhi <= 0.0):
                        continue
                    before = len(self.contents)
                    ylo_pt = max(yi - dlo, y_floor) if self.yscale == "log" else (yi - dlo)
                    (cx, cy_lo) = self.mapToCanvas(xi, ylo_pt)
                    (_, cy_hi) = self.mapToCanvas(xi, yi + dhi)
                    self.addLine(cx, cy_lo, cx, cy_hi, color=color, thickness=thickness, opacity=opacity)
                    self._recordObstacleSeg(cx, cy_lo, cx, cy_hi, float(thickness) / 2.0)
                    if cap_size > 0:
                        if not (self.yscale == "log" and yi - dlo <= 0.0):
                            self.addLine(cx - half_cap, cy_lo, cx + half_cap, cy_lo, color=color, thickness=thickness, opacity=opacity)
                        self.addLine(cx - half_cap, cy_hi, cx + half_cap, cy_hi, color=color, thickness=thickness, opacity=opacity)
                    hdr, body = resolved_tips[i]
                    self._tagLast(body, header=hdr, color=color, count=len(self.contents) - before)

            if x_bounds is not None:
                x_lo, x_hi = x_bounds
                for i, ((xi, yi), dlo, dhi) in enumerate(zip(pts, x_lo, x_hi)):
                    if (self.yscale == "log" and yi <= 0.0) or (self.xscale == "log" and xi + dhi <= 0.0):
                        continue
                    before = len(self.contents)
                    xlo_pt = max(xi - dlo, x_floor) if self.xscale == "log" else (xi - dlo)
                    (cx_lo, cy) = self.mapToCanvas(xlo_pt, yi)
                    (cx_hi, _) = self.mapToCanvas(xi + dhi, yi)
                    self.addLine(cx_lo, cy, cx_hi, cy, color=color, thickness=thickness, opacity=opacity)
                    self._recordObstacleSeg(cx_lo, cy, cx_hi, cy, float(thickness) / 2.0)
                    if cap_size > 0:
                        if not (self.xscale == "log" and xi - dlo <= 0.0):
                            self.addLine(cx_lo, cy - half_cap, cx_lo, cy + half_cap, color=color, thickness=thickness, opacity=opacity)
                        self.addLine(cx_hi, cy - half_cap, cx_hi, cy + half_cap, color=color, thickness=thickness, opacity=opacity)
                    hdr, body = resolved_tips[i]
                    self._tagLast(body, header=hdr, color=color, count=len(self.contents) - before)
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addBoxPlot(self, data: Sequence[Sequence[Number] | dict[str, Any]], positions: Sequence[Number] | None = None, *, box_width: Number | Literal["auto"] = "auto", color: Color | Sequence[Color] | None = None, border: Color = "#1e293b", thickness: Number = 1.5, opacity: Number = 0.78, median_color: Color | None = None, whisker_scale: Number = 1.5, cap_width: Number | None = None, show_outliers: bool = True, show_means: bool = False, labels: Sequence[str] | None = None, x_rotation: Number | Literal["auto"] = "auto", grid: bool = False, label: str | None = None, tooltip: TooltipSpec = None) -> None:
        """Draw box-and-whisker distributions at ``positions`` along the x axis (``box_width='auto'`` by default)."""
        data_list = [dict(d) if isinstance(d, dict) else list(d) for d in data]
        n = len(data_list)
        if n == 0:
            return
        tip_spec = self._materializeTooltipSeq(tooltip)
        if positions is None:
            if self._auto_x:
                pos_list = [float(i + 1) for i in range(n)]
            elif self._x <= 0 and abs(self.x_ - n) < 1e-9:
                pos_list = [i + 0.5 for i in range(n)]
            elif self._x > 0:
                pos_list = [float(i + 1) for i in range(n)]
            else:
                pos_list = [float(i) for i in range(n)]
        else:
            pos_list = [float(p) for p in positions]

        # Precompute box stats so auto y_range accounts for whiskers, means, and outliers.
        stats_list: list[tuple[float, float, float, float, float, list[float], float | None]] = []
        y_ext: list[float] = []
        for item in data_list:
            if isinstance(item, dict):
                q1 = float(item['q1'])
                med = float(item['median'])
                q3 = float(item['q3'])
                wlo = float(item.get('whislo', item.get('whisker_low', q1)))
                whi = float(item.get('whishi', item.get('whisker_high', q3)))
                fliers = [float(v) for v in item.get('fliers', item.get('outliers', ()))]
                mean_val = float(item['mean']) if 'mean' in item and item['mean'] is not None else None
            else:
                arr = np.asarray(list(item), dtype=float)
                if arr.size == 0:
                    raise ValueError("each sample in addBoxPlot must contain at least one value")
                q1, med, q3 = (float(v) for v in np.percentile(arr, [25, 50, 75]))
                iqr = q3 - q1
                lo_fence = q1 - whisker_scale * iqr
                hi_fence = q3 + whisker_scale * iqr
                inside = arr[(arr >= lo_fence) & (arr <= hi_fence)]
                wlo = float(np.min(inside)) if inside.size else q1
                whi = float(np.max(inside)) if inside.size else q3
                fliers = [float(v) for v in arr[(arr < lo_fence) | (arr > hi_fence)]]
                mean_val = float(np.mean(arr))
            stats_list.append((q1, med, q3, wlo, whi, fliers, mean_val))
            y_ext.extend((q1, med, q3, wlo, whi))
            if show_means and mean_val is not None:
                y_ext.append(mean_val)
            if show_outliers and fliers:
                y_ext.extend(fliers)

        ux = sorted({round(p, 9) for p in pos_list if np.isfinite(p)})
        if len(ux) >= 2:
            step_x = min((b - a for a, b in zip(ux[:-1], ux[1:]) if b - a > 1e-8), default=1.0)
            xb: tuple[float, float, bool] | None = (ux[0] - 0.6 * step_x, ux[-1] + 0.6 * step_x, True)
        elif len(ux) == 1:
            xb = (ux[0] - 0.6, ux[0] + 0.6, True)
        else:
            xb = None
        fin_y = [v for v in y_ext if np.isfinite(v)]
        yb = (min(fin_y), max(fin_y), False, False) if fin_y else None
        labels_arg = list(labels) if labels is not None else None

        if self._beginPlotOp(
            "addBoxPlot",
            (data_list, pos_list),
            {
                "box_width": box_width,
                "color": color,
                "border": border,
                "thickness": thickness,
                "opacity": opacity,
                "median_color": median_color,
                "whisker_scale": whisker_scale,
                "cap_width": cap_width,
                "show_outliers": show_outliers,
                "show_means": show_means,
                "labels": labels_arg,
                "x_rotation": x_rotation,
                "grid": grid,
                "label": label,
                "tooltip": tip_spec,
            },
            x_bounds=xb,
            y_bounds=yb,
        ):
            return
        self._internal_depth += 1
        try:
            is_auto_bw = self._isAutoSizeSpec(box_width)
            eff_bw = self._resolveAutoBarWidth(pos_list, frac=0.52, max_px=54.0, min_px=5.0) if is_auto_bw else float(box_width)  # type: ignore[arg-type]

            if color is None:
                base_color = self.nextColor()
                box_colors = [base_color] * n
            elif isinstance(color, str):
                if color == "cycle":
                    box_colors = [self.nextColor() for _ in range(n)]
                else:
                    box_colors = [color] * n
            else:
                palette_seq = list(color)
                if not palette_seq:
                    raise ValueError("color sequence for addBoxPlot must not be empty")
                box_colors = [palette_seq[i % len(palette_seq)] for i in range(n)]

            ticks_drawn = False
            if labels_arg is not None and self._canAdjustAutoLayout():
                self.addTicksX(list(zip(pos_list, labels_arg)), rotation=x_rotation, grid=grid)
                ticks_drawn = True

            cap_w = eff_bw * 0.5 if cap_width is None else float(cap_width)
            med_col = border if median_color is None else median_color
            tips_active = tip_spec is not False and (tip_spec is not None or self.tooltips)
            sid = self._nextSeriesId()
            before_all_boxes = len(self.contents)

            for i, ((q1, med, q3, wlo, whi, fliers, mean_val), x_pos) in enumerate(zip(stats_list, pos_list)):
                b_color = box_colors[i]
                has_lbl = labels_arg is not None and i < len(labels_arg)
                box_name = str(labels_arg[i]) if has_lbl else self._formatAxisValue("x", x_pos)
                default_hdr = f"{label} \u00b7 {box_name}" if (label and has_lbl) else (box_name if has_lbl else (label or f"x = {box_name}"))
                summary_lines = [
                    f"median: {_format_tooltip_number(med)}",
                    f"Q1 \u2013 Q3: {_format_tooltip_number(q1)} \u2013 {_format_tooltip_number(q3)}",
                    f"whiskers: {_format_tooltip_number(wlo)} \u2013 {_format_tooltip_number(whi)}",
                ]
                if mean_val is not None and show_means:
                    summary_lines.append(f"mean: {_format_tooltip_number(mean_val)}")
                stats_info = {
                    "i": i,
                    "x": x_pos,
                    "label": box_name,
                    "series": label or "",
                    "q1": q1,
                    "median": med,
                    "q3": q3,
                    "iqr": q3 - q1,
                    "whislo": wlo,
                    "whishi": whi,
                    "mean": mean_val,
                    "outliers": len(fliers),
                }
                box_hdr, box_body = self._resolveItemTooltip(tip_spec, i, stats_info, default_hdr, "\n".join(summary_lines))

                (cx, y_q1) = self.mapToCanvas(x_pos, q1)
                (_, y_q3) = self.mapToCanvas(x_pos, q3)
                (_, y_med) = self.mapToCanvas(x_pos, med)
                (_, y_wlo) = self.mapToCanvas(x_pos, wlo)
                (_, y_whi) = self.mapToCanvas(x_pos, whi)

                before_box = len(self.contents)
                self.addLine(cx, y_q1, cx, y_wlo, color=border, thickness=thickness)
                self.addLine(cx, y_q3, cx, y_whi, color=border, thickness=thickness)
                if cap_w > 0:
                    self.addLine(cx - cap_w / 2, y_wlo, cx + cap_w / 2, y_wlo, color=border, thickness=thickness)
                    self.addLine(cx - cap_w / 2, y_whi, cx + cap_w / 2, y_whi, color=border, thickness=thickness)

                top = min(y_q1, y_q3)
                box_h = max(abs(y_q1 - y_q3), 1.0)
                self.addRectangle(height=box_h, width=eff_bw, x=cx - eff_bw / 2, y=top, color=b_color, border=border, thickness=thickness, opacity=opacity, corner_radius=2)
                self._recordObstacleRect(cx - eff_bw / 2, top, cx + eff_bw / 2, top + box_h)
                self._recordObstacleSeg(cx, y_wlo, cx, y_whi, float(thickness) / 2.0)
                self.addLine(cx - eff_bw / 2, y_med, cx + eff_bw / 2, y_med, color=med_col, thickness=round(thickness * 1.4, 2))
                self._tagLast(box_body, header=box_hdr, color=b_color, count=len(self.contents) - before_box)

                if show_means and mean_val is not None:
                    (_, y_mean) = self.mapToCanvas(x_pos, mean_val)
                    self.addCircle(cx, y_mean, 3.5, color="white", border=border, thickness=thickness)
                    if tips_active:
                        m_hdr = f"{box_name} (mean)" if has_lbl else (f"{label} (mean)" if label else "mean")
                        self._tagLast(f"x: {box_name}\nmean: {_format_tooltip_number(mean_val)}", header=m_hdr, color=b_color)

                if show_outliers and fliers:
                    out_border = b_color if border == "none" else border
                    o_hdr = f"{box_name} (outlier)" if has_lbl else (f"{label} (outlier)" if label else "outlier")
                    for out_v in fliers:
                        (_, y_out) = self.mapToCanvas(x_pos, out_v)
                        self.addCircle(cx, y_out, 3.5, color="none", border=out_border, thickness=max(1.0, round(thickness * 0.85, 2)), opacity=0.85)
                        if tips_active:
                            self._tagLast(f"x: {box_name}\ny: {_format_tooltip_number(out_v)}", header=o_hdr, color=b_color)

            self._tagAttrLast(f' data-sf-s="{sid}"', count=len(self.contents) - before_all_boxes)

            if labels_arg is not None and not ticks_drawn:
                self.addTicksX(list(zip(pos_list, labels_arg)), rotation=x_rotation, grid=grid)

            if label is not None:
                self.legend_items.append((label, {'type': 'bar', 'marker_type': 'square', 'marker_scale': 1, 'color': box_colors[0], 'sid': sid}))
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addGantt(self, tasks: Iterable[tuple[Any, ...] | dict[str, Any]], *, bar_height: Number | Literal["auto"] = "auto", color: Color | Sequence[Color] | None = None, opacity: Number = 0.9, border: Color = "none", thickness: Number = 1, corner_radius: Number = 4, show_labels: bool = True, text_color: Color | None = None, text_size: Number | None = None, grid: bool = True, show_durations: bool = False, label: str | None = None, tooltip: TooltipSpec = None) -> None:
        """Draw a horizontal Gantt chart from task intervals (``bar_height='auto'`` by default)."""
        tip_spec = self._materializeTooltipSeq(tooltip)
        tasks_list = [dict(t) if isinstance(t, dict) else tuple(t) for t in tasks]
        parsed: list[dict[str, Any]] = []
        unique_names: list[str] = []
        for item in tasks_list:
            if isinstance(item, dict):
                name = str(item.get('task', item.get('name', item.get('label', ''))))
                start = float(item['start'])
                end = float(item['end']) if 'end' in item else start + float(item['duration'])
                item_color = item.get('color')
                progress = item.get('progress')
                row = item.get('row', item.get('y'))
                note = item.get('text')
            else:
                seq = tuple(item)
                if len(seq) < 3:
                    raise ValueError("each Gantt task tuple must have at least (name, start, end)")
                name = str(seq[0])
                start = float(seq[1])
                end = float(seq[2])
                item_color = seq[3] if len(seq) >= 4 else None
                progress = seq[4] if len(seq) >= 5 else None
                row = None
                note = None
            if name not in unique_names:
                unique_names.append(name)
            parsed.append({
                'name': name,
                'start': start,
                'end': end,
                'color': item_color,
                'progress': float(progress) if progress is not None else None,
                'row': float(row) if row is not None else None,
                'text': note,
            })

        if not parsed:
            return

        m = len(unique_names)
        x_vals = [v for e in parsed for v in (e['start'], e['end']) if np.isfinite(v)]
        custom_rows = [e['row'] for e in parsed if e['row'] is not None and np.isfinite(e['row'])]
        xb = (min(x_vals), max(x_vals), False) if x_vals else None
        if custom_rows and len(custom_rows) == len(parsed):
            yb: tuple[float, float, bool, bool] = (min(custom_rows) - 0.6, max(custom_rows) + 0.6, False, True)
        else:
            yb = (0.0, float(m), False, True)

        if self._beginPlotOp(
            "addGantt",
            (tasks_list,),
            {
                "bar_height": bar_height,
                "color": color,
                "opacity": opacity,
                "border": border,
                "thickness": thickness,
                "corner_radius": corner_radius,
                "show_labels": show_labels,
                "text_color": text_color,
                "text_size": text_size,
                "grid": grid,
                "show_durations": show_durations,
                "label": label,
                "tooltip": tip_spec,
            },
            x_bounds=xb,
            y_bounds=yb,
        ):
            return
        self._internal_depth += 1
        try:
            if self._y == 0 and abs(self.y_ - m) < 1e-9:
                name_to_y = {name: m - 0.5 - idx for idx, name in enumerate(unique_names)}
            else:
                name_to_y = {name: float(m - 1 - idx) for idx, name in enumerate(unique_names)}

            if color is None:
                default_color = self.nextColor()
                row_colors = {name: default_color for name in unique_names}
            elif isinstance(color, str):
                if color == "cycle":
                    row_colors = {name: self.nextColor() for name in unique_names}
                else:
                    row_colors = {name: color for name in unique_names}
            else:
                palette_seq = list(color)
                if not palette_seq:
                    raise ValueError("color sequence for addGantt must not be empty")
                row_colors = {name: palette_seq[idx % len(palette_seq)] for idx, name in enumerate(unique_names)}

            text_color = self.style.ink_color if text_color is None else text_color
            if show_labels:
                y_ticks = [(name_to_y[name], name) for name in reversed(unique_names)]
                self.addTicksY(y_ticks, color=text_color, text_size=text_size, grid=grid)

            is_auto_bh = self._isAutoSizeSpec(bar_height)
            if is_auto_bh:
                ys_u = sorted({round(float(e['row'] if e['row'] is not None else name_to_y[e['name']]), 8) for e in parsed})
                plot_h = max(20.0, abs(float(self.O_y) - float(self.m_y)))
                if len(ys_u) >= 2:
                    min_dy = min((b - a for a, b in zip(ys_u[:-1], ys_u[1:]) if b - a > 1e-8), default=1.0)
                    pitch_y = abs(float(self.mapToCanvas(self._x, ys_u[0] + min_dy)[1]) - float(self.mapToCanvas(self._x, ys_u[0])[1]))
                else:
                    pitch_y = 0.5 * plot_h
                eff_bh = round(min(34.0, max(6.0, 0.58 * pitch_y)), 2)
            else:
                eff_bh = float(bar_height)  # type: ignore[arg-type]

            annot_size = max(10, round(0.8 * (self.style.tick_size if text_size is None else text_size), 2))
            first_color = None
            sid = self._nextSeriesId()
            before_gantt_bars = len(self.contents)
            for idx, entry in enumerate(parsed):
                y_val = entry['row'] if entry['row'] is not None else name_to_y[entry['name']]
                t_color = entry['color'] if entry['color'] is not None else row_colors[entry['name']]
                if first_color is None:
                    first_color = t_color
                start, end = entry['start'], entry['end']
                prog = entry['progress']
                dur = end - start

                if abs(dur) < 1e-9:
                    default_lines = [f"milestone: {self._formatAxisValue('x', start)}"]
                else:
                    default_lines = [
                        f"range: {self._formatAxisValue('x', start)} \u2013 {self._formatAxisValue('x', end)}",
                        f"duration: {_format_tooltip_number(abs(dur))}",
                    ]
                if prog is not None:
                    default_lines.append(f"progress: {_format_tooltip_number(max(0.0, min(1.0, prog)) * 100)}%")
                if entry['text'] is not None:
                    default_lines.append(f"note: {entry['text']}")

                task_info = {
                    "i": idx,
                    "name": entry['name'],
                    "task": entry['name'],
                    "start": start,
                    "end": end,
                    "duration": dur,
                    "progress": prog,
                    "text": "" if entry['text'] is None else str(entry['text']),
                    "row": y_val,
                }
                t_hdr, t_body = self._resolveItemTooltip(tip_spec, idx, task_info, entry['name'] or label, "\n".join(default_lines))
                bar_tip: bool | tuple[str | None, str | None] = (t_hdr, t_body) if t_body else False

                if abs(dur) < 1e-9:
                    (cx, cy) = self.mapToCanvas(start, y_val)
                    r = eff_bh * 0.45
                    pts = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
                    self.addPolygon(pts, color=t_color, border=border if border != "none" else "white", thickness=max(1.0, thickness), opacity=opacity)
                    self._recordObstacleCircle(cx, cy, r)
                    self._tagLast(t_body, header=t_hdr, color=t_color)
                elif prog is not None:
                    prog_clamped = max(0.0, min(1.0, prog))
                    self.addHorizontalBar(y_val, end, eff_bh, x_start=start, bar_color=t_color, opacity=round(opacity * 0.35, 3), border=border, thickness=thickness, corner_radius=corner_radius, tooltip=bar_tip)
                    if prog_clamped > 0:
                        p_end = start + prog_clamped * (end - start)
                        self.addHorizontalBar(y_val, p_end, eff_bh, x_start=start, bar_color=t_color, opacity=opacity, border="none", corner_radius=corner_radius, tooltip=bar_tip)
                else:
                    self.addHorizontalBar(y_val, end, eff_bh, x_start=start, bar_color=t_color, opacity=opacity, border=border, thickness=thickness, corner_radius=corner_radius, tooltip=bar_tip)

                note = entry['text']
                if note is None and show_durations and abs(dur) >= 1e-9:
                    abs_dur = abs(dur)
                    note = f"{int(round(abs_dur))}" if abs(abs_dur - round(abs_dur)) < 1e-9 else f"{abs_dur:g}"
                if note is not None:
                    (x1, cy) = self.mapToCanvas(start, y_val)
                    (x2, _) = self.mapToCanvas(end, y_val)
                    bar_w = abs(x2 - x1)
                    note_w = text_width(str(note), annot_size, self.default_font)
                    if bar_w >= note_w + 10:
                        self.addText(str(note), 0.5 * (x1 + x2), cy, color="white", size=annot_size, baseline="middle", anchor="middle", style="bold")
                    else:
                        nx = max(x1, x2) + 6
                        self.addText(str(note), nx, cy, color=text_color, size=annot_size, baseline="middle", anchor="start")
                        self._recordObstacleRect(
                            nx,
                            cy - 0.55 * float(annot_size),
                            nx + note_w,
                            cy + 0.55 * float(annot_size),
                        )
                        self._ensureCanvasBounds(x_max=float(nx + note_w))
                    self._tagLast(t_body, header=t_hdr, color=t_color)

            self._tagAttrLast(f' data-sf-s="{sid}"', count=len(self.contents) - before_gantt_bars)

            if label is not None and first_color is not None:
                self.legend_items.append((label, {'type': 'bar', 'marker_type': 'square', 'marker_scale': 1, 'color': first_color, 'sid': sid}))
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def _drawColorbar(
        self,
        stops: Sequence[tuple[int, int, int]],
        vmin: float,
        vmax: float,
        *,
        label: str | None = None,
        bar_width: Number = 14,
        pad: Number = 14,
        reserve_margin: bool = False,
    ) -> None:
        """Draw a vertical continuous colorbar to the right of the plot area."""
        s = self.style
        bw = float(bar_width)
        bpad = float(pad)
        ticks = self._niceTicks(vmin, vmax, 5)
        if not ticks:
            ticks = [(vmin, _format_tooltip_number(vmin)), (vmax, _format_tooltip_number(vmax))]
        max_lbl_w = max((text_width(lbl, s.tick_size, self.default_font) for _, lbl in ticks), default=0.0)
        lbl_h = self._blockSize(label, s.label_size)[1] if label else 0.0
        lbl_extra = (lbl_h + s.label_pad * s.label_size) if label else 0.0
        extra_right = getattr(self, "_extra_margins", (0, 0, 0, 0))[2]
        needed_right = bpad + bw + 5.0 + s.tick_pad * s.tick_size + max_lbl_w + lbl_extra + s.outer_pad + extra_right
        if reserve_margin:
            if self._canAdjustAutoLayout():
                self._expandAutoLayout(needed_right=needed_right)
            elif needed_right > self.m_x and self.O_x + 40.0 < self.width - needed_right:
                self.m_x = needed_right

        x0 = float(self.width - self.m_x) + bpad
        y_top = min(float(self.m_y), float(self.O_y))
        y_bot = max(float(self.m_y), float(self.O_y))
        bh = max(y_bot - y_top, 10.0)

        cbar_seq = getattr(self, "_cbar_seq", 0)
        self._cbar_seq = cbar_seq + 1
        grad_id = f"sf_cbar_{cbar_seq}"
        n_stops = 11
        stop_pts = [round(i / (n_stops - 1), 4) for i in range(n_stops)]
        stop_cols = [_sample_colormap(stops, p)[0] for p in stop_pts]
        self.defineLinearGradient(grad_id, x1=0, y1=1, x2=0, y2=0, stop_points=stop_pts, stop_colors=stop_cols)

        self.addRectangle(bh, bw, x0, y_top, color=self.getGradient(grad_id), border=s.ink_color, thickness=1.0)

        span = vmax - vmin
        tick_x0 = x0 + bw
        tick_x1 = tick_x0 + 4.5
        txt_x = tick_x1 + s.tick_pad * s.tick_size
        right_ink = txt_x + max_lbl_w
        min_ty = y_top
        max_ty = y_bot
        for tval, tlbl in ticks:
            frac = 0.5 if abs(span) < 1e-12 else (tval - vmin) / span
            if frac < -1e-6 or frac > 1.0 + 1e-6:
                continue
            ty = y_bot - max(0.0, min(1.0, frac)) * bh
            self.addLine(tick_x0, ty, tick_x1, ty, color=s.ink_color, thickness=1.2)
            self.addText(tlbl, txt_x, ty, color=s.ink_color, size=s.tick_size, anchor="start", baseline="middle")
            min_ty = min(min_ty, ty - 0.5 * float(s.tick_size))
            max_ty = max(max_ty, ty + 0.5 * float(s.tick_size))

        if label:
            lx = txt_x + max_lbl_w + s.label_pad * s.label_size + 0.5 * lbl_h
            self.addText(
                label,
                lx,
                y_top + bh / 2.0,
                color=s.ink_color,
                size=s.label_size,
                rotation=-90,
                anchor="middle",
                baseline="middle",
            )
            bx0, by0, bx1, by1 = self._textBounds(label, lx, y_top + bh / 2.0, s.label_size, rotation=-90, anchor="middle", baseline="middle")
            right_ink = max(right_ink, bx1)
            min_ty = min(min_ty, by0)
            max_ty = max(max_ty, by1)
        self._ensureCanvasBounds(x_max=right_ink, y_min=min_ty, y_max=max_ty)

    def addHeatmap(
        self,
        data: Any,
        *,
        x_labels: Sequence[Any] | None = None,
        y_labels: Sequence[Any] | None = None,
        x_rotation: Number | Literal["auto"] = "auto",
        x_edges: Sequence[Number] | None = None,
        y_edges: Sequence[Number] | None = None,
        cmap: ColormapName | Sequence[Color] = "viridis",
        vmin: Number | None = None,
        vmax: Number | None = None,
        colorbar: bool = True,
        colorbar_label: str | None = None,
        colorbar_width: Number = 14,
        colorbar_pad: Number = 14,
        annotate: bool | str = False,
        text_color: Color | Literal["auto"] = "auto",
        text_size: Number | None = None,
        cell_border: Color = "none",
        cell_thickness: Number = 0.6,
        nan_color: Color = "none",
        frame: bool = True,
        opacity: Number = 1,
        origin: Literal["upper", "lower"] = "upper",
        tooltip: TooltipSpec = None,
    ) -> None:
        """Draw a 2D heatmap with an optional continuous colorbar and per-cell hover tooltips.

        ``data`` is a 2D array-like of shape ``(nrows, ncols)``. Cells span
        ``x_edges`` / ``y_edges`` when supplied, or divide the plot's ``x_range``
        and ``y_range`` into ``ncols`` and ``nrows`` equal bands. ``origin="upper"``
        (default) places row ``0`` at the top of the plot; ``"lower"`` places row
        ``0`` at the bottom. Pass ``x_labels`` / ``y_labels`` to draw centered
        category ticks automatically.

        ``cmap`` selects any preset in :data:`COLORMAPS` (``"viridis"``,
        ``"plasma"``, ``"coolwarm"``, ``"rdbu"``, ``"blues"``, ...) or a custom
        sequence of ``>= 2`` colors. When ``colorbar=True`` and ``addHeatmap`` is
        called before drawing axes, right-margin space is reserved automatically.
        ``annotate=True`` (or a format string like ``"{:.1f}"``) prints cell
        values inside each rectangle with automatic contrast text color.
        ``tooltip`` customizes or disables per-cell hover cards (format string
        with ``row``, ``col``, ``x``, ``y``, ``x_label``, ``y_label``, ``value``;
        flat/2D sequence; or ``callable(cell_dict)``).
        """
        if origin not in ("upper", "lower"):
            raise ValueError(f"invalid origin {origin!r}; choose 'upper' or 'lower'")
        arr = np.asarray(data, dtype=float)
        if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] == 0:
            raise ValueError("heatmap data must be a non-empty 2D array")
        nrows, ncols = arr.shape
        x_labels_m = None if x_labels is None else list(x_labels)
        y_labels_m = None if y_labels is None else list(y_labels)
        if x_labels_m is not None and len(x_labels_m) != ncols:
            raise ValueError(f"x_labels length ({len(x_labels_m)}) must match column count ({ncols})")
        if y_labels_m is not None and len(y_labels_m) != nrows:
            raise ValueError(f"y_labels length ({len(y_labels_m)}) must match row count ({nrows})")
        x_edges_m = None if x_edges is None else [float(v) for v in x_edges]
        y_edges_m = None if y_edges is None else [float(v) for v in y_edges]
        if x_edges_m is not None and len(x_edges_m) != ncols + 1:
            raise ValueError("x_edges must have ncols + 1 entries and y_edges must have nrows + 1 entries")
        if y_edges_m is not None and len(y_edges_m) != nrows + 1:
            raise ValueError("x_edges must have ncols + 1 entries and y_edges must have nrows + 1 entries")
        stops = _resolve_colormap(cmap)

        tip_spec = tooltip
        flat_tips: list[Any] | None = None
        if tip_spec is not None and not isinstance(tip_spec, (bool, str, bytes)) and not callable(tip_spec):
            seq = list(tip_spec)
            if seq and isinstance(seq[0], Sequence) and not isinstance(seq[0], (str, bytes)):
                flat_tips = [item for sub in seq for item in sub]
            else:
                flat_tips = seq

        xb = (min(x_edges_m), max(x_edges_m), True) if x_edges_m is not None else None
        yb = (min(y_edges_m), max(y_edges_m), False, True) if y_edges_m is not None else None
        if self._beginPlotOp(
            "addHeatmap",
            (arr,),
            {
                "x_labels": x_labels_m,
                "y_labels": y_labels_m,
                "x_rotation": x_rotation,
                "x_edges": x_edges_m,
                "y_edges": y_edges_m,
                "cmap": cmap,
                "vmin": vmin,
                "vmax": vmax,
                "colorbar": colorbar,
                "colorbar_label": colorbar_label,
                "colorbar_width": colorbar_width,
                "colorbar_pad": colorbar_pad,
                "annotate": annotate,
                "text_color": text_color,
                "text_size": text_size,
                "cell_border": cell_border,
                "cell_thickness": cell_thickness,
                "nan_color": nan_color,
                "frame": frame,
                "opacity": opacity,
                "origin": origin,
                "tooltip": flat_tips if flat_tips is not None else tip_spec,
            },
            x_bounds=xb,
            y_bounds=yb,
        ):
            return

        self._internal_depth += 1
        try:
            xe = np.linspace(float(self._x), float(self.x_), ncols + 1) if x_edges_m is None else np.asarray(x_edges_m, dtype=float)
            ye = np.linspace(float(self._y), float(self.y_), nrows + 1) if y_edges_m is None else np.asarray(y_edges_m, dtype=float)

            finite = arr[np.isfinite(arr)]
            lo = float(np.min(finite)) if (vmin is None and finite.size) else float(0.0 if vmin is None else vmin)
            hi = float(np.max(finite)) if (vmax is None and finite.size) else float(1.0 if vmax is None else vmax)
            span = hi - lo

            if colorbar:
                # Reserve right margin before mapping cells/ticks so everything aligns cleanly.
                s = self.style
                probe_ticks = self._niceTicks(lo, hi, 5) or [(lo, _format_tooltip_number(lo)), (hi, _format_tooltip_number(hi))]
                max_lbl_w = max((text_width(lbl, s.tick_size, self.default_font) for _, lbl in probe_ticks), default=0.0)
                lbl_h = self._blockSize(colorbar_label, s.label_size)[1] if colorbar_label else 0.0
                lbl_extra = (lbl_h + s.label_pad * s.label_size) if colorbar_label else 0.0
                extra_right = getattr(self, "_extra_margins", (0, 0, 0, 0))[2]
                needed_right = float(colorbar_pad) + float(colorbar_width) + 5.0 + s.tick_pad * s.tick_size + max_lbl_w + lbl_extra + s.outer_pad + extra_right
                if self._canAdjustAutoLayout():
                    self._expandAutoLayout(needed_right=needed_right)
                elif len(self.contents) == 0 and needed_right > self.m_x and self.O_x + 40.0 < self.width - needed_right:
                    self.m_x = needed_right

            if y_labels_m is not None:
                y_centers = []
                for i in range(nrows):
                    band_idx = (nrows - 1 - i) if origin == "upper" else i
                    y_centers.append((0.5 * (ye[band_idx] + ye[band_idx + 1]), str(y_labels_m[i])))
                self.addTicksY(y_centers, grid=False)
            if x_labels_m is not None:
                x_centers = [(0.5 * (xe[j] + xe[j + 1]), str(x_labels_m[j])) for j in range(ncols)]
                self.addTicksX(x_centers, rotation=x_rotation, grid=False)

            ann_size = float(0.82 * self.style.tick_size if text_size is None else text_size)
            font_esc = xml_escape(get_font(self.default_font).css_family(), {'"': "&quot;"})
            if annotate:
                self.used_fonts.add(self.default_font)
            crisp = ' shape-rendering="crispEdges"' if cell_border == "none" else ""
            stroke_attr = f' stroke="{cell_border}" stroke-width="{cell_thickness}"' if cell_border != "none" else ' stroke="none"'
            alpha_attr = "" if opacity == 1 else f' opacity="{opacity}"'

            flat_idx = 0
            for i in range(nrows):
                band_i = (nrows - 1 - i) if origin == "upper" else i
                yd0, yd1 = float(ye[band_i]), float(ye[band_i + 1])
                y_mid = 0.5 * (yd0 + yd1)
                row_name = str(y_labels_m[i]) if y_labels_m is not None else self._formatAxisValue("y", y_mid)
                for j in range(ncols):
                    val = float(arr[i, j])
                    xd0, xd1 = float(xe[j]), float(xe[j + 1])
                    x_mid = 0.5 * (xd0 + xd1)
                    col_name = str(x_labels_m[j]) if x_labels_m is not None else self._formatAxisValue("x", x_mid)
                    (cx0, cy0) = self.mapToCanvas(xd0, yd0)
                    (cx1, cy1) = self.mapToCanvas(xd1, yd1)
                    rx = min(cx0, cx1)
                    ry = min(cy0, cy1)
                    rw = abs(cx1 - cx0)
                    rh = abs(cy1 - cy0)

                    is_valid = bool(np.isfinite(val))
                    if not is_valid:
                        if nan_color and nan_color != "none":
                            self.contents.append(
                                f'<rect x="{rx:.2f}" y="{ry:.2f}" width="{rw:.2f}" height="{rh:.2f}" '
                                f'fill="{nan_color}"{stroke_attr}{alpha_attr}{crisp}/>'
                            )
                            self._recordObstacleRect(rx, ry, rx + rw, ry + rh)
                        flat_idx += 1
                        continue

                    t = 0.5 if abs(span) < 1e-12 else (val - lo) / span
                    fill_hex, lum = _sample_colormap(stops, t)
                    val_str = _format_tooltip_number(val)
                    info = {
                        "row": i,
                        "col": j,
                        "x": x_mid,
                        "y": y_mid,
                        "x_label": col_name,
                        "y_label": row_name,
                        "value": val,
                        "v": val,
                    }
                    def_hdr = f"{row_name} \u00b7 {col_name}" if (x_labels_m is not None or y_labels_m is not None) else None
                    def_body = f"value: {val_str}" if def_hdr else f"x: {col_name}\ny: {row_name}\nvalue: {val_str}"
                    hdr, body = self._resolveItemTooltip(
                        flat_tips if flat_tips is not None else tip_spec,
                        flat_idx,
                        info,
                        def_hdr,
                        def_body,
                    )
                    tip_attrs = _tooltip_attrs(body, header=hdr, color=fill_hex, cls="sf-mark") if body else ""
                    self.contents.append(
                        f'<rect x="{rx:.2f}" y="{ry:.2f}" width="{rw:.2f}" height="{rh:.2f}" '
                        f'fill="{fill_hex}"{stroke_attr}{alpha_attr}{crisp}{tip_attrs}/>'
                    )
                    self._recordObstacleRect(rx, ry, rx + rw, ry + rh)

                    if annotate:
                        if isinstance(annotate, str):
                            ann_txt = annotate.format(val) if "{" in annotate else format(val, annotate)
                        else:
                            ann_txt = val_str
                        fg = ("#ffffff" if lum < 0.53 else "#0f172a") if text_color == "auto" else text_color
                        self.contents.append(
                            f'<text x="{rx + rw / 2:.2f}" y="{ry + rh / 2:.2f}" fill="{fg}" '
                            f'font-family="{font_esc}" font-size="{ann_size}" text-anchor="middle" '
                            f'dominant-baseline="middle" pointer-events="none">{xml_escape(ann_txt)}</text>'
                        )
                    flat_idx += 1

            if frame:
                (fx0, fy0) = self.mapToCanvas(float(xe[0]), float(ye[0]))
                (fx1, fy1) = self.mapToCanvas(float(xe[-1]), float(ye[-1]))
                self.addRectangle(
                    abs(fy1 - fy0),
                    abs(fx1 - fx0),
                    min(fx0, fx1),
                    min(fy0, fy1),
                    color="none",
                    border=self.style.ink_color,
                    thickness=1.2,
                )

            if colorbar:
                self._drawColorbar(
                    stops,
                    lo,
                    hi,
                    label=colorbar_label,
                    bar_width=colorbar_width,
                    pad=colorbar_pad,
                    reserve_margin=False,
                )
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addBubblePlot(
        self,
        x: Iterable[Number],
        y: Iterable[Number],
        sizes: Iterable[Number],
        *,
        color: Color | Sequence[Color] | Iterable[Number] | None = None,
        cmap: ColormapName | Sequence[Color] = "viridis",
        vmin: Number | None = None,
        vmax: Number | None = None,
        colorbar: bool = False,
        colorbar_label: str | None = None,
        size_range: tuple[Number, Number] = (4.5, 22.0),
        size_norm: tuple[Number, Number] | None = None,
        scale_by: Literal["area", "radius"] = "area",
        opacity: Number = 0.74,
        border: Color | None = "#ffffff",
        thickness: Number = 1.2,
        size_label: str = "size",
        label: str | None = None,
        tooltip: TooltipSpec = None,
    ) -> None:
        """Draw a Plotly-style variable-size circle scatter (bubble) plot.

        Each point ``(x_i, y_i)`` is drawn as a circle whose size encodes
        ``sizes_i``. When ``scale_by="area"`` (default), circle *area* scales
        linearly between ``size_range=(r_min, r_max)`` user-unit radii so visual
        area is proportional to magnitude; ``scale_by="radius"`` maps radius
        linearly. Pass ``size_norm=(s_min, s_max)`` to share a common size scale
        across multiple series. Larger bubbles are drawn behind smaller ones so
        overlapping inner bubbles remain visible and hoverable.

        ``color`` may be omitted (next palette color), a single color string, a
        sequence of per-point color strings, or a numeric sequence mapped
        through ``cmap`` (with optional ``colorbar=True``). ``label`` registers
        an interactive legend entry; ``tooltip`` customizes or disables hover
        cards (exposing ``x``, ``y``, ``x_label``, ``y_label``, ``size``, ``c``,
        ``label``, ``i``).
        """
        if scale_by not in ("area", "radius"):
            raise ValueError(f"invalid scale_by {scale_by!r}; choose 'area' or 'radius'")
        r_min, r_max = float(size_range[0]), float(size_range[1])
        if r_min <= 0 or r_max < r_min:
            raise ValueError("size_range=(r_min, r_max) must satisfy 0 < r_min <= r_max")

        xs = list(x)
        ys = list(y)
        ss = list(sizes)
        n = min(len(xs), len(ys), len(ss))
        if n == 0:
            return
        xs, ys, ss = xs[:n], ys[:n], ss[:n]
        color_m: Any = color if (color is None or isinstance(color, str)) else list(color)
        if isinstance(color_m, list) and len(color_m) < n:
            raise ValueError(f"color sequence length ({len(color_m)}) is shorter than point count ({n})")

        tip_spec = self._materializeTooltipSeq(tooltip)
        fx_vals = [float(vx) for vx in xs if np.isfinite(float(vx))]
        fy_vals = [float(vy) for vy in ys if np.isfinite(float(vy))]
        xb = (min(fx_vals), max(fx_vals), False) if fx_vals else None
        yb = (min(fy_vals), max(fy_vals), False, False) if fy_vals else None
        if self._beginPlotOp(
            "addBubblePlot",
            (xs, ys, ss),
            {
                "color": color_m,
                "cmap": cmap,
                "vmin": vmin,
                "vmax": vmax,
                "colorbar": colorbar,
                "colorbar_label": colorbar_label,
                "size_range": size_range,
                "size_norm": size_norm,
                "scale_by": scale_by,
                "opacity": opacity,
                "border": border,
                "thickness": thickness,
                "size_label": size_label,
                "label": label,
                "tooltip": tip_spec,
            },
            x_bounds=xb,
            y_bounds=yb,
        ):
            return

        self._internal_depth += 1
        try:
            stops: list[tuple[int, int, int]] | None = None
            c_lo, c_hi = 0.0, 1.0
            c_nums: list[float] | None = None
            pt_colors: list[Color] = []

            if color_m is None:
                base_col = self.nextColor()
                pt_colors = [base_col] * n
            elif isinstance(color_m, str):
                base_col = color_m
                pt_colors = [color_m] * n
            else:
                c_seq = color_m[:n]
                if all(isinstance(v, (int, float, np.number)) and not isinstance(v, bool) for v in c_seq):
                    c_nums = [float(v) for v in c_seq]
                    stops = _resolve_colormap(cmap)
                    finite_c = [v for v in c_nums if np.isfinite(v)]
                    c_lo = float(min(finite_c)) if (vmin is None and finite_c) else float(0.0 if vmin is None else vmin)
                    c_hi = float(max(finite_c)) if (vmax is None and finite_c) else float(1.0 if vmax is None else vmax)
                    c_span = c_hi - c_lo
                    for cv in c_nums:
                        t = 0.5 if (not np.isfinite(cv) or abs(c_span) < 1e-12) else (cv - c_lo) / c_span
                        pt_colors.append(_sample_colormap(stops, t)[0])
                    base_col = pt_colors[0]
                else:
                    pt_colors = [str(v) for v in c_seq]
                    base_col = pt_colors[0]

            if colorbar and stops is not None:
                s_st = self.style
                probe_ticks = self._niceTicks(c_lo, c_hi, 5) or [(c_lo, _format_tooltip_number(c_lo)), (c_hi, _format_tooltip_number(c_hi))]
                max_lbl_w = max((text_width(lbl, s_st.tick_size, self.default_font) for _, lbl in probe_ticks), default=0.0)
                lbl_h = self._blockSize(colorbar_label, s_st.label_size)[1] if colorbar_label else 0.0
                lbl_extra = (lbl_h + s_st.label_pad * s_st.label_size) if colorbar_label else 0.0
                extra_right = getattr(self, "_extra_margins", (0, 0, 0, 0))[2]
                needed_right = 14.0 + 14.0 + 5.0 + s_st.tick_pad * s_st.tick_size + max_lbl_w + lbl_extra + s_st.outer_pad + extra_right
                if self._canAdjustAutoLayout():
                    self._expandAutoLayout(needed_right=needed_right)
                elif len(self.contents) == 0 and needed_right > self.m_x and self.O_x + 40.0 < self.width - needed_right:
                    self.m_x = needed_right

            s_floats = [float(v) for v in ss]
            finite_s = [v for v in s_floats if np.isfinite(v)]
            if size_norm is not None:
                s_min, s_max = float(size_norm[0]), float(size_norm[1])
            elif finite_s:
                s_min, s_max = min(finite_s), max(finite_s)
            else:
                s_min, s_max = 0.0, 1.0
            s_span = s_max - s_min

            radii: list[float] = []
            a_min, a_max = r_min * r_min, r_max * r_max
            for sv in s_floats:
                if not np.isfinite(sv):
                    radii.append(0.0)
                    continue
                u = 0.5 if abs(s_span) < 1e-12 else max(0.0, min(1.0, (sv - s_min) / s_span))
                if scale_by == "area":
                    radii.append(float(np.sqrt(a_min + u * (a_max - a_min))))
                else:
                    radii.append(r_min + u * (r_max - r_min))

            sid = self._nextSeriesId()
            stroke_col = "none" if border is None else border
            order = sorted(range(n), key=lambda idx: radii[idx], reverse=True)
            c_key = colorbar_label or "color"
            for i in order:
                r = radii[i]
                if r <= 0 or not np.isfinite(float(xs[i])) or not np.isfinite(float(ys[i])):
                    continue
                (cx, cy) = self.mapToCanvas(float(xs[i]), float(ys[i]))
                raw_s = self._unwrapNum(ss[i])
                s_fmt = _format_tooltip_number(float(raw_s))
                x_lbl = self._formatAxisValue("x", xs[i])
                y_lbl = self._formatAxisValue("y", ys[i])
                def_lines = [f"x: {x_lbl}", f"y: {y_lbl}", f"{size_label}: {s_fmt}"]
                extra: dict[str, Any] = {"size": raw_s, "s": raw_s}
                if c_nums is not None:
                    c_raw = c_nums[i]
                    def_lines.append(f"{c_key}: {_format_tooltip_number(c_raw)}")
                    extra["c"] = c_raw
                    extra["color_val"] = c_raw
                hdr, body = self._resolvePointTooltip(
                    tip_spec,
                    i,
                    xs[i],
                    ys[i],
                    label=label,
                    default_body="\n".join(def_lines),
                    extra=extra,
                )
                self.addCircle(cx, cy, r, color=pt_colors[i], border=stroke_col, thickness=thickness, opacity=opacity)
                self._recordObstacleCircle(cx, cy, r)
                if body:
                    self._tagLast(
                        body,
                        header=hdr,
                        color=pt_colors[i],
                        cls="sf-mark",
                        series_id=sid,
                        xy=(float(cx), float(cy)),
                    )
                else:
                    self._tagAttrLast(f' data-sf-s="{sid}"', count=1)

            if colorbar and stops is not None:
                self._drawColorbar(stops, c_lo, c_hi, label=colorbar_label, reserve_margin=False)

            if label is not None:
                self.legend_items.append(
                    (label, {"type": "scatter", "color": base_col, "marker_type": "circle", "marker_scale": 1.15, "sid": sid})
                )
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addCandlestick(
        self,
        x: Iterable[Number],
        open: Iterable[Number],
        high: Iterable[Number],
        low: Iterable[Number],
        close: Iterable[Number],
        *,
        bar_width: Number | Literal["auto"] = "auto",
        up_color: Color = "#16a34a",
        down_color: Color = "#dc2626",
        hollow_up: bool = False,
        wick_color: Color | None = None,
        wick_thickness: Number = 1.4,
        border_thickness: Number = 1.2,
        opacity: Number = 1.0,
        corner_radius: Number = 1.5,
        labels: Sequence[Any] | None = None,
        x_rotation: Number | Literal["auto"] = "auto",
        grid: bool = False,
        label: str | None = None,
        tooltip: TooltipSpec = None,
    ) -> None:
        """Draw financial / interval OHLC candlesticks at ``x``.

        Candles with ``close >= open`` use ``up_color`` (hollow when
        ``hollow_up=True``); candles with ``close < open`` use ``down_color``.
        ``bar_width="auto"`` sizes bodies from adjacent ``x`` spacing, and
        ``y_range="auto"`` spans ``(min(low), max(high))`` tightly without
        forcing ``y = 0``. Pass ``labels=[...]`` to draw categorical/date
        x-axis ticks automatically.
        """
        xs = [float(v) for v in x]
        opens = [float(v) for v in open]
        highs = [float(v) for v in high]
        lows = [float(v) for v in low]
        closes = [float(v) for v in close]
        n = min(len(xs), len(opens), len(highs), len(lows), len(closes))
        if n == 0:
            return
        xs, opens, highs, lows, closes = xs[:n], opens[:n], highs[:n], lows[:n], closes[:n]
        labels_m = None if labels is None else list(labels)[:n]
        tip_spec = self._materializeTooltipSeq(tooltip)
        is_auto_bw = self._isAutoSizeSpec(bar_width)

        all_y = [
            v
            for row in zip(opens, highs, lows, closes)
            if all(np.isfinite(c) for c in row)
            for v in row
        ]
        xb = self._makeXBounds(xs, bar_pad=True)
        yb = self._makeYBounds(all_y, include_zero=False)
        if self._beginPlotOp(
            "addCandlestick",
            (xs, opens, highs, lows, closes),
            {
                "bar_width": bar_width,
                "up_color": up_color,
                "down_color": down_color,
                "hollow_up": hollow_up,
                "wick_color": wick_color,
                "wick_thickness": wick_thickness,
                "border_thickness": border_thickness,
                "opacity": opacity,
                "corner_radius": corner_radius,
                "labels": labels_m,
                "x_rotation": x_rotation,
                "grid": grid,
                "label": label,
                "tooltip": tip_spec,
            },
            x_bounds=xb,
            y_bounds=yb,
            auto_bar_xs=[v for v in xs if np.isfinite(v)] if is_auto_bw else None,
        ):
            return

        self._internal_depth += 1
        try:
            ticks_drawn = False
            if labels_m is not None and self._canAdjustAutoLayout():
                self.addTicksX(list(zip(xs, labels_m)), rotation=x_rotation, grid=grid)
                ticks_drawn = True

            eff_bw = self._resolveAutoBarWidth(xs, frac=0.64, max_px=42.0, min_px=2.0, use_grouped_pool=True) if is_auto_bw else float(bar_width)  # type: ignore[arg-type]
            sid = self._nextSeriesId()
            tips_active = tip_spec is not False and (tip_spec is not None or self.tooltips)
            hollow_bg = self.background if (self.background and self.background != "none") else "#ffffff"
            rx = max(0.0, float(corner_radius))
            rx_attr = f' rx="{rx:.2f}" ry="{rx:.2f}"' if rx > 0 else ""
            alpha_attr = "" if opacity == 1 else f' opacity="{opacity}"'

            for i in range(n):
                xv, ov, hv, lv, cv = xs[i], opens[i], highs[i], lows[i], closes[i]
                if not all(np.isfinite(val) for val in (xv, ov, hv, lv, cv)):
                    continue
                if (self.xscale == "log" and xv <= 0.0) or (self.yscale == "log" and min(ov, hv, lv, cv) <= 0.0):
                    continue
                hi_v = max(hv, ov, cv)
                lo_v = min(lv, ov, cv)
                is_up = cv >= ov
                col = up_color if is_up else down_color
                w_col = col if wick_color is None else wick_color

                (cx, cy_o) = self.mapToCanvas(xv, ov)
                (_, cy_c) = self.mapToCanvas(xv, cv)
                (_, cy_h) = self.mapToCanvas(xv, hi_v)
                (_, cy_l) = self.mapToCanvas(xv, lo_v)

                b_top = min(cy_o, cy_c)
                b_bot = max(cy_o, cy_c)
                b_h = b_bot - b_top
                left_x = cx - eff_bw / 2.0

                parts: list[str] = []
                if cy_h < b_top - 0.1:
                    parts.append(
                        f'<line x1="{cx:.2f}" y1="{cy_h:.2f}" x2="{cx:.2f}" y2="{b_top:.2f}" '
                        f'stroke="{w_col}" stroke-width="{wick_thickness}" stroke-linecap="round"/>'
                    )
                if cy_l > b_bot + 0.1:
                    parts.append(
                        f'<line x1="{cx:.2f}" y1="{b_bot:.2f}" x2="{cx:.2f}" y2="{cy_l:.2f}" '
                        f'stroke="{w_col}" stroke-width="{wick_thickness}" stroke-linecap="round"/>'
                    )
                if b_h < 1.5:
                    mid_y = 0.5 * (b_top + b_bot)
                    parts.append(
                        f'<line x1="{left_x:.2f}" y1="{mid_y:.2f}" x2="{left_x + eff_bw:.2f}" y2="{mid_y:.2f}" '
                        f'stroke="{col}" stroke-width="{max(1.8, float(border_thickness) * 1.25):.2f}" stroke-linecap="round"/>'
                    )
                else:
                    fill_c = hollow_bg if (is_up and hollow_up) else col
                    parts.append(
                        f'<rect x="{left_x:.2f}" y="{b_top:.2f}" width="{eff_bw:.2f}" height="{b_h:.2f}"'
                        f'{rx_attr} fill="{fill_c}" stroke="{col}" stroke-width="{border_thickness}"/>'
                    )

                self._recordObstacleRect(left_x, min(cy_h, b_top), left_x + eff_bw, max(cy_l, b_bot))
                tip_attrs = ""
                if tips_active:
                    x_lbl = str(labels_m[i]) if labels_m is not None else self._formatAxisValue("x", xv)
                    chg = cv - ov
                    pct = (chg / abs(ov) * 100.0) if abs(ov) > 1e-12 else 0.0
                    sgn = "+" if chg >= 0 else ""
                    info = {
                        "i": i,
                        "x": xv,
                        "x_label": x_lbl,
                        "open": ov,
                        "high": hv,
                        "low": lv,
                        "close": cv,
                        "change": chg,
                        "pct_change": pct,
                        "direction": "up" if is_up else "down",
                    }
                    def_hdr = f"{label} \u00b7 {x_lbl}" if label else x_lbl
                    def_body = (
                        f"open: {self._formatAxisValue('y', ov)}\n"
                        f"high: {self._formatAxisValue('y', hv)}\n"
                        f"low: {self._formatAxisValue('y', lv)}\n"
                        f"close: {self._formatAxisValue('y', cv)}\n"
                        f"change: {sgn}{_format_tooltip_number(chg)} ({sgn}{pct:.2f}%)"
                    )
                    hdr, body = self._resolveItemTooltip(tip_spec, i, info, def_hdr, def_body)
                    if body:
                        tip_attrs = _tooltip_attrs(body, header=hdr, color=col, cls="sf-mark", series_id=sid, xy=(float(cx), float(cy_c)))
                if not tip_attrs:
                    tip_attrs = f' data-sf-s="{sid}"'
                self.contents.append(f"<g{alpha_attr}{tip_attrs}>{''.join(parts)}</g>")

            if labels_m is not None and not ticks_drawn:
                self.addTicksX(list(zip(xs, labels_m)), rotation=x_rotation, grid=grid)

            if label is not None:
                self.legend_items.append(
                    (label, {"type": "bar", "marker_type": "square", "marker_scale": 1, "color": up_color, "sid": sid})
                )
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addContour(
        self,
        z: Any,
        x: Any = None,
        y: Any = None,
        *,
        levels: int | Sequence[Number] = 10,
        filled: bool = False,
        cmap: ColormapName | Sequence[Color] = "viridis",
        color: Color | None = None,
        colors: Color | Sequence[Color] | None = None,
        vmin: Number | None = None,
        vmax: Number | None = None,
        colorbar: bool | None = None,
        colorbar_label: str | None = None,
        colorbar_width: Number = 14,
        colorbar_pad: Number = 14,
        thickness: Number = 1.6,
        dashed: bool | str = False,
        opacity: Number = 1.0,
        inline_labels: bool = False,
        label_size: Number | None = None,
        label_fmt: Any = None,
        frame: bool = True,
        label: str | None = None,
        tooltip: TooltipSpec = None,
    ) -> None:
        """Draw 2D iso-line contours (``filled=False``) or filled iso-band contours (``filled=True``).

        Accepts either ``addContour(Z, x=..., y=...)`` or Matplotlib-style
        ``addContour(x, y, Z)`` where ``Z`` is a 2D array of shape ``(ny, nx)``
        or a callable ``Z(X, Y)`` evaluated on ``np.meshgrid(x, y)``. Pure-NumPy
        Marching Squares with a 4-triangle bilinear saddle resolver produces
        watertight vector SVG paths without external dependencies. Pass
        ``inline_labels=True`` on line contours to print level values directly
        along curves with a readable background stroke halo, or
        ``dashed="negative"`` to dash negative levels.
        """
        # Support both addContour(Z, x, y) and Matplotlib-style addContour(x, y, Z):
        if y is not None and x is not None and not callable(z):
            if callable(y) or (np.ndim(z) == 1 and np.ndim(x) == 1 and np.ndim(y) == 2):
                z, x, y = y, z, x

        x_m = None if x is None else [float(v) for v in x]
        y_m = None if y is None else [float(v) for v in y]
        if callable(z):
            if x_m is None or y_m is None:
                raise ValueError("callable z(X, Y) requires explicit 1D x and y coordinate sequences")
            xg, yg = np.meshgrid(np.asarray(x_m, dtype=float), np.asarray(y_m, dtype=float))
            arr = np.asarray(z(xg, yg), dtype=float)
        else:
            arr = np.asarray(z, dtype=float)
        if arr.ndim != 2 or arr.shape[0] < 2 or arr.shape[1] < 2:
            raise ValueError("contour z must be a 2D array with shape (ny >= 2, nx >= 2)")
        ny, nx = arr.shape
        if x_m is not None and len(x_m) != nx:
            raise ValueError(f"x length ({len(x_m)}) must match z column count ({nx})")
        if y_m is not None and len(y_m) != ny:
            raise ValueError(f"y length ({len(y_m)}) must match z row count ({ny})")

        color_seq: list[Color] | None = None
        eff_color = color
        if colors is not None:
            if isinstance(colors, str):
                eff_color = colors
            else:
                color_seq = list(colors)
                if not color_seq:
                    raise ValueError("colors sequence for addContour must not be empty")

        stops = _resolve_colormap(cmap)
        levels_arg: Any = int(levels) if isinstance(levels, (int, np.integer)) else [float(v) for v in levels]
        tip_spec = self._materializeTooltipSeq(tooltip)

        xb = self._makeXBounds(x_m, exact=True) if x_m is not None else (
            (0.0, float(nx - 1), True) if (self._auto_x and not self._data_x_bounds and self.xscale != "log") else None
        )
        yb = self._makeYBounds(y_m, exact=True) if y_m is not None else (
            (0.0, float(ny - 1), False, True) if (self._auto_y and not self._data_y_bounds and self.yscale != "log") else None
        )
        if self._beginPlotOp(
            "addContour",
            (arr, x_m, y_m),
            {
                "levels": levels_arg,
                "filled": filled,
                "cmap": cmap,
                "color": eff_color,
                "colors": color_seq,
                "vmin": vmin,
                "vmax": vmax,
                "colorbar": colorbar,
                "colorbar_label": colorbar_label,
                "colorbar_width": colorbar_width,
                "colorbar_pad": colorbar_pad,
                "thickness": thickness,
                "dashed": dashed,
                "opacity": opacity,
                "inline_labels": inline_labels,
                "label_size": label_size,
                "label_fmt": label_fmt,
                "frame": frame,
                "label": label,
                "tooltip": tip_spec,
            },
            x_bounds=xb,
            y_bounds=yb,
        ):
            return

        self._internal_depth += 1
        try:
            xs = np.linspace(float(self._x), float(self.x_), nx) if x_m is None else np.asarray(x_m, dtype=float)
            ys = np.linspace(float(self._y), float(self.y_), ny) if y_m is None else np.asarray(y_m, dtype=float)

            finite = arr[np.isfinite(arr)]
            lo = float(np.min(finite)) if (vmin is None and finite.size) else float(0.0 if vmin is None else vmin)
            hi = float(np.max(finite)) if (vmax is None and finite.size) else float(1.0 if vmax is None else vmax)
            span = hi - lo
            show_cbar = bool(filled) if colorbar is None else bool(colorbar)

            if show_cbar:
                s = self.style
                probe_ticks = self._niceTicks(lo, hi, 5) or [(lo, _format_tooltip_number(lo)), (hi, _format_tooltip_number(hi))]
                max_lbl_w = max((text_width(lbl, s.tick_size, self.default_font) for _, lbl in probe_ticks), default=0.0)
                lbl_h = self._blockSize(colorbar_label, s.label_size)[1] if colorbar_label else 0.0
                lbl_extra = (lbl_h + s.label_pad * s.label_size) if colorbar_label else 0.0
                extra_right = getattr(self, "_extra_margins", (0, 0, 0, 0))[2]
                needed_right = float(colorbar_pad) + float(colorbar_width) + 5.0 + s.tick_pad * s.tick_size + max_lbl_w + lbl_extra + s.outer_pad + extra_right
                if self._canAdjustAutoLayout():
                    self._expandAutoLayout(needed_right=needed_right)
                elif len(self.contents) == 0 and needed_right > self.m_x and self.O_x + 40.0 < self.width - needed_right:
                    self.m_x = needed_right

            lvls = auto_contour_levels(lo, hi, levels_arg)
            sid = self._nextSeriesId()
            alpha_attr = "" if opacity == 1 else f' opacity="{opacity}"'
            tips_active = tip_spec is not False and (tip_spec is not None or self.tooltips)

            if filled:
                bounds = [min(lo, lvls[0])]
                for v in lvls:
                    if v > bounds[-1] + 1e-12 * max(1.0, abs(span)):
                        bounds.append(v)
                top_b = max(hi, lvls[-1])
                if top_b > bounds[-1] + 1e-12 * max(1.0, abs(span)):
                    bounds.append(top_b)
                if len(bounds) < 2:
                    bounds = [lo, hi if hi > lo else lo + 1.0]
                band_pairs = list(zip(bounds[:-1], bounds[1:]))
                band_polys = marching_squares_bands(xs, ys, arr, band_pairs)

                for b_idx, ((b_lo, b_hi), polys) in enumerate(zip(band_pairs, band_polys)):
                    if not polys:
                        continue
                    b_mid = 0.5 * (b_lo + b_hi)
                    t = 0.5 if abs(span) < 1e-12 else max(0.0, min(1.0, (b_mid - lo) / span))
                    fill_hex = color_seq[b_idx % len(color_seq)] if color_seq is not None else _sample_colormap(stops, t)[0]
                    subpaths: list[str] = []
                    for poly in polys:
                        c_pts = [self.mapToCanvas(px, py) for px, py in poly]
                        coords = " L ".join(f"{cx:.2f} {cy:.2f}" for cx, cy in c_pts)
                        subpaths.append(f"M {coords} Z")
                    d_str = " ".join(subpaths)
                    tip_attrs = ""
                    if tips_active:
                        lo_s = _apply_tick_format(b_lo, label_fmt) if label_fmt is not None else _format_tooltip_number(b_lo)
                        hi_s = _apply_tick_format(b_hi, label_fmt) if label_fmt is not None else _format_tooltip_number(b_hi)
                        info = {"band": b_idx, "low": b_lo, "high": b_hi, "mid": b_mid, "level": b_mid}
                        hdr, body = self._resolveItemTooltip(tip_spec, b_idx, info, label, f"level: {lo_s} \u2013 {hi_s}")
                        if body:
                            tip_attrs = _tooltip_attrs(body, header=hdr, color=fill_hex, cls="sf-mark sf-contour-band", series_id=sid)
                    if not tip_attrs:
                        tip_attrs = f' class="sf-contour-band" data-sf-s="{sid}"'
                    self.contents.append(
                        f'<path d="{d_str}" fill="{fill_hex}" stroke="{fill_hex}" stroke-width="0.45" '
                        f'stroke-linejoin="round"{alpha_attr}{tip_attrs}/>'
                    )
            else:
                level_lines = marching_squares_lines(xs, ys, arr, lvls)
                lbl_sz = float(0.84 * self.style.tick_size if label_size is None else label_size)
                font_esc = xml_escape(get_font(self.default_font).css_family(), {'"': "&quot;"})
                halo_col = self.background if (self.background and self.background != "none") else "#ffffff"
                placed_lbls: list[tuple[float, float]] = []
                if inline_labels:
                    self.used_fonts.add(self.default_font)

                for l_idx, (lvl, polylines) in enumerate(zip(lvls, level_lines)):
                    if not polylines:
                        continue
                    t = 0.5 if abs(span) < 1e-12 else max(0.0, min(1.0, (lvl - lo) / span))
                    if color_seq is not None:
                        l_col = color_seq[l_idx % len(color_seq)]
                    elif eff_color is not None:
                        l_col = eff_color
                    else:
                        l_col = _sample_colormap(stops, t)[0]
                    if dashed == "negative":
                        dash_attr = ' stroke-dasharray="5,3.5"' if lvl < -1e-12 else ""
                    elif isinstance(dashed, str) and dashed:
                        dash_attr = f' stroke-dasharray="{xml_escape(dashed)}"'
                    elif dashed:
                        dash_attr = ' stroke-dasharray="6,4"'
                    else:
                        dash_attr = ""

                    mapped_chains: list[list[Point]] = []
                    subpaths = []
                    for chain in polylines:
                        if len(chain) < 2:
                            continue
                        c_chain = [self.mapToCanvas(px, py) for px, py in chain]
                        mapped_chains.append(c_chain)
                        subpaths.append("M " + " L ".join(f"{cx:.2f} {cy:.2f}" for cx, cy in c_chain))
                        for (ax_c, ay_c), (bx_c, by_c) in zip(c_chain[:-1], c_chain[1:]):
                            self._recordObstacleSeg(ax_c, ay_c, bx_c, by_c, float(thickness) / 2.0)
                    if not subpaths:
                        continue

                    lvl_str = _apply_tick_format(lvl, label_fmt) if label_fmt is not None else _format_tooltip_number(lvl)
                    tip_attrs = ""
                    if tips_active:
                        info = {"i": l_idx, "level": lvl, "value": lvl}
                        hdr, body = self._resolveItemTooltip(tip_spec, l_idx, info, label, f"level: {lvl_str}")
                        if body:
                            tip_attrs = _tooltip_attrs(body, header=hdr, color=l_col, cls="sf-mark sf-contour-line", series_id=sid)
                    if not tip_attrs:
                        tip_attrs = f' class="sf-contour-line" data-sf-s="{sid}"'

                    self.contents.append(
                        f'<path d="{" ".join(subpaths)}" fill="none" stroke="{l_col}" stroke-width="{thickness}" '
                        f'stroke-linecap="round" stroke-linejoin="round"{dash_attr}{alpha_attr}{tip_attrs}/>'
                    )

                    if inline_labels and mapped_chains:
                        lw_txt = text_width(lvl_str, lbl_sz, self.default_font)
                        # Pick longest polyline and choose an interior segment away from prior labels
                        best_pos: tuple[float, float, float] | None = None
                        best_score = -1e9
                        for c_chain in mapped_chains:
                            seg_lens = [
                                float(math.hypot(b[0] - a[0], b[1] - a[1]))
                                for a, b in zip(c_chain[:-1], c_chain[1:])
                            ]
                            tot_len = sum(seg_lens)
                            if tot_len < max(2.2 * lw_txt, 26.0):
                                continue
                            cum = 0.0
                            for s_k, slen in enumerate(seg_lens):
                                mid_s = cum + 0.5 * slen
                                cum += slen
                                frac_s = mid_s / tot_len
                                if frac_s < 0.18 or frac_s > 0.82 or slen < 1.5:
                                    continue
                                mx_p = 0.5 * (float(c_chain[s_k][0]) + float(c_chain[s_k + 1][0]))
                                my_p = 0.5 * (float(c_chain[s_k][1]) + float(c_chain[s_k + 1][1]))
                                min_d = min(
                                    (math.hypot(mx_p - px, my_p - py) for px, py in placed_lbls),
                                    default=120.0,
                                )
                                ang = math.degrees(
                                    math.atan2(
                                        float(c_chain[s_k + 1][1]) - float(c_chain[s_k][1]),
                                        float(c_chain[s_k + 1][0]) - float(c_chain[s_k][0]),
                                    )
                                )
                                if ang > 90.0:
                                    ang -= 180.0
                                elif ang < -90.0:
                                    ang += 180.0
                                # Prefer gentle angles, central arc fraction, and clearance from earlier labels
                                sc = min(min_d, 80.0) - 24.0 * abs(frac_s - 0.5) - 0.18 * abs(ang) + 0.05 * tot_len
                                if min_d >= max(24.0, 0.85 * lw_txt) and sc > best_score:
                                    best_score = sc
                                    best_pos = (mx_p, my_p, ang)
                        if best_pos is not None:
                            lx_c, ly_c, l_ang = best_pos
                            placed_lbls.append((lx_c, ly_c))
                            rot_tf = f' transform="rotate({l_ang:.2f} {lx_c:.2f} {ly_c:.2f})"' if abs(l_ang) > 0.5 else ""
                            lc_norm = str(l_col).strip().lower()
                            is_light_lbl = lc_norm in (
                                "white", "snow", "ivory", "whitesmoke", "aliceblue", "ghostwhite", "yellow", "lightyellow"
                            )
                            if not is_light_lbl:
                                try:
                                    r_l, g_l, b_l = _parse_rgb_stop(lc_norm)
                                    is_light_lbl = (0.2126 * r_l + 0.7152 * g_l + 0.0722 * b_l) / 255.0 > 0.58
                                except ValueError:
                                    is_light_lbl = False
                            if is_light_lbl:
                                eff_halo = "#0f172a"
                            else:
                                bg_is_light = True
                                if halo_col and str(halo_col).strip().lower() not in ("white", "#fff", "#ffffff"):
                                    try:
                                        rb, gb, bb = _parse_rgb_stop(str(halo_col).strip().lower())
                                        bg_is_light = (0.2126 * rb + 0.7152 * gb + 0.0722 * bb) / 255.0 > 0.45
                                    except ValueError:
                                        bg_is_light = True
                                eff_halo = halo_col if bg_is_light else "#ffffff"
                            halo_w = max(2.0, min(2.8, 0.22 * lbl_sz))
                            self.contents.append(
                                f'<text x="{lx_c:.2f}" y="{ly_c:.2f}"{rot_tf} fill="{l_col}" '
                                f'stroke="{eff_halo}" stroke-width="{halo_w:.2f}" stroke-opacity="0.84" '
                                f'stroke-linejoin="round" stroke-linecap="round" paint-order="stroke" '
                                f'style="paint-order:stroke fill" '
                                f'font-family="{font_esc}" font-size="{lbl_sz:.2f}" font-weight="600" '
                                f'text-anchor="middle" dominant-baseline="middle" pointer-events="none" '
                                f'data-sf-s="{sid}">{xml_escape(lvl_str)}</text>'
                            )

            if frame:
                (fx0, fy0) = self.mapToCanvas(float(xs[0]), float(ys[0]))
                (fx1, fy1) = self.mapToCanvas(float(xs[-1]), float(ys[-1]))
                self.addRectangle(
                    abs(fy1 - fy0),
                    abs(fx1 - fx0),
                    min(fx0, fx1),
                    min(fy0, fy1),
                    color="none",
                    border=self.style.ink_color,
                    thickness=1.2,
                )

            if show_cbar:
                self._drawColorbar(
                    stops,
                    lo,
                    hi,
                    label=colorbar_label,
                    bar_width=colorbar_width,
                    pad=colorbar_pad,
                    reserve_margin=False,
                )

            if label is not None:
                rep_col = eff_color if (not filled and eff_color is not None) else (color_seq[0] if color_seq is not None else _sample_colormap(stops, 0.6)[0])
                if filled:
                    self.legend_items.append((label, {"type": "bar", "marker_type": "square", "marker_scale": 1, "color": rep_col, "sid": sid}))
                else:
                    self.legend_items.append((label, {"type": "plot", "color": rep_col, "thickness": thickness, "opacity": opacity, "dashed": bool(dashed and dashed != "negative"), "sid": sid}))
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addHistogram(
        self,
        data: Iterable[Number],
        *,
        bins: int | str | Sequence[Number] = "auto",
        range: tuple[Number, Number] | None = None,
        density: bool = False,
        cumulative: bool = False,
        histtype: Literal["bar", "stepfilled", "step"] = "bar",
        kde: bool = False,
        kde_bandwidth: Literal["scott", "silverman"] | float = "scott",
        kde_color: Color | None = None,
        kde_thickness: Number = 2.2,
        color: Color | None = None,
        opacity: Number = 0.76,
        border: Color | None = "#ffffff",
        thickness: Number = 1.2,
        corner_radius: Number = 1.5,
        label: str | None = None,
        kde_label: str | None = None,
        tooltip: TooltipSpec = None,
    ) -> None:
        """Draw a 1D histogram (``bar``, ``stepfilled``, or ``step``) with an optional Gaussian KDE overlay.

        ``bins`` accepts ``"auto"`` (default Freedman-Diaconis / Sturges),
        ``"fd"``, ``"sturges"``, ``"scott"``, ``"sqrt"``, a positive bin count,
        or explicit bin edges. When ``kde=True``, a pure-NumPy Gaussian kernel
        density curve is overlaid automatically—scaled to probability density
        when ``density=True`` or bin-scaled sample counts when ``density=False``.
        """
        if histtype not in ("bar", "stepfilled", "step"):
            raise ValueError(f"invalid histtype {histtype!r}; choose 'bar', 'stepfilled' or 'step'")
        arr = np.asarray(list(data), dtype=float).ravel()
        arr = arr[np.isfinite(arr)]
        if self.xscale == "log":
            arr = arr[arr > 0.0]
        if arr.size == 0:
            raise ValueError("addHistogram requires at least one finite sample")

        bins_arg: Any = list(bins) if (isinstance(bins, Sequence) and not isinstance(bins, (str, bytes))) else bins
        rng_arg = None if range is None else (float(range[0]), float(range[1]))
        if self.xscale == "log" and isinstance(bins_arg, (int, str)):
            lo_v = max(float(np.min(arr)), 1e-300) if rng_arg is None else max(float(rng_arg[0]), 1e-300)
            hi_v = float(np.max(arr)) if rng_arg is None else float(rng_arg[1])
            if hi_v <= lo_v:
                hi_v = lo_v * self.xbase
            nb = int(bins_arg) if isinstance(bins_arg, int) else max(8, min(40, int(round(2.0 * (arr.size ** (1.0 / 3.0))))))
            edges_arr = np.geomspace(lo_v, hi_v, max(2, nb) + 1)
            raw_counts, edges = np.histogram(arr, bins=edges_arr)
        else:
            raw_counts, edges = np.histogram(arr, bins=bins_arg, range=rng_arg)

        widths = np.diff(edges)
        n_tot = float(arr.size)
        if cumulative:
            cum_counts = np.cumsum(raw_counts).astype(float)
            heights = (cum_counts / n_tot) if density else cum_counts
        elif density:
            heights = raw_counts.astype(float) / np.maximum(n_tot * widths, 1e-300)
        else:
            heights = raw_counts.astype(float)

        kde_xs: np.ndarray | None = None
        kde_ys: np.ndarray | None = None
        if kde and arr.size >= 2 and not cumulative:
            kx, ky, _ = gaussian_kde_1d(arr, bandwidth=kde_bandwidth, cut=0.5)
            if self.xscale == "log":
                pos_mask = kx > 0.0
                kx, ky = kx[pos_mask], ky[pos_mask]
            scale_fac = 1.0 if density else (n_tot * float(np.mean(widths)))
            kde_xs = kx
            kde_ys = ky * scale_fac

        x_ext = [float(edges[0]), float(edges[-1])]
        if kde_xs is not None and kde_xs.size:
            x_ext.extend((float(np.min(kde_xs)), float(np.max(kde_xs))))
        y_ext = [float(v) for v in heights if np.isfinite(float(v)) and (self.yscale != "log" or float(v) > 0.0)]
        if kde_ys is not None and kde_ys.size:
            y_ext.extend(float(v) for v in kde_ys if np.isfinite(float(v)) and (self.yscale != "log" or float(v) > 0.0))

        tip_spec = self._materializeTooltipSeq(tooltip)
        xb = self._makeXBounds(x_ext)
        yb = self._makeYBounds(y_ext if y_ext else [1.0], include_zero=True)
        if self._beginPlotOp(
            "addHistogram",
            (arr.tolist(),),
            {
                "bins": bins_arg,
                "range": rng_arg,
                "density": density,
                "cumulative": cumulative,
                "histtype": histtype,
                "kde": kde,
                "kde_bandwidth": kde_bandwidth,
                "kde_color": kde_color,
                "kde_thickness": kde_thickness,
                "color": color,
                "opacity": opacity,
                "border": border,
                "thickness": thickness,
                "corner_radius": corner_radius,
                "label": label,
                "kde_label": kde_label,
                "tooltip": tip_spec,
            },
            x_bounds=xb,
            y_bounds=yb,
        ):
            return

        self._internal_depth += 1
        try:
            col = self.nextColor() if color is None else color
            sid = self._nextSeriesId()
            base_y = min(float(self._y), float(self.y_)) if self.yscale == "log" else (
                0.0 if (min(float(self._y), float(self.y_)) <= 0.0 <= max(float(self._y), float(self.y_))) else float(self._y)
            )
            (_, cy_base) = self.mapToCanvas(float(edges[0]), base_y)
            tips_active = tip_spec is not False and (tip_spec is not None or self.tooltips)

            if histtype == "bar":
                stroke_c = "none" if border is None else border
                for i, h_raw in enumerate(heights):
                    h_val = float(h_raw)
                    cnt_i = int(raw_counts[i])
                    if self.yscale == "log" and h_val <= 0.0:
                        continue
                    e0, e1 = float(edges[i]), float(edges[i + 1])
                    (cx0, _) = self.mapToCanvas(e0, base_y)
                    (cx1, cy_top) = self.mapToCanvas(e1, max(h_val, base_y) if self.yscale == "log" else h_val)
                    rx_left = min(cx0, cx1)
                    rw = max(0.5, abs(cx1 - cx0))
                    ry_top = min(cy_base, cy_top)
                    rh = abs(cy_base - cy_top)
                    self.addRectangle(
                        height=rh,
                        width=rw,
                        x=rx_left,
                        y=ry_top,
                        color=col,
                        border=stroke_c,
                        thickness=thickness,
                        opacity=opacity,
                        corner_radius=corner_radius,
                    )
                    self._recordObstacleRect(rx_left, ry_top, rx_left + rw, ry_top + rh)
                    if tips_active:
                        b0_s = self._formatAxisValue("x", e0)
                        b1_s = self._formatAxisValue("x", e1)
                        br_r = "]" if i == len(heights) - 1 else ")"
                        pct = (cnt_i / n_tot * 100.0) if n_tot > 0 else 0.0
                        info = {
                            "i": i,
                            "bin_left": e0,
                            "bin_right": e1,
                            "count": cnt_i,
                            "height": h_val,
                            "pct": pct,
                        }
                        metric_line = (
                            f"density: {_format_tooltip_number(h_val)}\ncount: {cnt_i} ({pct:.1f}%)"
                            if density
                            else f"count: {_format_tooltip_number(h_val)} ({pct:.1f}%)"
                        )
                        hdr, body = self._resolveItemTooltip(
                            tip_spec, i, info, label, f"bin: [{b0_s}, {b1_s}{br_r}\n{metric_line}"
                        )
                        if body:
                            self._tagLast(body, header=hdr, color=col, cls="sf-mark", series_id=sid, xy=(float(rx_left + rw / 2.0), float(ry_top)))
                        else:
                            self._tagAttrLast(f' data-sf-s="{sid}"')
                    else:
                        self._tagAttrLast(f' data-sf-s="{sid}"')
            else:
                step_pts: list[Point] = [(self.mapToCanvas(float(edges[0]), base_y))]
                for i, h_val in enumerate(heights):
                    eff_h = max(float(h_val), base_y) if self.yscale == "log" else float(h_val)
                    e0, e1 = float(edges[i]), float(edges[i + 1])
                    p_l = self.mapToCanvas(e0, eff_h)
                    p_r = self.mapToCanvas(e1, eff_h)
                    step_pts.append(p_l)
                    step_pts.append(p_r)
                    if histtype == "stepfilled" and abs(float(p_l[1]) - float(cy_base)) > 0.5:
                        self._recordObstacleRect(min(p_l[0], p_r[0]), min(cy_base, p_l[1]), max(p_l[0], p_r[0]), max(cy_base, p_l[1]))
                step_pts.append(self.mapToCanvas(float(edges[-1]), base_y))

                if histtype == "stepfilled":
                    self.addPolygon(step_pts, color=col, border="none", opacity=opacity * 0.45)
                    self._tagAttrLast(f' data-sf-s="{sid}"')
                stroke_col = col if (border is None or border == "#ffffff" or histtype == "step") else border
                self.addLinePath(step_pts, color=stroke_col, thickness=max(1.6, float(thickness)), opacity=1.0 if histtype == "stepfilled" else opacity)
                self._tagAttrLast(f' data-sf-s="{sid}"')
                for (px0, py0), (px1, py1) in zip(step_pts[:-1], step_pts[1:]):
                    self._recordObstacleSeg(px0, py0, px1, py1, float(thickness) / 2.0)

            if label is not None:
                if histtype == "step":
                    self.legend_items.append((label, {"type": "plot", "color": col, "thickness": max(1.6, float(thickness)), "opacity": opacity, "dashed": False, "sid": sid}))
                else:
                    self.legend_items.append((label, {"type": "bar", "marker_type": "square", "marker_scale": 1, "color": col, "sid": sid}))

            if kde_xs is not None and kde_ys is not None and kde_xs.size >= 2:
                k_col = col if kde_color is None else kde_color
                k_lbl = kde_label if kde_label is not None else (f"{label} (KDE)" if (label and kde_color is not None) else None)
                prev_sid = self._active_series_id
                if k_lbl is None:
                    self._active_series_id = sid
                try:
                    self.addPlot(kde_xs.tolist(), kde_ys.tolist(), color=k_col, thickness=kde_thickness, label=k_lbl, tooltip=False)
                finally:
                    self._active_series_id = prev_sid
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addEcdf(
        self,
        data: Iterable[Number],
        *,
        complementary: bool = False,
        color: Color | None = None,
        thickness: Number = 2.2,
        dashed: bool | str = False,
        opacity: Number = 1.0,
        pad_ends: bool = True,
        label: str | None = None,
        tooltip: TooltipSpec = None,
    ) -> None:
        """Draw an exact empirical cumulative distribution step curve ``F_n(x)`` (or survival ``1 - F_n(x)`` when ``complementary=True``)."""
        arr = np.asarray(list(data), dtype=float).ravel()
        arr = arr[np.isfinite(arr)]
        if self.xscale == "log":
            arr = arr[arr > 0.0]
        if arr.size == 0:
            raise ValueError("addEcdf requires at least one finite sample")
        arr.sort()
        ux, counts = np.unique(arr, return_counts=True)
        cum = np.cumsum(counts).astype(float) / float(arr.size)
        ys_step = (1.0 - cum + counts.astype(float) / float(arr.size)) if complementary else cum
        if complementary:
            # Exact right-continuous survival P(X > x) = 1 - F_n(x)
            surv = 1.0 - cum
            xs_pts = [float(v) for v in ux]
            ys_pts = [float(v) for v in surv]
            if pad_ends and self.yscale != "log":
                span_x = float(ux[-1] - ux[0]) or max(1.0, abs(float(ux[0])) * 0.1)
                if self.xscale != "log":
                    xs_pts = [float(ux[0]) - 0.04 * span_x, *xs_pts]
                    ys_pts = [1.0, *ys_pts]
            if self.yscale == "log":
                pairs = [(xv, yv) for xv, yv in zip(xs_pts, ys_pts) if yv > 0.0]
                if not pairs:
                    pairs = [(float(ux[0]), 1.0 / float(arr.size))]
                xs_pts = [p[0] for p in pairs]
                ys_pts = [p[1] for p in pairs]
        else:
            xs_pts = [float(v) for v in ux]
            ys_pts = [float(v) for v in ys_step]
            if pad_ends and self.xscale != "log" and self.yscale != "log":
                span_x = float(ux[-1] - ux[0]) or max(1.0, abs(float(ux[0])) * 0.1)
                xs_pts = [float(ux[0]) - 0.04 * span_x, *xs_pts, float(ux[-1]) + 0.04 * span_x]
                ys_pts = [0.0, *ys_pts, 1.0]

        tip_spec = self._materializeTooltipSeq(tooltip)
        xb = self._makeXBounds(xs_pts)
        yb = self._makeYBounds(ys_pts, include_zero=(not complementary and self.yscale != "log"))
        if self._beginPlotOp(
            "addEcdf",
            (arr.tolist(),),
            {
                "complementary": complementary,
                "color": color,
                "thickness": thickness,
                "dashed": dashed,
                "opacity": opacity,
                "pad_ends": pad_ends,
                "label": label,
                "tooltip": tip_spec,
            },
            x_bounds=xb,
            y_bounds=yb,
        ):
            return

        self._internal_depth += 1
        try:
            self.addPlot(
                xs_pts,
                ys_pts,
                color=color,
                thickness=thickness,
                dashed=dashed,
                opacity=opacity,
                step="post",
                label=label,
                tooltip=tip_spec,
            )
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def addViolinPlot(
        self,
        data: Sequence[Sequence[Number]],
        positions: Sequence[Number] | None = None,
        *,
        violin_width: Number | Literal["auto"] = "auto",
        side: Literal["both", "left", "right"] = "both",
        bandwidth: Literal["scott", "silverman"] | float = "scott",
        cut: Number = 0.0,
        grid_size: int = 96,
        color: Color | Sequence[Color] | None = None,
        border: Color | None = None,
        thickness: Number = 1.5,
        opacity: Number = 0.72,
        show_box: bool = True,
        show_median: bool = True,
        show_means: bool = False,
        show_points: bool = False,
        jitter: Number = 0.22,
        point_scale: Number = 0.48,
        labels: Sequence[str] | None = None,
        x_rotation: Number | Literal["auto"] = "auto",
        grid: bool = False,
        label: str | None = None,
        tooltip: TooltipSpec = None,
    ) -> None:
        """Draw kernel-density violin distributions at ``positions`` along the x axis.

        Uses a pure-NumPy Gaussian KDE with automatic ``violin_width="auto"``
        sizing. ``side="both"`` draws classic symmetric violins, while
        ``"left"`` / ``"right"`` draw half-violins (pairable with
        ``show_points=True`` for raincloud-style plots). ``show_box=True`` draws
        a compact inner Tukey whisker spine, IQR capsule, and white median dot.
        Pass ``color="cycle"`` for one palette color per violin and
        ``labels=[...]`` for auto-rotating categorical x-ticks.
        """
        if side not in ("both", "left", "right"):
            raise ValueError(f"invalid side {side!r}; choose 'both', 'left' or 'right'")
        samples_list: list[np.ndarray] = []
        for s_in in data:
            arr = np.asarray(list(s_in), dtype=float).ravel()
            arr = arr[np.isfinite(arr)]
            if self.yscale == "log":
                arr = arr[arr > 0.0]
            if arr.size == 0:
                raise ValueError("each sample in addViolinPlot must contain at least one finite value")
            samples_list.append(arr)
        n = len(samples_list)
        if n == 0:
            return

        if positions is None:
            if self._auto_x:
                pos_list = [float(i + 1) for i in range(n)]
            elif self._x <= 0 and abs(self.x_ - n) < 1e-9:
                pos_list = [i + 0.5 for i in range(n)]
            elif self._x > 0:
                pos_list = [float(i + 1) for i in range(n)]
            else:
                pos_list = [float(i) for i in range(n)]
        else:
            pos_list = [float(p) for p in positions]
            if len(pos_list) != n:
                raise ValueError(f"positions length ({len(pos_list)}) must match sample count ({n})")

        profiles: list[tuple[np.ndarray, np.ndarray, float, float, float, float, float, float, float, float]] = []
        y_ext: list[float] = []
        for arr in samples_list:
            q1, med, q3 = (float(v) for v in np.percentile(arr, [25, 50, 75]))
            iqr = q3 - q1
            lo_f, hi_f = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            inside = arr[(arr >= lo_f) & (arr <= hi_f)]
            wlo = float(np.min(inside)) if inside.size else q1
            whi = float(np.max(inside)) if inside.size else q3
            mean_v = float(np.mean(arr))
            min_v, max_v = float(np.min(arr)), float(np.max(arr))
            if self.yscale == "log":
                log_arr = np.log10(arr)
                g_log, dens_log, _ = gaussian_kde_1d(log_arr, bandwidth=bandwidth, cut=float(cut), grid_size=grid_size)
                grid_y = 10.0 ** g_log
                dens = dens_log
            else:
                grid_y, dens, _ = gaussian_kde_1d(arr, bandwidth=bandwidth, cut=float(cut), grid_size=grid_size)
            profiles.append((grid_y, dens, q1, med, q3, wlo, whi, mean_v, min_v, max_v))
            y_ext.extend((float(grid_y[0]), float(grid_y[-1]), min_v, max_v))

        tip_spec = self._materializeTooltipSeq(tooltip)
        labels_arg = None if labels is None else list(labels)
        xb = self._makeXBounds(pos_list, bar_pad=True)
        yb = self._makeYBounds(y_ext, include_zero=False)
        if self._beginPlotOp(
            "addViolinPlot",
            ([a.tolist() for a in samples_list], pos_list),
            {
                "violin_width": violin_width,
                "side": side,
                "bandwidth": bandwidth,
                "cut": cut,
                "grid_size": grid_size,
                "color": color,
                "border": border,
                "thickness": thickness,
                "opacity": opacity,
                "show_box": show_box,
                "show_median": show_median,
                "show_means": show_means,
                "show_points": show_points,
                "jitter": jitter,
                "point_scale": point_scale,
                "labels": labels_arg,
                "x_rotation": x_rotation,
                "grid": grid,
                "label": label,
                "tooltip": tip_spec,
            },
            x_bounds=xb,
            y_bounds=yb,
        ):
            return

        self._internal_depth += 1
        try:
            is_auto_vw = self._isAutoSizeSpec(violin_width)
            eff_vw = self._resolveAutoBarWidth(pos_list, frac=0.66, max_px=72.0, min_px=10.0) if is_auto_vw else float(violin_width)  # type: ignore[arg-type]
            half_w = eff_vw / 2.0

            if color is None:
                base_color = self.nextColor()
                v_colors = [base_color] * n
            elif isinstance(color, str):
                if color == "cycle":
                    v_colors = [self.nextColor() for _ in range(n)]
                else:
                    v_colors = [color] * n
            else:
                c_seq = list(color)
                if not c_seq:
                    raise ValueError("color sequence for addViolinPlot must not be empty")
                v_colors = [c_seq[i % len(c_seq)] for i in range(n)]

            ticks_drawn = False
            if labels_arg is not None and self._canAdjustAutoLayout():
                self.addTicksX(list(zip(pos_list, labels_arg)), rotation=x_rotation, grid=grid)
                ticks_drawn = True

            sid = self._nextSeriesId()
            tips_active = tip_spec is not False and (tip_spec is not None or self.tooltips)

            for i, (arr, (grid_y, dens, q1, med, q3, wlo, whi, mean_v, min_v, max_v), x_pos) in enumerate(
                zip(samples_list, profiles, pos_list)
            ):
                v_col = v_colors[i]
                edge_col = v_col if border is None else border
                d_max = float(np.max(dens)) if dens.size else 1.0
                norm_d = (dens / d_max) if d_max > 1e-15 else np.zeros_like(dens)

                (cx, _) = self.mapToCanvas(x_pos, med)
                cys = [float(self.mapToCanvas(x_pos, float(yv))[1]) for yv in grid_y]
                dxs = [float(nd) * half_w for nd in norm_d]

                if side == "both":
                    right_side = [(cx + dx, cy) for dx, cy in zip(dxs, cys)]
                    left_side = [(cx - dx, cy) for dx, cy in zip(reversed(dxs), reversed(cys))]
                    poly_pts = right_side + left_side
                elif side == "right":
                    poly_pts = [(cx, cys[0])] + [(cx + dx, cy) for dx, cy in zip(dxs, cys)] + [(cx, cys[-1])]
                else:
                    poly_pts = [(cx, cys[0])] + [(cx - dx, cy) for dx, cy in zip(dxs, cys)] + [(cx, cys[-1])]

                before_v = len(self.contents)
                self.addPolygon(poly_pts, color=v_col, border=edge_col, thickness=thickness, opacity=opacity)
                self._recordObstacleRect(
                    cx - (half_w if side != "right" else 0.0),
                    min(cys),
                    cx + (half_w if side != "left" else 0.0),
                    max(cys),
                )

                spine_col = "#1e293b" if (border is None or border == "none") else border
                box_shift = 0.0 if side == "both" else (0.16 * half_w if side == "right" else -0.16 * half_w)
                bx_c = cx + box_shift
                if show_box:
                    (_, cy_wlo) = self.mapToCanvas(x_pos, wlo)
                    (_, cy_whi) = self.mapToCanvas(x_pos, whi)
                    (_, cy_q1) = self.mapToCanvas(x_pos, q1)
                    (_, cy_q3) = self.mapToCanvas(x_pos, q3)
                    iqr_w = max(4.0, min(8.5, 0.16 * eff_vw))
                    self.addLine(bx_c, cy_wlo, bx_c, cy_whi, color=spine_col, thickness=1.35)
                    self.addRectangle(
                        height=max(1.5, abs(cy_q1 - cy_q3)),
                        width=iqr_w,
                        x=bx_c - iqr_w / 2.0,
                        y=min(cy_q1, cy_q3),
                        color=spine_col,
                        border=spine_col,
                        thickness=0.8,
                        corner_radius=iqr_w / 2.0,
                    )
                if show_median:
                    (_, cy_med) = self.mapToCanvas(x_pos, med)
                    dot_r = max(2.2, min(3.6, 0.065 * eff_vw))
                    self.addCircle(bx_c, cy_med, dot_r, color="#ffffff", border=spine_col, thickness=1.2)
                if show_means:
                    (_, cy_mean) = self.mapToCanvas(x_pos, mean_v)
                    m_r = max(2.4, min(3.8, 0.07 * eff_vw))
                    self.addPolygon(
                        [(bx_c, cy_mean - m_r), (bx_c + m_r, cy_mean), (bx_c, cy_mean + m_r), (bx_c - m_r, cy_mean)],
                        color="#fbbf24",
                        border=spine_col,
                        thickness=1.0,
                    )

                v_elems = "".join(str(x_el) for x_el in self.contents[before_v:])
                del self.contents[before_v:]

                has_lbl = labels_arg is not None and i < len(labels_arg)
                v_name = str(labels_arg[i]) if has_lbl else self._formatAxisValue("x", x_pos)
                tip_attrs = ""
                if tips_active:
                    def_hdr = f"{label} \u00b7 {v_name}" if (label and has_lbl) else (v_name if has_lbl else (label or f"x = {v_name}"))
                    lines_tip = [
                        f"median: {_format_tooltip_number(med)}",
                        f"Q1 \u2013 Q3: {_format_tooltip_number(q1)} \u2013 {_format_tooltip_number(q3)}",
                        f"min \u2013 max: {_format_tooltip_number(min_v)} \u2013 {_format_tooltip_number(max_v)}",
                        f"n: {int(arr.size)}",
                    ]
                    if show_means:
                        lines_tip.insert(2, f"mean: {_format_tooltip_number(mean_v)}")
                    info = {
                        "i": i,
                        "x": x_pos,
                        "label": v_name,
                        "q1": q1,
                        "median": med,
                        "q3": q3,
                        "whislo": wlo,
                        "whishi": whi,
                        "mean": mean_v,
                        "min": min_v,
                        "max": max_v,
                        "n": int(arr.size),
                    }
                    hdr, body = self._resolveItemTooltip(tip_spec, i, info, def_hdr, "\n".join(lines_tip))
                    if body:
                        (_, cy_med_xy) = self.mapToCanvas(x_pos, med)
                        tip_attrs = _tooltip_attrs(body, header=hdr, color=v_col, cls="sf-mark", series_id=sid, xy=(float(cx), float(cy_med_xy)))
                if not tip_attrs:
                    tip_attrs = f' data-sf-s="{sid}"'
                self.contents.append(f"<g{tip_attrs}>{v_elems}</g>")

                if show_points:
                    # Deterministic golden-ratio quasi-random horizontal jitter for clean raincloud/strip points
                    j_max = float(jitter) * half_w
                    phi = 0.6180339887498949
                    for p_idx, pv in enumerate(arr):
                        u_j = ((p_idx * phi + 0.37 * (i + 1)) % 1.0)
                        if side == "left":
                            jx = cx + 0.14 * half_w + u_j * max(4.0, j_max)
                        elif side == "right":
                            jx = cx - 0.14 * half_w - u_j * max(4.0, j_max)
                        else:
                            jx = cx + (2.0 * u_j - 1.0) * j_max
                        (_, py_c) = self.mapToCanvas(x_pos, float(pv))
                        r_pt = 5.0 * float(point_scale)
                        self.addCircle(jx, py_c, r_pt, color=v_col, border="#ffffff", thickness=0.7, opacity=0.78)
                        self._recordObstacleCircle(jx, py_c, r_pt)
                        self._tagAttrLast(f' data-sf-s="{sid}"')

            if labels_arg is not None and not ticks_drawn:
                self.addTicksX(list(zip(pos_list, labels_arg)), rotation=x_rotation, grid=grid)

            if label is not None:
                self.legend_items.append(
                    (label, {"type": "bar", "marker_type": "square", "marker_scale": 1, "color": v_colors[0], "sid": sid})
                )
        finally:
            self._internal_depth -= 1
            self._endPlotOp()
    
    @staticmethod
    def _segmentBoxClip(
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        bx0: float,
        by0: float,
        bx1: float,
        by1: float,
    ) -> float:
        """Return the positive clipped chord length of segment ``(x1, y1)-(x2, y2)`` inside ``[bx0, bx1] x [by0, by1]`` (or ``0.0`` if disjoint)."""
        dx = x2 - x1
        dy = y2 - y1
        t0, t1 = 0.0, 1.0
        for p, q in ((-dx, x1 - bx0), (dx, bx1 - x1), (-dy, y1 - by0), (dy, by1 - y1)):
            if abs(p) < 1e-12:
                if q < 0.0:
                    return 0.0
            else:
                r = q / p
                if p < 0.0:
                    if r > t1:
                        return 0.0
                    if r > t0:
                        t0 = r
                else:
                    if r < t0:
                        return 0.0
                    if r < t1:
                        t1 = r
        if t0 > t1:
            return 0.0
        seg_len = float(np.hypot(dx, dy))
        if seg_len < 1e-9:
            return 1.0 if (bx0 <= x1 <= bx1 and by0 <= y1 <= by1) else 0.0
        return max(1e-3, (t1 - t0) * seg_len)

    @staticmethod
    def _pointToSegmentDist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
        """Return the Euclidean distance from point ``(px, py)`` to segment ``(x1, y1)-(x2, y2)``."""
        dx, dy = x2 - x1, y2 - y1
        len_sq = dx * dx + dy * dy
        if len_sq < 1e-12:
            return float(np.hypot(px - x1, py - y1))
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / len_sq))
        return float(np.hypot(px - (x1 + t * dx), py - (y1 + t * dy)))

    @staticmethod
    def _pointToBoxDist(px: float, py: float, bx0: float, by0: float, bx1: float, by1: float) -> float:
        """Return the Euclidean distance from point ``(px, py)`` to axis-aligned box ``[bx0, bx1] x [by0, by1]``."""
        dx = max(bx0 - px, 0.0, px - bx1)
        dy = max(by0 - py, 0.0, py - by1)
        return float(np.hypot(dx, dy))

    @classmethod
    def _segmentBoxDist(
        cls,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        bx0: float,
        by0: float,
        bx1: float,
        by1: float,
    ) -> float:
        """Return the exact minimum Euclidean distance between segment ``(x1, y1)-(x2, y2)`` and box ``[bx0, bx1] x [by0, by1]``."""
        if cls._segmentBoxClip(x1, y1, x2, y2, bx0, by0, bx1, by1) > 0.0:
            return 0.0
        return min(
            cls._pointToBoxDist(x1, y1, bx0, by0, bx1, by1),
            cls._pointToBoxDist(x2, y2, bx0, by0, bx1, by1),
            cls._pointToSegmentDist(bx0, by0, x1, y1, x2, y2),
            cls._pointToSegmentDist(bx1, by0, x1, y1, x2, y2),
            cls._pointToSegmentDist(bx0, by1, x1, y1, x2, y2),
            cls._pointToSegmentDist(bx1, by1, x1, y1, x2, y2),
        )

    def _scoreLegendCandidate(
        self,
        bx0: float,
        by0: float,
        bx1: float,
        by1: float,
        pref_rank: int,
    ) -> tuple[int, float, int, float, int]:
        """Score a candidate legend rectangle against recorded plot obstacles (lower tuple wins)."""
        pad = 2.5
        px0, py0, px1, py1 = bx0 - pad, by0 - pad, bx1 + pad, by1 + pad
        hits = 0
        overlap = 0.0
        min_dist = float("inf")
        for obs in self._legend_obstacles:
            kind = obs[0]
            if kind == "rect":
                _, rx0, ry0, rx1, ry1 = obs
                ow = min(px1, rx1) - max(px0, rx0)
                oh = min(py1, ry1) - max(py0, ry0)
                if ow > 0.0 and oh > 0.0:
                    hits += 1
                    overlap += ow * oh
                    dist = 0.0
                else:
                    dx = max(bx0 - rx1, rx0 - bx1, 0.0)
                    dy = max(by0 - ry1, ry0 - by1, 0.0)
                    dist = float(np.hypot(dx, dy))
            elif kind == "circle":
                _, cx, cy, r = obs
                dist = max(0.0, self._pointToBoxDist(cx, cy, bx0, by0, bx1, by1) - r)
                pad_d = self._pointToBoxDist(cx, cy, px0, py0, px1, py1)
                if pad_d < r:
                    hits += 1
                    pen = r - pad_d
                    overlap += float(np.pi) * pen * min(r + pen, 2.0 * r)
            else:
                _, x1, y1, x2, y2, hw = obs
                dist = max(0.0, self._segmentBoxDist(x1, y1, x2, y2, bx0, by0, bx1, by1) - hw)
                clipped = self._segmentBoxClip(x1, y1, x2, y2, px0 - hw, py0 - hw, px1 + hw, py1 + hw)
                if clipped > 0.0:
                    hits += 1
                    overlap += clipped * max(2.0 * hw, 4.0)
            if dist < min_dist:
                min_dist = dist

        if hits == 0 and min_dist >= 14.0:
            return (0, 0.0, 0, 0.0, pref_rank)
        if hits == 0:
            return (1, 0.0, 0, -round(min_dist, 1), pref_rank)
        return (2, round(overlap, 2), hits, -round(min_dist, 1), pref_rank)

    def _computeCompassLegendPosition(self, legend_width: Number, legend_height: Number, anchor: str) -> Point:
        """Return ``(x, y)`` for one of the 8 fixed compass legend anchors inside the data rectangle."""
        (cx0, cy0) = self.mapToCanvas(self._x, self._y)
        (cx1, cy1) = self.mapToCanvas(self.x_, self.y_)
        lw = float(legend_width)
        lh = float(legend_height)
        if anchor == 'NE':
            ax = cx0 + (cx1 - cx0) * 0.95 - lw
            ay = cy0 + (cy1 - cy0) * 0.95
        elif anchor == 'N':
            ax = cx0 + (cx1 - cx0) * 0.5 - lw / 2.0
            ay = cy0 + (cy1 - cy0) * 0.95
        elif anchor == 'NW':
            ax = cx0 + (cx1 - cx0) * 0.05
            ay = cy0 + (cy1 - cy0) * 0.95
        elif anchor == 'W':
            ax = cx0 + (cx1 - cx0) * 0.05
            ay = cy0 + (cy1 - cy0) * 0.5 - lh / 2.0
        elif anchor == 'SW':
            ax = cx0 + (cx1 - cx0) * 0.05
            ay = cy0 + (cy1 - cy0) * 0.05 - lh
        elif anchor == 'S':
            ax = cx0 + (cx1 - cx0) * 0.5 - lw / 2.0
            ay = cy0 + (cy1 - cy0) * 0.05 - lh
        elif anchor == 'SE':
            ax = cx0 + (cx1 - cx0) * 0.95 - lw
            ay = cy0 + (cy1 - cy0) * 0.05 - lh
        elif anchor == 'E':
            ax = cx0 + (cx1 - cx0) * 0.95 - lw
            ay = cy0 + (cy1 - cy0) * 0.5 - lh / 2.0
        else:
            raise ValueError(
                f"invalid legend anchor: {anchor}. supported anchor types are: "
                "'auto', 'NE', 'N', 'NW', 'W', 'E', 'SW', 'S', 'SE'"
            )
        return (ax, ay)

    def _bestLegendAnchor(self, legend_width: Number, legend_height: Number, marker_scale: Number = 1) -> str:
        """Choose the compass anchor with least data overlap and best clearance (preferring ``'NE'`` when clear)."""
        candidates = ("NE", "NW", "SE", "SW", "N", "S", "E", "W")
        lw = float(legend_width)
        lh = float(legend_height)
        x_shift = _LEGEND_PAD_LEFT * float(marker_scale)
        best_anchor = "NE"
        best_score: tuple[int, float, int, float, int] | None = None
        for rank, cand in enumerate(candidates):
            cx, cy = self._computeCompassLegendPosition(lw, lh, cand)
            bx0 = float(cx) - x_shift
            by0 = float(cy)
            score = self._scoreLegendCandidate(bx0, by0, bx0 + lw, by0 + lh, rank)
            if best_score is None or score < best_score:
                best_score = score
                best_anchor = cand
        return best_anchor

    def _computeLegendPosition(
        self,
        legend_width: Number,
        legend_height: Number,
        anchor: LegendAnchor = 'auto',
        *,
        marker_scale: Number = 1,
    ) -> Point:
        """Place a legend by compass anchor (or ``'auto'`` collision-avoiding selection) inside the data rectangle."""
        resolved = self._bestLegendAnchor(legend_width, legend_height, marker_scale) if anchor == 'auto' else anchor
        pos = self._computeCompassLegendPosition(legend_width, legend_height, resolved)
        self._last_legend_anchor = resolved
        return pos

    def _reflowSlideGrid(self, new_gx0: float, new_gy0: float, new_gw: float, new_gh: float) -> None:
        """Resize a :class:`Slide`'s content grid and fitted slots in-place without changing slide dimensions."""
        gx0 = float(self._col_x[0])
        gx1 = float(self._col_x[-1] + self._col_w[-1])
        gy0 = float(self._row_y[0])
        gy1 = float(self._row_y[-1] + self._row_h[-1])
        gw = max(gx1 - gx0, 1.0)
        gh = max(gy1 - gy0, 1.0)
        sx = max(0.2, new_gw / gw)
        sy = max(0.2, new_gh / gh)

        self._col_x = [new_gx0 + (cx - gx0) * sx for cx in self._col_x]
        self._col_w = [cw * sx for cw in self._col_w]
        self._row_y = [new_gy0 + (ry - gy0) * sy for ry in self._row_y]
        self._row_h = [rh * sy for rh in self._row_h]
        self.wspace = float(self.wspace) * sx
        self.hspace = float(self.hspace) * sy

        for slot in self._slots:
            cap_strip = 0.0
            if slot.caption_spec is not None:
                c_lines, _, _, c_sz, _, _, c_gap = slot.caption_spec
                cap_strip = len(c_lines) * 1.25 * float(c_sz) + float(c_gap) + 0.25 * float(c_sz)
            old_y1 = slot.cell_y + slot.cell_h + cap_strip
            ny0 = new_gy0 + (slot.cell_y - gy0) * sy
            ny1 = new_gy0 + (old_y1 - gy0) * sy
            slot.cell_x = new_gx0 + (slot.cell_x - gx0) * sx
            slot.cell_w = max(20.0, slot.cell_w * sx)
            slot.cell_y = ny0
            slot.cell_h = max(20.0, (ny1 - ny0) - cap_strip)
            slot.fit_cell = True
        self._syncSubplotGrowth()

    def addLegend(
        self,
        anchor: LegendAnchor | None = 'auto',
        text_size: Number | None = None,
        text_color: Color | None = None,
        marker_scale: Number = 1,
        box_color: Color | None = None,
        box_border_color: Color | None = None,
        box_opacity: Number = 0.92,
        position: Point | None = None,
        *,
        columns: int | None = None,
        title: str | None = None,
        pad: Number = 12,
    ) -> None:
        """Draw a legend inside the plot or in an outside ``"right"`` / ``"bottom"`` / ``"top"`` panel.

        Entries are sorted stably by type (bar, plot, scatter). ``anchor`` accepts:

        * ``"auto"`` (default, or ``"inside"`` / ``"overlay"``): collision-avoiding
          placement overlaid inside the plot rectangle across the 8 compass candidates.
        * ``"NE"``, ``"NW"``, ``"SE"``, ``"SW"``, ``"N"``, ``"S"``, ``"E"``, ``"W"``:
          pinned compass position overlaid inside the plot rectangle.
        * ``"right"`` (or ``"outside-right"``): dedicated panel to the right of the
          plot; expands ``self.width`` (and ``self.height`` if taller than the canvas)
          while keeping data-to-canvas coordinates invariant.
        * ``"bottom"`` (or ``"outside-bottom"``): horizontal multi-column panel
          below the x-axis; expands ``self.height`` automatically.
        * ``"top"`` (or ``"outside-top"``): horizontal multi-column panel above
          the plot area (below any plot title); expands ``self.height`` automatically.
        * ``position=(x, y)`` (or ``anchor=None`` with ``position``): explicit
          canvas coordinates near the box's top-left.

        ``columns`` sets the column count (``None`` = ``1`` for overlaid legends,
        auto-wrapped horizontally for ``"bottom"`` / ``"top"``, and ``1``—wrapping
        to ``2``–``3`` only when taller than the plot—for ``"right"``). When this
        plot belongs to a :class:`Figure`, growing ``width`` or ``height`` via an
        outside legend recalculates the parent figure's dimensions automatically.
        """
        if columns is not None and int(columns) < 1:
            raise ValueError("columns must be a positive integer")
        norm_anchor = None if position is not None else _normalize_legend_anchor(anchor)
        if position is None and anchor is None:
            raise ValueError("pass position=(x, y) when anchor=None")
        if self._beginPlotOp(
            "addLegend",
            (anchor, text_size, text_color, marker_scale, box_color, box_border_color, box_opacity, position),
            {"columns": columns, "title": title, "pad": pad},
        ):
            return
        if not self.legend_items:
            self._endPlotOp()
            return
        self._internal_depth += 1
        try:
            s = self.style
            t_size = float(s.tick_size if text_size is None else text_size)
            t_color = s.ink_color if text_color is None else text_color
            b_color = s.legend_bg if box_color is None else box_color
            b_border = s.legend_border if box_border_color is None else box_border_color
            m_scale = float(marker_scale)
            p_gap = float(pad)

            self.legend_items.sort(key=lambda it: it[1]['type'])
            lines = [it[0] for it in self.legend_items]
            n_items = len(lines)
            has_title = bool(title)
            line_widths, item_row_heights, title_w, title_req_h, any_leg_math = _measure_legend_entries(
                lines, t_size, self.default_font, title=title if has_title else None
            )

            def measure_cols(c: int) -> tuple[int, float, float]:
                """Return ``(effective_cols, box_width, box_height)`` for a ``c``-column legend trial."""
                eff_c, _, _, lw, lh, _ = _layout_legend_columns(
                    line_widths,
                    t_size,
                    m_scale,
                    c,
                    title_width=title_w,
                    has_title=has_title,
                    row_heights=item_row_heights if any_leg_math else None,
                    title_height=title_req_h if any_leg_math else None,
                    has_math=any_leg_math,
                )
                return eff_c, lw, lh

            if norm_anchor in ("right", "bottom", "top"):
                dx_0, dy_0 = float(self._left_shift_x), float(self._top_shift_y)
                self._pre_legend_margins = (
                    float(self.O_x) + dx_0,
                    (float(self.height) - dy_0) - float(self.O_y),
                    float(self.m_x) - dx_0,
                    float(self.m_y) + dy_0,
                )

            if position is not None:
                ncols = 1 if columns is None else int(columns)
                x, y = float(position[0]), float(position[1])
                self._last_legend_anchor = None
            elif norm_anchor == "right":
                dx_sh = float(self._left_shift_x)
                dy_sh = float(self._top_shift_y)
                vis_x1 = float(self.width) - dx_sh
                vis_y0 = -dy_sh
                vis_y1 = float(self.height) - dy_sh
                avail_h = max(float(self.height) - 2.0 * float(s.outer_pad), 1.2 * t_size)
                if columns is not None:
                    ncols = int(columns)
                else:
                    ncols = 1
                    while ncols < min(3, n_items) and measure_cols(ncols)[2] > avail_h:
                        ncols += 1
                _, leg_w, leg_h = measure_cols(ncols)
                box_x = vis_x1 - float(s.outer_pad) + p_gap
                x = box_x + _LEGEND_PAD_LEFT * m_scale
                y_pref = float(self.m_y)
                if y_pref >= vis_y0 + float(s.outer_pad) and y_pref + leg_h + float(s.outer_pad) <= vis_y1:
                    y = y_pref
                else:
                    y = max(vis_y0 + float(s.outer_pad), vis_y1 - float(s.outer_pad) - leg_h)
                req_vis_x1 = round(box_x + leg_w + float(s.outer_pad), 2)
                dw = round(max(0.0, req_vis_x1 - vis_x1), 2)
                if dw > 0:
                    self.width = round(float(self.width) + dw, 2)
                    self.m_x = float(self.m_x) + dw  # keep (width - m_x) and mapToCanvas invariant
                req_vis_y1 = round(y + leg_h + float(s.outer_pad), 2)
                if req_vis_y1 > vis_y1:
                    self.height = round(float(self.height) + (req_vis_y1 - vis_y1), 2)
                self._last_legend_anchor = "right"
            elif norm_anchor == "bottom":
                dx_sh = float(self._left_shift_x)
                dy_sh = float(self._top_shift_y)
                vis_x0 = -dx_sh
                vis_x1 = float(self.width) - dx_sh
                vis_y1 = float(self.height) - dy_sh
                plot_right = float(self.width) - float(self.m_x)
                avail_w = max(float(self.width) - 2.0 * float(s.outer_pad), 80.0)
                if columns is not None:
                    ncols = int(columns)
                else:
                    ncols = 1
                    for cand_c in range(min(n_items, 8), 0, -1):
                        if measure_cols(cand_c)[1] <= avail_w:
                            ncols = cand_c
                            break
                _, leg_w, leg_h = measure_cols(ncols)
                center_x = 0.5 * (float(self.O_x) + plot_right)
                box_x = max(vis_x0 + float(s.outer_pad), center_x - leg_w / 2.0)
                if box_x + leg_w + float(s.outer_pad) > vis_x1:
                    box_x = max(vis_x0 + float(s.outer_pad), vis_x1 - float(s.outer_pad) - leg_w)
                x = box_x + _LEGEND_PAD_LEFT * m_scale
                bottom_ref = max(float(self._bottom_ink_y), float(self.O_y) + float(self.tickExtent('x')))
                y = bottom_ref + p_gap
                req_vis_x1 = round(box_x + leg_w + float(s.outer_pad), 2)
                if req_vis_x1 > vis_x1:
                    dw = round(req_vis_x1 - vis_x1, 2)
                    self.width = round(float(self.width) + dw, 2)
                    self.m_x = float(self.m_x) + dw
                req_vis_y1 = round(y + leg_h + float(s.outer_pad), 2)
                if req_vis_y1 > vis_y1:
                    self.height = round(float(self.height) + (req_vis_y1 - vis_y1), 2)
                self._bottom_ink_y = max(self._bottom_ink_y, float(y + leg_h))
                self._last_legend_anchor = "bottom"
            elif norm_anchor == "top":
                dx_sh = float(self._left_shift_x)
                prev_top_sh = float(self._top_shift_y)
                vis_x0 = -dx_sh
                vis_x1 = float(self.width) - dx_sh
                plot_right = float(self.width) - float(self.m_x)
                avail_w = max(float(self.width) - 2.0 * float(s.outer_pad), 80.0)
                if columns is not None:
                    ncols = int(columns)
                else:
                    ncols = 1
                    for cand_c in range(min(n_items, 8), 0, -1):
                        if measure_cols(cand_c)[1] <= avail_w:
                            ncols = cand_c
                            break
                _, leg_w, leg_h = measure_cols(ncols)
                dy = leg_h + p_gap
                for t_idx in self._title_indices:
                    if 0 <= t_idx < len(self.contents) and isinstance(self.contents[t_idx], str):
                        self.contents[t_idx] = f'<g transform="translate(0.00 {-dy:.2f})">{self.contents[t_idx]}</g>'
                self._top_shift_y += dy
                self.height = round(float(self.height) + dy, 2)
                center_x = 0.5 * (float(self.O_x) + plot_right)
                box_x = max(vis_x0 + float(s.outer_pad), center_x - leg_w / 2.0)
                if box_x + leg_w + float(s.outer_pad) > vis_x1:
                    box_x = max(vis_x0 + float(s.outer_pad), vis_x1 - float(s.outer_pad) - leg_w)
                req_vis_x1 = round(box_x + leg_w + float(s.outer_pad), 2)
                if req_vis_x1 > vis_x1:
                    dw = round(req_vis_x1 - vis_x1, 2)
                    self.width = round(float(self.width) + dw, 2)
                    self.m_x = float(self.m_x) + dw
                x = box_x + _LEGEND_PAD_LEFT * m_scale
                if self._title_indices:
                    screen_y = max(float(s.outer_pad), float(self.m_y) + prev_top_sh - 0.35 * float(s.title_size))
                else:
                    screen_y = float(s.outer_pad)
                y = screen_y - self._top_shift_y
                self._last_legend_anchor = "top"
            else:
                ncols = 1 if columns is None else int(columns)
                _, leg_w, leg_h = measure_cols(ncols)
                x, y = self._computeLegendPosition(leg_w, leg_h, norm_anchor, marker_scale=m_scale)  # type: ignore[arg-type]

            self._drawLegendBox(
                self.legend_items,
                float(x),
                float(y),
                text_size=t_size,
                text_color=t_color,
                marker_scale=m_scale,
                box_color=b_color,
                box_border_color=b_border,
                box_opacity=box_opacity,
                ncols=ncols,
                title=title,
                id_key="sid",
                txt_attr="data-sf-leg-txt",
                sw_attr="data-sf-leg-sw",
                hits_out=self._legend_hits,
            )
            if self._parent_figure is not None and norm_anchor in ("right", "bottom", "top") and not getattr(self._parent_figure, "_harmonizing", False):
                self._parent_figure._syncSubplotGrowth()
        finally:
            self._internal_depth -= 1
            self._endPlotOp()
    
    @staticmethod
    def _formatLogPowerLabel(exp_k: int, base: float, *, wide_span: bool = False) -> str:
        """Format ``base ** exp_k`` using clean decimals near 1 or Unicode superscript powers."""
        if abs(base - 10.0) < 1e-9:
            if exp_k == 0:
                return "1"
            if exp_k == 1:
                return "10"
            if not wide_span and -2 <= exp_k <= 3:
                return {2: "100", 3: "1000", -1: "0.1", -2: "0.01"}[exp_k]
            return "10" + str(exp_k).translate(_SUPERSCRIPT_MAP)
        if abs(base - 2.0) < 1e-9:
            if -2 <= exp_k <= 10:
                val = 2.0 ** exp_k
                return str(int(val)) if exp_k >= 0 else f"{val:g}"
            return "2" + str(exp_k).translate(_SUPERSCRIPT_MAP)
        if abs(base - math.e) < 1e-6:
            if exp_k == 0:
                return "1"
            if exp_k == 1:
                return "e"
            return "e" + str(exp_k).translate(_SUPERSCRIPT_MAP)
        return f"{base ** exp_k:.4g}"

    @classmethod
    def _niceLogTicks(
        cls,
        lo: Number,
        hi: Number,
        target_count: int,
        base: float = 10.0,
    ) -> tuple[list[tuple[float, str]], list[float]]:
        """Generate ``(major_ticks, minor_positions)`` for a logarithmic axis."""
        if target_count <= 0:
            return ([], [])
        lo_f, hi_f = float(lo), float(hi)
        low_b = max(min(lo_f, hi_f), 1e-300)
        high_b = max(max(lo_f, hi_f), low_b)
        lb = math.log(base)
        e_lo = math.log(low_b) / lb
        e_hi = math.log(high_b) / lb
        span_dec = e_hi - e_lo

        if span_dec < 1e-9:
            return ([(low_b, f"{low_b:g}")], [])

        k_min = math.floor(e_lo - 1e-9)
        k_max = math.ceil(e_hi + 1e-9)

        # Sub-2-decade span on base 10: label 1, 2, 5 x 10^k
        if abs(base - 10.0) < 1e-9 and span_dec <= 1.85:
            majors: list[tuple[float, str]] = []
            minors: list[float] = []
            for k in range(k_min, k_max + 1):
                mag = 10.0 ** k
                for mult in range(1, 10):
                    v = mult * mag
                    if low_b * (1.0 - 1e-9) <= v <= high_b * (1.0 + 1e-9):
                        if mult in (1, 2, 5):
                            lbl = f"{v:g}" if 1e-3 <= v < 1e5 else (
                                cls._formatLogPowerLabel(k, 10.0, wide_span=True)
                                if mult == 1
                                else f"{mult}\u00d7{cls._formatLogPowerLabel(k, 10.0, wide_span=True)}"
                            )
                            majors.append((v, lbl))
                        else:
                            minors.append(v)
            if lo_f > hi_f:
                majors.reverse()
            return (majors, minors)

        p_start = math.ceil(e_lo - 1e-9)
        p_end = math.floor(e_hi + 1e-9)
        n_powers = max(0, p_end - p_start + 1)
        stride = max(1, math.ceil(n_powers / max(target_count, 2))) if n_powers > max(target_count + 1, 3) else 1
        wide = (p_end - p_start) >= 5 or p_start <= -3 or p_end >= 4

        majors = []
        ks = list(range(p_start, p_end + 1, stride))
        if not ks:
            mid_v = math.sqrt(low_b * high_b)
            return ([(mid_v, f"{mid_v:.3g}")], [])
        for k in ks:
            v = base ** k
            majors.append((float(v), cls._formatLogPowerLabel(k, base, wide_span=wide)))

        minors = []
        if stride == 1 and abs(base - 10.0) < 1e-9 and span_dec <= 8.5:
            for k in range(k_min, k_max + 1):
                mag = 10.0 ** k
                for mult in range(2, 10):
                    v = mult * mag
                    if low_b * (1.0 + 1e-9) < v < high_b * (1.0 - 1e-9):
                        minors.append(float(v))
        if lo_f > hi_f:
            majors.reverse()
        return (majors, minors)

    @staticmethod
    def _niceTicks(lo: Number, hi: Number, target_count: int) -> list[tuple[float, str]]:
        """Generate rounded 1/2/2.5/5 x 10^k tick positions and clean display labels."""
        if target_count <= 0:
            return []
        lo_f, hi_f = float(lo), float(hi)
        span = abs(hi_f - lo_f)
        if target_count == 1 or span < 1e-12:
            val = 0.0 if abs(lo_f) < 1e-12 else lo_f
            return [(val, f"{val:g}")]
        raw_step = span / max(target_count - 1, 2)
        mag = 10.0 ** float(np.floor(np.log10(raw_step)))
        res = raw_step / mag
        ladder = (0.5, 1.0, 2.0, 2.5, 5.0, 10.0)
        if res <= 1.5:
            idx = 1
        elif res <= 2.25:
            idx = 2
        elif res <= 3.5:
            idx = 3
        elif res <= 7.5:
            idx = 4
        else:
            idx = 5
        low_b, high_b = min(lo_f, hi_f), max(lo_f, hi_f)
        step = ladder[idx] * mag
        k_min = int(np.ceil((low_b - 1e-9 * step) / step))
        k_max = int(np.floor((high_b + 1e-9 * step) / step))
        if target_count >= 3 and (k_max - k_min + 1) < max(3, (target_count + 1) // 2) and idx > 0:
            step = ladder[idx - 1] * mag
            k_min = int(np.ceil((low_b - 1e-9 * step) / step))
            k_max = int(np.floor((high_b + 1e-9 * step) / step))
        ks = range(k_min, k_max + 1) if lo_f <= hi_f else range(k_max, k_min - 1, -1)
        step_exp = float(np.floor(np.log10(step)))
        mantissa = step / (10.0 ** step_exp)
        decimals = max(0, int(-step_exp) + (1 if abs(mantissa - 2.5) < 1e-6 else 0))
        result: list[tuple[float, str]] = []
        for k in ks:
            v = k * step
            if abs(v) < 1e-12 * step:
                v = 0.0
            if decimals == 0 and abs(v - round(v)) < 1e-9:
                lbl = f"{int(round(v))}"
            elif decimals <= 6:
                lbl = f"{v:.{decimals}f}"
                if "." in lbl:
                    lbl = lbl.rstrip("0").rstrip(".")
                if lbl == "-0":
                    lbl = "0"
            else:
                lbl = f"{v:g}"
            result.append((float(v), lbl))
        return result

    def easyTicks(self, color: Color | None = None, ticks_per_unit: Number = 0.01, notch_thickness: Number = 2, notch_length: Number | None = None, rot_x: Number | Literal["auto"] = "auto", rot_y: Number = 0, text_size: Number | None = None, grid: bool = False, *, nice: bool = True, xformat: Any = None, yformat: Any = None) -> None:
        """Draw automatically spaced ticks along both axes.

        ``ticks_per_unit`` is ticks per CANVAS unit, clamped to ``[0.005, 0.05]``.
        When ``nice=True`` (default), tick intervals are rounded to convenient
        ``1``, ``2``, ``2.5`` or ``5 x 10^k`` steps with compact labels (no
        trailing ``.00`` clutter). Pass ``nice=False`` for legacy ``linspace``
        ticks formatted to two decimal places. Pass ``xformat`` / ``yformat``
        (e.g. ``"{:.0%}"``, ``"${:,.0f}"``, or a callable) to format tick labels
        and hover tooltips directly.
        """
        if self._beginPlotOp(
            "easyTicks",
            (color, ticks_per_unit, notch_thickness, notch_length, rot_x, rot_y, text_size, grid),
            {"nice": nice, "xformat": xformat, "yformat": yformat},
        ):
            return
        self._internal_depth += 1
        try:
            if xformat is not None:
                self._axis_format['x'] = xformat
            if yformat is not None:
                self._axis_format['y'] = yformat
            eff_xfmt = self._axis_format.get('x')
            eff_yfmt = self._axis_format.get('y')

            (x1, y1) = self.mapToCanvas(self._x, self._y)
            (x2, y2) = self.mapToCanvas(self.x_, self.y_)
            X = abs(x2 - x1)
            Y = abs(y1 - y2)
            ticks_per_unit = max(min(ticks_per_unit, 0.05), 0.005)
            num_x_ticks = int(round(X * ticks_per_unit))
            num_y_ticks = int(round(Y * ticks_per_unit))

            has_custom_x, has_custom_y = self._opsHaveCustomTicks()
            self._in_easy_ticks = True
            try:
                eff_col = self.style.ink_color if color is None else color
                eff_notch = float(self.style.tick_length if notch_length is None else notch_length)
                minor_notch = 0.54 * eff_notch
                minor_th = max(0.8, 0.65 * float(notch_thickness))
                if num_x_ticks > 0 and not has_custom_x:
                    self._drew_easy_ticks_x = True
                    x_minors: list[float] = []
                    if self.xscale == "log":
                        x_labels, x_minors = self._niceLogTicks(self._x, self.x_, max(num_x_ticks, 3), base=self.xbase)
                    elif nice:
                        x_labels = self._niceTicks(self._x, self.x_, num_x_ticks)
                    else:
                        x_ticks = np.linspace(self._x, self.x_, num=num_x_ticks)
                        x_labels = [(float(x), f'{x:.2f}') for x in x_ticks]
                    if eff_xfmt is not None:
                        x_labels = [(vx, _apply_tick_format(vx, eff_xfmt)) for vx, _ in x_labels]
                    self.addTicksX(x_labels, color, notch_thickness, notch_length, rot_x, None, text_size, grid)
                    if x_minors:
                        dec_px = X / max(abs(math.log(float(self.x_)) - math.log(float(self._x))) / math.log(self.xbase), 1.0)
                        if dec_px >= 34.0:
                            for xm in x_minors:
                                (mx_c, my_c) = self.mapToCanvas(xm, self._y)
                                self.addLine(mx_c, my_c - minor_notch / 2.0, mx_c, my_c + minor_notch / 2.0, color=eff_col, thickness=minor_th)
                                if grid and dec_px >= 62.0:
                                    self.addLine(mx_c, self.O_y, mx_c, self.m_y, color=self.style.grid_color, thickness=0.75, dashed=True, opacity=0.24)
                if num_y_ticks > 0 and not has_custom_y:
                    self._drew_easy_ticks_y = True
                    y_minors: list[float] = []
                    if self.yscale == "log":
                        y_labels, y_minors = self._niceLogTicks(self._y, self.y_, max(num_y_ticks, 3), base=self.ybase)
                    elif nice:
                        y_labels = self._niceTicks(self._y, self.y_, num_y_ticks)
                    else:
                        y_ticks = np.linspace(self._y, self.y_, num=num_y_ticks)
                        y_labels = [(float(y), f'{y:.2f}') for y in y_ticks]
                    if eff_yfmt is not None:
                        y_labels = [(vy, _apply_tick_format(vy, eff_yfmt)) for vy, _ in y_labels]
                    self.addTicksY(y_labels, color, notch_thickness, notch_length, rot_y, "middle", text_size, grid)
                    if y_minors:
                        dec_py = Y / max(abs(math.log(float(self.y_)) - math.log(float(self._y))) / math.log(self.ybase), 1.0)
                        if dec_py >= 34.0:
                            for ym in y_minors:
                                (mx_c, my_c) = self.mapToCanvas(self._x, ym)
                                self.addLine(mx_c - minor_notch / 2.0, my_c, mx_c + minor_notch / 2.0, my_c, color=eff_col, thickness=minor_th)
                                if grid and dec_py >= 62.0:
                                    self.addLine(self.O_x, my_c, self.width - self.m_x, my_c, color=self.style.grid_color, thickness=0.75, dashed=True, opacity=0.24)
            finally:
                self._in_easy_ticks = False
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

    def easyAxes(self, color: Color | None = None, thickness: Number = 2, directed: bool = True, ticks_per_unit: Number = 0.01, notch_length: Number | None = None, rot_x: Number | Literal["auto"] = "auto", rot_y: Number = 0, text_size: Number | None = None, grid: bool = False, *, nice: bool = True, xformat: Any = None, yformat: Any = None, arrow_size: Number = 1, arrow_style: ArrowStyle | None = None) -> None:
        """Draw axes and automatically chosen (optionally formatted) ticks."""
        if self._beginPlotOp(
            "easyAxes",
            (color, thickness, directed, ticks_per_unit, notch_length, rot_x, rot_y, text_size, grid),
            {"nice": nice, "xformat": xformat, "yformat": yformat, "arrow_size": arrow_size, "arrow_style": arrow_style},
        ):
            return
        self._internal_depth += 1
        try:
            self.addAxes(color, thickness, directed, arrow_size=arrow_size, arrow_style=arrow_style)
            self.easyTicks(color, ticks_per_unit, thickness, notch_length, rot_x, rot_y, text_size, grid, nice=nice, xformat=xformat, yformat=yformat)
        finally:
            self._internal_depth -= 1
            self._endPlotOp()

class _SubplotSlot:
    # Placeholder stored in Figure.contents marking where (in z-order) a
    # child canvas (Plot, Flow, Canvas, ...) is rendered.
    """Retain a live child canvas, cell span metadata, and dynamic transform within figure drawing order."""
    __slots__ = (
        "plot", "x", "y", "index", "scale", "base_scale",
        "row", "col", "rowspan", "colspan",
        "cell_x", "cell_y", "cell_w", "cell_h",
        "offset_x", "offset_y", "fit_cell", "caption_spec",
    )

    def __init__(
        self,
        plot: Canvas,
        x: float,
        y: float,
        index: int,
        scale: float = 1.0,
        *,
        cells: Sequence[tuple[int, int]] = (),
        cell_box: tuple[float, float, float, float] | None = None,
        fit_cell: bool = False,
        caption_spec: tuple[Any, ...] | None = None,
    ) -> None:
        """Store a child canvas, figure-space offset, cell span, scale factor and optional caption spec."""
        self.plot, self.x, self.y, self.index, self.scale = plot, float(x), float(y), index, float(scale)
        self.base_scale = float(scale)
        if cells:
            rows = [r for r, _ in cells]
            cols = [c for _, c in cells]
            self.row, self.col = min(rows), min(cols)
            self.rowspan = max(rows) - self.row + 1
            self.colspan = max(cols) - self.col + 1
        else:
            self.row = self.col = 0
            self.rowspan = self.colspan = 1
        if cell_box is not None:
            self.cell_x, self.cell_y, self.cell_w, self.cell_h = (float(v) for v in cell_box)
        else:
            self.cell_x, self.cell_y = float(x), float(y)
            self.cell_w = float(plot.width) * float(scale)
            self.cell_h = float(plot.height) * float(scale)
        self.offset_x = float(x) - self.cell_x
        self.offset_y = float(y) - self.cell_y
        self.fit_cell = bool(fit_cell)
        self.caption_spec = caption_spec


class Figure(Canvas):
    """A canvas holding a grid of :class:`Plot`, :class:`Flow` or :class:`Canvas` panels.

    The figure area (minus ``padding`` and an optional title band) is split
    into ``rows`` x ``cols`` cells separated by ``wspace``/``hspace``. Calls
    to :meth:`subplot`, :meth:`subflow` and :meth:`subcanvas` return an
    ordinary :class:`Plot`, :class:`Flow` or :class:`Canvas` sized to its
    cell(s) and drawn in its own local coordinates; :meth:`placeCanvas` embeds
    an existing canvas into a cell. On save, every panel is translated into
    place and its SVG ids are prefixed so markers, gradients, LaTeX glyphs,
    etc. never collide. The figure is itself a :class:`Canvas`, so you can draw
    annotations (e.g. arrows between panels) in figure coordinates; use
    :meth:`mapToFigure` to convert panel coordinates.

    ``style`` is the default :class:`PlotStyle` for all subplots. Subplots
    use ``origin="auto"``/``margins="auto"`` by default so that subplots
    sharing a style and compatible label-width estimates get aligned plot areas.
    """

    def __init__(self, height: Number, width: Number, rows: int = 1, cols: int = 1, *, title: str | None = None, title_size: Number | None = None, title_color: Color | None = None, style: PlotStyle | None = None, font: FontInput | None = None, wspace: Number | Literal["auto"] = "auto", hspace: Number | Literal["auto"] = "auto", padding: Number | Literal["auto"] = "auto", width_ratios: Sequence[Number] | None = None, height_ratios: Sequence[Number] | None = None, background: Color | None = None, tooltips: bool = True, numbering: NumberingMode = False, align_axes: bool = True, executables: ExecutablePaths | None = None) -> None:
        """Create a grid with automatic font-scaled (or explicit) padding, inter-cell gaps and title band.

        ``rows``/``cols`` must be positive. ``wspace``, ``hspace`` and ``padding``
        default to ``"auto"`` (scaled proportionally to ``style.label_size``).
        ``align_axes=True`` (default) automatically aligns subplot data boxes across
        shared rows and columns even when y-tick widths or rotated x-ticks differ.
        ``width_ratios`` and ``height_ratios`` need one positive entry per column/row
        and divide space after gaps and padding. Invalid ratios or insufficient grid
        space raise ``ValueError``.
        """
        resolved_style = style if style is not None else PlotStyle()
        eff_font = resolve_font(font) if font is not None else resolved_style.font
        Canvas.__init__(self, height, width, background=background, font=eff_font, executables=executables)
        self.style = resolved_style
        self.tooltips = bool(tooltips)
        self.align_axes = bool(align_axes)
        self._refs = RefBook(numbering)
        self._validateGridArgs(rows, cols, width_ratios, height_ratios)

        b = float(self.style.label_size)
        auto_pad = round(min(max(12.0, 1.0 * b), 0.12 * min(float(width), float(height))), 2)
        auto_ws = round(min(max(16.0, 1.25 * b), 0.18 * float(width) / max(cols, 1)), 2)
        auto_hs = round(min(max(18.0, 1.45 * b), 0.18 * float(height) / max(rows, 1)), 2)
        eff_pad = self._resolveAutoSpacingSpec(padding, auto_pad, "padding")
        eff_ws = self._resolveAutoSpacingSpec(wspace, auto_ws, "wspace")
        eff_hs = self._resolveAutoSpacingSpec(hspace, auto_hs, "hspace")

        top = eff_pad
        if title is not None:
            size = round(1.25 * self.style.title_size, 2) if title_size is None else title_size
            t_col = self.style.ink_color if title_color is None else title_color
            max_tw = max(120.0, float(width) - 2.0 * float(eff_pad))
            _, h = self.addText(title, width / 2, top, color=t_col, size=size, baseline="hanging", valign="top", max_width=max_tw)
            top += h + self.style.title_pad * size
        self._initGrid(top, rows, cols, eff_ws, eff_hs, eff_pad, width_ratios, height_ratios)

    @staticmethod
    def _resolveAutoSpacingSpec(val: Number | Literal["auto"], default_px: float, name: str) -> float:
        """Resolve a numeric or ``'auto'`` spacing parameter into canvas units."""
        if isinstance(val, str):
            if val.strip().lower() == "auto":
                return default_px
            raise ValueError(f"{name} must be a number or 'auto', got {val!r}")
        return float(val)

    @staticmethod
    def _validateGridArgs(rows: int, cols: int, width_ratios: Sequence[Number] | None, height_ratios: Sequence[Number] | None) -> tuple[list[Number], list[Number]]:
        """Validate grid dimensions and positive cell ratios, returning normalized ratio lists."""
        if rows < 1 or cols < 1:
            raise ValueError("rows and cols must both be >= 1")
        wr = [1] * cols if width_ratios is None else list(width_ratios)
        hr = [1] * rows if height_ratios is None else list(height_ratios)
        if len(wr) != cols or len(hr) != rows:
            raise ValueError("width_ratios must have `cols` entries and height_ratios must have `rows` entries")
        if min(wr) <= 0 or min(hr) <= 0:
            raise ValueError("width/height ratios must be positive")
        return wr, hr

    def _initGrid(self, top: Number, rows: int, cols: int, wspace: Number, hspace: Number, padding: Number, width_ratios: Sequence[Number] | None, height_ratios: Sequence[Number] | None, bottom: Number | None = None) -> None:
        """Partition the canvas area from ``top`` down to ``height - bottom`` into grid cells."""
        wr, hr = self._validateGridArgs(rows, cols, width_ratios, height_ratios)
        bottom_pad = padding if bottom is None else bottom
        grid_w = self.width - 2 * padding - wspace * (cols - 1)
        grid_h = self.height - top - bottom_pad - hspace * (rows - 1)
        if grid_w <= 0 or grid_h <= 0:
            raise ValueError("figure is too small for the requested padding/spacing")
        self.rows, self.cols = rows, cols
        self._slots: list[_SubplotSlot] = []
        self._occupied: dict[tuple[int, int], int] = {}
        col_w = [grid_w * r / sum(wr) for r in wr]
        row_h = [grid_h * r / sum(hr) for r in hr]
        self._col_x = [padding + sum(col_w[:i]) + wspace * i for i in range(cols)]
        self._row_y = [top + sum(row_h[:i]) + hspace * i for i in range(rows)]
        self._col_w, self._row_h = col_w, row_h
        self.wspace, self.hspace, self.padding = wspace, hspace, padding
        self._uniform_width_ratios = (len({round(float(r), 6) for r in wr}) <= 1)
        self._harmonizing = False
        if not hasattr(self, "align_axes"):
            self.align_axes = True
        self._base_fig_width = float(self.width)
        self._base_fig_height = float(self.height)
        self._base_col_x = [float(v) for v in self._col_x]
        self._base_row_y = [float(v) for v in self._row_y]
        self._fig_extra_w = 0.0
        self._fig_extra_h = 0.0
        self._fig_top_shift_y = 0.0
        self._pending_caption: tuple[Any, ...] | None = None
        self._pending_cell_box: tuple[float, float, float, float] | None = None
        self._fig_legend_hits: list[tuple[float, float, float, float, int]] = []
        self._fig_legend_sid_map: dict[tuple[int, int], int] = {}

    def _harmonizePlotMargins(self) -> None:
        """Align subplot data-area margins across shared rows and columns."""
        if not getattr(self, "align_axes", True) or getattr(self, "_harmonizing", False) or len(self._slots) < 2:
            return

        eligible: list[tuple[_SubplotSlot, Plot, float, float, float, float]] = []
        col_left: dict[int, float] = {}
        col_right: dict[int, float] = {}
        row_top: dict[int, float] = {}
        row_bot: dict[int, float] = {}

        for slot in self._slots:
            if not isinstance(slot.plot, Plot) or slot.fit_cell or slot.plot._has_raw_canvas:
                continue
            p = slot.plot
            if not (p._auto_origin or p._auto_margins):
                continue
            if p._pre_legend_margins is not None and p._last_legend_anchor in ("right", "bottom", "top"):
                ox, bot, mx, my = p._pre_legend_margins
            else:
                dx_0, dy_0 = float(p._left_shift_x), float(p._top_shift_y)
                ox = float(p.O_x) + dx_0
                bot = (float(p.height) - dy_0) - float(p.O_y)
                mx = float(p.m_x) - dx_0
                my = float(p.m_y) + dy_0
            eligible.append((slot, p, ox, bot, mx, my))

            c_start = slot.col
            c_end = slot.col + slot.colspan - 1
            r_start = slot.row
            r_end = slot.row + slot.rowspan - 1
            if p._auto_origin:
                col_left[c_start] = max(col_left.get(c_start, 0.0), ox)
                if p._last_legend_anchor != "bottom":
                    row_bot[r_end] = max(row_bot.get(r_end, 0.0), bot)
            if p._auto_margins:
                if getattr(p, "_cbar_seq", 0) == 0 and p._last_legend_anchor != "right":
                    col_right[c_end] = max(col_right.get(c_end, 0.0), mx)
                if p._last_legend_anchor != "top":
                    row_top[r_start] = max(row_top.get(r_start, 0.0), my)

        if len(eligible) < 2:
            return

        if getattr(self, "_uniform_width_ratios", False) and self._col_w:
            min_cw = min(float(w) for w in self._col_w)
            if len(col_left) >= 2 and (max(col_left.values()) - min(col_left.values())) <= 0.28 * min_cw:
                u_left = max(col_left.values())
                for c in list(col_left):
                    col_left[c] = u_left
            if len(col_right) >= 2 and (max(col_right.values()) - min(col_right.values())) <= 0.20 * min_cw:
                u_right = max(col_right.values())
                for c in list(col_right):
                    col_right[c] = u_right

        self._harmonizing = True
        any_replayed = False
        try:
            for slot, p, ox, bot, mx, my in eligible:
                c_start = slot.col
                c_end = slot.col + slot.colspan - 1
                r_start = slot.row
                r_end = slot.row + slot.rowspan - 1

                tgt_l = col_left.get(c_start, ox) if p._auto_origin else ox
                tgt_b = row_bot.get(r_end, bot) if (p._auto_origin and p._last_legend_anchor != "bottom") else bot
                tgt_r = (
                    col_right.get(c_end, mx)
                    if (p._auto_margins and getattr(p, "_cbar_seq", 0) == 0 and p._last_legend_anchor != "right")
                    else mx
                )
                tgt_t = row_top.get(r_start, my) if (p._auto_margins and p._last_legend_anchor != "top") else my

                # Clamp so small panels always retain a positive plot box without triggering fallback warnings.
                max_horiz = max(0.0, float(p._init_width) - 45.0)
                if tgt_l + tgt_r > max_horiz and (ox + mx) <= max_horiz:
                    tgt_l = min(tgt_l, max(ox, max_horiz - tgt_r))
                max_vert = max(0.0, float(p._init_height) - 45.0)
                if tgt_t + tgt_b > max_vert and (my + bot) <= max_vert:
                    tgt_b = min(tgt_b, max(bot, max_vert - tgt_t))

                if (
                    tgt_l > ox + 0.25
                    or tgt_b > bot + 0.25
                    or tgt_r > mx + 0.25
                    or tgt_t > my + 0.25
                ):
                    prev_h = p._harmonized_min or {}
                    p._harmonized_min = {
                        "left": max(prev_h.get("left", 0.0), tgt_l),
                        "bottom": max(prev_h.get("bottom", 0.0), tgt_b),
                        "right": max(prev_h.get("right", 0.0), tgt_r),
                        "top": max(prev_h.get("top", 0.0), tgt_t),
                    }
                    if p._plot_ops:
                        p._replayPlotOps()
                    elif not p.contents:
                        p._setLayout(p._origin_spec, p._margins_spec, _keep_spec=True)
                    any_replayed = True
        finally:
            self._harmonizing = False

        if any_replayed:
            self._syncSubplotGrowth()

    def cellBox(self, row: int, col: int, rowspan: int = 1, colspan: int = 1) -> tuple[float, float, float, float]:
        """Return ``(x, y, width, height)`` of a (possibly spanning) grid cell in figure coordinates."""
        if rowspan < 1 or colspan < 1:
            raise ValueError("rowspan and colspan must be >= 1")
        if not (0 <= row and row + rowspan <= self.rows and 0 <= col and col + colspan <= self.cols):
            raise IndexError(f"cell (row={row}, col={col}, rowspan={rowspan}, colspan={colspan}) is outside the {self.rows}x{self.cols} grid")
        x, y = self._col_x[col], self._row_y[row]
        w = sum(self._col_w[col:col + colspan]) + self.wspace * (colspan - 1)
        h = sum(self._row_h[row:row + rowspan]) + self.hspace * (rowspan - 1)
        return x, y, w, h

    def _claimCells(self, row: int, col: int, rowspan: int, colspan: int) -> tuple[float, float, float, float, list[tuple[int, int]]]:
        """Validate and check availability of a cell span, returning its box and cell list."""
        x, y, w, h = self.cellBox(row, col, rowspan, colspan)
        cells = [(r, c) for r in range(row, row + rowspan) for c in range(col, col + colspan)]
        taken = [cell for cell in cells if cell in self._occupied]
        if taken:
            raise ValueError(f"grid cell(s) {taken} are already used by another subplot")
        return x, y, w, h, cells

    def _attachPanel(self, panel: Canvas, x: float, y: float, cells: Sequence[tuple[int, int]], scale: float = 1.0, *, fit_cell: bool = False) -> None:
        """Register ``panel`` in a new slot occupying ``cells`` and append it to ``contents``."""
        cbox = self._pending_cell_box
        cspec = self._pending_caption
        self._pending_cell_box = None
        self._pending_caption = None
        slot = _SubplotSlot(
            panel,
            x,
            y,
            len(self._slots),
            scale,
            cells=cells,
            cell_box=cbox,
            fit_cell=fit_cell,
            caption_spec=cspec,
        )
        if isinstance(panel, (Plot, Flow)):
            panel._parent_figure = self
        for cell in cells:
            self._occupied[cell] = slot.index
        self._slots.append(slot)
        self.contents.append(slot)

    def _syncSubplotGrowth(self) -> None:
        """Recalculate column/row offsets and figure dimensions when any child subplot grows."""
        if not self._slots:
            return
        if hasattr(self, "slide_style"):
            # Presentation slides keep fixed slide dimensions; coordinate scale and vertical
            # plot-box alignment across sibling Plot slots in the same row.
            handled_slots: set[int] = set()
            if getattr(self, "align_axes", True):
                row_groups: dict[tuple[int, int], list[_SubplotSlot]] = {}
                for slot in self._slots:
                    if (
                        isinstance(slot.plot, Plot)
                        and abs(slot.base_scale - 1.0) < 1e-6
                        and getattr(slot.plot, "_last_legend_anchor", None) not in ("right", "bottom", "top")
                    ):
                        row_groups.setdefault((slot.row, slot.rowspan), []).append(slot)
                for grp in row_groups.values():
                    if len(grp) < 2:
                        continue
                    indiv_scales = []
                    for sl in grp:
                        pw_i, ph_i = float(sl.plot.width), float(sl.plot.height)
                        cap_s = min(sl.cell_w / max(pw_i, 1.0), sl.cell_h / max(ph_i, 1.0))
                        indiv_scales.append(cap_s if sl.fit_cell else min(1.0, cap_s))
                    row_s = min(indiv_scales)
                    ref_top = max(float(sl.plot.m_y) + float(sl.plot._top_shift_y) for sl in grp)
                    ref_bot = max(
                        max(0.0, float(sl.plot.height) - (float(sl.plot.m_y) + float(sl.plot._top_shift_y)))
                        for sl in grp
                    )
                    min_ch = min(sl.cell_h for sl in grp)
                    if (ref_top + ref_bot) * row_s > min_ch + 0.5:
                        row_s = min(row_s, min_ch / max(ref_top + ref_bot, 1.0))
                    heights_differ = (
                        max(float(sl.plot.height) for sl in grp) - min(float(sl.plot.height) for sl in grp) > 0.5
                    )
                    if row_s < 1.0 - 1e-6 or heights_differ or any(sl.fit_cell for sl in grp):
                        for sl in grp:
                            pw_i = float(sl.plot.width)
                            top_v = float(sl.plot.m_y) + float(sl.plot._top_shift_y)
                            y_data_top = sl.cell_y + (sl.cell_h - (ref_top + ref_bot) * row_s) / 2.0 + ref_top * row_s
                            sl.scale = row_s
                            sl.x = sl.cell_x + (sl.cell_w - pw_i * row_s) / 2.0
                            sl.y = y_data_top - top_v * row_s
                            handled_slots.add(sl.index)
                    else:
                        for sl in grp:
                            sl.scale = sl.base_scale
                            sl.x = sl.cell_x + sl.offset_x
                            sl.y = sl.cell_y + sl.offset_y
                            handled_slots.add(sl.index)

            for slot in self._slots:
                if slot.index in handled_slots:
                    continue
                pw, ph = float(slot.plot.width), float(slot.plot.height)
                tight_flow = isinstance(slot.plot, Flow) and getattr(slot.plot, "_tight_in_slide", False) and getattr(slot.plot, "_used_auto_layout", False)
                if tight_flow:
                    s_fit = min(1.18, slot.cell_w / max(pw, 1.0), slot.cell_h / max(ph, 1.0))
                    slot.scale = s_fit
                    slot.x = slot.cell_x + (slot.cell_w - pw * s_fit) / 2.0
                    slot.y = slot.cell_y + (slot.cell_h - ph * s_fit) / 2.0
                elif pw * slot.base_scale > slot.cell_w + 0.5 or ph * slot.base_scale > slot.cell_h + 0.5 or slot.fit_cell:
                    s_fit = min(slot.cell_w / max(pw, 1.0), slot.cell_h / max(ph, 1.0))
                    slot.scale = s_fit
                    slot.x = slot.cell_x + (slot.cell_w - pw * s_fit) / 2.0
                    slot.y = slot.cell_y + (slot.cell_h - ph * s_fit) / 2.0
                else:
                    slot.scale = slot.base_scale
                    slot.x = slot.cell_x + slot.offset_x
                    slot.y = slot.cell_y + slot.offset_y
            return

        col_extra = [0.0] * self.cols
        row_extra = [0.0] * self.rows
        for slot in self._slots:
            if not slot.fit_cell and slot.colspan == 1:
                dw = max(0.0, float(slot.plot.width) * slot.base_scale - slot.cell_w)
                col_extra[slot.col] = max(col_extra[slot.col], dw)
            if not slot.fit_cell and slot.rowspan == 1:
                dh = max(0.0, float(slot.plot.height) * slot.base_scale - slot.cell_h)
                row_extra[slot.row] = max(row_extra[slot.row], dh)
        for slot in self._slots:
            if not slot.fit_cell and slot.colspan > 1:
                cur_w = slot.cell_w + sum(col_extra[slot.col : slot.col + slot.colspan])
                rem_w = max(0.0, float(slot.plot.width) * slot.base_scale - cur_w)
                if rem_w > 0:
                    share_w = rem_w / slot.colspan
                    for c in range(slot.col, slot.col + slot.colspan):
                        col_extra[c] += share_w
            if not slot.fit_cell and slot.rowspan > 1:
                cur_h = slot.cell_h + sum(row_extra[slot.row : slot.row + slot.rowspan])
                rem_h = max(0.0, float(slot.plot.height) * slot.base_scale - cur_h)
                if rem_h > 0:
                    share_h = rem_h / slot.rowspan
                    for r in range(slot.row, slot.row + slot.rowspan):
                        row_extra[r] += share_h

        self._col_x = [self._base_col_x[c] + sum(col_extra[:c]) for c in range(self.cols)]
        self._row_y = [self._base_row_y[r] + self._fig_top_shift_y + sum(row_extra[:r]) for r in range(self.rows)]
        for slot in self._slots:
            if slot.fit_cell:
                pw, ph = float(slot.plot.width), float(slot.plot.height)
                s_fit = min(slot.cell_w / max(pw, 1.0), slot.cell_h / max(ph, 1.0))
                slot.scale = s_fit
                slot.x = self._col_x[slot.col] + (slot.cell_w - pw * s_fit) / 2.0
                slot.y = self._row_y[slot.row] + (slot.cell_h - ph * s_fit) / 2.0
            else:
                slot.x = self._col_x[slot.col] + slot.offset_x
                slot.y = self._row_y[slot.row] + slot.offset_y

        self.width = round(self._base_fig_width + sum(col_extra) + self._fig_extra_w, 2)
        self.height = round(self._base_fig_height + self._fig_top_shift_y + sum(row_extra) + self._fig_extra_h, 2)

    def _reflowSlideGrid(self, new_gx0: float, new_gy0: float, new_gw: float, new_gh: float) -> None:
        """Resize a :class:`Slide`'s content grid and fitted slots in-place without changing slide dimensions."""
        gx0 = float(self._col_x[0])
        gx1 = float(self._col_x[-1] + self._col_w[-1])
        gy0 = float(self._row_y[0])
        gy1 = float(self._row_y[-1] + self._row_h[-1])
        gw = max(gx1 - gx0, 1.0)
        gh = max(gy1 - gy0, 1.0)
        sx = max(0.2, new_gw / gw)
        sy = max(0.2, new_gh / gh)

        self._col_x = [new_gx0 + (cx - gx0) * sx for cx in self._col_x]
        self._col_w = [cw * sx for cw in self._col_w]
        self._row_y = [new_gy0 + (ry - gy0) * sy for ry in self._row_y]
        self._row_h = [rh * sy for rh in self._row_h]
        self.wspace = float(self.wspace) * sx
        self.hspace = float(self.hspace) * sy

        for slot in self._slots:
            cap_strip = 0.0
            if slot.caption_spec is not None:
                c_lines, _, _, c_sz, _, _, c_gap = slot.caption_spec
                cap_strip = len(c_lines) * 1.25 * float(c_sz) + float(c_gap) + 0.25 * float(c_sz)
            old_y1 = slot.cell_y + slot.cell_h + cap_strip
            ny0 = new_gy0 + (slot.cell_y - gy0) * sy
            ny1 = new_gy0 + (old_y1 - gy0) * sy
            slot.cell_x = new_gx0 + (slot.cell_x - gx0) * sx
            slot.cell_w = max(20.0, slot.cell_w * sx)
            slot.cell_y = ny0
            slot.cell_h = max(20.0, (ny1 - ny0) - cap_strip)
            slot.fit_cell = True
        self._syncSubplotGrowth()

    def addLegend(
        self,
        anchor: Literal["right", "outside-right", "bottom", "outside-bottom", "top", "outside-top"] | None = "right",
        text_size: Number | None = None,
        text_color: Color | None = None,
        marker_scale: Number = 1,
        box_color: Color | None = None,
        box_border_color: Color | None = None,
        box_opacity: Number = 0.92,
        position: Point | None = None,
        *,
        columns: int | None = None,
        title: str | None = None,
        pad: Number = 14,
    ) -> None:
        """Add one shared legend for all subplots in an outside ``"right"`` / ``"bottom"`` / ``"top"`` panel.

        Deduplicates series entries by label across all :class:`Plot` panels in
        this figure, recalculates the figure's ``width`` and/or ``height``, and
        wires interactive click-to-toggle / hover-highlight / solo across every
        subplot simultaneously in :class:`HtmlReport` and :class:`Presentation`.
        """
        self._harmonizePlotMargins()
        self._syncSubplotGrowth()
        if columns is not None and int(columns) < 1:
            raise ValueError("columns must be a positive integer")
        raw_entries: list[tuple[int, str, dict[str, Any]]] = []
        for slot in self._slots:
            if isinstance(slot.plot, Plot):
                for lbl, pinfo in slot.plot.legend_items:
                    raw_entries.append((slot.index, lbl, pinfo))
        if not raw_entries:
            return
        raw_entries.sort(key=lambda t: t[2]['type'])

        unique_items: list[tuple[str, dict[str, Any]]] = []
        label_to_fid: dict[str, int] = {}
        for slot_idx, lbl, pinfo in raw_entries:
            if lbl not in label_to_fid:
                fid = len(unique_items)
                label_to_fid[lbl] = fid
                info_copy = dict(pinfo)
                info_copy['fleg_id'] = fid
                unique_items.append((lbl, info_copy))
            else:
                fid = label_to_fid[lbl]
            if 'sid' in pinfo and pinfo['sid'] is not None:
                self._fig_legend_sid_map[(slot_idx, int(pinfo['sid']))] = fid

        s = self.style
        t_size = float(s.tick_size if text_size is None else text_size)
        t_color = s.ink_color if text_color is None else text_color
        b_color = s.legend_bg if box_color is None else box_color
        b_border = s.legend_border if box_border_color is None else box_border_color
        m_scale = float(marker_scale)
        p_gap = float(pad)
        outer_p = float(self.padding)

        lines = [it[0] for it in unique_items]
        n_items = len(lines)
        has_title = bool(title)
        line_widths, item_row_heights, title_w, title_req_h, any_leg_math = _measure_legend_entries(
            lines, t_size, self.default_font, title=title if has_title else None
        )

        def measure_cols(c: int) -> tuple[int, float, float]:
            """Return ``(effective_cols, box_width, box_height)`` for a ``c``-column figure legend trial."""
            eff_c, _, _, lw, lh, _ = _layout_legend_columns(
                line_widths,
                t_size,
                m_scale,
                c,
                title_width=title_w,
                has_title=has_title,
                row_heights=item_row_heights if any_leg_math else None,
                title_height=title_req_h if any_leg_math else None,
                has_math=any_leg_math,
            )
            return eff_c, lw, lh

        norm_anchor = None if position is not None else _normalize_legend_anchor(anchor)
        if position is None and anchor is None:
            raise ValueError("pass position=(x, y) when anchor=None")
        if norm_anchor not in (None, "right", "bottom", "top"):
            raise ValueError(
                f"Figure.addLegend supports outside anchors 'right', 'bottom', 'top' (or explicit position=), got {anchor!r}"
            )

        grid_top = float(self._row_y[0]) if self._row_y else outer_p
        is_slide = hasattr(self, "slide_style") and bool(self._col_x) and bool(self._row_y)
        if position is not None:
            ncols = 1 if columns is None else int(columns)
            x, y = float(position[0]), float(position[1])
        elif is_slide:
            gx0 = float(self._col_x[0])
            gx1 = float(self._col_x[-1] + self._col_w[-1])
            gy0 = float(self._row_y[0])
            gy1 = float(self._row_y[-1] + self._row_h[-1])
            gw = max(gx1 - gx0, 80.0)
            gh = max(gy1 - gy0, 1.2 * t_size)
            if norm_anchor == "right":
                if columns is not None:
                    ncols = int(columns)
                else:
                    ncols = 1
                    while ncols < min(3, n_items) and measure_cols(ncols)[2] > gh:
                        ncols += 1
                _, leg_w, leg_h = measure_cols(ncols)
                box_x = max(gx0 + 60.0, gx1 - leg_w)
                x = box_x + _LEGEND_PAD_LEFT * m_scale
                y = gy0 + max(0.0, (gh - leg_h) / 2.0)
                self._reflowSlideGrid(gx0, gy0, max(60.0, box_x - p_gap - gx0), gh)
            elif norm_anchor == "bottom":
                if columns is not None:
                    ncols = int(columns)
                else:
                    ncols = 1
                    for cand_c in range(min(n_items, 8), 0, -1):
                        if measure_cols(cand_c)[1] <= gw:
                            ncols = cand_c
                            break
                _, leg_w, leg_h = measure_cols(ncols)
                box_x = gx0 + max(0.0, (gw - leg_w) / 2.0)
                x = box_x + _LEGEND_PAD_LEFT * m_scale
                y = max(gy0 + 40.0, gy1 - leg_h)
                self._reflowSlideGrid(gx0, gy0, gw, max(40.0, y - p_gap - gy0))
            else:  # "top"
                if columns is not None:
                    ncols = int(columns)
                else:
                    ncols = 1
                    for cand_c in range(min(n_items, 8), 0, -1):
                        if measure_cols(cand_c)[1] <= gw:
                            ncols = cand_c
                            break
                _, leg_w, leg_h = measure_cols(ncols)
                box_x = gx0 + max(0.0, (gw - leg_w) / 2.0)
                x = box_x + _LEGEND_PAD_LEFT * m_scale
                y = gy0
                new_gy0 = min(gy1 - 40.0, gy0 + leg_h + p_gap)
                self._reflowSlideGrid(gx0, new_gy0, gw, max(40.0, gy1 - new_gy0))
        elif norm_anchor == "right":
            avail_h = max(float(self.height) - grid_top - outer_p, 1.2 * t_size)
            if columns is not None:
                ncols = int(columns)
            else:
                ncols = 1
                while ncols < min(3, n_items) and measure_cols(ncols)[2] > avail_h:
                    ncols += 1
            _, leg_w, leg_h = measure_cols(ncols)
            box_x = float(self.width) - outer_p + p_gap
            x = box_x + _LEGEND_PAD_LEFT * m_scale
            grid_h_span = max(float(self.height) - grid_top - outer_p, leg_h)
            if leg_h <= grid_h_span:
                y = grid_top + max(0.0, (grid_h_span - leg_h) / 2.0)
            else:
                y = max(outer_p, float(self.height) - outer_p - leg_h)
            new_w = round(box_x + leg_w + outer_p, 2)
            self._fig_extra_w += max(0.0, new_w - float(self.width))
            self.width = new_w
            req_h = round(y + leg_h + outer_p, 2)
            if req_h > float(self.height):
                self._fig_extra_h += req_h - float(self.height)
                self.height = req_h
        elif norm_anchor == "bottom":
            avail_w = max(float(self.width) - 2.0 * outer_p, 80.0)
            if columns is not None:
                ncols = int(columns)
            else:
                ncols = 1
                for cand_c in range(min(n_items, 8), 0, -1):
                    if measure_cols(cand_c)[1] <= avail_w:
                        ncols = cand_c
                        break
            _, leg_w, leg_h = measure_cols(ncols)
            box_x = max(outer_p, (float(self.width) - leg_w) / 2.0)
            x = box_x + _LEGEND_PAD_LEFT * m_scale
            y = float(self.height) - outer_p + p_gap
            req_w = round(box_x + leg_w + outer_p, 2)
            if req_w > float(self.width):
                self._fig_extra_w += req_w - float(self.width)
                self.width = req_w
            new_h = round(y + leg_h + outer_p, 2)
            self._fig_extra_h += max(0.0, new_h - float(self.height))
            self.height = new_h
        else:  # "top"
            avail_w = max(float(self.width) - 2.0 * outer_p, 80.0)
            if columns is not None:
                ncols = int(columns)
            else:
                ncols = 1
                for cand_c in range(min(n_items, 8), 0, -1):
                    if measure_cols(cand_c)[1] <= avail_w:
                        ncols = cand_c
                        break
            _, leg_w, leg_h = measure_cols(ncols)
            box_x = max(outer_p, (float(self.width) - leg_w) / 2.0)
            x = box_x + _LEGEND_PAD_LEFT * m_scale
            y = grid_top
            dy = leg_h + p_gap
            self._fig_top_shift_y += dy
            req_w = round(box_x + leg_w + outer_p, 2)
            if req_w > float(self.width):
                self._fig_extra_w += req_w - float(self.width)
                self.width = req_w
            self._syncSubplotGrowth()

        self._drawLegendBox(
            unique_items,
            float(x),
            float(y),
            text_size=t_size,
            text_color=t_color,
            marker_scale=m_scale,
            box_color=b_color,
            box_border_color=b_border,
            box_opacity=box_opacity,
            ncols=ncols,
            title=title,
            id_key="fleg_id",
            txt_attr="data-sf-fleg-txt",
            sw_attr="data-sf-fleg-sw",
            hits_out=self._fig_legend_hits,
        )

    def _refBook(self) -> RefBook:
        """Return the active numbering/reference registry for this figure or its parent deck."""
        deck = getattr(self, "_deck", None)
        if deck is not None:
            return deck._refs
        if not hasattr(self, "_refs"):
            self._refs = RefBook(False)
        return self._refs

    def _slideIndex(self) -> int | None:
        """Return this slide's 0-based index in its parent deck, or ``None`` if standalone."""
        deck = getattr(self, "_deck", None)
        if deck is not None:
            return deck._indexOfSlide(self)
        return None

    def _captionStyle(self) -> tuple[float, Color]:
        """Return ``(font_size, color)`` used for panel captions on this figure."""
        slide_st = getattr(self, "slide_style", None)
        if slide_st is not None:
            return float(0.75 * slide_st.body_size), slide_st.muted_color
        return float(0.85 * self.style.label_size), self.style.ink_color

    def _allocateItemCaption(
        self,
        kind: Literal["figure", "table", "equation"],
        caption: str | None,
        label: str | None,
        numbered: bool | None,
    ) -> tuple[str | None, str | None]:
        """Allocate an optional ``Figure N:`` / ``Table N:`` prefix and return ``(prefix, caption)``."""
        _, prefix, _ = self._refBook().allocate(
            kind,
            caption,
            label=label,
            numbered=numbered,
            slide_index=self._slideIndex(),
        )
        return prefix, caption

    def _claimCellsWithCaption(
        self,
        row: int,
        col: int,
        rowspan: int,
        colspan: int,
        caption: str | None,
        label: str | None,
        numbered: bool | None,
        kind: Literal["figure", "table"] = "figure",
    ) -> tuple[float, float, float, float, list[tuple[int, int]]]:
        """Claim grid cell(s), reserve space for a bottom caption when requested, and return inner box."""
        x, y, w, h, cells = self._claimCells(row, col, rowspan, colspan)
        prefix, body = self._allocateItemCaption(kind, caption, label, numbered)
        if not prefix and not body:
            self._pending_caption = None
            self._pending_cell_box = (float(x), float(y), float(w), float(h))
            return x, y, w, h, cells
        csize, ccol = self._captionStyle()
        font = self.default_font or DEFAULT_FONT
        self.used_fonts.add(font)
        full = f"{prefix} {body}".strip() if (prefix and body) else (prefix or body or "")
        lines = (
            _wrap_text_math_aware(full, csize, max(w, 30.0), font, False)
            if has_math_tokens(full)
            else _wrap_cell(full, max(w, 30.0), csize, font, False)
        )
        gap = 0.45 * csize
        cap_h = len(lines) * 1.25 * csize + gap
        box_h = max(h - cap_h, 20.0)
        self._pending_caption = (lines, prefix, body, csize, ccol, font, gap)
        self._pending_cell_box = (float(x), float(y), float(w), float(box_h))
        return x, y, w, box_h, cells

    def ref(self, label: str) -> str:
        """Return resolved reference text (e.g. ``'Figure 1'``) or a forward ``'{ref:label}'`` token."""
        return self._refBook().ref_token_or_text(label)

    def subplot(self, row: int = 0, col: int = 0, rowspan: int = 1, colspan: int = 1, *, x_range: Point | Literal["auto"] | None = "auto", y_range: Point | Literal["auto"] | None = "auto", origin: Point | Literal["auto"] | None = "auto", margins: Point | Literal["auto"] | None = "auto", style: PlotStyle | None = None, font: FontInput | None = None, extra_margins: Sequence[Number] = (0, 0, 0, 0), xformat: Any = None, yformat: Any = None, xscale: AxisScale = "linear", yscale: AxisScale = "linear", xbase: Number = 10, ybase: Number = 10, tooltips: bool | None = None, caption: str | None = None, label: str | None = None, numbered: bool | None = None) -> Plot:
        """Create a :class:`Plot` occupying the given grid cell(s) and return it.

        ``row``/``col`` are zero-based. ``origin``/``margins`` are in the
        subplot's local coordinates (see :class:`Plot`). ``xscale``/``yscale``
        select ``"linear"`` or ``"log"`` scaling. ``caption`` draws a centered
        caption strip beneath the plot; ``label`` registers it for
        ``{ref:label}`` cross-references; ``numbered`` controls automatic
        ``Figure N:`` numbering.
        """
        x, y, w, h, cells = self._claimCellsWithCaption(row, col, rowspan, colspan, caption, label, numbered, "figure")
        use_tips = getattr(self, "tooltips", True) if tooltips is None else tooltips
        sub_style = style if style is not None else self.style
        sub_font = resolve_font(font) if font is not None else (sub_style.font if sub_style.font is not None else self.default_font)
        plot = Plot(h, w, None, None, x_range, y_range, style=sub_style, font=sub_font, extra_margins=extra_margins, xformat=xformat, yformat=yformat, xscale=xscale, yscale=yscale, xbase=xbase, ybase=ybase, tooltips=use_tips, executables=self.executables)
        plot.arrow_style = self.arrow_style
        plot._setLayout(origin, margins)  # re-run now that the figure's font is set
        self._attachPanel(plot, x, y, cells)
        return plot

    def subflow(self, row: int = 0, col: int = 0, rowspan: int = 1, colspan: int = 1, *, style: FlowStyle | None = None, font: FontInput | None = None, background: Color | None = None, caption: str | None = None, label: str | None = None, numbered: bool | None = None) -> Flow:
        """Create a :class:`Flow` occupying the given grid cell(s) and return it.

        ``row``/``col`` are zero-based. The returned :class:`Flow` is sized to
        the cell's ``(height, width)`` (minus any ``caption`` strip), inherits
        font, arrow-style and executable defaults from this figure, and uses
        local cell coordinates.
        """
        x, y, w, h, cells = self._claimCellsWithCaption(row, col, rowspan, colspan, caption, label, numbered, "figure")
        sub_font = resolve_font(font) if font is not None else ((style.font if style is not None else None) or self.default_font)
        flow = Flow(h, w, style=style, font=sub_font, background=background, executables=self.executables)
        if style is None or style.arrow_style is None:
            flow.arrow_style = self.arrow_style
        self._attachPanel(flow, x, y, cells)
        return flow

    def subcanvas(self, row: int = 0, col: int = 0, rowspan: int = 1, colspan: int = 1, *, font: FontInput | None = None, background: Color | None = None, caption: str | None = None, label: str | None = None, numbered: bool | None = None) -> Canvas:
        """Create a plain :class:`Canvas` occupying the given grid cell(s) and return it.

        ``row``/``col`` are zero-based. The returned :class:`Canvas` is sized to
        the cell's ``(height, width)`` (minus any ``caption`` strip) and inherits
        font, arrow-style and executable defaults from this figure.
        """
        x, y, w, h, cells = self._claimCellsWithCaption(row, col, rowspan, colspan, caption, label, numbered, "figure")
        sub_font = resolve_font(font) if font is not None else self.default_font
        canvas = Canvas(h, w, background=background, font=sub_font, executables=self.executables)
        canvas.arrow_style = self.arrow_style
        self._attachPanel(canvas, x, y, cells)
        return canvas

    def placeCanvas(self, canvas: Canvas, row: int = 0, col: int = 0, rowspan: int = 1, colspan: int = 1, *, fit: bool = True, caption: str | None = None, label: str | None = None, numbered: bool | None = None) -> Canvas:
        """Place an existing :class:`Canvas` (``Plot``, ``Flow``, ``Figure`` ...) into grid cell(s).

        When ``fit=True`` (default), ``canvas`` is scaled uniformly to fit
        inside the cell while preserving its aspect ratio, and centered within
        the cell. When ``fit=False``, ``canvas`` is centered at its native size.
        ``caption`` / ``label`` / ``numbered`` attach an optional figure caption
        and cross-reference label. Returns ``canvas``.
        """
        if not isinstance(canvas, Canvas):
            raise TypeError("placeCanvas expects a Canvas instance (Canvas, Plot, Flow, Figure, ...)")
        if canvas is self:
            raise ValueError("cannot place a figure inside itself")
        x, y, w, h, cells = self._claimCellsWithCaption(row, col, rowspan, colspan, caption, label, numbered, "figure")
        scale = min(w / canvas.width, h / canvas.height) if fit else 1.0
        ox = x + (w - canvas.width * scale) / 2
        oy = y + (h - canvas.height * scale) / 2
        self._attachPanel(canvas, ox, oy, cells, scale=scale, fit_cell=fit)
        return canvas

    def subplots(self, *, x_range: Point | Literal["auto"] | None = "auto", y_range: Point | Literal["auto"] | None = "auto", xscale: AxisScale = "linear", yscale: AxisScale = "linear", xbase: Number = 10, ybase: Number = 10, style: PlotStyle | None = None) -> list[list[Plot]]:
        """Fill an empty grid and return a nested list ``axes[row][col]``."""
        return [[self.subplot(r, c, x_range=x_range, y_range=y_range, xscale=xscale, yscale=yscale, xbase=xbase, ybase=ybase, style=style) for c in range(self.cols)] for r in range(self.rows)]

    @property
    def plots(self) -> list[Plot]:
        """All :class:`Plot` subplots in creation order."""
        return [slot.plot for slot in self._slots if isinstance(slot.plot, Plot)]

    def _slotOf(self, plot: Canvas) -> _SubplotSlot:
        """Find a panel slot by identity, raising KeyError for foreign canvases."""
        for slot in self._slots:
            if slot.plot is plot:
                return slot
        raise KeyError("plot is not a subplot of this figure")

    def mapToFigure(self, plot: Canvas, x: Number, y: Number, data: bool = True) -> Point:
        """Convert a point of a child panel (``Plot``, ``Flow`` or ``Canvas``) to figure coordinates.

        When ``plot`` is a :class:`Plot` and ``data=True`` (default), ``(x, y)``
        are data coordinates; otherwise they are the panel's local canvas
        coordinates. A canvas belonging to another figure raises ``KeyError``.
        """
        self._harmonizePlotMargins()
        self._syncSubplotGrowth()
        slot = self._slotOf(plot)
        if data and isinstance(plot, Plot):
            (x, y) = plot.mapToCanvas(x, y)
        if isinstance(plot, (Plot, Flow)):
            x = float(x) + float(plot._left_shift_x)
            y = float(y) + float(plot._top_shift_y)
        return (slot.x + x * slot.scale, slot.y + y * slot.scale)

    def _renderParts(self) -> tuple[list[str], list[str], set[str]]:
        """Collect definitions, drawing markup and used fonts for final serialization."""
        self._harmonizePlotMargins()
        self._syncSubplotGrowth()
        bg = [f'<rect width="{self.width}" height="{self.height}" fill="{self.background}" stroke="none"/>'] if self.background and self.background != "none" else []
        defs, body_items, fonts = list(self.defs), [], set(self.used_fonts)
        separator = '\n<!--svgflow:defs-end-->\n'
        has_fig_leg = bool(self._fig_legend_hits)
        for item in self.contents:
            if not isinstance(item, _SubplotSlot):
                body_items.append(item)
                continue
            if item.caption_spec is not None:
                lines, prefix, body, csize, ccol, cfont, gap = item.caption_spec
                if hasattr(self, "slide_style") or item.fit_cell:
                    cap_cx = item.cell_x + item.cell_w / 2.0
                    tight_flow = (
                        hasattr(self, "slide_style")
                        and isinstance(item.plot, Flow)
                        and getattr(item.plot, "_tight_in_slide", False)
                        and getattr(item.plot, "_used_auto_layout", False)
                    )
                    sole_in_row = tight_flow and sum(
                        1 for sl in self._slots if sl.row == item.row and sl.rowspan == item.rowspan and sl.caption_spec is not None
                    ) == 1
                    if sole_in_row:
                        cap_y = min(
                            item.cell_y + item.cell_h + gap,
                            item.y + float(item.plot.height) * item.scale + gap + 2.0,
                        )
                    else:
                        cap_y = item.cell_y + item.cell_h + gap
                else:
                    eff_w = max(float(item.plot.width) * item.scale, item.cell_w)
                    eff_h = max(float(item.plot.height) * item.scale, item.cell_h)
                    cap_cx = item.x - item.offset_x + eff_w / 2.0
                    cap_y = item.y - item.offset_y + eff_h + gap
                body_items.extend(_svg_caption_lines(lines, prefix, body, cap_cx, cap_y, csize, ccol, cfont))
            sub_defs, sub_contents, sub_fonts = item.plot._renderParts()
            block = '\n'.join(sub_defs) + separator + '\n'.join(sub_contents)
            block = uniquify_svg_ids(block, f'sp{item.index}')
            sub_defs_txt, sub_contents_txt = block.split(separator)
            if has_fig_leg and self._fig_legend_sid_map:
                def _tag_fig_sid(m: re.Match[str]) -> str:
                    """Append shared figure-level series ID attribute ``data-sf-fs`` onto subplot elements."""
                    lsid = int(m.group(1))
                    fid = self._fig_legend_sid_map.get((item.index, lsid))
                    return f'{m.group(0)} data-sf-fs="{fid}"' if fid is not None else m.group(0)
                sub_contents_txt = re.sub(r'data-sf-s="(\d+)"', _tag_fig_sid, sub_contents_txt)
            if sub_defs_txt:
                defs.append(sub_defs_txt)
            transform = (
                f'translate({item.x:.2f} {item.y:.2f})'
                if abs(item.scale - 1.0) < 1e-9
                else f'translate({item.x:.2f} {item.y:.2f}) scale({item.scale:.4f})'
            )
            body_items.append(f'<g transform="{transform}">\n{sub_contents_txt}\n</g>')
            fonts |= sub_fonts
        if has_fig_leg:
            fleg_rects = [
                f'<rect class="sf-leg-hit" data-sf-fleg="{fid}" x="{lx:.2f}" y="{ly:.2f}" width="{lw:.2f}" height="{lh:.2f}" rx="4" fill="#64748b" fill-opacity="0" stroke="none"><title>Click to toggle series \u00b7 Double-click or Alt-click to solo</title></rect>'
                for (lx, ly, lw, lh, fid) in self._fig_legend_hits
            ]
            contents = bg + ['<g class="sf-fig-scope">', *body_items, *fleg_rects, '</g>']
        else:
            contents = bg + body_items
        contents = self._resolveSvgRefs(contents)
        return defs, contents, fonts

    def _resolveSvgRefs(self, contents: list[str]) -> list[str]:
        """Resolve ``{ref:label}`` and ``{cite:key}`` placeholders in serialized SVG fragments."""
        book = self._refBook()
        slide_idx = self._slideIndex()
        cite_strict = getattr(self, "_deck", None) is not None or bool(book.bibliography)
        tips_on = bool(getattr(self, "tooltips", True))
        tag_or_ref = re.compile(r"(<[^>]*>)|\{ref:([A-Za-z0-9_.:-]+)\}|\{cite:([A-Za-z0-9_.,:\s-]+)\}")

        def attr_fmt(entry: RefEntry) -> str:
            """Format a cross-reference safely inside an XML attribute value."""
            return xml_escape(entry.display, {'"': "&quot;"})

        def cite_attr_fmt(entries: list[BibEntry]) -> str:
            """Format a bracketed citation safely inside an XML attribute value."""
            txt = "[" + ", ".join(str(e.number) for e in entries) + "]"
            return xml_escape(txt, {'"': "&quot;"})

        in_fo = False

        def cite_fmt_for(span_tag: str) -> Any:
            """Build an SVG or XHTML citation bracket formatter using ``span_tag``."""
            def _fmt(entries: list[BibEntry]) -> str:
                """Format ``entries`` as clickable ``[1, 2]`` spans with hover tooltips."""
                parts: list[str] = []
                for e in entries:
                    num_txt = xml_escape(str(e.number))
                    can_jump = e.slide_index is not None and e.slide_index != slide_idx
                    goto_attr = f' data-sf-goto="{e.slide_index}"' if can_jump else ""
                    cls = "sf-ref sf-cite" if can_jump else "sf-cite"
                    if tips_on:
                        t_attrs = _tooltip_attrs(e.tooltip_text, header=f"Reference [{e.number}]", cls=cls)
                        parts.append(f"<{span_tag}{goto_attr}{t_attrs}>{num_txt}</{span_tag}>")
                    elif can_jump:
                        parts.append(f'<{span_tag} class="{cls}"{goto_attr}>{num_txt}</{span_tag}>')
                    else:
                        parts.append(num_txt)
                return "[" + ", ".join(parts) + "]"
            return _fmt

        def sub_chunk(match: re.Match[str]) -> str:
            """Replace ``{ref:...}`` or ``{cite:...}`` inside an XML tag or in text content."""
            nonlocal in_fo
            tag = match.group(1)
            if tag is not None:
                if tag.startswith("<foreignObject"):
                    in_fo = True
                elif tag.startswith("</foreignObject"):
                    in_fo = False
                out_tag = book.resolve_string(tag, strict=True, formatter=attr_fmt) if "{ref:" in tag else tag
                if "{cite:" in out_tag:
                    out_tag = book.resolve_citations(out_tag, strict=cite_strict, formatter=cite_attr_fmt)
                return out_tag
            span_tag = "span" if in_fo else "tspan"
            ref_key = match.group(2)
            if ref_key is not None:
                entry = book.labels.get(ref_key)
                if entry is None:
                    raise KeyError(f"unknown reference label {ref_key!r}")
                disp = xml_escape(entry.display)
                if entry.slide_index is not None and entry.slide_index != slide_idx:
                    return f'<{span_tag} class="sf-ref" data-sf-goto="{entry.slide_index}">{disp}</{span_tag}>'
                return disp
            return book.resolve_citations(match.group(0), strict=cite_strict, formatter=cite_fmt_for(span_tag))

        out: list[str] = []
        for frag in contents:
            in_fo = False
            has_tok = ("{ref:" in frag) or ("{cite:" in frag)
            out.append(tag_or_ref.sub(sub_chunk, frag) if has_tok else frag)
        return out

class FlowStyle:
    """Default appearance and layout parameters of nodes and edges in a :class:`Flow`.

    Every ``Flow`` drawing method falls back to these values for arguments
    left as ``None``, so a whole diagram can be restyled in one place::

        flow = Flow(400, 600, style=FlowStyle(node_color="aliceblue", edge_color="gray", arrow_style="stealth"))

    * ``node_shape``/``node_color``/``node_border``/``node_thickness``: node defaults
      (``node_shape="auto"`` sizes rounded rectangles automatically around labels, or
      compact circles for unlabeled vertices).
    * ``text_size``/``text_color``/``text_style``: node label text.
    * ``max_node_width``: automatic balanced word-wrapping threshold for long single-line
      ``"auto"`` node labels (``"auto"`` = ``max(185, 13 * text_size)``; ``None`` disables).
    * ``edge_color``/``edge_thickness``: edge strokes.
    * ``edge_text_size``/``edge_text_color``: edge labels (``None`` size defaults to
      ``0.875 * text_size`` for visual hierarchy; ``None`` color follows ``text_color``).
    * ``edge_halo``: subtle background stroke halo on edge labels (``True`` infers from
      canvas/theme background, ``False``/``None`` disables, or pass an explicit color).
    * ``directed``: optional diagram-wide default arrow direction when omitted per call.
    * ``label_gap``: gap between an edge and its label, in units of the label font size.
    * ``arrow_style``/``arrow_size``: arrowheads (``None`` style = the canvas' :attr:`arrow_style`).
    * ``stub``/``corner_radius``: elbow-edge routing defaults.
    * ``self_loop_size``: default size of self-loops.
    * ``outer_pad``: outer margin preserved when ``Flow`` auto-sizes or expands bounds.
    """

    def __init__(
        self,
        *,
        node_shape: NodeShape = "auto",
        node_color: Color = "#f8fafc",
        node_border: Color = "#1e293b",
        node_thickness: Number = 2,
        text_size: Number = 16,
        text_color: Color = "#0f172a",
        text_style: str | None = None,
        edge_color: Color = "#334155",
        edge_thickness: Number = 2,
        edge_text_size: Number | None = None,
        edge_text_color: Color | None = None,
        label_gap: Number = 0.4,
        arrow_style: ArrowStyle | None = None,
        arrow_size: Number = 1,
        stub: Number = 20,
        corner_radius: Number = 6,
        self_loop_size: Number = 100,
        outer_pad: Number = 12,
        max_node_width: Number | Literal["auto"] | None = "auto",
        edge_halo: Color | bool | None = True,
        directed: Directed | None = None,
        font: FontInput | None = None,
    ) -> None:
        """Store defaults for future node/edge calls; existing SVG is unchanged."""
        self.node_shape = node_shape
        self.node_color = node_color
        self.node_border = node_border
        self.node_thickness = node_thickness
        self.text_size = text_size
        self.text_color = text_color
        self.text_style = text_style
        self.edge_color = edge_color
        self.edge_thickness = edge_thickness
        self.edge_text_size = edge_text_size
        self.edge_text_color = edge_text_color
        self.label_gap = label_gap
        self.arrow_style = arrow_style
        self.arrow_size = arrow_size
        self.stub = stub
        self.corner_radius = corner_radius
        self.self_loop_size = self_loop_size
        self.outer_pad = outer_pad
        self.max_node_width = max_node_width
        self.edge_halo = edge_halo
        self.directed = directed
        self.font: str | None = resolve_font(font)

    @classmethod
    def themes(cls) -> list[str]:
        """Return all built-in flow theme preset names."""
        return list(FLOW_THEMES)

    @classmethod
    def theme(cls, name: FlowThemeName = "default", **overrides: Any) -> "FlowStyle":
        """Build a flow style from a named color preset in :data:`FLOW_THEMES`.

        Available presets: ``"default"``, ``"ocean"``, ``"forest"``, ``"sunset"``,
        ``"slate"``, ``"lavender"``, ``"minimal"``, ``"rose"``, ``"nord"``,
        ``"earth"``, ``"solarized"``, ``"midnight"``, ``"carbon"``, ``"dracula"``.
        Keyword ``overrides`` replace
        any preset fields (e.g. ``node_shape=("rectangle", 60, 120, 10)``).
        """
        if name not in FLOW_THEMES:
            raise ValueError(f"unknown flow theme {name!r}; available themes: {', '.join(FLOW_THEMES)}")
        values = dict(FLOW_THEMES[name])
        values.update(overrides)
        return cls(**values)

    def copy(self, **overrides: Any) -> "FlowStyle":
        """Return a copy with some attributes replaced."""
        values = dict(self.__dict__)
        values.update(overrides)
        return FlowStyle(**values)

    def __repr__(self) -> str:
        """Return the style class name and current keyword field values."""
        args = ', '.join(f'{k}={v!r}' for k, v in self.__dict__.items())
        return f'FlowStyle({args})'


class Flow(Canvas):
    """A Canvas with named nodes, automatic sizing/bounds protection, and routed edges.

    Pass explicit ``Flow(height, width)`` or omit dimensions (``Flow()`` /
    ``height="auto", width="auto"``) to size the SVG automatically around its
    nodes, loops, and edge labels. Even when explicit dimensions are given,
    ``auto_bounds=True`` (default) shifts and expands the canvas automatically
    whenever self-loops, curved arcs, feedback elbows, or labels exceed any edge.
    """

    def __init__(
        self,
        height: Number | Literal["auto"] = "auto",
        width: Number | Literal["auto"] = "auto",
        *,
        style: FlowStyle | None = None,
        font: FontInput | None = None,
        background: Color | None = None,
        auto_bounds: bool = True,
        executables: ExecutablePaths | None = None,
    ) -> None:
        """Create an empty flow-diagram canvas whose defaults come from ``style``."""
        resolved_style = style if style is not None else FlowStyle()
        eff_font = resolve_font(font) if font is not None else resolved_style.font
        auto_h = self._isAutoDim(height)
        auto_w = self._isAutoDim(width)
        if isinstance(height, str) and not auto_h:
            raise ValueError(f"height must be a positive number or 'auto', got {height!r}")
        if isinstance(width, str) and not auto_w:
            raise ValueError(f"width must be a positive number or 'auto', got {width!r}")
        init_h = 240.0 if auto_h else height
        init_w = 640.0 if auto_w else width
        Canvas.__init__(self, init_h, init_w, background=background, font=eff_font, executables=executables)
        self.style = resolved_style
        self.nodes: dict[str, dict[str, Any]] = {}
        self.groups: dict[str, dict[str, Any]] = {}
        self.auto_bounds: bool = bool(auto_bounds)
        self._auto_height: bool = auto_h
        self._auto_width: bool = auto_w
        self._base_height: Number = init_h
        self._base_width: Number = init_w
        self._left_shift_x: float = 0.0
        self._top_shift_y: float = 0.0
        self._parent_figure: Figure | None = None
        self._static_bounds: list[tuple[float, float, float, float]] = []
        self._static_edge_segs: list[tuple[Point, Point]] = []
        self._static_label_boxes: list[tuple[float, float, float, float]] = []
        self._pair_edge_curvatures: dict[tuple[str, str], list[tuple[str, str, float]]] = {}
        self._elbow_records: list[dict[str, Any]] = []
        self._groups: list[dict[str, Any]] = []
        self._group_cursor: int = 0
        self._batch_depth: int = 0

    @contextlib.contextmanager
    def batch(self) -> Iterator["Flow"]:
        """Defer elbow routing and label placement until the ``with flow.batch():`` block exits.

        Inside a batch block, nodes and edges may be added in any order (including
        calling :meth:`addElbowEdge` before :meth:`addNode`), and routing + label
        placement execute in a single pass when the outermost batch exits.
        """
        self._batch_depth += 1
        try:
            yield self
        except BaseException:
            self._batch_depth = max(0, self._batch_depth - 1)
            raise
        self._batch_depth = max(0, self._batch_depth - 1)
        if self._batch_depth == 0 and self._elbow_records:
            self._rebuildAllElbows()

    def _defaultEdgeTextSize(self) -> float:
        """Return the effective default edge-label font size from :attr:`style`."""
        s = self.style
        if s.edge_text_size is not None:
            return float(s.edge_text_size)
        return round(0.875 * float(s.text_size), 2)

    def _edgeDefaults(
        self,
        color: Color | None,
        thickness: Number | None,
        text_color: Color | None,
        text_size: Number | None,
        arrow_size: Number | None,
        arrow_style: ArrowStyle | None,
    ) -> tuple[Color, Number, Color, Number, Number, ArrowStyle | None]:
        """Resolve omitted edge stroke, label and arrow values from FlowStyle."""
        s = self.style
        return (
            s.edge_color if color is None else color,
            s.edge_thickness if thickness is None else thickness,
            (s.edge_text_color or s.text_color) if text_color is None else text_color,
            self._defaultEdgeTextSize() if text_size is None else text_size,
            s.arrow_size if arrow_size is None else arrow_size,
            s.arrow_style if arrow_style is None else arrow_style,
        )

    def _requireNode(self, *ids: str) -> None:
        """Raise KeyError if any supplied node ID has not been registered."""
        for node_id in ids:
            if node_id not in self.nodes:
                raise KeyError(f'node {node_id} does not exist')

    @staticmethod
    def _isAutoDim(val: Any) -> bool:
        """Return True when a dimension should be sized automatically."""
        return val is None or (isinstance(val, str) and val.strip().lower() == 'auto')

    def _resolveAutoWrapWidth(self, text_size: Number) -> float | None:
        """Return the max single-line text width before auto-sized labels wrap cleanly."""
        mw = getattr(self.style, "max_node_width", "auto")
        if mw is None or mw is False:
            return None
        if isinstance(mw, str):
            if mw.strip().lower() == "auto":
                return max(185.0, 13.0 * float(text_size))
            raise ValueError(f"max_node_width must be a positive number, 'auto', or None, got {mw!r}")
        return max(32.0, float(mw))

    def _wrapNodeLabel(
        self,
        label: Any | None,
        text_size: Number,
        text_style: str | None = None,
        *,
        fixed_inner_w: float | None = None,
        auto_max_w: float | None = None,
        force_multiline: bool = False,
        latex: bool = False,
    ) -> Any | None:
        """Wrap ``label`` to fit ``fixed_inner_w`` or balance long ``"auto"`` labels."""
        if label is None or latex:
            return label
        size = float(text_size)
        font = self.default_font
        bold, italic = is_bold(None), is_italic(text_style)

        if fixed_inner_w is not None:
            limit = max(18.0, float(fixed_inner_w))
            raw_lines = [str(t) for t in label] if isinstance(label, (list, tuple)) else str(label).split("\n")
            if all(_measure_text_width(ln, size, font, bold, italic) <= limit + 0.5 for ln in raw_lines):
                return label
            out_lines: list[str] = []
            for ln in raw_lines:
                if _measure_text_width(ln, size, font, bold, italic) <= limit + 0.5:
                    out_lines.append(ln)
                else:
                    out_lines.extend(_wrap_text_math_aware(ln, size, limit, font, bold, italic))
            return out_lines

        if auto_max_w is not None and auto_max_w > 0:
            limit = max(24.0, float(auto_max_w))
            if isinstance(label, (list, tuple)) or "\n" in str(label):
                if not force_multiline:
                    return label
                raw_lines = [str(t) for t in label] if isinstance(label, (list, tuple)) else str(label).split("\n")
                if all(_measure_text_width(ln, size, font, bold, italic) <= limit + 0.5 for ln in raw_lines):
                    return label
                out_multi: list[str] = []
                for ln in raw_lines:
                    if _measure_text_width(ln, size, font, bold, italic) <= limit + 0.5:
                        out_multi.append(ln)
                    else:
                        out_multi.extend(_wrap_text_math_aware(ln, size, limit, font, bold, italic))
                return out_multi

            s_lbl = str(label)
            raw_w = _measure_text_width(s_lbl, size, font, bold, italic)
            if raw_w <= limit + 0.5:
                return label
            init_lines = _wrap_text_math_aware(s_lbl, size, limit, font, bold, italic)
            k = len(init_lines)
            if k <= 1:
                return label
            lo = max(24.0, raw_w / k)
            hi = limit
            best = init_lines
            for _ in range(9):
                mid = 0.5 * (lo + hi)
                cand = _wrap_text_math_aware(s_lbl, size, mid, font, bold, italic)
                if len(cand) <= k:
                    best = cand
                    hi = mid
                else:
                    lo = mid
            return best
        return label

    def _nodeTextBox(self, label: Any | None, text_size: Number, text_style: str | None = None, latex: bool = False) -> tuple[float, float, float, float]:
        """Return ``(box_h, box_w, text_h, text_w)`` for ``label`` with font-relative padding."""
        size = float(text_size)
        if label is None:
            text_w, text_h = 0.0, 1.2 * size
        elif latex:
            _, w, h = tex2svg(str(label), self.curr_latex_eq_num, executables=self.executables)
            scale = size / 16.0
            text_w, text_h = float(w) * scale, float(h) * scale
        else:
            font = self.default_font
            bold, italic = is_bold(None), is_italic(text_style)
            lines = self._textLines(label, size, font, bold, italic, None)
            if any(("$" in ln or "\\(" in ln or "\\[" in ln) and has_math_tokens(ln) for ln in lines):
                metrics = [_measure_line_metrics(ln, size, font, bold, italic) for ln in lines]
                text_w = max((m[0] for m in metrics), default=0.0)
                text_h = sum(max(1.2 * size, m[1] + m[2] + 0.22 * size) for m in metrics)
            else:
                line_widths = [text_width(line, size, font, bold, italic) for line in lines]
                text_w = max(line_widths, default=0.0)
                text_h = len(lines) * 1.2 * size
        pad_x = 0.6 * size
        pad_y = 0.4 * size
        return text_h + 2 * pad_y, text_w + 2 * pad_x, text_h, text_w

    def _measureEdgeLabelSpan(
        self,
        label: Any | None,
        text_size: Number,
        text_style: str | None = None,
        latex: bool = False,
    ) -> tuple[float, float]:
        """Return ``(width, height)`` of an edge label without padding."""
        if label is None or str(label) == "":
            return (0.0, 0.0)
        size = float(text_size)
        if latex:
            try:
                _, w, h = tex2svg(str(label), self.curr_latex_eq_num, executables=self.executables)
                scale = size / 16.0
                return (float(w) * scale, float(h) * scale)
            except (FileNotFoundError, RuntimeError):
                return (max(size, 0.52 * len(str(label)) * size), 1.25 * size)
        font = self.default_font
        bold, italic = is_bold(None), is_italic(text_style)
        lines = self._textLines(label, size, font, bold, italic, None)
        if any(("$" in ln or "\\(" in ln or "\\[" in ln) and has_math_tokens(ln) for ln in lines):
            metrics = [_measure_line_metrics(ln, size, font, bold, italic) for ln in lines]
            w = max((m[0] for m in metrics), default=0.0)
            h = sum(max(1.2 * size, m[1] + m[2] + 0.18 * size) for m in metrics)
            return (w, h)
        w = max((text_width(line, size, font, bold, italic) for line in lines), default=0.0)
        h = len(lines) * 1.2 * size
        return (w, h)

    def _flowTextBounds(
        self,
        label: Any,
        x: Number,
        y: Number,
        size: Number,
        *,
        rotation: Number = 0,
        anchor: TextAnchor = "middle",
        baseline: str = "middle",
        text_style: str | None = None,
        latex: bool = False,
    ) -> tuple[float, float, float, float]:
        """Return ``(x_min, y_min, x_max, y_max)`` for a flow node or edge label."""
        w, h = self._measureEdgeLabelSpan(label, size, text_style, latex)
        if anchor == "start":
            lx0, lx1 = 0.0, w
        elif anchor == "end":
            lx0, lx1 = -w, 0.0
        else:
            lx0, lx1 = -w / 2.0, w / 2.0
        if baseline == "hanging":
            ly0, ly1 = 0.0, h
        elif baseline in ("text-top", "auto"):
            ly0, ly1 = -h, 0.0
        else:
            ly0, ly1 = -h / 2.0, h / 2.0
        theta = math.radians(float(rotation))
        ct, st = math.cos(theta), math.sin(theta)
        fx, fy = float(x), float(y)
        xs = [fx + lx * ct - ly * st for lx in (lx0, lx1) for ly in (ly0, ly1)]
        ys = [fy + lx * st + ly * ct for lx in (lx0, lx1) for ly in (ly0, ly1)]
        return (min(xs), min(ys), max(xs), max(ys))

    def _edgeHaloColor(self) -> Color | None:
        """Resolve the subtle stroke-halo color for edge labels, or ``None`` when disabled."""
        halo = getattr(self.style, "edge_halo", True)
        if halo is False or halo is None:
            return None
        if isinstance(halo, str):
            return None if halo.strip().lower() == "none" else halo
        if self.background and self.background != "none" and not str(self.background).startswith("url("):
            return self.background
        if self._parent_figure is not None:
            pbg = getattr(self._parent_figure, "background", None)
            if pbg and pbg != "none" and not str(pbg).startswith("url("):
                return pbg
            slide_st = getattr(self._parent_figure, "slide_style", None)
            if slide_st is not None and slide_st.background and slide_st.background != "none":
                return slide_st.background
        nc = str(self.style.node_color or "").strip().lower()
        if nc.startswith("#") and len(nc) in (4, 7):
            try:
                r, g, b = _parse_rgb_stop(nc)
                lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
                if lum < 0.35:
                    return "#0f172a"
            except ValueError:
                pass
        return "#ffffff"

    def _applyEdgeLabelHalo(self, start_idx: int) -> None:
        """Inject a subtle ``paint-order: stroke`` background knockout onto edge ``<text>`` elements."""
        halo_col = self._edgeHaloColor()
        if not halo_col:
            return
        safe_col = xml_escape(str(halo_col), {'"': "&quot;"})
        halo_attrs = (
            f' stroke="{safe_col}" stroke-width="3.6" stroke-linejoin="round"'
            f' stroke-linecap="round" paint-order="stroke" style="paint-order:stroke fill"'
        )
        for i in range(max(0, start_idx), len(self.contents)):
            el = self.contents[i]
            if isinstance(el, str) and el.startswith("<text"):
                pos = el.find(" transform=")
                if pos > 0:
                    self.contents[i] = el[:pos] + halo_attrs + el[pos:]

    def _recordStaticBounds(self, x0: Number, y0: Number, x1: Number, y1: Number) -> None:
        """Record a non-elbow bounding box and synchronize canvas dimensions."""
        vals = (float(x0), float(y0), float(x1), float(y1))
        if all(np.isfinite(v) for v in vals):
            self._static_bounds.append((min(vals[0], vals[2]), min(vals[1], vals[3]), max(vals[0], vals[2]), max(vals[1], vals[3])))
            self._syncFlowBounds()

    def _syncFlowBounds(self) -> None:
        """Update shifts and dimensions when elements exceed canvas edges or dimensions are ``'auto'``."""
        if not self.auto_bounds and not (self._auto_width or self._auto_height):
            return
        boxes = list(self._static_bounds) + [rec["bounds"] for rec in self._elbow_records if "bounds" in rec]
        if not boxes:
            return
        min_x = min(b[0] for b in boxes)
        min_y = min(b[1] for b in boxes)
        max_x = max(b[2] for b in boxes)
        max_y = max(b[3] for b in boxes)

        pad = float(getattr(self.style, "outer_pad", 12.0))
        guard = min(2.0, pad)
        old_w, old_h = float(self.width), float(self.height)
        old_dx, old_dy = self._left_shift_x, self._top_shift_y

        tight_slide = bool(getattr(self, "_tight_in_slide", False) and getattr(self, "_used_auto_layout", False))

        if self._auto_width or tight_slide:
            dx = round(pad - min_x, 2)
            new_w: Number = round(max(40.0, (max_x - min_x) + 2.0 * pad), 2)
        elif self.auto_bounds:
            base_w = float(self._base_width)
            dx = round(pad - min_x, 2) if min_x < guard - 0.25 else 0.0
            req_r = (max_x + dx + pad) if max_x > base_w - guard + 0.25 else (base_w + dx)
            cand_w = max(base_w + dx, req_r)
            new_w = self._base_width if (dx == 0.0 and abs(cand_w - base_w) <= 0.25) else round(cand_w, 2)
        else:
            dx = 0.0
            new_w = self._base_width

        if self._auto_height or tight_slide:
            dy = round(pad - min_y, 2)
            new_h: Number = round(max(40.0, (max_y - min_y) + 2.0 * pad), 2)
        elif self.auto_bounds:
            base_h = float(self._base_height)
            dy = round(pad - min_y, 2) if min_y < guard - 0.25 else 0.0
            req_b = (max_y + dy + pad) if max_y > base_h - guard + 0.25 else (base_h + dy)
            cand_h = max(base_h + dy, req_b)
            new_h = self._base_height if (dy == 0.0 and abs(cand_h - base_h) <= 0.25) else round(cand_h, 2)
        else:
            dy = 0.0
            new_h = self._base_height

        self._left_shift_x = dx
        self._top_shift_y = dy
        self.width = new_w
        self.height = new_h
        if (
            self._parent_figure is not None
            and (
                abs(float(new_w) - old_w) > 0.25
                or abs(float(new_h) - old_h) > 0.25
                or abs(dx - old_dx) > 0.25
                or abs(dy - old_dy) > 0.25
            )
        ):
            self._parent_figure._syncSubplotGrowth()

    def _renderParts(self) -> tuple[list[str], list[str], set[str]]:
        """Serialize flow defs, contents (translated when auto-bounds shifted origin), and used fonts."""
        self._syncFlowBounds()
        defs, contents, fonts = Canvas._renderParts(self)
        if not self.contents:
            return defs, contents, fonts
        dx, dy = float(self._left_shift_x), float(self._top_shift_y)
        if abs(dx) <= 1e-6 and abs(dy) <= 1e-6:
            return defs, contents, fonts
        has_bg = bool(self.background and self.background != "none")
        prefix = contents[:1] if has_bg else []
        body = contents[1:] if has_bg else contents
        return defs, prefix + [f'<g transform="translate({dx:.2f} {dy:.2f})">', *body, "</g>"], fonts

    @staticmethod
    def _quadBounds(p0: Point, c: Point, p1: Point) -> tuple[float, float, float, float]:
        """Return exact ``(x_min, y_min, x_max, y_max)`` for a quadratic Bezier segment."""
        xs = [float(p0[0]), float(p1[0])]
        ys = [float(p0[1]), float(p1[1])]
        for axis, acc in ((0, xs), (1, ys)):
            a, b, d = float(p0[axis]), float(c[axis]), float(p1[axis])
            denom = a - 2.0 * b + d
            if abs(denom) > 1e-9:
                t = (a - b) / denom
                if 0.0 < t < 1.0:
                    mt = 1.0 - t
                    acc.append(mt * mt * a + 2.0 * mt * t * b + t * t * d)
        return (min(xs), min(ys), max(xs), max(ys))

    def _resolveNodeShapeSpec(
        self,
        shape: NodeShape | None,
        label: Any | None,
        *,
        for_layout: bool = False,
    ) -> tuple[tuple[Any, ...], bool]:
        """Resolve ``shape`` (including ``None`` and ``'auto'``) into ``(shape_tuple, is_auto_alias)``."""
        s = self.style
        eff = s.node_shape if shape is None else shape
        if isinstance(eff, str):
            if eff.strip().lower() == 'auto':
                base = s.node_shape
                if (isinstance(base, str) and base.strip().lower() == 'auto') or (
                    for_layout and base == ('circle', 20)
                ):
                    if not for_layout and (label is None or (isinstance(label, str) and label == "")):
                        return ('circle', 20), False
                    return ('rectangle', 'auto', 'auto', 10), True
                base_type = base if isinstance(base, str) else base[0]
                if base_type == 'rectangle' and not isinstance(base, str) and len(base) >= 4:
                    return ('rectangle', 'auto', 'auto', base[3]), True
                return (base_type, 'auto'), True
            return (eff,), False
        return tuple(eff), False

    def _computeNodeGeometry(
        self,
        shape: NodeShape | None,
        label: Any | None,
        text_size: Number,
        text_style: str | None,
        latex: bool,
        *,
        max_auto_text_w: float | None = None,
        force_wrap: bool = False,
        for_layout: bool = False,
    ) -> dict[str, Any]:
        """Single source of truth for Flow node label wrapping, resolved shape tuple, and outer dimensions."""
        shape_tup, is_auto = self._resolveNodeShapeSpec(shape, label, for_layout=for_layout)
        node_type = shape_tup[0]
        eff_wrap_w = self._resolveAutoWrapWidth(text_size) if max_auto_text_w is None else max_auto_text_w
        default_rect_corner = 10 if for_layout else 0

        if node_type == 'circle':
            raw_r = shape_tup[1] if len(shape_tup) >= 2 else 'auto'
            if self._isAutoDim(raw_r):
                is_auto = True
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=eff_wrap_w, force_multiline=force_wrap, latex=latex
                )
                box_h, box_w, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                r = float(np.hypot(box_w, box_h) / 2.0)
            else:
                r = float(raw_r)
                inner_w = max(18.0, 2.0 * r / math.sqrt(2.0) - 0.8 * float(text_size))
                wrapped_lbl = self._wrapNodeLabel(label, text_size, text_style, fixed_inner_w=inner_w, latex=latex)
            return {
                'type': 'circle',
                'resolved_shape': ('circle', r),
                'r': r,
                'w': 2.0 * r,
                'h': 2.0 * r,
                'label': wrapped_lbl,
                'is_auto': is_auto,
            }

        if node_type == 'rectangle':
            if len(shape_tup) == 1 or (len(shape_tup) == 2 and self._isAutoDim(shape_tup[1])):
                raw_h, raw_w, corner = 'auto', 'auto', default_rect_corner
            else:
                raw_h, raw_w = shape_tup[1], shape_tup[2]
                corner = shape_tup[3] if len(shape_tup) >= 4 else 0
            if self._isAutoDim(raw_w):
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=eff_wrap_w, force_multiline=force_wrap, latex=latex
                )
            else:
                inner_w = max(18.0, float(raw_w) - 1.2 * float(text_size))
                wrapped_lbl = self._wrapNodeLabel(label, text_size, text_style, fixed_inner_w=inner_w, latex=latex)
            if self._isAutoDim(raw_h) or self._isAutoDim(raw_w):
                is_auto = True
                box_h, box_w, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                h = box_h if self._isAutoDim(raw_h) else raw_h
                w = box_w if self._isAutoDim(raw_w) else raw_w
            else:
                h, w = raw_h, raw_w
                if wrapped_lbl is not None and isinstance(wrapped_lbl, list) and len(wrapped_lbl) > 1:
                    _, _, text_h, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                    h = max(float(h), text_h + 0.6 * float(text_size))
            return {
                'type': 'rectangle',
                'resolved_shape': ('rectangle', float(h), float(w), corner),
                'rx': corner,
                'w': w,
                'h': h,
                'label': wrapped_lbl,
                'is_auto': is_auto,
            }

        if node_type == 'stadium':
            if len(shape_tup) == 1 or (len(shape_tup) == 2 and self._isAutoDim(shape_tup[1])):
                raw_h, raw_w = 'auto', 'auto'
            else:
                raw_h, raw_w = shape_tup[1], shape_tup[2]
            if self._isAutoDim(raw_w):
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=eff_wrap_w, force_multiline=force_wrap, latex=latex
                )
            else:
                est_h = float(text_size) * 2.0 if self._isAutoDim(raw_h) else float(raw_h)
                r_est = 0.5 * min(est_h, float(raw_w))
                yh_est = min(0.92 * r_est, 0.5 * max(float(text_size), est_h - 0.8 * float(text_size)))
                cap_est = 2.0 * (r_est - math.sqrt(max(r_est * r_est - yh_est * yh_est, 0.0)))
                inner_w = max(18.0, float(raw_w) - cap_est - 1.2 * float(text_size))
                wrapped_lbl = self._wrapNodeLabel(label, text_size, text_style, fixed_inner_w=inner_w, latex=latex)
            if self._isAutoDim(raw_h) or self._isAutoDim(raw_w):
                is_auto = True
                box_h, box_w, text_h, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                h = box_h if self._isAutoDim(raw_h) else raw_h
                r_cap = float(h) / 2.0
                cap_inset = 2.0 * (r_cap - float(np.sqrt(max(r_cap ** 2 - (text_h / 2.0) ** 2, 0.0))))
                w = max(box_w + cap_inset, float(h)) if self._isAutoDim(raw_w) else raw_w
            else:
                h, w = raw_h, raw_w
                if wrapped_lbl is not None and isinstance(wrapped_lbl, list) and len(wrapped_lbl) > 1:
                    _, _, text_h, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                    h = max(float(h), text_h + 0.6 * float(text_size))
            corner = min(h, w) / 2
            return {
                'type': 'stadium',
                'resolved_shape': ('stadium', float(h), float(w)),
                'rx': corner,
                'w': w,
                'h': h,
                'label': wrapped_lbl,
                'is_auto': is_auto,
            }

        if node_type == 'diamond':
            if len(shape_tup) == 1 or (len(shape_tup) == 2 and self._isAutoDim(shape_tup[1])):
                raw_h, raw_w = 'auto', 'auto'
            else:
                raw_h, raw_w = shape_tup[1], shape_tup[2]
            if self._isAutoDim(raw_w):
                d_max_w = eff_wrap_w if (eff_wrap_w is None or force_wrap) else max(120.0, 0.72 * eff_wrap_w)
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=d_max_w, force_multiline=force_wrap, latex=latex
                )
            else:
                inner_w = max(18.0, float(raw_w) / 1.86 - 1.15 * float(text_size))
                wrapped_lbl = self._wrapNodeLabel(label, text_size, text_style, fixed_inner_w=inner_w, latex=latex)
            if self._isAutoDim(raw_h) or self._isAutoDim(raw_w):
                is_auto = True
                box_h, box_w, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                h = 1.86 * box_h if self._isAutoDim(raw_h) else raw_h
                w = 1.86 * box_w if self._isAutoDim(raw_w) else raw_w
            else:
                h, w = raw_h, raw_w
                if wrapped_lbl is not None and isinstance(wrapped_lbl, list) and len(wrapped_lbl) > 1:
                    box_h, _, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                    h = max(float(h), 1.86 * box_h)
            return {
                'type': 'diamond',
                'resolved_shape': ('diamond', float(h), float(w)),
                'w': w,
                'h': h,
                'label': wrapped_lbl,
                'is_auto': is_auto,
            }

        if node_type == 'ellipse':
            if len(shape_tup) == 1 or (len(shape_tup) == 2 and self._isAutoDim(shape_tup[1])):
                raw_a, raw_b = 'auto', 'auto'
            else:
                raw_a, raw_b = shape_tup[1], shape_tup[2]
            if self._isAutoDim(raw_a):
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=eff_wrap_w, force_multiline=force_wrap, latex=latex
                )
            else:
                inner_w = max(18.0, 2.0 * float(raw_a) / math.sqrt(2.0) - 0.8 * float(text_size))
                wrapped_lbl = self._wrapNodeLabel(label, text_size, text_style, fixed_inner_w=inner_w, latex=latex)
            if self._isAutoDim(raw_a) or self._isAutoDim(raw_b):
                is_auto = True
                box_h, box_w, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                a = float(box_w / np.sqrt(2.0)) if self._isAutoDim(raw_a) else raw_a
                b = float(box_h / np.sqrt(2.0)) if self._isAutoDim(raw_b) else raw_b
            else:
                a, b = raw_a, raw_b
            return {
                'type': 'ellipse',
                'resolved_shape': ('ellipse', float(a), float(b)),
                'a': a,
                'b': b,
                'w': 2 * a,
                'h': 2 * b,
                'label': wrapped_lbl,
                'is_auto': is_auto,
            }

        if node_type in ('parallelogram', 'paralellogram'):
            if len(shape_tup) == 1 or (len(shape_tup) == 2 and self._isAutoDim(shape_tup[1])):
                raw_d1, raw_d2, ang_deg = 'auto', 'auto', 60
            else:
                raw_d1, raw_d2 = shape_tup[1], shape_tup[2]
                ang_deg = shape_tup[3] if len(shape_tup) >= 4 else 60
            angle = ang_deg * np.pi / 180
            if self._isAutoDim(raw_d1) and self._isAutoDim(raw_d2):
                is_auto = True
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=eff_wrap_w, force_multiline=force_wrap, latex=latex
                )
                box_h, box_w, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                h_p = float(box_h)
                v_p = float(box_w) / 2.0
                u_p = v_p + 0.28 * h_p
                d1 = float(math.hypot(2.0 * u_p, h_p))
                d2 = float(math.hypot(2.0 * v_p, h_p))
                cos_a = max(-0.99999999, min(0.99999999, (4.0 * u_p * v_p - h_p * h_p) / max(d1 * d2, 1e-9)))
                angle = math.acos(cos_a)
                ang_out = math.degrees(angle)
            elif self._isAutoDim(raw_d1) or self._isAutoDim(raw_d2):
                is_auto = True
                wrapped_lbl = self._wrapNodeLabel(
                    label, text_size, text_style, auto_max_w=eff_wrap_w, force_multiline=force_wrap, latex=latex
                )
                box_h, box_w, _, _ = self._nodeTextBox(wrapped_lbl, text_size, text_style, latex)
                u_d1, u_d2 = 4.0 / 3.0, 1.0
                u_a = np.sqrt((u_d1 / 2) ** 2 + (u_d2 / 2) ** 2 - u_d1 * u_d2 * np.cos(angle) / 2)
                u_b = np.sqrt((u_d1 / 2) ** 2 + (u_d2 / 2) ** 2 + u_d1 * u_d2 * np.cos(angle) / 2)
                u_w = np.abs(u_d1 ** 2 - u_d2 ** 2) / (4 * u_b)
                u_h = np.sqrt(u_a ** 2 + u_w ** 2)
                u_u = np.sqrt(max(u_d1 ** 2 - u_h ** 2, 0.0)) / 2
                u_v = np.sqrt(max(u_d2 ** 2 - u_h ** 2, 0.0)) / 2
                inscribed_w = max(2 * min(u_u, u_v), 1e-6)
                scale = max(box_h / max(u_h, 1e-6), box_w / inscribed_w)
                d1 = float(u_d1 * scale) if self._isAutoDim(raw_d1) else raw_d1
                d2 = float(u_d2 * scale) if self._isAutoDim(raw_d2) else raw_d2
                ang_out = float(ang_deg)
            else:
                d1, d2 = raw_d1, raw_d2
                ang_out = float(ang_deg)
                wrapped_lbl = label
            a = np.sqrt((d1 / 2) ** 2 + (d2 / 2) ** 2 - d1 * d2 * np.cos(angle) / 2)
            b = np.sqrt((d1 / 2) ** 2 + (d2 / 2) ** 2 + d1 * d2 * np.cos(angle) / 2)
            w_aux = np.abs(d1 ** 2 - d2 ** 2) / (4 * b)
            h = np.sqrt(a ** 2 + w_aux ** 2)
            u = np.sqrt(d1 ** 2 - h ** 2) / 2
            v = np.sqrt(d2 ** 2 - h ** 2) / 2
            if not (self._isAutoDim(raw_d1) or self._isAutoDim(raw_d2)):
                inscribed_w = max(18.0, 2.0 * float(min(u, v)) - 0.8 * float(text_size))
                wrapped_lbl = self._wrapNodeLabel(label, text_size, text_style, fixed_inner_w=inscribed_w, latex=latex)
            return {
                'type': 'parallelogram',
                'resolved_shape': ('parallelogram', float(d1), float(d2), ang_out),
                'u': u,
                'v': v,
                'w': 2 * max(u, v),
                'h': h,
                'label': wrapped_lbl,
                'is_auto': is_auto,
            }

        raise ValueError(
            f"invalid node shape {node_type}: supported node shapes are: circle, rectangle, stadium, diamond, ellipse, parallelogram"
        )

    def _wrapFlowTooltip(
        self,
        start_idx: int,
        tooltip: str | tuple[str | None, str] | None,
        *,
        default_header: Any | None = None,
        latex_header: bool = False,
        accent_color: Color | None = None,
        hit_element: str | None = None,
    ) -> None:
        """Wrap elements appended since ``start_idx`` in an interactive tooltip ``<g>`` when ``tooltip`` is set."""
        if tooltip is None or tooltip is False:
            return
        if isinstance(tooltip, tuple) and len(tooltip) == 2:
            hdr = None if tooltip[0] is None else str(tooltip[0])
            body = "" if tooltip[1] is None else str(tooltip[1])
        else:
            body = str(tooltip)
            if default_header is not None and not latex_header:
                if isinstance(default_header, (list, tuple)):
                    hdr = " ".join(str(t).strip() for t in default_header if str(t).strip())
                else:
                    hdr = " ".join(line.strip() for line in str(default_header).splitlines() if line.strip())
                hdr = hdr or None
            else:
                hdr = None
        if not body:
            return
        attrs = _tooltip_attrs(body, header=hdr, color=accent_color, cls="sf-mark")
        inner = ([hit_element] if hit_element else []) + self.contents[start_idx:]
        self.contents[start_idx:] = [f"<g{attrs}>\n" + "\n".join(inner) + "\n</g>"]

    def addNode(self, id: str, x: Number, y: Number, shape: NodeShape | None = None, label: Any | None = None, color: Color | None = None, border: Color | None = None, thickness: Number | None = None, opacity: Number = 1, text_color: Color | None = None, text_size: Number | None = None, text_style: str | None = None, latex: bool = False, *, tooltip: str | tuple[str | None, str] | None = None) -> None:
        """Add a uniquely named node centered at canvas point ``(x, y)``.

        Supported shape tuples are ``('circle', radius)``,
        ``('rectangle', height, width[, corner_radius])``,
        ``('stadium', height, width)`` (pill shape),
        ``('diamond', height, width)`` (rhombus decision node),
        ``('ellipse', horizontal_radius, vertical_radius)``, and
        ``('parallelogram', diagonal1, diagonal2, angle_degrees)``.
        The legacy spelling ``'paralellogram'`` is also accepted. Diagonals
        and angle must describe a nondegenerate shape. Duplicate IDs raise
        ``KeyError``; unknown shapes raise ``ValueError``.

        Pass ``'auto'`` for any dimension (the default in :class:`FlowStyle`)
        to size the node automatically from ``label``'s measured font metrics
        with balanced wrapping for long single-line labels. When a fixed width
        is supplied, over-wide labels automatically wrap to fit inside the node.
        """
        if id in self.nodes:
            raise KeyError(f'another node with id: {id} already exists')
        s = self.style
        color = s.node_color if color is None else color
        border = s.node_border if border is None else border
        thickness = s.node_thickness if thickness is None else thickness
        text_color = s.text_color if text_color is None else text_color
        text_size = s.text_size if text_size is None else text_size
        text_style = s.text_style if text_style is None else text_style
        geom = self._computeNodeGeometry(shape, label, text_size, text_style, latex, for_layout=False)
        node_type = geom['type']
        label = geom['label']
        start_idx = len(self.contents)
        fx, fy = float(x), float(y)
        th_half = float(thickness) / 2.0

        if node_type == 'circle':
            r = geom['r']
            self.nodes[id] = {'x': x, 'y': y, 'r': r, 'h': 2 * r, 'w': 2 * r, 'label': label, 'type': 'circle'}
            self.addCircle(x, y, r, color, border, thickness, opacity)
            nb = (fx - r - th_half, fy - r - th_half, fx + r + th_half, fy + r + th_half)
        elif node_type in ('rectangle', 'stadium'):
            h, w, corner = geom['h'], geom['w'], geom['rx']
            self.nodes[id] = {'x': x, 'y': y, 'h': h, 'w': w, 'rx': corner, 'label': label, 'type': node_type}
            self.addRectangle(h, w, x - w / 2, y - h / 2, color=color, border=border, thickness=thickness, opacity=opacity, corner_radius=corner)
            nb = (fx - float(w) / 2 - th_half, fy - float(h) / 2 - th_half, fx + float(w) / 2 + th_half, fy + float(h) / 2 + th_half)
        elif node_type == 'diamond':
            h, w = geom['h'], geom['w']
            points = [(x, y - h / 2), (x + w / 2, y), (x, y + h / 2), (x - w / 2, y)]
            self.nodes[id] = {'points': points, 'x': x, 'y': y, 'h': h, 'w': w, 'label': label, 'type': 'diamond'}
            self.addPolygon(points, color=color, border=border, thickness=thickness, opacity=opacity)
            nb = (fx - float(w) / 2 - th_half, fy - float(h) / 2 - th_half, fx + float(w) / 2 + th_half, fy + float(h) / 2 + th_half)
        elif node_type == 'ellipse':
            a, b = geom['a'], geom['b']
            self.nodes[id] = {'x': x, 'y': y, 'a': a, 'b': b, 'h': 2 * b, 'w': 2 * a, 'label': label, 'type': 'ellipse'}
            self.addEllipse(x, y, a, b, color=color, border=border, thickness=thickness, opacity=opacity)
            nb = (fx - float(a) - th_half, fy - float(b) - th_half, fx + float(a) + th_half, fy + float(b) + th_half)
        else:
            h, u, v = geom['h'], geom['u'], geom['v']
            p1 = (x + u, y - h / 2)
            p2 = (x + v, y + h / 2)
            p3 = (x - u, y + h / 2)
            p4 = (x - v, y - h / 2)
            self.nodes[id] = {'points': [p1, p2, p3, p4], 'x': x, 'y': y, 'h': h, 'w': 2 * max(u, v), 'label': label, 'type': 'parallelogram'}
            self.addPolygon(self.nodes[id]['points'], color=color, border=border, thickness=thickness, opacity=opacity)
            pxs = [float(pt[0]) for pt in (p1, p2, p3, p4)]
            pys = [float(pt[1]) for pt in (p1, p2, p3, p4)]
            nb = (min(pxs) - th_half, min(pys) - th_half, max(pxs) + th_half, max(pys) + th_half)

        bx0, by0, bx1, by1 = nb
        if label is not None:
            if latex:
                self.addLaTeX(label, x, y, scale=(text_size) / 16, color=text_color)
            else:
                self.addText(label, x, y, color=text_color, size=text_size, style=text_style)
            tb0, tb1, tb2, tb3 = self._flowTextBounds(label, x, y, text_size, text_style=text_style, latex=latex)
            bx0, by0 = min(bx0, tb0), min(by0, tb1)
            bx1, by1 = max(bx1, tb2), max(by1, tb3)
        accent = border if (border and border != 'none') else color
        self._wrapFlowTooltip(start_idx, tooltip, default_header=label, latex_header=latex, accent_color=accent)
        self._recordStaticBounds(bx0, by0, bx1, by1)
        if self._elbow_records and self._batch_depth == 0:
            self._rebuildAllElbows()

    def _nodeBBox(self, node_id: str, pad: float = 0.0) -> tuple[float, float, float, float]:
        """Return ``(x0, y0, x1, y1)`` bounding box of ``node_id`` expanded by ``pad``."""
        node = self.nodes[node_id]
        cx, cy = float(node['x']), float(node['y'])
        ntype = node['type']
        if ntype == 'circle':
            hw = hh = float(node['r'])
        elif ntype == 'ellipse':
            hw, hh = float(node['a']), float(node['b'])
        else:
            hw, hh = float(node['w']) / 2.0, float(node['h']) / 2.0
        p = float(pad)
        return (cx - hw - p, cy - hh - p, cx + hw + p, cy + hh + p)

    def _getIntersectionWithContainer(self, node_id: str, theta: Number) -> Point:
        """Intersect a center ray with a node outline, including rounded corners."""
        theta = (theta + 90) % (360) - 90
        if node_id not in self.nodes:
            raise KeyError(f"node {node_id} does not exist")
        node = self.nodes[node_id]
        x, y = node['x'], node['y']
        ux, uy = np.cos(theta * np.pi / 180), np.sin(theta * np.pi / 180)

        if node['type'] == 'circle':
            r = node['r']
            x1, y1 = x + r * ux, y + r * uy
        elif node['type'] in ('rectangle', 'stadium'):
            h, w = node['h'], node['w']
            tx = (w / 2) / abs(ux) if abs(ux) > 1e-12 else np.inf
            ty = (h / 2) / abs(uy) if abs(uy) > 1e-12 else np.inf
            t = min(tx, ty)
            x1, y1 = x + t * ux, y + t * uy
            r = min(node.get('rx', 0), w / 2, h / 2)
            if r > 0:
                ix, iy = w / 2 - r, h / 2 - r
                dx, dy = x1 - x, y1 - y
                if abs(dx) > ix + 1e-9 and abs(dy) > iy + 1e-9:
                    ccx, ccy = x + np.sign(dx) * ix, y + np.sign(dy) * iy
                    fx, fy = x - ccx, y - ccy
                    b = fx * ux + fy * uy
                    t = -b + np.sqrt(max(b * b - (fx * fx + fy * fy - r * r), 0.0))
                    x1, y1 = x + t * ux, y + t * uy
        elif node['type'] == 'diamond':
            h, w = node['h'], node['w']
            t = 1.0 / (2.0 * abs(ux) / w + 2.0 * abs(uy) / h)
            x1, y1 = x + t * ux, y + t * uy
        elif node['type'] == 'ellipse':
            a, b = node['a'], node['b']
            r = a * b / np.hypot(b * ux, a * uy)
            x1, y1 = x + r * ux, y + r * uy
        elif node['type'] == 'parallelogram':
            points = node['points']
            (x1, y1) = self._computeInteresctionWithConvexPolygon(x, y, theta, points)
        else:
            raise ValueError(f"invalid node shape {node['type']}: supported node shapes are: circle, rectangle, stadium, diamond, ellipse, parallelogram")
        return (x1, y1)

    def addEdge(self, node1: str, node2: str, label: Any | None = None, curvature: Number = 0, color: Color | None = None, thickness: Number | None = None, dashed: bool = False, directed: Directed | None = None, opacity: Number = 1, text_color: Color | None = None, text_size: Number | None = None, text_style: str | None = None, latex: bool = False, *, arrow_size: Number | None = None, arrow_style: ArrowStyle | None = None, tooltip: str | tuple[str | None, str] | None = None) -> None:
        """Connect distinct nodes with a straight or quadratic curved edge.

        ``curvature`` offsets the control point from the center-to-center
        chord midpoint. Endpoints lie on the node outlines in the directions
        of that control point, then a new curve is drawn between them.
        ``directed`` defaults to ``style.directed`` (or ``False`` when unset).
        """
        self._requireNode(node1, node2)
        if node1 == node2:
            raise KeyError('can not add self edge using addEdge - use addSelfEdge instead')
        eff_directed: Directed = (False if self.style.directed is None else self.style.directed) if directed is None else directed
        color, thickness, text_color, text_size, arrow_size, arrow_style = self._edgeDefaults(color, thickness, text_color, text_size, arrow_size, arrow_style)
        gap = self.style.label_gap
        start_idx = len(self.contents)
        hit_w = max(12.0, float(thickness) + 8.0)
        pad_s = max(float(thickness), 3.0)

        (x1, y1) = (self.nodes[node1]['x'], self.nodes[node1]['y'])
        (x2, y2) = (self.nodes[node2]['x'], self.nodes[node2]['y'])
        pair_key = (node1, node2) if node1 < node2 else (node2, node1)
        prior_pair = self._pair_edge_curvatures.setdefault(pair_key, [])
        eff_curv = float(curvature)
        if any(abs(eff_curv - pc) < 12.0 for _, _, pc in prior_pair):
            if abs(eff_curv) > 1e-6 and all(abs(-eff_curv - pc) >= 12.0 for _, _, pc in prior_pair):
                eff_curv = -eff_curv
            else:
                for cand_c in (36.0, -36.0, 64.0, -64.0, 92.0, -92.0):
                    if all(abs(cand_c - pc) >= 12.0 for _, _, pc in prior_pair):
                        eff_curv = cand_c
                        break
        prior_pair.append((node1, node2, eff_curv))

        if abs(eff_curv) <= 1e-9:
            theta = self._getRot(x1, y1, x2, y2)
            (a1, b1) = self._getIntersectionWithContainer(node1, theta)
            (a2, b2) = self._getIntersectionWithContainer(node2, 180 + theta)
            seg_len = float(math.hypot(float(a2) - float(a1), float(b2) - float(b1)))
            eff_label = self._compactEdgeLabelForSpan(label, seg_len - 8.0, text_size, text_style, latex)
            prior_segs_snap = list(self._static_edge_segs)
            self._static_edge_segs.append(((float(a1), float(b1)), (float(a2), float(b2))))
            self.addLine(a1, b1, a2, b2, color, thickness, dashed, eff_directed, opacity, None, text_color, text_size, text_style, arrow_size, latex, arrow_style=arrow_style, label_gap=gap)
            bx0, by0 = min(float(a1), float(a2)) - pad_s, min(float(b1), float(b2)) - pad_s
            bx1, by1 = max(float(a1), float(a2)) + pad_s, max(float(b1), float(b2)) + pad_s
            if eff_label is not None:
                rot = theta if -90 < theta < 90 else theta - 180
                ux, uy = float(np.sin(np.deg2rad(rot))), float(-np.cos(np.deg2rad(rot)))
                g_px = float(text_size) * float(gap)
                node_boxes = [self._nodeBBox(nid, 3.0) for nid in self.nodes]
                if self._groups:
                    for g in self._groups:
                        hb = g.get("header_box")
                        if hb is not None:
                            node_boxes.append((hb[0] - 2.0, hb[1] - 2.0, hb[2] + 2.0, hb[3] + 2.0))
                t_cands = (0.5, 0.34, 0.66, 0.24, 0.76) if seg_len >= 64.0 else (0.5,)
                best_sl: tuple[float, float, str, tuple[float, float, float, float]] | None = None
                best_s_score = float("inf")
                for tf in t_cands:
                    px_s = float(a1) + tf * (float(a2) - float(a1))
                    py_s = float(b1) + tf * (float(b2) - float(b1))
                    for s_mult, b_mode, side_pen in ((1.0, "text-top", 0.0), (-1.0, "hanging", 24.0)):
                        lx_s = px_s + s_mult * g_px * ux
                        ly_s = py_s + s_mult * g_px * uy
                        tb_s = self._flowTextBounds(
                            eff_label, lx_s, ly_s, text_size, rotation=rot, anchor="middle",
                            baseline="auto" if b_mode == "text-top" else b_mode, text_style=text_style, latex=latex
                        )
                        pad_tb = (tb_s[0] - 2.0, tb_s[1] - 1.5, tb_s[2] + 2.0, tb_s[3] + 1.5)
                        sc_s = side_pen + 34.0 * abs(tf - 0.5)
                        for plb in self._static_label_boxes:
                            ov_l = self._boxOverlapArea(pad_tb, plb)
                            if ov_l > 0.0:
                                sc_s += 9000.0 + 25.0 * ov_l
                        for nb in node_boxes:
                            ov_n = self._boxOverlapArea(pad_tb, nb)
                            if ov_n > 0.0:
                                sc_s += 2800.0 + 14.0 * ov_n
                        for qa, qb in prior_segs_snap:
                            if self._segHitsBox(qa, qb, tb_s):
                                sc_s += 650.0
                        if sc_s < best_s_score:
                            best_s_score = sc_s
                            best_sl = (lx_s, ly_s, b_mode, tb_s)
                assert best_sl is not None
                lx, ly, b_mode, tb = best_sl
                lbl_idx = len(self.contents)
                if latex:
                    self.addLaTeX(eff_label, lx, ly, scale=text_size / 16, rot=rot, baseline=b_mode, anchor="middle", color=text_color)
                else:
                    self.addText(eff_label, lx, ly, text_color, rot, "auto" if b_mode == "text-top" else b_mode, "middle", text_size, text_style)
                    self._applyEdgeLabelHalo(lbl_idx)
                self._static_label_boxes.append(tb)
                bx0, by0, bx1, by1 = min(bx0, tb[0]), min(by0, tb[1]), max(bx1, tb[2]), max(by1, tb[3])
            hit_el = f'<line x1="{a1:.2f}" y1="{b1:.2f}" x2="{a2:.2f}" y2="{b2:.2f}" stroke="#000000" stroke-opacity="0" stroke-width="{hit_w:.1f}" fill="none"/>'
        else:
            (cx, cy) = self._getControlPoint(x1, y1, x2, y2, eff_curv)
            (a1, b1) = self._getIntersectionWithContainer(node1, self._getRot(x1, y1, cx, cy))
            (a2, b2) = self._getIntersectionWithContainer(node2, self._getRot(x2, y2, cx, cy))
            prior_segs_snap = list(self._static_edge_segs)
            n_chords = 6
            prev_qp = (float(a1), float(b1))
            for k_c in range(1, n_chords + 1):
                tc = k_c / n_chords
                mtc = 1.0 - tc
                qpx = mtc * mtc * float(a1) + 2.0 * mtc * tc * float(cx) + tc * tc * float(a2)
                qpy = mtc * mtc * float(b1) + 2.0 * mtc * tc * float(cy) + tc * tc * float(b2)
                self._static_edge_segs.append((prev_qp, (qpx, qpy)))
                prev_qp = (qpx, qpy)
            self._strokeSegments([[(a1, b1), (cx, cy), (a2, b2)]], color, thickness, False, 'none', opacity, eff_directed, dashed, arrow_size, arrow_style)
            qb0, qb1, qb2, qb3 = self._quadBounds((a1, b1), (cx, cy), (a2, b2))
            bx0, by0, bx1, by1 = qb0 - pad_s, qb1 - pad_s, qb2 + pad_s, qb3 + pad_s
            if label is not None:
                nx, ny = self._perpUnit(a1, b1, a2, b2)
                offset = (cx - (a1 + a2) / 2) * nx + (cy - (b1 + b2) / 2) * ny
                out_side = 1.0 if offset >= 0 else -1.0
                extra = float(text_size) * float(gap)
                node_boxes = [self._nodeBBox(nid, 3.0) for nid in self.nodes]
                if self._groups:
                    for g in self._groups:
                        hb = g.get("header_box")
                        if hb is not None:
                            node_boxes.append((hb[0] - 2.0, hb[1] - 2.0, hb[2] + 2.0, hb[3] + 2.0))
                best_cl: tuple[float, float, float, str, tuple[float, float, float, float]] | None = None
                best_c_score = float("inf")
                for t_param in (0.5, 0.30, 0.70, 0.22, 0.78):
                    mt = 1.0 - t_param
                    bx_t = mt * mt * float(a1) + 2.0 * mt * t_param * float(cx) + t_param * t_param * float(a2)
                    by_t = mt * mt * float(b1) + 2.0 * mt * t_param * float(cy) + t_param * t_param * float(b2)
                    tx_d = 2.0 * mt * (float(cx) - float(a1)) + 2.0 * t_param * (float(a2) - float(cx))
                    ty_d = 2.0 * mt * (float(cy) - float(b1)) + 2.0 * t_param * (float(b2) - float(cy))
                    t_len = math.hypot(tx_d, ty_d)
                    if t_len < 1e-6:
                        alpha_t = self._getRot(a1, b1, a2, b2)
                        pnx, pny = float(nx), float(ny)
                    else:
                        alpha_t = math.degrees(math.atan2(ty_d, tx_d))
                        # Unit normal aligned with chord _perpUnit direction
                        cand_nx, cand_ny = ty_d / t_len, -tx_d / t_len
                        if cand_nx * float(nx) + cand_ny * float(ny) < 0:
                            cand_nx, cand_ny = -cand_nx, -cand_ny
                        pnx, pny = cand_nx, cand_ny
                    rot_t = alpha_t if -90 < alpha_t < 90 else (alpha_t - 180 if alpha_t >= 90 else alpha_t + 180)
                    ux, uy = float(np.sin(np.deg2rad(rot_t))), float(-np.cos(np.deg2rad(rot_t)))
                    for s_mult, side_pen in ((out_side, 0.0), (-out_side, 95.0)):
                        ox, oy = s_mult * pnx, s_mult * pny
                        b_mode = "text-top" if ox * ux + oy * uy > 0 else "hanging"
                        lx_c = bx_t + ox * extra
                        ly_c = by_t + oy * extra
                        tb_c = self._flowTextBounds(
                            label, lx_c, ly_c, text_size, rotation=rot_t, anchor="middle", baseline=b_mode, text_style=text_style, latex=latex
                        )
                        pad_tb = (tb_c[0] - 2.0, tb_c[1] - 1.5, tb_c[2] + 2.0, tb_c[3] + 1.5)
                        sc_c = side_pen + 38.0 * abs(t_param - 0.5)
                        for plb in self._static_label_boxes:
                            ov_l = self._boxOverlapArea(pad_tb, plb)
                            if ov_l > 0.0:
                                sc_c += 9000.0 + 25.0 * ov_l
                        for nb in node_boxes:
                            ov_n = self._boxOverlapArea(pad_tb, nb)
                            if ov_n > 0.0:
                                sc_c += 2800.0 + 14.0 * ov_n
                        for qa, qb in prior_segs_snap:
                            if self._segHitsBox(qa, qb, tb_c):
                                sc_c += 650.0
                        if sc_c < best_c_score:
                            best_c_score = sc_c
                            best_cl = (lx_c, ly_c, rot_t, b_mode, tb_c)
                assert best_cl is not None
                lx, ly, rot, b_mode, tb = best_cl
                lbl_idx = len(self.contents)
                if latex:
                    self.addLaTeX(label, lx, ly, scale=(text_size) / 16, rot=rot, baseline=b_mode, anchor="middle", color=text_color)
                else:
                    self.addText(label, lx, ly, text_color, rot, "auto" if b_mode == "text-top" else b_mode, "middle", text_size, text_style)
                    self._applyEdgeLabelHalo(lbl_idx)
                self._static_label_boxes.append(tb)
                bx0, by0, bx1, by1 = min(bx0, tb[0]), min(by0, tb[1]), max(bx1, tb[2]), max(by1, tb[3])
            hit_el = f'<path d="M{a1:.2f} {b1:.2f} Q{cx:.2f} {cy:.2f} {a2:.2f} {b2:.2f}" stroke="#000000" stroke-opacity="0" stroke-width="{hit_w:.1f}" fill="none"/>'
        self._wrapFlowTooltip(start_idx, tooltip, default_header=label, latex_header=latex, accent_color=color, hit_element=hit_el)
        self._recordStaticBounds(bx0, by0, bx1, by1)
        if self._elbow_records and self._batch_depth == 0:
            self._syncElbowMarkupAndLabels()

    def addSelfEdge(self, node: str, theta1: Number = 60, theta2: Number = 120, curvature: Number | None = None, label: Any | None = None, color: Color | None = None, thickness: Number | None = None, dashed: bool = False, directed: Directed | None = None, opacity: Number = 1, text_color: Color | None = None, text_size: Number | None = None, text_style: str | None = None, arrow_size: Number | None = None, latex: bool = False, *, port: Port | None = None, arrow_style: ArrowStyle | None = None, tooltip: str | tuple[str | None, str] | None = None) -> None:
        """Add a self-loop leaving ``node`` at angle ``theta1`` and returning at ``theta2`` (or centered on ``port='N'|'S'|'E'|'W'``)."""
        self._requireNode(node)
        if port is not None:
            p_up = port.upper()
            if p_up == "N":
                theta1, theta2 = -120, -60
            elif p_up == "S":
                theta1, theta2 = 60, 120
            elif p_up == "E":
                theta1, theta2 = -30, 30
            elif p_up == "W":
                theta1, theta2 = 150, 210
            else:
                raise ValueError(f"invalid port {port!r}: supported ports are N, S, E, W")
        eff_directed: Directed = (False if self.style.directed is None else self.style.directed) if directed is None else directed
        color, thickness, text_color, text_size, arrow_size, arrow_style = self._edgeDefaults(color, thickness, text_color, text_size, arrow_size, arrow_style)
        size = abs(self.style.self_loop_size if curvature is None else curvature)
        start_idx = len(self.contents)

        u1 = np.array([np.cos(np.deg2rad(theta1)), np.sin(np.deg2rad(theta1))])
        u2 = np.array([np.cos(np.deg2rad(theta2)), np.sin(np.deg2rad(theta2))])
        bisector = u1 + u2
        spread = float(np.hypot(*bisector))
        if spread < 1e-6:
            mid = np.deg2rad((theta1 + theta2) / 2)
            out = np.array([np.cos(mid), np.sin(mid)])
        else:
            out = bisector / spread

        node_d = self.nodes[node]
        ntype = node_d["type"]
        ang_diff = abs(((float(theta2) - float(theta1) + 180.0) % 360.0) - 180.0)
        if ntype != "circle" and 1e-3 < ang_diff <= 105.0 and (abs(float(out[0])) >= 0.985 or abs(float(out[1])) >= 0.985):
            half_ang_rad = math.radians(min(40.0, 0.5 * ang_diff))
            if abs(float(out[1])) >= 0.985:
                c_port = "N" if float(out[1]) < 0 else "S"
                if ntype == "parallelogram":
                    p1_p, p2_p, p3_p, p4_p = node_d["points"]
                    if c_port == "N":
                        cx_f = 0.5 * (float(p4_p[0]) + float(p1_p[0]))
                        hw_f = 0.36 * abs(float(p1_p[0]) - float(p4_p[0]))
                    else:
                        cx_f = 0.5 * (float(p3_p[0]) + float(p2_p[0]))
                        hw_f = 0.36 * abs(float(p2_p[0]) - float(p3_p[0]))
                elif ntype in ("rectangle", "stadium"):
                    cx_f = float(node_d["x"])
                    rx_c = (
                        0.5 * min(float(node_d["w"]), float(node_d["h"]))
                        if ntype == "stadium"
                        else min(float(node_d.get("rx", 0.0)), 0.5 * float(node_d["w"]))
                    )
                    hw_f = max(8.0, 0.5 * float(node_d["w"]) - 0.75 * rx_c)
                else:
                    cx_f = float(node_d["x"])
                    w_eff = float(node_d["w"] if ntype == "diamond" else 2.0 * node_d["a"])
                    hw_f = 0.34 * w_eff
                dx_nat = 0.5 * float(node_d["h"]) * math.tan(half_ang_rad)
                dx_loop = min(hw_f, max(8.5, dx_nat))
                x_1, x_2 = (cx_f - dx_loop, cx_f + dx_loop) if float(u1[0]) <= float(u2[0]) else (cx_f + dx_loop, cx_f - dx_loop)
                p1 = np.array(self._portPointAtTransverse(node, c_port, x_1), dtype=float)
                p2 = np.array(self._portPointAtTransverse(node, c_port, x_2), dtype=float)
            else:
                c_port = "E" if float(out[0]) > 0 else "W"
                cy_f = float(node_d["y"])
                if ntype == "parallelogram":
                    hh_f = 0.36 * float(node_d["h"])
                elif ntype == "rectangle":
                    rx_c = min(float(node_d.get("rx", 0.0)), 0.5 * float(node_d["h"]))
                    hh_f = max(7.0, 0.5 * float(node_d["h"]) - 0.75 * rx_c)
                elif ntype == "stadium":
                    hh_f = 0.34 * float(node_d["h"])
                else:
                    h_eff = float(node_d["h"] if ntype == "diamond" else 2.0 * node_d["b"])
                    hh_f = 0.34 * h_eff
                dy_nat = 0.5 * float(node_d["h"]) * math.tan(half_ang_rad)
                dy_loop = min(hh_f, max(7.5, dy_nat))
                y_1, y_2 = (cy_f - dy_loop, cy_f + dy_loop) if float(u1[1]) <= float(u2[1]) else (cy_f + dy_loop, cy_f - dy_loop)
                p1 = np.array(self._portPointAtTransverse(node, c_port, y_1), dtype=float)
                p2 = np.array(self._portPointAtTransverse(node, c_port, y_2), dtype=float)
        else:
            p1 = np.array(self._getIntersectionWithContainer(node, theta1), dtype=float)
            p2 = np.array(self._getIntersectionWithContainer(node, theta2), dtype=float)

        L = size / (0.75 * max(spread, 0.5))
        c1, c2 = p1 + L * u1, p2 + L * u2
        self._strokeSegments([[tuple(p1), tuple(c1), tuple(c2), tuple(p2)]], color, thickness, False, 'none', opacity, eff_directed, dashed, arrow_size, arrow_style)

        ts = np.linspace(0.0, 1.0, 21)[:, None]
        mts = 1.0 - ts
        curve_pts = (mts ** 3) * p1 + 3.0 * (mts ** 2) * ts * c1 + 3.0 * mts * (ts ** 2) * c2 + (ts ** 3) * p2
        for ca, cb in zip(curve_pts[::4][:-1], curve_pts[::4][1:]):
            self._static_edge_segs.append(((float(ca[0]), float(ca[1])), (float(cb[0]), float(cb[1]))))
        pad_s = max(float(thickness), 3.0)
        bx0, by0 = float(np.min(curve_pts[:, 0])) - pad_s, float(np.min(curve_pts[:, 1])) - pad_s
        bx1, by1 = float(np.max(curve_pts[:, 0])) + pad_s, float(np.max(curve_pts[:, 1])) + pad_s

        if label is not None:
            apex = 0.125 * p1 + 0.375 * c1 + 0.375 * c2 + 0.125 * p2
            lx, ly = apex + out * (text_size * self.style.label_gap + thickness / 2)
            if abs(out[1]) >= abs(out[0]):
                anchor: TextAnchor = 'middle'
                baseline, latex_baseline = ('auto', 'text-top') if out[1] < 0 else ('hanging', 'hanging')
            else:
                anchor = 'start' if out[0] > 0 else 'end'
                baseline = latex_baseline = 'middle'
            lbl_idx = len(self.contents)
            if latex:
                self.addLaTeX(label, lx, ly, scale=text_size / 16, baseline=latex_baseline, anchor=anchor, color=text_color)
            else:
                self.addText(label, lx, ly, text_color, baseline=baseline, anchor=anchor, size=text_size, style=text_style)
                self._applyEdgeLabelHalo(lbl_idx)
            tb = self._flowTextBounds(label, float(lx), float(ly), text_size, anchor=anchor, baseline=baseline, text_style=text_style, latex=latex)
            self._static_label_boxes.append(tb)
            bx0, by0, bx1, by1 = min(bx0, tb[0]), min(by0, tb[1]), max(bx1, tb[2]), max(by1, tb[3])
        hit_w = max(12.0, float(thickness) + 8.0)
        hit_el = f'<path d="M{p1[0]:.2f} {p1[1]:.2f} C{c1[0]:.2f} {c1[1]:.2f} {c2[0]:.2f} {c2[1]:.2f} {p2[0]:.2f} {p2[1]:.2f}" stroke="#000000" stroke-opacity="0" stroke-width="{hit_w:.1f}" fill="none"/>'
        self._wrapFlowTooltip(start_idx, tooltip, default_header=label, latex_header=latex, accent_color=color, hit_element=hit_el)
        self._recordStaticBounds(bx0, by0, bx1, by1)
        if self._elbow_records and self._batch_depth == 0:
            self._syncElbowMarkupAndLabels()

    # ------------------------------------------------------------------ #
    # Elbow (orthogonal) edges — obstacle-aware routing & port spreading
    # ------------------------------------------------------------------ #

    _PORT_DIRS = {'E': (1, 0), 'S': (0, 1), 'W': (-1, 0), 'N': (0, -1)}
    _PORT_ANGLES = {'E': 0, 'S': 90, 'W': 180, 'N': 270}

    def getPort(self, node: str, port: Port) -> Point:
        """Return a canvas-space boundary point on port N/S/E/W."""
        if node not in self.nodes:
            raise KeyError(f'node {node} does not exist')
        port_u = port.upper()
        if port_u not in self._PORT_ANGLES:
            raise ValueError(f"invalid port {port_u!r}: supported ports are N, S, E, W")
        (px, py) = self._getIntersectionWithContainer(node, self._PORT_ANGLES[port_u])
        return (float(px), float(py))

    def _portPointWithSlot(self, node_id: str, port: str, slot_idx: int, slot_count: int) -> Point:
        """Return an outline attachment point spread cleanly across ``port`` when shared by multiple edges."""
        if slot_count <= 1:
            return self.getPort(node_id, port)  # type: ignore[arg-type]
        node = self.nodes[node_id]
        ntype = node['type']
        px, py = self.getPort(node_id, port)  # type: ignore[arg-type]

        # Semicircular caps of a stadium node: place slots directly along the circular arc!
        if ntype == 'stadium':
            h_s, w_s = float(node['h']), float(node['w'])
            cx_s, cy_s = float(node['x']), float(node['y'])
            if port in ('E', 'W') and w_s >= h_s - 1e-6:
                r_cap = 0.5 * h_s
                span_y = min(0.66 * r_cap, max(5.5 * (slot_count - 1), 0.32 * (slot_count - 1) * r_cap))
                frac = -1.0 + 2.0 * (slot_idx / (slot_count - 1))
                dy = frac * span_y
                dx_cap = (0.5 * w_s - r_cap) + math.sqrt(max(r_cap * r_cap - dy * dy, 0.0))
                sgn = 1.0 if port == 'E' else -1.0
                return (cx_s + sgn * dx_cap, cy_s + dy)
            if port in ('N', 'S') and h_s > w_s + 1e-6:
                r_cap = 0.5 * w_s
                span_x = min(0.66 * r_cap, max(5.5 * (slot_count - 1), 0.32 * (slot_count - 1) * r_cap))
                frac = -1.0 + 2.0 * (slot_idx / (slot_count - 1))
                dx = frac * span_x
                dy_cap = (0.5 * h_s - r_cap) + math.sqrt(max(r_cap * r_cap - dx * dx, 0.0))
                sgn = 1.0 if port == 'S' else -1.0
                return (cx_s + dx, cy_s + sgn * dy_cap)

        if ntype in ('rectangle', 'stadium'):
            rx = float(node.get('rx', 0.0))
            flat_half = (
                max(5.5, float(node['h']) / 2.0 - 0.80 * rx)
                if port in ('E', 'W')
                else max(5.5, float(node['w']) / 2.0 - 0.80 * rx)
            )
            min_half_need = min(0.82 * flat_half, 5.2 * (slot_count - 1))
            span_px = max(min_half_need, min(0.72, 0.28 * (slot_count - 1)) * flat_half)
            frac = -1.0 + 2.0 * (slot_idx / (slot_count - 1))
            if port in ('E', 'W'):
                return (px, py + frac * span_px)
            return (px + frac * span_px, py)

        if ntype == 'parallelogram':
            p1_p, p2_p, p3_p, p4_p = node['points']
            frac = -1.0 + 2.0 * (slot_idx / (slot_count - 1))
            if port in ('E', 'W'):
                h_p = float(node['h'])
                half_span = min(
                    0.36 * h_p,
                    max(6.5 * (slot_count - 1), 0.30 * (slot_count - 1) * (0.5 * h_p)),
                )
                return self._portPointAtTransverse(node_id, port, float(node['y']) + frac * half_span)
            if port == 'N':
                mx_f = 0.5 * (float(p4_p[0]) + float(p1_p[0]))
                w_f = abs(float(p1_p[0]) - float(p4_p[0]))
            else:
                mx_f = 0.5 * (float(p3_p[0]) + float(p2_p[0]))
                w_f = abs(float(p2_p[0]) - float(p3_p[0]))
            half_span = min(
                0.38 * w_f,
                max(6.5 * (slot_count - 1), 0.28 * (slot_count - 1) * (0.5 * w_f)),
            )
            return self._portPointAtTransverse(node_id, port, mx_f + frac * half_span)

        # Curved or skew shapes: adapt angular spread to node radius/width so small circles separate >= 11px
        # while large circles/ellipses stay neatly clustered near the cardinal pole.
        face_span = float(node['h']) if port in ('E', 'W') else float(node['w'])
        eff_r = max(6.0, 0.5 * face_span)
        target_half_px = min(0.68 * eff_r, max(5.8 * (slot_count - 1), 0.22 * (slot_count - 1) * eff_r))
        half_deg = min(40.0, max(10.5 * min(slot_count - 1, 3), math.degrees(math.asin(min(0.92, target_half_px / eff_r)))))
        frac = -1.0 + 2.0 * (slot_idx / (slot_count - 1))
        base_ang = float(self._PORT_ANGLES[port])
        if port == 'E':
            ang = base_ang + half_deg * frac
        elif port == 'W':
            ang = base_ang - half_deg * frac
        elif port == 'S':
            ang = base_ang - half_deg * frac
        else:  # 'N'
            ang = base_ang + half_deg * frac
        ix, iy = self._getIntersectionWithContainer(node_id, ang)
        return (float(ix), float(iy))

    def _autoPorts(self, node1: str, node2: str) -> tuple[str, str]:
        """Choose facing cardinal ports along the dominant center displacement."""
        dx = self.nodes[node2]['x'] - self.nodes[node1]['x']
        dy = self.nodes[node2]['y'] - self.nodes[node1]['y']
        if dx < 0 and abs(dy) >= 0.5 * abs(dx):
            return ('S', 'N') if dy >= 0 else ('N', 'S')
        if abs(dx) >= abs(dy):
            return ('E', 'W') if dx >= 0 else ('W', 'E')
        return ('S', 'N') if dy >= 0 else ('N', 'S')

    @staticmethod
    def _portFacing(px: Number, py: Number, qx: Number, qy: Number) -> str:
        """Return the cardinal side at p that most directly faces q."""
        dx, dy = qx - px, qy - py
        if abs(dx) >= abs(dy):
            return 'E' if dx >= 0 else 'W'
        return 'S' if dy >= 0 else 'N'

    @staticmethod
    def _segHitsBox(p1: Point, p2: Point, box: tuple[float, float, float, float]) -> bool:
        """Return True if segment ``p1 -> p2`` passes through the interior of ``box``."""
        bx0, by0, bx1, by1 = box
        bx0 += 1e-5
        by0 += 1e-5
        bx1 -= 1e-5
        by1 -= 1e-5
        if bx0 >= bx1 or by0 >= by1:
            return False
        x1, y1 = float(p1[0]), float(p1[1])
        x2, y2 = float(p2[0]), float(p2[1])
        if abs(y1 - y2) < 1e-6:
            y = 0.5 * (y1 + y2)
            if not (by0 < y < by1):
                return False
            return max(min(x1, x2), bx0) < min(max(x1, x2), bx1)
        if abs(x1 - x2) < 1e-6:
            x = 0.5 * (x1 + x2)
            if not (bx0 < x < bx1):
                return False
            return max(min(y1, y2), by0) < min(max(y1, y2), by1)
        # General Liang-Barsky clip test for non-orthogonal segments.
        dx, dy = x2 - x1, y2 - y1
        t0, t1 = 0.0, 1.0
        for p_val, q_val in ((-dx, x1 - bx0), (dx, bx1 - x1), (-dy, y1 - by0), (dy, by1 - y1)):
            if abs(p_val) < 1e-12:
                if q_val <= 0:
                    return False
            else:
                r = q_val / p_val
                if p_val < 0:
                    if r > t1:
                        return False
                    if r > t0:
                        t0 = r
                else:
                    if r < t0:
                        return False
                    if r < t1:
                        t1 = r
        return t0 < t1

    @staticmethod
    def _collinearOverlapLen(
        a1: Point,
        a2: Point,
        b1: Point,
        b2: Point,
        tol: float = 10.0,
    ) -> float:
        """Return parallel overlap length if two axis-aligned segments run within ``tol`` of each other."""
        ax1, ay1, ax2, ay2 = float(a1[0]), float(a1[1]), float(a2[0]), float(a2[1])
        bx1, by1, bx2, by2 = float(b1[0]), float(b1[1]), float(b2[0]), float(b2[1])
        if abs(ay1 - ay2) < 1e-5 and abs(by1 - by2) < 1e-5 and abs(ay1 - by1) < tol:
            ov = min(max(ax1, ax2), max(bx1, bx2)) - max(min(ax1, ax2), min(bx1, bx2))
            return max(0.0, ov)
        if abs(ax1 - ax2) < 1e-5 and abs(bx1 - bx2) < 1e-5 and abs(ax1 - bx1) < tol:
            ov = min(max(ay1, ay2), max(by1, by2)) - max(min(ay1, ay2), min(by1, by2))
            return max(0.0, ov)
        return 0.0

    def _compactEdgeLabelForSpan(
        self,
        label: Any | None,
        avail_w: float,
        text_size: Number,
        text_style: str | None = None,
        latex: bool = False,
    ) -> Any | None:
        """Balanced-wrap a multi-word single-line edge label onto 2 lines when wider than ``avail_w``."""
        if label is None or latex or not isinstance(label, str) or "\n" in label:
            return label
        s_lbl = label.strip()
        if " " not in s_lbl or avail_w <= 20.0:
            return label
        lw, _ = self._measureEdgeLabelSpan(s_lbl, text_size, text_style, False)
        if lw <= avail_w + 2.0:
            return label
        font = self.default_font
        size = float(text_size)
        bold, italic = is_bold(None), is_italic(text_style)
        target_w = max(avail_w, 0.54 * lw)
        wrapped = _wrap_text_math_aware(s_lbl, size, target_w, font, bold, italic)
        if 2 <= len(wrapped) <= 2:
            new_w = max(_measure_text_width(ln, size, font, bold, italic) for ln in wrapped)
            if new_w < lw * 0.82:
                return "\n".join(wrapped)
        return label

    def _priorElbowSegments(self, exclude_idx: int | None = None) -> list[tuple[Point, Point]]:
        """Collect routed segments from static edges and earlier elbow edges for channel separation."""
        segs: list[tuple[Point, Point]] = list(self._static_edge_segs)
        for rec in self._elbow_records:
            if exclude_idx is not None and rec.get("idx") == exclude_idx:
                continue
            segs.extend(rec.get("segments", ()))
        return segs

    def _extraRouteObstacleBoxes(
        self,
        node1: str,
        node2: str,
        pad: float,
        *,
        include_group_bodies: bool = True,
        probe_pts: Sequence[Point] = (),
    ) -> list[tuple[float, float, float, float]]:
        """Return group/swimlane header boxes and non-member subgraph boxes to avoid during routing."""
        if not self._groups:
            return []
        nb1 = self._nodeBBox(node1, pad=0.0)
        nb2 = self._nodeBBox(node2, pad=0.0)
        hp = min(max(0.0, float(pad)), 4.0)
        gp = min(max(0.0, float(pad)), 6.0)
        out: list[tuple[float, float, float, float]] = []

        def _pt_in(pt: Point, bx: tuple[float, float, float, float]) -> bool:
            return (bx[0] - 1.0 <= float(pt[0]) <= bx[2] + 1.0) and (bx[1] - 1.0 <= float(pt[1]) <= bx[3] + 1.0)

        for g in self._groups:
            hbox = g.get("header_box")
            if hbox is not None:
                eh = (hbox[0] - hp, hbox[1] - hp, hbox[2] + hp, hbox[3] + hp)
                if (
                    self._boxOverlapArea(nb1, eh) <= 0.0
                    and self._boxOverlapArea(nb2, eh) <= 0.0
                    and not any(_pt_in(pt, eh) for pt in probe_pts)
                ):
                    out.append(eh)
            if include_group_bodies and g.get("avoid_non_members", False):
                members = g["members"]
                if node1 not in members and node2 not in members:
                    gbox = g["box"]
                    eg = (gbox[0] - gp, gbox[1] - gp, gbox[2] + gp, gbox[3] + gp)
                    if (
                        self._boxOverlapArea(nb1, eg) <= 0.0
                        and self._boxOverlapArea(nb2, eg) <= 0.0
                        and not any(_pt_in(pt, eg) for pt in probe_pts)
                    ):
                        out.append(eg)
        return out

    def _routeHitsObstacles(
        self,
        points: Sequence[Point],
        node1: str,
        node2: str,
        clearance: float,
        prior_segs: Sequence[tuple[Point, Point]] = (),
    ) -> bool:
        """Return True if ``points`` intersects any node obstacle or overlaps an existing collinear trunk."""
        if len(points) < 2:
            return False
        other_boxes = [self._nodeBBox(nid, pad=clearance) for nid in self.nodes if nid not in (node1, node2)]
        if self._groups:
            other_boxes.extend(
                self._extraRouteObstacleBoxes(
                    node1, node2, pad=clearance, include_group_bodies=True, probe_pts=(points[0], points[-1])
                )
            )
        self_box1 = self._nodeBBox(node1, pad=-1.5)
        self_box2 = self._nodeBBox(node2, pad=-1.5)
        n_seg = len(points) - 1
        for i in range(n_seg):
            pa, pb = points[i], points[i + 1]
            for box in other_boxes:
                if self._segHitsBox(pa, pb, box):
                    return True
            if i > 0 and self._segHitsBox(pa, pb, self_box1):
                return True
            if i < n_seg - 1 and self._segHitsBox(pa, pb, self_box2):
                return True
            if prior_segs:
                for qa, qb in prior_segs:
                    if self._collinearOverlapLen(pa, pb, qa, qb, tol=10.0) > 4.0:
                        return True
        return False

    @staticmethod
    def _countRouteCrossings(
        points: Sequence[Point],
        prior_segs: Sequence[tuple[Point, Point]],
    ) -> int:
        """Count perpendicular interior crossings between axis-aligned ``points`` segments and ``prior_segs``."""
        if len(points) < 2 or not prior_segs:
            return 0
        crossings = 0
        for pa, pb in zip(points[:-1], points[1:]):
            ax0, ay0 = float(pa[0]), float(pa[1])
            ax1, ay1 = float(pb[0]), float(pb[1])
            a_horiz = abs(ay0 - ay1) < 1e-5
            a_vert = abs(ax0 - ax1) < 1e-5
            if not (a_horiz or a_vert):
                continue
            for qa, qb in prior_segs:
                bx0, by0 = float(qa[0]), float(qa[1])
                bx1, by1 = float(qb[0]), float(qb[1])
                if a_horiz and abs(bx0 - bx1) < 1e-5:
                    x_lo, x_hi = min(ax0, ax1), max(ax0, ax1)
                    y_lo, y_hi = min(by0, by1), max(by0, by1)
                    if (x_lo + 1.5 < bx0 < x_hi - 1.5) and (y_lo + 1.5 < ay0 < y_hi - 1.5):
                        crossings += 1
                elif a_vert and abs(by0 - by1) < 1e-5:
                    x_lo, x_hi = min(bx0, bx1), max(bx0, bx1)
                    y_lo, y_hi = min(ay0, ay1), max(ay0, ay1)
                    if (x_lo + 1.5 < ax0 < x_hi - 1.5) and (y_lo + 1.5 < by0 < y_hi - 1.5):
                        crossings += 1
        return crossings

    def _priorSegmentsForPortPair(
        self,
        node1: str,
        fp: str,
        node2: str,
        tp: str,
        exclude_idx: int | None = None,
    ) -> tuple[list[tuple[Point, Point]], int]:
        """Return ``(prior_segs_excluding_shared_face_stubs, shared_face_count)`` for candidate evaluation."""
        segs: list[tuple[Point, Point]] = list(self._static_edge_segs)
        shared = 0
        for rec in self._elbow_records:
            if exclude_idx is not None and rec.get("idx") == exclude_idx:
                continue
            r_segs = list(rec.get("segments", ()))
            if not r_segs:
                continue
            if rec.get("auto_ports", False):
                drop_first = (rec["node1"], rec["from_port"]) in ((node1, fp), (node2, tp))
                drop_last = (rec["node2"], rec["to_port"]) in ((node1, fp), (node2, tp))
                if drop_first:
                    shared += 1
                if drop_last:
                    shared += 1
                if drop_first and drop_last:
                    r_segs = r_segs[1:-1] if len(r_segs) > 2 else []
                elif drop_first:
                    r_segs = r_segs[1:]
                elif drop_last:
                    r_segs = r_segs[:-1]
            segs.extend(r_segs)
        return segs, shared

    def _chooseElbowPorts(
        self,
        node1: str,
        node2: str,
        from_port: Port | None,
        to_port: Port | None,
        stub: Number,
        exclude_idx: int | None = None,
        *,
        label: Any | None = None,
        text_size: Number | None = None,
    ) -> tuple[str, str]:
        """Select clean exit/entry ports, switching around intervening nodes or occupied forward corridors."""
        auto1, auto2 = self._autoPorts(node1, node2)
        f0 = (from_port or auto1).upper()
        t0 = (to_port or auto2).upper()
        if from_port is not None and to_port is not None:
            return (f0, t0)

        dx = float(self.nodes[node2]['x']) - float(self.nodes[node1]['x'])
        dy = float(self.nodes[node2]['y']) - float(self.nodes[node1]['y'])
        clearance = max(8.0, 0.45 * float(stub))
        prior = self._priorElbowSegments(exclude_idx)
        p1_0, p2_0 = self.getPort(node1, f0), self.getPort(node2, t0)  # type: ignore[arg-type]
        pts0 = self._routeOrthogonal(p1_0, self._PORT_DIRS[f0], p2_0, self._PORT_DIRS[t0], stub)

        # Backward horizontal feedback edge in the same row: avoid squeezing into a narrow inter-node gap
        # when a forward edge already uses that gap or when the backward label is wider than the gap.
        same_row_backward_tight = False
        if (
            from_port is None
            and to_port is None
            and dx < -1e-3
            and abs(dy) <= 0.65 * (float(self.nodes[node1]['h']) + float(self.nodes[node2]['h']))
        ):
            clear_gap = float(p1_0[0]) - float(p2_0[0])
            if clear_gap < 2.2 * float(stub):
                same_row_backward_tight = True
            elif label is not None:
                etsz = self._defaultEdgeTextSize() if text_size is None else float(text_size)
                lw, _ = self._measureEdgeLabelSpan(label, etsz, None, False)
                if lw > clear_gap - 6.0:
                    same_row_backward_tight = True

        # Keep standard facing ports whenever the direct route is free of other nodes, trunks, and crossings!
        if (
            not same_row_backward_tight
            and not self._routeHitsObstacles(pts0, node1, node2, clearance, prior)
            and self._countRouteCrossings(pts0, prior) == 0
        ):
            return (f0, t0)

        if from_port is not None:
            cands = [(f0, tp) for tp in ('W', 'E', 'N', 'S') if (f0, tp) != (f0, t0)]
            cands.insert(0, (f0, t0))
        elif to_port is not None:
            cands = [(fp, t0) for fp in ('E', 'W', 'S', 'N') if (fp, t0) != (f0, t0)]
            cands.insert(0, (f0, t0))
        elif abs(dx) > 18.0 and abs(dy) > 18.0:
            v_out, v_in = ('S', 'N') if dy > 0 else ('N', 'S')
            h_out, h_in = ('E', 'W') if dx > 0 else ('W', 'E')
            if abs(dy) >= abs(dx):
                cands = [(v_out, v_in), (v_out, h_in), (h_out, v_in), (h_out, h_in)]
            else:
                cands = [(v_out, v_in), (v_out, h_in), (h_out, h_in), (h_out, v_in)]
            cands.extend([(v_out, v_out), (v_in, v_in), (h_out, h_out), (h_in, h_in), (v_in, h_out), (h_in, v_out)])
        elif abs(dx) >= abs(dy):
            if dx < 0:
                cands = [('S', 'S'), ('N', 'N'), (f0, t0), ('S', 'E'), ('N', 'E')]
            else:
                cands = [('N', 'N'), ('S', 'S'), (f0, t0), ('N', 'W'), ('S', 'W')]
        else:
            v_in = 'N' if dy > 0 else 'S'
            cands = [('E', 'E'), ('W', 'W'), (f0, t0), ('E', v_in), ('W', v_in)]

        seen_cands: set[tuple[str, str]] = set()
        dedup_cands: list[tuple[str, str]] = []
        for pair in cands:
            if pair not in seen_cands:
                seen_cands.add(pair)
                dedup_cands.append(pair)

        best_pair = dedup_cands[0]
        best_cost = float("inf")
        for idx_c, (fp, tp) in enumerate(dedup_cands):
            pa, pb = self.getPort(node1, fp), self.getPort(node2, tp)  # type: ignore[arg-type]
            min_len = abs(float(pb[0]) - float(pa[0])) + abs(float(pb[1]) - float(pa[1]))
            tight_pen = 350.0 if (same_row_backward_tight and (fp, tp) == (f0, t0)) else 0.0
            base_lb = tight_pen + 0.35 * min_len + 22.0 * idx_c
            if base_lb >= best_cost:
                continue
            prior_trunks, shared_faces = self._priorSegmentsForPortPair(node1, fp, node2, tp, exclude_idx)
            if base_lb + 55.0 * shared_faces >= best_cost:
                continue
            pts = self._routeWithObstacles(node1, pa, fp, node2, pb, tp, stub, prior_trunks)
            hits_node = self._routeHitsObstacles(pts, node1, node2, clearance * 0.7, ())
            hits_prior = self._routeHitsObstacles(pts, node1, node2, clearance * 0.4, prior_trunks)
            crossings = self._countRouteCrossings(pts, prior_trunks)
            plen = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts[:-1], pts[1:]))
            bends = max(0, len(pts) - 2)
            cost = (
                (1e6 if hits_node else 0.0)
                + (800.0 if hits_prior else 0.0)
                + 180.0 * crossings
                + 55.0 * shared_faces
                + tight_pen
                + 45.0 * bends
                + 0.35 * plen
                + 22.0 * idx_c
            )
            if cost < best_cost:
                best_cost = cost
                best_pair = (fp, tp)
        return best_pair

    def _routeWithObstacles(
        self,
        node1: str,
        p1: Point,
        from_port: str,
        node2: str,
        p2: Point,
        to_port: str,
        stub: Number,
        prior_segs: Sequence[tuple[Point, Point]] = (),
    ) -> list[Point]:
        """Route an orthogonal polyline from ``p1`` to ``p2``, detouring around intervening nodes."""
        d1, d2 = self._PORT_DIRS[from_port], self._PORT_DIRS[to_port]
        st = max(8.0, float(stub))
        base_pts = self._routeOrthogonal(p1, d1, p2, d2, st)
        clearance = max(8.0, 0.45 * st)
        if not self._routeHitsObstacles(base_pts, node1, node2, clearance, prior_segs):
            return base_pts

        def _clear_stub_pt(nid_s: str, pt_s: Point, port_s: str, d_s: tuple[int, int]) -> Point:
            """Extend stub past the node's outer AABB so recessed ports on diamonds/ellipses never trap Dijkstra."""
            nb0, nb1, nb2, nb3 = self._nodeBBox(nid_s, pad=0.0)
            out_margin = max(6.0, 0.45 * st)
            sx, sy = float(pt_s[0]) + st * d_s[0], float(pt_s[1]) + st * d_s[1]
            if port_s == 'W':
                sx = min(sx, nb0 - out_margin)
            elif port_s == 'E':
                sx = max(sx, nb2 + out_margin)
            elif port_s == 'N':
                sy = min(sy, nb1 - out_margin)
            elif port_s == 'S':
                sy = max(sy, nb3 + out_margin)
            return (sx, sy)

        s1 = _clear_stub_pt(node1, p1, from_port, d1)
        s2 = _clear_stub_pt(node2, p2, to_port, d2)
        chan_step = max(18.0, 1.35 * self._defaultEdgeTextSize())

        any_group_avoid = any(g.get("avoid_non_members", False) for g in self._groups)
        search_tries: tuple[tuple[float, bool], ...] = (
            ((max(clearance, st), True), (4.0, True), (4.0, False))
            if any_group_avoid
            else ((max(clearance, st), False), (4.0, False))
        )

        for pad_try, avoid_grp_bodies in search_tries:
            xs_raw: list[float] = [s1[0], s2[0], 0.5 * (s1[0] + s2[0])]
            ys_raw: list[float] = [s1[1], s2[1], 0.5 * (s1[1] + s2[1])]
            obs_boxes: list[tuple[str, tuple[float, float, float, float]]] = []
            for nid in self.nodes:
                if nid in (node1, node2):
                    end_pad = 1.5 if self.nodes[nid].get("type") in ("rectangle", "stadium") else -1.5
                    obs_boxes.append((nid, self._nodeBBox(nid, pad=end_pad)))
                else:
                    obs_boxes.append((nid, self._nodeBBox(nid, pad=pad_try * 0.78)))
                gx0, gy0, gx1, gy1 = self._nodeBBox(nid, pad=max(pad_try, st))
                xs_raw.extend((gx0, gx1))
                ys_raw.extend((gy0, gy1))
            if self._groups:
                extra_gboxes = self._extraRouteObstacleBoxes(
                    node1,
                    node2,
                    pad=pad_try * 0.65,
                    include_group_bodies=avoid_grp_bodies,
                    probe_pts=(p1, p2, s1, s2),
                )
                g_margin = max(10.0, 0.75 * st)
                for g_idx, gbx in enumerate(extra_gboxes):
                    obs_boxes.append((f"__grp_{g_idx}", gbx))
                    xs_raw.extend((gbx[0] - g_margin, gbx[2] + g_margin))
                    ys_raw.extend((gbx[1] - g_margin, gbx[3] + g_margin))
            for (qa, qb) in prior_segs:
                if abs(qa[1] - qb[1]) < 1e-5:
                    ys_raw.extend((float(qa[1]) - chan_step, float(qa[1]) + chan_step))
                if abs(qa[0] - qb[0]) < 1e-5:
                    xs_raw.extend((float(qa[0]) - chan_step, float(qa[0]) + chan_step))

            def _dedup_coords(vals: list[float]) -> list[float]:
                """Sort Hanan grid coordinates, insert wide-gap midpoints, and merge near-duplicates."""
                sv = sorted(vals)
                mids = [0.5 * (a + b) for a, b in zip(sv[:-1], sv[1:]) if b - a > 12.0]
                merged = sorted(sv + mids)
                out_c: list[float] = []
                for v in merged:
                    if not out_c or abs(v - out_c[-1]) > 0.5:
                        out_c.append(v)
                return out_c

            xs = _dedup_coords(xs_raw)
            ys = _dedup_coords(ys_raw)
            ix_start = min(range(len(xs)), key=lambda i: abs(xs[i] - s1[0]))
            iy_start = min(range(len(ys)), key=lambda i: abs(ys[i] - s1[1]))
            ix_goal = min(range(len(xs)), key=lambda i: abs(xs[i] - s2[0]))
            iy_goal = min(range(len(ys)), key=lambda i: abs(ys[i] - s2[1]))
            start_grid = (xs[ix_start], ys[iy_start])
            goal_grid = (xs[ix_goal], ys[iy_goal])

            def _stub_guard_box(
                port_pt: Point,
                grid_pt: Point,
                d_vec: tuple[int, int],
            ) -> tuple[float, float, float, float] | None:
                """Build a thin forbidden box covering ``port_pt -> grid_pt`` (trimmed 1px off ``grid_pt``)."""
                trim = 1.0
                pad_t = 3.0
                if d_vec[0] != 0:
                    xa = float(port_pt[0])
                    xb = float(grid_pt[0]) - d_vec[0] * trim
                    if (xb - xa) * d_vec[0] <= 0.5:
                        return None
                    ym = 0.5 * (float(port_pt[1]) + float(grid_pt[1]))
                    return (min(xa, xb), ym - pad_t, max(xa, xb), ym + pad_t)
                ya = float(port_pt[1])
                yb = float(grid_pt[1]) - d_vec[1] * trim
                if (yb - ya) * d_vec[1] <= 0.5:
                    return None
                xm = 0.5 * (float(port_pt[0]) + float(grid_pt[0]))
                return (xm - pad_t, min(ya, yb), xm + pad_t, max(ya, yb))

            stub1_guard = _stub_guard_box(p1, start_grid, d1)
            stub2_guard = _stub_guard_box(p2, goal_grid, d2)

            def _seg_blocked(a: Point, b: Point, *, skip_nid: str | None = None, check_stubs: bool = False) -> bool:
                """Return True if orthogonal segment ``a -> b`` intersects any padded obstacle or stub guard."""
                if any(self._segHitsBox(a, b, box) for nid, box in obs_boxes if nid != skip_nid):
                    return True
                if check_stubs:
                    if stub1_guard is not None and self._segHitsBox(a, b, stub1_guard):
                        return True
                    if stub2_guard is not None and self._segHitsBox(a, b, stub2_guard):
                        return True
                return False

            if _seg_blocked(p1, start_grid, skip_nid=node1) or _seg_blocked(
                goal_grid, p2, skip_nid=node2
            ):
                continue

            init_dir = 0 if d1[0] != 0 else 1  # 0 = horizontal, 1 = vertical
            goal_dir = 0 if d2[0] != 0 else 1
            soft_tol = max(10.0, 0.7 * chan_step)
            hard_tol = 4.8
            nx = len(xs)
            ny = len(ys)

            # Precompute elementary Hanan-grid edge costs (-1.0 = blocked, >= 0 = step_len + ov_pen)
            # in O(|obstacles| + |prior_segs|) via binary search instead of O(|V| * |obstacles|) inner-loop tests.
            dx_steps = [xs[i + 1] - xs[i] for i in range(nx - 1)]
            dy_steps = [ys[j + 1] - ys[j] for j in range(ny - 1)]
            h_cost = [list(dx_steps) for _ in range(ny)]
            v_cost = [list(dy_steps) for _ in range(nx)]

            all_obs = [box for _, box in obs_boxes]
            if stub1_guard is not None:
                all_obs.append(stub1_guard)
            if stub2_guard is not None:
                all_obs.append(stub2_guard)

            for rx0, ry0, rx1, ry1 in all_obs:
                bx0, by0, bx1, by1 = rx0 + 1e-5, ry0 + 1e-5, rx1 - 1e-5, ry1 - 1e-5
                if bx0 >= bx1 or by0 >= by1:
                    continue
                if nx > 1:
                    jh_lo = bisect_right(ys, by0)
                    jh_hi = bisect_left(ys, by1)
                    if jh_lo < jh_hi:
                        ih_lo = max(0, bisect_right(xs, bx0) - 1)
                        ih_hi = min(nx - 1, bisect_left(xs, bx1))
                        if ih_lo < ih_hi:
                            for j_idx in range(jh_lo, jh_hi):
                                row_h = h_cost[j_idx]
                                for i_idx in range(ih_lo, ih_hi):
                                    row_h[i_idx] = -1.0
                if ny > 1:
                    iv_lo = bisect_right(xs, bx0)
                    iv_hi = bisect_left(xs, bx1)
                    if iv_lo < iv_hi:
                        jv_lo = max(0, bisect_right(ys, by0) - 1)
                        jv_hi = min(ny - 1, bisect_left(ys, by1))
                        if jv_lo < jv_hi:
                            for i_idx in range(iv_lo, iv_hi):
                                col_v = v_cost[i_idx]
                                for j_idx in range(jv_lo, jv_hi):
                                    col_v[j_idx] = -1.0

            for qa, qb in prior_segs:
                qax, qay = float(qa[0]), float(qa[1])
                qbx, qby = float(qb[0]), float(qb[1])
                if abs(qay - qby) < 1e-5:
                    if nx <= 1:
                        continue
                    qy = 0.5 * (qay + qby)
                    qx0, qx1 = (qax, qbx) if qax <= qbx else (qbx, qax)
                    if qx1 - qx0 <= 1.0:
                        continue
                    jh_lo = bisect_right(ys, qy - soft_tol)
                    jh_hi = bisect_left(ys, qy + soft_tol)
                    if jh_lo >= jh_hi:
                        continue
                    ih_lo = max(0, bisect_right(xs, qx0 + 1.0) - 1)
                    ih_hi = min(nx - 1, bisect_left(xs, qx1 - 1.0))
                    if ih_lo >= ih_hi:
                        continue
                    for j_idx in range(jh_lo, jh_hi):
                        sep = abs(ys[j_idx] - qy)
                        if sep >= soft_tol:
                            continue
                        is_hard = sep < hard_tol
                        row_h = h_cost[j_idx]
                        for i_idx in range(ih_lo, ih_hi):
                            if row_h[i_idx] < 0.0:
                                continue
                            x_a = xs[i_idx]
                            x_b = xs[i_idx + 1]
                            ov = (x_b if x_b < qx1 else qx1) - (x_a if x_a > qx0 else qx0)
                            if ov > 1.0:
                                row_h[i_idx] += (4500.0 + 4.0 * ov) if is_hard else (75.0 + 1.5 * ov)
                elif abs(qax - qbx) < 1e-5:
                    if ny <= 1:
                        continue
                    qx = 0.5 * (qax + qbx)
                    qy0, qy1 = (qay, qby) if qay <= qby else (qby, qay)
                    if qy1 - qy0 <= 1.0:
                        continue
                    iv_lo = bisect_right(xs, qx - soft_tol)
                    iv_hi = bisect_left(xs, qx + soft_tol)
                    if iv_lo >= iv_hi:
                        continue
                    jv_lo = max(0, bisect_right(ys, qy0 + 1.0) - 1)
                    jv_hi = min(ny - 1, bisect_left(ys, qy1 - 1.0))
                    if jv_lo >= jv_hi:
                        continue
                    for i_idx in range(iv_lo, iv_hi):
                        sep = abs(xs[i_idx] - qx)
                        if sep >= soft_tol:
                            continue
                        is_hard = sep < hard_tol
                        col_v = v_cost[i_idx]
                        for j_idx in range(jv_lo, jv_hi):
                            if col_v[j_idx] < 0.0:
                                continue
                            y_a = ys[j_idx]
                            y_b = ys[j_idx + 1]
                            ov = (y_b if y_b < qy1 else qy1) - (y_a if y_a > qy0 else qy0)
                            if ov > 1.0:
                                col_v[j_idx] += (4500.0 + 4.0 * ov) if is_hard else (75.0 + 1.5 * ov)

            # Flat-state Dijkstra over state = (ix * ny + iy) * 2 + dir (0 = horiz, 1 = vert).
            ny2 = ny * 2
            n_states = nx * ny2
            inf_v = float("inf")
            dist_arr = [inf_v] * n_states
            parent_arr = [-1] * n_states
            start_state = ix_start * ny2 + iy_start * 2 + init_dir
            goal_base = ix_goal * ny2 + iy_goal * 2
            dist_arr[start_state] = 0.0
            pq_f: list[tuple[float, int]] = [(0.0, start_state)]
            goal_state_id = -1
            d1x, d1y = d1[0], d1[1]
            d2x, d2y = d2[0], d2[1]
            heappop = heapq.heappop
            heappush = heapq.heappush

            while pq_f:
                cost, state = heappop(pq_f)
                if cost > dist_arr[state] + 1e-6:
                    continue
                if state == goal_base or state == goal_base + 1:
                    goal_state_id = state
                    break
                c_dir = state & 1
                rem = state >> 1
                cx_i = rem // ny
                cy_i = rem - cx_i * ny
                is_start = (cx_i == ix_start) and (cy_i == iy_start)
                row_hc = h_cost[cy_i]
                col_vc = v_cost[cx_i]

                # 1) Step West: (cx_i - 1, cy_i, dir=0)
                if cx_i > 0:
                    ec = row_hc[cx_i - 1]
                    if ec >= 0.0 and not (is_start and d1x > 0):
                        nx_i = cx_i - 1
                        is_goal = (nx_i == ix_goal) and (cy_i == iy_goal)
                        if not (is_goal and d2x < 0):
                            ncost = cost + ec + (60.0 if c_dir != 0 else 0.0) + (60.0 if (is_goal and goal_dir != 0) else 0.0)
                            nstate = state - ny2 - c_dir
                            if ncost + 1e-6 < dist_arr[nstate]:
                                dist_arr[nstate] = ncost
                                parent_arr[nstate] = state
                                heappush(pq_f, (ncost, nstate))

                # 2) Step East: (cx_i + 1, cy_i, dir=0)
                if cx_i + 1 < nx:
                    ec = row_hc[cx_i]
                    if ec >= 0.0 and not (is_start and d1x < 0):
                        nx_i = cx_i + 1
                        is_goal = (nx_i == ix_goal) and (cy_i == iy_goal)
                        if not (is_goal and d2x > 0):
                            ncost = cost + ec + (60.0 if c_dir != 0 else 0.0) + (60.0 if (is_goal and goal_dir != 0) else 0.0)
                            nstate = state + ny2 - c_dir
                            if ncost + 1e-6 < dist_arr[nstate]:
                                dist_arr[nstate] = ncost
                                parent_arr[nstate] = state
                                heappush(pq_f, (ncost, nstate))

                # 3) Step North: (cx_i, cy_i - 1, dir=1)
                if cy_i > 0:
                    ec = col_vc[cy_i - 1]
                    if ec >= 0.0 and not (is_start and d1y > 0):
                        ny_i = cy_i - 1
                        is_goal = (cx_i == ix_goal) and (ny_i == iy_goal)
                        if not (is_goal and d2y < 0):
                            ncost = cost + ec + (60.0 if c_dir != 1 else 0.0) + (60.0 if (is_goal and goal_dir != 1) else 0.0)
                            nstate = state - 2 + (1 - c_dir)
                            if ncost + 1e-6 < dist_arr[nstate]:
                                dist_arr[nstate] = ncost
                                parent_arr[nstate] = state
                                heappush(pq_f, (ncost, nstate))

                # 4) Step South: (cx_i, cy_i + 1, dir=1)
                if cy_i + 1 < ny:
                    ec = col_vc[cy_i]
                    if ec >= 0.0 and not (is_start and d1y < 0):
                        ny_i = cy_i + 1
                        is_goal = (cx_i == ix_goal) and (ny_i == iy_goal)
                        if not (is_goal and d2y > 0):
                            ncost = cost + ec + (60.0 if c_dir != 1 else 0.0) + (60.0 if (is_goal and goal_dir != 1) else 0.0)
                            nstate = state + 2 + (1 - c_dir)
                            if ncost + 1e-6 < dist_arr[nstate]:
                                dist_arr[nstate] = ncost
                                parent_arr[nstate] = state
                                heappush(pq_f, (ncost, nstate))

            if goal_state_id >= 0:
                chain: list[Point] = []
                cur_sid = goal_state_id
                while cur_sid >= 0:
                    rem_s = cur_sid >> 1
                    sx_i = rem_s // ny
                    sy_i = rem_s - sx_i * ny
                    chain.append((xs[sx_i], ys[sy_i]))
                    cur_sid = parent_arr[cur_sid]
                chain.reverse()
                return self._erasePolylineLoops(self._simplifyPath([p1, *chain, p2]))

        return base_pts

    @staticmethod
    def _routeOrthogonal(p1: Point, d1: tuple[int, int], p2: Point, d2: tuple[int, int], stub: Number) -> list[Point]:
        """Orthogonal route from port ``p1`` (facing ``d1``) to port ``p2`` (facing ``d2``)."""
        transposed = d1[0] == 0
        if transposed:
            p1, p2 = (p1[1], p1[0]), (p2[1], p2[0])
            d1, d2 = (d1[1], d1[0]), (d2[1], d2[0])
        (x1, y1), (x2, y2) = p1, p2
        s1 = (x1 + stub * d1[0], y1)
        s2 = (x2 + stub * d2[0], y2 + stub * d2[1])

        if d2[1] == 0:
            if d1[0] == -d2[0]:
                fwd_gap = (x2 - x1) * d1[0]
                if fwd_gap >= max(10.0, min(2.0 * float(stub), 16.0)):
                    mx = (x1 + x2) / 2
                    pts = [p1, (mx, y1), (mx, y2), p2]
                else:
                    my = (y1 + y2) / 2
                    pts = [p1, s1, (s1[0], my), (s2[0], my), s2, p2]
            else:
                X = max(s1[0], s2[0]) if d1[0] > 0 else min(s1[0], s2[0])
                pts = [p1, (X, y1), (X, y2), p2]
        else:
            corner = (x2, y1)
            ahead_of_1 = (x2 - x1) * d1[0] >= stub
            ahead_of_2 = (y1 - y2) * d2[1] >= stub
            if ahead_of_1 and ahead_of_2:
                pts = [p1, corner, p2]
            elif ahead_of_1:
                mx = (x1 + x2) / 2 if (x2 - x1) * d1[0] > 0 else s1[0]
                pts = [p1, (mx, y1), (mx, s2[1]), s2, p2]
            else:
                pts = [p1, s1, (s1[0], s2[1]), s2, p2]

        if transposed:
            pts = [(b, a) for (a, b) in pts]
        return Flow._simplifyPath(pts)

    @staticmethod
    def _simplifyPath(points: Sequence[Point], eps: float = 1e-6) -> list[Point]:
        """Remove near-duplicate and straight-through collinear route points."""
        out: list[Point] = []
        for p in points:
            p = (float(p[0]), float(p[1]))
            if out and abs(out[-1][0] - p[0]) < eps and abs(out[-1][1] - p[1]) < eps:
                continue
            if len(out) >= 2:
                (ax, ay), (bx, by) = out[-2], out[-1]
                if abs((bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax)) < eps:
                    out[-1] = p
                    continue
            out.append(p)
        return out

    @classmethod
    def _erasePolylineLoops(cls, points: Sequence[Point]) -> list[Point]:
        """Splice out any self-intersecting sub-loops in an orthogonal polyline while preserving port tangents."""
        pts = cls._simplifyPath(points)
        for _ in range(16):
            m = len(pts)
            if m < 4:
                break
            spliced = False
            for i in range(m - 3):
                ax0, ay0 = float(pts[i][0]), float(pts[i][1])
                ax1, ay1 = float(pts[i + 1][0]), float(pts[i + 1][1])
                a_horiz = abs(ay0 - ay1) < 1e-5
                a_vert = abs(ax0 - ax1) < 1e-5
                if not (a_horiz or a_vert):
                    continue
                for j in range(m - 2, i + 1, -1):
                    bx0, by0 = float(pts[j][0]), float(pts[j][1])
                    bx1, by1 = float(pts[j + 1][0]), float(pts[j + 1][1])
                    b_horiz = abs(by0 - by1) < 1e-5
                    b_vert = abs(bx0 - bx1) < 1e-5
                    hit: Point | None = None
                    if a_horiz and b_vert:
                        if (
                            min(ax0, ax1) - 1e-5 <= bx0 <= max(ax0, ax1) + 1e-5
                            and min(by0, by1) - 1e-5 <= ay0 <= max(by0, by1) + 1e-5
                        ):
                            hit = (bx0, ay0)
                    elif a_vert and b_horiz:
                        if (
                            min(bx0, bx1) - 1e-5 <= ax0 <= max(bx0, bx1) + 1e-5
                            and min(ay0, ay1) - 1e-5 <= by0 <= max(ay0, ay1) + 1e-5
                        ):
                            hit = (ax0, by0)
                    if hit is None:
                        continue
                    if i == 0 and math.hypot(hit[0] - ax0, hit[1] - ay0) < 2.5:
                        continue
                    if j == m - 2 and math.hypot(bx1 - hit[0], by1 - hit[1]) < 2.5:
                        continue
                    pts = cls._simplifyPath([*pts[: i + 1], hit, *pts[j + 1 :]])
                    spliced = True
                    break
                if spliced:
                    break
            if not spliced:
                break
        return pts

    @staticmethod
    def _roundedPathData(points: Sequence[Point], radius: Number) -> str:
        """Build path data with quadratic rounded corners bounded by segment lengths."""
        d = [f'M{points[0][0]:.2f} {points[0][1]:.2f}']
        for i in range(1, len(points) - 1):
            (ax, ay), (bx, by), (cx, cy) = points[i - 1], points[i], points[i + 1]
            l1 = np.hypot(bx - ax, by - ay)
            l2 = np.hypot(cx - bx, cy - by)
            r = min(radius, l1 / 2, l2 / 2)
            if r <= 0 or l1 == 0 or l2 == 0:
                d.append(f'L{bx:.2f} {by:.2f}')
                continue
            sx, sy = bx - (bx - ax) / l1 * r, by - (by - ay) / l1 * r
            ex, ey = bx + (cx - bx) / l2 * r, by + (cy - by) / l2 * r
            d.append(f'L{sx:.2f} {sy:.2f} Q{bx:.2f} {by:.2f} {ex:.2f} {ey:.2f}')
        d.append(f'L{points[-1][0]:.2f} {points[-1][1]:.2f}')
        return ' '.join(d)

    def _computePortSlots(self) -> dict[tuple[int, str], tuple[int, int]]:
        """Assign topologically ordered ``(slot_index, slot_count)`` per ``(edge_idx, 'from'|'to')``."""
        face_users: dict[tuple[str, str], list[tuple[float, int, str]]] = {}
        for rec in self._elbow_records:
            if not rec.get("auto_ports", False):
                continue
            idx = int(rec["idx"])
            u, v = rec["node1"], rec["node2"]
            fp, tp = rec["from_port"], rec["to_port"]
            ux, uy = float(self.nodes[u]['x']), float(self.nodes[u]['y'])
            vx, vy = float(self.nodes[v]['x']), float(self.nodes[v]['y'])
            for side, here_id, here_port, hx, hy, ox, oy, other_port in (
                ("from", u, fp, ux, uy, vx, vy, tp),
                ("to", v, tp, vx, vy, ux, uy, fp),
            ):
                delta = (oy - hy) if here_port in ('E', 'W') else (ox - hx)
                if here_port == other_port and abs(delta) > 1e-3:
                    # Nested U-turns: inner shorter loop sits toward the neighbor, outer loop wraps around!
                    sort_k = 1.0 / delta
                else:
                    sort_k = delta
                face_users.setdefault((here_id, here_port), []).append((sort_k, idx, side))

        slots: dict[tuple[int, str], tuple[int, int]] = {}
        for entries in face_users.values():
            entries.sort(key=lambda t: (t[0], t[1]))
            cnt = len(entries)
            for s_idx, (_, e_idx, side) in enumerate(entries):
                slots[(e_idx, side)] = (s_idx, cnt)
        return slots

    @staticmethod
    def _boxOverlapArea(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
        """Return intersection area of two ``(x0, y0, x1, y1)`` boxes."""
        ow = min(a[2], b[2]) - max(a[0], b[0])
        oh = min(a[3], b[3]) - max(a[1], b[1])
        return (ow * oh) if (ow > 0.0 and oh > 0.0) else 0.0

    def _selectBestElbowLabel(
        self,
        points: Sequence[Point],
        label_segment: int | Literal['longest'],
        node1: str,
        node2: str,
        label: Any,
        text_size: Number,
        text_style: str | None,
        latex: bool,
        gap: float,
        all_edge_segs: Sequence[tuple[int, int, Point, Point]] = (),
        edge_idx: int = -1,
        prior_label_boxes: Sequence[tuple[float, float, float, float]] = (),
    ) -> tuple[Any, float, float, TextAnchor, str, str, tuple[float, float, float, float]]:
        """Choose ``(eff_label, lx, ly, anchor, baseline, latex_base, bbox)`` minimizing collisions with labels, nodes, and arrows."""
        segments = list(zip(points[:-1], points[1:]))
        seg_lens = [float(math.hypot(b[0] - a[0], b[1] - a[1])) for a, b in segments]
        max_len = max(seg_lens, default=0.0)
        if label_segment == 'longest':
            cand_indices = sorted(
                [i for i, sl in enumerate(seg_lens) if sl >= max(16.0, 0.28 * max_len)],
                key=lambda i: -seg_lens[i],
            )
            if not cand_indices:
                cand_indices = [max(range(len(segments)), key=lambda i: seg_lens[i])]
        else:
            cand_indices = [int(label_segment)]

        node_boxes = [self._nodeBBox(nid, 3.0) for nid in self.nodes]
        if self._groups:
            for g in self._groups:
                hb = g.get("header_box")
                if hb is not None:
                    node_boxes.append((hb[0] - 2.0, hb[1] - 2.0, hb[2] + 2.0, hb[3] + 2.0))
        best_choice: tuple[Any, float, float, TextAnchor, str, str, tuple[float, float, float, float]] | None = None
        best_score = float("inf")

        for s_idx in cand_indices:
            (ax, ay), (bx, by) = points[s_idx], points[s_idx + 1]
            slen = seg_lens[s_idx]
            is_horiz = abs(float(ay) - float(by)) < 1e-6
            prev_pt = points[s_idx - 1] if s_idx > 0 else (float(self.nodes[node1]['x']), float(self.nodes[node1]['y']))
            next_pt = points[s_idx + 2] if (s_idx + 2) < len(points) else (float(self.nodes[node2]['x']), float(self.nodes[node2]['y']))

            label_variants: list[tuple[Any, bool]] = [(label, False)]
            t_list: list[float] = [0.5, 0.30, 0.70, 0.18, 0.82] if (label_segment == 'longest' and slen >= 72.0) else [0.5]
            if is_horiz:
                comp = self._compactEdgeLabelForSpan(label, max(slen - 6.0, 28.0), text_size, text_style, latex)
                if comp != label:
                    label_variants.append((comp, True))
                # On long horizontal trunks running through tight inter-row corridors, discover open inter-column
                # gap pockets along [min(ax, bx), max(ax, bx)] and offer 2-line wrapping sized to those pockets.
                if label_segment == 'longest' and slen >= 72.0 and abs(float(bx) - float(ax)) > 1e-3:
                    seg_x0, seg_x1 = min(float(ax), float(bx)), max(float(ax), float(bx))
                    band_y = gap + 2.4 * float(text_size)
                    occ = sorted(
                        (max(seg_x0, nb[0]), min(seg_x1, nb[2]))
                        for nb in node_boxes
                        if nb[1] - band_y <= float(ay) <= nb[3] + band_y and nb[2] > seg_x0 and nb[0] < seg_x1
                    )
                    merged_occ: list[tuple[float, float]] = []
                    for ox0, ox1 in occ:
                        if merged_occ and ox0 <= merged_occ[-1][1] + 1.0:
                            merged_occ[-1] = (merged_occ[-1][0], max(merged_occ[-1][1], ox1))
                        else:
                            merged_occ.append((ox0, ox1))
                    open_pockets: list[tuple[float, float]] = []
                    cur_x = seg_x0
                    for ox0, ox1 in merged_occ:
                        if ox0 - cur_x >= 24.0:
                            open_pockets.append((cur_x, ox0))
                        cur_x = max(cur_x, ox1)
                    if seg_x1 - cur_x >= 24.0:
                        open_pockets.append((cur_x, seg_x1))
                    best_pocket_w = 0.0
                    for gx0, gx1 in open_pockets:
                        gmx = 0.5 * (gx0 + gx1)
                        tf_p = min(0.90, max(0.10, (gmx - float(ax)) / (float(bx) - float(ax))))
                        if all(abs(tf_p - et) > 0.025 for et in t_list):
                            t_list.append(tf_p)
                        best_pocket_w = max(best_pocket_w, gx1 - gx0)
                    if best_pocket_w >= 28.0:
                        comp_p = self._compactEdgeLabelForSpan(label, max(best_pocket_w - 6.0, 28.0), text_size, text_style, latex)
                        if comp_p != label and all(comp_p != lv for lv, _ in label_variants):
                            label_variants.append((comp_p, True))

            t_fracs = tuple(t_list)

            for eff_lbl, is_wrapped in label_variants:
                for tf in t_fracs:
                    px = float(ax) + tf * (float(bx) - float(ax))
                    py = float(ay) + tf * (float(by) - float(ay))
                    if is_horiz:
                        both_above = (float(prev_pt[1]) < py - 1e-5) and (float(next_pt[1]) < py - 1e-5)
                        both_below = (float(prev_pt[1]) > py + 1e-5) and (float(next_pt[1]) > py + 1e-5)
                        if both_above and not both_below:
                            side_specs: list[tuple[float, float, TextAnchor, str, str, float]] = [
                                (px, py + gap, 'middle', 'hanging', 'hanging', 0.0),
                                (px, py - gap, 'middle', 'auto', 'text-top', 150.0),
                            ]
                        elif both_below and not both_above:
                            side_specs = [
                                (px, py - gap, 'middle', 'auto', 'text-top', 0.0),
                                (px, py + gap, 'middle', 'hanging', 'hanging', 150.0),
                            ]
                        else:
                            side_specs = [
                                (px, py - gap, 'middle', 'auto', 'text-top', 0.0),
                                (px, py + gap, 'middle', 'hanging', 'hanging', 14.0),
                            ]
                        # If an unbreakable label (e.g. wide inline math) is wider than a short inter-node gap,
                        # also offer a lifted/dropped clearance slot just outside the flanking node tops/bottoms.
                        probe_w, _ = self._measureEdgeLabelSpan(eff_lbl, text_size, text_style, latex)
                        if probe_w > slen - 4.0:
                            span_x0, span_x1 = px - 0.5 * probe_w - 2.0, px + 0.5 * probe_w + 2.0
                            flank_tops = [nb[1] for nb in node_boxes if nb[2] > span_x0 and nb[0] < span_x1 and nb[1] <= py <= nb[3]]
                            flank_bots = [nb[3] for nb in node_boxes if nb[2] > span_x0 and nb[0] < span_x1 and nb[1] <= py <= nb[3]]
                            if flank_tops:
                                clear_top_y = min(flank_tops) - 2.5
                                if clear_top_y < py - gap - 1.0:
                                    side_specs.append((px, clear_top_y, 'middle', 'auto', 'text-top', 48.0 + 0.35 * (py - clear_top_y)))
                            if flank_bots:
                                clear_bot_y = max(flank_bots) + 2.5
                                if clear_bot_y > py + gap + 1.0:
                                    side_specs.append((px, clear_bot_y, 'middle', 'hanging', 'hanging', 62.0 + 0.35 * (clear_bot_y - py)))
                    else:
                        both_right = (float(prev_pt[0]) > px + 1e-5) and (float(next_pt[0]) > px + 1e-5)
                        both_left = (float(prev_pt[0]) < px - 1e-5) and (float(next_pt[0]) < px - 1e-5)
                        if both_right and not both_left:
                            side_specs = [
                                (px - gap, py, 'end', 'middle', 'middle', 0.0),
                                (px + gap, py, 'start', 'middle', 'middle', 150.0),
                            ]
                        elif both_left and not both_right:
                            side_specs = [
                                (px + gap, py, 'start', 'middle', 'middle', 0.0),
                                (px - gap, py, 'end', 'middle', 'middle', 150.0),
                            ]
                        else:
                            side_specs = [
                                (px + gap, py, 'start', 'middle', 'middle', 0.0),
                                (px - gap, py, 'end', 'middle', 'middle', 14.0),
                            ]

                    for lx, ly, anc, base_svg, base_tex, side_pen in side_specs:
                        tb = self._flowTextBounds(
                            eff_lbl, lx, ly, text_size, anchor=anc, baseline=base_svg, text_style=text_style, latex=latex
                        )
                        pad_tb = (tb[0] - 2.0, tb[1] - 1.5, tb[2] + 2.0, tb[3] + 1.5)
                        score = side_pen + 26.0 * abs(tf - 0.5) - 0.16 * min(slen, 240.0) + (18.0 if is_wrapped else 0.0)
                        for plb in prior_label_boxes:
                            ov_l = self._boxOverlapArea(pad_tb, plb)
                            if ov_l > 0.0:
                                score += 9000.0 + 25.0 * ov_l
                        for nb in node_boxes:
                            ov_n = self._boxOverlapArea(pad_tb, nb)
                            if ov_n > 0.0:
                                score += 2600.0 + 12.0 * ov_n
                        for e_i, sg_i, qa, qb in all_edge_segs:
                            if e_i == edge_idx and sg_i == s_idx:
                                continue
                            if self._segHitsBox(qa, qb, tb):
                                score += 650.0
                        if score < best_score:
                            best_score = score
                            best_choice = (eff_lbl, lx, ly, anc, base_svg, base_tex, tb)

        assert best_choice is not None
        return best_choice

    def _portPointAtTransverse(self, node_id: str, port: str, t: float) -> Point:
        """Return exact boundary point on ``(node_id, port)`` at transverse coordinate ``t`` (y for E/W, x for N/S)."""
        node = self.nodes[node_id]
        ntype = node["type"]
        cx, cy = float(node["x"]), float(node["y"])
        ft = float(t)

        if ntype in ("rectangle", "stadium"):
            w, h = float(node["w"]), float(node["h"])
            rx = (
                0.5 * min(w, h)
                if ntype == "stadium"
                else min(float(node.get("rx", 0.0)), 0.5 * w, 0.5 * h)
            )
            if port in ("E", "W"):
                dy = max(-0.98 * 0.5 * h, min(0.98 * 0.5 * h, ft - cy))
                flat_h = max(0.0, 0.5 * h - rx)
                if abs(dy) <= flat_h + 1e-6 or rx <= 1e-6:
                    dx = 0.5 * w
                else:
                    rem = min(rx, abs(dy) - flat_h)
                    dx = (0.5 * w - rx) + math.sqrt(max(rx * rx - rem * rem, 0.0))
                return (cx + (dx if port == "E" else -dx), cy + dy)
            dx = max(-0.98 * 0.5 * w, min(0.98 * 0.5 * w, ft - cx))
            flat_w = max(0.0, 0.5 * w - rx)
            if abs(dx) <= flat_w + 1e-6 or rx <= 1e-6:
                dy = 0.5 * h
            else:
                rem = min(rx, abs(dx) - flat_w)
                dy = (0.5 * h - rx) + math.sqrt(max(rx * rx - rem * rem, 0.0))
            return (cx + dx, cy + (dy if port == "S" else -dy))

        if ntype == "circle":
            r = float(node["r"])
            if port in ("E", "W"):
                dy = max(-0.98 * r, min(0.98 * r, ft - cy))
                dx = math.sqrt(max(r * r - dy * dy, 0.0))
                return (cx + (dx if port == "E" else -dx), cy + dy)
            dx = max(-0.98 * r, min(0.98 * r, ft - cx))
            dy = math.sqrt(max(r * r - dx * dx, 0.0))
            return (cx + dx, cy + (dy if port == "S" else -dy))

        if ntype == "ellipse":
            a, b = float(node["a"]), float(node["b"])
            if port in ("E", "W"):
                dy = max(-0.98 * b, min(0.98 * b, ft - cy))
                dx = a * math.sqrt(max(1.0 - (dy / max(b, 1e-6)) ** 2, 0.0))
                return (cx + (dx if port == "E" else -dx), cy + dy)
            dx = max(-0.98 * a, min(0.98 * a, ft - cx))
            dy = b * math.sqrt(max(1.0 - (dx / max(a, 1e-6)) ** 2, 0.0))
            return (cx + dx, cy + (dy if port == "S" else -dy))

        if ntype == "diamond":
            w, h = float(node["w"]), float(node["h"])
            if port in ("E", "W"):
                dy = max(-0.92 * 0.5 * h, min(0.92 * 0.5 * h, ft - cy))
                dx = 0.5 * w * (1.0 - abs(dy) / max(0.5 * h, 1e-6))
                return (cx + (dx if port == "E" else -dx), cy + dy)
            dx = max(-0.92 * 0.5 * w, min(0.92 * 0.5 * w, ft - cx))
            dy = 0.5 * h * (1.0 - abs(dx) / max(0.5 * w, 1e-6))
            return (cx + dx, cy + (dy if port == "S" else -dy))

        if ntype == "parallelogram":
            p1_p, p2_p, p3_p, p4_p = node["points"]
            if port == "E":
                alpha = max(0.04, min(0.96, (ft - float(p1_p[1])) / max(float(p2_p[1]) - float(p1_p[1]), 1e-6)))
                return (
                    float(p1_p[0]) + alpha * (float(p2_p[0]) - float(p1_p[0])),
                    float(p1_p[1]) + alpha * (float(p2_p[1]) - float(p1_p[1])),
                )
            if port == "W":
                alpha = max(0.04, min(0.96, (ft - float(p4_p[1])) / max(float(p3_p[1]) - float(p4_p[1]), 1e-6)))
                return (
                    float(p4_p[0]) + alpha * (float(p3_p[0]) - float(p4_p[0])),
                    float(p4_p[1]) + alpha * (float(p3_p[1]) - float(p4_p[1])),
                )
            if port == "N":
                x_lo, x_hi = min(float(p4_p[0]), float(p1_p[0])), max(float(p4_p[0]), float(p1_p[0]))
                return (min(max(ft, x_lo + 3.0), x_hi - 3.0), float(p1_p[1]))
            x_lo, x_hi = min(float(p3_p[0]), float(p2_p[0])), max(float(p3_p[0]), float(p2_p[0]))
            return (min(max(ft, x_lo + 3.0), x_hi - 3.0), float(p2_p[1]))

        return self.getPort(node_id, port)  # type: ignore[arg-type]

    def _portTransverseRange(
        self,
        node_id: str,
        port: str,
        slot_idx: int,
        slot_count: int,
    ) -> tuple[float, float]:
        """Return non-colliding transverse interval ``[lo, hi]`` for ``(node_id, port, slot_idx)``."""
        ax = 1 if port in ("E", "W") else 0
        node = self.nodes[node_id]
        ntype = node["type"]
        c_t = float(node["y"] if ax == 1 else node["x"])
        t_cur = float(self._portPointWithSlot(node_id, port, slot_idx, slot_count)[ax])

        if ntype == "rectangle":
            span = float(node["h"] if ax == 1 else node["w"])
            rx = min(float(node.get("rx", 0.0)), 0.5 * float(node["w"]), 0.5 * float(node["h"]))
            half = max(5.5, 0.5 * span - 0.85 * rx)
            s_lo, s_hi = c_t - half, c_t + half
        elif ntype == "stadium":
            w_s, h_s = float(node["w"]), float(node["h"])
            if (port in ("E", "W") and w_s >= h_s - 1e-6) or (port in ("N", "S") and h_s > w_s + 1e-6):
                r_cap = 0.5 * (h_s if ax == 1 else w_s)
                s_lo, s_hi = c_t - 0.72 * r_cap, c_t + 0.72 * r_cap
            else:
                r_cap = 0.5 * min(w_s, h_s)
                flat_half = max(5.5, 0.5 * abs(w_s - h_s) + 0.25 * r_cap)
                s_lo, s_hi = c_t - flat_half, c_t + flat_half
        elif ntype == "circle":
            r = float(node["r"])
            s_lo, s_hi = c_t - 0.72 * r, c_t + 0.72 * r
        elif ntype == "ellipse":
            rad = float(node["b"] if ax == 1 else node["a"])
            s_lo, s_hi = c_t - 0.72 * rad, c_t + 0.72 * rad
        elif ntype == "diamond":
            if slot_count <= 1:
                return (t_cur, t_cur)
            span = float(node["h"] if ax == 1 else node["w"])
            s_lo, s_hi = c_t - 0.68 * (0.5 * span), c_t + 0.68 * (0.5 * span)
        elif ntype == "parallelogram":
            p1_p, p2_p, p3_p, p4_p = node["points"]
            if ax == 1:
                h_p = float(node["h"])
                s_lo, s_hi = c_t - 0.40 * h_p, c_t + 0.40 * h_p
            elif port == "N":
                x_lo, x_hi = min(float(p4_p[0]), float(p1_p[0])), max(float(p4_p[0]), float(p1_p[0]))
                s_lo, s_hi = x_lo + 5.0, x_hi - 5.0
            else:
                x_lo, x_hi = min(float(p3_p[0]), float(p2_p[0])), max(float(p3_p[0]), float(p2_p[0]))
                s_lo, s_hi = x_lo + 5.0, x_hi - 5.0
        else:
            return (t_cur, t_cur)

        lo, hi = min(s_lo, t_cur), max(s_hi, t_cur)
        min_sep = 10.5
        if slot_count > 1:
            if slot_idx > 0:
                t_prev = float(self._portPointWithSlot(node_id, port, slot_idx - 1, slot_count)[ax])
                vor_lo = 0.5 * (t_prev + t_cur) + 0.5 * min_sep
                lo = max(lo, min(t_cur, vor_lo))
            if slot_idx < slot_count - 1:
                t_next = float(self._portPointWithSlot(node_id, port, slot_idx + 1, slot_count)[ax])
                vor_hi = 0.5 * (t_cur + t_next) - 0.5 * min_sep
                hi = min(hi, max(t_cur, vor_hi))
        return (lo, hi)

    def _computeElbowPoints(
        self,
        rec: dict[str, Any],
        from_slot: tuple[int, int],
        to_slot: tuple[int, int],
        prior_segs: Sequence[tuple[Point, Point]],
    ) -> list[Point]:
        """Compute routed orthogonal polyline points for ``rec``."""
        node1, node2 = rec["node1"], rec["node2"]
        fp, tp = rec["from_port"], rec["to_port"]
        p = rec["params"]
        waypoints = p["waypoints"]
        if waypoints:
            return self._simplifyPath([self.getPort(node1, fp), *waypoints, self.getPort(node2, tp)])
        p1 = self._portPointWithSlot(node1, fp, *from_slot)
        p2 = self._portPointWithSlot(node2, tp, *to_slot)

        # When opposing cardinal faces overlap, align attachment points for a straight 2-point arrow
        # instead of inserting artificial S-bends from asymmetric port slotting or slight height offsets.
        d1, d2 = self._PORT_DIRS[fp], self._PORT_DIRS[tp]
        is_horiz_opp = fp in ("E", "W") and d1[0] == -d2[0] and (float(p2[0]) - float(p1[0])) * d1[0] > 4.0
        is_vert_opp = fp in ("N", "S") and d1[1] == -d2[1] and (float(p2[1]) - float(p1[1])) * d1[1] > 4.0
        if is_horiz_opp or is_vert_opp:
            ax = 1 if is_horiz_opp else 0
            t1, t2 = float(p1[ax]), float(p2[ax])
            c1 = float(self.nodes[node1]["y" if ax == 1 else "x"])
            c2 = float(self.nodes[node2]["y" if ax == 1 else "x"])
            span1 = float(self.nodes[node1]["h" if ax == 1 else "w"])
            span2 = float(self.nodes[node2]["h" if ax == 1 else "w"])
            should_align = (from_slot[1] > 1 or to_slot[1] > 1) or (abs(c1 - c2) <= 0.45 * max(span1, span2))
            if should_align:
                lo1, hi1 = self._portTransverseRange(node1, fp, *from_slot)
                lo2, hi2 = self._portTransverseRange(node2, tp, *to_slot)
                ov_lo, ov_hi = max(lo1, lo2), min(hi1, hi2)
                if ov_lo <= ov_hi + 1e-6:
                    if from_slot[1] > 1 and to_slot[1] == 1:
                        target_t = t1
                    elif to_slot[1] > 1 and from_slot[1] == 1:
                        target_t = t2
                    else:
                        target_t = 0.5 * (t1 + t2)
                    t_star = min(max(target_t, ov_lo), min(ov_hi, max(ov_lo, ov_hi)))
                    q1 = self._portPointAtTransverse(node1, fp, t_star)
                    q2 = self._portPointAtTransverse(node2, tp, t_star)
                    fwd = (float(q2[0]) - float(q1[0])) * d1[0] if is_horiz_opp else (float(q2[1]) - float(q1[1])) * d1[1]
                    clearance = max(8.0, 0.45 * max(8.0, float(p["stub"])))
                    if fwd > 4.0 and not self._routeHitsObstacles([q1, q2], node1, node2, clearance, prior_segs):
                        return [q1, q2]

        return self._routeWithObstacles(node1, p1, fp, node2, p2, tp, p["stub"], prior_segs)

    def _emitElbowRecordMarkup(
        self,
        rec: dict[str, Any],
        points: list[Point],
        all_edge_segs: Sequence[tuple[int, int, Point, Point]] = (),
        prior_label_boxes: Sequence[tuple[float, float, float, float]] = (),
    ) -> tuple[list[str], tuple[float, float, float, float], tuple[float, float, float, float] | None]:
        """Render one routed elbow edge record and return ``(svg_elements, bounds, label_bbox)``."""
        node1, node2 = rec["node1"], rec["node2"]
        p = rec["params"]
        color, thickness = p["color"], p["thickness"]
        text_color, text_size, text_style = p["text_color"], p["text_size"], p["text_style"]
        arrow_size, arrow_style = p["arrow_size"], p["arrow_style"]
        corner_radius = p["corner_radius"]
        directed, dashed, opacity = p["directed"], p["dashed"], p["opacity"]
        label, label_segment, latex, tooltip = p["label"], p["label_segment"], p["latex"], p["tooltip"]

        saved_len = len(self.contents)
        if len(points) < 2:
            return ([], (0.0, 0.0, 0.0, 0.0), None)

        start, end = self._arrowEnds(directed)
        stroke_points = list(points)
        heads: list[tuple[Number, Number, Number]] = []
        arrow = None
        if start or end:
            style_n, scale, tip_back, line_back = self._arrowMetrics(thickness, arrow_size, arrow_style)
            arrow = (style_n, scale, tip_back)
            if end:
                heads.append((*points[-1], self._tangentAngle(points[-2:], at_end=True)))
                stroke_points[-1] = self._trimBezier(stroke_points[-2:], line_back, at_end=True)[-1]
            if start:
                heads.append((*points[0], self._tangentAngle(points[:2], at_end=False)))
                stroke_points[0] = self._trimBezier(stroke_points[:2], line_back, at_end=False)[0]
        self._emitStroke(f'<path d="{self._roundedPathData(stroke_points, corner_radius)}"', color, thickness, opacity, dashed, 'none', heads, arrow)

        pad_s = max(float(thickness), 3.0)
        pxs = [float(pt[0]) for pt in points]
        pys = [float(pt[1]) for pt in points]
        bx0, by0, bx1, by1 = min(pxs) - pad_s, min(pys) - pad_s, max(pxs) + pad_s, max(pys) + pad_s

        placed_tb: tuple[float, float, float, float] | None = None
        if label is not None:
            gap = float(text_size) * float(self.style.label_gap) + float(thickness) / 2.0
            eff_lbl, lx, ly, anchor, baseline, tex_base, tb = self._selectBestElbowLabel(
                points,
                label_segment,
                node1,
                node2,
                label,
                text_size,
                text_style,
                latex,
                gap,
                all_edge_segs=all_edge_segs,
                edge_idx=int(rec["idx"]),
                prior_label_boxes=prior_label_boxes,
            )
            lbl_idx = len(self.contents)
            if latex:
                self.addLaTeX(eff_lbl, lx, ly, scale=text_size / 16, baseline=tex_base, anchor=anchor, color=text_color)
            else:
                self.addText(eff_lbl, lx, ly, text_color, baseline=baseline, anchor=anchor, size=text_size, style=text_style)
                self._applyEdgeLabelHalo(lbl_idx)
            placed_tb = tb
            bx0, by0, bx1, by1 = min(bx0, tb[0]), min(by0, tb[1]), max(bx1, tb[2]), max(by1, tb[3])

        hit_w = max(12.0, float(thickness) + 8.0)
        hit_el = f'<path d="{self._roundedPathData(points, corner_radius)}" stroke="#000000" stroke-opacity="0" stroke-width="{hit_w:.1f}" fill="none"/>'
        self._wrapFlowTooltip(saved_len, tooltip, default_header=label, latex_header=latex, accent_color=color, hit_element=hit_el)
        emitted = list(self.contents[saved_len:])
        del self.contents[saved_len:]
        return (emitted, (bx0, by0, bx1, by1), placed_tb)

    def addElbowEdge(self, node1: str, node2: str, from_port: Port | None = None, to_port: Port | None = None, waypoints: Sequence[Point] | None = None, label: Any | None = None, label_segment: int | Literal['longest'] = 'longest', stub: Number | None = None, corner_radius: Number | None = None, color: Color | None = None, thickness: Number | None = None, dashed: bool = False, directed: Directed | None = None, opacity: Number = 1, text_color: Color | None = None, text_size: Number | None = None, text_style: str | None = None, arrow_size: Number | None = None, latex: bool = False, *, arrow_style: ArrowStyle | None = None, tooltip: str | tuple[str | None, str] | None = None) -> list[Point]:
        """Connect two nodes with an obstacle-aware orthogonal (elbow) edge.

        When ``waypoints`` is omitted, automatic routing avoids intervening
        nodes, spreads multiple edges sharing the same cardinal face, and places
        labels on the outward side of loops and bends. Waypoints (when non-empty)
        override automatic routing and are followed literally.
        """
        if node1 == node2:
            raise KeyError('can not add self edge using addElbowEdge - use addSelfEdge instead')
        if from_port is not None and from_port.upper() not in self._PORT_ANGLES:
            raise ValueError(f"invalid port {from_port!r}: supported ports are N, S, E, W")
        if to_port is not None and to_port.upper() not in self._PORT_ANGLES:
            raise ValueError(f"invalid port {to_port!r}: supported ports are N, S, E, W")
        if self._batch_depth == 0:
            self._requireNode(node1, node2)

        eff_directed: Directed = (True if self.style.directed is None else self.style.directed) if directed is None else directed
        color, thickness, text_color, text_size, arrow_size, arrow_style = self._edgeDefaults(color, thickness, text_color, text_size, arrow_size, arrow_style)
        stub = self.style.stub if stub is None else stub
        corner_radius = self.style.corner_radius if corner_radius is None else corner_radius

        wp_list = [(float(a), float(b)) for (a, b) in waypoints] if waypoints else []
        if self._batch_depth > 0:
            f_port = (from_port or "E").upper()
            t_port = (to_port or "W").upper()
        elif wp_list:
            n1, n2 = self.nodes[node1], self.nodes[node2]
            f_port = (from_port or self._portFacing(n1['x'], n1['y'], *wp_list[0])).upper()
            t_port = (to_port or self._portFacing(n2['x'], n2['y'], *wp_list[-1])).upper()
        else:
            f_port, t_port = self._chooseElbowPorts(node1, node2, from_port, to_port, stub, label=label, text_size=text_size)

        rec_idx = len(self._elbow_records)
        rec: dict[str, Any] = {
            "idx": rec_idx,
            "node1": node1,
            "node2": node2,
            "orig_from_port": from_port,
            "orig_to_port": to_port,
            "from_port": f_port,
            "to_port": t_port,
            "auto_ports": not bool(wp_list),
            "from_slot": (0, 1),
            "to_slot": (0, 1),
            "segments": [],
            "points": [],
            "content_start": len(self.contents),
            "content_end": len(self.contents),
            "params": {
                "waypoints": wp_list,
                "label": label,
                "label_segment": label_segment,
                "stub": stub,
                "corner_radius": corner_radius,
                "color": color,
                "thickness": thickness,
                "dashed": dashed,
                "directed": eff_directed,
                "opacity": opacity,
                "text_color": text_color,
                "text_size": text_size,
                "text_style": text_style,
                "arrow_size": arrow_size,
                "arrow_style": arrow_style,
                "latex": latex,
                "tooltip": tooltip,
            },
        }
        self._elbow_records.append(rec)
        if self._batch_depth > 0:
            return rec["points"]

        slot_map = self._computePortSlots()
        # Pass 1: route polylines in sequential order (preserving shared-face port spreading and channel offsets).
        running_segs: list[tuple[Point, Point]] = list(self._static_edge_segs)
        for cur_rec in self._elbow_records:
            r_idx = int(cur_rec["idx"])
            new_fs = slot_map.get((r_idx, "from"), (0, 1))
            new_ts = slot_map.get((r_idx, "to"), (0, 1))
            need_reroute = (not cur_rec["points"]) or (
                cur_rec["auto_ports"] and (new_fs != cur_rec["from_slot"] or new_ts != cur_rec["to_slot"])
            )
            cur_rec["from_slot"] = new_fs
            cur_rec["to_slot"] = new_ts
            if need_reroute:
                pts_r = self._computeElbowPoints(cur_rec, new_fs, new_ts, running_segs)
                cur_rec["points"][:] = pts_r
                cur_rec["segments"] = list(zip(pts_r[:-1], pts_r[1:])) if len(pts_r) >= 2 else []
            running_segs.extend(cur_rec["segments"])

        if len(rec["points"]) < 2:
            self._elbow_records.pop()
            return rec["points"]

        self._syncElbowMarkupAndLabels()
        return rec["points"]

    def _syncElbowMarkupAndLabels(self) -> None:
        """Emit or update SVG markup and collision-free labels for all elbow records, reusing unchanged entries."""
        if not self._elbow_records:
            self._syncFlowBounds()
            return
        all_edge_segs: list[tuple[int, int, Point, Point]] = [
            (-1, s_i, sa, sb) for s_i, (sa, sb) in enumerate(self._static_edge_segs)
        ]
        for cur_rec in self._elbow_records:
            e_i = int(cur_rec["idx"])
            for s_i, (sa, sb) in enumerate(cur_rec["segments"]):
                all_edge_segs.append((e_i, s_i, sa, sb))

        n_nodes_now = len(self.nodes)
        n_segs_now = len(all_edge_segs)
        running_label_boxes: list[tuple[float, float, float, float]] = list(self._static_label_boxes)
        shift_delta = 0

        for cur_rec in self._elbow_records:
            if shift_delta != 0:
                cur_rec["content_start"] = int(cur_rec["content_start"]) + shift_delta
                cur_rec["content_end"] = int(cur_rec["content_end"]) + shift_delta

            pts_cur = cur_rec["points"]
            has_lbl = cur_rec["params"]["label"] is not None
            can_reuse = False
            if "cached_emitted" in cur_rec and cur_rec.get("cached_pts") == pts_cur:
                if not has_lbl:
                    can_reuse = True
                elif (
                    cur_rec.get("cached_n_nodes") == n_nodes_now
                    and cur_rec.get("cached_prior_lbls") == running_label_boxes
                ):
                    prev_n_segs = int(cur_rec.get("cached_n_segs", 0))
                    prev_tb = cur_rec.get("cached_lbl_tb")
                    if (
                        prev_tb is not None
                        and n_segs_now >= prev_n_segs
                        and cur_rec.get("cached_seg_head") == all_edge_segs[:prev_n_segs]
                    ):
                        e_idx = int(cur_rec["idx"])
                        hit_new = any(
                            (e_i != e_idx) and self._segHitsBox(qa, qb, prev_tb)
                            for e_i, _, qa, qb in all_edge_segs[prev_n_segs:]
                        )
                        if not hit_new:
                            can_reuse = True

            if can_reuse:
                emitted_r = cur_rec["cached_emitted"]
                bounds_r = cur_rec["bounds"]
                lbl_tb = cur_rec.get("cached_lbl_tb")
            else:
                prior_snap = list(running_label_boxes) if has_lbl else []
                emitted_r, bounds_r, lbl_tb = self._emitElbowRecordMarkup(
                    cur_rec,
                    pts_cur,
                    all_edge_segs=all_edge_segs,
                    prior_label_boxes=running_label_boxes,
                )
                cur_rec["cached_emitted"] = emitted_r
                cur_rec["cached_pts"] = list(pts_cur)
                cur_rec["cached_lbl_tb"] = lbl_tb
                if has_lbl:
                    cur_rec["cached_n_nodes"] = n_nodes_now
                    cur_rec["cached_prior_lbls"] = prior_snap
                    cur_rec["cached_n_segs"] = n_segs_now
                    cur_rec["cached_seg_head"] = list(all_edge_segs)

            if lbl_tb is not None:
                running_label_boxes.append(lbl_tb)
            cur_rec["bounds"] = bounds_r

            c0, c1 = int(cur_rec["content_start"]), int(cur_rec["content_end"])
            if not can_reuse or (c1 - c0) != len(emitted_r):
                delta = len(emitted_r) - (c1 - c0)
                self.contents[c0:c1] = emitted_r
                cur_rec["content_end"] = c0 + len(emitted_r)
                shift_delta += delta

        self._syncFlowBounds()

    def _rebuildAllElbows(self) -> None:
        """Recompute ports, shared slots, obstacle routes, and labels across all elbow edges."""
        if not self._elbow_records:
            self._syncFlowBounds()
            return
        all_records = list(self._elbow_records)
        for r in all_records:
            self._requireNode(r["node1"], r["node2"])
        end_pos = len(self.contents)
        for r in all_records:
            r["points"].clear()
            r["segments"] = []
            r["from_slot"] = (0, 1)
            r["to_slot"] = (0, 1)
            if int(r["content_end"]) == int(r["content_start"]):
                r["content_start"] = end_pos
                r["content_end"] = end_pos
            r.pop("cached_emitted", None)

        self._elbow_records = []
        for idx_e, r in enumerate(all_records):
            r["idx"] = idx_e
            p = r["params"]
            wp_list = p["waypoints"]
            orig_fp, orig_tp = r.get("orig_from_port"), r.get("orig_to_port")
            if wp_list:
                n1, n2 = self.nodes[r["node1"]], self.nodes[r["node2"]]
                r["from_port"] = (orig_fp or self._portFacing(n1["x"], n1["y"], *wp_list[0])).upper()
                r["to_port"] = (orig_tp or self._portFacing(n2["x"], n2["y"], *wp_list[-1])).upper()
            else:
                r["from_port"], r["to_port"] = self._chooseElbowPorts(
                    r["node1"],
                    r["node2"],
                    orig_fp,
                    orig_tp,
                    p["stub"],
                    label=p["label"],
                    text_size=p["text_size"],
                )
            self._elbow_records.append(r)
            slot_map = self._computePortSlots()
            running_segs: list[tuple[Point, Point]] = list(self._static_edge_segs)
            for cur_rec in self._elbow_records:
                c_idx = int(cur_rec["idx"])
                new_fs = slot_map.get((c_idx, "from"), (0, 1))
                new_ts = slot_map.get((c_idx, "to"), (0, 1))
                need_reroute = (not cur_rec["points"]) or (
                    cur_rec["auto_ports"] and (new_fs != cur_rec["from_slot"] or new_ts != cur_rec["to_slot"])
                )
                cur_rec["from_slot"] = new_fs
                cur_rec["to_slot"] = new_ts
                if need_reroute:
                    pts_r = self._computeElbowPoints(cur_rec, new_fs, new_ts, running_segs)
                    cur_rec["points"][:] = pts_r
                    cur_rec["segments"] = list(zip(pts_r[:-1], pts_r[1:])) if len(pts_r) >= 2 else []
                running_segs.extend(cur_rec["segments"])

        self._syncElbowMarkupAndLabels()

    # ------------------------------------------------------------------ #
    # Automatic layout helpers (row, column, grid)
    # ------------------------------------------------------------------ #

    def _normalizeLayoutNode(
        self,
        spec: Any,
        used_ids: set[str],
        default_shape: NodeShape | None,
        shared_kwargs: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Normalize a string, tuple or dict node entry into :meth:`addNode` keyword arguments."""
        cfg: dict[str, Any] = dict(shared_kwargs)
        if isinstance(spec, Mapping):
            cfg.update(spec)
            raw_label = cfg.get("label")
            raw_id = cfg.get("id", raw_label)
        elif isinstance(spec, tuple):
            if len(spec) == 2:
                raw_id, raw_label = spec
            elif len(spec) == 3:
                raw_id, raw_label, tip = spec
                cfg.setdefault("tooltip", tip)
            else:
                raise ValueError("tuple node specs must be (id, label) or (id, label, tooltip)")
        else:
            raw_label = spec
            raw_id = spec

        if raw_id is None:
            base_id = "node"
        elif isinstance(raw_id, (list, tuple)):
            base_id = "_".join(str(part) for part in raw_id)
        else:
            base_id = str(raw_id)

        node_id = base_id
        if not isinstance(spec, (Mapping, tuple)) or (isinstance(spec, Mapping) and "id" not in spec):
            seq = 2
            while node_id in self.nodes or node_id in used_ids:
                node_id = f"{base_id}_{seq}"
                seq += 1
        used_ids.add(node_id)

        cfg["id"] = node_id
        cfg["label"] = raw_label
        if "shape" not in cfg or cfg["shape"] is None:
            cfg["shape"] = default_shape
        return cfg

    def _resolveLayoutShapeAndBox(
        self,
        cfg: dict[str, Any],
        *,
        max_auto_text_w: float | None = None,
        force_wrap: bool = False,
    ) -> tuple[NodeShape, float, float, bool]:
        """Compute ``(resolved_shape, width, height, is_auto)`` via :meth:`_computeNodeGeometry`."""
        s = self.style
        tsize = float(s.text_size if cfg.get("text_size") is None else cfg["text_size"])
        tstyle = s.text_style if cfg.get("text_style") is None else cfg["text_style"]
        is_tex = bool(cfg.get("latex", False))
        lbl = cfg.get("_orig_label", cfg.get("label"))
        cfg["_orig_label"] = lbl

        geom = self._computeNodeGeometry(
            cfg.get("shape"),
            lbl,
            tsize,
            tstyle,
            is_tex,
            max_auto_text_w=max_auto_text_w,
            force_wrap=force_wrap,
            for_layout=True,
        )
        cfg["label"] = geom["label"]
        return geom["resolved_shape"], float(geom["w"]), float(geom["h"]), bool(geom["is_auto"])

    @staticmethod
    def _unifyAutoShapes(
        entries: list[tuple[dict[str, Any], NodeShape, float, float, bool]],
    ) -> list[tuple[dict[str, Any], float, float]]:
        """Unify dimensions gently across auto-sized box nodes without bloating circles or specialty shapes."""
        box_ws = [
            w for _, sh, w, _, auto in entries
            if auto and not isinstance(sh, str) and sh[0] in ("rectangle", "stadium")
        ]
        box_hs = [
            h for _, sh, _, h, auto in entries
            if auto and not isinstance(sh, str) and sh[0] in ("rectangle", "stadium")
        ]
        if not box_ws or not box_hs:
            for cfg, sh, _, _, _ in entries:
                cfg["shape"] = sh
            return [(cfg, w, h) for cfg, _, w, h, _ in entries]
        uw, uh = max(box_ws), max(box_hs)
        out: list[tuple[dict[str, Any], float, float]] = []
        for cfg, sh, w, h, auto in entries:
            if not auto or isinstance(sh, str):
                cfg["shape"] = sh
                out.append((cfg, w, h))
                continue
            ntype = sh[0]
            if ntype == "rectangle":
                corner = sh[3] if len(sh) >= 4 else 0
                cfg["shape"] = ("rectangle", uh, uw, corner)
                out.append((cfg, uw, uh))
            elif ntype == "stadium":
                cfg["shape"] = ("stadium", uh, max(uw, uh))
                out.append((cfg, max(uw, uh), uh))
            else:
                cfg["shape"] = sh
                out.append((cfg, w, h))
        return out

    @staticmethod
    def _distributeExtents(
        sizes: Sequence[float],
        lo: float,
        hi: float,
        min_gaps: Sequence[float] | None = None,
    ) -> list[float]:
        """Place ``len(sizes)`` intervals across ``[lo, hi]`` with equal gaps (widening only gaps whose ``min_gaps`` exceed uniform spacing)."""
        n = len(sizes)
        if n == 0:
            return []
        if n == 1:
            return [0.5 * (lo + hi)]
        req_gaps = [0.0] * (n - 1) if min_gaps is None else [max(0.0, float(g)) for g in min_gaps]
        span = hi - lo
        tot_min = sum(sizes) + sum(req_gaps)
        if tot_min <= span + 1e-6:
            # Water-filling: keep all gaps strictly equal unless a specific min_gap exceeds uniform gap.
            final_gaps = [0.0] * (n - 1)
            free = set(range(n - 1))
            rem = max(0.0, span - sum(sizes))
            while free:
                uniform_g = rem / len(free)
                pinned = [i for i in free if req_gaps[i] > uniform_g + 1e-9]
                if not pinned:
                    for i in free:
                        final_gaps[i] = uniform_g
                    break
                for i in pinned:
                    final_gaps[i] = req_gaps[i]
                    rem = max(0.0, rem - req_gaps[i])
                    free.remove(i)
            centers: list[float] = []
            cursor = lo
            for i, sz in enumerate(sizes):
                centers.append(cursor + sz / 2.0)
                if i < n - 1:
                    cursor += sz + final_gaps[i]
            return centers
        # Constrained explicit range: scale proportionally while preserving minimum relative gaps.
        centers = []
        cursor = lo
        scale = span / max(tot_min, 1e-6) if span > 0 else 1.0
        for i, sz in enumerate(sizes):
            centers.append(cursor + 0.5 * sz * scale)
            if i < n - 1:
                cursor += (sz + req_gaps[i]) * scale
        return centers

    def _emitNodeFromDict(self, cfg: dict[str, Any], x: float, y: float) -> str:
        """Invoke :meth:`addNode` from a normalized spec dictionary and return its node ID."""
        nid = str(cfg["id"])
        self.addNode(
            nid,
            x,
            y,
            shape=cfg.get("shape"),
            label=cfg.get("label"),
            color=cfg.get("color"),
            border=cfg.get("border"),
            thickness=cfg.get("thickness"),
            opacity=cfg.get("opacity", 1),
            text_color=cfg.get("text_color"),
            text_size=cfg.get("text_size"),
            text_style=cfg.get("text_style"),
            latex=bool(cfg.get("latex", False)),
            tooltip=cfg.get("tooltip"),
        )
        return nid

    @staticmethod
    def _resolveFlowGaps(
        spec: Number | Sequence[Number] | None,
        count: int,
        param_name: str,
    ) -> list[float] | None:
        """Normalize an optional scalar or per-corridor ``gap`` / ``col_gap`` / ``row_gap`` into ``count`` pixel values."""
        if spec is None:
            return None
        if isinstance(spec, (int, float, np.number)) and not isinstance(spec, bool):
            val = float(spec)
            if not math.isfinite(val) or val < 0.0:
                raise ValueError(f"{param_name} must be a non-negative finite number")
            return [val] * count
        if isinstance(spec, Sequence) and not isinstance(spec, (str, bytes)):
            if len(spec) != count:
                raise ValueError(f"{param_name} sequence must have {count} entries, got {len(spec)}")
            out: list[float] = []
            for item in spec:
                if isinstance(item, bool) or not isinstance(item, (int, float, np.number)):
                    raise TypeError(f"{param_name} entries must be finite non-negative numbers")
                val = float(item)
                if not math.isfinite(val) or val < 0.0:
                    raise ValueError(f"{param_name} entries must be non-negative finite numbers")
                out.append(val)
            return out
        raise TypeError(f"{param_name} must be a non-negative number, a sequence of {count} numbers, or None")

    def addRow(
        self,
        nodes: Sequence[Any],
        *,
        y: Number | None = None,
        x_range: Point | None = None,
        pad: Number = 24,
        gap: Number | Sequence[Number] | None = None,
        connect: bool = True,
        directed: Directed = True,
        elbow: bool = False,
        edge_labels: Sequence[Any] | None = None,
        shape: NodeShape | None = "auto",
        uniform_size: bool = True,
        color: Color | None = None,
        border: Color | None = None,
        thickness: Number | None = None,
        text_color: Color | None = None,
        text_size: Number | None = None,
        latex: bool = False,
    ) -> list[str]:
        """Auto-size and place ``nodes`` horizontally with label- and arrow-aware gaps (or explicit ``gap`` px), returning node IDs."""
        items = list(nodes)
        if not items:
            return []
        n_gaps = max(len(items) - 1, 0)
        if edge_labels is not None and len(edge_labels) != n_gaps:
            raise ValueError("edge_labels must have len(nodes) - 1 entries")
        user_gaps = self._resolveFlowGaps(gap, n_gaps, "gap")
        shared = {
            k: v
            for k, v in {
                "color": color,
                "border": border,
                "thickness": thickness,
                "text_color": text_color,
                "text_size": text_size,
                "latex": latex if latex else None,
            }.items()
            if v is not None
        }
        s = self.style
        eff_tsize = float(s.text_size if text_size is None else text_size)
        eff_etsize = self._defaultEdgeTextSize() if text_size is None else round(0.875 * eff_tsize, 2)
        arrow_len = self._arrowLength(s.edge_thickness, s.arrow_size, s.arrow_style) if (connect and directed) else 0.0
        base_gap = (max(24.0, 1.45 * eff_tsize) + 0.6 * arrow_len) if connect else max(14.0, 0.9 * eff_tsize)
        min_gaps: list[float] = []
        max_lbl_h = 0.0
        for idx in range(max(len(items) - 1, 0)):
            elbl = edge_labels[idx] if edge_labels is not None else None
            lw, lh = self._measureEdgeLabelSpan(elbl, eff_etsize, None, latex) if elbl is not None else (0.0, 0.0)
            max_lbl_h = max(max_lbl_h, lh)
            lbl_gap = (lw + 1.25 * eff_etsize + 0.75 * arrow_len) if lw > 0 else 0.0
            min_gaps.append(max(base_gap, lbl_gap))

        used: set[str] = set()
        cfgs = [self._normalizeLayoutNode(item, used, shape, shared) for item in items]

        def _measure_with_wrap(wrap_w: float | None, force_w: bool) -> list[tuple[dict[str, Any], float, float]]:
            """Resolve and unify 1D row/column node shapes under candidate wrap width ``wrap_w``."""
            m_list = []
            for c_item in cfgs:
                c_copy = dict(c_item)
                sh_r, w_r, h_r, auto_r = self._resolveLayoutShapeAndBox(
                    c_copy, max_auto_text_w=wrap_w, force_wrap=force_w
                )
                m_list.append((c_copy, sh_r, w_r, h_r, auto_r))
            if uniform_size:
                return self._unifyAutoShapes(m_list)
            for c_copy, sh_r, _, _, _ in m_list:
                c_copy["shape"] = sh_r
            return [(c_copy, w_r, h_r) for c_copy, _, w_r, h_r, _ in m_list]

        final = _measure_with_wrap(None, False)
        p = float(pad)
        if user_gaps is not None:
            min_gaps = list(user_gaps)
        else:
            for idx_g in range(len(min_gaps)):
                sh_a, sh_b = final[idx_g][0].get("shape"), final[idx_g + 1][0].get("shape")
                d_cnt = (1 if isinstance(sh_a, tuple) and sh_a and sh_a[0] == "diamond" else 0) + (
                    1 if isinstance(sh_b, tuple) and sh_b and sh_b[0] == "diamond" else 0
                )
                if d_cnt >= 2:
                    min_gaps[idx_g] = max(min_gaps[idx_g], 5.4 * eff_tsize)
                elif d_cnt == 1:
                    min_gaps[idx_g] = max(min_gaps[idx_g], 4.2 * eff_tsize)

        if x_range is None and self._auto_width:
            nat_gaps = list(min_gaps) if user_gaps is not None else [max(mg, 3.5 * eff_tsize) for mg in min_gaps]
            nat_w = round(sum(w for _, w, _ in final) + sum(nat_gaps) + 2.0 * p, 2)
            self._base_width = nat_w
            self.width = nat_w
            self._auto_width = False

        x_lo, x_hi = (p, float(self.width) - p) if x_range is None else (float(x_range[0]), float(x_range[1]))
        avail_span = x_hi - x_lo
        req_span = sum(w for _, w, _ in final) + sum(min_gaps)

        if req_span > avail_span + 0.5 and len(items) >= 1:
            if user_gaps is None:
                # Try wrapping long node labels more compactly first before expanding canvas width.
                per_node_budget = max(68.0, (avail_span - sum(min_gaps)) / len(items) - 2.2 * eff_tsize)
                wrapped_try = _measure_with_wrap(per_node_budget, True)
                if sum(w for _, w, _ in wrapped_try) < sum(w for _, w, _ in final) - 1.0:
                    final = wrapped_try
                    req_span = sum(w for _, w, _ in final) + sum(min_gaps)
            if req_span > avail_span + 0.5 and x_range is None and self.auto_bounds:
                new_w = round(req_span + 2.0 * p, 2)
                self._base_width = new_w
                self.width = new_w
                x_hi = new_w - p

        max_node_h = max((h for _, _, h in final), default=44.0)
        lbl_headroom = (max_lbl_h + float(s.label_gap) * eff_etsize + 4.0) if max_lbl_h > 0 else 0.0
        req_h = max_node_h + 2.0 * p + lbl_headroom
        if y is None and (self._auto_height or (self.auto_bounds and req_h > float(self.height) + 0.5)):
            new_h = round(req_h, 2)
            self._base_height = new_h
            self.height = new_h
            self._auto_height = False

        self._used_auto_layout = True
        cy = float((float(self.height) + lbl_headroom * 0.4) / 2.0 if y is None else y)
        if x_range is None and len(final) >= 2:
            cap_gaps = list(min_gaps) if user_gaps is not None else [max(mg, 7.2 * eff_tsize) for mg in min_gaps]
            max_r_span = sum(w for _, w, _ in final) + sum(cap_gaps)
            if (x_hi - x_lo) > max_r_span + 1.0:
                mid_x = 0.5 * (x_lo + x_hi)
                x_lo, x_hi = mid_x - 0.5 * max_r_span, mid_x + 0.5 * max_r_span
        xs = self._distributeExtents([w for _, w, _ in final], x_lo, x_hi, min_gaps=min_gaps)
        with self.batch():
            ids = [self._emitNodeFromDict(cfg, cx, cy) for (cfg, _, _), cx in zip(final, xs)]
            if connect and len(ids) >= 2:
                for idx, (u, v) in enumerate(zip(ids, ids[1:])):
                    elbl = edge_labels[idx] if edge_labels is not None else None
                    if elbow:
                        self.addElbowEdge(u, v, label=elbl, directed=directed)
                    else:
                        self.addEdge(u, v, label=elbl, directed=directed)
        return ids

    def addColumn(
        self,
        nodes: Sequence[Any],
        *,
        x: Number | None = None,
        y_range: Point | None = None,
        pad: Number = 24,
        gap: Number | Sequence[Number] | None = None,
        connect: bool = True,
        directed: Directed = True,
        elbow: bool = False,
        edge_labels: Sequence[Any] | None = None,
        shape: NodeShape | None = "auto",
        uniform_size: bool = True,
        color: Color | None = None,
        border: Color | None = None,
        thickness: Number | None = None,
        text_color: Color | None = None,
        text_size: Number | None = None,
        latex: bool = False,
    ) -> list[str]:
        """Auto-size and place ``nodes`` vertically top-to-bottom with label- and arrow-aware gaps (or explicit ``gap`` px)."""
        items = list(nodes)
        if not items:
            return []
        n_gaps = max(len(items) - 1, 0)
        if edge_labels is not None and len(edge_labels) != n_gaps:
            raise ValueError("edge_labels must have len(nodes) - 1 entries")
        user_gaps = self._resolveFlowGaps(gap, n_gaps, "gap")
        shared = {
            k: v
            for k, v in {
                "color": color,
                "border": border,
                "thickness": thickness,
                "text_color": text_color,
                "text_size": text_size,
                "latex": latex if latex else None,
            }.items()
            if v is not None
        }
        s = self.style
        eff_tsize = float(s.text_size if text_size is None else text_size)
        eff_etsize = self._defaultEdgeTextSize() if text_size is None else round(0.875 * eff_tsize, 2)
        arrow_len = self._arrowLength(s.edge_thickness, s.arrow_size, s.arrow_style) if (connect and directed) else 0.0
        base_gap = (max(24.0, 1.5 * eff_tsize) + 0.6 * arrow_len) if connect else max(14.0, 0.9 * eff_tsize)
        min_gaps: list[float] = []
        max_side_lbl_w = 0.0
        for idx in range(max(len(items) - 1, 0)):
            elbl = edge_labels[idx] if edge_labels is not None else None
            lw, lh = self._measureEdgeLabelSpan(elbl, eff_etsize, None, latex) if elbl is not None else (0.0, 0.0)
            if elbow and lw > 0:
                max_side_lbl_w = max(max_side_lbl_w, lw + float(s.label_gap) * eff_etsize + 8.0)
                lbl_v = lh + 1.0 * eff_etsize + 0.6 * arrow_len
            elif lw > 0:
                lbl_v = lw + 1.2 * eff_etsize + 0.6 * arrow_len
            else:
                lbl_v = 0.0
            min_gaps.append(max(base_gap, lbl_v))

        used: set[str] = set()
        measured = []
        for item in items:
            cfg = self._normalizeLayoutNode(item, used, shape, shared)
            sh, w, h, auto = self._resolveLayoutShapeAndBox(cfg)
            measured.append((cfg, sh, w, h, auto))
        if uniform_size:
            final = self._unifyAutoShapes(measured)
        else:
            for cfg, sh, _, _, _ in measured:
                cfg["shape"] = sh
            final = [(cfg, w, h) for cfg, _, w, h, _ in measured]

        if user_gaps is not None:
            min_gaps = list(user_gaps)
        else:
            for idx_g in range(len(min_gaps)):
                sh_a, sh_b = final[idx_g][0].get("shape"), final[idx_g + 1][0].get("shape")
                d_cnt = (1 if isinstance(sh_a, tuple) and sh_a and sh_a[0] == "diamond" else 0) + (
                    1 if isinstance(sh_b, tuple) and sh_b and sh_b[0] == "diamond" else 0
                )
                if d_cnt >= 2:
                    min_gaps[idx_g] = max(min_gaps[idx_g], 4.4 * eff_tsize)
                elif d_cnt == 1:
                    min_gaps[idx_g] = max(min_gaps[idx_g], 3.2 * eff_tsize)

        p = float(pad)
        max_node_w = max((w for _, w, _ in final), default=80.0)
        req_w = max_node_w + 2.0 * p + 2.0 * max_side_lbl_w
        if x is None and (self._auto_width or (self.auto_bounds and req_w > float(self.width) + 0.5)):
            new_w = round(req_w, 2)
            self._base_width = new_w
            self.width = new_w
            self._auto_width = False

        if y_range is None and self._auto_height:
            nat_gaps = list(min_gaps) if user_gaps is not None else [max(mg, 2.2 * eff_tsize) for mg in min_gaps]
            nat_h = round(sum(h for _, _, h in final) + sum(nat_gaps) + 2.0 * p, 2)
            self._base_height = nat_h
            self.height = nat_h
            self._auto_height = False

        y_lo, y_hi = (p, float(self.height) - p) if y_range is None else (float(y_range[0]), float(y_range[1]))
        req_span = sum(h for _, _, h in final) + sum(min_gaps)
        if req_span > (y_hi - y_lo) + 0.5 and y_range is None and self.auto_bounds:
            new_h = round(req_span + 2.0 * p, 2)
            self._base_height = new_h
            self.height = new_h
            y_hi = new_h - p

        self._used_auto_layout = True
        cx = float(self.width / 2.0 if x is None else x)
        if y_range is None and len(final) >= 2:
            cap_cgaps = list(min_gaps) if user_gaps is not None else [max(mg, 5.0 * eff_tsize) for mg in min_gaps]
            max_c_span = sum(h for _, _, h in final) + sum(cap_cgaps)
            if (y_hi - y_lo) > max_c_span + 1.0:
                mid_y = 0.5 * (y_lo + y_hi)
                y_lo, y_hi = mid_y - 0.5 * max_c_span, mid_y + 0.5 * max_c_span
        ys = self._distributeExtents([h for _, _, h in final], y_lo, y_hi, min_gaps=min_gaps)
        with self.batch():
            ids = [self._emitNodeFromDict(cfg, cx, cy) for (cfg, _, _), cy in zip(final, ys)]
            if connect and len(ids) >= 2:
                for idx, (u, v) in enumerate(zip(ids, ids[1:])):
                    elbl = edge_labels[idx] if edge_labels is not None else None
                    if elbow:
                        self.addElbowEdge(u, v, label=elbl, directed=directed)
                    else:
                        self.addEdge(u, v, label=elbl, directed=directed)
        return ids

    def addGrid(
        self,
        grid: Sequence[Sequence[Any]],
        *,
        pad: Number = 24,
        gap: Number | None = None,
        col_gap: Number | Sequence[Number] | None = None,
        row_gap: Number | Sequence[Number] | None = None,
        x_range: Point | None = None,
        y_range: Point | None = None,
        connect: Literal["rows", "cols"] | Sequence[tuple[Any, ...]] | bool | None = None,
        directed: Directed = True,
        elbow: bool = False,
        shape: NodeShape | None = "auto",
        uniform_size: bool = True,
        color: Color | None = None,
        border: Color | None = None,
        thickness: Number | None = None,
        text_color: Color | None = None,
        text_size: Number | None = None,
        latex: bool = False,
    ) -> list[list[str | None]]:
        """Auto-size and place a 2D ``rows x cols`` matrix of nodes (``None`` leaves empty cells)."""
        rows_list = [list(r) for r in grid]
        if not rows_list or not any(rows_list):
            return []
        nrows = len(rows_list)
        ncols = max(len(r) for r in rows_list)
        for r in rows_list:
            if len(r) < ncols:
                r.extend([None] * (ncols - len(r)))
        user_cgaps = self._resolveFlowGaps(
            gap if col_gap is None else col_gap,
            max(ncols - 1, 0),
            "col_gap" if col_gap is not None else "gap",
        )
        user_rgaps = self._resolveFlowGaps(
            gap if row_gap is None else row_gap,
            max(nrows - 1, 0),
            "row_gap" if row_gap is not None else "gap",
        )

        if connect not in (None, False, True, "rows", "cols") and not (
            isinstance(connect, Sequence) and not isinstance(connect, (str, bytes))
        ):
            raise ValueError("connect must be None, False, True/'rows', 'cols', or a sequence of (u, v[, label]) tuples")
        explicit_edges: list[tuple[str, str, Any]] = []
        if isinstance(connect, Sequence) and not isinstance(connect, (str, bytes)):
            for edge in connect:
                if len(edge) == 2:
                    explicit_edges.append((str(edge[0]), str(edge[1]), None))
                elif len(edge) == 3:
                    explicit_edges.append((str(edge[0]), str(edge[1]), edge[2]))
                else:
                    raise ValueError("each connect edge tuple must be (u, v) or (u, v, label)")

        shared = {
            k: v
            for k, v in {
                "color": color,
                "border": border,
                "thickness": thickness,
                "text_color": text_color,
                "text_size": text_size,
                "latex": latex if latex else None,
            }.items()
            if v is not None
        }
        used: set[str] = set()
        coords: list[tuple[int, int]] = []
        cfgs: list[dict[str, Any]] = []
        id_to_rc: dict[str, tuple[int, int]] = {}
        for r_idx in range(nrows):
            for c_idx in range(ncols):
                cell = rows_list[r_idx][c_idx]
                if cell is None:
                    continue
                cfg = self._normalizeLayoutNode(cell, used, shape, shared)
                coords.append((r_idx, c_idx))
                cfgs.append(cfg)
                id_to_rc[str(cfg["id"])] = (r_idx, c_idx)

        if not cfgs:
            return [[None] * ncols for _ in range(nrows)]

        s = self.style
        eff_tsize = float(s.text_size if text_size is None else text_size)
        eff_etsize = self._defaultEdgeTextSize() if text_size is None else round(0.875 * eff_tsize, 2)
        arrow_len = self._arrowLength(s.edge_thickness, s.arrow_size, s.arrow_style) if directed else 0.0
        has_edges = bool(connect)
        base_col_gap = (max(36.0, 2.8 * eff_tsize) + 0.6 * arrow_len) if has_edges else max(42.0, 3.5 * eff_tsize)
        base_row_gap = (max(26.0, 1.75 * eff_tsize) + 0.5 * arrow_len) if has_edges else max(28.0, 2.2 * eff_tsize)
        col_min_gaps = [base_col_gap] * max(ncols - 1, 0)
        row_min_gaps = [base_row_gap] * max(nrows - 1, 0)

        for u_id, v_id, elbl in explicit_edges:
            if elbl is None or u_id not in id_to_rc or v_id not in id_to_rc:
                continue
            lw, lh = self._measureEdgeLabelSpan(elbl, eff_etsize, None, latex)
            if lw <= 0 and lh <= 0:
                continue
            ru, cu = id_to_rc[u_id]
            rv, cv = id_to_rc[v_id]
            if cu != cv:
                c0, c1 = min(cu, cv), max(cu, cv)
                per_gap = (lw + 1.3 * eff_etsize + 0.75 * arrow_len) / (c1 - c0)
                for cg in range(c0, c1):
                    col_min_gaps[cg] = max(col_min_gaps[cg], per_gap)
                if ru == rv and ru > 0:
                    row_min_gaps[ru - 1] = max(row_min_gaps[ru - 1], lh + 1.1 * eff_etsize)
            elif ru != rv:
                r0, r1 = min(ru, rv), max(ru, rv)
                v_need = ((lh + 1.0 * eff_etsize) if elbow else (lw + 1.2 * eff_etsize)) + 0.6 * arrow_len
                per_rgap = v_need / (r1 - r0)
                for rg in range(r0, r1):
                    row_min_gaps[rg] = max(row_min_gaps[rg], per_rgap)

        def _measure_grid(wrap_w: float | None, force_w: bool) -> tuple[list[tuple[dict[str, Any], float, float]], list[float], list[float]]:
            """Resolve 2D grid node boxes and per-column/per-row max spans under ``wrap_w``."""
            m_list = []
            for c_item in cfgs:
                c_copy = dict(c_item)
                sh_r, w_r, h_r, auto_r = self._resolveLayoutShapeAndBox(
                    c_copy, max_auto_text_w=wrap_w, force_wrap=force_w
                )
                m_list.append((c_copy, sh_r, w_r, h_r, auto_r))
            if uniform_size:
                fin = self._unifyAutoShapes(m_list)
            else:
                for c_copy, sh_r, _, _, _ in m_list:
                    c_copy["shape"] = sh_r
                fin = [(c_copy, w_r, h_r) for c_copy, _, w_r, h_r, _ in m_list]
            c_ws = [0.0] * ncols
            r_hs = [0.0] * nrows
            for (ri, ci), (_, wr, hr) in zip(coords, fin):
                c_ws[ci] = max(c_ws[ci], wr)
                r_hs[ri] = max(r_hs[ri], hr)
            def_w = max(c_ws) if any(c_ws) else 80.0
            def_h = max(r_hs) if any(r_hs) else 44.0
            c_ws = [wr if wr > 0 else def_w for wr in c_ws]
            r_hs = [hr if hr > 0 else def_h for hr in r_hs]
            return fin, c_ws, r_hs

        final, col_ws, row_hs = _measure_grid(None, False)
        p = float(pad)

        # Widen tip-to-tip gaps where diamond nodes face adjacent rows or columns so
        # cardinal vertices, arrowheads, and side labels never crowd each other.
        cell_types: dict[tuple[int, int], str] = {}
        for (ri, ci), (cfg_f, _, _) in zip(coords, final):
            sh_f = cfg_f.get("shape")
            cell_types[(ri, ci)] = sh_f[0] if isinstance(sh_f, tuple) and sh_f else str(sh_f or "")
        for rg in range(max(nrows - 1, 0)):
            max_d_stack = max(
                (
                    (1 if cell_types.get((rg, ci)) == "diamond" else 0)
                    + (1 if cell_types.get((rg + 1, ci)) == "diamond" else 0)
                    for ci in range(ncols)
                ),
                default=0,
            )
            if max_d_stack >= 2:
                row_min_gaps[rg] = max(row_min_gaps[rg], 4.6 * eff_tsize)
            elif max_d_stack == 1:
                row_min_gaps[rg] = max(row_min_gaps[rg], 3.9 * eff_tsize)
        for cg in range(max(ncols - 1, 0)):
            max_d_pair = max(
                (
                    (1 if cell_types.get((ri, cg)) == "diamond" else 0)
                    + (1 if cell_types.get((ri, cg + 1)) == "diamond" else 0)
                    for ri in range(nrows)
                ),
                default=0,
            )
            if max_d_pair >= 2:
                col_min_gaps[cg] = max(col_min_gaps[cg], 6.0 * eff_tsize)
            elif max_d_pair == 1:
                col_min_gaps[cg] = max(col_min_gaps[cg], 5.5 * eff_tsize)

        if user_cgaps is not None:
            col_min_gaps = list(user_cgaps)
        if user_rgaps is not None:
            row_min_gaps = list(user_rgaps)

        if x_range is None and self._auto_width:
            nat_cgaps = list(col_min_gaps) if user_cgaps is not None else [max(g, 5.2 * eff_tsize) for g in col_min_gaps]
            nat_w = round(sum(col_ws) + sum(nat_cgaps) + 2.0 * p, 2)
            self._base_width = nat_w
            self.width = nat_w
            self._auto_width = False

        if y_range is None and self._auto_height:
            nat_rgaps = list(row_min_gaps) if user_rgaps is not None else [max(g, 3.5 * eff_tsize) for g in row_min_gaps]
            nat_h = round(sum(row_hs) + sum(nat_rgaps) + 2.0 * p, 2)
            self._base_height = nat_h
            self.height = nat_h
            self._auto_height = False

        x_lo, x_hi = (p, float(self.width) - p) if x_range is None else (float(x_range[0]), float(x_range[1]))
        y_lo, y_hi = (p, float(self.height) - p) if y_range is None else (float(y_range[0]), float(y_range[1]))

        req_w_span = sum(col_ws) + sum(col_min_gaps)
        if req_w_span > (x_hi - x_lo) + 0.5 and ncols >= 1:
            if user_cgaps is None:
                budget_w = max(68.0, ((x_hi - x_lo) - sum(col_min_gaps)) / ncols - 2.2 * eff_tsize)
                fin_try, cw_try, rh_try = _measure_grid(budget_w, True)
                if sum(cw_try) < sum(col_ws) - 1.0:
                    final, col_ws, row_hs = fin_try, cw_try, rh_try
                    req_w_span = sum(col_ws) + sum(col_min_gaps)
            if req_w_span > (x_hi - x_lo) + 0.5 and x_range is None and self.auto_bounds:
                new_w = round(req_w_span + 2.0 * p, 2)
                self._base_width = new_w
                self.width = new_w
                x_hi = new_w - p

        req_h_span = sum(row_hs) + sum(row_min_gaps)
        if req_h_span > (y_hi - y_lo) + 0.5 and y_range is None and self.auto_bounds:
            new_h = round(req_h_span + 2.0 * p, 2)
            self._base_height = new_h
            self.height = new_h
            y_hi = new_h - p

        self._used_auto_layout = True
        if x_range is None and ncols >= 2:
            cap_gx = list(col_min_gaps) if user_cgaps is not None else [max(g, 7.2 * eff_tsize) for g in col_min_gaps]
            max_gx_span = sum(col_ws) + sum(cap_gx)
            if (x_hi - x_lo) > max_gx_span + 1.0:
                mid_gx = 0.5 * (x_lo + x_hi)
                x_lo, x_hi = mid_gx - 0.5 * max_gx_span, mid_gx + 0.5 * max_gx_span
        if y_range is None and nrows >= 2:
            cap_gy = list(row_min_gaps) if user_rgaps is not None else [max(g, 5.4 * eff_tsize) for g in row_min_gaps]
            max_gy_span = sum(row_hs) + sum(cap_gy)
            if (y_hi - y_lo) > max_gy_span + 1.0:
                mid_gy = 0.5 * (y_lo + y_hi)
                y_lo, y_hi = mid_gy - 0.5 * max_gy_span, mid_gy + 0.5 * max_gy_span

        col_xs = self._distributeExtents(col_ws, x_lo, x_hi, min_gaps=col_min_gaps)
        row_ys = self._distributeExtents(row_hs, y_lo, y_hi, min_gaps=row_min_gaps)

        id_grid: list[list[str | None]] = [[None] * ncols for _ in range(nrows)]
        with self.batch():
            for (r_idx, c_idx), (cfg, _, _) in zip(coords, final):
                id_grid[r_idx][c_idx] = self._emitNodeFromDict(cfg, col_xs[c_idx], row_ys[r_idx])

            def link_pair(u: str, v: str, lbl: Any = None) -> None:
                """Connect two grid nodes with either an elbow or straight edge."""
                if elbow:
                    self.addElbowEdge(u, v, label=lbl, directed=directed)
                else:
                    self.addEdge(u, v, label=lbl, directed=directed)

            if connect == "rows" or connect is True:
                for r_idx in range(nrows):
                    present = [nid for nid in id_grid[r_idx] if nid is not None]
                    for u, v in zip(present, present[1:]):
                        link_pair(u, v)
            elif connect == "cols":
                for c_idx in range(ncols):
                    present = [id_grid[r_idx][c_idx] for r_idx in range(nrows) if id_grid[r_idx][c_idx] is not None]
                    for u, v in zip(present, present[1:]):
                        link_pair(u, v)
            elif explicit_edges:
                for u_id, v_id, elbl in explicit_edges:
                    link_pair(u_id, v_id, elbl)
        return id_grid

    # ------------------------------------------------------------------ #
    # Subgraph containers (addGroup), swimlanes (addSwimlanes), and
    # automatic Sugiyama DAG layering (addDag)
    # ------------------------------------------------------------------ #

    def _isDarkFlowTheme(self) -> bool:
        """Return True when the active FlowStyle/background uses a dark palette."""
        for col in (self.background, self.style.node_color):
            if col and isinstance(col, str) and col != "none" and not col.startswith("url("):
                try:
                    r, g, b = _parse_rgb_stop(col)
                    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0 < 0.35
                except ValueError:
                    continue
        return False

    def _resolveGroupPalette(
        self,
        color: Color | None,
        border: Color | None,
        text_color: Color | None,
        *,
        variant: int = 0,
    ) -> tuple[Color, Color, Color, Color]:
        """Return ``(fill_color, border_color, header_band_fill, title_color)`` harmonized with :attr:`style`."""
        s = self.style
        dark = self._isDarkFlowTheme()
        try:
            br, bg, bb = _parse_rgb_stop(str(s.node_border))
        except ValueError:
            br, bg, bb = (100, 116, 139) if dark else (51, 65, 85)
        try:
            nr, ng, nb = _parse_rgb_stop(str(s.node_color))
        except ValueError:
            nr, ng, nb = (30, 41, 59) if dark else (248, 250, 252)

        def _mix(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> str:
            r = int(round(c1[0] * (1.0 - t) + c2[0] * t))
            g = int(round(c1[1] * (1.0 - t) + c2[1] * t))
            b = int(round(c1[2] * (1.0 - t) + c2[2] * t))
            return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"

        if dark:
            base_c = (15, 23, 42)
            t_fill = 0.24 if (variant % 2 == 0) else 0.34
            def_fill = _mix(base_c, (nr, ng, nb), t_fill)
            def_border = _mix((nr, ng, nb), (br, bg, bb), 0.58)
            band_fill = _mix(base_c, (br, bg, bb), 0.26)
        else:
            white = (255, 255, 255)
            t_fill = 0.08 if (variant % 2 == 0) else 0.13
            def_fill = _mix(white, (br, bg, bb), t_fill)
            def_border = _mix(white, (br, bg, bb), 0.52)
            band_fill = _mix(white, (br, bg, bb), 0.17)

        eff_fill = def_fill if color is None else color
        eff_border = def_border if border is None else border
        if color is not None and isinstance(color, str) and color != "none" and not color.startswith("url("):
            try:
                cr, cg, cb = _parse_rgb_stop(color)
                band_fill = _mix((cr, cg, cb), (br, bg, bb), 0.18 if dark else 0.12)
            except ValueError:
                pass
        eff_text = (s.text_color if text_color is None else text_color)
        return eff_fill, eff_border, band_fill, eff_text

    def _insertBackgroundGroupMarkup(self, svg_group: str, record: dict[str, Any]) -> None:
        """Insert ``svg_group`` behind all nodes/edges, ordering outer groups behind nested inner groups."""
        area = float(record["area"])
        ins_idx = self._group_cursor
        for g in self._groups:
            if float(g["area"]) < area - 1e-3:
                ins_idx = min(ins_idx, int(g["content_idx"]))
        self.contents.insert(ins_idx, svg_group)
        self._group_cursor += 1
        for g in self._groups:
            if int(g["content_idx"]) >= ins_idx:
                g["content_idx"] = int(g["content_idx"]) + 1
        for rec in self._elbow_records:
            if int(rec["content_start"]) >= ins_idx:
                rec["content_start"] = int(rec["content_start"]) + 1
            if int(rec["content_end"]) >= ins_idx:
                rec["content_end"] = int(rec["content_end"]) + 1
        record["content_idx"] = ins_idx
        self._groups.append(record)

    @staticmethod
    def _unpackGroupPad(pad: Number | Sequence[Number]) -> tuple[float, float, float, float]:
        """Normalize scalar, 2-tuple ``(px, py)``, or 4-tuple ``(l, t, r, b)`` padding."""
        if isinstance(pad, (int, float, np.number)) and not isinstance(pad, bool):
            v = float(pad)
            if v < 0.0 or not math.isfinite(v):
                raise ValueError("pad must be a non-negative finite number")
            return (v, v, v, v)
        if isinstance(pad, Sequence) and not isinstance(pad, (str, bytes)):
            vals = [float(x) for x in pad]
            if any(v < 0.0 or not math.isfinite(v) for v in vals):
                raise ValueError("pad values must be non-negative finite numbers")
            if len(vals) == 2:
                return (vals[0], vals[1], vals[0], vals[1])
            if len(vals) == 4:
                return (vals[0], vals[1], vals[2], vals[3])
        raise ValueError("pad must be a non-negative number, (pad_x, pad_y), or (left, top, right, bottom)")

    def addGroup(
        self,
        nodes: Sequence[str] = (),
        label: Any | None = None,
        *,
        id: str | None = None,
        pad: Number | Sequence[Number] = 18,
        header_align: Literal["left", "center", "right"] = "left",
        header_band: bool = False,
        color: Color | None = None,
        border: Color | None = None,
        thickness: Number = 1.5,
        dashed: bool | str = False,
        corner_radius: Number = 12,
        opacity: Number = 1.0,
        fill_opacity: Number | None = None,
        text_color: Color | None = None,
        text_size: Number | None = None,
        text_style: str | None = "bold",
        latex: bool = False,
        avoid_non_members: bool = True,
        box: tuple[Number, Number, Number, Number] | None = None,
        tooltip: str | tuple[str | None, str] | None = None,
    ) -> tuple[float, float, float, float]:
        """Draw a background subgraph container around ``nodes`` (and/or nested group IDs) and return ``(x0, y0, x1, y1)``.

        Containers always render behind nodes and edges (with larger outer groups
        automatically layered behind nested inner groups), reserve headroom for
        ``label``, and integrate with obstacle-aware elbow routing so external
        non-member arrows detour cleanly around the group when ``avoid_non_members=True``.
        """
        if id is not None and id in self.groups:
            raise KeyError(f"another group with id: {id} already exists")
        if header_align not in ("left", "center", "right"):
            raise ValueError(f"header_align must be 'left', 'center', or 'right', got {header_align!r}")

        pad_l, pad_t, pad_r, pad_b = self._unpackGroupPad(pad)
        member_nodes: set[str] = set()
        member_boxes: list[tuple[float, float, float, float]] = []

        for item_id in nodes:
            key = str(item_id)
            if key in self.nodes:
                member_nodes.add(key)
                member_boxes.append(self._nodeBBox(key, pad=0.0))
            elif key in self.groups:
                sub = self.groups[key]
                member_nodes.update(sub["members"])
                member_boxes.append(sub["box"])
            else:
                raise KeyError(f"node or group {key!r} does not exist")

        if box is not None:
            gx0, gy0, gx1, gy1 = float(box[0]), float(box[1]), float(box[2]), float(box[3])
        else:
            if not member_boxes:
                raise ValueError("addGroup requires at least one node/group ID in nodes (or an explicit box=...)")
            gx0 = min(b[0] for b in member_boxes) - pad_l
            gy0 = min(b[1] for b in member_boxes) - pad_t
            gx1 = max(b[2] for b in member_boxes) + pad_r
            gy1 = max(b[3] for b in member_boxes) + pad_b

        s = self.style
        eff_tsize = float(round(0.92 * float(s.text_size), 2) if text_size is None else text_size)
        eff_fill, eff_border, band_fill, eff_tcol = self._resolveGroupPalette(
            color, border, text_color, variant=len(self._groups)
        )

        header_h = 0.0
        tw = th = 0.0
        if label is not None and str(label) != "":
            tw, th = self._measureEdgeLabelSpan(label, eff_tsize, text_style, latex)
            header_h = th + (14.0 if header_band else 10.0)
            if box is None:
                gy0 -= header_h
                min_w = tw + 24.0
                cur_w = gx1 - gx0
                if cur_w < min_w:
                    extra_w = 0.5 * (min_w - cur_w)
                    gx0 -= extra_w
                    gx1 += extra_w

        gw = max(8.0, gx1 - gx0)
        gh = max(8.0, gy1 - gy0)
        gx1 = gx0 + gw
        gy1 = gy0 + gh
        rx = max(0.0, min(float(corner_radius), 0.5 * gw, 0.5 * gh))

        saved_len = len(self.contents)
        dash_attr = ""
        if dashed is True:
            dash_attr = ' stroke-dasharray="6,4"'
        elif isinstance(dashed, str) and dashed.strip():
            dash_attr = f' stroke-dasharray="{xml_escape(dashed.strip())}"'
        fill_op_attr = f' fill-opacity="{float(fill_opacity):.3f}"' if fill_opacity is not None else ""

        self.contents.append(
            f'<rect x="{gx0:.2f}" y="{gy0:.2f}" width="{gw:.2f}" height="{gh:.2f}" rx="{rx:.2f}"'
            f' fill="{eff_fill}"{fill_op_attr} stroke="{eff_border}" stroke-width="{float(thickness):.2f}"'
            f'{dash_attr} opacity="{float(opacity):.3f}"/>'
        )

        header_box: tuple[float, float, float, float] | None = None
        if label is not None and str(label) != "":
            if header_band and gh > header_h + 4.0:
                bh = min(gh, header_h + 4.0)
                r_top = min(rx, bh)
                band_d = (
                    f"M{gx0:.2f} {gy0 + bh:.2f} "
                    f"L{gx0:.2f} {gy0 + r_top:.2f} "
                    f"Q{gx0:.2f} {gy0:.2f} {gx0 + r_top:.2f} {gy0:.2f} "
                    f"L{gx1 - r_top:.2f} {gy0:.2f} "
                    f"Q{gx1:.2f} {gy0:.2f} {gx1:.2f} {gy0 + r_top:.2f} "
                    f"L{gx1:.2f} {gy0 + bh:.2f} Z"
                )
                self.contents.append(
                    f'<path d="{band_d}" fill="{band_fill}" stroke="none" opacity="{float(opacity):.3f}"/>'
                )
                self.contents.append(
                    f'<line x1="{gx0:.2f}" y1="{gy0 + bh:.2f}" x2="{gx1:.2f}" y2="{gy0 + bh:.2f}"'
                    f' stroke="{eff_border}" stroke-width="{max(1.0, 0.75 * float(thickness)):.2f}" opacity="{float(opacity):.3f}"/>'
                )
                ty = gy0 + 0.5 * bh
                t_base: TextBaseline = "middle"
            else:
                ty = gy0 + 7.0 + 0.5 * th
                t_base = "middle"

            if header_align == "left":
                tx = gx0 + 12.0
                t_anc: TextAnchor = "start"
                hx0, hx1 = tx - 2.0, tx + tw + 2.0
            elif header_align == "right":
                tx = gx1 - 12.0
                t_anc = "end"
                hx0, hx1 = tx - tw - 2.0, tx + 2.0
            else:
                tx = 0.5 * (gx0 + gx1)
                t_anc = "middle"
                hx0, hx1 = tx - 0.5 * tw - 2.0, tx + 0.5 * tw + 2.0

            if latex:
                self.addLaTeX(label, tx, ty, scale=eff_tsize / 16.0, baseline="middle", anchor=t_anc, color=eff_tcol)
            else:
                wt = "bold" if (text_style and "bold" in str(text_style).lower()) else None
                st_clean = (
                    "italic"
                    if (text_style and "italic" in str(text_style).lower())
                    else (None if wt else text_style)
                )
                self.addText(label, tx, ty, color=eff_tcol, baseline=t_base, anchor=t_anc, size=eff_tsize, style=st_clean, weight=wt)

            header_box = (
                max(gx0, hx0),
                gy0,
                min(gx1, hx1),
                gy0 + (min(gh, header_h + 4.0) if header_band else (header_h + 2.0)),
            )
            self._static_label_boxes.append(header_box)

        self._wrapFlowTooltip(saved_len, tooltip, default_header=label, latex_header=latex, accent_color=eff_border)
        emitted_els = self.contents[saved_len:]
        del self.contents[saved_len:]
        svg_frag = (
            emitted_els[0]
            if len(emitted_els) == 1 and emitted_els[0].startswith("<g")
            else '<g class="sf-flow-group">\n' + "\n".join(emitted_els) + "\n</g>"
        )

        grp_id = id if id is not None else f"group_{len(self._groups) + 1}"
        while id is None and grp_id in self.groups:
            grp_id = f"{grp_id}_"
        th_half = 0.5 * float(thickness)
        outer_bounds = (gx0 - th_half, gy0 - th_half, gx1 + th_half, gy1 + th_half)
        rec = {
            "id": grp_id,
            "label": label,
            "members": frozenset(member_nodes),
            "box": (gx0, gy0, gx1, gy1),
            "header_box": header_box,
            "avoid_non_members": bool(avoid_non_members),
            "area": gw * gh,
            "content_idx": 0,
        }
        self.groups[grp_id] = rec
        self._insertBackgroundGroupMarkup(svg_frag, rec)
        self._recordStaticBounds(*outer_bounds)
        if self._elbow_records and self._batch_depth == 0:
            self._rebuildAllElbows()
        return (gx0, gy0, gx1, gy1)

    @staticmethod
    def _normalizeEdgeSpecs(edges: Sequence[Any] | None) -> list[tuple[str, str, dict[str, Any]]]:
        """Normalize edge tuples ``(u, v[, label_or_dict])`` or dicts ``{'from': u, 'to': v, ...}``."""
        if not edges:
            return []
        out: list[tuple[str, str, dict[str, Any]]] = []
        for item in edges:
            if isinstance(item, Mapping):
                d = dict(item)
                u = d.pop("from", d.pop("u", d.pop("source", d.pop("node1", None))))
                v = d.pop("to", d.pop("v", d.pop("target", d.pop("node2", None))))
                if u is None or v is None:
                    raise ValueError(f"edge dict must specify 'from'/'to' (or 'u'/'v'): got {item!r}")
                out.append((str(u), str(v), d))
            elif isinstance(item, (tuple, list)):
                if len(item) == 2:
                    out.append((str(item[0]), str(item[1]), {}))
                elif len(item) == 3:
                    third = item[2]
                    if isinstance(third, Mapping):
                        out.append((str(item[0]), str(item[1]), dict(third)))
                    else:
                        out.append((str(item[0]), str(item[1]), {"label": third}))
                elif len(item) == 4 and isinstance(item[3], Mapping):
                    kw = dict(item[3])
                    kw.setdefault("label", item[2])
                    out.append((str(item[0]), str(item[1]), kw))
                else:
                    raise ValueError("edge tuples must be (u, v), (u, v, label), or (u, v, kwargs_dict)")
            else:
                raise TypeError(f"unsupported edge specification {item!r}")
        return out

    def _emitNormalizedEdge(
        self,
        u: str,
        v: str,
        kw: Mapping[str, Any],
        *,
        default_elbow: bool = True,
        default_directed: Directed = True,
        default_latex: bool = False,
    ) -> None:
        """Emit a single normalized edge via :meth:`addSelfEdge`, :meth:`addElbowEdge`, or :meth:`addEdge`."""
        opts = dict(kw)
        use_elbow = bool(opts.pop("elbow", default_elbow))
        opts.setdefault("directed", default_directed)
        if default_latex:
            opts.setdefault("latex", True)
        if u == v:
            opts.pop("from_port", None)
            opts.pop("to_port", None)
            opts.pop("waypoints", None)
            opts.pop("stub", None)
            opts.pop("corner_radius", None)
            opts.pop("label_segment", None)
            self.addSelfEdge(u, **opts)
        elif use_elbow and "curvature" not in opts:
            self.addElbowEdge(u, v, **opts)
        else:
            opts.pop("from_port", None)
            opts.pop("to_port", None)
            opts.pop("waypoints", None)
            opts.pop("stub", None)
            opts.pop("corner_radius", None)
            opts.pop("label_segment", None)
            self.addEdge(u, v, **opts)

    @staticmethod
    def _assignDagRanks(
        node_ids: Sequence[str],
        edges: Sequence[tuple[str, str]],
        pinned_ranks: Mapping[str, int] | None = None,
    ) -> tuple[dict[str, int], set[int]]:
        """Break cycles greedily (Eades-Lin-Smyth) and assign tight topological layer ranks ``0..L-1``.

        Returns ``(rank_by_node, reversed_edge_indices)``. If the input graph is
        already acyclic, ``reversed_edge_indices`` is guaranteed empty.
        """
        ids = list(node_ids)
        if not ids:
            return {}, set()
        idx_of = {nid: i for i, nid in enumerate(ids)}
        valid_edges: list[tuple[int, str, str]] = [
            (ei, u, v) for ei, (u, v) in enumerate(edges) if u != v and u in idx_of and v in idx_of
        ]

        # 1) Greedy cycle removal (Eades, Lin & Smyth) preserving declaration order on ties.
        rem: set[str] = set(ids)
        out_adj: dict[str, list[str]] = {nid: [] for nid in ids}
        in_adj: dict[str, list[str]] = {nid: [] for nid in ids}
        for _, u, v in valid_edges:
            out_adj[u].append(v)
            in_adj[v].append(u)
        out_deg = {nid: len(out_adj[nid]) for nid in ids}
        in_deg = {nid: len(in_adj[nid]) for nid in ids}

        left_seq: list[str] = []
        right_seq: list[str] = []

        def _remove_v(v_rm: str) -> None:
            rem.remove(v_rm)
            for w in out_adj[v_rm]:
                if w in rem:
                    in_deg[w] -= 1
            for u_p in in_adj[v_rm]:
                if u_p in rem:
                    out_deg[u_p] -= 1

        while rem:
            progressed = True
            while progressed and rem:
                progressed = False
                sinks = sorted((v for v in rem if out_deg[v] == 0), key=lambda x: -idx_of[x])
                for sk in sinks:
                    if sk in rem and out_deg[sk] == 0:
                        right_seq.append(sk)
                        _remove_v(sk)
                        progressed = True
                sources = sorted((v for v in rem if in_deg[v] == 0), key=lambda x: idx_of[x])
                for sr in sources:
                    if sr in rem and in_deg[sr] == 0:
                        left_seq.append(sr)
                        _remove_v(sr)
                        progressed = True
            if rem:
                best_v = max(rem, key=lambda v: (out_deg[v] - in_deg[v], -idx_of[v]))
                left_seq.append(best_v)
                _remove_v(best_v)

        right_seq.reverse()
        lin_order = left_seq + right_seq
        pos_in_order = {nid: pos for pos, nid in enumerate(lin_order)}

        reversed_indices: set[int] = set()
        dag_out: dict[str, list[str]] = {nid: [] for nid in ids}
        dag_in: dict[str, list[str]] = {nid: [] for nid in ids}
        for ei, u, v in valid_edges:
            if pos_in_order[u] < pos_in_order[v]:
                dag_out[u].append(v)
                dag_in[v].append(u)
            else:
                reversed_indices.add(ei)
                dag_out[v].append(u)
                dag_in[u].append(v)

        # 2) Topological order of the resulting DAG + longest-path initial ranks
        indeg_dag = {nid: len(dag_in[nid]) for nid in ids}
        ready = sorted((nid for nid in ids if indeg_dag[nid] == 0), key=lambda x: idx_of[x])
        topo: list[str] = []
        while ready:
            cur = ready.pop(0)
            topo.append(cur)
            for nxt in dag_out[cur]:
                indeg_dag[nxt] -= 1
                if indeg_dag[nxt] == 0:
                    ready.append(nxt)
                    ready.sort(key=lambda x: idx_of[x])

        pinned = dict(pinned_ranks or {})
        rank: dict[str, int] = {nid: int(pinned.get(nid, 0)) for nid in ids}
        for u in topo:
            for v in dag_out[u]:
                if v in pinned:
                    continue
                if rank[v] < rank[u] + 1:
                    rank[v] = rank[u] + 1

        # 3) Slack tightening: pull floating sources & slack internal vertices toward neighbors
        #    so late-joining inputs sit directly beside the stage they feed.
        for _ in range(6):
            changed = False
            for u in reversed(topo):
                if u in pinned:
                    continue
                succs = dag_out[u]
                preds = dag_in[u]
                lo_r = max((rank[p] + 1 for p in preds), default=None)
                hi_r = min((rank[s] - 1 for s in succs), default=None)
                if lo_r is None and hi_r is not None:
                    if rank[u] != hi_r:
                        rank[u] = hi_r
                        changed = True
                elif lo_r is not None and hi_r is not None and lo_r < hi_r:
                    nbr_ranks = sorted([*(rank[p] + 1 for p in preds), *(rank[s] - 1 for s in succs)])
                    target = nbr_ranks[len(nbr_ranks) // 2]
                    clamped = min(hi_r, max(lo_r, target))
                    if clamped != rank[u]:
                        rank[u] = clamped
                        changed = True
            if not changed:
                break

        # Re-zero and compact any empty rank indices (unless pinned explicitly)
        if not pinned:
            unique_ranks = sorted(set(rank.values()))
            remap = {old_r: new_r for new_r, old_r in enumerate(unique_ranks)}
            rank = {nid: remap[r] for nid, r in rank.items()}
        else:
            min_r = min(rank.values(), default=0)
            if min_r != 0:
                rank = {nid: r - min_r for nid, r in rank.items()}
        return rank, reversed_indices

    @staticmethod
    def _projectOrderedCenters(
        desired: Sequence[float],
        sizes: Sequence[float],
        min_gaps: Sequence[float],
        weights: Sequence[float] | None = None,
    ) -> list[float]:
        """Solve ``min sum_i w_i (c_i - desired_i)^2`` subject to ``c_{i+1} - c_i >= 0.5*sz_i + gap_i + 0.5*sz_{i+1}``."""
        n = len(desired)
        if n == 0:
            return []
        if n == 1:
            return [float(desired[0])]
        seps = [0.5 * float(sizes[i]) + float(min_gaps[i]) + 0.5 * float(sizes[i + 1]) for i in range(n - 1)]
        offsets = [0.0] * n
        for i in range(1, n):
            offsets[i] = offsets[i - 1] + seps[i - 1]
        # Shift variable y_i = c_i - offsets[i], turning constraints into monotonicity y_0 <= y_1 <= ... <= y_{n-1}
        ys = [float(desired[i]) - offsets[i] for i in range(n)]
        ws = [1.0] * n if weights is None else [max(0.05, float(w)) for w in weights]
        # Pool-Adjacent-Violators (exact L2 isotonic regression in O(n))
        blocks: list[list[float]] = []  # [weighted_sum, total_weight, count]
        for y_val, w_val in zip(ys, ws):
            blocks.append([y_val * w_val, w_val, 1])
            while len(blocks) >= 2:
                b_prev, b_cur = blocks[-2], blocks[-1]
                if (b_prev[0] / b_prev[1]) <= (b_cur[0] / b_cur[1]) + 1e-9:
                    break
                b_prev[0] += b_cur[0]
                b_prev[1] += b_cur[1]
                b_prev[2] += b_cur[2]
                blocks.pop()
        out_y: list[float] = []
        for w_sum, w_tot, cnt in blocks:
            val = w_sum / w_tot
            out_y.extend([val] * int(cnt))
        return [out_y[i] + offsets[i] for i in range(n)]

    def addDag(
        self,
        nodes: Sequence[Any] | Mapping[str, Any] | None = None,
        edges: Sequence[Any] = (),
        *,
        direction: Literal["LR", "TB", "RL", "BT"] = "LR",
        groups: Sequence[Any] | Mapping[str, Sequence[str]] | None = None,
        pad: Number = 24,
        gap: Number | None = None,
        layer_gap: Number | Sequence[Number] | None = None,
        node_gap: Number | None = None,
        elbow: bool = True,
        directed: Directed = True,
        shape: NodeShape | None = "auto",
        uniform_size: bool = False,
        color: Color | None = None,
        border: Color | None = None,
        thickness: Number | None = None,
        text_color: Color | None = None,
        text_size: Number | None = None,
        latex: bool = False,
    ) -> list[list[str]]:
        """Automatically layer, order, align, and route an arbitrary directed graph or cyclic flowchart.

        Implements a 5-phase Sugiyama layout in pure Python (greedy feedback-arc
        cycle breaking, slack-tightened topological ranking, virtual dummy corridors
        with 2-sided barycenter + transpose crossing minimization, exact isotonic
        barycentric coordinate alignment, and batch obstacle-aware routing), returning
        ``layers: list[list[str]]`` of node IDs from source rank to sink rank.
        """
        dir_up = str(direction).strip().upper()
        if dir_up not in ("LR", "TB", "RL", "BT"):
            raise ValueError(f"direction must be 'LR', 'TB', 'RL', or 'BT', got {direction!r}")
        horiz = dir_up in ("LR", "RL")
        rev_dir = dir_up in ("RL", "BT")

        norm_edges = self._normalizeEdgeSpecs(edges)
        shared = {
            k: v
            for k, v in {
                "color": color,
                "border": border,
                "thickness": thickness,
                "text_color": text_color,
                "text_size": text_size,
                "latex": latex if latex else None,
            }.items()
            if v is not None
        }

        raw_node_list: list[Any] = []
        if isinstance(nodes, Mapping):
            for k_id, v_spec in nodes.items():
                if isinstance(v_spec, Mapping):
                    d_cp = dict(v_spec)
                    d_cp.setdefault("id", k_id)
                    raw_node_list.append(d_cp)
                else:
                    raw_node_list.append((str(k_id), v_spec))
        elif nodes is not None:
            raw_node_list.extend(nodes)

        used_ids: set[str] = set()
        cfgs_by_id: dict[str, dict[str, Any]] = {}
        ordered_ids: list[str] = []
        pinned_ranks: dict[str, int] = {}
        inline_groups: dict[str, list[str]] = {}

        for spec in raw_node_list:
            if spec is None:
                continue
            cfg = self._normalizeLayoutNode(spec, used_ids, shape, shared)
            nid = str(cfg["id"])
            if "rank" in cfg and cfg["rank"] is not None:
                pinned_ranks[nid] = int(cfg["rank"])
            elif "layer" in cfg and isinstance(cfg["layer"], (int, np.integer)):
                pinned_ranks[nid] = int(cfg["layer"])
            grp_name = cfg.get("group")
            if grp_name is not None:
                inline_groups.setdefault(str(grp_name), []).append(nid)
            cfgs_by_id[nid] = cfg
            ordered_ids.append(nid)

        for u_id, v_id, _ in norm_edges:
            for ep_id in (u_id, v_id):
                if ep_id not in cfgs_by_id and ep_id not in self.nodes:
                    cfg = self._normalizeLayoutNode((ep_id, ep_id), used_ids, shape, shared)
                    cfgs_by_id[ep_id] = cfg
                    ordered_ids.append(ep_id)

        if not ordered_ids:
            return []

        # Normalize optional declarative groups
        group_specs: list[dict[str, Any]] = []
        node_to_group: dict[str, int] = {}
        for g_lbl, g_members in inline_groups.items():
            group_specs.append({"label": g_lbl, "nodes": list(g_members)})
        if groups is not None:
            if isinstance(groups, Mapping):
                for g_lbl, g_members in groups.items():
                    group_specs.append({"label": g_lbl, "nodes": [str(m) for m in g_members]})
            else:
                for g_item in groups:
                    if isinstance(g_item, Mapping):
                        gd = dict(g_item)
                        gd["nodes"] = [str(m) for m in gd.get("nodes", ())]
                        group_specs.append(gd)
                    elif isinstance(g_item, (tuple, list)) and len(g_item) >= 2:
                        gd = {"label": g_item[0], "nodes": [str(m) for m in g_item[1]]}
                        if len(g_item) >= 3 and isinstance(g_item[2], Mapping):
                            gd.update(g_item[2])
                        elif len(g_item) >= 3:
                            gd["color"] = g_item[2]
                        group_specs.append(gd)
                    else:
                        raise ValueError(f"unsupported group spec in addDag: {g_item!r}")
        for g_idx, gd in enumerate(group_specs):
            for m_id in gd["nodes"]:
                node_to_group.setdefault(str(m_id), g_idx)

        # Phase 1 & 2: Cycle breaking + slack-tightened rank assignment
        rank_map, rev_set = self._assignDagRanks(
            ordered_ids,
            [(u, v) for u, v, _ in norm_edges],
            pinned_ranks=pinned_ranks,
        )
        n_layers = max(rank_map.values(), default=0) + 1

        # Measure all real nodes via unified _resolveLayoutShapeAndBox
        s = self.style
        eff_tsize = float(s.text_size if text_size is None else text_size)
        eff_etsize = self._defaultEdgeTextSize() if text_size is None else round(0.875 * eff_tsize, 2)
        arrow_len = self._arrowLength(s.edge_thickness, s.arrow_size, s.arrow_style) if directed else 0.0

        m_entries = []
        for nid in ordered_ids:
            c_item = cfgs_by_id[nid]
            sh_r, w_r, h_r, auto_r = self._resolveLayoutShapeAndBox(c_item)
            m_entries.append((c_item, sh_r, w_r, h_r, auto_r))
        if uniform_size:
            fin_nodes = self._unifyAutoShapes(m_entries)
        else:
            for c_item, sh_r, _, _, _ in m_entries:
                c_item["shape"] = sh_r
            fin_nodes = [(c_item, w_r, h_r) for c_item, _, w_r, h_r, _ in m_entries]
        size_by_id: dict[str, tuple[float, float]] = {
            str(c_item["id"]): (w_r, h_r) for c_item, w_r, h_r in fin_nodes
        }

        # Phase 3: Proper layering with virtual dummy corridor vertices for skip-rank edges
        layer_vertices: list[list[str]] = [[] for _ in range(n_layers)]
        decl_idx = {nid: i for i, nid in enumerate(ordered_ids)}
        for nid in ordered_ids:
            layer_vertices[rank_map[nid]].append(nid)

        dummy_cross_span: dict[str, float] = {}
        proper_down: dict[str, list[str]] = {nid: [] for nid in ordered_ids}
        proper_up: dict[str, list[str]] = {nid: [] for nid in ordered_ids}
        dummy_seq = 0
        corridor_cross = max(26.0, 2.2 * eff_etsize)

        for ei, (orig_u, orig_v, ekw) in enumerate(norm_edges):
            if orig_u == orig_v or orig_u not in rank_map or orig_v not in rank_map:
                continue
            u, v = (orig_v, orig_u) if ei in rev_set else (orig_u, orig_v)
            ru, rv = rank_map[u], rank_map[v]
            if ru == rv:
                continue
            if ru > rv:
                u, v, ru, rv = v, u, rv, ru
            elbl = ekw.get("label")
            lw, lh = self._measureEdgeLabelSpan(elbl, eff_etsize, None, latex) if elbl is not None else (0.0, 0.0)
            d_span = max(corridor_cross, (lh if horiz else lw) + 18.0)
            prev_v = u
            for r_mid in range(ru + 1, rv):
                d_id = f"__dag_dummy_{dummy_seq}"
                dummy_seq += 1
                dummy_cross_span[d_id] = d_span
                decl_idx[d_id] = len(ordered_ids) + dummy_seq
                layer_vertices[r_mid].append(d_id)
                proper_down.setdefault(prev_v, []).append(d_id)
                proper_up.setdefault(d_id, []).append(prev_v)
                proper_down.setdefault(d_id, [])
                prev_v = d_id
            proper_down.setdefault(prev_v, []).append(v)
            proper_up.setdefault(v, []).append(prev_v)

        def _bipartite_crossings(upper: list[str], lower: list[str]) -> int:
            pos_low = {v_l: idx_l for idx_l, v_l in enumerate(lower)}
            pairs: list[tuple[int, int]] = []
            for idx_u, v_u in enumerate(upper):
                for nb_v in proper_down.get(v_u, ()):
                    if nb_v in pos_low:
                        pairs.append((idx_u, pos_low[nb_v]))
            pairs.sort()
            # Inversion count in pairs[k][1]
            cross = 0
            m_p = len(pairs)
            for a_i in range(m_p):
                ya = pairs[a_i][1]
                for b_i in range(a_i + 1, m_p):
                    if pairs[a_i][0] < pairs[b_i][0] and ya > pairs[b_i][1]:
                        cross += 1
            return cross

        # Initial within-layer sort by group affinity + declaration order
        for r_i in range(n_layers):
            layer_vertices[r_i].sort(key=lambda v: (node_to_group.get(v, 9999), decl_idx.get(v, 0)))

        # 2-sided barycenter sweeps + adjacent-transpose local crossing reduction
        for sweep in range(12):
            rng_layers = range(1, n_layers) if (sweep % 2 == 0) else range(n_layers - 2, -1, -1)
            for r_i in rng_layers:
                cur_list = layer_vertices[r_i]
                if len(cur_list) <= 1:
                    continue
                pos_prev = {v: i for i, v in enumerate(layer_vertices[r_i - 1])} if r_i > 0 else {}
                pos_next = {v: i for i, v in enumerate(layer_vertices[r_i + 1])} if (r_i + 1 < n_layers) else {}
                cur_pos = {v: i for i, v in enumerate(cur_list)}
                bary: dict[str, float] = {}
                for v in cur_list:
                    nbr_coords: list[float] = []
                    if sweep % 2 == 0:
                        nbr_coords.extend(float(pos_prev[p]) for p in proper_up.get(v, ()) if p in pos_prev)
                        if not nbr_coords:
                            nbr_coords.extend(float(pos_next[nx]) for nx in proper_down.get(v, ()) if nx in pos_next)
                    else:
                        nbr_coords.extend(float(pos_next[nx]) for nx in proper_down.get(v, ()) if nx in pos_next)
                        if not nbr_coords:
                            nbr_coords.extend(float(pos_prev[p]) for p in proper_up.get(v, ()) if p in pos_prev)
                    bary[v] = (sum(nbr_coords) / len(nbr_coords)) if nbr_coords else float(cur_pos[v])
                cur_list.sort(key=lambda v: (round(bary[v], 4), node_to_group.get(v, 9999), cur_pos[v]))

                # Local adjacent-swap polish strictly reducing crossings
                improved = True
                while improved:
                    improved = False
                    for i_sw in range(len(cur_list) - 1):
                        v_a, v_b = cur_list[i_sw], cur_list[i_sw + 1]
                        c_before = (
                            (_bipartite_crossings(layer_vertices[r_i - 1], cur_list) if r_i > 0 else 0)
                            + (_bipartite_crossings(cur_list, layer_vertices[r_i + 1]) if (r_i + 1 < n_layers) else 0)
                        )
                        cur_list[i_sw], cur_list[i_sw + 1] = v_b, v_a
                        c_after = (
                            (_bipartite_crossings(layer_vertices[r_i - 1], cur_list) if r_i > 0 else 0)
                            + (_bipartite_crossings(cur_list, layer_vertices[r_i + 1]) if (r_i + 1 < n_layers) else 0)
                        )
                        if c_after < c_before:
                            improved = True
                        else:
                            cur_list[i_sw], cur_list[i_sw + 1] = v_a, v_b

        # Phase 4: Transverse & primary-axis coordinate assignment
        base_node_gap = float(node_gap) if node_gap is not None else max(26.0, 2.1 * eff_tsize)
        if node_gap is not None and float(node_gap) < 0.0:
            raise ValueError("node_gap must be a non-negative number")

        layer_cross_sizes: list[list[float]] = []
        layer_cross_gaps: list[list[float]] = []
        layer_prim_spans: list[float] = []

        for r_i in range(n_layers):
            v_list = layer_vertices[r_i]
            c_sizes: list[float] = []
            p_max = 40.0
            for v in v_list:
                if v in size_by_id:
                    nw, nh = size_by_id[v]
                    c_sizes.append(nh if horiz else nw)
                    p_max = max(p_max, nw if horiz else nh)
                else:
                    c_sizes.append(dummy_cross_span[v])
            c_gaps: list[float] = []
            for i_g in range(max(len(v_list) - 1, 0)):
                va, vb = v_list[i_g], v_list[i_g + 1]
                g_val = base_node_gap
                if node_gap is None:
                    sha = cfgs_by_id[va].get("shape") if va in cfgs_by_id else None
                    shb = cfgs_by_id[vb].get("shape") if vb in cfgs_by_id else None
                    d_cnt = (1 if isinstance(sha, tuple) and sha and sha[0] == "diamond" else 0) + (
                        1 if isinstance(shb, tuple) and shb and shb[0] == "diamond" else 0
                    )
                    if d_cnt >= 2:
                        g_val = max(g_val, (4.6 if horiz else 5.8) * eff_tsize)
                    elif d_cnt == 1:
                        g_val = max(g_val, (3.6 if horiz else 4.6) * eff_tsize)
                ga, gb = node_to_group.get(va), node_to_group.get(vb)
                if ga is not None or gb is not None:
                    if ga != gb:
                        g_val += 46.0 + 1.2 * eff_tsize
                c_gaps.append(g_val)
            layer_cross_sizes.append(c_sizes)
            layer_cross_gaps.append(c_gaps)
            layer_prim_spans.append(p_max)

        # Initialize each layer centered around transverse coordinate 0.0, then refine via isotonic barycenter passes
        cross_pos: dict[str, float] = {}
        for r_i, v_list in enumerate(layer_vertices):
            szs = layer_cross_sizes[r_i]
            gps = layer_cross_gaps[r_i]
            tot = sum(szs) + sum(gps)
            cur = -0.5 * tot
            for i_v, v in enumerate(v_list):
                cross_pos[v] = cur + 0.5 * szs[i_v]
                if i_v < len(v_list) - 1:
                    cur += szs[i_v] + gps[i_v]

        for it_align in range(10):
            rng_l = range(1, n_layers) if (it_align % 2 == 0) else range(n_layers - 2, -1, -1)
            for r_i in rng_l:
                v_list = layer_vertices[r_i]
                if not v_list:
                    continue
                desired: list[float] = []
                weights: list[float] = []
                for v in v_list:
                    ups = proper_up.get(v, ())
                    downs = proper_down.get(v, ())
                    nbrs = ups if (it_align % 2 == 0 and ups) else (downs if (it_align % 2 == 1 and downs) else (ups + downs))
                    if nbrs:
                        avg_c = sum(cross_pos[nb] for nb in nbrs) / len(nbrs)
                        desired.append(0.75 * avg_c + 0.25 * cross_pos[v])
                        # Dummy corridor vertices pull strongly to stay collinear across skip spans
                        weights.append(2.5 if v in dummy_cross_span else (1.0 + 0.25 * len(nbrs)))
                    else:
                        desired.append(cross_pos[v])
                        weights.append(0.5)
                proj = self._projectOrderedCenters(desired, layer_cross_sizes[r_i], layer_cross_gaps[r_i], weights=weights)
                for v, c_val in zip(v_list, proj):
                    cross_pos[v] = c_val

        # Inter-layer primary gaps (accounting for labels, fan-out crowding, diamonds, and group boundaries)
        user_lgaps = self._resolveFlowGaps(
            gap if layer_gap is None else layer_gap,
            max(n_layers - 1, 0),
            "layer_gap" if layer_gap is not None else "gap",
        )
        base_lgap = (max(48.0, 3.8 * eff_tsize) if horiz else max(42.0, 3.3 * eff_tsize)) + 0.75 * arrow_len
        lgaps = [base_lgap] * max(n_layers - 1, 0)
        cross_counts = [0] * max(n_layers - 1, 0)

        for u_id, v_id, ekw in norm_edges:
            if u_id == v_id or u_id not in rank_map or v_id not in rank_map:
                continue
            ru, rv = rank_map[u_id], rank_map[v_id]
            if ru == rv:
                continue
            r0, r1 = min(ru, rv), max(ru, rv)
            for rg in range(r0, r1):
                cross_counts[rg] += 1
            elbl = ekw.get("label")
            if elbl is not None:
                lw, lh = self._measureEdgeLabelSpan(elbl, eff_etsize, None, latex)
                need = ((lw + 1.45 * eff_etsize + 0.85 * arrow_len) if horiz else (lh + 1.4 * eff_etsize + 0.7 * arrow_len))
                per_g = need / (r1 - r0)
                for rg in range(r0, r1):
                    lgaps[rg] = max(lgaps[rg], per_g)
            if node_to_group.get(u_id) != node_to_group.get(v_id):
                for rg in range(r0, r1):
                    lgaps[rg] = max(lgaps[rg], base_lgap + 26.0)

        for rg in range(max(n_layers - 1, 0)):
            lgaps[rg] += min(48.0, 8.0 * max(0, cross_counts[rg] - 2))
            has_d0 = any(
                isinstance(cfgs_by_id[v].get("shape"), tuple) and cfgs_by_id[v]["shape"][0] == "diamond"
                for v in layer_vertices[rg] if v in cfgs_by_id
            )
            has_d1 = any(
                isinstance(cfgs_by_id[v].get("shape"), tuple) and cfgs_by_id[v]["shape"][0] == "diamond"
                for v in layer_vertices[rg + 1] if v in cfgs_by_id
            )
            if has_d0 and has_d1:
                lgaps[rg] = max(lgaps[rg], (6.0 if horiz else 4.8) * eff_tsize)
            elif has_d0 or has_d1:
                lgaps[rg] = max(lgaps[rg], (5.2 if horiz else 4.0) * eff_tsize)

        if user_lgaps is not None:
            lgaps = list(user_lgaps)

        # Shift transverse coordinates to start at pad (+ group header headroom when groups exist)
        p = float(pad)
        grp_margin = (26.0 + 1.2 * eff_tsize) if group_specs else 0.0
        min_cross = min(
            (cross_pos[nid] - 0.5 * (size_by_id[nid][1] if horiz else size_by_id[nid][0]) for nid in ordered_ids),
            default=0.0,
        )
        max_cross = max(
            (cross_pos[nid] + 0.5 * (size_by_id[nid][1] if horiz else size_by_id[nid][0]) for nid in ordered_ids),
            default=80.0,
        )
        cross_span_total = (max_cross - min_cross) + 2.0 * (p + grp_margin)
        prim_span_total = sum(layer_prim_spans) + sum(lgaps) + 2.0 * (p + grp_margin)

        req_w = prim_span_total if horiz else cross_span_total
        req_h = cross_span_total if horiz else prim_span_total

        if self._auto_width or (self.auto_bounds and req_w > float(self.width) + 0.5):
            self._base_width = round(req_w, 2)
            self.width = self._base_width
            self._auto_width = False
        if self._auto_height or (self.auto_bounds and req_h > float(self.height) + 0.5):
            self._base_height = round(req_h, 2)
            self.height = self._base_height
            self._auto_height = False

        self._used_auto_layout = True
        eff_prim_spans = list(reversed(layer_prim_spans)) if rev_dir else layer_prim_spans
        eff_lgaps = list(reversed(lgaps)) if rev_dir else lgaps

        prim_lo = p + grp_margin
        prim_hi = (float(self.width) if horiz else float(self.height)) - (p + grp_margin)
        max_cap_span = sum(eff_prim_spans) + sum(eff_lgaps)
        if prim_hi - prim_lo > max_cap_span + 1.0:
            mid_p = 0.5 * (prim_lo + prim_hi)
            prim_lo, prim_hi = mid_p - 0.5 * max_cap_span, mid_p + 0.5 * max_cap_span
        prim_centers_ordered = self._distributeExtents(eff_prim_spans, prim_lo, prim_hi, min_gaps=eff_lgaps)
        if rev_dir:
            prim_centers_ordered.reverse()

        cross_avail = float(self.height) if horiz else float(self.width)
        cross_shift = 0.5 * cross_avail - 0.5 * (min_cross + max_cross)

        # Phase 5: Emit nodes, optional subgraph groups, and routed edges in a single batch
        layers_out: list[list[str]] = [
            [v for v in layer_vertices[r_i] if v in cfgs_by_id] for r_i in range(n_layers)
        ]
        with self.batch():
            for r_i, real_ids in enumerate(layers_out):
                p_coord = prim_centers_ordered[r_i]
                for nid in real_ids:
                    c_coord = cross_pos[nid] + cross_shift
                    nx, ny = (p_coord, c_coord) if horiz else (c_coord, p_coord)
                    self._emitNodeFromDict(cfgs_by_id[nid], nx, ny)

            for gd in group_specs:
                g_nodes = [m for m in gd["nodes"] if m in self.nodes]
                if not g_nodes:
                    continue
                g_kw = {
                    k: v
                    for k, v in gd.items()
                    if k not in ("nodes", "label", "title")
                }
                g_lbl = gd.get("label", gd.get("title"))
                self.addGroup(g_nodes, label=g_lbl, **g_kw)

            for u_id, v_id, ekw in norm_edges:
                self._emitNormalizedEdge(
                    u_id,
                    v_id,
                    ekw,
                    default_elbow=elbow,
                    default_directed=directed,
                    default_latex=latex,
                )

        return layers_out

    def addSwimlanes(
        self,
        lanes: Sequence[Any] | Mapping[str, Sequence[Any]],
        *,
        edges: Sequence[Any] | None = None,
        orientation: Literal["horizontal", "vertical"] = "horizontal",
        auto_rank: bool = False,
        header_size: Number | None = None,
        header_rotate: bool = False,
        lane_gap: Number = 0,
        pad: Number = 20,
        col_gap: Number | Sequence[Number] | None = None,
        row_gap: Number | Sequence[Number] | None = None,
        elbow: bool = True,
        directed: Directed = True,
        shape: NodeShape | None = "auto",
        uniform_size: bool = True,
        corner_radius: Number = 10,
        latex: bool = False,
    ) -> list[list[str | None]]:
        """Build a horizontal (row-band) or vertical (column-band) swimlane diagram with cross-lane routing.

        ``lanes`` may be a dict ``{"Client": [...], "Service": [...]}`` or a
        sequence of ``(title, nodes[, color])`` tuples / ``{"title": ..., "nodes": [...]}``
        dicts. Use ``None`` placeholders in ``nodes`` to align stages explicitly across
        lanes, or set ``auto_rank=True`` to assign topological stages automatically from ``edges``.
        """
        orient = str(orientation).strip().lower()
        if orient not in ("horizontal", "vertical"):
            raise ValueError(f"orientation must be 'horizontal' or 'vertical', got {orientation!r}")
        is_horiz = orient == "horizontal"
        lgap_px = float(lane_gap)
        if lgap_px < 0.0 or not math.isfinite(lgap_px):
            raise ValueError("lane_gap must be a non-negative finite number")

        raw_lanes: list[dict[str, Any]] = []
        if isinstance(lanes, Mapping):
            for k_title, v_nodes in lanes.items():
                raw_lanes.append({"title": k_title, "nodes": list(v_nodes)})
        else:
            for item in lanes:
                if isinstance(item, Mapping):
                    d = dict(item)
                    d.setdefault("title", d.get("label", ""))
                    d["nodes"] = list(d.get("nodes", ()))
                    raw_lanes.append(d)
                elif isinstance(item, (tuple, list)) and len(item) >= 2:
                    d = {"title": item[0], "nodes": list(item[1])}
                    if len(item) >= 3:
                        if isinstance(item[2], Mapping):
                            d.update(item[2])
                        else:
                            d["color"] = item[2]
                    raw_lanes.append(d)
                else:
                    raise ValueError(f"each swimlane must be (title, nodes[, color]) or a dict, got {item!r}")

        if not raw_lanes:
            return []

        norm_edges = self._normalizeEdgeSpecs(edges)
        s = self.style
        eff_tsize = float(s.text_size)
        eff_etsize = self._defaultEdgeTextSize()
        arrow_len = self._arrowLength(s.edge_thickness, s.arrow_size, s.arrow_style) if directed else 0.0
        shared = {"latex": True} if latex else {}

        used_ids: set[str] = set()
        lane_entries: list[list[dict[str, Any] | None]] = []
        all_cfgs: list[dict[str, Any]] = []
        ordered_ids: list[str] = []
        node_lane_idx: dict[str, int] = {}

        for l_idx, l_spec in enumerate(raw_lanes):
            row_out: list[dict[str, Any] | None] = []
            for cell in l_spec["nodes"]:
                if cell is None:
                    row_out.append(None)
                else:
                    cfg = self._normalizeLayoutNode(cell, used_ids, shape, shared)
                    nid = str(cfg["id"])
                    row_out.append(cfg)
                    all_cfgs.append(cfg)
                    ordered_ids.append(nid)
                    node_lane_idx[nid] = l_idx
            lane_entries.append(row_out)

        m_list = []
        for cfg in all_cfgs:
            sh_r, w_r, h_r, auto_r = self._resolveLayoutShapeAndBox(cfg)
            m_list.append((cfg, sh_r, w_r, h_r, auto_r))
        if uniform_size and m_list:
            fin_list = self._unifyAutoShapes(m_list)
        else:
            for cfg, sh_r, _, _, _ in m_list:
                cfg["shape"] = sh_r
            fin_list = [(cfg, w_r, h_r) for cfg, _, w_r, h_r, _ in m_list]
        dims_by_id = {str(c["id"]): (w_r, h_r) for c, w_r, h_r in fin_list}
        cfg_by_id = {str(c["id"]): c for c, _, _ in fin_list}

        n_lanes = len(raw_lanes)
        # Determine stage index and sub-track (when auto_rank places >=2 nodes of the same lane in one stage)
        placement: dict[str, tuple[int, int, int]] = {}  # nid -> (lane_idx, stage_idx, sub_idx)
        lane_sub_counts: list[int] = [1] * n_lanes

        if auto_rank and ordered_ids:
            rank_map, _ = self._assignDagRanks(ordered_ids, [(u, v) for u, v, _ in norm_edges])
            n_stages = max(rank_map.values(), default=0) + 1
            buckets: dict[tuple[int, int], list[str]] = {}
            for nid in ordered_ids:
                li = node_lane_idx[nid]
                st_i = rank_map[nid]
                buckets.setdefault((li, st_i), []).append(nid)
            for (li, st_i), members in buckets.items():
                lane_sub_counts[li] = max(lane_sub_counts[li], len(members))
                for sub_i, nid in enumerate(members):
                    placement[nid] = (li, st_i, sub_i)
        else:
            n_stages = max((len(le) for le in lane_entries), default=1)
            n_stages = max(n_stages, 1)
            for li, le in enumerate(lane_entries):
                for st_i, cfg_or_none in enumerate(le):
                    if cfg_or_none is not None:
                        placement[str(cfg_or_none["id"])] = (li, st_i, 0)

        # Compute stage spans (columns for horizontal swimlanes, rows for vertical swimlanes)
        stage_spans = [0.0] * n_stages
        lane_inner_spans = [0.0] * n_lanes
        sub_gap = max(20.0, 1.7 * eff_tsize)

        for li in range(n_lanes):
            n_subs = lane_sub_counts[li]
            sub_max = [0.0] * n_subs
            for nid, (p_li, p_st, p_sub) in placement.items():
                if p_li != li:
                    continue
                nw, nh = dims_by_id[nid]
                stage_spans[p_st] = max(stage_spans[p_st], nw if is_horiz else nh)
                sub_max[p_sub] = max(sub_max[p_sub], nh if is_horiz else nw)
            raw_inner = sum(s_m if s_m > 0 else 44.0 for s_m in sub_max) + sub_gap * max(n_subs - 1, 0)
            lane_inner_spans[li] = max(52.0, raw_inner)

        def_stage = max(stage_spans, default=96.0)
        stage_spans = [sp if sp > 0 else (def_stage if def_stage > 0 else 96.0) for sp in stage_spans]

        # Stage gaps & internal lane breathing room
        base_sgap = (max(44.0, 3.4 * eff_tsize) if is_horiz else max(36.0, 2.8 * eff_tsize)) + 0.7 * arrow_len
        stage_gaps = [base_sgap] * max(n_stages - 1, 0)
        lane_pad_cross = [max(24.0, 1.9 * eff_tsize)] * n_lanes

        for u_id, v_id, ekw in norm_edges:
            if u_id not in placement or v_id not in placement or u_id == v_id:
                continue
            lu, su, _ = placement[u_id]
            lv, sv, _ = placement[v_id]
            elbl = ekw.get("label")
            lw, lh = self._measureEdgeLabelSpan(elbl, eff_etsize, None, latex) if elbl is not None else (0.0, 0.0)
            if su != sv:
                s0, s1 = min(su, sv), max(su, sv)
                if lw > 0 or lh > 0:
                    need = ((lw + 1.4 * eff_etsize + 0.8 * arrow_len) if is_horiz else (lh + 1.3 * eff_etsize + 0.6 * arrow_len))
                    per_s = need / (s1 - s0)
                    for sg in range(s0, s1):
                        stage_gaps[sg] = max(stage_gaps[sg], per_s)
                if lu == lv and abs(sv - su) > 1:
                    # Intra-lane skip/feedback edge needs extra lane corridor height/width!
                    lane_pad_cross[lu] = max(lane_pad_cross[lu], 34.0 + (lh if is_horiz else lw))
            elif lu != lv and (lw > 0 or lh > 0):
                l0, l1 = min(lu, lv), max(lu, lv)
                extra_c = ((lh + 1.1 * eff_etsize) if is_horiz else (lw + 1.2 * eff_etsize)) / max(1, l1 - l0)
                lane_pad_cross[l0] = max(lane_pad_cross[l0], 0.5 * extra_c + 16.0)
                lane_pad_cross[l1] = max(lane_pad_cross[l1], 0.5 * extra_c + 16.0)

        user_sgaps = self._resolveFlowGaps(
            col_gap if is_horiz else row_gap,
            max(n_stages - 1, 0),
            "col_gap" if is_horiz else "row_gap",
        )
        if user_sgaps is not None:
            stage_gaps = list(user_sgaps)
        user_lgaps_override = self._resolveFlowGaps(
            row_gap if is_horiz else col_gap,
            max(n_lanes - 1, 0),
            "row_gap" if is_horiz else "col_gap",
        )

        # Measure header banner size
        hdr_tsize = round(0.95 * eff_tsize, 2)
        title_dims = [
            self._measureEdgeLabelSpan(ls.get("title", ""), hdr_tsize, "bold", latex)
            for ls in raw_lanes
        ]
        if header_size is not None:
            hdr_span = max(28.0, float(header_size))
        elif is_horiz:
            if header_rotate:
                hdr_span = max((th for _, th in title_dims), default=16.0) + 24.0
            else:
                hdr_span = max((tw for tw, _ in title_dims), default=72.0) + 30.0
        else:
            hdr_span = max((th for _, th in title_dims), default=16.0) + 24.0

        lane_band_spans: list[float] = []
        for li in range(n_lanes):
            min_for_title = (title_dims[li][0] + 24.0) if (not is_horiz or header_rotate) else (title_dims[li][1] + 24.0)
            band_sz = max(min_for_title, lane_inner_spans[li] + 2.0 * lane_pad_cross[li])
            if user_lgaps_override is not None and li < n_lanes - 1:
                band_sz = max(band_sz, lane_inner_spans[li] + float(user_lgaps_override[li]))
            lane_band_spans.append(band_sz)

        p = float(pad)
        body_pad = max(24.0, 1.9 * eff_tsize)
        stages_total = sum(stage_spans) + sum(stage_gaps) + 2.0 * body_pad
        lanes_total = sum(lane_band_spans) + lgap_px * max(n_lanes - 1, 0)

        total_w = (hdr_span + stages_total if is_horiz else lanes_total) + 2.0 * p
        total_h = (lanes_total if is_horiz else hdr_span + stages_total) + 2.0 * p

        if self._auto_width or (self.auto_bounds and total_w > float(self.width) + 0.5):
            self._base_width = round(total_w, 2)
            self.width = self._base_width
            self._auto_width = False
        if self._auto_height or (self.auto_bounds and total_h > float(self.height) + 0.5):
            self._base_height = round(total_h, 2)
            self.height = self._base_height
            self._auto_height = False

        self._used_auto_layout = True
        x0_outer = 0.5 * (float(self.width) - (total_w - 2.0 * p))
        y0_outer = 0.5 * (float(self.height) - (total_h - 2.0 * p))

        # Stage center coordinates along the flow axis
        st_lo = (x0_outer + hdr_span + body_pad) if is_horiz else (y0_outer + hdr_span + body_pad)
        st_hi = st_lo + sum(stage_spans) + sum(stage_gaps)
        stage_centers = self._distributeExtents(stage_spans, st_lo, st_hi, min_gaps=stage_gaps)

        # Lane band intervals along the cross-lane axis
        lane_intervals: list[tuple[float, float]] = []
        cur_l = y0_outer if is_horiz else x0_outer
        for li, b_sp in enumerate(lane_band_spans):
            lane_intervals.append((cur_l, cur_l + b_sp))
            cur_l += b_sp + lgap_px

        lane_ids_out: list[list[str | None]] = []
        with self.batch():
            # 1) Emit nodes inside their assigned (lane, stage, sub-track) cells
            for li, le in enumerate(lane_entries):
                l_lo, l_hi = lane_intervals[li]
                n_subs = lane_sub_counts[li]
                sub_centers = self._distributeExtents(
                    [lane_inner_spans[li] / n_subs] * n_subs,
                    l_lo + lane_pad_cross[li],
                    l_hi - lane_pad_cross[li],
                    min_gaps=[sub_gap * 0.5] * max(n_subs - 1, 0),
                )
                row_ids: list[str | None] = []
                for cell in le:
                    if cell is None:
                        row_ids.append(None)
                        continue
                    nid = str(cell["id"])
                    _, st_i, sub_i = placement[nid]
                    sc = stage_centers[st_i]
                    lc = sub_centers[min(sub_i, len(sub_centers) - 1)]
                    nx, ny = (sc, lc) if is_horiz else (lc, sc)
                    self._emitNodeFromDict(cfg_by_id[nid], nx, ny)
                    row_ids.append(nid)
                lane_ids_out.append(row_ids)

            # 2) Emit swimlane bands + header cells behind all nodes and edges
            full_stage_span = hdr_span + stages_total
            for li, l_spec in enumerate(raw_lanes):
                l_lo, l_hi = lane_intervals[li]
                l_members = [nid for nid, (pli, _, _) in placement.items() if pli == li]
                fill_c, border_c, band_c, txt_c = self._resolveGroupPalette(
                    l_spec.get("color"),
                    l_spec.get("border"),
                    l_spec.get("text_color"),
                    variant=li,
                )
                if is_horiz:
                    bx0, by0, bx1, by1 = x0_outer, l_lo, x0_outer + full_stage_span, l_hi
                    hx0, hy0, hx1, hy1 = bx0, by0, bx0 + hdr_span, by1
                else:
                    bx0, by0, bx1, by1 = l_lo, y0_outer, l_hi, y0_outer + full_stage_span
                    hx0, hy0, hx1, hy1 = bx0, by0, bx1, by0 + hdr_span

                bw, bh = bx1 - bx0, by1 - by0
                rx = (
                    max(0.0, min(float(corner_radius), 0.5 * bw, 0.5 * bh))
                    if (lgap_px > 0.5 or n_lanes == 1)
                    else 0.0
                )
                saved_len = len(self.contents)
                self.contents.append(
                    f'<rect x="{bx0:.2f}" y="{by0:.2f}" width="{bw:.2f}" height="{bh:.2f}" rx="{rx:.2f}"'
                    f' fill="{fill_c}" stroke="{border_c}" stroke-width="1.40"/>'
                )
                hw_box, hh_box = hx1 - hx0, hy1 - hy0
                self.contents.append(
                    f'<rect x="{hx0:.2f}" y="{hy0:.2f}" width="{hw_box:.2f}" height="{hh_box:.2f}" rx="{rx:.2f}"'
                    f' fill="{band_c}" stroke="{border_c}" stroke-width="1.40"/>'
                )
                title_val = l_spec.get("title", "")
                if title_val is not None and str(title_val) != "":
                    tx, ty = 0.5 * (hx0 + hx1), 0.5 * (hy0 + hy1)
                    rot_deg = -90.0 if (is_horiz and header_rotate) else 0.0
                    if latex:
                        self.addLaTeX(title_val, tx, ty, scale=hdr_tsize / 16.0, rot=rot_deg, baseline="middle", anchor="middle", color=txt_c)
                    else:
                        self.addText(title_val, tx, ty, color=txt_c, rotation=rot_deg, baseline="middle", anchor="middle", size=hdr_tsize, weight="bold")
                self._wrapFlowTooltip(saved_len, l_spec.get("tooltip"), default_header=title_val, latex_header=latex, accent_color=border_c)
                els = self.contents[saved_len:]
                del self.contents[saved_len:]
                frag = (
                    els[0]
                    if len(els) == 1 and els[0].startswith("<g")
                    else '<g class="sf-flow-swimlane">\n' + "\n".join(els) + "\n</g>"
                )
                hbar_box = (hx0, hy0, hx1, hy1)
                self._static_label_boxes.append(hbar_box)
                lane_id = str(l_spec.get("id") or f"lane_{li + 1}")
                rec = {
                    "id": lane_id,
                    "label": title_val,
                    "members": frozenset(l_members),
                    "box": (bx0, by0, bx1, by1),
                    "header_box": hbar_box,
                    "avoid_non_members": False,
                    "area": bw * bh,
                    "content_idx": 0,
                }
                self.groups[lane_id] = rec
                self._insertBackgroundGroupMarkup(frag, rec)
                self._recordStaticBounds(bx0 - 1.0, by0 - 1.0, bx1 + 1.0, by1 + 1.0)

            # 3) Emit cross-lane and intra-lane edges
            for u_id, v_id, ekw in norm_edges:
                self._emitNormalizedEdge(
                    u_id,
                    v_id,
                    ekw,
                    default_elbow=elbow,
                    default_directed=directed,
                    default_latex=latex,
                )

        return lane_ids_out
