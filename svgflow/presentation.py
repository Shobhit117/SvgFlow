"""Single-file HTML slide decks built from SvgFlow figures, plots and flows.

Every :class:`Slide` is a :class:`~svgflow.Figure` (and therefore a single SVG
:class:`~svgflow.Canvas`) preset to presentation dimensions, with helpers for
headers, wrapped bullet lists, text cards, subplots and flow diagrams.
:class:`Presentation` bundles a sequence of slides into **one** dependency-free
HTML file with keyboard/button navigation, a direct-jump slide menu, a
thumbnail overview grid and browser print-to-PDF support.
"""

from __future__ import annotations

import os
from subprocess import CalledProcessError, run
import tempfile
from typing import Any, Literal, Sequence, TypeAlias
from xml.sax.saxutils import escape as xml_escape

from .canvas import Canvas, Color, ExportType, Figure, Flow, FlowStyle, Number, PlotStyle, font_face_css
from .external_figures import ExecutablePaths, uniquify_svg_ids
from .html_report import build_html_page, svg_field
from .inkscape_fonts import inkscape_font_env
from .text_metrics import get_font

SlideThemeName: TypeAlias = Literal[
    "default",
    "slate",
    "ocean",
    "forest",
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
}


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
        plot_style: PlotStyle | None = None,
        flow_style: FlowStyle | None = None,
    ) -> None:
        """Configure colors, text sizes, grid margins and child plot/flow defaults."""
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
        self.plot_style = plot_style if plot_style is not None else PlotStyle.scaled(14)
        self.flow_style = (
            flow_style
            if flow_style is not None
            else FlowStyle.theme("ocean", text_size=16, node_shape=("rectangle", 56, 140, 10))
        )

    @classmethod
    def themes(cls) -> list[str]:
        """Return all built-in slide theme preset names."""
        return list(SLIDE_THEMES)

    @classmethod
    def theme(cls, name: SlideThemeName = "default", **overrides: Any) -> "SlideStyle":
        """Build a :class:`SlideStyle` from a named preset in :data:`SLIDE_THEMES`.

        Available presets include light themes (``"default"``, ``"slate"``,
        ``"ocean"``, ``"forest"``, ``"lavender"``, ``"rose"``, ``"warm"``,
        ``"paper"``, ``"nord"``, ``"solarized"``, ``"minimal"``) and dark
        themes (``"midnight"``, ``"carbon"``, ``"dracula"``). Any keyword
        ``overrides`` replace preset fields.
        """
        if name not in SLIDE_THEMES:
            raise ValueError(f"unknown slide theme {name!r}; available themes: {', '.join(SLIDE_THEMES)}")
        raw = dict(SLIDE_THEMES[name])
        palette = raw.pop("plot_palette", "default")
        plot_overrides = raw.pop("plot_overrides", {})
        flow_theme = raw.pop("flow_theme", "ocean")
        raw.setdefault("plot_style", PlotStyle.theme(palette, base_size=14, **plot_overrides))
        raw.setdefault("flow_style", FlowStyle.theme(flow_theme, text_size=16, node_shape=("rectangle", 56, 140, 10)))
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


def _resolve_style(style: SlideStyle | SlideThemeName | None, theme: SlideThemeName | None = None) -> SlideStyle:
    """Normalize ``style`` / ``theme`` into a :class:`SlideStyle`."""
    if theme is not None and style is not None:
        raise ValueError("pass either theme or style, not both")
    chosen = theme if theme is not None else style
    if chosen is None:
        return SlideStyle()
    if isinstance(chosen, str):
        return SlideStyle.theme(chosen)  # type: ignore[arg-type]
    if isinstance(chosen, SlideStyle):
        return chosen
    raise TypeError("style must be a SlideStyle, a theme name string, or None")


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
        wspace: Number | None = None,
        hspace: Number | None = None,
        padding: Number | None = None,
        width_ratios: Sequence[Number] | None = None,
        height_ratios: Sequence[Number] | None = None,
        show_rule: bool = True,
        footer: str | None = None,
        tooltips: bool = True,
        executables: ExecutablePaths | None = None,
    ) -> None:
        """Create a slide with an optional header band and a ``rows`` x ``cols`` content grid."""
        s = _resolve_style(style, theme)
        pad = s.padding if padding is None else padding
        ws = s.wspace if wspace is None else wspace
        hs = s.hspace if hspace is None else hspace
        self._validateGridArgs(rows, cols, width_ratios, height_ratios)

        Canvas.__init__(self, height, width, background=s.background, executables=executables)
        self.slide_style = s
        self.style = s.plot_style
        self.tooltips = bool(tooltips)
        self.title = title
        self.subtitle = subtitle

        top = float(pad)
        max_w = max(width - 2 * pad, 40)
        if title:
            _, th = self.addText(
                title,
                pad,
                top,
                color=s.title_color,
                size=s.title_size,
                weight="bold",
                anchor="start",
                baseline="hanging",
                valign="top",
                line_height=1.18,
                max_width=max_w,
            )
            top += th
        if subtitle:
            if title:
                top += 0.22 * s.subtitle_size
            _, sh = self.addText(
                subtitle,
                pad,
                top,
                color=s.subtitle_color,
                size=s.subtitle_size,
                anchor="start",
                baseline="hanging",
                valign="top",
                line_height=1.25,
                max_width=max_w,
            )
            top += sh
        if title or subtitle:
            if show_rule and s.rule_color and s.rule_color != "none":
                rule_y = top + 0.36 * s.title_size
                self.addLine(pad, rule_y, width - pad, rule_y, color=s.rule_color, thickness=1.5)
                accent_end = min(pad + 56, width - pad)
                self.addLine(pad, rule_y, accent_end, rule_y, color=s.accent_color, thickness=3.5)
                top = rule_y + 0.58 * s.title_size
            else:
                top += 0.5 * s.title_size

        bottom = float(pad)
        if footer:
            fsize = max(12, round(0.65 * s.body_size, 1))
            self.addText(
                footer,
                pad,
                height - 0.52 * pad,
                color=s.muted_color,
                size=fsize,
                anchor="start",
                baseline="middle",
            )
            bottom = max(bottom, 0.9 * pad + fsize)

        self._initGrid(top, rows, cols, ws, hs, pad, width_ratios, height_ratios, bottom=bottom)

    def subflow(
        self,
        row: int = 0,
        col: int = 0,
        rowspan: int = 1,
        colspan: int = 1,
        *,
        style: FlowStyle | None = None,
        background: Color | None = None,
    ) -> Flow:
        """Create a :class:`~svgflow.Flow` in the given cell(s), defaulting to the slide's flow style."""
        return Figure.subflow(
            self,
            row,
            col,
            rowspan,
            colspan,
            style=self.slide_style.flow_style if style is None else style,
            background=background,
        )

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
    ) -> tuple[float, float, float, float]:
        """Claim a cell, optionally draw a card box and section heading, and return inner ``(x, y, w, h)``."""
        s = self.slide_style
        x, y, w, h, cells = self._claimCells(row, col, rowspan, colspan)
        for cell in cells:
            self._occupied[cell] = -1
        use_card = card or box_color is not None or border is not None
        if use_card:
            fill = s.card_color if box_color is None else box_color
            stroke = s.card_border if border is None else border
            self.addRectangle(h, w, x, y, color=fill, border=stroke, thickness=1.5, corner_radius=12)
        inner_pad = (24 if use_card else 4) if pad is None else float(pad)
        ix = x + inner_pad
        iy = y + inner_pad
        iw = max(w - 2 * inner_pad, 20.0)
        ih = max(h - 2 * inner_pad, 20.0)
        if title:
            _, th = self.addText(
                title,
                ix,
                iy,
                color=s.title_color,
                size=s.heading_size,
                weight="bold",
                anchor="start",
                baseline="hanging",
                valign="top",
                line_height=1.2,
                max_width=iw,
            )
            gap = 0.55 * s.heading_size
            iy += th + gap
            ih = max(ih - th - gap, 10.0)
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
        line_height: Number | None = None,
        item_gap: Number | None = None,
        card: bool = False,
        box_color: Color | None = None,
        border: Color | None = None,
        pad: Number | None = None,
    ) -> float:
        """Draw a word-wrapped (optionally nested) bullet list inside grid cell(s).

        Each element of ``items`` is either a text value or a ``(text, sub_items)``
        2-tuple for nested bullets. Pass ``card=True`` to enclose the cell in a
        themed rounded card and ``title`` for a bold heading above the list.
        Returns the y coordinate just below the last bullet.
        """
        s = self.slide_style
        ix, iy, iw, _ = self._prepareTextCell(row, col, rowspan, colspan, title, card, box_color, border, pad)
        base_size = float(s.body_size if size is None else size)
        fg = s.text_color if color is None else color
        bcol = s.accent_color if bullet_color is None else bullet_color
        lh = float(s.line_height if line_height is None else line_height)
        gap = float(0.48 * base_size if item_gap is None else item_gap)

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
                lines = self._textLines(label, cur_size, self.default_font, False, False, avail_w)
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
                    line_height=lh,
                )
                cur_y += bh + (0.55 * gap if children else gap)
                if children:
                    cur_y = draw_list(children, cur_y, depth + 1)
            return cur_y

        return draw_list(items, iy, 0)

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
        align: Literal["left", "center", "right"] = "left",
        valign: Literal["top", "center", "bottom"] = "top",
        line_height: Number | None = None,
        card: bool = False,
        box_color: Color | None = None,
        border: Color | None = None,
        pad: Number | None = None,
    ) -> tuple[float, float]:
        """Draw word-wrapped paragraph text (or a callout/metric card) inside grid cell(s).

        ``text`` may be a string (``\\n\\n`` separates paragraphs) or a sequence
        of paragraph strings. Returns ``(max_line_width, total_text_height)``.
        """
        s = self.slide_style
        ix, iy, iw, ih = self._prepareTextCell(row, col, rowspan, colspan, title, card, box_color, border, pad)
        fsize = float(s.body_size if size is None else size)
        fg = s.text_color if color is None else color
        lh = float(s.line_height if line_height is None else line_height)
        bold = weight in ("bold", 700, "700")
        paragraphs = [str(text)] if isinstance(text, str) else [str(p) for p in text]
        expanded: list[str] = []
        for p in paragraphs:
            parts = p.split("\n\n") if "\n\n" in p else [p]
            expanded.extend(parts)

        para_blocks = [self._textLines(p, fsize, self.default_font, bold, False, iw) for p in expanded]
        para_gap = 0.55 * fsize
        total_h = sum(len(b) * lh * fsize for b in para_blocks) + para_gap * max(len(para_blocks) - 1, 0)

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
                line_height=lh,
            )
            max_w = max(max_w, bw)
            cur_y += bh + para_gap
        return max_w, total_h


# --------------------------------------------------------------------------- #
# Single-file HTML presentation viewer
# --------------------------------------------------------------------------- #

_DECK_CSS = """
:root { --stage:#1e293b; --bar:#0f172a; --fg:#f8fafc; --muted:#94a3b8; --line:#334155; --accent:#3b82f6; }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
html, body { height: 100%; margin: 0; font-family: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; background: var(--stage); color: var(--fg); overflow: hidden; }
body { display: flex; flex-direction: column; }
.sf-stage { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; padding: 18px 24px; container-type: size; overflow: hidden; }
.sf-deck { width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; }
.sf-slide { display: none; flex-direction: column; align-items: center; margin: 0; }
.sf-deck:not(.sf-grid) .sf-slide.sf-active { display: flex; width: 100%; max-width: calc((100vh - 86px) * var(--w) / var(--h)); }
@supports (width: 100cqw) {
  .sf-deck:not(.sf-grid) .sf-slide.sf-active { max-width: none; width: min(100cqw, calc(100cqh * var(--w) / var(--h))); }
}
.sf-frame { width: 100%; border-radius: 8px; overflow: hidden; box-shadow: 0 18px 42px rgba(0,0,0,.38); background: transparent; }
.sf-frame svg { display: block; width: 100%; height: auto; }
.sf-caption { display: none; }

/* Overview thumbnail grid */
.sf-stage.sf-grid-stage { align-items: stretch; overflow-y: auto; container-type: normal; padding: 24px 32px; }
.sf-deck.sf-grid { height: auto; display: grid; gap: 20px; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); align-content: start; }
.sf-deck.sf-grid .sf-slide { display: flex; cursor: pointer; padding: 8px; border-radius: 10px; border: 2px solid transparent; transition: transform .12s, border-color .12s, background .12s; }
.sf-deck.sf-grid .sf-slide:hover { transform: translateY(-2px); background: rgba(255,255,255,.05); }
.sf-deck.sf-grid .sf-slide.sf-active { border-color: var(--accent); background: rgba(59,130,246,.12); }
.sf-deck.sf-grid .sf-frame { box-shadow: 0 6px 16px rgba(0,0,0,.28); border-radius: 6px; pointer-events: none; }
.sf-deck.sf-grid .sf-caption { display: flex; gap: 8px; width: 100%; padding: 8px 2px 2px; font-size: .82rem; color: var(--fg); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sf-deck.sf-grid .sf-num { color: var(--muted); font-weight: 600; flex-shrink: 0; }

/* Bottom HUD bar */
.sf-bar { height: 48px; flex-shrink: 0; display: flex; align-items: center; justify-content: center; gap: 8px; padding: 0 16px; background: var(--bar); border-top: 1px solid var(--line); user-select: none; transition: opacity .25s; }
.sf-bar button, .sf-bar select { font: inherit; font-size: .86rem; height: 32px; color: var(--fg); background: #1e293b; border: 1px solid var(--line); border-radius: 6px; cursor: pointer; }
.sf-bar button { padding: 0 11px; display: inline-flex; align-items: center; justify-content: center; gap: 5px; }
.sf-bar button:hover:not(:disabled), .sf-bar select:hover { border-color: #64748b; background: #273549; }
.sf-bar button:disabled { opacity: .38; cursor: default; }
.sf-bar button[aria-pressed="true"] { border-color: var(--accent); color: #93c5fd; background: rgba(59,130,246,.18); }
.sf-bar select { padding: 0 10px; min-width: 13rem; max-width: min(26rem, 52vw); }
.sf-sep { width: 1px; height: 20px; background: var(--line); margin: 0 4px; }
.sf-progress { position: fixed; left: 0; bottom: 0; height: 2px; background: var(--accent); transition: width .18s ease; pointer-events: none; }

/* Fullscreen polish */
:fullscreen .sf-stage { padding: 0; background: #000; }
:fullscreen .sf-frame { border-radius: 0; box-shadow: none; }
:fullscreen .sf-bar { position: fixed; bottom: 14px; left: 50%; transform: translateX(-50%); border: 1px solid var(--line); border-radius: 10px; background: rgba(15,23,42,.88); backdrop-filter: blur(6px); box-shadow: 0 8px 24px rgba(0,0,0,.45); }
:fullscreen.sf-idle { cursor: none; }
:fullscreen.sf-idle .sf-bar { opacity: 0; pointer-events: none; }

/* Browser Ctrl+P -> vector PDF */
@media print {
  html, body { height: auto; overflow: visible; background: #fff; }
  .sf-stage, .sf-deck { display: block; padding: 0; height: auto; overflow: visible; }
  .sf-bar, .sf-progress, .sf-caption { display: none !important; }
  .sf-slide, .sf-deck:not(.sf-grid) .sf-slide.sf-active, .sf-deck.sf-grid .sf-slide {
    display: block !important; width: 100% !important; max-width: none !important;
    padding: 0 !important; border: none !important; break-after: page; page-break-after: always;
  }
  .sf-slide:last-child { break-after: auto; page-break-after: auto; }
  .sf-frame { border-radius: 0; box-shadow: none; }
}
"""

_DECK_JS = r"""
(function () {
  "use strict";
  var SF = window.__sf;
  var DATA = SF.data;
  var stage = document.getElementById("sf-stage");
  var deck = document.getElementById("sf-deck");
  var prevBtn = document.getElementById("sf-prev");
  var nextBtn = document.getElementById("sf-next");
  var jump = document.getElementById("sf-jump");
  var gridBtn = document.getElementById("sf-grid-btn");
  var zoomBtn = document.getElementById("sf-zoom-btn");
  var cpPngBtn = document.getElementById("sf-cppng-btn");
  var dlPngBtn = document.getElementById("sf-dlpng-btn");
  var dlBtn = document.getElementById("sf-dl-btn");
  var fsBtn = document.getElementById("sf-fs-btn");
  var prog = document.getElementById("sf-progress");
  var slides = DATA.slides, total = slides.length, cur = 0, gridOpen = false, idleTimer = null;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function slideBaseName(idx) {
    var s = slides[idx]; if (!s) return "slide";
    return ["slide", String(idx + 1)].concat(s.t ? [s.t] : []).join("_").replace(/[^\w.-]+/g, "_").replace(/^_+|_+$/g, "") || "slide";
  }

  function slideTitle(idx) {
    var s = slides[idx]; if (!s) return "Slide";
    return "Slide " + (idx + 1) + (s.t ? " \u00b7 " + s.t : "");
  }

  // Run fn(svg) with a slide's markup, decoding it first when compressed.
  function withSlideSvg(idx, fn) {
    var s = slides[idx]; if (!s) return;
    SF.withSvgs([s], function (svgs) { fn(svgs[0]); });
  }

  var cards = slides.map(function (s, i) {
    var art = el("article", "sf-slide");
    art.style.setProperty("--w", s.w);
    art.style.setProperty("--h", s.h);
    art.dataset.index = String(i);
    var frame = el("div", "sf-frame");
    art._frame = frame;
    frame.addEventListener("dblclick", function (e) {
      if (gridOpen || typeof s.s !== "string") return;
      if (e.target && e.target.closest && e.target.closest(".sf-leg-hit")) return;
      var svgEl = frame.querySelector("svg");
      var focus = svgEl ? SF.focusBoxFromEvent(svgEl, e) : null;
      SF.openLightbox(s.s, slideTitle(i), focus, slideBaseName(i));
    });
    var cap = el("div", "sf-caption");
    cap.append(el("span", "sf-num", (i + 1) + "."), el("span", null, s.t || "Slide " + (i + 1)));
    art.append(frame, cap);
    art.addEventListener("click", function () {
      if (gridOpen) { setGrid(false); go(i); }
    });
    deck.appendChild(art);

    var label = (i + 1) + " / " + total + (s.t ? " \u00b7 " + s.t : "");
    jump.appendChild(new Option(label, String(i)));
    return art;
  });

  function setGrid(open) {
    gridOpen = !!open;
    deck.classList.toggle("sf-grid", gridOpen);
    stage.classList.toggle("sf-grid-stage", gridOpen);
    gridBtn.setAttribute("aria-pressed", String(gridOpen));
    if (gridOpen && cards[cur]) cards[cur].scrollIntoView({ block: "nearest" });
  }

  function writeHash() {
    var h = "#slide=" + (cur + 1);
    try { history.replaceState(null, "", h); } catch (e) {}
  }

  function go(index) {
    if (!total) return;
    cur = Math.max(0, Math.min(total - 1, index));
    cards.forEach(function (c, i) { c.classList.toggle("sf-active", i === cur); });
    jump.value = String(cur);
    prevBtn.disabled = cur <= 0;
    nextBtn.disabled = cur >= total - 1;
    prog.style.width = ((cur + 1) / total * 100).toFixed(2) + "%";
    writeHash();
  }

  function openCurrentZoom() {
    var idx = cur;
    withSlideSvg(idx, function (svg) { SF.openLightbox(svg, slideTitle(idx), null, slideBaseName(idx)); });
  }

  function toggleFullscreen() {
    if (!document.fullscreenElement) {
      if (document.documentElement.requestFullscreen) document.documentElement.requestFullscreen().catch(function () {});
    } else if (document.exitFullscreen) {
      document.exitFullscreen().catch(function () {});
    }
  }

  function bumpActivity() {
    document.documentElement.classList.remove("sf-idle");
    clearTimeout(idleTimer);
    if (document.fullscreenElement) {
      idleTimer = setTimeout(function () { document.documentElement.classList.add("sf-idle"); }, 2400);
    }
  }

  prevBtn.addEventListener("click", function () { setGrid(false); go(cur - 1); });
  nextBtn.addEventListener("click", function () { setGrid(false); go(cur + 1); });
  jump.addEventListener("change", function () { setGrid(false); go(parseInt(jump.value, 10) || 0); jump.blur(); });
  gridBtn.addEventListener("click", function () { setGrid(!gridOpen); });
  zoomBtn.addEventListener("click", openCurrentZoom);
  cpPngBtn.addEventListener("click", function () { var i = cur; withSlideSvg(i, function (svg) { SF.copyPng(svg, slideBaseName(i), cpPngBtn); }); });
  dlPngBtn.addEventListener("click", function () { var i = cur; withSlideSvg(i, function (svg) { SF.downloadPng(svg, slideBaseName(i), dlPngBtn); }); });
  dlBtn.addEventListener("click", function () { var i = cur; withSlideSvg(i, function (svg) { SF.downloadSvg(svg, slideBaseName(i)); }); });
  fsBtn.addEventListener("click", toggleFullscreen);
  document.addEventListener("fullscreenchange", bumpActivity);
  document.addEventListener("mousemove", bumpActivity);

  document.addEventListener("keydown", function (e) {
    bumpActivity();
    if (SF.isLightboxOpen()) return;
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    var tag = e.target && e.target.tagName;
    if (tag === "SELECT" || tag === "INPUT" || tag === "TEXTAREA") return;
    if (e.key === "ArrowRight" || e.key === "ArrowDown" || e.key === "PageDown" || e.key === " ") {
      e.preventDefault(); setGrid(false); go(cur + 1);
    } else if (e.key === "ArrowLeft" || e.key === "ArrowUp" || e.key === "PageUp" || e.key === "Backspace") {
      e.preventDefault(); setGrid(false); go(cur - 1);
    } else if (e.key === "Home") {
      e.preventDefault(); setGrid(false); go(0);
    } else if (e.key === "End") {
      e.preventDefault(); setGrid(false); go(total - 1);
    } else if (e.key === "g" || e.key === "G") {
      e.preventDefault(); setGrid(!gridOpen);
    } else if (e.key === "z" || e.key === "Z") {
      e.preventDefault(); openCurrentZoom();
    } else if (e.key === "Escape" && gridOpen) {
      e.preventDefault(); setGrid(false);
    } else if (e.key === "f" || e.key === "F") {
      e.preventDefault(); toggleFullscreen();
    }
  });

  var touchX = null, touchY = null;
  stage.addEventListener("touchstart", function (e) {
    if (e.touches.length === 1) { touchX = e.touches[0].clientX; touchY = e.touches[0].clientY; }
  }, { passive: true });
  stage.addEventListener("touchend", function (e) {
    if (touchX === null || gridOpen) return;
    var dx = e.changedTouches[0].clientX - touchX, dy = e.changedTouches[0].clientY - touchY;
    touchX = touchY = null;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) go(cur + (dx < 0 ? 1 : -1));
  }, { passive: true });

  function readHash() {
    var n = parseInt(new URLSearchParams(location.hash.slice(1)).get("slide"), 10);
    return (!isNaN(n) && n >= 1) ? n - 1 : 0;
  }
  window.addEventListener("hashchange", function () { go(readHash()); });
  var first = readHash();
  go(first);
  // Fill slide frames, starting with the slide being shown. Plain decks fill
  // synchronously; compressed decks decode each slide in the background.
  var order = [];
  for (var k = 0; k < total; k++) order.push((Math.min(first, total - 1) + k) % total);
  order.forEach(function (idx) {
    var frame = cards[idx]._frame;
    SF.withSvgs([slides[idx]], function (svgs) { frame.innerHTML = svgs[0]; }, function (err) {
      frame.textContent = "Could not load slide: " + (err && err.message || err);
    });
  });
})();
"""

_DECK_BODY = (
    '<main class="sf-stage" id="sf-stage"><div class="sf-deck" id="sf-deck"></div></main>\n'
    '<nav class="sf-bar" id="sf-bar" aria-label="Slide controls">'
    '<button type="button" id="sf-prev" title="Previous slide (\u2190)">\u2039</button>'
    '<select id="sf-jump" aria-label="Jump to slide"></select>'
    '<button type="button" id="sf-next" title="Next slide (\u2192)">\u203a</button>'
    '<span class="sf-sep"></span>'
    '<button type="button" id="sf-grid-btn" aria-pressed="false" title="Slide overview (G)">\u229e Slides</button>'
    '<button type="button" id="sf-zoom-btn" title="Expand & pan/zoom (Z or double-click plot)">\u2922 Zoom</button>'
    '<span class="sf-sep"></span>'
    '<button type="button" id="sf-cppng-btn" title="Copy current slide as high-DPI PNG">\u29c9 PNG</button>'
    '<button type="button" id="sf-dlpng-btn" title="Download current slide as PNG">\u2913 PNG</button>'
    '<button type="button" id="sf-dl-btn" title="Download current slide as SVG">\u2913 SVG</button>'
    '<button type="button" id="sf-fs-btn" title="Toggle fullscreen (F)">\u26f6</button>'
    "</nav>\n"
    '<div class="sf-progress" id="sf-progress"></div>'
)


class Presentation:
    """A self-contained HTML slide deck of SVG :class:`Slide` figures.

    Build slides with :meth:`addTitleSlide` and :meth:`addSlide` (or attach any
    existing :class:`~svgflow.Canvas`, :class:`~svgflow.Plot`,
    :class:`~svgflow.Figure` or :class:`~svgflow.Flow` via ``canvas=...``), then
    call :meth:`save` to write one standalone ``.html`` file with no external
    dependencies.
    """

    def __init__(
        self,
        title: str = "Presentation",
        *,
        subtitle: str | None = None,
        aspect: SlideAspect = "16:9",
        height: Number | None = None,
        width: Number | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        footer: str | None = None,
        tooltips: bool = True,
        executables: ExecutablePaths | None = None,
    ) -> None:
        """Create an empty deck with shared slide dimensions and default :class:`SlideStyle`."""
        if height is None or width is None:
            if aspect not in ASPECT_SIZES:
                raise ValueError(f"unknown aspect {aspect!r}; choose one of {tuple(ASPECT_SIZES)} or pass height and width")
            default_h, default_w = ASPECT_SIZES[aspect]
            height = default_h if height is None else height
            width = default_w if width is None else width
        if height <= 0 or width <= 0:
            raise ValueError("slide height and width must be positive")
        self.title = title
        self.subtitle = subtitle
        self.height = height
        self.width = width
        self.style = _resolve_style(style, theme)
        self.footer = footer
        self.tooltips = bool(tooltips)
        self.executables = executables
        self._slides: list[ tuple[str | None, Canvas] ] = []

    @property
    def slides(self) -> list[Canvas]:
        """All slide canvases in presentation order."""
        return [canvas for _, canvas in self._slides]

    def __len__(self) -> int:
        """Number of slides in the deck."""
        return len(self._slides)

    def addTitleSlide(
        self,
        title: str | None = None,
        subtitle: str | None = None,
        *,
        meta: str | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
    ) -> Slide:
        """Append and return a centered title or section-divider slide.

        When ``title`` is omitted, ``self.title`` (and ``self.subtitle``) are
        used. ``meta`` adds an optional author/date line below the subtitle.
        """
        s = self.style if (style is None and theme is None) else _resolve_style(style, theme)
        main_title = self.title if title is None else title
        sub = (self.subtitle if title is None else None) if subtitle is None else subtitle

        slide = Slide(
            self.height,
            self.width,
            rows=1,
            cols=1,
            style=s,
            show_rule=False,
            tooltips=self.tooltips,
            executables=self.executables,
        )
        slide.title = main_title
        slide.subtitle = sub

        pad = s.padding
        max_w = max(self.width - 2.4 * pad, 80)
        cx = self.width / 2
        tsize = round(1.42 * s.title_size, 1)
        ssize = round(1.22 * s.subtitle_size, 1)
        msize = round(0.85 * s.body_size, 1)

        title_lines = slide._textLines(main_title, tsize, slide.default_font, True, False, max_w) if main_title else []
        sub_lines = slide._textLines(sub, ssize, slide.default_font, False, False, max_w) if sub else []
        meta_lines = slide._textLines(meta, msize, slide.default_font, False, False, max_w) if meta else []

        th = len(title_lines) * 1.18 * tsize
        sh = len(sub_lines) * 1.3 * ssize
        mh = len(meta_lines) * 1.3 * msize
        total = th + (26 + sh if sub_lines else 0) + (28 + mh if meta_lines else 0) + 22
        y = max(pad, (self.height - total) / 2)

        # Short centered accent bar above the main title.
        slide.addLine(cx - 36, y, cx + 36, y, color=s.accent_color, thickness=4.5)
        y += 24
        if title_lines:
            slide.addText(
                title_lines,
                cx,
                y,
                color=s.title_color,
                size=tsize,
                weight="bold",
                anchor="middle",
                baseline="hanging",
                valign="top",
                line_height=1.18,
            )
            y += th
        if sub_lines:
            y += 20
            slide.addText(
                sub_lines,
                cx,
                y,
                color=s.subtitle_color,
                size=ssize,
                anchor="middle",
                baseline="hanging",
                valign="top",
                line_height=1.3,
            )
            y += sh
        if meta_lines:
            y += 28
            slide.addText(
                meta_lines,
                cx,
                y,
                color=s.muted_color,
                size=msize,
                anchor="middle",
                baseline="hanging",
                valign="top",
                line_height=1.3,
            )

        self._slides.append((main_title, slide))
        return slide

    def addSlide(
        self,
        title: str | None = None,
        *,
        subtitle: str | None = None,
        rows: int = 1,
        cols: int = 1,
        canvas: Canvas | None = None,
        width_ratios: Sequence[Number] | None = None,
        height_ratios: Sequence[Number] | None = None,
        wspace: Number | None = None,
        hspace: Number | None = None,
        padding: Number | None = None,
        show_rule: bool = True,
        footer: str | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        tooltips: bool | None = None,
    ) -> Slide:
        """Create, append and return a :class:`Slide` (or wrap an existing ``canvas``).

        Pass ``canvas`` (any :class:`~svgflow.Canvas`, :class:`~svgflow.Plot`,
        :class:`~svgflow.Figure` or :class:`~svgflow.Flow`) to embed an already
        drawn figure as a slide. If ``canvas`` is already a :class:`Slide` and
        no new ``title``/``subtitle`` is requested, it is appended directly.
        """
        if canvas is not None and not isinstance(canvas, Canvas):
            raise TypeError("canvas must be an svgflow Canvas (Canvas, Plot, Figure, Flow, Slide)")
        if isinstance(canvas, Slide) and title is None and subtitle is None:
            self._slides.append((canvas.title, canvas))
            return canvas

        s = self.style if (style is None and theme is None) else _resolve_style(style, theme)
        foot = self.footer if footer is None else (footer or None)
        slide = Slide(
            self.height,
            self.width,
            rows=1 if canvas is not None else rows,
            cols=1 if canvas is not None else cols,
            title=title,
            subtitle=subtitle,
            style=s,
            wspace=wspace,
            hspace=hspace,
            padding=padding,
            width_ratios=None if canvas is not None else width_ratios,
            height_ratios=None if canvas is not None else height_ratios,
            show_rule=show_rule,
            footer=foot,
            tooltips=self.tooltips if tooltips is None else tooltips,
            executables=self.executables,
        )
        if canvas is not None:
            slide.placeCanvas(canvas, 0, 0, fit=True)
        self._slides.append((title, slide))
        return slide

    def _payload(self, compress: bool = False) -> tuple[dict[str, Any], set[str]]:
        """Serialize every slide to ID-uniquified inline SVG and collect used fonts."""
        slides, fonts = [], set()
        for i, (label, canvas) in enumerate(self._slides):
            svg, used = canvas._svgDocument(embed_fonts=False)
            fonts |= used
            slides.append({
                "t": label or getattr(canvas, "title", None) or "",
                "w": canvas.width,
                "h": canvas.height,
                **svg_field(uniquify_svg_ids(svg, f"s{i}"), compress),
            })
        return {"title": self.title, "tooltips": self.tooltips, "slides": slides}, fonts

    def toHtml(self, *, compress: bool = True) -> str:
        """Return the complete single-file HTML presentation as a string.

        By default (``compress=True``) every slide's SVG is gzip-compressed and
        base64-encoded; the browser decompresses the slides on load (the
        current slide first). Requires ``DecompressionStream`` support
        (Chrome/Edge 80+, Firefox 113+, Safari 16.4+). Pass
        ``compress=False`` to embed plain, greppable SVG markup instead.
        """
        if not self._slides:
            raise ValueError("the presentation has no slides; call addTitleSlide or addSlide first")
        payload, fonts = self._payload(compress)
        print_page = f"\n@media print {{ @page {{ size: {self.width}px {self.height}px; margin: 0; }} }}\n"
        return build_html_page(self.title, _DECK_CSS + print_page, fonts, _DECK_BODY, payload, _DECK_JS)

    def save(self, filename: str | os.PathLike[str], *, compress: bool = True) -> None:
        """Write :meth:`toHtml` to a UTF-8 ``.html`` file (parent directories must exist).

        Slides are gzip-compressed unless ``compress=False``; see :meth:`toHtml`.
        """
        with open(filename, "w", encoding="utf-8") as f:
            f.write(self.toHtml(compress=compress))

    def _multipageSvgDocument(self, embed_fonts: bool = True) -> tuple[str, set[str]]:
        """Assemble an Inkscape 1.2+ multi-page SVG document containing every slide."""
        if not self._slides:
            raise ValueError("the presentation has no slides; call addTitleSlide or addSlide first")
        w0, h0 = self._slides[0][1].width, self._slides[0][1].height
        pages: list[str] = []
        defs: list[str] = []
        groups: list[str] = []
        fonts: set[str] = set()
        separator = "\n<!--svgflow:defs-end-->\n"
        y_offset = 0.0

        for i, (label, canvas) in enumerate(self._slides):
            w, h = float(canvas.width), float(canvas.height)
            page_title = label or getattr(canvas, "title", None) or f"Slide {i + 1}"
            safe_label = xml_escape(str(page_title), {'"': "&quot;"})
            pages.append(
                f'    <inkscape:page x="0" y="{y_offset:.2f}" width="{w}" height="{h}" '
                f'id="sf_page_{i + 1}" inkscape:label="{safe_label}"/>'
            )
            sub_defs, sub_contents, sub_fonts = canvas._renderParts()
            fonts |= sub_fonts
            block = "\n".join(sub_defs) + separator + "\n".join(sub_contents)
            block = uniquify_svg_ids(block, f"s{i}")
            sub_defs_txt, sub_contents_txt = block.split(separator)
            clip_id = f"sf_page_clip_{i}"
            defs.append(f'<clipPath id="{clip_id}"><rect x="0" y="0" width="{w}" height="{h}"/></clipPath>')
            if sub_defs_txt:
                defs.append(sub_defs_txt)
            groups.append(
                f'<g transform="translate(0 {y_offset:.2f})" clip-path="url(#{clip_id})">\n'
                f"{sub_contents_txt}\n</g>"
            )
            y_offset += h + 100.0

        parts = [
            f'<svg width="{w0}" height="{h0}" viewBox="0 0 {w0} {h0}" '
            'xmlns="http://www.w3.org/2000/svg" '
            'xmlns:xlink="http://www.w3.org/1999/xlink" '
            'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
            'xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd">',
            "  <sodipodi:namedview>",
            *pages,
            "  </sodipodi:namedview>",
        ]
        font_css = font_face_css(fonts) if embed_fonts else ""
        if defs or font_css:
            parts.append("<defs>")
            if font_css:
                parts.append(f"<style>\n{font_css}\n</style>")
            parts.extend(defs)
            parts.append("</defs>")
        parts.extend(groups)
        parts.append("</svg>")
        return "\n".join(parts), fonts

    def toMultipageSvg(self, *, embed_fonts: bool = True) -> str:
        """Return an Inkscape 1.2+ multi-page SVG containing all slides as pages."""
        return self._multipageSvgDocument(embed_fonts=embed_fonts)[0]

    def export(self, filename: str | os.PathLike[str], export_type: Literal["pdf"] = "pdf") -> None:
        """Export the entire presentation to a multi-page vector PDF via Inkscape (1.2+).

        All slides are combined into a temporary multi-page SVG and converted in
        a single Inkscape invocation, exposing any registered file-backed fonts
        through a temporary fontconfig setup.
        """
        if export_type != "pdf":
            raise ValueError(f"unexpected export type: {export_type!r}; Presentation.export supports 'pdf'")
        svg_markup, fonts = self._multipageSvgDocument(embed_fonts=False)
        executables = self.executables or self._slides[0][1].executables or ExecutablePaths()
        out_path = os.path.abspath(os.fspath(filename))
        with tempfile.TemporaryDirectory() as temp_dir:
            svg_path = os.path.join(temp_dir, "deck.svg")
            with open(svg_path, "w", encoding="utf-8") as f:
                f.write(svg_markup)
            with inkscape_font_env([get_font(name) for name in sorted(fonts)], executables.inkscape) as env:
                try:
                    run(
                        [executables.inkscape, svg_path, "--export-type=pdf", f"--export-filename={out_path}"],
                        check=True,
                        capture_output=True,
                        env=env,
                    )
                except CalledProcessError as e:
                    raise RuntimeError(f"inkscape failed to export the presentation: {e.stderr.decode(errors='ignore')}")

