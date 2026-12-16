# Author: Shobhit Bhatnagar
# email: shb.bhatnagar.96@gmail.com
# Optional external tools are configured through ExecutablePaths.

"""Small SVG generation library for drawings, plots, and flow diagrams."""

from __future__ import annotations

import base64
import os
import re
import tempfile
import warnings
from xml.sax.saxutils import escape as xml_escape
import numpy as np
from .external_figures import ExecutablePaths, import_svg_from_file, tex2svg, uniquify_svg_ids
from .images import image_data_uri
from .inkscape_fonts import inkscape_font_env
from .numbering import BibEntry, CaptionPosition, NumberingMode, RefBook, RefEntry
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
from typing import Any, Iterable, Literal, Mapping, Sequence, TypeAlias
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
LegendAnchor: TypeAlias = Literal["auto", "NE", "N", "NW", "W", "E", "SW", "S", "SE"]
ExportType: TypeAlias = Literal["png", "pdf"]
GradientSpread: TypeAlias = Literal["pad", "reflect", "repeat"]
ImageFit: TypeAlias = Literal["contain", "cover", "stretch"]
NodeShape: TypeAlias = tuple[Any, ...] | str
Port: TypeAlias = Literal["N", "S", "E", "W"]
ArrowStyle: TypeAlias = Literal["curved", "open", "triangle", "stealth"]
Directed: TypeAlias = bool | Literal["start", "end", "both"]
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
        """Normalize a value or line sequence and optionally wrap using font metrics."""
        if isinstance(text, (list, tuple)):
            text = '\n'.join(str(t) for t in text)
        text = str(text)
        if max_width is not None:
            return wrap_text(text, size, max_width, font, bold, italic)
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
        widths = [text_width(line, size, font_name, bold, italic) for line in lines]
        n = len(lines)

        text_options = [f'font-family="{xml_escape(spec.css_family(), {chr(34): "&quot;"})}"', f'font-size="{size}"']
        if style is not None:
            text_options.append(f'font-style="{style}"')
        if weight is not None:
            text_options.append(f'font-weight="{weight}"')
        text_options = ' '.join(text_options)

        def length_options(i: int) -> str:
            """Return SVG textLength constraints when measured-width fitting is enabled."""
            if not fit_width or "{ref:" in lines[i] or "{cite:" in lines[i]:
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

    def _emitStroke(self, shape: str, color: Color, thickness: Number, opacity: Number, dashed: bool = False, fill: Color = 'none', heads: Sequence[tuple[Number, Number, Number]] = (), arrow: tuple[str, float, float] | None = None) -> None:
        # `shape` is an unterminated SVG element, e.g. '<path d="..."'.
        """Append a styled SVG stroke and optional heads, sharing group opacity."""
        grouped = bool(heads) and opacity < 1
        op = 1 if grouped else opacity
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
            gap = 0 if latex else text_size * label_gap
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
        extra = 0 if latex else text_size * label_gap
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

    def __init__(self, height: Number, width: Number, origin: Point | Literal["auto"] | None = "auto", margins: Point | Literal["auto"] | None = "auto", x_range: Point = (0, 1), y_range: Point = (0, 1), *, style: PlotStyle | None = None, font: FontInput | None = None, extra_margins: Sequence[Number] = (0, 0, 0, 0), background: Color | None = None, tooltips: bool = True, executables: ExecutablePaths | None = None) -> None:
        """Create a plotting canvas with data-to-canvas coordinate mapping.

        ``origin`` is the canvas position of the bottom-left corner of the plot
        area and ``margins`` the ``(right, top)`` space left around it. Both
        default to ``"auto"``: they are sized from the fonts in ``style`` so
        tick labels, axis labels and the title fit. ``None`` restores the
        legacy percentage-based layout (15%/15% left/bottom, 10%/10% right/top).
        ``extra_margins`` = ``(left, bottom, right, top)``
        is added on top of the automatic margins (e.g. room for rotated tick labels).
        ``tooltips=True`` embeds hover metadata on plotted marks for HTML reports
        and presentations (ignored visually by standalone SVG and PDF/PNG exports).

        Range endpoints must be distinct. Automatic margins are estimated at
        construction time, not recomputed after every drawing call. Too-small
        automatic layouts warn and fall back to percentage margins.
        """
        resolved_style = style if style is not None else PlotStyle()
        eff_font = resolve_font(font) if font is not None else resolved_style.font
        Canvas.__init__(self, height, width, background=background, font=eff_font, executables=executables)
        self.style = resolved_style
        self.tooltips = bool(tooltips)
        (self._x, self.x_) = x_range # the values on the x axis will range between [_x, x_]
        (self._y, self.y_) = y_range # the values on the y axis will range between [_y, y_]
        self._extra_margins = tuple(extra_margins)
        self._setLayout(origin, margins)
        self.is_cross_def_included = False
        self.is_square_def_included = False
        self.legend_items = []
        # Distance from each axis line to the outer edge of its tick labels;
        # used to place axis labels automatically. None until ticks are drawn.
        self._tick_extent: dict[str, float | None] = {'x': None, 'y': None}
        self._tick_labels: dict[str, list[tuple[float, str]]] = {'x': [], 'y': []}
        self._in_easy_ticks = False
        self._color_index = 0
        self._series_seq = 0
        self._active_series_id: int | None = None
        self._line_markers = False
        self._legend_hits: list[tuple[float, float, float, float, int]] = []
        self._legend_obstacles: list[tuple[Any, ...]] = []
        self._last_legend_anchor: str | None = None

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
        panel_attr = f' data-sf-panel="0,0,{float(self.width):.2f},{float(self.height):.2f}"'
        leg_rects = [
            f'<rect class="sf-leg-hit" data-sf-leg="{sid}" x="{lx:.2f}" y="{ly:.2f}" width="{lw:.2f}" height="{lh:.2f}" rx="4" fill="#64748b" fill-opacity="0" stroke="none"/>'
            for (lx, ly, lw, lh, sid) in self._legend_hits
        ]
        has_bg = bool(self.background and self.background != "none")
        prefix = contents[:1] if has_bg else []
        body = contents[1:] if has_bg else contents
        return defs, prefix + [f'<g class="sf-plot-scope"{box_attr}{panel_attr}>', *body, *leg_rects, "</g>"], fonts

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

    def _setLayout(self, origin: Point | Literal["auto"] | None, margins: Point | Literal["auto"] | None) -> None:
        """Resolve origin/margins and warn/fall back when automatic space is insufficient."""
        width, height = self.width, self.height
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
            self._setLayout(None if origin == "auto" else origin, None if margins == "auto" else margins)

    def _autoMargins(self) -> tuple[float, float, float, float]:
        # Estimates (left, bottom, right, top) margins that fit tick labels,
        # axis labels and a title, using the sizes in self.style. Tick label
        # widths are estimated from the axis range formatted like easyTicks.
        """Estimate left/bottom/right/top margins from endpoint labels, fonts and extras."""
        s = self.style
        font = self.default_font
        tick_out = s.tick_length / 2
        def label_width(v: Number) -> float:
            """Measure a two-decimal numeric tick label using the plot default font."""
            return text_width(f'{v:.2f}', s.tick_size, font)
        ytick_w = max(label_width(self._y), label_width(self.y_))
        left = s.outer_pad + s.label_size + s.label_pad * s.label_size + ytick_w + s.tick_pad * s.tick_size + tick_out
        bottom = s.outer_pad + s.label_size + s.label_pad * s.label_size + s.tick_size + s.tick_pad * s.tick_size + tick_out
        # Directed axes (easyAxes defaults: thickness 2) run past the plot area
        # by axis_gap + head length; keep that inside the canvas too.
        overhang = self._axisOverhang(True, 2)
        right = max(s.outer_pad + max(label_width(self.x_) / 2, s.outer_pad), overhang + s.outer_pad / 2)
        top = max(s.outer_pad + s.line_height * s.title_size + s.title_pad * s.title_size, overhang + s.outer_pad / 2)
        extra_left, extra_bottom, extra_right, extra_top = getattr(self, '_extra_margins', (0, 0, 0, 0))
        return left + extra_left, bottom + extra_bottom, right + extra_right, top + extra_top

    def _blockSize(self, text: Any, size: Number) -> tuple[float, float]:
        # Measured (width, height) of an unrotated text block. A single line is
        # taken to be ~1 em tall (ascender to descender of the glyphs).
        """Estimate unrotated text width and glyph-block height for plot spacing."""
        lines = self._textLines(text, size, self.default_font, False, False, None)
        width = max((text_width(line, size, self.default_font) for line in lines), default=0.0)
        height = size * (1 + self.style.line_height * (len(lines) - 1))
        return width, height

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
        """Return the user-unit position of data point ``(x, y)``.

        Range minima map to the bottom-left plot corner and maxima to the
        top-right for increasing ranges. Values outside the ranges extrapolate
        without clipping. Equal range endpoints cause division by zero.
        """
        # this function maps where the data point (x, y) will lie on the canvas
        alpha = (x - self._x) / (self.x_ - self._x)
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
        """Format a data value along ``axis``, preferring a matching custom tick label."""
        fv = float(value)
        tol = 1e-9 * max(1.0, abs(fv))
        for tv, text in reversed(self._tick_labels[axis]):
            if abs(tv - fv) <= tol:
                return text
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
        raw_x, raw_y = x, y
        if on_canvas:
            (x, y) = self.mapToCanvas(x, y)
        if marker_type == 'circle':
            self.addCircle(x, y, 5 * size, color, 'none')
        elif marker_type == 'cross':
            if not self.is_cross_def_included:
                self.defs.append('<path id="cross" d="M-5 5 L5 -5 M5 5 L-5 -5"/>')
                self.is_cross_def_included = True
            self.contents.append(f'<use xlink:href="#cross" transform="translate({x:.2f} {y:.2f}) scale({size:.2f} {size:.2f})" stroke="{color}" stroke-width="2" fill="none"/>')
        elif marker_type == 'square':
            if not self.is_square_def_included:
                self.defs.append('<rect id="square" height="9" width="9" x="-4.5" y="-4.5"/>')
                self.is_square_def_included = True
            self.contents.append(f'<use xlink:href="#square" transform="translate({x:.2f} {y:.2f}) scale({size:.2f} {size:.2f})" stroke="none" fill="{color}"/>')
        else:
            raise ValueError(f"invalid marker type {marker_type}: supported markers are: circle, cross, square")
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

    def _axisOverhang(self, directed: bool, thickness: Number, arrow_size: Number = 1, arrow_style: ArrowStyle | None = None) -> float:
        """How far an axis runs past the plot area: ``style.axis_gap`` plus the head length."""
        gap = self.style.axis_gap
        return gap + self._arrowLength(thickness, arrow_size, arrow_style) if directed else gap

    def addAxes(self, color: Color | None = None, thickness: Number = 1, directed: bool = False, *, arrow_size: Number = 1, arrow_style: ArrowStyle | None = None) -> None:
        """Draw axes along the bottom and left plot boundaries.

        Axes do not move to data value zero when the ranges include negatives.
        ``directed=True`` adds arrowheads; no ticks or grid lines are added.
        ``color`` defaults to ``style.ink_color``.

        Each axis extends past the plot area by ``style.axis_gap`` plus the
        arrowhead length, so ticks and grid lines at the range maxima always
        end before the arrowhead starts. Both axes cross by half a tick notch
        at the origin.
        """
        color = self.style.ink_color if color is None else color
        overhang = self._axisOverhang(directed, thickness, arrow_size, arrow_style)
        tail = self.style.tick_length / 2
        x_end = self.width - self.m_x + overhang
        y_end = self.m_y - overhang
        if x_end > self.width + 0.5 or y_end < -0.5:
            warnings.warn(f"axis arrowheads extend past the canvas edge; increase the right/top margins by about {max(x_end - self.width, -y_end):.0f} or reduce style.axis_gap", stacklevel=2)
        self.addLine(x1 = self.O_x, x2 = self.O_x, y1 = self.O_y + tail, y2 = y_end, color = color, thickness = thickness, directed=directed, arrow_size=arrow_size, arrow_style=arrow_style)
        self.addLine(y1 = self.O_y, y2 = self.O_y, x1 = self.O_x - tail, x2 = x_end, color = color, thickness = thickness, directed=directed, arrow_size=arrow_size, arrow_style=arrow_style)

    def addTicksX(self, labels: Iterable[tuple[Number, Any]], color: Color | None = None, notch_thickness: Number = 2, notch_length: Number | None = None, rotation: Number = 0, text_anchor: TextAnchor | None = None, text_size: Number | None = None, grid: bool = True, *, pad: Number | None = None) -> None:
        """Add x-axis tick labels and optional vertical grid lines.

        Labels are placed ``pad`` below the outer end of the notch (default:
        ``style.tick_pad`` x font size). Rotated labels are anchored at their
        end (negative rotation) or start (positive rotation) so they hang off
        the tick without overlapping the axis. ``text_size``/``notch_length``/``color``
        default to the plot's :class:`PlotStyle`.

        ``labels`` is an iterable of ``(data_value, display_text)`` pairs.
        Explicit ``pad`` uses user units. The minimum-range tick has a label
        but no notch/grid line. Draw ticks before :meth:`addAxisLabels`.
        """
        color = self.style.ink_color if color is None else color
        size = self.style.tick_size if text_size is None else text_size
        notch_length = self.style.tick_length if notch_length is None else notch_length
        pad = self.style.tick_pad * size if pad is None else pad
        offset = notch_length / 2 + pad
        theta = np.deg2rad(rotation)
        sin_t, cos_t = np.sin(theta), abs(np.cos(theta))
        extent = offset
        for x, label in labels:
            self._recordTickLabel('x', x, label)
            (x_tick, y_tick) = self.mapToCanvas(x, self._y)
            w, h = self._blockSize(label, size)
            if abs(sin_t) < 1e-9:
                anchor, baseline, y_text = (text_anchor or "middle"), "hanging", y_tick + offset
                extent = max(extent, offset + h)
            else:
                # The label's text-centre line passes through the anchor point;
                # shift down so the corner nearest the axis sits at `offset`.
                anchor = text_anchor or ("end" if sin_t < 0 else "start")
                baseline, y_text = "middle", y_tick + offset + cos_t * h / 2
                extent = max(extent, offset + w * abs(sin_t) + h * cos_t)
            self.addText(label, x = x_tick, y = y_text, color = color, rotation = rotation, baseline = baseline, anchor = anchor, size = size)
            if abs(float(x) - float(self._x)) > 1e-9 * max(1.0, abs(float(self.x_) - float(self._x))):
                self.addLine(x1 = x_tick, x2 = x_tick, y1 = y_tick - notch_length / 2, y2 = y_tick + notch_length / 2, color = color, thickness = notch_thickness)
                if grid:
                    self.addLine(x1 = x_tick, x2 = x_tick, y1 = self.O_y, y2 = self.m_y, color = self.style.grid_color, thickness = 1, dashed = True, opacity = 0.45)
        self._recordTickExtent('x', extent)

    def addTicksY(self, labels: Iterable[tuple[Number, Any]], color: Color | None = None, notch_thickness: Number = 2, notch_length: Number | None = None, rotation: Number = 0, text_baseline: TextBaseline = "middle", text_size: Number | None = None, grid: bool = True, *, pad: Number | None = None) -> None:
        """Add y-axis tick labels and optional horizontal grid lines.

        Labels end ``pad`` to the left of the outer end of the notch (default:
        ``style.tick_pad`` x font size). Rotated labels are centred on the tick
        with their rotated bounding box kept clear of the axis. ``color``
        defaults to ``style.ink_color``.

        ``labels`` is an iterable of ``(data_value, display_text)`` pairs.
        Explicit ``pad`` uses user units. The minimum-range tick has a label
        but no notch/grid line. Draw ticks before :meth:`addAxisLabels`.
        """
        color = self.style.ink_color if color is None else color
        size = self.style.tick_size if text_size is None else text_size
        notch_length = self.style.tick_length if notch_length is None else notch_length
        pad = self.style.tick_pad * size if pad is None else pad
        offset = notch_length / 2 + pad
        theta = np.deg2rad(rotation)
        sin_t, cos_t = abs(np.sin(theta)), abs(np.cos(theta))
        extent = offset
        for y, label in labels:
            self._recordTickLabel('y', y, label)
            (x_tick, y_tick) = self.mapToCanvas(self._x, y)
            w, h = self._blockSize(label, size)
            if sin_t < 1e-9:
                self.addText(label, y = y_tick, x = x_tick - offset, color = color, rotation = rotation, baseline = text_baseline, anchor = "end", size = size)
                extent = max(extent, offset + w)
            else:
                box_w = w * cos_t + h * sin_t
                self.addText(label, y = y_tick, x = x_tick - offset - box_w / 2, color = color, rotation = rotation, baseline = "middle", anchor = "middle", size = size)
                extent = max(extent, offset + box_w)
            if abs(float(y) - float(self._y)) > 1e-9 * max(1.0, abs(float(self.y_) - float(self._y))):
                self.addLine(y1 = y_tick, y2 = y_tick, x1 = x_tick - notch_length / 2, x2 = x_tick + notch_length / 2, color = color, thickness = notch_thickness)
                if grid:
                    self.addLine(y1 = y_tick, y2 = y_tick, x1 = self.O_x, x2 = self.width - self.m_x, color = self.style.grid_color, thickness = 1, dashed = True, opacity = 0.45)
        self._recordTickExtent('y', extent)

    def addBar(self, x: Number, y: Number, bar_width: Number, _y: Number = 0, bar_color: Color = "orange", opacity: Number = 1, border: Color = "none", thickness: Number = 1, corner_radius: Number = 0, *, tooltip: bool | str | tuple[str | None, str | None] | None = None) -> None:
        """Draw a vertical bar centered at data x, between data ``_y`` and ``y``.

        ``bar_width`` and ``corner_radius`` are in canvas units, not data units;
        ``_y`` defaults to zero here. Both ``y >= _y`` and ``y < _y`` (negative
        or downward bars) are normalized automatically so the emitted SVG
        rectangle always has a non-negative height.
        """
        (x1, y1) = self.mapToCanvas(x, _y)
        (_, y2) = self.mapToCanvas(x, y)
        top = min(y1, y2)
        height = abs(y1 - y2)
        self.addRectangle(height=height, width=bar_width, x=(x1 - bar_width / 2), y=top, color=bar_color, border=border, thickness=thickness, opacity=opacity, corner_radius=corner_radius)
        self._recordObstacleRect(x1 - bar_width / 2, top, x1 + bar_width / 2, top + height)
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

    def addHorizontalBar(self, y: Number, x_end: Number, bar_height: Number, x_start: Number = 0, bar_color: Color = "orange", opacity: Number = 1, border: Color = "none", thickness: Number = 1, corner_radius: Number = 0, *, tooltip: bool | str | tuple[str | None, str | None] | None = None) -> None:
        """Draw a horizontal bar centered at data y, between data ``x_start`` and ``x_end``.

        ``bar_height`` and ``corner_radius`` are in canvas units, not data units;
        ``x_start`` defaults to zero. Both ``x_end >= x_start`` and
        ``x_end < x_start`` are normalized so the emitted SVG rectangle always
        has a non-negative width.
        """
        (x1, y1) = self.mapToCanvas(x_start, y)
        (x2, _) = self.mapToCanvas(x_end, y)
        left = min(x1, x2)
        width = abs(x2 - x1)
        self.addRectangle(height=bar_height, width=width, x=left, y=(y1 - bar_height / 2), color=bar_color, border=border, thickness=thickness, opacity=opacity, corner_radius=corner_radius)
        self._recordObstacleRect(left, y1 - bar_height / 2, left + width, y1 + bar_height / 2)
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

    def addAxisLabels(self, xlabel: str | None = None, ylabel: str | None = None, xsize: Number | None = None, ysize: Number | None = None, color: Color | None = None, xpad: Number | None = None, ypad: Number | None = None, xrot: Number = 0, yrot: Number = 0, xlatex: bool = False, ylatex: bool = False) -> None:
        """Add optional x- and y-axis labels.

        By default labels are placed just outside the tick labels already
        drawn on that axis (plus ``style.label_pad`` x font size), so call this
        after ``addTicksX``/``addTicksY``/``easyTicks``. ``xpad`` overrides the
        distance from the x axis to the top of the x label; ``ypad`` overrides
        the distance from the y axis to the centre line of the y label.
        ``color`` defaults to ``style.ink_color``.
        """
        color = self.style.ink_color if color is None else color
        xsize = self.style.label_size if xsize is None else xsize
        ysize = self.style.label_size if ysize is None else ysize

        if xlabel is not None:
            if xpad is None:
                xpad = self.tickExtent('x') + self.style.label_pad * xsize
            x_mid, y_axis = self.mapToCanvas((self._x + self.x_)/2, self._y)
            y = y_axis + xpad
            if not xlatex and y + self._blockSize(xlabel, xsize)[1] > self.height + 0.5:
                warnings.warn(f"x axis label {xlabel!r} extends below the canvas; increase the bottom margin (e.g. extra_margins=(0, 30, 0, 0) with auto margins, or an explicit origin) or reduce font sizes", stacklevel=2)
            if xlatex:
                self.addLaTeX(xlabel, x_mid, y, baseline="hanging", anchor="middle", scale=(xsize/16), rot=xrot, color=color)
            else:
                self.addText(xlabel, x_mid, y, color=color, rotation=xrot, baseline="hanging", anchor="middle", size=xsize)

        if ylabel is not None:
            x_axis, y_mid = self.mapToCanvas(self._x, (self._y + self.y_)/2)
            edge = self.tickExtent('y') + self.style.label_pad * ysize  # axis -> near edge of the label
            if ylatex:
                if ypad is None:
                    # "text-top" pins the bottom of the rendered box (which faces the axis after the -90 deg rotation).
                    self.addLaTeX(ylabel, x_axis - edge, y_mid, baseline="text-top", anchor="middle", scale=(ysize/16), rot=(yrot-90), color=color)
                else:
                    self.addLaTeX(ylabel, x_axis - ypad, y_mid, baseline="middle", anchor="middle", scale=(ysize/16), rot=(yrot-90), color=color)
            else:
                if ypad is None:
                    _, h = self._blockSize(ylabel, ysize)
                    ypad = edge + h / 2
                    if x_axis - ypad - h / 2 < -0.5:
                        warnings.warn(f"y axis label {ylabel!r} extends past the left edge of the canvas; increase the left margin (e.g. extra_margins=(30, 0, 0, 0) with auto margins, or an explicit origin) or reduce font sizes", stacklevel=2)
                self.addText(ylabel, x_axis - ypad, y_mid, color=color, rotation=(yrot-90), baseline="middle", anchor="middle", size=ysize)

    def addTitle(self, title: str, size: Number | None = None, color: Color | None = None, pad: Number | None = None, latex: bool = False) -> None:
        """Add a title ``pad`` above the plot area (default: ``style.title_pad`` x size)."""
        color = self.style.ink_color if color is None else color
        size = self.style.title_size if size is None else size
        pad = self.style.title_pad * size if pad is None else pad
        x_mid, y_top = self.mapToCanvas((self._x + self.x_)/2, self.y_)
        y = y_top - pad
        if latex:
            self.addLaTeX(title, x_mid, y, scale=size/16, baseline="text-top", color=color)
        else:
            self.addText(title, x_mid, y, color=color, size=size, baseline="auto", anchor="middle")

    def addPlot(self, x: Iterable[Number], y: Iterable[Number], color: Color | None = None, thickness: Number = 1, interp: bool = False, opacity: Number = 1, dashed: bool = False, label: str | None = None, *, step: Literal["post", "pre", "mid"] | None = None, tooltip: TooltipSpec = None) -> None:
        """Draw paired data with straight segments, steps or an interpolating spline.

        ``interp=True`` fits a cubic spline and may overshoot. ``step`` may be
        ``"post"`` (hold y then step at next x), ``"pre"`` (step immediately at
        each x) or ``"mid"`` (step halfway between adjacent x values), and
        cannot be combined with ``interp=True``. At least two pairs are
        required. Iterables are consumed with ``zip``: extra values in a longer
        input are ignored. Data is neither clipped nor autoscaled. A non-None
        ``label`` registers an entry for :meth:`addLegend`.

        ``tooltip`` controls interactive HTML hover labels per data vertex:
        ``None``/``True`` shows automatic ``(x, y)`` values, ``False`` disables
        them, a format string (e.g. ``"{y:.2f} at {x}"``) formats each point,
        a sequence supplies one string per point, or ``callable(x, y) -> str``.
        """
        if step is not None and interp:
            raise ValueError("step cannot be combined with interp=True")
        if step not in (None, "post", "pre", "mid"):
            raise ValueError(f"invalid step mode {step!r}: supported modes are 'post', 'pre', 'mid'")
        tip_spec = self._materializeTooltipSeq(tooltip)
        color = self.nextColor() if color is None else color
        orig_pairs = list(zip(x, y))
        raw_pairs = [(float(a), float(b)) for (a, b) in orig_pairs]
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

        if tip_spec is not False and (tip_spec is not None or self.tooltips):
            hit_r = max(4.5, min(7.0, float(thickness) * 1.2 + 2.5))
            hit_fill = self.style.ink_color if color == "none" else color
            for i, ((ox, oy), (xi, yi)) in enumerate(zip(orig_pairs, raw_pairs)):
                hdr, body = self._resolvePointTooltip(tip_spec, i, ox, oy, label=label)
                if body:
                    (cx, cy) = self.mapToCanvas(xi, yi)
                    attrs = _tooltip_attrs(body, header=hdr, color=color, cls="sf-hit", series_id=sid, xy=(float(cx), float(cy)))
                    self.contents.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{hit_r:.2f}" fill="{hit_fill}" fill-opacity="0" stroke="none"{attrs}/>')

        if label is not None:
            self.legend_items.append((label, {'type': 'plot', 'color': color, 'thickness': thickness, 'opacity': opacity, 'dashed': dashed, 'sid': sid}))
    
    def addScatterPlot(self, x: Iterable[Number], y: Iterable[Number], color: Color | None = None, marker_type: MarkerType = "circle", marker_scale: Number = 1, label: str | None = None, *, tooltip: TooltipSpec = None) -> None:
        """Draw circle/cross/square markers at paired data coordinates.

        ``marker_scale`` multiplies user-unit marker size (see :meth:`putMarker`)
        independently of data ranges. Inputs are consumed with ``zip``;
        unmatched trailing values are ignored. A non-None ``label`` registers
        a legend entry. ``tooltip`` customizes or disables per-point hover text
        (same forms as :meth:`addPlot`).
        """
        tip_spec = self._materializeTooltipSeq(tooltip)
        color = self.nextColor() if color is None else color
        prev_sid = self._active_series_id
        sid = prev_sid if prev_sid is not None else self._nextSeriesId()
        self._active_series_id = sid
        try:
            for i, (a, b) in enumerate(zip(x, y)):
                hdr, body = self._resolvePointTooltip(tip_spec, i, a, b, label=label)
                before_m = len(self.contents)
                self.putMarker(float(a), float(b), marker_type, marker_scale, color, tooltip=(hdr, body) if body else False)
                if not body:
                    self._tagAttrLast(f' data-sf-s="{sid}"', count=len(self.contents) - before_m)
        finally:
            self._active_series_id = prev_sid
        
        if label is not None:
            self.legend_items.append((label, {'type': 'scatter', 'color': color, 'marker_type': marker_type, 'marker_scale': marker_scale, 'sid': sid}))
    
    def addBarPlot(self, x: Iterable[Number], y: Iterable[Number], _y: Iterable[Number] | Number | None = None, color: Color | None = None, bar_width: Number = 20, label: str | None = None, *, opacity: Number = 1, border: Color = "none", thickness: Number = 1, corner_radius: Number = 0, tooltip: TooltipSpec = None) -> None:
        """Draw data-space bars with a fixed canvas-unit ``bar_width``.

        ``_y`` supplies either a scalar baseline (e.g. ``_y=0`` for diverging
        positive/negative bars) or one baseline per bar; when omitted the
        baseline is the lower y-range endpoint ``self._y``. Both ``y >= _y``
        and ``y < _y`` are normalized automatically. Inputs are zipped,
        truncating to the shortest. A non-None ``label`` registers a legend
        entry. ``tooltip`` customizes or disables per-bar hover text. See :meth:`addBar`.
        """
        tip_spec = self._materializeTooltipSeq(tooltip)
        color = self.nextColor() if color is None else color
        sid = self._nextSeriesId()
        if _y is None:
            triples = [(a, b, self._y) for (a, b) in zip(x, y)]
        elif isinstance(_y, (int, float, np.number)):
            triples = [(a, b, _y) for (a, b) in zip(x, y)]
        else:
            triples = list(zip(x, y, _y))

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
            self.addBar(fa, fb, bar_width, bar_color=color, _y=base, opacity=opacity, border=border, thickness=thickness, corner_radius=corner_radius, tooltip=(hdr, body) if body else False)
            self._tagAttrLast(f' data-sf-s="{sid}"', count=len(self.contents) - before_b)

        if label is not None:
            self.legend_items.append((label, {'type': 'bar', 'marker_type': 'square', 'marker_scale': 1, 'color': color, 'sid': sid}))

    def addFillBetween(self, x: Iterable[Number], y1: Iterable[Number], y2: Iterable[Number] | Number = 0, color: Color | None = None, opacity: Number = 0.2, border: Color = "none", thickness: Number = 1, label: str | None = None, *, tooltip: bool | str | None = None) -> None:
        """Shade the data-space region between ``(x, y1)`` and ``(x, y2)``.

        ``y2`` may be an iterable of values paired with ``x`` or a scalar
        baseline (default ``0``). When ``color`` is omitted, the next palette
        color is used. A non-None ``label`` registers a square swatch in
        :meth:`addLegend`.
        """
        xs = [float(v) for v in x]
        y1s = [float(v) for v in y1]
        if isinstance(y2, (int, float, np.number)):
            n = min(len(xs), len(y1s))
            y2s = [float(y2)] * n
        else:
            y2s = [float(v) for v in y2]
            n = min(len(xs), len(y1s), len(y2s))
        if n < 2:
            raise ValueError("addFillBetween requires at least 2 points")
        color = self.nextColor() if color is None else color
        sid = self._nextSeriesId()
        upper = [self.mapToCanvas(xs[i], y1s[i]) for i in range(n)]
        lower_fwd = [self.mapToCanvas(xs[i], y2s[i]) for i in range(n)]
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

    def addHLine(self, y: Number, x_min: Number | None = None, x_max: Number | None = None, color: Color | None = None, thickness: Number = 1.5, dashed: bool = True, opacity: Number = 1, label: str | None = None, *, tooltip: bool | str | None = None) -> None:
        """Draw a horizontal data-space reference line at ``y``.

        ``x_min`` and ``x_max`` default to the plot's full x-range endpoints;
        ``color`` defaults to ``style.ink_color``.
        A non-None ``label`` registers a line entry in :meth:`addLegend`.
        """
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

    def addVLine(self, x: Number, y_min: Number | None = None, y_max: Number | None = None, color: Color | None = None, thickness: Number = 1.5, dashed: bool = True, opacity: Number = 1, label: str | None = None, *, tooltip: bool | str | None = None) -> None:
        """Draw a vertical data-space reference line at ``x``.

        ``y_min`` and ``y_max`` default to the plot's full y-range endpoints;
        ``color`` defaults to ``style.ink_color``.
        A non-None ``label`` registers a line entry in :meth:`addLegend`.
        """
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
        """Draw vertical and/or horizontal error bars at paired data points ``(x, y)``.

        ``yerr`` and ``xerr`` each accept a scalar symmetric error, a 1D
        sequence of symmetric errors, or a 2-sequence ``(low_errors, high_errors)``
        of asymmetric magnitudes. ``cap_size`` sets the total cap length in
        canvas units (``0`` omits caps). ``color`` defaults to ``style.ink_color``.
        """
        tip_spec = self._materializeTooltipSeq(tooltip)
        color = self.style.ink_color if color is None else color
        orig_pts = list(zip(x, y))
        pts = [(float(a), float(b)) for (a, b) in orig_pts]
        n = len(pts)
        y_bounds = self._normalizeErrors(yerr, n)
        x_bounds = self._normalizeErrors(xerr, n)
        half_cap = cap_size / 2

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
                before = len(self.contents)
                (cx, cy_lo) = self.mapToCanvas(xi, yi - dlo)
                (_, cy_hi) = self.mapToCanvas(xi, yi + dhi)
                self.addLine(cx, cy_lo, cx, cy_hi, color=color, thickness=thickness, opacity=opacity)
                self._recordObstacleSeg(cx, cy_lo, cx, cy_hi, float(thickness) / 2.0)
                if cap_size > 0:
                    self.addLine(cx - half_cap, cy_lo, cx + half_cap, cy_lo, color=color, thickness=thickness, opacity=opacity)
                    self.addLine(cx - half_cap, cy_hi, cx + half_cap, cy_hi, color=color, thickness=thickness, opacity=opacity)
                hdr, body = resolved_tips[i]
                self._tagLast(body, header=hdr, color=color, count=len(self.contents) - before)

        if x_bounds is not None:
            x_lo, x_hi = x_bounds
            for i, ((xi, yi), dlo, dhi) in enumerate(zip(pts, x_lo, x_hi)):
                before = len(self.contents)
                (cx_lo, cy) = self.mapToCanvas(xi - dlo, yi)
                (cx_hi, _) = self.mapToCanvas(xi + dhi, yi)
                self.addLine(cx_lo, cy, cx_hi, cy, color=color, thickness=thickness, opacity=opacity)
                self._recordObstacleSeg(cx_lo, cy, cx_hi, cy, float(thickness) / 2.0)
                if cap_size > 0:
                    self.addLine(cx_lo, cy - half_cap, cx_lo, cy + half_cap, color=color, thickness=thickness, opacity=opacity)
                    self.addLine(cx_hi, cy - half_cap, cx_hi, cy + half_cap, color=color, thickness=thickness, opacity=opacity)
                hdr, body = resolved_tips[i]
                self._tagLast(body, header=hdr, color=color, count=len(self.contents) - before)

    def addBoxPlot(self, data: Sequence[Sequence[Number] | dict[str, Any]], positions: Sequence[Number] | None = None, *, box_width: Number = 28, color: Color | Sequence[Color] | None = None, border: Color = "#1e293b", thickness: Number = 1.5, opacity: Number = 0.78, median_color: Color | None = None, whisker_scale: Number = 1.5, cap_width: Number | None = None, show_outliers: bool = True, show_means: bool = False, labels: Sequence[str] | None = None, grid: bool = False, label: str | None = None, tooltip: TooltipSpec = None) -> None:
        """Draw box-and-whisker distributions at ``positions`` along the x axis.

        Each entry in ``data`` is either a 1D sample sequence (from which the
        quartiles ``q1``, ``median``, ``q3``, Tukey whiskers within
        ``whisker_scale * IQR``, mean, and outliers are computed automatically)
        or a precomputed dictionary with keys ``'q1'``, ``'median'``, ``'q3'``,
        ``'whislo'`` (or ``'whisker_low'``), ``'whishi'`` (or ``'whisker_high'``),
        and optional ``'fliers'``/``'outliers'`` and ``'mean'``.

        ``color`` may be ``None`` (takes one color from the plot palette),
        ``"cycle"`` (advances the palette per box), a single color string, or a
        sequence of colors per box. Passing ``labels`` also draws categorical
        x-axis ticks at ``positions``. ``tooltip`` customizes or disables hover
        summaries (format string using ``label``, ``median``, ``q1``, ``q3``,
        ``iqr``, ``whislo``, ``whishi``, ``mean``; sequence; or ``callable(stats_dict)``).
        """
        n = len(data)
        if n == 0:
            return
        tip_spec = self._materializeTooltipSeq(tooltip)
        if positions is None:
            if self._x <= 0 and abs(self.x_ - n) < 1e-9:
                pos_list = [i + 0.5 for i in range(n)]
            elif self._x > 0:
                pos_list = [float(i + 1) for i in range(n)]
            else:
                pos_list = [float(i) for i in range(n)]
        else:
            pos_list = [float(p) for p in positions]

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

        cap_w = box_width * 0.5 if cap_width is None else cap_width
        med_col = border if median_color is None else median_color
        tips_active = tip_spec is not False and (tip_spec is not None or self.tooltips)
        sid = self._nextSeriesId()
        before_all_boxes = len(self.contents)

        for i, (item, x_pos) in enumerate(zip(data, pos_list)):
            b_color = box_colors[i]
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

            has_lbl = labels is not None and i < len(labels)
            box_name = str(labels[i]) if has_lbl else self._formatAxisValue("x", x_pos)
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
            # Whiskers and caps
            self.addLine(cx, y_q1, cx, y_wlo, color=border, thickness=thickness)
            self.addLine(cx, y_q3, cx, y_whi, color=border, thickness=thickness)
            if cap_w > 0:
                self.addLine(cx - cap_w / 2, y_wlo, cx + cap_w / 2, y_wlo, color=border, thickness=thickness)
                self.addLine(cx - cap_w / 2, y_whi, cx + cap_w / 2, y_whi, color=border, thickness=thickness)

            # Interquartile box and median line
            top = min(y_q1, y_q3)
            box_h = max(abs(y_q1 - y_q3), 1.0)
            self.addRectangle(height=box_h, width=box_width, x=cx - box_width / 2, y=top, color=b_color, border=border, thickness=thickness, opacity=opacity, corner_radius=2)
            self._recordObstacleRect(cx - box_width / 2, top, cx + box_width / 2, top + box_h)
            self._recordObstacleSeg(cx, y_wlo, cx, y_whi, float(thickness) / 2.0)
            self.addLine(cx - box_width / 2, y_med, cx + box_width / 2, y_med, color=med_col, thickness=round(thickness * 1.4, 2))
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

        if labels is not None:
            self.addTicksX(list(zip(pos_list, labels)), grid=grid)

        if label is not None:
            self.legend_items.append((label, {'type': 'bar', 'marker_type': 'square', 'marker_scale': 1, 'color': box_colors[0], 'sid': sid}))

    def addGantt(self, tasks: Iterable[tuple[Any, ...] | dict[str, Any]], *, bar_height: Number = 22, color: Color | Sequence[Color] | None = None, opacity: Number = 0.9, border: Color = "none", thickness: Number = 1, corner_radius: Number = 4, show_labels: bool = True, text_color: Color | None = None, text_size: Number | None = None, grid: bool = True, show_durations: bool = False, label: str | None = None, tooltip: TooltipSpec = None) -> None:
        """Draw a horizontal Gantt chart from task intervals.

        Each item in ``tasks`` can be:

        * a tuple ``(name, start, end[, color[, progress]])``, or
        * a dictionary with keys ``'task'`` (or ``'name'``/``'label'``),
          ``'start'``, and ``'end'`` (or ``'duration'``), plus optional
          ``'color'``, ``'progress'`` (in ``[0, 1]``), ``'row'`` (explicit y
          coordinate), and ``'text'`` (inline bar annotation).

        Unique task names are ordered top-to-bottom automatically so the first
        task appears on the top row. When ``start == end``, a diamond milestone
        marker is drawn instead of a bar. When ``show_labels=True``, task names
        are added as y-axis ticks via :meth:`addTicksY`. ``tooltip`` customizes
        or disables hover cards (format string using ``name``/``task``, ``start``,
        ``end``, ``duration``, ``progress``, ``text``; sequence; or ``callable(task_dict)``).
        """
        tip_spec = self._materializeTooltipSeq(tooltip)
        parsed: list[dict[str, Any]] = []
        unique_names: list[str] = []
        for item in tasks:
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
        # Map unique task names top-to-bottom within the plot's y_range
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
                # Milestone diamond
                (cx, cy) = self.mapToCanvas(start, y_val)
                r = bar_height * 0.45
                pts = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
                self.addPolygon(pts, color=t_color, border=border if border != "none" else "white", thickness=max(1.0, thickness), opacity=opacity)
                self._recordObstacleCircle(cx, cy, r)
                self._tagLast(t_body, header=t_hdr, color=t_color)
            elif prog is not None:
                prog_clamped = max(0.0, min(1.0, prog))
                self.addHorizontalBar(y_val, end, bar_height, x_start=start, bar_color=t_color, opacity=round(opacity * 0.35, 3), border=border, thickness=thickness, corner_radius=corner_radius, tooltip=bar_tip)
                if prog_clamped > 0:
                    p_end = start + prog_clamped * (end - start)
                    self.addHorizontalBar(y_val, p_end, bar_height, x_start=start, bar_color=t_color, opacity=opacity, border="none", corner_radius=corner_radius, tooltip=bar_tip)
            else:
                self.addHorizontalBar(y_val, end, bar_height, x_start=start, bar_color=t_color, opacity=opacity, border=border, thickness=thickness, corner_radius=corner_radius, tooltip=bar_tip)

            note = entry['text']
            if note is None and show_durations and abs(dur) >= 1e-9:
                abs_dur = abs(dur)
                note = f"{int(round(abs_dur))}" if abs(abs_dur - round(abs_dur)) < 1e-9 else f"{abs_dur:g}"
            if note is not None:
                (x1, cy) = self.mapToCanvas(start, y_val)
                (x2, _) = self.mapToCanvas(end, y_val)
                bar_w = abs(x2 - x1)
                if bar_w >= text_width(str(note), annot_size, self.default_font) + 10:
                    self.addText(str(note), 0.5 * (x1 + x2), cy, color="white", size=annot_size, baseline="middle", anchor="middle", style="bold")
                else:
                    self.addText(str(note), max(x1, x2) + 6, cy, color=text_color, size=annot_size, baseline="middle", anchor="start")
                self._tagLast(t_body, header=t_hdr, color=t_color)

        self._tagAttrLast(f' data-sf-s="{sid}"', count=len(self.contents) - before_gantt_bars)

        if label is not None and first_color is not None:
            self.legend_items.append((label, {'type': 'bar', 'marker_type': 'square', 'marker_scale': 1, 'color': first_color, 'sid': sid}))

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
        lbl_extra = (s.label_size * (1.0 + s.label_pad)) if label else 0.0
        needed_right = bpad + bw + 5.0 + s.tick_pad * s.tick_size + max_lbl_w + lbl_extra + s.outer_pad
        if reserve_margin and needed_right > self.m_x and self.O_x + 40.0 < self.width - needed_right:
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
        for tval, tlbl in ticks:
            frac = 0.5 if abs(span) < 1e-12 else (tval - vmin) / span
            if frac < -1e-6 or frac > 1.0 + 1e-6:
                continue
            ty = y_bot - max(0.0, min(1.0, frac)) * bh
            self.addLine(tick_x0, ty, tick_x1, ty, color=s.ink_color, thickness=1.2)
            self.addText(tlbl, txt_x, ty, color=s.ink_color, size=s.tick_size, anchor="start", baseline="middle")

        if label:
            lx = txt_x + max_lbl_w + s.label_pad * s.label_size + 0.5 * s.label_size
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

    def addHeatmap(
        self,
        data: Any,
        *,
        x_labels: Sequence[Any] | None = None,
        y_labels: Sequence[Any] | None = None,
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
        if x_labels is not None and len(x_labels) != ncols:
            raise ValueError(f"x_labels length ({len(x_labels)}) must match column count ({ncols})")
        if y_labels is not None and len(y_labels) != nrows:
            raise ValueError(f"y_labels length ({len(y_labels)}) must match row count ({nrows})")

        xe = np.linspace(float(self._x), float(self.x_), ncols + 1) if x_edges is None else np.asarray(x_edges, dtype=float)
        ye = np.linspace(float(self._y), float(self.y_), nrows + 1) if y_edges is None else np.asarray(y_edges, dtype=float)
        if len(xe) != ncols + 1 or len(ye) != nrows + 1:
            raise ValueError("x_edges must have ncols + 1 entries and y_edges must have nrows + 1 entries")

        stops = _resolve_colormap(cmap)
        finite = arr[np.isfinite(arr)]
        lo = float(np.min(finite)) if (vmin is None and finite.size) else float(0.0 if vmin is None else vmin)
        hi = float(np.max(finite)) if (vmax is None and finite.size) else float(1.0 if vmax is None else vmax)
        span = hi - lo

        was_empty = len(self.contents) == 0
        if colorbar:
            # Reserve right margin before mapping cells/ticks so everything aligns cleanly.
            s = self.style
            probe_ticks = self._niceTicks(lo, hi, 5) or [(lo, _format_tooltip_number(lo)), (hi, _format_tooltip_number(hi))]
            max_lbl_w = max((text_width(lbl, s.tick_size, self.default_font) for _, lbl in probe_ticks), default=0.0)
            lbl_extra = (s.label_size * (1.0 + s.label_pad)) if colorbar_label else 0.0
            needed_right = float(colorbar_pad) + float(colorbar_width) + 5.0 + s.tick_pad * s.tick_size + max_lbl_w + lbl_extra + s.outer_pad
            if was_empty and needed_right > self.m_x and self.O_x + 40.0 < self.width - needed_right:
                self.m_x = needed_right

        if x_labels is not None:
            x_centers = [(0.5 * (xe[j] + xe[j + 1]), str(x_labels[j])) for j in range(ncols)]
            self.addTicksX(x_centers, grid=False)
        if y_labels is not None:
            y_centers = []
            for i in range(nrows):
                band_idx = (nrows - 1 - i) if origin == "upper" else i
                y_centers.append((0.5 * (ye[band_idx] + ye[band_idx + 1]), str(y_labels[i])))
            self.addTicksY(y_centers, grid=False)

        tip_spec = tooltip
        flat_tips: list[Any] | None = None
        if tip_spec is not None and not isinstance(tip_spec, (bool, str, bytes)) and not callable(tip_spec):
            seq = list(tip_spec)
            if seq and isinstance(seq[0], Sequence) and not isinstance(seq[0], (str, bytes)):
                flat_tips = [item for sub in seq for item in sub]
            else:
                flat_tips = seq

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
            row_name = str(y_labels[i]) if y_labels is not None else self._formatAxisValue("y", y_mid)
            for j in range(ncols):
                val = float(arr[i, j])
                xd0, xd1 = float(xe[j]), float(xe[j + 1])
                x_mid = 0.5 * (xd0 + xd1)
                col_name = str(x_labels[j]) if x_labels is not None else self._formatAxisValue("x", x_mid)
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
                def_hdr = f"{row_name} \u00b7 {col_name}" if (x_labels is not None or y_labels is not None) else None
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

        tip_spec = self._materializeTooltipSeq(tooltip)
        stops: list[tuple[int, int, int]] | None = None
        c_lo, c_hi = 0.0, 1.0
        c_nums: list[float] | None = None
        pt_colors: list[Color] = []

        if color is None:
            base_col = self.nextColor()
            pt_colors = [base_col] * n
        elif isinstance(color, str):
            base_col = color
            pt_colors = [color] * n
        else:
            c_seq = list(color)
            if len(c_seq) < n:
                raise ValueError(f"color sequence length ({len(c_seq)}) is shorter than point count ({n})")
            c_seq = c_seq[:n]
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

        if colorbar and stops is not None and len(self.contents) == 0:
            s_st = self.style
            probe_ticks = self._niceTicks(c_lo, c_hi, 5) or [(c_lo, _format_tooltip_number(c_lo)), (c_hi, _format_tooltip_number(c_hi))]
            max_lbl_w = max((text_width(lbl, s_st.tick_size, self.default_font) for _, lbl in probe_ticks), default=0.0)
            lbl_extra = (s_st.label_size * (1.0 + s_st.label_pad)) if colorbar_label else 0.0
            needed_right = 14.0 + 14.0 + 5.0 + s_st.tick_pad * s_st.tick_size + max_lbl_w + lbl_extra + s_st.outer_pad
            if needed_right > self.m_x and self.O_x + 40.0 < self.width - needed_right:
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
        if anchor == 'NE':
            ax = self._x + (self.x_ - self._x) * 0.95
            ay = self._y + (self.y_ - self._y) * 0.95
            (ax, ay) = self.mapToCanvas(ax, ay)
            ax -= legend_width
        elif anchor == 'N':
            ax = self._x + (self.x_ - self._x) * 0.5
            ay = self._y + (self.y_ - self._y) * 0.95
            (ax, ay) = self.mapToCanvas(ax, ay)
            ax -= legend_width / 2
        elif anchor == 'NW':
            ax = self._x + (self.x_ - self._x) * 0.05
            ay = self._y + (self.y_ - self._y) * 0.95
            (ax, ay) = self.mapToCanvas(ax, ay)
        elif anchor == 'W':
            ax = self._x + (self.x_ - self._x) * 0.05
            ay = self._y + (self.y_ - self._y) * 0.5
            (ax, ay) = self.mapToCanvas(ax, ay)
            ay -= legend_height / 2
        elif anchor == 'SW':
            ax = self._x + (self.x_ - self._x) * 0.05
            ay = self._y + (self.y_ - self._y) * 0.05
            (ax, ay) = self.mapToCanvas(ax, ay)
            ay -= legend_height
        elif anchor == 'S':
            ax = self._x + (self.x_ - self._x) * 0.5
            ay = self._y + (self.y_ - self._y) * 0.05
            (ax, ay) = self.mapToCanvas(ax, ay)
            ax -= legend_width / 2
            ay -= legend_height
        elif anchor == 'SE':
            ax = self._x + (self.x_ - self._x) * 0.95
            ay = self._y + (self.y_ - self._y) * 0.05
            (ax, ay) = self.mapToCanvas(ax, ay)
            ax -= legend_width
            ay -= legend_height
        elif anchor == 'E':
            ax = self._x + (self.x_ - self._x) * 0.95
            ay = self._y + (self.y_ - self._y) * 0.5
            (ax, ay) = self.mapToCanvas(ax, ay)
            ax -= legend_width
            ay -= legend_height / 2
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
        x_shift = 5.0 * float(marker_scale)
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

    def addLegend(self, anchor: LegendAnchor | None = 'auto', text_size: Number | None = None, text_color: Color | None = None, marker_scale: Number = 1, box_color: Color | None = None, box_border_color: Color | None = None, box_opacity: Number = 0.92, position: Point | None = None) -> None:
        """Draw a legend from previously labeled line, scatter and bar series.

        At least one labeled series is required. Entries are sorted by type
        (bar, plot, scatter), preserving order within each type. ``anchor``
        defaults to ``"auto"``, which evaluates the eight compass candidates
        (``"NE"``, ``"NW"``, ``"SE"``, ``"SW"``, ``"N"``, ``"S"``, ``"E"``,
        ``"W"``) against plotted lines, markers, bars, bands, bubbles, boxes
        and heatmap cells, picking an unobstructed location (preferring
        ``"NE"`` when clear) or minimizing overlap when every corner is busy.
        Pass any explicit compass string to pin the location, or
        ``position=(x, y)`` to override ``anchor`` with a canvas-space reference
        near the box's top-left (the box begins ``5*marker_scale`` units left of
        ``x``; supply ``position`` if ``anchor=None``). ``text_color``,
        ``box_color`` and ``box_border_color`` default to ``style.ink_color``,
        ``style.legend_bg`` and ``style.legend_border``. Draw last so all series
        are registered and the legend sits above the data.
        """
        text_size = self.style.tick_size if text_size is None else text_size
        text_color = self.style.ink_color if text_color is None else text_color
        box_color = self.style.legend_bg if box_color is None else box_color
        box_border_color = self.style.legend_border if box_border_color is None else box_border_color
        self.legend_items.sort(key=lambda x: x[1]['type'])
        lines = [x[0] for x in self.legend_items]

        line_widths = [text_width(line, text_size, self.default_font) for line in lines]
        legend_width = max(line_widths) + 0.56 * text_size + 20 * marker_scale
        legend_height = len(lines) * 1.2 * text_size
        
        if (anchor == None) or (position is not None):
            (x, y) = position
            self._last_legend_anchor = None
        else:
            x, y = self._computeLegendPosition(legend_width, legend_height, anchor, marker_scale=marker_scale)
        x_text = x + 15 * marker_scale
        y_text = y + 0.6 * text_size
        self.addRectangle(legend_height, legend_width, x - 5 * marker_scale, y, color=box_color, border=box_border_color, thickness=2, opacity=box_opacity, corner_radius=10)
        
        # valign="top" keeps the first line centred on y_text and grows downward,
        # matching the per-item marker positions computed below.
        self.addText(
            lines,
            x_text,
            y_text,
            text_color,
            size=text_size,
            anchor="start",
            fit_width=True,
            valign="top",
        )
        text_idx = len(self.contents) - 1
        text_elem = self.contents[text_idx]
        if len(self.legend_items) == 1:
            sid0 = self.legend_items[0][1].get('sid')
            if sid0 is not None:
                close = text_elem.find(">")
                if close > 0:
                    self.contents[text_idx] = text_elem[:close] + f' data-sf-leg-txt="{sid0}"' + text_elem[close:]
        else:
            parts = text_elem.split("<tspan ")
            if len(parts) == len(self.legend_items) + 1:
                rebuilt = [parts[0]]
                for i, (_, pinfo) in enumerate(self.legend_items):
                    lsid = pinfo.get('sid')
                    attr = f'data-sf-leg-txt="{lsid}" ' if lsid is not None else ''
                    rebuilt.append(f"<tspan {attr}" + parts[i + 1])
                self.contents[text_idx] = "".join(rebuilt)

        row_h = 1.2 * float(text_size)
        box_x = float(x - 5 * marker_scale)
        for i, (_, plot_info) in enumerate(self.legend_items):
            y_item = y_text + i * 1.2 * text_size
            lsid = plot_info.get('sid')
            before_sw = len(self.contents)
            if plot_info['type'] == 'plot':
                x1 = x + 10 * marker_scale
                self.addLine(x, y_item, x1, y_item, color=plot_info['color'], thickness=plot_info['thickness'], dashed=plot_info['dashed'], opacity=plot_info['opacity'])
            elif (plot_info['type'] == 'scatter') or (plot_info['type']=='bar'):
                x1 = x + 5 * marker_scale
                self.putMarker(x1, y_item, marker_type=plot_info['marker_type'], size=marker_scale, color=plot_info['color'], on_canvas=False)
            if lsid is not None:
                self._tagAttrLast(f' data-sf-leg-sw="{lsid}"', count=len(self.contents) - before_sw)
                self._legend_hits.append((box_x, float(y) + i * row_h, float(legend_width), row_h, int(lsid)))
    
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

    def easyTicks(self, color: Color | None = None, ticks_per_unit: Number = 0.01, notch_thickness: Number = 2, notch_length: Number | None = None, rot_x: Number = 0, rot_y: Number = 0, text_size: Number | None = None, grid: bool = False, *, nice: bool = True) -> None:
        """Draw automatically spaced ticks along both axes.

        ``ticks_per_unit`` is ticks per CANVAS unit, clamped to ``[0.005, 0.05]``.
        When ``nice=True`` (default), tick intervals are rounded to convenient
        ``1``, ``2``, ``2.5`` or ``5 x 10^k`` steps with compact labels (no
        trailing ``.00`` clutter). Pass ``nice=False`` for legacy ``linspace``
        ticks formatted to two decimal places. For categories or custom
        formatting use :meth:`addTicksX` and :meth:`addTicksY`.
        """
        (x1, y1) = self.mapToCanvas(self._x, self._y)
        (x2, y2) = self.mapToCanvas(self.x_, self.y_)
        X = x2 - x1
        Y = y1 - y2
        ticks_per_unit = max(min(ticks_per_unit, 0.05), 0.005)
        num_x_ticks = int(round(X * ticks_per_unit))
        num_y_ticks = int(round(Y * ticks_per_unit))
        
        self._in_easy_ticks = True
        try:
            if num_x_ticks > 0:
                if nice:
                    x_labels = self._niceTicks(self._x, self.x_, num_x_ticks)
                else:
                    x_ticks = np.linspace(self._x, self.x_, num=num_x_ticks)
                    x_labels = [(x, f'{x:.2f}') for x in x_ticks]
                self.addTicksX(x_labels, color, notch_thickness, notch_length, rot_x, None, text_size, grid)
            if num_y_ticks > 0:
                if nice:
                    y_labels = self._niceTicks(self._y, self.y_, num_y_ticks)
                else:
                    y_ticks = np.linspace(self._y, self.y_, num=num_y_ticks)
                    y_labels = [(y, f'{y:.2f}') for y in y_ticks]
                self.addTicksY(y_labels, color, notch_thickness, notch_length, rot_y, "middle", text_size, grid)
        finally:
            self._in_easy_ticks = False
    
    def easyAxes(self, color: Color | None = None, thickness: Number = 2, directed: bool = True, ticks_per_unit: Number = 0.01, notch_length: Number | None = None, rot_x: Number = 0, rot_y: Number = 0, text_size: Number | None = None, grid: bool = False, *, nice: bool = True, arrow_size: Number = 1, arrow_style: ArrowStyle | None = None) -> None:
        """Draw axes and automatically chosen ticks."""
        self.addAxes(color, thickness, directed, arrow_size=arrow_size, arrow_style=arrow_style)
        self.easyTicks(color, ticks_per_unit, thickness, notch_length, rot_x, rot_y, text_size, grid, nice=nice)

class _SubplotSlot:
    # Placeholder stored in Figure.contents marking where (in z-order) a
    # child canvas (Plot, Flow, Canvas, ...) is rendered.
    """Retain a live child canvas and its transform within figure drawing order."""
    __slots__ = ("plot", "x", "y", "index", "scale")

    def __init__(self, plot: Canvas, x: float, y: float, index: int, scale: float = 1.0) -> None:
        """Store a child canvas, figure-space offset, creation index and scale factor."""
        self.plot, self.x, self.y, self.index, self.scale = plot, x, y, index, scale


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

    def __init__(self, height: Number, width: Number, rows: int = 1, cols: int = 1, *, title: str | None = None, title_size: Number | None = None, style: PlotStyle | None = None, font: FontInput | None = None, wspace: Number = 10, hspace: Number = 10, padding: Number = 10, width_ratios: Sequence[Number] | None = None, height_ratios: Sequence[Number] | None = None, background: Color | None = None, tooltips: bool = True, numbering: NumberingMode = False, executables: ExecutablePaths | None = None) -> None:
        """Create a grid with user-unit padding, inter-cell gaps and a title band.

        ``rows``/``cols`` must be positive. ``width_ratios`` and ``height_ratios``
        need one positive entry per column/row and divide space after gaps and
        padding. Invalid ratios or insufficient grid space raise ``ValueError``.
        Create panels separately with :meth:`subplot`, :meth:`subplots`,
        :meth:`subflow`, :meth:`subcanvas` or :meth:`placeCanvas`; ``style``
        supplies subplot defaults. Pass ``numbering="flat"`` to auto-number
        captioned or labeled panels (``Figure 1: ...``).
        """
        resolved_style = style if style is not None else PlotStyle()
        eff_font = resolve_font(font) if font is not None else resolved_style.font
        Canvas.__init__(self, height, width, background=background, font=eff_font, executables=executables)
        self.style = resolved_style
        self.tooltips = bool(tooltips)
        self._refs = RefBook(numbering)
        self._validateGridArgs(rows, cols, width_ratios, height_ratios)

        top = padding
        if title is not None:
            size = round(1.25 * self.style.title_size, 2) if title_size is None else title_size
            _, h = self.addText(title, width / 2, top, size=size, baseline="hanging", valign="top")
            top += h + self.style.title_pad * size
        self._initGrid(top, rows, cols, wspace, hspace, padding, width_ratios, height_ratios)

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

    def _attachPanel(self, panel: Canvas, x: float, y: float, cells: Sequence[tuple[int, int]], scale: float = 1.0) -> None:
        """Register ``panel`` in a new slot occupying ``cells`` and append it to ``contents``."""
        slot = _SubplotSlot(panel, x, y, len(self._slots), scale)
        for cell in cells:
            self._occupied[cell] = slot.index
        self._slots.append(slot)
        self.contents.append(slot)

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
        """Claim grid cell(s), reserve and draw a bottom caption when requested, and return inner box."""
        x, y, w, h, cells = self._claimCells(row, col, rowspan, colspan)
        prefix, body = self._allocateItemCaption(kind, caption, label, numbered)
        if not prefix and not body:
            return x, y, w, h, cells
        csize, ccol = self._captionStyle()
        font = self.default_font or DEFAULT_FONT
        self.used_fonts.add(font)
        full = f"{prefix} {body}".strip() if (prefix and body) else (prefix or body or "")
        lines = _wrap_cell(full, max(w, 30.0), csize, font, False)
        gap = 0.45 * csize
        cap_h = len(lines) * 1.25 * csize + gap
        box_h = max(h - cap_h, 20.0)
        self.contents.extend(_svg_caption_lines(lines, prefix, body, x + w / 2.0, y + box_h + gap, csize, ccol, font))
        return x, y, w, box_h, cells

    def ref(self, label: str) -> str:
        """Return resolved reference text (e.g. ``'Figure 1'``) or a forward ``'{ref:label}'`` token."""
        return self._refBook().ref_token_or_text(label)

    def subplot(self, row: int = 0, col: int = 0, rowspan: int = 1, colspan: int = 1, *, x_range: Point = (0, 1), y_range: Point = (0, 1), origin: Point | Literal["auto"] | None = "auto", margins: Point | Literal["auto"] | None = "auto", style: PlotStyle | None = None, font: FontInput | None = None, extra_margins: Sequence[Number] = (0, 0, 0, 0), tooltips: bool | None = None, caption: str | None = None, label: str | None = None, numbered: bool | None = None) -> Plot:
        """Create a :class:`Plot` occupying the given grid cell(s) and return it.

        ``row``/``col`` are zero-based. ``origin``/``margins`` are in the
        subplot's local coordinates (see :class:`Plot`). ``caption`` draws a
        centered caption strip beneath the plot; ``label`` registers it for
        ``{ref:label}`` cross-references; ``numbered`` controls automatic
        ``Figure N:`` numbering.

        Spans must remain inside the grid (``IndexError`` otherwise).
        Nonpositive spans or occupied cells raise ``ValueError``. Font,
        arrow-style and executable defaults are inherited at creation. Later
        drawing on the returned Plot is reflected in subsequent figure saves.
        """
        x, y, w, h, cells = self._claimCellsWithCaption(row, col, rowspan, colspan, caption, label, numbered, "figure")
        use_tips = getattr(self, "tooltips", True) if tooltips is None else tooltips
        sub_style = style if style is not None else self.style
        sub_font = resolve_font(font) if font is not None else (sub_style.font if sub_style.font is not None else self.default_font)
        plot = Plot(h, w, None, None, x_range, y_range, style=sub_style, font=sub_font, extra_margins=extra_margins, tooltips=use_tips, executables=self.executables)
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
        self._attachPanel(canvas, ox, oy, cells, scale=scale)
        return canvas

    def subplots(self, *, x_range: Point = (0, 1), y_range: Point = (0, 1), style: PlotStyle | None = None) -> list[list[Plot]]:
        """Fill an empty grid and return a nested list ``axes[row][col]``.

        All plots receive the same ranges and style. Use :meth:`subplot` for
        mixed ranges or spans. An occupied grid can raise ``ValueError`` after
        plots have been created in earlier unoccupied cells.
        """
        return [[self.subplot(r, c, x_range=x_range, y_range=y_range, style=style) for c in range(self.cols)] for r in range(self.rows)]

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
        slot = self._slotOf(plot)
        if data and isinstance(plot, Plot):
            (x, y) = plot.mapToCanvas(x, y)
        return (slot.x + x * slot.scale, slot.y + y * slot.scale)

    def _renderParts(self) -> tuple[list[str], list[str], set[str]]:
        """Collect definitions, drawing markup and used fonts for final serialization."""
        bg = [f'<rect width="{self.width}" height="{self.height}" fill="{self.background}" stroke="none"/>'] if self.background and self.background != "none" else []
        defs, contents, fonts = list(self.defs), bg, set(self.used_fonts)
        separator = '\n<!--svgflow:defs-end-->\n'
        for item in self.contents:
            if not isinstance(item, _SubplotSlot):
                contents.append(item)
                continue
            sub_defs, sub_contents, sub_fonts = item.plot._renderParts()
            block = '\n'.join(sub_defs) + separator + '\n'.join(sub_contents)
            block = uniquify_svg_ids(block, f'sp{item.index}')
            sub_defs_txt, sub_contents_txt = block.split(separator)
            if sub_defs_txt:
                defs.append(sub_defs_txt)
            transform = (
                f'translate({item.x:.2f} {item.y:.2f})'
                if abs(item.scale - 1.0) < 1e-9
                else f'translate({item.x:.2f} {item.y:.2f}) scale({item.scale:.4f})'
            )
            contents.append(f'<g transform="{transform}">\n{sub_contents_txt}\n</g>')
            fonts |= sub_fonts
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

        def cite_tspan_fmt(entries: list[BibEntry]) -> str:
            """Format ``[1, 2]`` inside SVG ``<text>`` with optional slide jump and hover tooltip."""
            parts: list[str] = []
            for e in entries:
                num_txt = xml_escape(str(e.number))
                can_jump = e.slide_index is not None and e.slide_index != slide_idx
                goto_attr = f' data-sf-goto="{e.slide_index}"' if can_jump else ""
                cls = "sf-ref sf-cite" if can_jump else "sf-cite"
                if tips_on:
                    t_attrs = _tooltip_attrs(e.tooltip_text, header=f"Reference [{e.number}]", cls=cls)
                    parts.append(f"<tspan{goto_attr}{t_attrs}>{num_txt}</tspan>")
                elif can_jump:
                    parts.append(f'<tspan class="{cls}"{goto_attr}>{num_txt}</tspan>')
                else:
                    parts.append(num_txt)
            return "[" + ", ".join(parts) + "]"

        def sub_chunk(match: re.Match[str]) -> str:
            """Replace ``{ref:...}`` or ``{cite:...}`` inside an XML tag or in text content."""
            tag = match.group(1)
            if tag is not None:
                out_tag = book.resolve_string(tag, strict=True, formatter=attr_fmt) if "{ref:" in tag else tag
                if "{cite:" in out_tag:
                    out_tag = book.resolve_citations(out_tag, strict=cite_strict, formatter=cite_attr_fmt)
                return out_tag
            ref_key = match.group(2)
            if ref_key is not None:
                entry = book.labels.get(ref_key)
                if entry is None:
                    raise KeyError(f"unknown reference label {ref_key!r}")
                disp = xml_escape(entry.display)
                if entry.slide_index is not None and entry.slide_index != slide_idx:
                    return f'<tspan class="sf-ref" data-sf-goto="{entry.slide_index}">{disp}</tspan>'
                return disp
            return book.resolve_citations(match.group(0), strict=cite_strict, formatter=cite_tspan_fmt)

        out: list[str] = []
        for frag in contents:
            has_tok = ("{ref:" in frag) or ("{cite:" in frag)
            out.append(tag_or_ref.sub(sub_chunk, frag) if has_tok else frag)
        return out

class FlowStyle:
    """Default appearance of nodes and edges in a :class:`Flow`.

    Every ``Flow`` drawing method falls back to these values for arguments
    left as ``None``, so a whole diagram can be restyled in one place::

        flow = Flow(400, 600, style=FlowStyle(node_color="aliceblue", edge_color="gray", arrow_style="stealth"))

    * ``node_shape``/``node_color``/``node_border``/``node_thickness``: node defaults.
    * ``text_size``/``text_color``/``text_style``: node label text.
    * ``edge_color``/``edge_thickness``: edge strokes.
    * ``edge_text_size``/``edge_text_color``: edge labels (``None`` = same as node text).
    * ``label_gap``: gap between an edge and its label, in units of the label font size.
    * ``arrow_style``/``arrow_size``: arrowheads (``None`` style = the canvas' :attr:`arrow_style`).
    * ``stub``/``corner_radius``: elbow-edge routing defaults.
    * ``self_loop_size``: default size of self-loops.
    """

    def __init__(self, *, node_shape: NodeShape = ('circle', 20), node_color: Color = 'none', node_border: Color = 'black', node_thickness: Number = 2, text_size: Number = 16, text_color: Color = 'black', text_style: str | None = None, edge_color: Color = 'black', edge_thickness: Number = 2, edge_text_size: Number | None = None, edge_text_color: Color | None = None, label_gap: Number = 0.4, arrow_style: ArrowStyle | None = None, arrow_size: Number = 1, stub: Number = 20, corner_radius: Number = 6, self_loop_size: Number = 100, font: FontInput | None = None) -> None:
        """Store defaults for future node/edge calls; existing SVG is unchanged.

        Dimensions and stroke/font sizes use canvas units, ``label_gap`` uses
        label-font multiples and ``arrow_size`` is a scale factor. See the
        class docstring for field groups. Omitted edge label size/color follow
        node text size/color. Individual drawing calls can override defaults.
        """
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
    """A Canvas with manually positioned named nodes and routed edges.

    All coordinates use canvas units and node positions denote centers.
    Nodes must exist before edges refer to them. Layout and obstacle
    avoidance are the caller's responsibility; calls append SVG immediately.
    """

    def __init__(self, height: Number, width: Number, *, style: FlowStyle | None = None, font: FontInput | None = None, background: Color | None = None, executables: ExecutablePaths | None = None) -> None:
        """Create an empty flow-diagram canvas whose defaults come from ``style``."""
        resolved_style = style if style is not None else FlowStyle()
        eff_font = resolve_font(font) if font is not None else resolved_style.font
        Canvas.__init__(self, height, width, background=background, font=eff_font, executables=executables)
        self.style = resolved_style
        self.nodes = dict()

    def _edgeDefaults(self, color: Color | None, thickness: Number | None, text_color: Color | None, text_size: Number | None, arrow_size: Number | None, arrow_style: ArrowStyle | None) -> tuple[Color, Number, Color, Number, Number, ArrowStyle | None]:
        # Resolves edge arguments left as None against self.style.
        """Resolve omitted edge stroke, label and arrow values from FlowStyle."""
        s = self.style
        return (s.edge_color if color is None else color,
                s.edge_thickness if thickness is None else thickness,
                (s.edge_text_color or s.text_color) if text_color is None else text_color,
                (s.edge_text_size or s.text_size) if text_size is None else text_size,
                s.arrow_size if arrow_size is None else arrow_size,
                s.arrow_style if arrow_style is None else arrow_style)

    def _requireNode(self, *ids: str) -> None:
        """Raise KeyError if any supplied node ID has not been registered."""
        for node_id in ids:
            if node_id not in self.nodes:
                raise KeyError(f'node {node_id} does not exist')

    @staticmethod
    def _isAutoDim(val: Any) -> bool:
        """Return True when a node dimension should be sized automatically from text metrics."""
        return val is None or (isinstance(val, str) and val.strip().lower() == 'auto')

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
            line_widths = [text_width(line, size, font, bold, italic) for line in lines]
            text_w = max(line_widths, default=0.0)
            text_h = len(lines) * 1.2 * size
        pad_x = 0.6 * size
        pad_y = 0.4 * size
        return text_h + 2 * pad_y, text_w + 2 * pad_x, text_h, text_w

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

        Pass ``'auto'`` for any dimension (e.g. ``('rectangle', 'auto', 'auto')``,
        ``('rectangle', 'auto', 'auto', 10)``, ``('circle', 'auto')``,
        ``('stadium', 'auto', 'auto')``, ``('diamond', 'auto', 'auto')``,
        ``('ellipse', 'auto', 'auto')``) or omit dimensions (e.g. ``('rectangle',)``)
        to size the node automatically from ``label``'s measured font metrics
        with a font-relative buffer on top, bottom, left and right.

        Arguments left as ``None`` use :class:`FlowStyle`. Labels accept
        newlines/lists. ``latex=True`` renders math through external tools.
        ``tooltip`` is off (``None``) by default; pass a string (or
        ``(header, body)`` tuple) to display extra details on hover in HTML
        reports and presentations.
        """
        s = self.style
        shape = s.node_shape if shape is None else shape
        color = s.node_color if color is None else color
        border = s.node_border if border is None else border
        thickness = s.node_thickness if thickness is None else thickness
        text_color = s.text_color if text_color is None else text_color
        text_size = s.text_size if text_size is None else text_size
        text_style = s.text_style if text_style is None else text_style
        if isinstance(shape, str):
            if shape.strip().lower() == 'auto':
                base = s.node_shape
                base_type = base if isinstance(base, str) else base[0]
                if base_type == 'rectangle' and not isinstance(base, str) and len(base) >= 4:
                    shape = ('rectangle', 'auto', 'auto', base[3])
                else:
                    shape = (base_type, 'auto')
            else:
                shape = (shape,)
        node_type = shape[0]
        if id not in self.nodes.keys():
            start_idx = len(self.contents)
            if node_type == 'circle':
                raw_r = shape[1] if len(shape) >= 2 else 'auto'
                if self._isAutoDim(raw_r):
                    box_h, box_w, _, _ = self._nodeTextBox(label, text_size, text_style, latex)
                    r = float(np.hypot(box_w, box_h) / 2)
                else:
                    r = raw_r
                self.nodes[id] = {'x' : x, 'y' : y, 'r' : r, 'label' : label, 'type': 'circle'}
                self.addCircle(x, y, r, color, border, thickness, opacity)
            elif node_type == 'rectangle':
                if len(shape) == 1 or (len(shape) == 2 and self._isAutoDim(shape[1])):
                    raw_h, raw_w, corner = 'auto', 'auto', 0
                else:
                    raw_h, raw_w = shape[1], shape[2]
                    corner = shape[3] if len(shape) >= 4 else 0
                if self._isAutoDim(raw_h) or self._isAutoDim(raw_w):
                    box_h, box_w, _, _ = self._nodeTextBox(label, text_size, text_style, latex)
                    h = box_h if self._isAutoDim(raw_h) else raw_h
                    w = box_w if self._isAutoDim(raw_w) else raw_w
                else:
                    h, w = raw_h, raw_w
                self.nodes[id] = {'x': x, 'y': y, 'h': h, 'w': w, 'rx': corner, 'label': label, 'type': 'rectangle'}
                self.addRectangle(h, w, x-w/2, y-h/2, color=color, border=border, thickness=thickness, opacity=opacity, corner_radius=corner)
            elif node_type == 'stadium':
                if len(shape) == 1 or (len(shape) == 2 and self._isAutoDim(shape[1])):
                    raw_h, raw_w = 'auto', 'auto'
                else:
                    raw_h, raw_w = shape[1], shape[2]
                if self._isAutoDim(raw_h) or self._isAutoDim(raw_w):
                    box_h, box_w, text_h, _ = self._nodeTextBox(label, text_size, text_style, latex)
                    h = box_h if self._isAutoDim(raw_h) else raw_h
                    r_cap = float(h) / 2
                    cap_inset = 2 * (r_cap - float(np.sqrt(max(r_cap**2 - (text_h / 2)**2, 0.0))))
                    w = max(box_w + cap_inset, float(h)) if self._isAutoDim(raw_w) else raw_w
                else:
                    h, w = raw_h, raw_w
                corner = min(h, w) / 2
                self.nodes[id] = {'x': x, 'y': y, 'h': h, 'w': w, 'rx': corner, 'label': label, 'type': 'stadium'}
                self.addRectangle(h, w, x-w/2, y-h/2, color=color, border=border, thickness=thickness, opacity=opacity, corner_radius=corner)
            elif node_type == 'diamond':
                if len(shape) == 1 or (len(shape) == 2 and self._isAutoDim(shape[1])):
                    raw_h, raw_w = 'auto', 'auto'
                else:
                    raw_h, raw_w = shape[1], shape[2]
                if self._isAutoDim(raw_h) or self._isAutoDim(raw_w):
                    box_h, box_w, _, _ = self._nodeTextBox(label, text_size, text_style, latex)
                    h = 2.0 * box_h if self._isAutoDim(raw_h) else raw_h
                    w = 2.0 * box_w if self._isAutoDim(raw_w) else raw_w
                else:
                    h, w = raw_h, raw_w
                points = [(x, y - h / 2), (x + w / 2, y), (x, y + h / 2), (x - w / 2, y)]
                self.nodes[id] = {'points': points, 'x': x, 'y': y, 'h': h, 'w': w, 'label': label, 'type': 'diamond'}
                self.addPolygon(points, color=color, border=border, thickness=thickness, opacity=opacity)
            elif node_type == 'ellipse':
                if len(shape) == 1 or (len(shape) == 2 and self._isAutoDim(shape[1])):
                    raw_a, raw_b = 'auto', 'auto'
                else:
                    raw_a, raw_b = shape[1], shape[2]
                if self._isAutoDim(raw_a) or self._isAutoDim(raw_b):
                    box_h, box_w, _, _ = self._nodeTextBox(label, text_size, text_style, latex)
                    a = float(box_w / np.sqrt(2)) if self._isAutoDim(raw_a) else raw_a
                    b = float(box_h / np.sqrt(2)) if self._isAutoDim(raw_b) else raw_b
                else:
                    a, b = raw_a, raw_b
                self.nodes[id] = {'x': x, 'y': y, 'a': a, 'b': b, 'label': label, 'type': 'ellipse'}
                self.addEllipse(x, y, a, b, color=color, border=border, thickness=thickness, opacity=opacity)
            elif node_type in ('parallelogram', 'paralellogram'):  # old spelling kept for compatibility
                if len(shape) == 1 or (len(shape) == 2 and self._isAutoDim(shape[1])):
                    raw_d1, raw_d2, angle = 'auto', 'auto', 60
                else:
                    raw_d1, raw_d2 = shape[1], shape[2]
                    angle = shape[3] if len(shape) >= 4 else 60
                angle *= np.pi/180
                if self._isAutoDim(raw_d1) or self._isAutoDim(raw_d2):
                    box_h, box_w, _, _ = self._nodeTextBox(label, text_size, text_style, latex)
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
                else:
                    d1, d2 = raw_d1, raw_d2
                a = np.sqrt((d1/2)**2 + (d2/2)**2 - d1 * d2 * np.cos(angle)/2)
                b = np.sqrt((d1/2)**2 + (d2/2)**2 + d1 * d2 * np.cos(angle)/2)
                w = np.abs(d1**2 - d2**2)/(4*b)
                h = np.sqrt(a**2 + w**2)
                u = np.sqrt(d1**2 - h**2)/2
                v = np.sqrt(d2**2 - h**2)/2
                p1 = (x + u, y - h/2)
                p2 = (x + v, y + h/2)
                p3 = (x - u, y + h/2)
                p4 = (x - v, y - h/2)
                self.nodes[id] = {'points': [p1, p2, p3, p4], 'x': x, 'y': y, 'h': h, 'w': u + v, 'label': label, 'type': 'parallelogram'}
                self.addPolygon(self.nodes[id]['points'], color=color, border=border, thickness=thickness, opacity=opacity)
            else:
                raise ValueError(f"invalid node shape {node_type}: supported node shapes are: circle, rectangle, stadium, diamond, ellipse, parallelogram")
            
            if label is not None:
                if latex:
                    self.addLaTeX(label, x, y, scale=(text_size)/16, color=text_color)
                else:
                    self.addText(label, x, y, color=text_color, size=text_size, style=text_style)
            accent = border if (border and border != 'none') else color
            self._wrapFlowTooltip(start_idx, tooltip, default_header=label, latex_header=latex, accent_color=accent)
        else:
            raise KeyError(f'another node with id: {id} already exists')
    
    def _getIntersectionWithContainer(self, node_id: str, theta: Number) -> Point:
        # Point where the ray from the node centre at angle `theta` (degrees,
        # clockwise from +x) leaves the node's outline.
        """Intersect a center ray with a node outline, including rounded corners."""
        theta = (theta+90) % (360) - 90
        if node_id not in self.nodes.keys():
            raise KeyError(f"node {node_id} does not exist")
        node = self.nodes[node_id]
        x, y = node['x'], node['y']
        ux, uy = np.cos(theta * np.pi / 180), np.sin(theta * np.pi / 180)

        if node['type'] == 'circle':
            r = node['r']
            x1, y1 = x + r * ux, y + r * uy
        elif node['type'] in ('rectangle', 'stadium'):
            h, w = node['h'], node['w']
            # Distance along the ray to the first vertical / horizontal side.
            tx = (w / 2) / abs(ux) if abs(ux) > 1e-12 else np.inf
            ty = (h / 2) / abs(uy) if abs(uy) > 1e-12 else np.inf
            t = min(tx, ty)
            x1, y1 = x + t * ux, y + t * uy
            # Rounded corners: if the hit lies in a corner zone, intersect the corner arc instead.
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
            # Polar radius of the ellipse in direction theta (not the parametric angle).
            a, b = node['a'], node['b']
            r = a * b / np.hypot(b * ux, a * uy)
            x1, y1 = x + r * ux, y + r * uy
        elif node['type'] == 'parallelogram':
            points = node['points']
            (x1, y1) = self._computeInteresctionWithConvexPolygon(x, y, theta, points)
        else:
            raise ValueError(f"invalid node shape {node['type']}: supported node shapes are: circle, rectangle, stadium, diamond, ellipse, parallelogram")
        return (x1, y1)
    
    def addEdge(self, node1: str, node2: str, label: Any | None = None, curvature: Number = 0, color: Color | None = None, thickness: Number | None = None, dashed: bool = False, directed: Directed = False, opacity: Number = 1, text_color: Color | None = None, text_size: Number | None = None, text_style: str | None = None, latex: bool = False, *, arrow_size: Number | None = None, arrow_style: ArrowStyle | None = None, tooltip: str | tuple[str | None, str] | None = None) -> None:
        """Connect distinct nodes with a straight or quadratic curved edge.

        ``curvature`` offsets the control point from the center-to-center
        chord midpoint. Endpoints lie on the node outlines in the directions
        of that control point, then a new curve is drawn between them (not an
        exact trim of the original center-to-center curve). Rounded rectangle
        corners are honored. Positive curvature bends horizontal connections
        upward and vertical connections right. Zero draws a straight edge.

        ``directed`` defaults to False; arrow options match :meth:`Canvas.addLine`.
        Missing or equal IDs raise ``KeyError``; use :meth:`addSelfEdge` for
        loops. Labels sit outside the curve apex. Unspecified style arguments
        come from :class:`FlowStyle`. Optional ``tooltip`` (off by default)
        attaches hover details for HTML reports and presentations.
        """
        self._requireNode(node1, node2)
        if node1 == node2:
            raise KeyError('can not add self edge using addEdge - use addSelfEdge instead')
        color, thickness, text_color, text_size, arrow_size, arrow_style = self._edgeDefaults(color, thickness, text_color, text_size, arrow_size, arrow_style)
        gap = self.style.label_gap
        start_idx = len(self.contents)
        hit_w = max(12.0, float(thickness) + 8.0)

        (x1, y1) = (self.nodes[node1]['x'], self.nodes[node1]['y'])
        (x2, y2) = (self.nodes[node2]['x'], self.nodes[node2]['y'])
        if curvature == 0:
            theta = self._getRot(x1, y1, x2, y2)
            (a1, b1) = self._getIntersectionWithContainer(node1, theta)
            (a2, b2) = self._getIntersectionWithContainer(node2, 180 + theta)
            self.addLine(a1, b1, a2, b2, color, thickness, dashed, directed, opacity, label, text_color, text_size, text_style, arrow_size, latex, arrow_style=arrow_style, label_gap=gap)
            hit_el = f'<line x1="{a1:.2f}" y1="{b1:.2f}" x2="{a2:.2f}" y2="{b2:.2f}" stroke="#000000" stroke-opacity="0" stroke-width="{hit_w:.1f}" fill="none"/>'
        else:
            # The curve leaves each centre heading straight for the control point,
            # so clip along those directions; this works for any orientation.
            (cx, cy) = self._getControlPoint(x1, y1, x2, y2, curvature)
            (a1, b1) = self._getIntersectionWithContainer(node1, self._getRot(x1, y1, cx, cy))
            (a2, b2) = self._getIntersectionWithContainer(node2, self._getRot(x2, y2, cx, cy))
            self._strokeSegments([[(a1, b1), (cx, cy), (a2, b2)]], color, thickness, False, 'none', opacity, directed, dashed, arrow_size, arrow_style)
            if label is not None:
                # Signed offset of the control point from the clipped chord, in
                # the same convention addCurvedLine uses.
                nx, ny = self._perpUnit(a1, b1, a2, b2)
                offset = (cx - (a1 + a2) / 2) * nx + (cy - (b1 + b2) / 2) * ny
                self._curvedLabel(a1, b1, a2, b2, offset, label, text_color, text_size, text_style, latex, gap)
            hit_el = f'<path d="M{a1:.2f} {b1:.2f} Q{cx:.2f} {cy:.2f} {a2:.2f} {b2:.2f}" stroke="#000000" stroke-opacity="0" stroke-width="{hit_w:.1f}" fill="none"/>'
        self._wrapFlowTooltip(start_idx, tooltip, default_header=label, latex_header=latex, accent_color=color, hit_element=hit_el)

    def addSelfEdge(self, node: str, theta1: Number = 60, theta2: Number = 120, curvature: Number | None = None, label: Any | None = None, color: Color | None = None, thickness: Number | None = None, dashed: bool = False, directed: Directed = False, opacity: Number = 1, text_color: Color | None = None, text_size: Number | None = None, text_style: str | None = None, arrow_size: Number | None = None, latex: bool = False, *, arrow_style: ArrowStyle | None = None, tooltip: str | tuple[str | None, str] | None = None) -> None:
        """Add a self-loop leaving ``node`` at angle ``theta1`` and returning at ``theta2``.

        Angles are in degrees, clockwise from +x (so 90 is straight down). The
        loop always bulges *outward*, leaving and re-entering perpendicular-ish
        to the outline; ``curvature`` sets its size (the apex lies about
        ``curvature / 2`` beyond the attachment points; the sign is ignored).
        The label is placed just outside the loop's apex.

        ``curvature=None`` uses ``style.self_loop_size``. ``directed``
        defaults to False; pass True for a return arrow. A missing node raises
        ``KeyError``. Unspecified appearance comes from :class:`FlowStyle`.
        Optional ``tooltip`` (off by default) attaches hover details.
        """
        self._requireNode(node)
        color, thickness, text_color, text_size, arrow_size, arrow_style = self._edgeDefaults(color, thickness, text_color, text_size, arrow_size, arrow_style)
        size = abs(self.style.self_loop_size if curvature is None else curvature)
        start_idx = len(self.contents)

        p1 = np.array(self._getIntersectionWithContainer(node, theta1), dtype=float)
        p2 = np.array(self._getIntersectionWithContainer(node, theta2), dtype=float)
        u1 = np.array([np.cos(np.deg2rad(theta1)), np.sin(np.deg2rad(theta1))])
        u2 = np.array([np.cos(np.deg2rad(theta2)), np.sin(np.deg2rad(theta2))])
        bisector = u1 + u2
        spread = float(np.hypot(*bisector))
        if spread < 1e-6:  # attachment points on opposite sides
            mid = np.deg2rad((theta1 + theta2) / 2)
            out = np.array([np.cos(mid), np.sin(mid)])
        else:
            out = bisector / spread
        # Cubic loop with handles along the outward rays; its apex lies
        # 0.75 * L * spread / 2 beyond the chord midpoint.
        L = size / (0.75 * max(spread, 0.5))
        c1, c2 = p1 + L * u1, p2 + L * u2
        self._strokeSegments([[tuple(p1), tuple(c1), tuple(c2), tuple(p2)]], color, thickness, False, 'none', opacity, directed, dashed, arrow_size, arrow_style)

        if label is not None:
            apex = 0.125 * p1 + 0.375 * c1 + 0.375 * c2 + 0.125 * p2
            lx, ly = apex + out * (text_size * self.style.label_gap + thickness / 2)
            if abs(out[1]) >= abs(out[0]):
                anchor = 'middle'
                baseline, latex_baseline = ('auto', 'text-top') if out[1] < 0 else ('hanging', 'hanging')
            else:
                anchor = 'start' if out[0] > 0 else 'end'
                baseline = latex_baseline = 'middle'
            if latex:
                self.addLaTeX(label, lx, ly, scale=text_size / 16, baseline=latex_baseline, anchor=anchor, color=text_color)
            else:
                self.addText(label, lx, ly, text_color, baseline=baseline, anchor=anchor, size=text_size, style=text_style)
        hit_w = max(12.0, float(thickness) + 8.0)
        hit_el = f'<path d="M{p1[0]:.2f} {p1[1]:.2f} C{c1[0]:.2f} {c1[1]:.2f} {c2[0]:.2f} {c2[1]:.2f} {p2[0]:.2f} {p2[1]:.2f}" stroke="#000000" stroke-opacity="0" stroke-width="{hit_w:.1f}" fill="none"/>'
        self._wrapFlowTooltip(start_idx, tooltip, default_header=label, latex_header=latex, accent_color=color, hit_element=hit_el)

    # ------------------------------------------------------------------ #
    # Elbow (orthogonal) edges
    # ------------------------------------------------------------------ #

    # Outward unit direction of each port in SVG coordinates (y grows downward).
    _PORT_DIRS = {'E': (1, 0), 'S': (0, 1), 'W': (-1, 0), 'N': (0, -1)}
    _PORT_ANGLES = {'E': 0, 'S': 90, 'W': 180, 'N': 270}

    def getPort(self, node: str, port: Port) -> Point:
        """Return a canvas-space boundary point on port N/S/E/W.

        Port names are case-insensitive; these are ray intersections from the
        center, not necessarily edge midpoints for skew shapes. Missing nodes
        raise ``KeyError``; invalid ports raise ``ValueError``.
        """
        if node not in self.nodes:
            raise KeyError(f'node {node} does not exist')
        port = port.upper()
        if port not in self._PORT_ANGLES:
            raise ValueError(f"invalid port {port!r}: supported ports are N, S, E, W")
        (px, py) = self._getIntersectionWithContainer(node, self._PORT_ANGLES[port])
        return (float(px), float(py))

    def _autoPorts(self, node1: str, node2: str) -> tuple[str, str]:
        # Face the two nodes towards each other along the dominant axis.
        """Choose facing cardinal ports along the dominant center displacement."""
        dx = self.nodes[node2]['x'] - self.nodes[node1]['x']
        dy = self.nodes[node2]['y'] - self.nodes[node1]['y']
        if abs(dx) >= abs(dy):
            return ('E', 'W') if dx >= 0 else ('W', 'E')
        return ('S', 'N') if dy >= 0 else ('N', 'S')

    @staticmethod
    def _portFacing(px: Number, py: Number, qx: Number, qy: Number) -> str:
        # The port on a node at p that best faces point q.
        """Return the cardinal side at p that most directly faces q."""
        dx, dy = qx - px, qy - py
        if abs(dx) >= abs(dy):
            return 'E' if dx >= 0 else 'W'
        return 'S' if dy >= 0 else 'N'

    @staticmethod
    def _routeOrthogonal(p1: Point, d1: tuple[int, int], p2: Point, d2: tuple[int, int], stub: Number) -> list[Point]:
        """Orthogonal route from port ``p1`` (facing ``d1``) to port ``p2`` (facing ``d2``).

        The route always leaves ``p1`` along ``d1`` and enters ``p2`` against ``d2``.
        """
        # Work in a frame where the first port is horizontal; transpose back at the end.
        transposed = d1[0] == 0
        if transposed:
            p1, p2 = (p1[1], p1[0]), (p2[1], p2[0])
            d1, d2 = (d1[1], d1[0]), (d2[1], d2[0])
        (x1, y1), (x2, y2) = p1, p2
        s1 = (x1 + stub * d1[0], y1)
        s2 = (x2 + stub * d2[0], y2 + stub * d2[1])

        if d2[1] == 0:  # both ports horizontal
            if d1[0] == -d2[0]:  # facing opposite ways, e.g. E -> W
                if (x2 - x1) * d1[0] >= 2 * stub:
                    # Target is ahead: Z-shape through the middle.
                    mx = (x1 + x2) / 2
                    pts = [p1, (mx, y1), (mx, y2), p2]
                else:
                    # Target is behind: step out, cross over at mid-height, step in.
                    my = (y1 + y2) / 2
                    pts = [p1, s1, (s1[0], my), (s2[0], my), s2, p2]
            else:  # same direction, e.g. E -> E: U-shape
                X = max(s1[0], s2[0]) if d1[0] > 0 else min(s1[0], s2[0])
                pts = [p1, (X, y1), (X, y2), p2]
        else:  # perpendicular, e.g. E -> N
            corner = (x2, y1)
            ahead_of_1 = (x2 - x1) * d1[0] >= stub
            ahead_of_2 = (y1 - y2) * d2[1] >= stub
            if ahead_of_1 and ahead_of_2:
                pts = [p1, corner, p2]  # simple L
            elif ahead_of_1:
                # Go part-way, turn, approach the target port from its side.
                mx = (x1 + x2) / 2 if (x2 - x1) * d1[0] > 0 else s1[0]
                pts = [p1, (mx, y1), (mx, s2[1]), s2, p2]
            else:
                pts = [p1, s1, (s1[0], s2[1]), s2, p2]

        if transposed:
            pts = [(b, a) for (a, b) in pts]
        return Flow._simplifyPath(pts)

    @staticmethod
    def _simplifyPath(points: Sequence[Point], eps: float = 1e-6) -> list[Point]:
        # Drop repeated points and interior points on a straight line.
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

    @staticmethod
    def _roundedPathData(points: Sequence[Point], radius: Number) -> str:
        # SVG path data for a polyline whose corners are rounded with quadratic curves.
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

    def addElbowEdge(self, node1: str, node2: str, from_port: Port | None = None, to_port: Port | None = None, waypoints: Sequence[Point] | None = None, label: Any | None = None, label_segment: int | Literal['longest'] = 'longest', stub: Number | None = None, corner_radius: Number | None = None, color: Color | None = None, thickness: Number | None = None, dashed: bool = False, directed: Directed = True, opacity: Number = 1, text_color: Color | None = None, text_size: Number | None = None, text_style: str | None = None, arrow_size: Number | None = None, latex: bool = False, *, arrow_style: ArrowStyle | None = None, tooltip: str | tuple[str | None, str] | None = None) -> list[Point]:
        """Connect two nodes with an orthogonal (elbow) edge.

        ``from_port``/``to_port`` are the sides of ``node1``/``node2`` the edge
        attaches to (``'N'``, ``'S'``, ``'E'``, ``'W'``); when omitted they are
        chosen so the nodes face each other. ``stub`` is the minimum distance
        the edge travels straight out of a port before bending, and
        ``corner_radius`` rounds the bends (0 gives sharp corners).

        ``waypoints`` overrides automatic routing: the edge goes from the
        port, through each waypoint in order, to the target port. Ports that
        are not given are then chosen to face the first/last waypoint.

        The label is placed on the longest segment by default, or on segment
        ``label_segment`` (an index into the routed segments).

        Returns the list of route points (useful for debugging/layout).

        Waypoints are followed literally: no extra bends or stubs are
        inserted in waypoint mode. Supply axis-aligned segments yourself.
        Returned points precede corner rounding and arrow trimming; segment
        indices refer to the simplified route. Automatic routing does not
        avoid unrelated nodes. Unlike :meth:`addEdge`, directed defaults to
        True. Missing/equal IDs raise ``KeyError``; invalid ports raise
        ``ValueError``. Use :meth:`addSelfEdge` for loops. Optional ``tooltip``
        (off by default) attaches hover details.
        """
        self._requireNode(node1, node2)
        if node1 == node2:
            raise KeyError('can not add self edge using addElbowEdge - use addSelfEdge instead')
        color, thickness, text_color, text_size, arrow_size, arrow_style = self._edgeDefaults(color, thickness, text_color, text_size, arrow_size, arrow_style)
        stub = self.style.stub if stub is None else stub
        corner_radius = self.style.corner_radius if corner_radius is None else corner_radius

        if waypoints:
            waypoints = [(float(a), float(b)) for (a, b) in waypoints]
            n1, n2 = self.nodes[node1], self.nodes[node2]
            from_port = (from_port or self._portFacing(n1['x'], n1['y'], *waypoints[0])).upper()
            to_port = (to_port or self._portFacing(n2['x'], n2['y'], *waypoints[-1])).upper()
            points = self._simplifyPath([self.getPort(node1, from_port), *waypoints, self.getPort(node2, to_port)])
        else:
            auto1, auto2 = self._autoPorts(node1, node2)
            from_port = (from_port or auto1).upper()
            to_port = (to_port or auto2).upper()
            p1, p2 = self.getPort(node1, from_port), self.getPort(node2, to_port)
            points = self._routeOrthogonal(p1, self._PORT_DIRS[from_port], p2, self._PORT_DIRS[to_port], stub)

        if len(points) < 2:
            return points

        start_idx = len(self.contents)
        start, end = self._arrowEnds(directed)
        stroke_points = list(points)
        heads: list[tuple[Number, Number, Number]] = []
        arrow = None
        if start or end:
            style, scale, tip_back, line_back = self._arrowMetrics(thickness, arrow_size, arrow_style)
            arrow = (style, scale, tip_back)
            if end:
                heads.append((*points[-1], self._tangentAngle(points[-2:], at_end=True)))
                stroke_points[-1] = self._trimBezier(stroke_points[-2:], line_back, at_end=True)[-1]
            if start:
                heads.append((*points[0], self._tangentAngle(points[:2], at_end=False)))
                stroke_points[0] = self._trimBezier(stroke_points[:2], line_back, at_end=False)[0]
        self._emitStroke(f'<path d="{self._roundedPathData(stroke_points, corner_radius)}"', color, thickness, opacity, dashed, 'none', heads, arrow)

        if label is not None:
            segments = list(zip(points[:-1], points[1:]))
            if label_segment == 'longest':
                idx = max(range(len(segments)), key=lambda i: np.hypot(segments[i][1][0] - segments[i][0][0], segments[i][1][1] - segments[i][0][1]))
            else:
                idx = int(label_segment)
            (ax, ay), (bx, by) = segments[idx]
            mx, my = (ax + bx) / 2, (ay + by) / 2
            gap = text_size * self.style.label_gap
            if abs(ay - by) < 1e-9:  # horizontal segment: label above it
                if latex:
                    self.addLaTeX(label, mx, my - gap, scale=text_size / 16, baseline='text-top', anchor='middle', color=text_color)
                else:
                    self.addText(label, mx, my - gap, text_color, baseline='auto', anchor='middle', size=text_size, style=text_style)
            else:  # vertical segment: label to the right of it
                if latex:
                    self.addLaTeX(label, mx + gap, my, scale=text_size / 16, baseline='middle', anchor='start', color=text_color)
                else:
                    self.addText(label, mx + gap, my, text_color, baseline='middle', anchor='start', size=text_size, style=text_style)
        hit_w = max(12.0, float(thickness) + 8.0)
        hit_el = f'<path d="{self._roundedPathData(points, corner_radius)}" stroke="#000000" stroke-opacity="0" stroke-width="{hit_w:.1f}" fill="none"/>'
        self._wrapFlowTooltip(start_idx, tooltip, default_header=label, latex_header=latex, accent_color=color, hit_element=hit_el)
        return points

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

    def _resolveLayoutShapeAndBox(self, cfg: dict[str, Any]) -> tuple[NodeShape, float, float, bool]:
        """Compute ``(resolved_shape, width, height, is_auto)`` for one normalized node spec."""
        s = self.style
        sh = cfg.get("shape")
        tsize = float(s.text_size if cfg.get("text_size") is None else cfg["text_size"])
        tstyle = s.text_style if cfg.get("text_style") is None else cfg["text_style"]
        is_tex = bool(cfg.get("latex", False))
        lbl = cfg.get("label")

        if sh is None:
            sh = s.node_shape

        is_auto = False
        if isinstance(sh, str):
            if sh.strip().lower() == "auto":
                is_auto = True
                base = s.node_shape
                btype = base if isinstance(base, str) else base[0]
                if base == ("circle", 20):
                    sh = ("rectangle", "auto", "auto", 10)
                elif btype == "rectangle" and not isinstance(base, str) and len(base) >= 4:
                    sh = ("rectangle", "auto", "auto", base[3])
                else:
                    sh = (btype, "auto")
            else:
                sh = (sh,)

        ntype = sh[0]
        box_h, box_w, text_h, _ = self._nodeTextBox(lbl, tsize, tstyle, is_tex)
        # Extra horizontal/vertical breathing room for auto-sized layout boxes.
        box_w += 0.8 * tsize
        box_h += 0.45 * tsize

        if ntype == "circle":
            raw_r = sh[1] if len(sh) >= 2 else "auto"
            if self._isAutoDim(raw_r):
                is_auto = True
                r = float(np.hypot(box_w, box_h) / 2.0)
            else:
                r = float(raw_r)
            return ("circle", r), 2.0 * r, 2.0 * r, is_auto

        if ntype == "rectangle":
            if len(sh) == 1 or (len(sh) == 2 and self._isAutoDim(sh[1])):
                raw_h, raw_w, corner = "auto", "auto", 10
            else:
                raw_h, raw_w = sh[1], sh[2]
                corner = sh[3] if len(sh) >= 4 else 0
            if self._isAutoDim(raw_h) or self._isAutoDim(raw_w):
                is_auto = True
                h = box_h if self._isAutoDim(raw_h) else float(raw_h)
                w = box_w if self._isAutoDim(raw_w) else float(raw_w)
            else:
                h, w = float(raw_h), float(raw_w)
            return ("rectangle", h, w, corner), w, h, is_auto

        if ntype == "stadium":
            if len(sh) == 1 or (len(sh) == 2 and self._isAutoDim(sh[1])):
                raw_h, raw_w = "auto", "auto"
            else:
                raw_h, raw_w = sh[1], sh[2]
            if self._isAutoDim(raw_h) or self._isAutoDim(raw_w):
                is_auto = True
                h = box_h if self._isAutoDim(raw_h) else float(raw_h)
                r_cap = h / 2.0
                cap_inset = 2.0 * (r_cap - float(np.sqrt(max(r_cap ** 2 - (text_h / 2.0) ** 2, 0.0))))
                w = max(box_w + cap_inset, h) if self._isAutoDim(raw_w) else float(raw_w)
            else:
                h, w = float(raw_h), float(raw_w)
            return ("stadium", h, w), w, h, is_auto

        if ntype == "diamond":
            if len(sh) == 1 or (len(sh) == 2 and self._isAutoDim(sh[1])):
                raw_h, raw_w = "auto", "auto"
            else:
                raw_h, raw_w = sh[1], sh[2]
            if self._isAutoDim(raw_h) or self._isAutoDim(raw_w):
                is_auto = True
                h = 1.85 * box_h if self._isAutoDim(raw_h) else float(raw_h)
                w = 1.85 * box_w if self._isAutoDim(raw_w) else float(raw_w)
            else:
                h, w = float(raw_h), float(raw_w)
            return ("diamond", h, w), w, h, is_auto

        if ntype == "ellipse":
            if len(sh) == 1 or (len(sh) == 2 and self._isAutoDim(sh[1])):
                raw_a, raw_b = "auto", "auto"
            else:
                raw_a, raw_b = sh[1], sh[2]
            if self._isAutoDim(raw_a) or self._isAutoDim(raw_b):
                is_auto = True
                a = float(box_w / np.sqrt(2.0)) if self._isAutoDim(raw_a) else float(raw_a)
                b = float(box_h / np.sqrt(2.0)) if self._isAutoDim(raw_b) else float(raw_b)
            else:
                a, b = float(raw_a), float(raw_b)
            return ("ellipse", a, b), 2.0 * a, 2.0 * b, is_auto

        # Parallelogram or custom tuple delegated to addNode:
        return sh, box_w * 1.35, box_h * 1.2, self._isAutoDim(sh[1] if len(sh) >= 2 else "auto")

    @staticmethod
    def _unifyAutoShapes(
        entries: list[tuple[dict[str, Any], NodeShape, float, float, bool]],
    ) -> list[tuple[dict[str, Any], float, float]]:
        """Unify dimensions across auto-sized nodes so pipeline boxes share consistent height/width."""
        auto_ws = [w for _, _, w, _, auto in entries if auto]
        auto_hs = [h for _, _, _, h, auto in entries if auto]
        if not auto_ws or not auto_hs:
            for cfg, sh, _, _, _ in entries:
                cfg["shape"] = sh
            return [(cfg, w, h) for cfg, _, w, h, _ in entries]
        uw, uh = max(auto_ws), max(auto_hs)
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
            elif ntype in ("stadium", "diamond"):
                cfg["shape"] = (ntype, uh, uw)
                out.append((cfg, uw, uh))
            elif ntype == "circle":
                ur = max(uw, uh) / 2.0
                cfg["shape"] = ("circle", ur)
                out.append((cfg, 2.0 * ur, 2.0 * ur))
            elif ntype == "ellipse":
                cfg["shape"] = ("ellipse", uw / 2.0, uh / 2.0)
                out.append((cfg, uw, uh))
            else:
                cfg["shape"] = sh
                out.append((cfg, w, h))
        return out

    @staticmethod
    def _distributeExtents(sizes: Sequence[float], lo: float, hi: float) -> list[float]:
        """Place ``len(sizes)`` intervals across ``[lo, hi]`` with equal edge-to-edge gaps."""
        n = len(sizes)
        if n == 0:
            return []
        if n == 1:
            return [0.5 * (lo + hi)]
        span = hi - lo
        tot = sum(sizes)
        if tot <= span:
            gap = (span - tot) / (n - 1)
            centers: list[float] = []
            cursor = lo
            for sz in sizes:
                centers.append(cursor + sz / 2.0)
                cursor += sz + gap
            return centers
        start = lo + sizes[0] / 2.0
        end = hi - sizes[-1] / 2.0
        if end <= start:
            return [lo + span * (i + 0.5) / n for i in range(n)]
        return [start + (end - start) * i / (n - 1) for i in range(n)]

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

    def addRow(
        self,
        nodes: Sequence[Any],
        *,
        y: Number | None = None,
        x_range: Point | None = None,
        pad: Number = 24,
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
        """Auto-size and place ``nodes`` horizontally with equal gaps, returning their node IDs.

        Each element of ``nodes`` may be a label string (used as both ID and
        label, disambiguated automatically when repeated), an ``(id, label)`` or
        ``(id, label, tooltip)`` tuple, or a ``dict`` of :meth:`addNode` options.
        ``shape="auto"`` sizes nodes from their label text metrics (unified across
        the row when ``uniform_size=True``); pass ``shape=None`` to use
        ``style.node_shape`` verbatim. When ``connect=True`` (default),
        consecutive nodes are linked left-to-right.
        """
        items = list(nodes)
        if not items:
            return []
        if edge_labels is not None and len(edge_labels) != max(len(items) - 1, 0):
            raise ValueError("edge_labels must have len(nodes) - 1 entries")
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

        cy = float(self.height / 2.0 if y is None else y)
        p = float(pad)
        x_lo, x_hi = (p, float(self.width) - p) if x_range is None else (float(x_range[0]), float(x_range[1]))
        xs = self._distributeExtents([w for _, w, _ in final], x_lo, x_hi)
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
        """Auto-size and place ``nodes`` vertically top-to-bottom with equal gaps, returning their IDs.

        Accepts the same node item forms and styling options as :meth:`addRow`.
        ``x`` defaults to ``self.width / 2`` and ``y_range`` to
        ``(pad, self.height - pad)``.
        """
        items = list(nodes)
        if not items:
            return []
        if edge_labels is not None and len(edge_labels) != max(len(items) - 1, 0):
            raise ValueError("edge_labels must have len(nodes) - 1 entries")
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

        cx = float(self.width / 2.0 if x is None else x)
        p = float(pad)
        y_lo, y_hi = (p, float(self.height) - p) if y_range is None else (float(y_range[0]), float(y_range[1]))
        ys = self._distributeExtents([h for _, _, h in final], y_lo, y_hi)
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
        """Auto-size and place a 2D ``rows x cols`` matrix of nodes (``None`` leaves empty cells).

        Useful for branching DAGs, diamond pipelines and multi-layer
        architectures without calculating pixel coordinates. ``connect`` may be
        ``"rows"`` (link non-empty neighbors left-to-right), ``"cols"`` (link
        top-to-bottom), or an explicit edge list of ``(u, v[, label])`` tuples.
        Returns a 2D ``list[list[str | None]]`` of node IDs matching ``grid``.
        """
        rows_list = [list(r) for r in grid]
        if not rows_list or not any(rows_list):
            return []
        nrows = len(rows_list)
        ncols = max(len(r) for r in rows_list)
        for r in rows_list:
            if len(r) < ncols:
                r.extend([None] * (ncols - len(r)))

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
        measured = []
        for r_idx in range(nrows):
            for c_idx in range(ncols):
                cell = rows_list[r_idx][c_idx]
                if cell is None:
                    continue
                cfg = self._normalizeLayoutNode(cell, used, shape, shared)
                sh, w, h, auto = self._resolveLayoutShapeAndBox(cfg)
                coords.append((r_idx, c_idx))
                measured.append((cfg, sh, w, h, auto))

        if not measured:
            return [[None] * ncols for _ in range(nrows)]

        if uniform_size:
            final = self._unifyAutoShapes(measured)
        else:
            for cfg, sh, _, _, _ in measured:
                cfg["shape"] = sh
            final = [(cfg, w, h) for cfg, _, w, h, _ in measured]

        col_ws = [0.0] * ncols
        row_hs = [0.0] * nrows
        for (r_idx, c_idx), (_, w, h) in zip(coords, final):
            col_ws[c_idx] = max(col_ws[c_idx], w)
            row_hs[r_idx] = max(row_hs[r_idx], h)
        default_w = max(col_ws) if any(col_ws) else 80.0
        default_h = max(row_hs) if any(row_hs) else 44.0
        col_ws = [w if w > 0 else default_w for w in col_ws]
        row_hs = [h if h > 0 else default_h for h in row_hs]

        p = float(pad)
        x_lo, x_hi = (p, float(self.width) - p) if x_range is None else (float(x_range[0]), float(x_range[1]))
        y_lo, y_hi = (p, float(self.height) - p) if y_range is None else (float(y_range[0]), float(y_range[1]))
        col_xs = self._distributeExtents(col_ws, x_lo, x_hi)
        row_ys = self._distributeExtents(row_hs, y_lo, y_hi)

        id_grid: list[list[str | None]] = [[None] * ncols for _ in range(nrows)]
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
        elif isinstance(connect, Sequence) and not isinstance(connect, (str, bytes)):
            for edge in connect:
                if len(edge) == 2:
                    link_pair(str(edge[0]), str(edge[1]))
                elif len(edge) == 3:
                    link_pair(str(edge[0]), str(edge[1]), edge[2])
                else:
                    raise ValueError("each connect edge tuple must be (u, v) or (u, v, label)")
        elif connect not in (None, False):
            raise ValueError("connect must be None, False, True/'rows', 'cols', or a sequence of (u, v[, label]) tuples")
        return id_grid

    # img.addRectangle(50, 50, 50, 50, color="yellow", border="red", thickness=2, rotation=45, opacity=0.5)
    # img.addCircle(150, 150, 40, color="cyan", border="darkblue", thickness=2)
    # img.addLinePath([(50, 25), (150, 25), (175, 50), (175, 150), (150, 175), (50, 175), (25, 150), (25, 50)], color="orange", thickness=2, closed=True)
    
    # img.addLine(50, 50, 50, 150, color="blue", thickness=2)
    # img.addLine(50, 150, 150, 150, color="blue", thickness=2)
    # img.addLine(150, 150, 150, 50, color="blue", thickness=2)
    # img.addLine(150, 50, 50, 50, color="blue", thickness=2)
    # #img.addText("Hello World!", 100, 100, rotation=-45, anchor="middle", style="italic", size=50)
    # img.addLaTeX('\\frac{\\pi}{4}', 50, 50, scale=2, rot=45, baseline="middle", anchor="middle")
    # img.addLaTeX('\\frac{\\pi}{4}', 50, 50, scale=2, rot=0, baseline="middle", anchor="middle")
    # img.save("myImg.svg")
