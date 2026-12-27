"""Theme presets (:data:`REPORT_THEMES`), :class:`ReportStyle`, and CSS/JS assets for :class:`~svgflow.HtmlReport`."""

from __future__ import annotations

import math
from typing import Any, Literal, TypeAlias
import numpy as np

from ._html_runtime import _SYSTEM_FONT_STACK
from ._palettes import Color, Number
from .flow import FlowStyle
from .plot import PlotStyle
from .tables import TableStyle
from .text_metrics import FontInput, resolve_font

BlockAlign = Literal["left", "center", "right"]
_ReportMaxWidth = Literal["auto", "wide", "full"] | Number | str | None
_FigureWidthSpec = Literal["auto", "full", "100%"] | Number | str | None

ReportThemeName: TypeAlias = Literal[
    "default",
    "slate",
    "ocean",
    "sky",
    "forest",
    "emerald",
    "sage",
    "teal",
    "sunlight",
    "amber",
    "sunset",
    "lavender",
    "rose",
    "warm",
    "paper",
    "nord",
    "solarized",
    "minimal",
    "midnight",
    "carbon",
    "dracula",
    "ember",
    "evergreen",
    "abyss",
    "crimson",
    "solarized_dark",
]

REPORT_THEMES: dict[str, dict[str, Any]] = {
    "default": {},
    "slate": {
        "background": "#f1f5f9",
        "card_color": "#ffffff",
        "title_color": "#0f172a",
        "text_color": "#1e293b",
        "muted_color": "#64748b",
        "accent_color": "#334155",
        "line_color": "#cbd5e1",
        "plot_palette": "default",
        "flow_theme": "slate",
    },
    "ocean": {
        "background": "#f0f9ff",
        "card_color": "#ffffff",
        "title_color": "#0c4a6e",
        "text_color": "#0f172a",
        "muted_color": "#475569",
        "accent_color": "#0284c7",
        "line_color": "#bae6fd",
        "plot_palette": "ocean",
        "flow_theme": "ocean",
    },
    "sky": {
        "background": "#e6f4fe",
        "card_color": "#ffffff",
        "title_color": "#0c4a6e",
        "text_color": "#0f172a",
        "muted_color": "#475569",
        "accent_color": "#0284c7",
        "line_color": "#bae6fd",
        "plot_palette": "ocean",
        "flow_theme": "sky",
    },
    "forest": {
        "background": "#f0fdf4",
        "card_color": "#ffffff",
        "title_color": "#14532d",
        "text_color": "#1c2a1e",
        "muted_color": "#4b6352",
        "accent_color": "#15803d",
        "line_color": "#bbf7d0",
        "plot_palette": "forest",
        "flow_theme": "forest",
    },
    "emerald": {
        "background": "#ecfdf5",
        "card_color": "#ffffff",
        "title_color": "#064e3b",
        "text_color": "#1c2a1e",
        "muted_color": "#4b6356",
        "accent_color": "#059669",
        "line_color": "#a7f3d0",
        "plot_palette": "emerald",
        "flow_theme": "emerald",
    },
    "sage": {
        "background": "#f4f7f2",
        "card_color": "#ffffff",
        "title_color": "#1a2e05",
        "text_color": "#1f2922",
        "muted_color": "#5c6b5e",
        "accent_color": "#4d7c0f",
        "line_color": "#d3e0cc",
        "plot_palette": "forest",
        "flow_theme": "sage",
    },
    "teal": {
        "background": "#f0fdfa",
        "card_color": "#ffffff",
        "title_color": "#134e4a",
        "text_color": "#0f172a",
        "muted_color": "#4f6d6a",
        "accent_color": "#0d9488",
        "line_color": "#99f6e4",
        "plot_palette": "teal",
        "flow_theme": "teal",
    },
    "sunlight": {
        "background": "#fefce8",
        "card_color": "#ffffff",
        "title_color": "#713f12",
        "text_color": "#292524",
        "muted_color": "#78716c",
        "accent_color": "#ca8a04",
        "line_color": "#fde68a",
        "plot_palette": "sunlight",
        "flow_theme": "sunlight",
    },
    "amber": {
        "background": "#fffbeb",
        "card_color": "#ffffff",
        "title_color": "#78350f",
        "text_color": "#292524",
        "muted_color": "#78716c",
        "accent_color": "#d97706",
        "line_color": "#fcd34d",
        "plot_palette": "amber",
        "flow_theme": "amber",
    },
    "sunset": {
        "background": "#fff7ed",
        "card_color": "#ffffff",
        "title_color": "#7c2d12",
        "text_color": "#292524",
        "muted_color": "#78716c",
        "accent_color": "#ea580c",
        "line_color": "#fed7aa",
        "plot_palette": "sunset",
        "flow_theme": "sunset",
    },
    "lavender": {
        "background": "#faf5ff",
        "card_color": "#ffffff",
        "title_color": "#3b0764",
        "text_color": "#1e1b4b",
        "muted_color": "#64748b",
        "accent_color": "#7c3aed",
        "line_color": "#e9d5ff",
        "plot_palette": "lavender",
        "flow_theme": "lavender",
    },
    "rose": {
        "background": "#fff1f2",
        "card_color": "#ffffff",
        "title_color": "#881337",
        "text_color": "#1f2937",
        "muted_color": "#6b7280",
        "accent_color": "#e11d48",
        "line_color": "#fecdd3",
        "plot_palette": "rose",
        "flow_theme": "rose",
    },
    "warm": {
        "background": "#fdf8f3",
        "card_color": "#ffffff",
        "title_color": "#431407",
        "text_color": "#292524",
        "muted_color": "#78716c",
        "accent_color": "#c2410c",
        "line_color": "#fed7aa",
        "plot_palette": "warm",
        "flow_theme": "sunset",
    },
    "paper": {
        "background": "#fbf9f5",
        "card_color": "#ffffff",
        "title_color": "#1c1917",
        "text_color": "#292524",
        "muted_color": "#78716c",
        "accent_color": "#8c4a27",
        "line_color": "#e5dec9",
        "plot_palette": "earth",
        "flow_theme": "earth",
    },
    "nord": {
        "background": "#eceff4",
        "card_color": "#ffffff",
        "title_color": "#2e3440",
        "text_color": "#2e3440",
        "muted_color": "#616e88",
        "accent_color": "#5e81ac",
        "line_color": "#d8dee9",
        "plot_palette": "nord",
        "flow_theme": "nord",
    },
    "solarized": {
        "background": "#fdf6e3",
        "card_color": "#fffdf7",
        "title_color": "#073642",
        "text_color": "#073642",
        "muted_color": "#657b83",
        "accent_color": "#268bd2",
        "line_color": "#dfd8c4",
        "plot_palette": "solarized",
        "plot_overrides": {
            "ink_color": "#073642",
            "grid_color": "#e6dfc9",
            "legend_bg": "#fffdf7",
            "legend_border": "#dfd8c4",
        },
        "flow_theme": "solarized",
    },
    "minimal": {
        "background": "#ffffff",
        "card_color": "#ffffff",
        "title_color": "#111827",
        "text_color": "#1f2937",
        "muted_color": "#6b7280",
        "accent_color": "#111827",
        "line_color": "#e5e7eb",
        "plot_palette": "monochrome",
        "flow_theme": "minimal",
    },
    "midnight": {
        "background": "#0f172a",
        "card_color": "#1e293b",
        "title_color": "#f8fafc",
        "text_color": "#e2e8f0",
        "muted_color": "#94a3b8",
        "accent_color": "#38bdf8",
        "line_color": "#334155",
        "plot_palette": "neon",
        "plot_overrides": {
            "ink_color": "#e2e8f0",
            "grid_color": "#475569",
            "legend_bg": "#1e293b",
            "legend_border": "#475569",
        },
        "flow_theme": "midnight",
    },
    "carbon": {
        "background": "#18181b",
        "card_color": "#27272a",
        "title_color": "#fafafa",
        "text_color": "#e4e4e7",
        "muted_color": "#a1a1aa",
        "accent_color": "#10b981",
        "line_color": "#3f3f46",
        "plot_palette": "pastel",
        "plot_overrides": {
            "ink_color": "#e4e4e7",
            "grid_color": "#52525b",
            "legend_bg": "#27272a",
            "legend_border": "#52525b",
        },
        "flow_theme": "carbon",
    },
    "dracula": {
        "background": "#1e1b2e",
        "card_color": "#2a2640",
        "title_color": "#f8f8f2",
        "text_color": "#e2dff0",
        "muted_color": "#bdb6d8",
        "accent_color": "#c084fc",
        "line_color": "#443e66",
        "plot_palette": "neon",
        "plot_overrides": {
            "ink_color": "#f8f8f2",
            "grid_color": "#564f7d",
            "legend_bg": "#2a2640",
            "legend_border": "#564f7d",
        },
        "flow_theme": "dracula",
    },
    "ember": {
        "background": "#1c1410",
        "card_color": "#2a1e17",
        "title_color": "#fef3c7",
        "text_color": "#f5ebe0",
        "muted_color": "#c4ad94",
        "accent_color": "#f59e0b",
        "line_color": "#4a3525",
        "plot_palette": "ember",
        "plot_overrides": {
            "ink_color": "#f5ebe0",
            "grid_color": "#573f2d",
            "legend_bg": "#2a1e17",
            "legend_border": "#573f2d",
        },
        "flow_theme": "ember",
    },
    "evergreen": {
        "background": "#0c1f17",
        "card_color": "#132e22",
        "title_color": "#ecfdf5",
        "text_color": "#d1fae5",
        "muted_color": "#86b8a2",
        "accent_color": "#34d399",
        "line_color": "#1f4a37",
        "plot_palette": "evergreen",
        "plot_overrides": {
            "ink_color": "#d1fae5",
            "grid_color": "#265942",
            "legend_bg": "#132e22",
            "legend_border": "#265942",
        },
        "flow_theme": "evergreen",
    },
    "abyss": {
        "background": "#082026",
        "card_color": "#0f3038",
        "title_color": "#f0fdfa",
        "text_color": "#ccfbf1",
        "muted_color": "#7eb3bd",
        "accent_color": "#2dd4bf",
        "line_color": "#1b4954",
        "plot_palette": "evergreen",
        "plot_overrides": {
            "ink_color": "#ccfbf1",
            "grid_color": "#225763",
            "legend_bg": "#0f3038",
            "legend_border": "#225763",
        },
        "flow_theme": "abyss",
    },
    "crimson": {
        "background": "#220d16",
        "card_color": "#331523",
        "title_color": "#fff1f2",
        "text_color": "#ffe4e6",
        "muted_color": "#c493a3",
        "accent_color": "#fb7185",
        "line_color": "#542339",
        "plot_palette": "neon",
        "plot_overrides": {
            "ink_color": "#ffe4e6",
            "grid_color": "#612a42",
            "legend_bg": "#331523",
            "legend_border": "#612a42",
        },
        "flow_theme": "crimson",
    },
    "solarized_dark": {
        "background": "#002b36",
        "card_color": "#073642",
        "title_color": "#fdf6e3",
        "text_color": "#eee8d5",
        "muted_color": "#93a1a1",
        "accent_color": "#2aa198",
        "line_color": "#194752",
        "plot_palette": "solarized",
        "plot_overrides": {
            "ink_color": "#eee8d5",
            "grid_color": "#1f515e",
            "legend_bg": "#073642",
            "legend_border": "#1f515e",
        },
        "flow_theme": "solarized_dark",
    },
}

_REPORT_THEME_ALIASES: dict[str, str] = {
    "yellow": "sunlight",
    "light_yellow": "sunlight",
    "cream": "sunlight",
    "gold": "amber",
    "orange": "sunset",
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


def normalize_report_theme_name(name: str) -> str:
    """Resolve a report theme name or friendly color alias into a canonical :data:`REPORT_THEMES` key."""
    if name in REPORT_THEMES:
        return name
    norm = name.strip().lower().replace("-", "_").replace(" ", "_")
    return _REPORT_THEME_ALIASES.get(norm, norm)


def _parse_hex_rgb(color: Color) -> tuple[int, int, int] | None:
    """Parse a ``#rrggbb`` or ``#rgb`` hex color into ``(r, g, b)``, or return ``None``."""
    if not isinstance(color, str) or not color.startswith("#"):
        return None
    hx = color[1:]
    if len(hx) == 3:
        hx = "".join(ch * 2 for ch in hx)
    if len(hx) != 6:
        return None
    try:
        return int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
    except ValueError:
        return None


def _mix_hex(bg: Color, fg: Color, alpha: float) -> Color:
    """Blend two hex colors by ``alpha`` (returning ``bg`` when either color is non-hex)."""
    c0, c1 = _parse_hex_rgb(bg), _parse_hex_rgb(fg)
    if c0 is None or c1 is None:
        return bg
    r = max(0, min(255, round(c0[0] + (c1[0] - c0[0]) * alpha)))
    g = max(0, min(255, round(c0[1] + (c1[1] - c0[1]) * alpha)))
    b = max(0, min(255, round(c0[2] + (c1[2] - c0[2]) * alpha)))
    return f"#{r:02x}{g:02x}{b:02x}"


def _color_luminance(color: Color, default: float = 1.0) -> float:
    """Return relative sRGB luminance in ``[0, 1]`` for a hex color (or ``default`` if non-hex)."""
    rgb = _parse_hex_rgb(color)
    if rgb is None:
        return default
    return (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255.0


def _default_report_table_style(
    background: Color,
    card_color: Color,
    line_color: Color,
    title_color: Color,
    text_color: Color,
    accent_color: Color,
) -> TableStyle:
    """Derive a theme-coordinated :class:`~svgflow.TableStyle` from report palette colors."""
    is_dark = _color_luminance(card_color, 1.0) < 0.35
    hdr_alpha = 0.16 if is_dark else 0.11
    stripe_base = card_color if is_dark or card_color != "#ffffff" else background
    stripe_fill = _mix_hex(card_color, stripe_base, 0.45) if stripe_base != card_color else _mix_hex(card_color, accent_color, 0.045)
    return TableStyle(
        lines="horizontal",
        header_fill=_mix_hex(card_color, accent_color, hdr_alpha),
        header_color=title_color,
        row_fill=card_color,
        stripe_fill=stripe_fill,
        text_color=text_color,
        line_color=line_color,
        header_line_color=_mix_hex(line_color, accent_color, 0.50),
    )


class ReportStyle:
    """Colors, font and child plot/flow/table defaults for :class:`HtmlReport` pages.

    Controls the HTML report page background (``background``), card/table/control
    surface color (``card_color``), heading and body ink, accent highlights,
    divider lines, and coordinated :class:`~svgflow.PlotStyle`,
    :class:`~svgflow.FlowStyle` and :class:`~svgflow.TableStyle` defaults.
    """

    def __init__(
        self,
        *,
        background: Color = "#f8fafc",
        card_color: Color = "#ffffff",
        title_color: Color = "#1f2937",
        text_color: Color = "#1f2937",
        muted_color: Color = "#6b7280",
        accent_color: Color = "#2563eb",
        line_color: Color = "#e5e7eb",
        control_border: Color | None = None,
        hover_color: Color | None = None,
        accent_soft: Color | None = None,
        font: FontInput | None = None,
        plot_style: PlotStyle | None = None,
        flow_style: FlowStyle | None = None,
        table_style: TableStyle | None = None,
    ) -> None:
        """Configure report page colors, typography and default plot/flow/table styles."""
        self.background = background
        self.card_color = card_color
        self.title_color = title_color
        self.text_color = text_color
        self.muted_color = muted_color
        self.accent_color = accent_color
        self.line_color = line_color
        is_default_palette = (
            background == "#f8fafc"
            and card_color == "#ffffff"
            and title_color == "#1f2937"
            and text_color == "#1f2937"
            and accent_color == "#2563eb"
            and line_color == "#e5e7eb"
        )
        is_dark = _color_luminance(card_color, 1.0) < 0.35
        self.control_border: Color = (
            control_border
            if control_border is not None
            else ("#cbd5e1" if is_default_palette else _mix_hex(line_color, text_color, 0.22 if is_dark else 0.14))
        )
        self.hover_color: Color = (
            hover_color
            if hover_color is not None
            else ("#f1f5f9" if is_default_palette else _mix_hex(card_color, accent_color if not is_dark else text_color, 0.08))
        )
        self.accent_soft: Color = (
            accent_soft
            if accent_soft is not None
            else ("#eff6ff" if is_default_palette else _mix_hex(card_color, accent_color, 0.20 if is_dark else 0.12))
        )
        self.font: str | None = resolve_font(font)
        if plot_style is not None:
            self.plot_style = plot_style
        elif is_dark:
            self.plot_style = PlotStyle.theme(
                "neon",
                base_size=14,
                ink_color=text_color,
                grid_color=_mix_hex(card_color, text_color, 0.22),
                legend_bg=card_color,
                legend_border=_mix_hex(card_color, text_color, 0.24),
            )
        else:
            self.plot_style = PlotStyle.scaled(14)
        self.flow_style = (
            flow_style
            if flow_style is not None
            else FlowStyle.theme("midnight" if is_dark else "ocean", text_size=14, node_shape="auto")
        )
        self.table_style = (
            table_style
            if table_style is not None
            else (
                TableStyle()
                if is_default_palette
                else _default_report_table_style(
                    background, card_color, line_color, title_color, text_color, accent_color
                )
            )
        )

    @classmethod
    def themes(cls) -> list[str]:
        """Return all built-in report theme preset names."""
        return list(REPORT_THEMES)

    @classmethod
    def theme(cls, name: ReportThemeName = "default", **overrides: Any) -> "ReportStyle":
        """Build a :class:`ReportStyle` from a named preset in :data:`REPORT_THEMES`.

        Available presets include light themes (``"default"``, ``"slate"``,
        ``"ocean"``, ``"sky"``, ``"forest"``, ``"emerald"``, ``"sage"``,
        ``"teal"``, ``"sunlight"``, ``"amber"``, ``"sunset"``, ``"lavender"``,
        ``"rose"``, ``"warm"``, ``"paper"``, ``"nord"``, ``"solarized"``,
        ``"minimal"``) and dark themes (``"midnight"``, ``"carbon"``,
        ``"dracula"``, ``"ember"``, ``"evergreen"``, ``"abyss"``, ``"crimson"``,
        ``"solarized_dark"``). Friendly aliases such as ``"yellow"``,
        ``"light_yellow"``, ``"orange"``, ``"green"``, ``"blue"``, and
        ``"white"`` are also accepted. Any keyword ``overrides`` replace preset
        fields.
        """
        key = normalize_report_theme_name(name) if isinstance(name, str) else name
        if key not in REPORT_THEMES:
            raise ValueError(f"unknown report theme {name!r}; available themes: {', '.join(REPORT_THEMES)}")
        raw = dict(REPORT_THEMES[key])
        palette = raw.pop("plot_palette", "default")
        plot_overrides = raw.pop("plot_overrides", {})
        flow_theme = raw.pop("flow_theme", "ocean")
        raw.setdefault("plot_style", PlotStyle.theme(palette, base_size=14, **plot_overrides))
        raw.setdefault("flow_style", FlowStyle.theme(flow_theme, text_size=14, node_shape="auto"))
        raw.update(overrides)
        return cls(**raw)

    def copy(self, **overrides: Any) -> "ReportStyle":
        """Return a copy of this style with selected fields replaced."""
        values = dict(self.__dict__)
        values.update(overrides)
        return ReportStyle(**values)

    def __repr__(self) -> str:
        """Return the class name and field assignments."""
        args = ", ".join(f"{k}={v!r}" for k, v in self.__dict__.items())
        return f"ReportStyle({args})"


def _resolve_report_style(
    style: ReportStyle | ReportThemeName | None,
    theme: ReportThemeName | None = None,
    *,
    font: FontInput | None = None,
) -> tuple[ReportStyle, bool]:
    """Normalize ``style`` / ``theme`` into ``(ReportStyle, has_custom_theme)``."""
    if theme is not None and style is not None:
        raise ValueError("pass either theme or style, not both")
    chosen = theme if theme is not None else style
    if chosen is None:
        resolved = ReportStyle()
        is_custom = False
    elif isinstance(chosen, str):
        norm_key = normalize_report_theme_name(chosen)
        resolved = ReportStyle.theme(norm_key)  # type: ignore[arg-type]
        is_custom = norm_key != "default"
    elif isinstance(chosen, ReportStyle):
        resolved = chosen
        is_custom = True
    else:
        raise TypeError("style must be a ReportStyle, a theme name string, or None")
    eff_font = resolve_font(font) if font is not None else resolved.font
    if eff_font != resolved.font:
        resolved = resolved.copy(font=eff_font)
    return resolved, is_custom


def _normalize_figure_width(
    width: _FigureWidthSpec,
    *,
    full_width: bool = False,
    param_name: str = "width",
) -> tuple[str, float | None, str | None]:
    """Validate and normalize a figure width spec into ``(mode, px_value, css_value)``.

    Returns one of:
    * ``("auto", None, None)`` for native SVG width (``None`` or ``"auto"``),
    * ``("full", None, None)`` for 100% of the content box (``"full"``, ``"100%"``, or ``full_width=True``),
    * ``("px", val, None)`` for a positive numeric pixel width, or
    * ``("css", None, css_len)`` for a safe CSS length/percentage (e.g. ``"80%"``, ``"900px"``).
    """
    if not isinstance(full_width, bool):
        raise TypeError("full_width must be a bool")
    if full_width:
        if width is not None and not (isinstance(width, str) and width.strip().lower() in ("full", "100%")):
            raise ValueError("do not pass both width and full_width=True")
        return ("full", None, None)
    if width is None:
        return ("auto", None, None)
    if isinstance(width, bool):
        raise TypeError(f"{param_name} must be 'full', '100%', 'auto', None, a positive number, or a CSS width string")
    if isinstance(width, (int, float)):
        val = float(width)
        if not (val > 0):
            raise ValueError(f"numeric {param_name} must be positive, got {width!r}")
        return ("px", val, None)
    if isinstance(width, str):
        s = width.strip()
        low = s.lower()
        if low == "auto":
            return ("auto", None, None)
        if low in ("full", "100%"):
            return ("full", None, None)
        if low.endswith("px"):
            try:
                px_val = float(low[:-2].strip())
                if px_val <= 0:
                    raise ValueError(f"{param_name} must be positive, got {width!r}")
                return ("px", px_val, None)
            except ValueError as exc:
                if "must be positive" in str(exc):
                    raise
        if not s or any(ch in s for ch in ";{}<>\"'\r\n"):
            raise ValueError(f"invalid {param_name} CSS value {width!r}")
        return ("css", None, s)
    raise TypeError(f"{param_name} must be 'full', '100%', 'auto', None, a positive number, or a CSS width string")


def _normalize_block_align(value: str | None, param_name: str = "align") -> BlockAlign:
    """Validate and normalize a horizontal block alignment (``'left'``, ``'center'`` or ``'right'``)."""
    if not isinstance(value, str):
        raise TypeError(f"{param_name} must be 'left', 'center' or 'right'")
    low = value.strip().lower()
    if low == "centre":
        low = "center"
    if low not in ("left", "center", "right"):
        raise ValueError(f"{param_name} must be 'left', 'center' or 'right', got {value!r}")
    return low  # type: ignore[return-value]


def _normalize_report_max_width(max_width: _ReportMaxWidth) -> str:
    """Validate and normalize ``HtmlReport(..., max_width=...)`` into ``'auto'`` or a CSS ``max-width`` value."""
    if max_width is None:
        return "none"
    if isinstance(max_width, bool):
        raise TypeError("max_width must be 'auto', 'wide', 'full', None, a pixel number, or a CSS length string")
    if isinstance(max_width, (int, float)):
        val = float(max_width)
        if val < 320:
            raise ValueError("numeric max_width must be at least 320 (pixels)")
        return f"{val:g}px"
    if isinstance(max_width, str):
        s = max_width.strip()
        low = s.lower()
        if low == "auto":
            return "auto"
        if low == "wide":
            return "1680px"
        if low in ("full", "none"):
            return "none"
        if not s or any(ch in s for ch in ";{}<>\"'\r\n"):
            raise ValueError(f"invalid max_width CSS value {max_width!r}")
        return s
    raise TypeError("max_width must be 'auto', 'wide', 'full', None, a pixel number, or a CSS length string")


_CSS = """
:root { --sf-font: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; --fg:#1f2937; --heading:#1f2937; --muted:#6b7280; --line:#e5e7eb; --ctrl-line:#cbd5e1; --ctrl-hover:#94a3b8; --hover-bg:#f1f5f9; --accent:#2563eb; --accent-soft:#eff6ff; --accent-border:#bfdbfe; --accent-ring:rgba(37,99,235,.15); --accent-pulse:rgba(37,99,235,.45); --ref-line:rgba(37,99,235,.35); --bg:#f8fafc; --card:#ffffff; --act-bg:rgba(255,255,255,.94); --act-hover:#ffffff; --sf-pad-x: clamp(18px, 3.6vw, 48px); }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; font-family: var(--sf-font); color: var(--fg); background: var(--bg); }
.sf-shell { width: 100%; max-width: var(--sf-max-w, 1400px); margin: 0 auto; padding: 0 var(--sf-pad-x); }
header { padding: 24px 0 10px; }
h1 { margin: 0 0 4px; font-size: 1.6rem; font-weight: 650; color: var(--heading); }
.sf-desc { margin: 4px 0 0; max-width: 100%; color: var(--muted); white-space: pre-line; line-height: 1.5; }
.sf-view > .sf-desc { margin: 2px 0 18px; }
.sf-tabbar { display: flex; align-items: center; gap: 6px; padding: 8px 0 0; border-bottom: 1px solid var(--line); }
.sf-tabs { flex: 1; min-width: 0; display: flex; flex-wrap: nowrap; gap: 4px; overflow-x: auto; scrollbar-width: none; margin-bottom: -1px; }
.sf-tabs::-webkit-scrollbar { display: none; }
.sf-tabs button { flex-shrink: 0; white-space: nowrap; font: inherit; padding: 8px 16px; border: 1px solid transparent; border-bottom-color: var(--line); border-radius: 8px 8px 0 0; background: none; color: var(--muted); cursor: pointer; }
.sf-tabs button:hover { color: var(--fg); }
.sf-tabs button[aria-selected="true"] { color: var(--accent); background: var(--bg); border-color: var(--line); border-bottom-color: var(--bg); font-weight: 600; }
.sf-tab-arrow { flex-shrink: 0; font: inherit; width: 28px; height: 30px; margin-bottom: 4px; border: 1px solid var(--ctrl-line); border-radius: 6px; background: var(--card); color: var(--fg); cursor: pointer; display: inline-flex; align-items: center; justify-content: center; }
.sf-tab-arrow:hover:not(:disabled) { border-color: var(--ctrl-hover); }
.sf-tab-arrow:disabled { color: var(--ctrl-line); cursor: default; }
.sf-tab-jump { flex-shrink: 0; font: inherit; font-size: .86rem; height: 30px; margin-bottom: 4px; padding: 0 8px; max-width: 14rem; border: 1px solid var(--ctrl-line); border-radius: 6px; background: var(--card); color: var(--fg); cursor: pointer; }
main { padding: 18px 0 32px; }
.sf-layout { display: flex; align-items: flex-start; gap: 28px; min-width: 0; }
.sf-content { flex: 1; min-width: 0; }
.sf-toc {
  position: sticky; top: 16px; flex: 0 0 236px; width: 236px;
  max-height: calc(100vh - 32px); overflow-y: auto;
  margin: 18px 0 24px 0; padding: 12px 10px 14px;
  background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  font-size: .85rem; line-height: 1.38; scrollbar-width: thin;
}
.sf-toc-hdr { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 0 6px 8px; margin-bottom: 6px; border-bottom: 1px solid var(--line); }
.sf-toc-ttl { font-size: .75rem; font-weight: 700; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); }
.sf-toc-close { font: inherit; font-size: .78rem; border: none; background: none; color: var(--muted); cursor: pointer; padding: 2px 5px; border-radius: 4px; line-height: 1; }
.sf-toc-close:hover { color: var(--fg); background: var(--hover-bg); }
.sf-toc-open { font: inherit; font-size: .8rem; font-weight: 550; margin: 16px 0 0; padding: 4px 11px; border: 1px solid var(--ctrl-line); border-radius: 6px; background: var(--card); color: var(--fg); cursor: pointer; }
.sf-toc-open:hover { border-color: var(--ctrl-hover); }
.sf-toc-tab { font-size: .73rem; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin: 10px 6px 4px; }
.sf-toc-tab:first-child { margin-top: 2px; }
.sf-toc-list { display: flex; flex-direction: column; gap: 1px; }
.sf-toc-a {
  display: flex; align-items: baseline; gap: 6px; padding: 5px 8px; border-radius: 6px;
  border-left: 2px solid transparent; color: var(--muted); text-decoration: none;
  transition: background .12s, color .12s, border-color .12s;
}
.sf-toc-a:hover { color: var(--fg); background: var(--hover-bg); }
.sf-toc-a.sf-toc-l2 { padding-left: 20px; font-size: .82rem; }
.sf-toc-a.sf-toc-l3 { padding-left: 32px; font-size: .79rem; }
.sf-toc-a.sf-toc-active { color: var(--accent); background: var(--accent-soft); border-left-color: var(--accent); font-weight: 600; }
.sf-toc-num { color: var(--accent); font-variant-numeric: tabular-nums; flex-shrink: 0; font-size: .8em; font-weight: 600; }
@media (max-width: 900px) {
  .sf-layout { flex-direction: column; align-items: stretch; gap: 0; }
  .sf-toc { position: static; flex: none; width: auto; max-height: 240px; margin: 14px 0 0; }
}
.sf-controls { display: flex; flex-wrap: wrap; gap: 15px 20px; align-items: flex-end; margin-bottom: 16px; }
.sf-control { display: flex; flex-direction: column; gap: 5px; max-width: 100%; }
.sf-control label { font-size: .8rem; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: .03em; }
.sf-toc-ttl .katex, .sf-toc-tab .katex, .sf-control label .katex { text-transform: none; letter-spacing: normal; }
.sf-picker { display: flex; }
.sf-picker select { font: inherit; padding: 6px 10px; min-width: 9rem; max-width: 22rem; border: 1px solid var(--ctrl-line); border-radius: 0; background: var(--card); color: var(--fg); }
.sf-picker button { font: inherit; width: 2rem; border: 1px solid var(--ctrl-line); background: var(--card); color: var(--fg); cursor: pointer; }
.sf-picker button:first-child { border-radius: 6px 0 0 6px; border-right: none; }
.sf-picker button:last-child { border-radius: 0 6px 6px 0; border-left: none; }
.sf-picker button:disabled { color: var(--ctrl-line); cursor: default; }
.sf-label-row { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; }
.sf-val { font-size: .82rem; font-weight: 650; color: var(--accent); font-variant-numeric: tabular-nums; background: var(--accent-soft); border: 1px solid var(--accent-border); border-radius: 5px; padding: 0 6px; line-height: 1.35; }
.sf-slider { display: flex; align-items: center; height: 33px; max-width: 100%; background: var(--card); border: 1px solid var(--ctrl-line); border-radius: 6px; }
.sf-slider input[type="range"] { width: 10.5rem; max-width: calc(100vw - 8rem); margin: 0 9px; accent-color: var(--accent); cursor: pointer; }
.sf-slider input[type="range"]:disabled { cursor: default; opacity: .45; }
.sf-slider button { font: inherit; width: 2rem; height: 100%; border: none; background: transparent; color: var(--fg); cursor: pointer; }
.sf-slider button:first-child { border-right: 1px solid var(--ctrl-line); border-radius: 5px 0 0 5px; }
.sf-slider button:last-child { border-left: 1px solid var(--ctrl-line); border-radius: 0 5px 5px 0; }
.sf-slider button:hover:not(:disabled) { background: var(--hover-bg); }
.sf-slider button:disabled { color: var(--ctrl-line); cursor: default; }
.sf-status { color: var(--muted); font-size: .9rem; margin: 0 0 10px; }
.sf-plots { display: grid; gap: 16px; grid-template-columns: repeat(auto-fill, minmax(min(100%, var(--sf-w)), 1fr)); }
.sf-plots.sf-single { grid-template-columns: minmax(0, min(100%, calc(var(--sf-w) + 18px))); }
.sf-plot { position: relative; margin: 0; padding: 8px; background: var(--card); border: 1px solid var(--line); border-radius: 10px; }
.sf-plot > svg, .sf-svg-stage > svg { display: block; width: 100%; height: auto; }
.sf-actions { position: absolute; top: 8px; right: 8px; display: flex; gap: 4px; opacity: 0; transition: opacity .15s; z-index: 2; }
.sf-plot:hover .sf-actions, .sf-actions:focus-within { opacity: 1; }
.sf-act, .sf-plot .sf-dl { font: inherit; font-size: .74rem; padding: 3px 7px; border: 1px solid var(--line); border-radius: 6px; background: var(--act-bg); color: var(--muted); cursor: pointer; box-shadow: 0 1px 3px rgba(0,0,0,.06); white-space: nowrap; }
.sf-act:hover, .sf-plot .sf-dl:hover { color: var(--fg); border-color: var(--ctrl-line); background: var(--act-hover); }
.sf-empty { color: var(--muted); padding: 40px 0; }
.sf-sec-h1 { margin: 26px 0 10px; padding-bottom: 6px; font-size: 1.32rem; font-weight: 650; border-bottom: 1px solid var(--line); color: var(--heading); }
.sf-sec-h2 { margin: 20px 0 8px; font-size: 1.12rem; font-weight: 630; color: var(--heading); }
.sf-sec-h3 { margin: 16px 0 6px; font-size: .98rem; font-weight: 620; color: var(--heading); }
.sf-view > .sf-sec-h1:first-child, .sf-view > .sf-sec-h2:first-child { margin-top: 4px; }
.sf-sec-num { color: var(--accent); margin-right: .45em; font-variant-numeric: tabular-nums; }
.sf-prose { width: 100%; max-width: 100%; line-height: 1.64; margin: 10px 0 14px; color: var(--fg); }
.sf-prose p { margin: 0 0 10px; max-width: 100%; white-space: pre-line; }
.sf-prose p:last-child { margin: 0; }
code.sf-code { font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace; font-size: .875em; padding: .12em .38em; border-radius: 5px; background: var(--hover-bg); border: 1px solid var(--line); color: var(--fg); word-break: break-word; }
h1 code.sf-code, .sf-sec-h1 code.sf-code, .sf-sec-h2 code.sf-code, .sf-sec-h3 code.sf-code { font-size: .86em; font-weight: 600; }
.sf-toc-a code.sf-code { font-size: .85em; padding: .06em .28em; }
.sf-math-disp { display: block; text-align: center; margin: .65em 0; overflow-x: auto; overflow-y: hidden; }
.sf-eq-block { width: 100%; max-width: 100%; margin: 16px 0 20px; padding: 12px 18px; background: var(--card); border: 1px solid var(--line); border-radius: 10px; }
.sf-eq-row { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.sf-eq-body { flex: 1; min-width: 0; text-align: center; overflow-x: auto; overflow-y: hidden; display: flex; flex-direction: column; gap: 8px; }
.sf-eq-body .katex-display { margin: .25em 0; }
.sf-eq-num { flex: 0 0 auto; font-weight: 600; color: var(--muted); font-variant-numeric: tabular-nums; user-select: none; }
.sf-eq-cap { margin: 8px 4px 0; font-size: .86rem; line-height: 1.45; color: var(--muted); text-align: center; }
.sf-kpis {
  display: grid; gap: 14px; margin: 14px 0 20px;
  grid-template-columns: repeat(var(--sf-kpi-cols, auto-fit), minmax(0, 1fr));
}
.sf-kpi {
  background: var(--card); border: 1px solid var(--line);
  border-top: 3px solid var(--sf-kpi-accent, var(--accent));
  border-radius: 10px; padding: 14px 18px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, .04);
  display: flex; flex-direction: column; justify-content: flex-start; min-width: 0;
}
.sf-kpi-val {
  font-size: 1.52rem; font-weight: 700; line-height: 1.18; color: var(--fg);
  font-variant-numeric: tabular-nums; word-break: break-word;
}
.sf-kpi-lbl {
  margin-top: 5px; font-size: .78rem; font-weight: 650; color: var(--muted);
  text-transform: uppercase; letter-spacing: .035em; line-height: 1.3;
}
.sf-kpi-sub {
  margin-top: 4px; font-size: .78rem; line-height: 1.32;
  color: var(--sf-kpi-sub, var(--muted)); font-variant-numeric: tabular-nums;
}
@media (max-width: 960px) {
  .sf-kpis:not([data-sf-kcols]) { grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)) !important; }
}
@media (max-width: 640px) {
  .sf-kpis { grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)) !important; }
}
.sf-ref { color: var(--accent); text-decoration: none; font-weight: 550; border-bottom: 1px solid var(--ref-line); }
.sf-ref:hover { border-bottom-color: var(--accent); }
.sf-cite-grp { white-space: nowrap; font-variant-numeric: tabular-nums; }
svg .sf-cite { cursor: pointer; fill: var(--accent); text-decoration: underline; text-decoration-thickness: 1px; text-underline-offset: 2px; }
.sf-bib { list-style: none; margin: 12px 0 22px; padding: 0; width: 100%; max-width: 100%; display: flex; flex-direction: column; gap: 10px; }
.sf-bib-item { display: flex; align-items: baseline; gap: 12px; padding: 4px 8px; margin: 0 -8px; border-radius: 6px; line-height: 1.55; color: var(--fg); }
.sf-bib-num { flex: 0 0 auto; min-width: 2.3rem; text-align: right; font-weight: 650; color: var(--accent); font-variant-numeric: tabular-nums; user-select: none; }
.sf-bib-body { flex: 1; min-width: 0; max-width: 100%; word-break: break-word; }
.sf-bib-url { display: inline-flex; align-items: center; gap: 3px; margin-left: 8px; font-size: .86em; color: var(--accent); text-decoration: none; border-bottom: 1px solid var(--ref-line); word-break: break-all; }
.sf-bib-url:hover { border-bottom-color: var(--accent); }
.sf-doc-fig { width: min(100%, calc(var(--sf-w, 640px) + 18px)); max-width: 100%; margin: 14px auto 18px 0; }
.sf-doc-fig.sf-fig-full { width: 100%; }
.sf-doc-fig.sf-align-center { margin-left: auto; margin-right: auto; }
.sf-doc-fig.sf-align-right { margin-left: auto; margin-right: 0; }
.sf-svg-stage { position: relative; }
.sf-fig-cap, .sf-tbl-cap { margin: 8px 4px 2px; font-size: .88rem; line-height: 1.45; color: var(--muted); text-align: center; }
.sf-tbl-cap { margin: 0 4px 6px; text-align: left; }
.sf-table-block .sf-tbl-cap:last-child { margin: 8px 4px 0; }
.sf-cap-num { color: var(--fg); font-weight: 650; }
.sf-df-block { --sf-df-w: 640px; margin: 14px 0 20px; }
.sf-df-block.sf-fig-full > .sf-plots.sf-single { grid-template-columns: minmax(0, 1fr); }
.sf-df-block.sf-fig-full > .sf-fig-cap { max-width: 100%; }
.sf-df-block.sf-align-center > .sf-controls { justify-content: center; }
.sf-df-block.sf-align-right > .sf-controls { justify-content: flex-end; }
.sf-df-block.sf-align-center > .sf-status { text-align: center; }
.sf-df-block.sf-align-right > .sf-status { text-align: right; }
.sf-df-block.sf-align-center > .sf-plots.sf-single { justify-content: center; }
.sf-df-block.sf-align-right > .sf-plots.sf-single { justify-content: end; }
.sf-df-block > .sf-fig-cap { max-width: min(100%, calc(var(--sf-df-w, 640px) + 18px)); }
.sf-df-block.sf-align-center > .sf-fig-cap { margin-left: auto; margin-right: auto; }
.sf-df-block.sf-align-right > .sf-fig-cap { margin-left: auto; margin-right: 0; }
.sf-table-block { margin: 14px 0 20px; width: fit-content; max-width: 100%; display: flex; flex-direction: column; }
.sf-table-block.sf-align-center { margin-left: auto; margin-right: auto; align-items: center; }
.sf-table-block.sf-align-center > .sf-tbl-cap { text-align: center; }
.sf-table-block.sf-align-right { margin-left: auto; margin-right: 0; align-items: flex-end; }
.sf-table-block.sf-align-right > .sf-tbl-cap { text-align: right; }
.sf-table-block > .sf-tbl-cap { width: 0; min-width: 100%; }
.sf-tbl-box { position: relative; display: inline-flex; flex-direction: column; max-width: 100%; }
.sf-tbl-tools { display: flex; align-items: center; justify-content: flex-end; gap: 8px; margin-bottom: 5px; min-height: 25px; }
.sf-tbl-tools-open { justify-content: space-between; }
.sf-tbl-tools:not(.sf-tbl-tools-open) { position: absolute; top: -13px; right: 6px; margin: 0; min-height: 0; z-index: 3; pointer-events: none; }
.sf-tbl-tools:not(.sf-tbl-tools-open) .sf-tbl-acts { opacity: 0; pointer-events: auto; background: var(--act-bg); padding: 2px; border-radius: 7px; box-shadow: 0 2px 6px rgba(15,23,42,.08); transition: opacity .15s; }
.sf-table-block:hover .sf-tbl-acts, .sf-tbl-tools:focus-within .sf-tbl-acts { opacity: 1; }
.sf-tbl-acts { display: inline-flex; gap: 4px; margin-left: auto; }
.sf-tbl-search { font: inherit; font-size: .82rem; padding: 3px 9px; width: 12.5rem; max-width: 55vw; border: 1px solid var(--ctrl-line); border-radius: 6px; background: var(--card); color: var(--fg); }
.sf-tbl-search:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-ring); }
.sf-tbl-count { font-size: .76rem; color: var(--muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
.sf-table-wrap { display: inline-block; max-width: 100%; overflow-x: auto; background: var(--sf-tr-bg, var(--card)); }
.sf-table { border-collapse: separate; border-spacing: 0; font-family: var(--sf-tfont, inherit); font-size: var(--sf-tf-size, 14px); line-height: var(--sf-tlh, 1.25); color: var(--sf-tr-fg, var(--fg)); font-variant-numeric: tabular-nums; min-width: 240px; }
.sf-table thead th { position: sticky; top: 0; z-index: 2; background: var(--sf-th-bg, #f1f5f9); color: var(--sf-th-fg, #0f172a); font-size: var(--sf-th-size, 14px); font-weight: var(--sf-th-wt, 700); padding: var(--sf-tpad-y, 7px) var(--sf-tpad-x, 12px); white-space: nowrap; user-select: none; }
.sf-table[data-sf-sortable="1"] thead th { cursor: pointer; }
.sf-table[data-sf-sortable="1"] thead th:hover { filter: brightness(0.97); }
.sf-table[data-sf-sortable="1"] thead th[aria-sort="ascending"]::after { content: " \25b2"; font-size: .72em; opacity: .75; }
.sf-table[data-sf-sortable="1"] thead th[aria-sort="descending"]::after { content: " \25bc"; font-size: .72em; opacity: .75; }
.sf-table tbody tr { background: var(--sf-tr-bg, var(--card)); }
.sf-table tbody tr:nth-child(even) { background: var(--sf-tr-alt, #f8fafc); }
.sf-table tbody td { padding: var(--sf-tpad-y, 7px) var(--sf-tpad-x, 12px); white-space: pre-line; }
@keyframes sfRefPulse { 0% { box-shadow: 0 0 0 3px var(--accent-pulse); } 100% { box-shadow: 0 0 0 0 rgba(0,0,0,0); } }
.sf-ref-flash { border-radius: 8px; animation: sfRefPulse 1.3s ease-out; }
footer { padding: 0 0 24px; color: var(--muted); font-size: .75rem; }
@media print {
  html, body { background: var(--bg); -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .sf-shell { max-width: 100% !important; padding: 0 12px !important; }
  .sf-toc, .sf-toc-open, .sf-actions, .sf-tbl-tools, .sf-tab-arrow, .sf-tab-jump, .sf-picker > button, .sf-slider > button { display: none !important; }
  .sf-table-wrap { max-height: none !important; overflow: visible !important; }
  .sf-table thead th { position: static !important; }
  .sf-kpis, .sf-eq-block, .sf-doc-fig, .sf-df-block, .sf-table-block, .sf-bib-item { break-inside: avoid; page-break-inside: avoid; }
  .sf-sec-h1, .sf-sec-h2, .sf-sec-h3 { break-after: avoid; page-break-after: avoid; }
}
"""

_JS = r"""
(function () {
  "use strict";
  var SF = window.__sf;
  var DATA = SF.data;
  var main = document.getElementById("sf-main");
  var tabbar = document.getElementById("sf-tabbar");
  var nav = document.getElementById("sf-tabs");
  var tabLeft = document.getElementById("sf-tab-left");
  var tabRight = document.getElementById("sf-tab-right");
  var tabJump = document.getElementById("sf-tab-jump");
  var tocAside = document.getElementById("sf-toc");
  var tocTitleEl = document.getElementById("sf-toc-ttl");
  var tocList = document.getElementById("sf-toc-list");
  var tocClose = document.getElementById("sf-toc-close");
  var tocOpen = document.getElementById("sf-toc-open");
  var views = [], tabButtons = [], active = 0, hashTimer = null;
  var tocCollapsed = false, tocLinks = [], spyRaf = 0;
  if (tocTitleEl && DATA.tocTitle) SF.setRichText(tocTitleEl, DATA.tocTitle);
  if (tocOpen && DATA.tocTitle) SF.setRichText(tocOpen, "\u2630 " + DATA.tocTitle);

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function prefixMatches(panel, sel, depth) {
    for (var i = 0; i < depth; i++) if (panel.k[i] !== sel[i]) return false;
    return true;
  }
  function optionsAt(tab, sel, level) {
    var seen = new Set(), out = [];
    tab.panels.forEach(function (p) {
      if (prefixMatches(p, sel, level) && !seen.has(p.k[level])) { seen.add(p.k[level]); out.push(p.k[level]); }
    });
    return out;
  }
  function panelBaseName(tab, panel) {
    return [tab.name].concat(panel.k).join("_").replace(/[^\w.-]+/g, "_").replace(/^_+|_+$/g, "") || "plot";
  }
  function panelTitle(tab, panel) {
    return panel.k.length ? (tab.name + " \u00b7 " + panel.k.join(" \u00b7 ")) : tab.name;
  }

  function pickFallback(opts, prev) {
    if (!opts.length) return undefined;
    if (prev !== undefined && prev !== null) {
      var target = Number(prev);
      if (!isNaN(target)) {
        var best = opts[0], bestDist = Infinity;
        for (var i = 0; i < opts.length; i++) {
          var v = Number(opts[i]);
          if (!isNaN(v) && Math.abs(v - target) < bestDist) { bestDist = Math.abs(v - target); best = opts[i]; }
        }
        if (bestDist < Infinity) return best;
      }
    }
    return opts[0];
  }

  function attachPlotActions(fig, svgHost, svg, ttl, base) {
    var bar = el("div", "sf-actions");
    var exp = el("button", "sf-act", "\u2922"); exp.type = "button"; exp.title = "Expand & zoom (or double-click plot)";
    exp.addEventListener("click", function () { SF.openLightbox(svg, ttl, null, base); });
    var cpPng = el("button", "sf-act", "\u29c9 PNG"); cpPng.type = "button"; cpPng.title = "Copy plot as high-DPI PNG";
    cpPng.addEventListener("click", function () { SF.copyPng(svg, base, cpPng); });
    var dlPng = el("button", "sf-act", "\u2913 PNG"); dlPng.type = "button"; dlPng.title = "Download plot as PNG";
    dlPng.addEventListener("click", function () { SF.downloadPng(svg, base, dlPng); });
    var dl = el("button", "sf-act sf-dl", "\u2913 SVG"); dl.type = "button"; dl.title = "Download plot as SVG";
    dl.addEventListener("click", function () { SF.downloadSvg(svg, base); });
    bar.append(exp, cpPng, dlPng, dl);
    svgHost.appendChild(bar);
    svgHost.addEventListener("dblclick", function (e) {
      if (e.target && e.target.closest && (e.target.closest(".sf-actions") || e.target.closest(".sf-leg-hit"))) return;
      var svgEl = svgHost.querySelector("svg");
      var focus = svgEl ? SF.focusBoxFromEvent(svgEl, e) : null;
      SF.openLightbox(svg, ttl, focus, base);
    });
  }

  function mountExplorer(host, spec, idPrefix, syncUrl) {
    var controls = el("div", "sf-controls"), widgets = [];
    var sliderSet = new Set(spec.sliders || []);
    var explorer = { tab: spec, widgets: widgets, status: null, plots: null, sel: [], syncUrl: syncUrl };
    (spec.keys || []).slice(0, spec.dropdowns || 0).forEach(function (key, level) {
      var isSlider = sliderSet.has(key);
      var dispKey = (spec.keyLabels && spec.keyLabels[level]) || key;
      var plainKey = (spec.keyPlainLabels && spec.keyPlainLabels[level]) || dispKey;
      var box = el("div", isSlider ? "sf-control sf-control-slider" : "sf-control"), id = idPrefix + "-" + level;
      var label = el("label"); label.htmlFor = id; SF.setRichText(label, dispKey);
      var prev = el("button", null, "\u2039"), next = el("button", null, "\u203a");
      prev.type = next.type = "button"; prev.title = "Previous " + plainKey; next.title = "Next " + plainKey;

      if (isSlider) {
        var topRow = el("div", "sf-label-row"), valOut = el("output", "sf-val", "");
        valOut.htmlFor = id;
        topRow.append(label, valOut);
        var wrap = el("div", "sf-slider"), range = el("input");
        range.type = "range"; range.id = id; range.min = "0"; range.max = "0"; range.step = "1"; range.value = "0";
        var w = { kind: "slider", input: range, val: valOut, prev: prev, next: next, opts: [] };
        range.addEventListener("input", function () {
          var idx = parseInt(range.value, 10) || 0;
          if (w.opts[idx] !== undefined) { explorer.sel[level] = w.opts[idx]; refresh(explorer, level + 1, true); }
        });
        range.addEventListener("change", function () { if (explorer.syncUrl) flushHash(); });
        [[prev, -1], [next, 1]].forEach(function (pair) {
          pair[0].addEventListener("click", function () {
            var i = (parseInt(range.value, 10) || 0) + pair[1];
            if (i >= 0 && i < w.opts.length) {
              range.value = String(i); explorer.sel[level] = w.opts[i]; refresh(explorer, level + 1, false);
            }
          });
        });
        wrap.append(prev, range, next); box.append(topRow, wrap); controls.appendChild(box);
        widgets.push(w);
      } else {
        var picker = el("div", "sf-picker"), select = el("select");
        select.id = id;
        var wSel = { kind: "select", input: select, prev: prev, next: next, opts: [] };
        select.addEventListener("change", function () { explorer.sel[level] = select.value; refresh(explorer, level + 1, false); });
        [[prev, -1], [next, 1]].forEach(function (pair) {
          pair[0].addEventListener("click", function () {
            var i = select.selectedIndex + pair[1];
            if (i >= 0 && i < select.options.length) { select.selectedIndex = i; select.dispatchEvent(new Event("change")); }
          });
        });
        picker.append(prev, select, next); box.append(label, picker); controls.appendChild(box);
        widgets.push(wSel);
      }
    });
    if (widgets.length) host.appendChild(controls);
    var status = el("p", "sf-status"), plots = el("div", "sf-plots");
    var plotWStr = (spec.plotWidth || 640) + "px";
    plots.style.setProperty("--sf-w", plotWStr);
    host.style.setProperty("--sf-df-w", plotWStr);
    if (spec.columns) plots.style.gridTemplateColumns = "repeat(" + spec.columns + ", minmax(0, 1fr))";
    host.append(status, plots);
    if (spec.caption_html) {
      var cap = el("p", "sf-fig-cap");
      cap.innerHTML = spec.caption_html;
      host.appendChild(cap);
    }
    explorer.status = status;
    explorer.plots = plots;
    return explorer;
  }

  function buildView(tab, index) {
    var section = el("section", "sf-view");
    section.id = "sf-view-" + index;
    section.setAttribute("role", "tabpanel");
    if (tab.description_html) {
      var descP = el("p", "sf-desc");
      descP.innerHTML = tab.description_html;
      section.appendChild(descP);
    } else if (tab.description) {
      section.appendChild(el("p", "sf-desc", tab.description));
    }
    var primary = null, Hydrators = [];
    if (tab.panels && tab.panels.length) {
      var primaryHost = section;
      var tAlignCls = (tab.align === "center" || tab.align === "right") ? (" sf-align-" + tab.align) : "";
      if (tab.id || tab.caption_html || tAlignCls) {
        primaryHost = el("div", "sf-df-block" + tAlignCls);
        if (tab.id) primaryHost.id = tab.id;
        section.appendChild(primaryHost);
      }
      primary = mountExplorer(primaryHost, tab, "sf-" + index, true);
      Hydrators.push(function () { refresh(primary, 0, false); });
    }
    (tab.blocks || []).forEach(function (blk, bIdx) {
      if (blk.type === "section") {
        var tag = blk.level === 1 ? "h2" : (blk.level === 2 ? "h3" : "h4");
        var h = el(tag, "sf-sec-h" + blk.level);
        if (blk.id) h.id = blk.id;
        if (blk.num) h.appendChild(el("span", "sf-sec-num", blk.num));
        var span = document.createElement("span");
        span.innerHTML = blk.title_html;
        h.appendChild(span);
        section.appendChild(h);
      } else if (blk.type === "text") {
        var div = el("div", "sf-prose");
        div.innerHTML = blk.html;
        section.appendChild(div);
      } else if (blk.type === "kpis") {
        var kpiHolder = document.createElement("div");
        kpiHolder.innerHTML = blk.html;
        if (kpiHolder.firstElementChild) section.appendChild(kpiHolder.firstElementChild);
      } else if (blk.type === "equation") {
        var eqHolder = document.createElement("div");
        eqHolder.innerHTML = blk.html;
        if (eqHolder.firstElementChild) section.appendChild(eqHolder.firstElementChild);
      } else if (blk.type === "references") {
        var bibHolder = document.createElement("div");
        bibHolder.innerHTML = blk.html;
        if (bibHolder.firstElementChild) section.appendChild(bibHolder.firstElementChild);
      } else if (blk.type === "html_table") {
        var holder = document.createElement("div");
        section.appendChild(holder);
        Hydrators.push(function () {
          SF.withSvgs([blk], function (chunks) {
            holder.innerHTML = chunks[0];
            var tblRoot = holder.firstElementChild;
            if (tblRoot) {
              holder.replaceWith(tblRoot);
              SF.renderMath(tblRoot);
            }
          });
        });
      } else if (blk.type === "svg") {
        var fAlignCls = (blk.align === "center" || blk.align === "right") ? (" sf-align-" + blk.align) : "";
        var fFullCls = blk.full_width ? " sf-fig-full" : "";
        var fig = el("figure", "sf-plot sf-doc-fig" + fFullCls + fAlignCls);
        if (blk.id) fig.id = blk.id;
        if (blk.css_width) fig.style.width = "min(100%, " + blk.css_width + ")";
        else if (!blk.full_width && blk.width) fig.style.setProperty("--sf-w", blk.width + "px");
        var stage = el("div", "sf-svg-stage");
        fig.appendChild(stage);
        if (blk.caption_html) {
          var fc = el("figcaption", "sf-fig-cap");
          fc.innerHTML = blk.caption_html;
          fig.appendChild(fc);
        }
        section.appendChild(fig);
        Hydrators.push(function () {
          SF.withSvgs([blk], function (svgs) {
            var svg = svgs[0];
            stage.innerHTML = svg;
            SF.renderMath(stage);
            var base = (blk.base || "figure").replace(/[^\w.-]+/g, "_") || "figure";
            attachPlotActions(fig, stage, svg, blk.title || DATA.title, base);
          }, function (err) {
            stage.textContent = "Could not load figure: " + (err && err.message || err);
          });
        });
      } else if (blk.type === "df_plots") {
        var dAlignCls = (blk.align === "center" || blk.align === "right") ? (" sf-align-" + blk.align) : "";
        var dFullCls = blk.full_width ? " sf-fig-full" : "";
        var wrap = el("div", "sf-df-block" + dFullCls + dAlignCls);
        if (blk.id) wrap.id = blk.id;
        if (blk.css_width) wrap.style.width = "min(100%, " + blk.css_width + ")";
        section.appendChild(wrap);
        var subExp = mountExplorer(wrap, blk, "sf-" + index + "-b" + bIdx, false);
        Hydrators.push(function () { refresh(subExp, 0, false); });
      }
    });
    main.appendChild(section);
    return {
      tab: tab,
      section: section,
      widgets: primary ? primary.widgets : [],
      status: primary ? primary.status : null,
      plots: primary ? primary.plots : null,
      sel: primary ? primary.sel : [],
      primary: primary,
      hydrators: Hydrators,
      ready: false
    };
  }

  function refresh(view, fromLevel, deferHash) {
    var tab = view.tab, m = tab.dropdowns || 0;
    for (var i = fromLevel; i < m; i++) {
      var opts = optionsAt(tab, view.sel, i), w = view.widgets[i];
      w.opts = opts;
      if (opts.indexOf(view.sel[i]) < 0) {
        view.sel[i] = w.kind === "slider" ? pickFallback(opts, view.sel[i]) : opts[0];
      }
      if (w.kind === "slider") {
        var idx = Math.max(0, opts.indexOf(view.sel[i]));
        w.input.max = String(Math.max(0, opts.length - 1));
        w.input.value = String(idx);
        w.input.disabled = opts.length <= 1;
        SF.setRichText(w.val, opts.length ? view.sel[i] : "");
        w.input.title = opts.length > 1 ? (opts[0] + " \u2026 " + opts[opts.length - 1] + " (" + opts.length + " values)") : (opts[0] || "");
      } else {
        w.input.replaceChildren.apply(w.input, opts.map(function (o) { return new Option(o, o); }));
        w.input.value = view.sel[i];
      }
    }
    view.sel.length = m;
    view.widgets.forEach(function (w, idx) {
      if (w.kind === "slider") SF.setRichText(w.val, w.opts.length ? view.sel[idx] : "");
      var curIdx = w.kind === "slider" ? (parseInt(w.input.value, 10) || 0) : w.input.selectedIndex;
      w.prev.disabled = curIdx <= 0;
      w.next.disabled = curIdx >= w.opts.length - 1;
    });
    var shown = (tab.panels || []).filter(function (p) { return prefixMatches(p, view.sel, m); });
    var token = view.token = (view.token || 0) + 1;
    SF.withSvgs(shown, function (svgs) {
      if (view.token === token) renderPlots(view, shown, svgs);
    }, function (err) {
      if (view.token !== token) return;
      view.plots.replaceChildren(el("p", "sf-empty", "Could not load plots: " + (err && err.message || err)));
    });
    view.status.textContent = m < (tab.keys || []).length ? shown.length + (shown.length === 1 ? " plot" : " plots") : "";
    view.status.hidden = !view.status.textContent;
    if (view.syncUrl !== false) {
      if (deferHash) {
        clearTimeout(hashTimer);
        hashTimer = setTimeout(writeHash, 120);
      } else {
        flushHash();
      }
    }
  }

  function renderPlots(view, shown, svgs) {
    var tab = view.tab;
    view.plots.replaceChildren();
    view.plots.classList.toggle("sf-single", shown.length === 1 && !tab.columns);
    shown.forEach(function (p, idx) {
      var svg = svgs[idx];
      var fig = el("figure", "sf-plot");
      fig.innerHTML = svg;
      SF.renderMath(fig);
      var base = panelBaseName(tab, p), ttl = panelTitle(tab, p);
      attachPlotActions(fig, fig, svg, ttl, base);
      view.plots.appendChild(fig);
    });
    if (!shown.length) view.plots.appendChild(el("p", "sf-empty", "No plots for this selection."));
  }

  function flushHash() {
    clearTimeout(hashTimer);
    writeHash();
  }

  function writeHash() {
    var view = views[active]; if (!view) return;
    var params = new URLSearchParams();
    if (DATA.tabs.length > 1) params.set("tab", view.tab.name);
    (view.tab.keys || []).slice(0, view.tab.dropdowns || 0).forEach(function (k, i) {
      if (view.sel[i] !== undefined) params.set(k, view.sel[i]);
    });
    var hash = params.toString();
    try { history.replaceState(null, "", hash ? "#" + hash : location.pathname + location.search); }
    catch (e) { /* some browsers restrict history on file:// pages */ }
  }

  function syncTabOverflow() {
    if (!tabbar || tabbar.hidden) return;
    var over = nav.scrollWidth > nav.clientWidth + 2;
    tabLeft.hidden = tabRight.hidden = !over;
    tabJump.hidden = !over && DATA.tabs.length <= 6;
    if (over) {
      tabLeft.disabled = nav.scrollLeft <= 1;
      tabRight.disabled = nav.scrollLeft + nav.clientWidth >= nav.scrollWidth - 2;
    }
  }

  function tabSections(tab, tIdx) {
    var out = [];
    (tab.blocks || []).forEach(function (blk) {
      if (blk.type === "section" && !blk.no_toc) {
        out.push({ id: blk.id, level: blk.level || 1, num: blk.num || "", title: blk.title || "", toc_html: blk.toc_html || "", tab: tIdx });
      }
    });
    return out;
  }

  function syncToc() {
    if (!tocAside || !tocList) return;
    var mode = DATA.toc;
    if (mode === false) {
      tocAside.hidden = true;
      if (tocOpen) tocOpen.hidden = true;
      tocLinks = [];
      return;
    }
    var groups = [];
    if (mode === true && DATA.tabs.length > 1) {
      DATA.tabs.forEach(function (t, ti) {
        var secs = tabSections(t, ti);
        if (secs.length) groups.push({ tabName: t.name, tabIdx: ti, secs: secs });
      });
    } else if (DATA.tabs[active]) {
      var curSecs = tabSections(DATA.tabs[active], active);
      if (curSecs.length) groups.push({ tabName: null, tabIdx: active, secs: curSecs });
    }
    if (!groups.length) {
      tocAside.hidden = true;
      if (tocOpen) tocOpen.hidden = true;
      tocLinks = [];
      return;
    }
    tocList.replaceChildren();
    tocLinks = [];
    var showTabHdr = groups.length > 1;
    groups.forEach(function (g) {
      if (showTabHdr && g.tabName) {
        var tHdr = el("div", "sf-toc-tab");
        SF.setRichText(tHdr, g.tabName);
        tocList.appendChild(tHdr);
      }
      g.secs.forEach(function (s) {
        var a = el("a", "sf-toc-a sf-toc-l" + s.level);
        a.href = "#" + s.id;
        a.setAttribute("data-sf-tab", String(g.tabIdx));
        if (s.num) a.appendChild(el("span", "sf-toc-num", s.num));
        var tSpan = document.createElement("span");
        if (s.toc_html) tSpan.innerHTML = s.toc_html;
        else tSpan.textContent = s.title;
        a.appendChild(tSpan);
        a.addEventListener("click", function (e) {
          e.preventDefault();
          if (g.tabIdx !== active) activate(g.tabIdx);
          var dest = document.getElementById(s.id);
          if (dest && dest.scrollIntoView) dest.scrollIntoView({ behavior: "smooth", block: "start" });
          setActiveTocId(s.id);
        });
        tocList.appendChild(a);
        tocLinks.push({ id: s.id, tab: g.tabIdx, el: a });
      });
    });
    SF.renderMath(tocList);
    tocAside.hidden = tocCollapsed;
    if (tocOpen) tocOpen.hidden = !tocCollapsed;
    updateScrollSpy();
  }

  function setActiveTocId(secId) {
    tocLinks.forEach(function (item) {
      var on = item.id === secId;
      item.el.classList.toggle("sf-toc-active", on);
    });
  }

  function updateScrollSpy() {
    if (!tocLinks.length || tocCollapsed) return;
    var activeLinks = tocLinks.filter(function (it) { return it.tab === active; });
    if (!activeLinks.length) { setActiveTocId(null); return; }
    var chosen = activeLinks[0].id;
    for (var i = 0; i < activeLinks.length; i++) {
      var hEl = document.getElementById(activeLinks[i].id);
      if (hEl && hEl.getBoundingClientRect().top <= 120) {
        chosen = activeLinks[i].id;
      }
    }
    setActiveTocId(chosen);
  }

  if (tocClose) {
    tocClose.addEventListener("click", function () {
      tocCollapsed = true;
      if (tocAside) tocAside.hidden = true;
      if (tocOpen) tocOpen.hidden = false;
    });
  }
  if (tocOpen) {
    tocOpen.addEventListener("click", function () {
      tocCollapsed = false;
      if (tocAside) tocAside.hidden = false;
      tocOpen.hidden = true;
      updateScrollSpy();
    });
  }
  window.addEventListener("scroll", function () {
    if (spyRaf) return;
    spyRaf = requestAnimationFrame(function () { spyRaf = 0; updateScrollSpy(); });
  }, { passive: true });

  function activate(index) {
    active = index;
    views.forEach(function (v, i) { v.section.hidden = i !== index; });
    tabButtons.forEach(function (b, i) { b.setAttribute("aria-selected", String(i === index)); b.tabIndex = i === index ? 0 : -1; });
    if (tabJump) tabJump.value = String(index);
    var view = views[index];
    if (!view.ready) {
      view.ready = true;
      SF.renderMath(view.section);
      view.hydrators.forEach(function (fn) { fn(); });
      if (!view.primary) writeHash();
    } else {
      writeHash();
    }
    syncToc();
    syncTabOverflow();
    if (tabButtons[index] && tabButtons[index].scrollIntoView) {
      tabButtons[index].scrollIntoView({ block: "nearest", inline: "center" });
    }
    syncTabOverflow();
  }

  DATA.tabs.forEach(function (tab, i) { views.push(buildView(tab, i)); });
  if (DATA.tabs.length > 1) {
    tabbar.hidden = false;
    DATA.tabs.forEach(function (tab, i) {
      var b = el("button");
      SF.setRichText(b, tab.name);
      b.type = "button"; b.setAttribute("role", "tab"); b.setAttribute("aria-controls", "sf-view-" + i);
      b.addEventListener("click", function () { activate(i); });
      b.addEventListener("keydown", function (e) {
        var d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (d) { var j = (i + d + tabButtons.length) % tabButtons.length; activate(j); tabButtons[j].focus(); }
      });
      tabButtons.push(b); nav.appendChild(b);
      tabJump.appendChild(new Option((i + 1) + ". " + (tab.plain_name || tab.name), String(i)));
    });
    [[tabLeft, -1], [tabRight, 1]].forEach(function (pair) {
      pair[0].addEventListener("click", function () {
        nav.scrollBy({ left: pair[1] * Math.max(180, nav.clientWidth * 0.6), behavior: "smooth" });
      });
    });
    nav.addEventListener("scroll", syncTabOverflow, { passive: true });
    nav.addEventListener("wheel", function (e) {
      if (nav.scrollWidth > nav.clientWidth + 2 && Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
        e.preventDefault(); nav.scrollLeft += e.deltaY;
      }
    }, { passive: false });
    tabJump.addEventListener("change", function () { activate(parseInt(tabJump.value, 10) || 0); tabJump.blur(); });
    window.addEventListener("resize", syncTabOverflow);
  }

  // Restore a shared selection from the URL fragment (#tab=..&key=value..).
  var hdrEl = document.querySelector("header");
  if (hdrEl) SF.renderMath(hdrEl);
  var ftrEl = document.querySelector("footer");
  if (ftrEl) SF.renderMath(ftrEl);
  var params = new URLSearchParams(location.hash.slice(1)), start = 0;
  DATA.tabs.forEach(function (tab, i) { if (tab.name === params.get("tab")) start = i; });
  var startView = views[start];
  if (startView) {
    if (startView.primary) {
      var restored = (startView.tab.keys || []).slice(0, startView.tab.dropdowns || 0).map(function (k) { return params.get(k); });
      startView.primary.sel = startView.sel = restored;
    }
    activate(start);
  }

  function extractTableRows(tbl, sep, csvQuote) {
    var lines = [];
    function cellText(c) {
      if (!c.querySelector || !c.querySelector(".katex-mathml")) return c.textContent || "";
      var clone = c.cloneNode(true);
      var mml = clone.querySelectorAll(".katex-mathml");
      for (var i = 0; i < mml.length; i++) mml[i].remove();
      return clone.textContent || "";
    }
    function fmtRow(tr) {
      return Array.prototype.map.call(tr.cells, function (c) {
        var s = cellText(c).replace(/\r?\n/g, " ").trim();
        if (csvQuote && (s.indexOf(",") >= 0 || s.indexOf('"') >= 0 || s.indexOf("\n") >= 0)) {
          return '"' + s.replace(/"/g, '""') + '"';
        }
        return csvQuote ? s : s.replace(/\t/g, " ");
      }).join(sep);
    }
    if (tbl.tHead && tbl.tHead.rows.length) lines.push(fmtRow(tbl.tHead.rows[0]));
    var tb = tbl.tBodies[0];
    if (tb) {
      Array.prototype.forEach.call(tb.rows, function (r) { if (!r.hidden) lines.push(fmtRow(r)); });
    }
    return lines.join("\r\n");
  }

  function flashBtn(btn, msg) {
    var orig = btn._orig || (btn._orig = btn.textContent);
    btn.textContent = msg;
    clearTimeout(btn._tm);
    btn._tm = setTimeout(function () { btn.textContent = orig; }, 1200);
  }

  main.addEventListener("input", function (e) {
    var inp = e.target;
    if (!inp || !inp.classList || !inp.classList.contains("sf-tbl-search")) return;
    var block = inp.closest(".sf-table-block"), tbl = block && block.querySelector("table.sf-table");
    var tb = tbl && tbl.tBodies[0];
    if (!tb) return;
    var q = (inp.value || "").trim().toLowerCase(), shown = 0, tot = tb.rows.length;
    Array.prototype.forEach.call(tb.rows, function (r) {
      var match = !q || (r.textContent || "").toLowerCase().indexOf(q) >= 0;
      r.hidden = !match;
      if (match) shown++;
    });
    var badge = block.querySelector(".sf-tbl-count");
    if (badge) badge.textContent = q ? (shown + " / " + tot + " rows") : (tot + " rows");
  });

  // Clickable cross-references (<a class="sf-ref" href="#sf-..." data-sf-tab="i">),
  // table copy/CSV export buttons, and click-to-sort HTML table headers.
  main.addEventListener("click", function (e) {
    var copyBtn = e.target && e.target.closest && e.target.closest("button.sf-tbl-copy");
    if (copyBtn) {
      var blkC = copyBtn.closest(".sf-table-block"), tblC = blkC && blkC.querySelector("table.sf-table");
      if (tblC && navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(extractTableRows(tblC, "\t", false)).then(function () {
          flashBtn(copyBtn, "\u2713 Copied");
        });
      }
      return;
    }
    var csvBtn = e.target && e.target.closest && e.target.closest("button.sf-tbl-csv");
    if (csvBtn) {
      var blkD = csvBtn.closest(".sf-table-block"), tblD = blkD && blkD.querySelector("table.sf-table");
      if (tblD) {
        var name = ((blkD.getAttribute("data-sf-tname") || "table").replace(/[^\w.-]+/g, "_") || "table") + ".csv";
        var blob = new Blob(["\ufeff" + extractTableRows(tblD, ",", true)], { type: "text/csv;charset=utf-8" });
        var url = URL.createObjectURL(blob), a = document.createElement("a");
        a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
        flashBtn(csvBtn, "\u2713 CSV");
      }
      return;
    }
    var refLink = e.target && e.target.closest && e.target.closest("a.sf-ref, [data-sf-href]");
    if (refLink) {
      var href = refLink.getAttribute("href") || refLink.getAttribute("data-sf-href") || "";
      if (href.charAt(0) === "#") {
        e.preventDefault();
        var tIdx = parseInt(refLink.getAttribute("data-sf-tab"), 10);
        if (!isNaN(tIdx) && tIdx >= 0 && tIdx < views.length && tIdx !== active) activate(tIdx);
        var dest = document.getElementById(href.slice(1));
        if (dest) {
          dest.classList.remove("sf-ref-flash");
          void dest.offsetWidth;
          dest.classList.add("sf-ref-flash");
          if (dest.scrollIntoView) dest.scrollIntoView({ behavior: "smooth", block: "center" });
          setTimeout(function () { dest.classList.remove("sf-ref-flash"); }, 1400);
        }
      }
      return;
    }
    var th = e.target && e.target.closest && e.target.closest('table.sf-table[data-sf-sortable="1"] thead th');
    if (th) {
      var tr = th.parentElement, tbl = th.closest("table"), tbody = tbl && tbl.tBodies[0];
      if (!tr || !tbody) return;
      var colIdx = Array.prototype.indexOf.call(tr.children, th);
      if (colIdx < 0) return;
      var asc = th.getAttribute("aria-sort") !== "ascending";
      Array.prototype.forEach.call(tr.children, function (cell) { cell.removeAttribute("aria-sort"); });
      th.setAttribute("aria-sort", asc ? "ascending" : "descending");
      var rows = Array.prototype.slice.call(tbody.rows);
      rows.sort(function (ra, rb) {
        var ca = ra.cells[colIdx], cb = rb.cells[colIdx];
        var na = ca && ca.getAttribute("data-sf-num"), nb = cb && cb.getAttribute("data-sf-num");
        if (na !== null && nb !== null) return (parseFloat(na) - parseFloat(nb)) * (asc ? 1 : -1);
        if (na !== null) return asc ? -1 : 1;
        if (nb !== null) return asc ? 1 : -1;
        var sa = (ca && (ca.getAttribute("data-sf-str") || ca.textContent) || "").trim();
        var sb = (cb && (cb.getAttribute("data-sf-str") || cb.textContent) || "").trim();
        return sa.localeCompare(sb, undefined, { numeric: true, sensitivity: "base" }) * (asc ? 1 : -1);
      });
      rows.forEach(function (r) { tbody.appendChild(r); });
    }
  });
})();
"""
