"""Color palettes, colormaps, flow theme presets, arrowhead paths, and core type aliases."""

from __future__ import annotations

from typing import Any, Literal, Sequence, TypeAlias
import numpy as np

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
ExportType: TypeAlias = Literal["png", "pdf", "svg"]
ExportBackend: TypeAlias = Literal["inkscape", "playwright", "auto"]
GradientSpread: TypeAlias = Literal["pad", "reflect", "repeat"]
ImageFit: TypeAlias = Literal["contain", "cover", "stretch"]
NodeShape: TypeAlias = tuple[Any, ...] | str
Port: TypeAlias = Literal["N", "S", "E", "W"]
FlowSolver: TypeAlias = Literal["fast", "milp"]
ArrowStyle: TypeAlias = Literal["curved", "open", "triangle", "stealth"]
Directed: TypeAlias = bool | Literal["start", "end", "both"]
AxisScale: TypeAlias = Literal["linear", "log"]
_SUPERSCRIPT_MAP = str.maketrans("-0123456789", "\u207b\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079")
PaletteName: TypeAlias = Literal[
    "default", "vibrant", "pastel", "colorblind", "ocean", "warm", "monochrome",
    "forest", "lavender", "rose", "sunset", "nord", "earth", "solarized", "neon",
    "sunlight", "amber", "emerald", "teal", "ember", "evergreen",
]
ColormapName: TypeAlias = Literal[
    "viridis", "plasma", "inferno", "magma", "cividis",
    "blues", "greens", "oranges", "reds", "purples", "ylgnbu", "ylorrd",
    "coolwarm", "rdbu", "bwr", "grayscale",
]
TooltipSpec: TypeAlias = bool | str | Sequence[Any] | Any | None
FlowThemeName: TypeAlias = Literal[
    "default", "ocean", "forest", "sunset", "slate", "lavender", "minimal",
    "rose", "nord", "earth", "solarized", "sunlight", "amber", "emerald",
    "sage", "teal", "sky", "midnight", "carbon", "dracula", "ember",
    "evergreen", "abyss", "crimson", "solarized_dark",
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
    "sunlight": ("#ca8a04", "#ea580c", "#15803d", "#0284c7", "#b45309", "#dc2626", "#65a30d", "#57534e"),
    "amber": ("#d97706", "#b45309", "#0f766e", "#ca8a04", "#c2410c", "#4d7c0f", "#92400e", "#64748b"),
    "emerald": ("#059669", "#0d9488", "#16a34a", "#0284c7", "#d97706", "#65a30d", "#047857", "#475569"),
    "teal": ("#0d9488", "#0284c7", "#059669", "#4f46e5", "#d97706", "#0891b2", "#115e59", "#64748b"),
    "ember": ("#f59e0b", "#fb923c", "#fbbf24", "#2dd4bf", "#f87171", "#38bdf8", "#a3e635", "#e7e5e4"),
    "evergreen": ("#34d399", "#2dd4bf", "#a3e635", "#fbbf24", "#38bdf8", "#fb923c", "#6ee7b7", "#cbd5e1"),
}

_PALETTE_ALIASES: dict[str, str] = {
    "yellow": "sunlight",
    "light_yellow": "sunlight",
    "cream": "sunlight",
    "gold": "amber",
    "orange": "sunset",
    "green": "emerald",
    "mint": "emerald",
    "sage": "forest",
    "blue": "ocean",
    "sky": "ocean",
    "purple": "lavender",
    "pink": "rose",
    "abyss": "evergreen",
    "crimson": "neon",
    "pine": "evergreen",
    "dark_green": "evergreen",
    "dark_orange": "ember",
    "dark_amber": "ember",
    "dark_yellow": "ember",
    "dark_teal": "evergreen",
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
    "sunlight": {
        "node_color": "#fef9c3",
        "node_border": "#ca8a04",
        "text_color": "#713f12",
        "edge_color": "#a16207",
        "edge_text_color": "#422006",
        "arrow_style": "stealth",
    },
    "amber": {
        "node_color": "#fef3c7",
        "node_border": "#d97706",
        "text_color": "#78350f",
        "edge_color": "#b45309",
        "edge_text_color": "#451a03",
        "arrow_style": "stealth",
    },
    "emerald": {
        "node_color": "#ecfdf5",
        "node_border": "#059669",
        "text_color": "#064e3b",
        "edge_color": "#047857",
        "edge_text_color": "#022c22",
        "arrow_style": "stealth",
    },
    "sage": {
        "node_color": "#eef5ee",
        "node_border": "#4d7c0f",
        "text_color": "#1a2e05",
        "edge_color": "#3f6212",
        "edge_text_color": "#1c2a1e",
        "arrow_style": "stealth",
    },
    "teal": {
        "node_color": "#f0fdfa",
        "node_border": "#0d9488",
        "text_color": "#134e4a",
        "edge_color": "#0f766e",
        "edge_text_color": "#042f2e",
        "arrow_style": "stealth",
    },
    "sky": {
        "node_color": "#e0f2fe",
        "node_border": "#0284c7",
        "text_color": "#0c4a6e",
        "edge_color": "#0369a1",
        "edge_text_color": "#082f49",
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
    "ember": {
        "node_color": "#2c1f16",
        "node_border": "#f59e0b",
        "text_color": "#fef3c7",
        "edge_color": "#fdba74",
        "edge_text_color": "#ffedd5",
        "arrow_style": "stealth",
    },
    "evergreen": {
        "node_color": "#132e22",
        "node_border": "#34d399",
        "text_color": "#ecfdf5",
        "edge_color": "#6ee7b7",
        "edge_text_color": "#d1fae5",
        "arrow_style": "stealth",
    },
    "abyss": {
        "node_color": "#0f3038",
        "node_border": "#2dd4bf",
        "text_color": "#f0fdfa",
        "edge_color": "#5eead4",
        "edge_text_color": "#ccfbf1",
        "arrow_style": "stealth",
    },
    "crimson": {
        "node_color": "#331523",
        "node_border": "#fb7185",
        "text_color": "#fff1f2",
        "edge_color": "#fda4af",
        "edge_text_color": "#ffe4e6",
        "arrow_style": "stealth",
    },
    "solarized_dark": {
        "node_color": "#073642",
        "node_border": "#2aa198",
        "text_color": "#eee8d5",
        "edge_color": "#93a1a1",
        "edge_text_color": "#fdf6e3",
        "arrow_style": "stealth",
    },
}

_FLOW_THEME_ALIASES: dict[str, str] = {
    "yellow": "sunlight",
    "light_yellow": "sunlight",
    "cream": "sunlight",
    "gold": "amber",
    "orange": "sunset",
    "warm": "sunset",
    "paper": "earth",
    "green": "emerald",
    "mint": "emerald",
    "blue": "ocean",
    "purple": "lavender",
    "pink": "rose",
    "grey": "slate",
    "gray": "slate",
    "white": "minimal",
    "dark": "midnight",
    "dark_blue": "midnight",
    "pine": "evergreen",
    "dark_green": "evergreen",
    "forest_dark": "evergreen",
    "emerald_dark": "evergreen",
    "dark_orange": "ember",
    "dark_amber": "ember",
    "amber_dark": "ember",
    "sunset_dark": "ember",
    "dark_yellow": "ember",
    "dark_teal": "abyss",
    "teal_dark": "abyss",
    "dark_rose": "crimson",
    "rose_dark": "crimson",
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
