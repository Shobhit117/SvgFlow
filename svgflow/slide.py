"""Presentation slide themes (:data:`SLIDE_THEMES`), :class:`SlideStyle`, and composite grid :class:`Slide`."""

from __future__ import annotations

import os
import re
import sys
from typing import Any, Literal, Mapping, Sequence, TypeAlias
from xml.sax.saxutils import escape as xml_escape

from ._palettes import Color, FlowSolver, Number, SvgBackend
from .canvas import Canvas
from .external_figures import ExecutablePaths, tex2svg
from .figure import Figure
from .flow import Flow, FlowStyle
from .images import image_data_uri
from .katex_bundle import (
    approx_math_plain_text,
    format_html_segments,
    has_math_tokens,
    measure_mixed_line_metrics,
    split_math_tokens,
    strip_outer_math_delimiters,
)
from .numbering import BibEntry, CaptionPosition, NumberingMode, RefBook, RefEntry, normalize_numbering_mode
from .plot import PlotStyle
from .tables import (
    TableAlign,
    TableLines,
    TableStyle,
    _compute_column_widths,
    _svg_caption_lines,
    _wrap_cell,
    normalize_table,
    render_svg_table,
    resolve_table_style,
)
from .text_metrics import DEFAULT_FONT, FontInput, FontSpec, get_font, register_font, resolve_font, text_width, wrap_text


def _toc_line_width(text: str, size: float, font: str, bold: bool, enable_math: bool = True) -> float:
    """Measure TOC row text width using exact KaTeX metrics for math tokens when ``enable_math`` is True."""
    if enable_math and has_math_tokens(text):
        return measure_mixed_line_metrics(
            text, size, lambda seg_s: text_width(seg_s, size, font=font, bold=bold)
        )[0]
    return text_width(text, size, font=font, bold=bold)


def _ellipsize_line(text: str, size: float, max_w: float, font: str, bold: bool, *, enable_math: bool = True) -> str:
    """Truncate ``text`` with an ellipsis only when a single line exceeds ``max_w`` (never slicing mid-math)."""
    if _toc_line_width(text, size, font, bold, enable_math) <= max_w:
        return text
    ell = "\u2026"
    if enable_math and has_math_tokens(text):
        segs, _ = split_math_tokens(text)
        built = ""
        for seg in segs:
            tok = (f"$${seg.text}$$" if seg.display else f"${seg.text}$") if seg.is_math else seg.text
            if _toc_line_width(built + tok + ell, size, font, bold, True) <= max_w:
                built += tok
                continue
            if not seg.is_math:
                lo_s, hi_s = 0, len(tok)
                while lo_s < hi_s:
                    mid_s = (lo_s + hi_s + 1) // 2
                    if _toc_line_width((built + tok[:mid_s]).rstrip() + ell, size, font, bold, True) <= max_w:
                        lo_s = mid_s
                    else:
                        hi_s = mid_s - 1
                built = (built + tok[:lo_s]).rstrip()
            break
        return (built.rstrip() + ell) if built.strip() else ell
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if text_width(text[:mid].rstrip() + ell, size, font=font, bold=bold) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo].rstrip() + ell) if lo > 0 else ell

SlideThemeName: TypeAlias = Literal[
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
SlideAspect: TypeAlias = Literal["16:9", "4:3", "16:10"]

# (height, width) pairs matching SvgFlow's Canvas(height, width) convention.
ASPECT_SIZES: dict[str, tuple[int, int]] = {
    "16:9": (720, 1280),
    "4:3": (720, 960),
    "16:10": (800, 1280),
}

SLIDE_THEMES: dict[str, dict[str, Any]] = {
    "default": {},
    "slate": {
        "background": "#f8fafc",
        "title_color": "#0f172a",
        "subtitle_color": "#475569",
        "text_color": "#1e293b",
        "muted_color": "#64748b",
        "accent_color": "#334155",
        "rule_color": "#cbd5e1",
        "card_color": "#ffffff",
        "card_border": "#cbd5e1",
        "plot_palette": "default",
        "flow_theme": "slate",
    },
    "ocean": {
        "background": "#ffffff",
        "title_color": "#0c4a6e",
        "subtitle_color": "#0369a1",
        "text_color": "#0f172a",
        "muted_color": "#64748b",
        "accent_color": "#0284c7",
        "rule_color": "#bae6fd",
        "card_color": "#f0f9ff",
        "card_border": "#bae6fd",
        "plot_palette": "ocean",
        "flow_theme": "ocean",
    },
    "sky": {
        "background": "#f0f9ff",
        "title_color": "#0c4a6e",
        "subtitle_color": "#0369a1",
        "text_color": "#0f172a",
        "muted_color": "#475569",
        "accent_color": "#0284c7",
        "rule_color": "#bae6fd",
        "card_color": "#ffffff",
        "card_border": "#bae6fd",
        "plot_palette": "ocean",
        "plot_overrides": {
            "ink_color": "#0f172a",
            "grid_color": "#cfe4f2",
            "legend_bg": "#ffffff",
            "legend_border": "#bae6fd",
        },
        "flow_theme": "sky",
    },
    "forest": {
        "background": "#ffffff",
        "title_color": "#14532d",
        "subtitle_color": "#166534",
        "text_color": "#1c2a1e",
        "muted_color": "#52665a",
        "accent_color": "#15803d",
        "rule_color": "#bbf7d0",
        "card_color": "#f0fdf4",
        "card_border": "#bbf7d0",
        "plot_palette": "forest",
        "flow_theme": "forest",
    },
    "emerald": {
        "background": "#f0fdf4",
        "title_color": "#064e3b",
        "subtitle_color": "#047857",
        "text_color": "#1c2a1e",
        "muted_color": "#4b6356",
        "accent_color": "#059669",
        "rule_color": "#a7f3d0",
        "card_color": "#ffffff",
        "card_border": "#a7f3d0",
        "plot_palette": "emerald",
        "plot_overrides": {
            "ink_color": "#1c2a1e",
            "grid_color": "#cce8d8",
            "legend_bg": "#ffffff",
            "legend_border": "#a7f3d0",
        },
        "flow_theme": "emerald",
    },
    "sage": {
        "background": "#f4f7f2",
        "title_color": "#1a2e05",
        "subtitle_color": "#3f6212",
        "text_color": "#1f2922",
        "muted_color": "#5c6b5e",
        "accent_color": "#4d7c0f",
        "rule_color": "#d3e0cc",
        "card_color": "#eaf0e6",
        "card_border": "#c5d6bc",
        "plot_palette": "forest",
        "plot_overrides": {
            "ink_color": "#1f2922",
            "grid_color": "#d5e0cf",
            "legend_bg": "#f8faf6",
            "legend_border": "#c5d6bc",
        },
        "flow_theme": "sage",
    },
    "teal": {
        "background": "#f0fdfa",
        "title_color": "#134e4a",
        "subtitle_color": "#0f766e",
        "text_color": "#0f172a",
        "muted_color": "#4f6d6a",
        "accent_color": "#0d9488",
        "rule_color": "#99f6e4",
        "card_color": "#ffffff",
        "card_border": "#99f6e4",
        "plot_palette": "teal",
        "plot_overrides": {
            "ink_color": "#134e4a",
            "grid_color": "#c8e8e4",
            "legend_bg": "#ffffff",
            "legend_border": "#99f6e4",
        },
        "flow_theme": "teal",
    },
    "sunlight": {
        "background": "#fefce8",
        "title_color": "#713f12",
        "subtitle_color": "#a16207",
        "text_color": "#292524",
        "muted_color": "#78716c",
        "accent_color": "#ca8a04",
        "rule_color": "#fde68a",
        "card_color": "#ffffff",
        "card_border": "#fde68a",
        "plot_palette": "sunlight",
        "plot_overrides": {
            "ink_color": "#292524",
            "grid_color": "#ede5c8",
            "legend_bg": "#fffef7",
            "legend_border": "#e5d8a8",
        },
        "flow_theme": "sunlight",
    },
    "amber": {
        "background": "#fffbeb",
        "title_color": "#78350f",
        "subtitle_color": "#b45309",
        "text_color": "#292524",
        "muted_color": "#78716c",
        "accent_color": "#d97706",
        "rule_color": "#fcd34d",
        "card_color": "#fef3c7",
        "card_border": "#fcd34d",
        "plot_palette": "amber",
        "plot_overrides": {
            "ink_color": "#292524",
            "grid_color": "#eadcc3",
            "legend_bg": "#fffbeb",
            "legend_border": "#fcd34d",
        },
        "flow_theme": "amber",
    },
    "sunset": {
        "background": "#fff7ed",
        "title_color": "#7c2d12",
        "subtitle_color": "#c2410c",
        "text_color": "#292524",
        "muted_color": "#78716c",
        "accent_color": "#ea580c",
        "rule_color": "#fed7aa",
        "card_color": "#ffffff",
        "card_border": "#fdba74",
        "plot_palette": "sunset",
        "plot_overrides": {
            "ink_color": "#292524",
            "grid_color": "#edd8c8",
            "legend_bg": "#fffaf5",
            "legend_border": "#fdba74",
        },
        "flow_theme": "sunset",
    },
    "lavender": {
        "background": "#ffffff",
        "title_color": "#3b0764",
        "subtitle_color": "#6d28d9",
        "text_color": "#1e1b4b",
        "muted_color": "#64748b",
        "accent_color": "#7c3aed",
        "rule_color": "#e9d5ff",
        "card_color": "#faf5ff",
        "card_border": "#e9d5ff",
        "plot_palette": "lavender",
        "flow_theme": "lavender",
    },
    "rose": {
        "background": "#ffffff",
        "title_color": "#881337",
        "subtitle_color": "#be123c",
        "text_color": "#1f2937",
        "muted_color": "#6b7280",
        "accent_color": "#e11d48",
        "rule_color": "#fecdd3",
        "card_color": "#fff1f2",
        "card_border": "#fecdd3",
        "plot_palette": "rose",
        "flow_theme": "rose",
    },
    "warm": {
        "background": "#fffdf9",
        "title_color": "#431407",
        "subtitle_color": "#9a3412",
        "text_color": "#292524",
        "muted_color": "#78716c",
        "accent_color": "#c2410c",
        "rule_color": "#fed7aa",
        "card_color": "#fff7ed",
        "card_border": "#fed7aa",
        "plot_palette": "warm",
        "flow_theme": "sunset",
    },
    "paper": {
        "background": "#fbf9f5",
        "title_color": "#1c1917",
        "subtitle_color": "#57534e",
        "text_color": "#292524",
        "muted_color": "#78716c",
        "accent_color": "#8c4a27",
        "rule_color": "#e5dec9",
        "card_color": "#f4f0e8",
        "card_border": "#e2dacb",
        "plot_palette": "earth",
        "flow_theme": "earth",
    },
    "nord": {
        "background": "#f8fafc",
        "title_color": "#2e3440",
        "subtitle_color": "#4c566a",
        "text_color": "#2e3440",
        "muted_color": "#616e88",
        "accent_color": "#5e81ac",
        "rule_color": "#d8dee9",
        "card_color": "#eceff4",
        "card_border": "#d8dee9",
        "plot_palette": "nord",
        "flow_theme": "nord",
    },
    "solarized": {
        "background": "#fdf6e3",
        "title_color": "#073642",
        "subtitle_color": "#586e75",
        "text_color": "#073642",
        "muted_color": "#657b83",
        "accent_color": "#268bd2",
        "rule_color": "#e1dac7",
        "card_color": "#eee8d5",
        "card_border": "#dfd8c4",
        "plot_palette": "solarized",
        "flow_theme": "solarized",
    },
    "minimal": {
        "background": "#ffffff",
        "title_color": "#111827",
        "subtitle_color": "#4b5563",
        "text_color": "#1f2937",
        "muted_color": "#6b7280",
        "accent_color": "#111827",
        "rule_color": "#e5e7eb",
        "card_color": "#f9fafb",
        "card_border": "#e5e7eb",
        "plot_palette": "monochrome",
        "flow_theme": "minimal",
    },
    "midnight": {
        "background": "#0f172a",
        "title_color": "#f8fafc",
        "subtitle_color": "#94a3b8",
        "text_color": "#e2e8f0",
        "muted_color": "#64748b",
        "accent_color": "#38bdf8",
        "rule_color": "#334155",
        "card_color": "#1e293b",
        "card_border": "#334155",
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
        "title_color": "#fafafa",
        "subtitle_color": "#a1a1aa",
        "text_color": "#e4e4e7",
        "muted_color": "#71717a",
        "accent_color": "#10b981",
        "rule_color": "#3f3f46",
        "card_color": "#27272a",
        "card_border": "#3f3f46",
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
        "title_color": "#f8f8f2",
        "subtitle_color": "#bdb6d8",
        "text_color": "#e2dff0",
        "muted_color": "#8b83a8",
        "accent_color": "#c084fc",
        "rule_color": "#443e66",
        "card_color": "#2a2640",
        "card_border": "#443e66",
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
        "title_color": "#fef3c7",
        "subtitle_color": "#fdba74",
        "text_color": "#f5ebe0",
        "muted_color": "#a89078",
        "accent_color": "#f59e0b",
        "rule_color": "#4a3525",
        "card_color": "#2a1e17",
        "card_border": "#4a3525",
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
        "title_color": "#ecfdf5",
        "subtitle_color": "#6ee7b7",
        "text_color": "#d1fae5",
        "muted_color": "#6b9e87",
        "accent_color": "#34d399",
        "rule_color": "#1f4a37",
        "card_color": "#132e22",
        "card_border": "#1f4a37",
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
        "title_color": "#f0fdfa",
        "subtitle_color": "#5eead4",
        "text_color": "#ccfbf1",
        "muted_color": "#6497a0",
        "accent_color": "#2dd4bf",
        "rule_color": "#1b4954",
        "card_color": "#0f3038",
        "card_border": "#1b4954",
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
        "title_color": "#fff1f2",
        "subtitle_color": "#fda4af",
        "text_color": "#ffe4e6",
        "muted_color": "#a87686",
        "accent_color": "#fb7185",
        "rule_color": "#542339",
        "card_color": "#331523",
        "card_border": "#542339",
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
        "title_color": "#fdf6e3",
        "subtitle_color": "#93a1a1",
        "text_color": "#eee8d5",
        "muted_color": "#657b83",
        "accent_color": "#2aa198",
        "rule_color": "#194752",
        "card_color": "#073642",
        "card_border": "#194752",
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

_SLIDE_THEME_ALIASES: dict[str, str] = {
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


def normalize_slide_theme_name(name: str) -> str:
    """Resolve a slide/report theme name or friendly color alias into a canonical :data:`SLIDE_THEMES` key."""
    if name in SLIDE_THEMES:
        return name
    norm = name.strip().lower().replace("-", "_").replace(" ", "_")
    return _SLIDE_THEME_ALIASES.get(norm, norm)


def _blend_hex(bg: Color, fg: Color, alpha: float) -> Color:
    """Blend two ``#rrggbb`` colors by ``alpha`` (falling back to ``bg`` for named colors)."""
    if (
        isinstance(bg, str)
        and isinstance(fg, str)
        and len(bg) == 7
        and len(fg) == 7
        and bg.startswith("#")
        and fg.startswith("#")
    ):
        try:
            br, bg_g, bb = int(bg[1:3], 16), int(bg[3:5], 16), int(bg[5:7], 16)
            fr, fg_g, fb = int(fg[1:3], 16), int(fg[3:5], 16), int(fg[5:7], 16)
            r = round(br + (fr - br) * alpha)
            g = round(bg_g + (fg_g - bg_g) * alpha)
            b = round(bb + (fb - bb) * alpha)
            return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"
        except ValueError:
            return bg
    return bg


def _default_slide_table_style(
    background: Color,
    card_color: Color,
    card_border: Color,
    title_color: Color,
    text_color: Color,
    accent_color: Color,
    body_size: Number,
) -> TableStyle:
    """Derive a theme-coordinated :class:`~svgflow.TableStyle` from slide palette colors."""
    fsize = round(0.8 * float(body_size), 1)
    return TableStyle(
        lines="horizontal",
        header_fill=_blend_hex(card_color, accent_color, 0.14),
        header_color=title_color,
        row_fill=background,
        stripe_fill=_blend_hex(background, accent_color, 0.05),
        text_color=text_color,
        line_color=card_border,
        header_line_color=_blend_hex(card_border, accent_color, 0.55),
        font_size=fsize,
        header_size=fsize,
        pad_x=14,
        pad_y=8,
        corner_radius=8,
    )


class SlideStyle:
    """Typography, colors, spacing and panel defaults shared across slides.

    Controls slide background, header/body colors and sizes, grid padding/gaps,
    card fills, and default :class:`~svgflow.PlotStyle` /
    :class:`~svgflow.FlowStyle` objects inherited by :meth:`Slide.subplot` and
    :meth:`Slide.subflow`.
    """

    def __init__(
        self,
        *,
        background: Color = "#ffffff",
        title_color: Color = "#0f172a",
        subtitle_color: Color = "#475569",
        text_color: Color = "#1e293b",
        muted_color: Color = "#64748b",
        accent_color: Color = "#2563eb",
        rule_color: Color = "#e2e8f0",
        card_color: Color = "#f8fafc",
        card_border: Color = "#e2e8f0",
        title_size: Number = 34,
        subtitle_size: Number = 18,
        heading_size: Number = 22,
        body_size: Number = 20,
        line_height: Number = 1.38,
        padding: Number = 48,
        wspace: Number = 28,
        hspace: Number = 24,
        font: FontInput | None = None,
        plot_style: PlotStyle | None = None,
        flow_style: FlowStyle | None = None,
        table_style: TableStyle | None = None,
    ) -> None:
        """Configure colors, text sizes, default font, grid margins and child plot/flow/table defaults."""
        self.background = background
        self.title_color = title_color
        self.subtitle_color = subtitle_color
        self.text_color = text_color
        self.muted_color = muted_color
        self.accent_color = accent_color
        self.rule_color = rule_color
        self.card_color = card_color
        self.card_border = card_border
        self.title_size = title_size
        self.subtitle_size = subtitle_size
        self.heading_size = heading_size
        self.body_size = body_size
        self.line_height = line_height
        self.padding = padding
        self.wspace = wspace
        self.hspace = hspace
        self.font: str | None = resolve_font(font)
        self.plot_style = plot_style if plot_style is not None else PlotStyle.scaled(14)
        self.flow_style = (
            flow_style
            if flow_style is not None
            else FlowStyle.theme("ocean", text_size=16, node_shape="auto")
        )
        self.table_style = (
            table_style
            if table_style is not None
            else _default_slide_table_style(
                background, card_color, card_border, title_color, text_color, accent_color, body_size
            )
        )

    @classmethod
    def themes(cls) -> list[str]:
        """Return all built-in slide theme preset names."""
        return list(SLIDE_THEMES)

    @classmethod
    def theme(cls, name: SlideThemeName = "default", **overrides: Any) -> "SlideStyle":
        """Build a :class:`SlideStyle` from a named preset in :data:`SLIDE_THEMES`.

        Available presets include light themes (``"default"``, ``"slate"``,
        ``"ocean"``, ``"sky"``, ``"forest"``, ``"emerald"``, ``"sage"``,
        ``"teal"``, ``"sunlight"``, ``"amber"``, ``"sunset"``, ``"lavender"``,
        ``"rose"``, ``"warm"``, ``"paper"``, ``"nord"``, ``"solarized"``,
        ``"minimal"``) and dark themes (``"midnight"``, ``"carbon"``,
        ``"dracula"``, ``"ember"``, ``"evergreen"``, ``"abyss"``, ``"crimson"``,
        ``"solarized_dark"``). Friendly color aliases such as ``"yellow"``,
        ``"orange"``, ``"green"``, and ``"blue"`` are also accepted. Any
        keyword ``overrides`` replace preset fields.
        """
        key = normalize_slide_theme_name(name) if isinstance(name, str) else name
        if key not in SLIDE_THEMES:
            raise ValueError(f"unknown slide theme {name!r}; available themes: {', '.join(SLIDE_THEMES)}")
        raw = dict(SLIDE_THEMES[key])
        palette = raw.pop("plot_palette", "default")
        plot_overrides = raw.pop("plot_overrides", {})
        flow_theme = raw.pop("flow_theme", "ocean")
        raw.setdefault("plot_style", PlotStyle.theme(palette, base_size=14, **plot_overrides))
        raw.setdefault("flow_style", FlowStyle.theme(flow_theme, text_size=16, node_shape="auto"))
        raw.update(overrides)
        return cls(**raw)

    def copy(self, **overrides: Any) -> "SlideStyle":
        """Return a copy of this style with selected fields replaced."""
        values = dict(self.__dict__)
        values.update(overrides)
        return SlideStyle(**values)

    def __repr__(self) -> str:
        """Return the class name and field assignments."""
        args = ", ".join(f"{k}={v!r}" for k, v in self.__dict__.items())
        return f"SlideStyle({args})"


def _resolve_style(
    style: SlideStyle | SlideThemeName | None,
    theme: SlideThemeName | None = None,
    *,
    font: FontInput | None = None,
    fallback_font: str | None = None,
) -> SlideStyle:
    """Normalize ``style`` / ``theme`` into a :class:`SlideStyle` with resolved ``font`` inheritance."""
    if theme is not None and style is not None:
        raise ValueError("pass either theme or style, not both")
    chosen = theme if theme is not None else style
    if chosen is None:
        resolved = SlideStyle()
    elif isinstance(chosen, str):
        resolved = SlideStyle.theme(chosen)  # type: ignore[arg-type]
    elif isinstance(chosen, SlideStyle):
        resolved = chosen
    else:
        raise TypeError("style must be a SlideStyle, a theme name string, or None")
    eff_font = resolve_font(font) if font is not None else (resolved.font if resolved.font is not None else fallback_font)
    if eff_font != resolved.font:
        resolved = resolved.copy(font=eff_font)
    return resolved


class Slide(Figure):
    """A single presentation slide rendered as one composite SVG :class:`~svgflow.Figure`.

    Inherits the grid and drawing API of :class:`~svgflow.Figure` and
    :class:`~svgflow.Canvas`: combine :meth:`addBullets`, :meth:`addTextBox`,
    :meth:`~svgflow.Figure.subplot`, :meth:`subflow`,
    :meth:`~svgflow.Figure.subcanvas` and :meth:`~svgflow.Figure.placeCanvas`
    in any grid arrangement, or draw annotations directly in slide coordinates.
    """

    def __init__(
        self,
        height: Number = 720,
        width: Number = 1280,
        rows: int = 1,
        cols: int = 1,
        *,
        title: str | None = None,
        subtitle: str | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        font: FontInput | None = None,
        wspace: Number | None = None,
        hspace: Number | None = None,
        padding: Number | None = None,
        width_ratios: Sequence[Number] | None = None,
        height_ratios: Sequence[Number] | None = None,
        show_rule: bool = True,
        footer: str | None = None,
        show_slide_number: bool | None = None,
        notes: str | Sequence[str] | None = None,
        tooltips: bool = True,
        numbering: NumberingMode = "flat",
        math: bool = True,
        executables: ExecutablePaths | None = None,
        _reserve_footer: bool = False,
        _custom_style_padding: bool = False,
    ) -> None:
        """Create a slide with an optional header band and a ``rows`` x ``cols`` content grid."""
        explicit_style_obj = isinstance(style, SlideStyle) or _custom_style_padding
        s = _resolve_style(style, theme, font=font)
        short_dim = float(min(height, width))
        dim_scale = (short_dim / 720.0) if (not explicit_style_obj and (short_dim < 680.0 or short_dim > 820.0)) else 1.0
        pad = round(float(s.padding) * dim_scale, 2) if padding is None else float(padding)
        ws = round(float(s.wspace) * dim_scale, 2) if wspace is None else float(wspace)
        hs = round(float(s.hspace) * dim_scale, 2) if hspace is None else float(hspace)
        self._validateGridArgs(rows, cols, width_ratios, height_ratios)

        Canvas.__init__(self, height, width, background=s.background, font=s.font, executables=executables)
        self.slide_style = s
        self.style = s.plot_style
        self.tooltips = bool(tooltips)
        self.math = bool(math)
        self._refs = RefBook(numbering)
        self._deck: Presentation | None = None
        self._show_slide_number: bool | None = show_slide_number
        self._effective_pad: float = float(pad)
        self._text_cards: list[dict[str, Any]] = []
        self._harmonizing_cards: bool = False
        self._last_title_h: float = 0.0
        self.title = title
        self.subtitle = subtitle
        self.notes = self._normalizeNotes(notes)

        top = float(pad)
        max_w = max(width - 2 * pad, 40)
        eff_tsize = float(s.title_size)
        multiline_hdr = False
        if title:
            probe_title = approx_math_plain_text(str(title)) if (self.math and has_math_tokens(str(title))) else str(title)
            probe_lines = self._textLines(probe_title, eff_tsize, self.default_font or DEFAULT_FONT, True, False, float(max_w))
            if len(probe_lines) >= 2:
                multiline_hdr = True
                eff_tsize = round(eff_tsize * (0.88 if len(probe_lines) == 2 else 0.80), 2)
            _, th = self._addTextOrMathHeading(
                title,
                float(pad),
                top,
                float(max_w),
                color=s.title_color,
                size=eff_tsize,
                bold=True,
                line_height=1.14 if multiline_hdr else 1.18,
            )
            top += th
        if subtitle:
            if title:
                top += (0.24 if multiline_hdr else 0.36) * s.subtitle_size
            _, sh = self._addTextOrMathHeading(
                subtitle,
                float(pad),
                top,
                float(max_w),
                color=s.subtitle_color,
                size=float(s.subtitle_size),
                bold=False,
                line_height=1.25,
            )
            top += sh
        if title or subtitle:
            if show_rule and s.rule_color and s.rule_color != "none":
                rule_y = top + (0.24 * eff_tsize if multiline_hdr else 0.36 * float(s.title_size))
                self.addLine(pad, rule_y, width - pad, rule_y, color=s.rule_color, thickness=1.5)
                accent_end = min(pad + 56, width - pad)
                self.addLine(pad, rule_y, accent_end, rule_y, color=s.accent_color, thickness=3.5)
                top = rule_y + (0.42 * eff_tsize if multiline_hdr else 0.58 * float(s.title_size))
            else:
                top += (0.36 * eff_tsize if multiline_hdr else 0.5 * float(s.title_size))

        bottom = float(pad)
        fsize = max(12.0, round(0.65 * float(s.body_size) * dim_scale, 1))
        if footer:
            num_reserve = (4.8 * fsize) if (show_slide_number is not False) else 0.0
            max_foot_w = max(80.0, float(width) - 2.0 * float(pad) - num_reserve)
            foot_txt = _ellipsize_line(str(footer), fsize, max_foot_w, self.default_font or DEFAULT_FONT, False)
            self.addText(
                foot_txt,
                pad,
                height - 0.52 * pad,
                color=s.muted_color,
                size=fsize,
                anchor="start",
                baseline="middle",
            )
            bottom = max(bottom, round(0.9 * float(pad) + fsize, 2))
        elif show_slide_number is True or _reserve_footer:
            bottom = max(bottom, round(0.9 * float(pad) + fsize, 2))

        self._initGrid(top, rows, cols, ws, hs, pad, width_ratios, height_ratios, bottom=bottom)

    @staticmethod
    def _normalizeNotes(notes: str | Sequence[str] | None) -> str:
        """Normalize speaker notes (string or sequence of paragraphs) to a single string."""
        if notes is None:
            return ""
        if isinstance(notes, str):
            return notes.strip()
        return "\n\n".join(str(p).strip() for p in notes if str(p).strip())

    def addNotes(self, notes: str | Sequence[str], *, append: bool = True) -> "Slide":
        """Attach or append private speaker notes for the HTML Presenter Console (``P`` key).

        Speaker notes are never drawn onto the slide SVG or PDF export and never
        appear on the audience stage; they are shown only in the detached
        Presenter Console window. Returns ``self``.
        """
        text = self._normalizeNotes(notes)
        if append and self.notes and text:
            self.notes = f"{self.notes}\n\n{text}"
        elif text or not append:
            self.notes = text
        return self

    def _harmonizeTextCards(self) -> None:
        """Align wrapped card-heading baselines and harmonize auto-fitted body font sizes across sibling cards."""
        cards = getattr(self, "_text_cards", None)
        if not cards or len(cards) < 2 or getattr(self, "_harmonizing_cards", False):
            return

        by_row: dict[tuple[int, int], list[dict[str, Any]]] = {}
        for rec in cards:
            by_row.setdefault((rec["row"], rec["rowspan"]), []).append(rec)

        self._harmonizing_cards = True
        try:
            for (r_idx, r_span), grp in by_row.items():
                if len(grp) < 2:
                    continue
                max_th = max((r["title_h"] for r in grp if r["has_title"]), default=0.0)
                fit_grp_id = f"r{r_idx}_{r_span}"

                # Re-probe fitted font sizes under the aligned heading baseline height:
                probed_sizes: dict[int, float] = {}
                for rec in grp:
                    tgt_th = max_th if rec["has_title"] else 0.0
                    if rec["auto_fit"] and not rec["explicit_size"] and not rec["is_math"]:
                        probed_sizes[id(rec)] = rec["probe_fn"](tgt_th)
                    else:
                        probed_sizes[id(rec)] = rec["fitted_size"]

                # Group auto-fitted sibling cards sharing the same requested base font size:
                shared_by_req: dict[float, float] = {}
                req_buckets: dict[float, list[dict[str, Any]]] = {}
                for rec in grp:
                    if rec["auto_fit"] and not rec["explicit_size"]:
                        req_buckets.setdefault(round(rec["req_size"], 2), []).append(rec)
                for req_k, bucket in req_buckets.items():
                    if len(bucket) < 2:
                        continue
                    non_math_sz = [probed_sizes[id(r)] for r in bucket if not r["is_math"]]
                    if non_math_sz:
                        lo_s = min(non_math_sz)
                        if lo_s >= 0.65 * req_k:
                            shared_by_req[req_k] = lo_s

                for rec in grp:
                    tgt_th = max_th if rec["has_title"] else 0.0
                    req_k = round(rec["req_size"], 2)
                    tgt_sz = shared_by_req.get(req_k, probed_sizes[id(rec)])
                    need_fit_grp = rec["is_math"] and rec["auto_fit"] and not rec["explicit_size"] and len(req_buckets.get(req_k, ())) >= 2
                    th_changed = rec["has_title"] and (tgt_th > rec["title_h"] + 0.5)
                    sz_changed = abs(tgt_sz - rec["fitted_size"]) > 0.25
                    grp_changed = need_fit_grp and rec.get("fit_group") != fit_grp_id
                    if th_changed or sz_changed or grp_changed:
                        c_idx = rec["content_idx"]
                        if 0 <= c_idx < len(self.contents):
                            start_len = len(self.contents)
                            rec["render_fn"](
                                min_title_h=tgt_th,
                                forced_size=tgt_sz if (rec["auto_fit"] and not rec["explicit_size"]) else None,
                                fit_group=fit_grp_id if need_fit_grp else None,
                            )
                            frag = "\n".join(str(x) for x in self.contents[start_len:])
                            del self.contents[start_len:]
                            self.contents[c_idx] = frag
                            rec["title_h"] = max(rec["title_h"], tgt_th)
                            rec["fitted_size"] = tgt_sz
                            if need_fit_grp:
                                rec["fit_group"] = fit_grp_id
        finally:
            self._harmonizing_cards = False

    def _renderParts(self) -> tuple[list[str], list[str], set[str]]:
        """Populate any deferred TOC or References slides on the parent deck and serialize markup."""
        if self._deck is not None and not self._deck._in_render_session:
            with self._deck._renderSession():
                return self._renderParts()
        self._harmonizeTextCards()
        defs, contents, fonts = Figure._renderParts(self)
        if self._deck is not None:
            show_num = self._deck.slide_numbers if self._show_slide_number is None else bool(self._show_slide_number)
            idx = self._deck._indexOfSlide(self)
            if show_num and idx is not None:
                total = self._deck._activeSlideCount()
                s = self.slide_style
                pad = float(getattr(self, "_effective_pad", s.padding))
                short_dim = float(min(self.height, self.width))
                d_scale = (short_dim / 720.0) if (short_dim < 680.0 or short_dim > 820.0) else 1.0
                fsize = max(12.0, round(0.65 * float(s.body_size) * d_scale, 1))
                font = self.default_font or DEFAULT_FONT
                fonts.add(font)
                font_esc = xml_escape(get_font(font).css_family(), {'"': "&quot;"})
                contents.append(
                    f'<text class="sf-slide-num" x="{float(self.width) - pad:.2f}" '
                    f'y="{float(self.height) - 0.52 * pad:.2f}" fill="{s.muted_color}" '
                    f'font-family="{font_esc}" font-size="{fsize}" text-anchor="end" '
                    f'dominant-baseline="middle">{idx + 1} / {total}</text>'
                )
        return defs, contents, fonts

    def subflow(
        self,
        row: int = 0,
        col: int = 0,
        rowspan: int = 1,
        colspan: int = 1,
        *,
        style: FlowStyle | None = None,
        font: FontInput | None = None,
        background: Color | None = None,
        solver: FlowSolver = "fast",
        caption: str | None = None,
        label: str | None = None,
        numbered: bool | None = None,
    ) -> Flow:
        """Create a :class:`~svgflow.Flow` in the given cell(s), defaulting to the slide's flow style."""
        fl = Figure.subflow(
            self,
            row,
            col,
            rowspan,
            colspan,
            style=self.slide_style.flow_style if style is None else style,
            font=font,
            background=background,
            solver=solver,
            caption=caption,
            label=label,
            numbered=numbered,
        )
        fl._tight_in_slide = True
        return fl

    def _xhtmlFontFamily(self, font: str | None = None) -> str:
        """Return an XML-attribute-safe CSS font-family string and mark the font used."""
        fname = font or self.default_font or DEFAULT_FONT
        self.used_fonts.add(fname)
        return xml_escape(get_font(fname).css_family().replace('"', "'"), {'"': "&quot;"})

    def _measureHeadingHeight(
        self,
        text: Any,
        max_w: float,
        *,
        size: float,
        bold: bool = False,
        line_height: float = 1.2,
        font: str | None = None,
    ) -> float:
        """Estimate the vertical advance of :meth:`_addTextOrMathHeading` (accounting for KaTeX inline height)."""
        eff_font = font or self.default_font or DEFAULT_FONT
        txt_str = str(text)
        if not self.math or not has_math_tokens(txt_str):
            lines = self._textLines(txt_str, size, eff_font, bold, False, max_w)
            return max(1, len(lines)) * float(line_height) * float(size)
        approx_str = approx_math_plain_text(txt_str)
        lines = self._textLines(approx_str, size, eff_font, bold, False, max_w)
        eff_lh = max(float(line_height), 1.28)
        return max(1, len(lines)) * eff_lh * float(size) + 0.18 * float(size)

    def _addTextOrMathHeading(
        self,
        text: Any,
        x: float,
        y: float,
        max_w: float,
        *,
        color: Color,
        size: float,
        bold: bool = False,
        line_height: float = 1.2,
        font: str | None = None,
        align: Literal["left", "center", "right"] = "left",
    ) -> tuple[float, float]:
        """Render a heading line/block via pure SVG ``addText`` or XHTML ``<foreignObject>`` when it has KaTeX math."""
        eff_font = font or self.default_font or DEFAULT_FONT
        txt_str = str(text)
        if not self.math or not has_math_tokens(txt_str):
            anc: Literal["start", "middle", "end"] = "start" if align == "left" else ("middle" if align == "center" else "end")
            tx = x if align == "left" else (x + max_w / 2.0 if align == "center" else x + max_w)
            return self.addText(
                text,
                tx,
                y,
                color=color,
                size=size,
                weight="bold" if bold else None,
                anchor=anc,
                baseline="hanging",
                valign="top",
                font=eff_font,
                line_height=line_height,
                max_width=max_w,
            )
        approx_str = approx_math_plain_text(txt_str)
        lines = self._textLines(approx_str, size, eff_font, bold, False, max_w)
        eff_lh = max(float(line_height), 1.28)
        bh = max(1, len(lines)) * eff_lh * size + 0.18 * size
        fo_h = bh + 0.25 * size
        fam = self._xhtmlFontFamily(eff_font)
        wt = "700" if bold else "400"
        inner = format_html_segments(txt_str, xml_escape, enable_math=True, xhtml=True)
        self.contents.append(
            f'<foreignObject x="{x:.2f}" y="{y:.2f}" width="{max_w:.2f}" height="{fo_h:.2f}">'
            f'<div xmlns="http://www.w3.org/1999/xhtml" class="sf-fo-hdr" '
            f'style="font-family:{fam};font-size:{size:.2f}px;font-weight:{wt};line-height:{eff_lh};'
            f'color:{xml_escape(str(color))};text-align:{align};margin:0;padding:0;">{inner}</div>'
            "</foreignObject>"
        )
        return max_w, bh

    def _prepareTextCell(
        self,
        row: int,
        col: int,
        rowspan: int,
        colspan: int,
        title: str | None,
        card: bool,
        box_color: Color | None,
        border: Color | None,
        pad: Number | None,
        font: str | None = None,
        *,
        claim: bool = True,
        min_title_h: float = 0.0,
    ) -> tuple[float, float, float, float]:
        """Claim a cell, optionally draw a card box and section heading, and return inner ``(x, y, w, h)``."""
        s = self.slide_style
        if claim:
            x, y, w, h, cells = self._claimCells(row, col, rowspan, colspan)
            for cell in cells:
                self._occupied[cell] = -1
        else:
            x, y, w, h = self.cellBox(row, col, rowspan, colspan)
        use_card = card or box_color is not None or border is not None
        if use_card:
            fill = s.card_color if box_color is None else box_color
            stroke = s.card_border if border is None else border
            self.addRectangle(h, w, x, y, color=fill, border=stroke, thickness=1.5, corner_radius=12)
        auto_card_pad = round(
            min(24.0 * (float(s.body_size) / 20.0), max(12.0, min(0.075 * float(w), 0.095 * float(h)))),
            2,
        )
        inner_pad = (auto_card_pad if use_card else 4.0) if pad is None else float(pad)
        ix = x + inner_pad
        iy = y + inner_pad
        iw = max(w - 2 * inner_pad, 20.0)
        ih = max(h - 2 * inner_pad, 20.0)
        self._last_title_h = 0.0
        if title:
            _, th = self._addTextOrMathHeading(
                title,
                ix,
                iy,
                iw,
                color=s.title_color,
                size=float(s.heading_size),
                bold=True,
                line_height=1.2,
                font=font,
            )
            self._last_title_h = float(th)
            eff_th = max(float(th), float(min_title_h))
            gap = 0.55 * s.heading_size
            iy += eff_th + gap
            ih = max(ih - eff_th - gap, 10.0)
        return ix, iy, iw, ih

    def addBullets(
        self,
        items: Sequence[Any],
        row: int = 0,
        col: int = 0,
        rowspan: int = 1,
        colspan: int = 1,
        *,
        title: str | None = None,
        size: Number | None = None,
        color: Color | None = None,
        bullet_color: Color | None = None,
        font: FontInput | None = None,
        line_height: Number | None = None,
        item_gap: Number | None = None,
        auto_fit: bool = True,
        min_size: Number = 10,
        card: bool = False,
        box_color: Color | None = None,
        border: Color | None = None,
        pad: Number | None = None,
    ) -> float:
        """Draw a word-wrapped (optionally nested) bullet list inside grid cell(s).

        Each element of ``items`` is either a text value or a ``(text, sub_items)``
        2-tuple for nested bullets. When ``auto_fit=True`` (default), the font
        size shrinks down toward ``min_size`` only if the wrapped list would
        overflow the available cell height, and harmonizes across sibling cards
        in the same row. Pass ``card=True`` to enclose the cell in a themed
        rounded card and ``title`` for a bold heading above the list. Returns
        the y coordinate just below the last bullet.
        """
        s = self.slide_style
        eff_font = resolve_font(font) or self.default_font
        items_list = list(items)
        req_size = float(s.body_size if size is None else size)
        fg = s.text_color if color is None else color
        bcol = s.accent_color if bullet_color is None else bullet_color
        lh = float(s.line_height if line_height is None else line_height)

        def gap_for(sz: float) -> float:
            """Compute inter-bullet vertical gap scaled for ``sz``."""
            if item_gap is None:
                return 0.48 * sz
            return float(item_gap) * (sz / req_size) if req_size > 0 else float(item_gap)

        def entries_have_math(entries: Sequence[Any]) -> bool:
            """Return True if any bullet or nested sub-bullet contains inline/display math tokens."""
            for entry in entries:
                if isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[1], (list, tuple)):
                    lbl, ch = entry
                else:
                    lbl, ch = entry, ()
                if has_math_tokens(str(lbl)) or (ch and entries_have_math(ch)):
                    return True
            return False

        is_math = bool(self.math and items_list and entries_have_math(items_list))

        def measure_list(entries: Sequence[Any], sz: float, depth: int, ix_v: float, iw_v: float) -> tuple[float, float]:
            """Return ``(total_advance_with_trailing_gap, last_gap)`` at base font size ``sz``."""
            cur_sz = round(sz * (0.9 ** min(depth, 2)), 2)
            indent = depth * (1.35 * sz)
            text_x = ix_v + indent + 1.05 * cur_sz
            avail_w = max(iw_v - (text_x - ix_v), 20.0)
            g = gap_for(sz)
            total = 0.0
            last_g = 0.0
            for entry in entries:
                if isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[1], (list, tuple)):
                    label, children = entry
                else:
                    label, children = entry, ()
                lines = self._textLines(label, cur_sz, eff_font, False, False, avail_w)
                bh = len(lines) * lh * cur_sz
                step_g = 0.55 * g if children else g
                total += bh + step_g
                last_g = step_g
                if children:
                    ch_tot, ch_last = measure_list(children, sz, depth + 1, ix_v, iw_v)
                    total += ch_tot
                    last_g = ch_last
            return total, last_g

        def fit_size_for(ix_v: float, iw_v: float, ih_v: float) -> float:
            """Compute largest bullet font size ``<= req_size`` fitting inside ``(iw_v, ih_v)``."""
            if not auto_fit or not items_list:
                return req_size
            tot0, lg0 = measure_list(items_list, req_size, 0, ix_v, iw_v)
            if tot0 - lg0 <= ih_v:
                return req_size
            floor_sz = max(4.0, min(float(min_size), req_size))
            lo, hi = floor_sz, req_size
            for _ in range(14):
                mid = (lo + hi) / 2.0
                tot_m, lg_m = measure_list(items_list, mid, 0, ix_v, iw_v)
                if tot_m - lg_m <= ih_v:
                    lo = mid
                else:
                    hi = mid
            return round(lo, 2)

        state: dict[str, float] = {"ix": 0.0, "iw": 0.0, "base_ih": 0.0, "title_h": 0.0, "fitted_size": req_size}

        def render_cell(
            *,
            claim_cell: bool = False,
            min_title_h: float = 0.0,
            forced_size: float | None = None,
            fit_group: str | None = None,
        ) -> float:
            """Render bullet card chrome and SVG/XHTML bullet items, returning fitted font size."""
            ix, iy, iw, ih = self._prepareTextCell(
                row, col, rowspan, colspan, title, card, box_color, border, pad,
                font=eff_font, claim=claim_cell, min_title_h=min_title_h,
            )
            state["ix"], state["iw"] = ix, iw
            state["title_h"] = self._last_title_h
            if claim_cell:
                state["base_ih"] = ih

            if is_math:
                fam = self._xhtmlFontFamily(eff_font)
                fg_esc = xml_escape(str(fg))
                bcol_esc = xml_escape(str(bcol))
                eff_req = req_size if forced_size is None else min(req_size, float(forced_size))
                state["fitted_size"] = eff_req
                gap_em = (0.48 if item_gap is None else float(item_gap) / max(eff_req, 1.0))

                def build_xhtml_bullets(entries: Sequence[Any], depth: int) -> str:
                    """Recursively render nested XHTML ``<div>`` bullet rows with KaTeX math spans."""
                    rel_scale = 0.9 ** min(depth, 2)
                    indent_em = 1.35 if depth > 0 else 0.0
                    dot_em = 0.34 if depth == 0 else 0.28
                    dot_style = (
                        f"background:{bcol_esc};"
                        if depth == 0
                        else f"background:transparent;border:1.6px solid {bcol_esc};"
                    )
                    rows_xhtml: list[str] = []
                    for entry in entries:
                        if isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[1], (list, tuple)):
                            lbl, ch = entry
                        else:
                            lbl, ch = entry, ()
                        mb = 0.55 * gap_em if ch else gap_em
                        body_xhtml = format_html_segments(str(lbl), xml_escape, enable_math=True, xhtml=True)
                        rows_xhtml.append(
                            f'<div style="display:flex;align-items:baseline;gap:0.55em;font-size:{rel_scale:.3f}em;margin-bottom:{mb:.3f}em;">'
                            f'<span style="flex:0 0 auto;display:inline-block;width:{dot_em:.2f}em;height:{dot_em:.2f}em;'
                            f'border-radius:50%;transform:translateY(-0.18em);{dot_style}"></span>'
                            f'<div style="flex:1;min-width:0;white-space:pre-line;">{body_xhtml}</div>'
                            "</div>"
                        )
                        if ch:
                            rows_xhtml.append(
                                f'<div style="margin-left:{indent_em:.2f}em;">{build_xhtml_bullets(ch, depth + 1)}</div>'
                            )
                    return "".join(rows_xhtml)

                grp_attr = f' data-sf-fitgroup="{fit_group}"' if fit_group else ""
                fit_attrs = (
                    f' data-sf-autofit="{float(min_size):.2f}" data-sf-basesz="{eff_req:.2f}" data-sf-maxh="{ih:.2f}"{grp_attr}'
                    if auto_fit
                    else ""
                )
                self.contents.append(
                    f'<foreignObject x="{ix:.2f}" y="{iy:.2f}" width="{iw:.2f}" height="{ih:.2f}">'
                    f'<div xmlns="http://www.w3.org/1999/xhtml" class="sf-fo-bullets"{fit_attrs} '
                    f'style="font-family:{fam};font-size:{eff_req:.2f}px;line-height:{lh};color:{fg_esc};width:100%;margin:0;padding:0;">'
                    f"{build_xhtml_bullets(items_list, 0)}</div></foreignObject>"
                )
                return iy + ih

            natural_fit = fit_size_for(ix, iw, ih)
            base_size = natural_fit if forced_size is None else min(natural_fit, float(forced_size))
            state["fitted_size"] = base_size
            gap = gap_for(base_size)

            def draw_list(entries: Sequence[Any], cur_y: float, depth: int) -> float:
                """Recursively render one indentation level of bullet entries."""
                cur_size = round(base_size * (0.9 ** min(depth, 2)), 2)
                indent = depth * (1.35 * base_size)
                bullet_x = ix + indent + 0.35 * cur_size
                text_x = ix + indent + 1.05 * cur_size
                avail_w = max(iw - (text_x - ix), 20.0)
                for entry in entries:
                    if isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[1], (list, tuple)):
                        label, children = entry
                    else:
                        label, children = entry, ()
                    lines = self._textLines(label, cur_size, eff_font, False, False, avail_w)
                    marker_y = cur_y + 0.38 * cur_size
                    r = max(2.2, 0.16 * cur_size if depth == 0 else 0.13 * cur_size)
                    if depth == 0:
                        self.addCircle(bullet_x, marker_y, r, color=bcol, border="none")
                    else:
                        self.addCircle(bullet_x, marker_y, r, color="none", border=bcol, thickness=1.6)
                    _, bh = self.addText(
                        lines,
                        text_x,
                        cur_y,
                        color=fg,
                        size=cur_size,
                        anchor="start",
                        baseline="hanging",
                        valign="top",
                        font=eff_font,
                        line_height=lh,
                    )
                    cur_y += bh + (0.55 * gap if children else gap)
                    if children:
                        cur_y = draw_list(children, cur_y, depth + 1)
                return cur_y

            return draw_list(items_list, iy, 0)

        start_len = len(self.contents)
        end_y = render_cell(claim_cell=True)
        frag = "\n".join(str(x) for x in self.contents[start_len:])
        del self.contents[start_len:]
        c_idx = len(self.contents)
        self.contents.append(frag)

        def probe_for_title(tgt_th: float) -> float:
            """Return bullet font size when card heading height is harmonized to ``tgt_th``."""
            extra_dh = max(0.0, tgt_th - state["title_h"]) if title else 0.0
            return fit_size_for(state["ix"], state["iw"], max(state["base_ih"] - extra_dh, 10.0))

        self._text_cards.append({
            "kind": "bullets",
            "row": row,
            "col": col,
            "rowspan": rowspan,
            "colspan": colspan,
            "has_title": bool(title),
            "title_h": state["title_h"],
            "auto_fit": bool(auto_fit),
            "explicit_size": size is not None,
            "req_size": req_size,
            "fitted_size": state["fitted_size"],
            "is_math": is_math,
            "content_idx": c_idx,
            "probe_fn": probe_for_title,
            "render_fn": render_cell,
        })
        return end_y

    def addTextBox(
        self,
        text: str | Sequence[str],
        row: int = 0,
        col: int = 0,
        rowspan: int = 1,
        colspan: int = 1,
        *,
        title: str | None = None,
        size: Number | None = None,
        color: Color | None = None,
        weight: str | Number | None = None,
        font: FontInput | None = None,
        align: Literal["left", "center", "right"] = "left",
        valign: Literal["top", "center", "bottom"] = "top",
        line_height: Number | None = None,
        auto_fit: bool = True,
        min_size: Number = 10,
        card: bool = False,
        box_color: Color | None = None,
        border: Color | None = None,
        pad: Number | None = None,
    ) -> tuple[float, float]:
        """Draw word-wrapped paragraph text (or a callout/metric card) inside grid cell(s).

        ``text`` may be a string (``\\n\\n`` separates paragraphs) or a sequence
        of paragraph strings. When ``auto_fit=True`` (default), the font size
        shrinks toward ``min_size`` only if the wrapped paragraphs would exceed
        the available cell height, and harmonizes across sibling cards in the
        same row. Returns ``(max_line_width, total_text_height)``.
        """
        s = self.slide_style
        eff_font = resolve_font(font) or self.default_font
        req_size = float(s.body_size if size is None else size)
        fg = s.text_color if color is None else color
        lh = float(s.line_height if line_height is None else line_height)
        bold = weight in ("bold", 700, "700")
        paragraphs = [str(text)] if isinstance(text, str) else [str(p) for p in text]
        expanded: list[str] = []
        for p in paragraphs:
            parts = p.split("\n\n") if "\n\n" in p else [p]
            expanded.extend(parts)

        is_math = bool(self.math and any(has_math_tokens(p) for p in expanded))

        def layout_at(sz: float, iw_v: float) -> tuple[list[list[str]], float, float]:
            """Wrap ``expanded`` paragraphs at ``sz`` and return ``(blocks, gap, total_h)``."""
            blocks = [self._textLines(p, sz, eff_font, bold, False, iw_v) for p in expanded]
            pg = 0.55 * sz
            th = sum(len(b) * lh * sz for b in blocks) + pg * max(len(blocks) - 1, 0)
            return blocks, pg, th

        def fit_size_for(iw_v: float, ih_v: float) -> float:
            """Compute largest text-box font size ``<= req_size`` fitting inside ``(iw_v, ih_v)``."""
            if not auto_fit or not expanded:
                return req_size
            if layout_at(req_size, iw_v)[2] <= ih_v:
                return req_size
            floor_sz = max(4.0, min(float(min_size), req_size))
            lo, hi = floor_sz, req_size
            for _ in range(14):
                mid = (lo + hi) / 2.0
                if layout_at(mid, iw_v)[2] <= ih_v:
                    lo = mid
                else:
                    hi = mid
            return round(lo, 2)

        state: dict[str, float] = {"iw": 0.0, "base_ih": 0.0, "title_h": 0.0, "fitted_size": req_size}

        def render_cell(
            *,
            claim_cell: bool = False,
            min_title_h: float = 0.0,
            forced_size: float | None = None,
            fit_group: str | None = None,
        ) -> tuple[float, float]:
            """Render text-box card chrome and wrapped SVG/XHTML paragraphs, returning ``(size, height)``."""
            ix, iy, iw, ih = self._prepareTextCell(
                row, col, rowspan, colspan, title, card, box_color, border, pad,
                font=eff_font, claim=claim_cell, min_title_h=min_title_h,
            )
            state["iw"] = iw
            state["title_h"] = self._last_title_h
            if claim_cell:
                state["base_ih"] = ih

            if is_math:
                fam = self._xhtmlFontFamily(eff_font)
                fg_esc = xml_escape(str(fg))
                wt = xml_escape(str(weight)) if weight is not None else "400"
                just = "center" if valign == "center" else ("flex-end" if valign == "bottom" else "flex-start")
                eff_req = req_size if forced_size is None else min(req_size, float(forced_size))
                state["fitted_size"] = eff_req
                p_tags: list[str] = []
                for p_idx, p_str in enumerate(expanded):
                    mb = "0" if p_idx + 1 == len(expanded) else "0.55em"
                    p_xhtml = format_html_segments(p_str, xml_escape, enable_math=True, xhtml=True)
                    p_tags.append(f'<p style="margin:0 0 {mb} 0;white-space:pre-line;">{p_xhtml}</p>')
                grp_attr = f' data-sf-fitgroup="{fit_group}"' if fit_group else ""
                fit_attrs = (
                    f' data-sf-autofit="{float(min_size):.2f}" data-sf-basesz="{eff_req:.2f}" data-sf-maxh="{ih:.2f}"{grp_attr}'
                    if auto_fit
                    else ""
                )
                self.contents.append(
                    f'<foreignObject x="{ix:.2f}" y="{iy:.2f}" width="{iw:.2f}" height="{ih:.2f}">'
                    f'<div xmlns="http://www.w3.org/1999/xhtml" '
                    f'style="display:flex;flex-direction:column;justify-content:{just};width:100%;height:100%;">'
                    f'<div class="sf-fo-textbox"{fit_attrs} '
                    f'style="font-family:{fam};font-size:{eff_req:.2f}px;font-weight:{wt};line-height:{lh};'
                    f'color:{fg_esc};text-align:{align};width:100%;">{"".join(p_tags)}</div>'
                    "</div></foreignObject>"
                )
                return iw, ih

            natural_fit = fit_size_for(iw, ih)
            fsize = natural_fit if forced_size is None else min(natural_fit, float(forced_size))
            state["fitted_size"] = fsize
            para_blocks, para_gap, total_h = layout_at(fsize, iw)

            if valign == "center":
                cur_y = iy + max((ih - total_h) / 2, 0.0)
            elif valign == "bottom":
                cur_y = iy + max(ih - total_h, 0.0)
            else:
                cur_y = iy

            anchor_map: dict[str, Literal["start", "middle", "end"]] = {"left": "start", "center": "middle", "right": "end"}
            anchor = anchor_map.get(align, "start")
            tx = ix if align == "left" else (ix + iw / 2 if align == "center" else ix + iw)

            max_w = 0.0
            for lines in para_blocks:
                bw, bh = self.addText(
                    lines,
                    tx,
                    cur_y,
                    color=fg,
                    size=fsize,
                    weight=weight,
                    anchor=anchor,
                    baseline="hanging",
                    valign="top",
                    font=eff_font,
                    line_height=lh,
                )
                max_w = max(max_w, bw)
                cur_y += bh + para_gap
            return max_w, total_h

        start_len = len(self.contents)
        res_wh = render_cell(claim_cell=True)
        frag = "\n".join(str(x) for x in self.contents[start_len:])
        del self.contents[start_len:]
        c_idx = len(self.contents)
        self.contents.append(frag)

        def probe_for_title(tgt_th: float) -> float:
            """Return text-box font size when card heading height is harmonized to ``tgt_th``."""
            extra_dh = max(0.0, tgt_th - state["title_h"]) if title else 0.0
            return fit_size_for(state["iw"], max(state["base_ih"] - extra_dh, 10.0))

        self._text_cards.append({
            "kind": "textbox",
            "row": row,
            "col": col,
            "rowspan": rowspan,
            "colspan": colspan,
            "has_title": bool(title),
            "title_h": state["title_h"],
            "auto_fit": bool(auto_fit),
            "explicit_size": size is not None,
            "req_size": req_size,
            "fitted_size": state["fitted_size"],
            "is_math": is_math,
            "content_idx": c_idx,
            "probe_fn": probe_for_title,
            "render_fn": render_cell,
        })
        return res_wh

    def addLaTeXBox(
        self,
        tex: str | Sequence[str],
        row: int = 0,
        col: int = 0,
        rowspan: int = 1,
        colspan: int = 1,
        *,
        title: str | None = None,
        caption: str | None = None,
        caption_size: Number | None = None,
        label: str | None = None,
        numbered: bool | None = None,
        align: Literal["left", "center", "right"] = "center",
        valign: Literal["top", "center", "bottom"] = "center",
        scale: Number | None = None,
        eq_gap: Number | None = None,
        auto_fit: bool = True,
        color: Color | None = None,
        card: bool = False,
        box_color: Color | None = None,
        border: Color | None = None,
        pad: Number | None = None,
        backend: SvgBackend | Literal["katex"] = "inkscape",
    ) -> tuple[float, float, float, float]:
        """Render one or more LaTeX equations inside grid cell(s) and return ``(x, y, width, height)``.

        ``tex`` may be a single math string (without ``$`` delimiters) or a
        sequence of math strings stacked top-to-bottom. ``align`` selects
        horizontal placement (``"center"`` by default, ``"left"`` or
        ``"right"``) and ``valign`` selects vertical placement (``"center"`` by
        default, ``"top"`` or ``"bottom"``). ``color`` defaults to the slide
        theme's ``text_color`` (so dark-mode themes render light equations
        automatically). When ``auto_fit=True`` (default), wide or tall equation
        blocks scale down uniformly so they never overflow the cell or card.
        When ``caption`` or ``label`` is provided, ``Equation N:`` numbering
        and ``{ref:label}`` cross-references work automatically.
        """
        if align not in ("left", "center", "right"):
            raise ValueError(f"invalid align {align!r}; choose 'left', 'center' or 'right'")
        if valign not in ("top", "center", "bottom"):
            raise ValueError(f"invalid valign {valign!r}; choose 'top', 'center' or 'bottom'")
        equations = [tex] if isinstance(tex, str) else [str(eq) for eq in tex if str(eq).strip()]
        if not equations or (len(equations) == 1 and not equations[0].strip()):
            raise ValueError("tex must contain at least one non-empty LaTeX expression")
        if backend == "katex":
            eq_size = None if scale is None else round(float(scale) * 14.0, 2)
            return self.addEquation(
                equations,
                row=row,
                col=col,
                rowspan=rowspan,
                colspan=colspan,
                title=title,
                caption=caption,
                caption_size=caption_size,
                label=label,
                numbered=numbered,
                size=eq_size,
                align=align,
                valign=valign,
                auto_fit=auto_fit,
                color=color,
                card=card,
                box_color=box_color,
                border=border,
                pad=pad,
            )

        s = self.slide_style
        ix, iy, iw, ih = self._prepareTextCell(row, col, rowspan, colspan, title, card, box_color, border, pad)
        prefix, body = self._allocateItemCaption("equation", caption, label, numbered)
        csize = float(0.75 * s.body_size if caption_size is None else caption_size)
        font = self.default_font or DEFAULT_FONT
        cap_lines: list[str] = []
        cap_h = 0.0
        if prefix or body:
            full_cap = f"{prefix} {body}".strip() if (prefix and body) else (prefix or body or "")
            cap_lines = _wrap_cell(full_cap, max(iw, 20.0), csize, font, False)
            cap_h = len(cap_lines) * 1.25 * csize + 0.5 * csize
        box_h = max(ih - cap_h, 10.0)

        fg = s.text_color if color is None else color
        compiled: list[tuple[str, float, float]] = []
        pres_mod = sys.modules.get("svgflow.presentation")
        tex_fn = getattr(pres_mod, "tex2svg", tex2svg) if pres_mod is not None else tex2svg
        for eq in equations:
            svg_frag, w_raw, h_raw = tex_fn(eq, self.curr_latex_eq_num, backend=backend, executables=self.executables)
            self.curr_latex_eq_num += 1
            compiled.append((svg_frag, float(w_raw), float(h_raw)))

        base_scale = round(float(s.body_size) / 12.0, 4) if scale is None else float(scale)
        if base_scale <= 0:
            raise ValueError("scale must be positive")
        raw_gap = float(0.6 * float(s.body_size) if eq_gap is None else eq_gap) / base_scale
        raw_max_w = max(w for _, w, _ in compiled)
        raw_total_h = sum(h for _, _, h in compiled) + raw_gap * max(len(compiled) - 1, 0)

        eff_scale = base_scale
        if auto_fit and raw_max_w > 0 and raw_total_h > 0:
            if raw_max_w * eff_scale > iw:
                eff_scale = min(eff_scale, iw / raw_max_w)
            if raw_total_h * eff_scale > box_h:
                eff_scale = min(eff_scale, box_h / raw_total_h)

        block_w = raw_max_w * eff_scale
        block_h = raw_total_h * eff_scale
        gap = raw_gap * eff_scale

        if valign == "top":
            start_y = iy
        elif valign == "bottom":
            start_y = iy + max(box_h - block_h, 0.0)
        else:
            start_y = iy + max((box_h - block_h) / 2.0, 0.0)

        if align == "left":
            block_x = ix
        elif align == "right":
            block_x = ix + iw - block_w
        else:
            block_x = ix + (iw - block_w) / 2.0

        latex_color = "" if fg == "black" else f' fill="{fg}"'
        cur_y = start_y
        for svg_frag, w_raw, h_raw in compiled:
            eq_w = w_raw * eff_scale
            eq_h = h_raw * eff_scale
            if align == "left":
                eq_x = ix
            elif align == "right":
                eq_x = ix + iw - eq_w
            else:
                eq_x = ix + (iw - eq_w) / 2.0
            colored = svg_frag if fg == "black" else self._recolorLatexSvg(svg_frag, fg)
            self.contents.append(
                f'<g transform="translate({eq_x:.2f} {cur_y:.2f}) scale({eff_scale:.4f})"{latex_color}>\n'
                f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                f'width="{w_raw}" height="{h_raw}" viewBox="0 0 {w_raw} {h_raw}">\n{colored}\n</svg>\n</g>'
            )
            cur_y += eq_h + gap

        if cap_lines:
            self.used_fonts.add(font)
            self.contents.extend(
                _svg_caption_lines(
                    cap_lines,
                    prefix,
                    body,
                    ix + iw / 2.0,
                    start_y + block_h + 0.5 * csize,
                    csize,
                    s.muted_color,
                    font,
                )
            )
        return block_x, start_y, block_w, block_h

    def addEquation(
        self,
        tex: str | Sequence[str],
        row: int = 0,
        col: int = 0,
        rowspan: int = 1,
        colspan: int = 1,
        *,
        title: str | None = None,
        caption: str | None = None,
        caption_size: Number | None = None,
        label: str | None = None,
        numbered: bool | None = None,
        size: Number | None = None,
        align: Literal["left", "center", "right"] = "center",
        valign: Literal["top", "center", "bottom"] = "center",
        auto_fit: bool = True,
        color: Color | None = None,
        card: bool = False,
        box_color: Color | None = None,
        border: Color | None = None,
        pad: Number | None = None,
    ) -> tuple[float, float, float, float]:
        """Render one or more browser-typeset KaTeX display equations inside slide cell(s) (no external TeX tools required).

        ``tex`` accepts a single LaTeX math string (with or without outer ``$$`` /
        ``\\[...\\]`` delimiters) or a sequence of stacked equation strings.
        When ``caption``, ``label`` or ``numbered=True`` is supplied, ``Equation N``
        numbering and ``{ref:label}`` cross-references work automatically.
        Returns ``(x, y, width, height)`` of the equation box in slide coordinates.
        """
        if align not in ("left", "center", "right"):
            raise ValueError(f"invalid align {align!r}; choose 'left', 'center' or 'right'")
        if valign not in ("top", "center", "bottom"):
            raise ValueError(f"invalid valign {valign!r}; choose 'top', 'center' or 'bottom'")
        raw_eqs = [tex] if isinstance(tex, str) else [str(eq) for eq in tex if str(eq).strip()]
        equations = [strip_outer_math_delimiters(eq) for eq in raw_eqs if strip_outer_math_delimiters(eq)]
        if not equations:
            raise ValueError("tex must contain at least one non-empty LaTeX expression")

        s = self.slide_style
        ix, iy, iw, ih = self._prepareTextCell(row, col, rowspan, colspan, title, card, box_color, border, pad)
        num_str, prefix, _ = self._refBook().allocate(
            "equation",
            caption,
            label=label,
            numbered=numbered,
            slide_index=self._slideIndex(),
        )
        body = (caption or "").strip()
        csize = float(0.75 * float(s.body_size) if caption_size is None else caption_size)
        font = self.default_font or DEFAULT_FONT
        cap_lines: list[str] = []
        cap_h = 0.0
        full_cap = ""
        cap_has_math = False
        if body:
            full_cap = f"{prefix} {body}".strip() if prefix else body
            cap_has_math = bool(self.math and has_math_tokens(full_cap))
            measure_cap = approx_math_plain_text(full_cap) if cap_has_math else full_cap
            cap_lines = _wrap_cell(measure_cap, max(iw, 20.0), csize, font, False)
            cap_lh = 1.35 if cap_has_math else 1.25
            cap_h = len(cap_lines) * cap_lh * csize + (0.65 * csize if cap_has_math else 0.5 * csize)
        box_h = max(ih - cap_h, 10.0)

        fg = s.text_color if color is None else color
        eq_fsize = float(round(1.18 * float(s.body_size), 2) if size is None else size)
        fam = self._xhtmlFontFamily(font)
        v_just = "flex-start" if valign == "top" else ("flex-end" if valign == "bottom" else "center")
        h_align = "flex-start" if align == "left" else ("flex-end" if align == "right" else "center")
        origin_x = "left" if align == "left" else ("right" if align == "right" else "center")
        origin_y = "top" if valign == "top" else ("bottom" if valign == "bottom" else "center")

        eq_items: list[str] = []
        for eq in equations:
            attr_tex = xml_escape(eq, {'"': "&quot;"})
            fb = xml_escape(f"$${eq}$$")
            eq_items.append(
                f'<span class="sf-math sf-fo-math-disp" data-sf-display="1" data-sf-tex="{attr_tex}">{fb}</span>'
            )
        tag_xhtml = (
            f'<span style="flex:0 0 auto;margin-left:16px;font-size:{0.82 * eq_fsize:.2f}px;'
            f'font-weight:600;color:{xml_escape(str(s.muted_color))};">({xml_escape(num_str)})</span>'
            if (num_str and not cap_lines)
            else ""
        )
        fit_attrs = (
            f' data-sf-autofit="10" data-sf-fitmode="scale" data-sf-fitorigin="{origin_x} {origin_y}" '
            f'data-sf-maxw="{iw:.2f}" data-sf-maxh="{box_h:.2f}"'
            if auto_fit
            else ""
        )
        self.contents.append(
            f'<foreignObject x="{ix:.2f}" y="{iy:.2f}" width="{iw:.2f}" height="{box_h:.2f}">'
            f'<div xmlns="http://www.w3.org/1999/xhtml" '
            f'style="display:flex;align-items:{v_just};justify-content:{h_align};width:100%;height:100%;overflow:hidden;">'
            f'<div class="sf-fo-eq"{fit_attrs} '
            f'style="flex:0 0 auto;width:max-content;display:inline-flex;align-items:center;'
            f'font-family:{fam};font-size:{eq_fsize:.2f}px;color:{xml_escape(str(fg))};text-align:{align};">'
            f'<div style="flex:0 0 auto;display:flex;flex-direction:column;gap:8px;">{"".join(eq_items)}</div>{tag_xhtml}'
            "</div></div></foreignObject>"
        )

        if cap_lines:
            self.used_fonts.add(font)
            if cap_has_math:
                pfx_xhtml = f'<strong style="font-weight:700;">{xml_escape(prefix)}</strong> ' if prefix else ""
                body_xhtml = format_html_segments(body, xml_escape, enable_math=True, xhtml=True)
                cap_fo_y = iy + box_h + 0.35 * csize
                cap_fo_h = max(cap_h, 1.5 * csize)
                self.contents.append(
                    f'<foreignObject x="{ix:.2f}" y="{cap_fo_y:.2f}" width="{iw:.2f}" height="{cap_fo_h:.2f}">'
                    f'<div xmlns="http://www.w3.org/1999/xhtml" class="sf-fo-cap" '
                    f'style="font-family:{fam};font-size:{csize:.2f}px;line-height:1.35;'
                    f'color:{xml_escape(str(s.muted_color))};text-align:center;margin:0;padding:0;">'
                    f"{pfx_xhtml}{body_xhtml}</div></foreignObject>"
                )
            else:
                self.contents.extend(
                    _svg_caption_lines(
                        cap_lines,
                        prefix,
                        body,
                        ix + iw / 2.0,
                        iy + box_h + 0.5 * csize,
                        csize,
                        s.muted_color,
                        font,
                    )
                )
        return ix, iy, iw, box_h

    def addImageBox(
        self,
        source: Any,
        row: int = 0,
        col: int = 0,
        rowspan: int = 1,
        colspan: int = 1,
        *,
        fit: Literal["contain", "cover", "stretch"] = "contain",
        title: str | None = None,
        caption: str | None = None,
        caption_size: Number | None = None,
        label: str | None = None,
        numbered: bool | None = None,
        align: Literal["left", "center", "right"] = "center",
        valign: Literal["top", "center", "bottom"] = "center",
        card: bool = False,
        box_color: Color | None = None,
        border: Color | None = None,
        pad: Number | None = None,
        opacity: Number = 1,
        smooth: bool = True,
        mime: str | None = None,
    ) -> tuple[float, float, float, float]:
        """Embed a raster image (base64, no external file) scaled into grid cell(s).

        ``source`` accepts anything :meth:`Canvas.addImage` does (file path,
        bytes, ``data:`` URI, NumPy array or PIL image). ``fit="contain"``
        scales the picture to fit inside the cell keeping its aspect ratio
        (positioned by ``align``/``valign``), ``"cover"`` fills the cell and
        crops the overflow, and ``"stretch"`` fills it exactly. ``title`` adds
        a heading, ``caption`` a small muted line below the image (auto-numbered
        as ``Figure N:`` when numbering is active), ``label`` registers a
        ``{ref:label}`` target, and ``card=True`` adds a themed rounded card.
        Returns the drawn image box ``(x, y, width, height)`` in slide coordinates.
        """
        s = self.slide_style
        ix, iy, iw, ih = self._prepareTextCell(row, col, rowspan, colspan, title, card, box_color, border, pad)
        prefix, body = self._allocateItemCaption("figure", caption, label, numbered)
        cap_lines: list[str] = []
        cap_h = 0.0
        csize = float(0.75 * s.body_size if caption_size is None else caption_size)
        font = self.default_font or DEFAULT_FONT
        if prefix or body:
            full_cap = f"{prefix} {body}".strip() if (prefix and body) else (prefix or body or "")
            cap_lines = _wrap_cell(full_cap, max(iw, 20.0), csize, font, False)
            cap_h = len(cap_lines) * 1.25 * csize + 0.5 * csize
        box_h = max(ih - cap_h, 10.0)
        uri, px = image_data_uri(source, mime)
        if fit == "contain" and px and px[0] > 0 and px[1] > 0:
            scale = min(iw / px[0], box_h / px[1])
            w, h = px[0] * scale, px[1] * scale
        else:
            w, h = iw, box_h
        x = ix if align == "left" else (ix + iw - w if align == "right" else ix + (iw - w) / 2)
        free = box_h - h
        y = iy if valign == "top" else (iy + free if valign == "bottom" else iy + free / 2)
        self.addImage(uri, x, y, w, h, fit=fit, opacity=opacity, smooth=smooth)
        if cap_lines:
            self.used_fonts.add(font)
            cap_w = max((text_width(ln, csize, font=font) for ln in cap_lines), default=0.0)
            half_cw = min(iw / 2.0, cap_w / 2.0)
            cap_cx = min(ix + iw - half_cw, max(ix + half_cw, x + w / 2.0))
            self.contents.extend(
                _svg_caption_lines(cap_lines, prefix, body, cap_cx, y + h + 0.5 * csize, csize, s.muted_color, font)
            )
        return x, y, w, h

    def addTable(
        self,
        data: Any,
        row: int = 0,
        col: int = 0,
        rowspan: int = 1,
        colspan: int = 1,
        *,
        title: str | None = None,
        caption: str | None = None,
        caption_position: CaptionPosition = "top",
        caption_size: Number | None = None,
        label: str | None = None,
        numbered: bool | None = None,
        headers: Sequence[str] | bool | None = None,
        columns: Sequence[str] | None = None,
        col_widths: Sequence[Number] | None = None,
        align: TableAlign | Sequence[TableAlign] | Mapping[Any, TableAlign] | None = None,
        decimals: int | None = 2,
        formats: Mapping[Any, Any] | Sequence[Any] | None = None,
        missing: str = "\u2014",
        fit_width: bool | Literal["auto"] = "auto",
        box_align: TableAlign = "center",
        valign: Literal["top", "center", "bottom"] = "center",
        card: bool = False,
        box_color: Color | None = None,
        border: Color | None = None,
        pad: Number | None = None,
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
    ) -> tuple[float, float, float, float]:
        """Draw a theme-aware vector SVG table inside grid cell(s) and return ``(x, y, width, height)``.

        Accepts DataFrames, column ``dict`` mappings, lists of row ``dict``
        mappings, or 2D sequences. Styling defaults to ``slide_style.table_style``
        and can be customized via ``style=TableStyle(...)`` or inline keyword
        overrides (``lines="booktabs" | "horizontal" | "grid" | "outer" | "none"``,
        ``header_fill``, ``stripe_fill``, ``line_color``, ``thickness``,
        ``bold_rows``, etc.). When ``caption`` or ``label`` is provided,
        ``Table N:`` numbering is applied automatically according to the slide or
        presentation ``numbering`` mode.
        """
        s = self.slide_style
        resolved_tfont = resolve_font(font)
        ix, iy, iw, ih = self._prepareTextCell(row, col, rowspan, colspan, title, card, box_color, border, pad, font=resolved_tfont)
        prefix, body = self._allocateItemCaption("table", caption, label, numbered)
        norm = normalize_table(
            data,
            headers=headers,
            columns=columns,
            align=align,
            decimals=decimals,
            formats=formats,
            missing=missing,
        )
        base_style = s.table_style if style is None else style
        resolved = resolve_table_style(
            base_style,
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
                "font": resolved_tfont,
                "pad_x": pad_x,
                "pad_y": pad_y,
            },
        )
        anchor_map: dict[str, Literal["start", "middle", "end"]] = {
            "left": "start",
            "center": "middle",
            "right": "end",
        }
        base_map: dict[str, Literal["hanging", "middle", "text-top"]] = {
            "top": "hanging",
            "center": "middle",
            "bottom": "text-top",
        }
        if isinstance(fit_width, str):
            if fit_width.strip().lower() != "auto":
                raise ValueError(f"fit_width must be True, False or 'auto', got {fit_width!r}")
            tfont_measure = resolved_tfont or self.default_font or DEFAULT_FONT
            nat_w = sum(_compute_column_widths(norm, resolved, tfont_measure, None, col_widths))
            eff_tbl_w: float | None = (
                iw if nat_w >= iw else min(iw, round(max(nat_w * 1.28, nat_w + 28.0 * norm.ncols), 2))
            )
        else:
            eff_tbl_w = iw if fit_width else None

        tx = ix if box_align == "left" else (ix + iw if box_align == "right" else ix + iw / 2.0)
        ty = iy if valign == "top" else (iy + ih if valign == "bottom" else iy + ih / 2.0)
        csize = float(0.75 * s.body_size if caption_size is None else caption_size)
        dw, dh = render_svg_table(
            self,
            norm,
            tx,
            ty,
            width=eff_tbl_w,
            height=ih,
            col_widths=col_widths,
            baseline=base_map.get(valign, "middle"),
            anchor=anchor_map.get(box_align, "middle"),
            style=resolved,
            bold_rows=bold_rows,
            row_fills=row_fills,
            caption=body,
            caption_prefix=prefix,
            caption_position=caption_position,
            caption_size=csize,
            caption_color=s.muted_color,
        )
        bx = tx if box_align == "left" else (tx - dw if box_align == "right" else tx - dw / 2.0)
        by = ty if valign == "top" else (ty - dh if valign == "bottom" else ty - dh / 2.0)
        return bx, by, dw, dh
