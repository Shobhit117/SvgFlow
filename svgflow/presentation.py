"""Single-file HTML slide decks built from SvgFlow figures, plots and flows.

Every :class:`Slide` is a :class:`~svgflow.Figure` (and therefore a single SVG
:class:`~svgflow.Canvas`) preset to presentation dimensions, with helpers for
headers, wrapped bullet lists, text cards, subplots and flow diagrams.
:class:`Presentation` bundles a sequence of slides into **one** dependency-free
HTML file with keyboard/button navigation, a direct-jump slide menu, a
thumbnail overview grid and browser print-to-PDF support.
"""

from __future__ import annotations

from contextlib import contextmanager
import html
import os
import re
from subprocess import CalledProcessError, run
import tempfile
from typing import Any, Iterable, Iterator, Literal, Mapping, Sequence, TypeAlias
from xml.sax.saxutils import escape as xml_escape

from .canvas import Canvas, Color, ExportType, Figure, Flow, FlowStyle, Number, PlotStyle, SvgBackend, font_face_css
from .external_figures import ExecutablePaths, tex2svg, uniquify_svg_ids
from .html_report import build_html_page, svg_field
from .images import image_data_uri
from .inkscape_fonts import inkscape_font_env
from .katex_bundle import (
    approx_math_plain_text,
    collect_math_tex,
    format_html_segments,
    has_math_tokens,
    measure_mixed_line_metrics,
    scan_markup_math_and_tips,
    split_math_tokens,
    strip_outer_math_delimiters,
    upgrade_svg_math_text,
)
from .numbering import (
    BibEntry,
    CaptionPosition,
    NumberingMode,
    RefBook,
    SectionRecord,
    format_url_label,
    normalize_numbering_mode,
)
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
        for eq in equations:
            svg_frag, w_raw, h_raw = tex2svg(eq, self.curr_latex_eq_num, backend=backend, executables=self.executables)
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


# --------------------------------------------------------------------------- #
# Single-file HTML presentation viewer
# --------------------------------------------------------------------------- #

_DECK_CSS = """
:root { --sf-font: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; --stage:#1e293b; --bar:#0f172a; --fg:#f8fafc; --muted:#94a3b8; --line:#334155; --accent:#3b82f6; }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
html, body { height: 100%; margin: 0; font-family: var(--sf-font); background: var(--stage); color: var(--fg); overflow: hidden; }
body { display: flex; flex-direction: column; }
.sf-stage { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; padding: clamp(10px, 2vmin, 28px) clamp(12px, 2.5vmin, 36px); container-type: size; overflow: hidden; }
.sf-deck { width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; }
.sf-slide { display: none; flex-direction: column; align-items: center; margin: 0; }
.sf-deck:not(.sf-grid) .sf-slide.sf-active { display: flex; width: 100%; max-width: calc((100vh - 86px) * var(--w) / var(--h)); }
@supports (width: 100cqw) {
  .sf-deck:not(.sf-grid) .sf-slide.sf-active { max-width: none; width: min(100cqw, calc(100cqh * var(--w) / var(--h))); }
}
.sf-frame { width: 100%; border-radius: 8px; overflow: hidden; box-shadow: 0 18px 42px rgba(0,0,0,.38); background: transparent; }
.sf-frame > svg { display: block; width: 100%; height: auto; }
.sf-frame svg .sf-toc-item { cursor: pointer; }
.sf-frame svg .sf-toc-item:hover rect.sf-toc-hit { fill: var(--accent); fill-opacity: .12; }
.sf-frame svg .sf-ref { cursor: pointer; text-decoration: underline; text-decoration-thickness: 1px; text-underline-offset: 2px; }
.sf-frame svg .sf-ref:hover { fill-opacity: .78; opacity: .78; }
.sf-frame svg .sf-cite { fill: var(--accent); color: var(--accent); cursor: pointer; }
.sf-frame svg foreignObject .sf-ref { color: var(--accent); font-weight: 550; }
.sf-frame svg a .sf-bib-link:hover { text-decoration: underline; fill-opacity: .8; }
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

/* Clean-stage mode (H key): hides bottom chrome even in windowed screen sharing */
body.sf-clean .sf-bar { display: none !important; }
body.sf-clean .sf-stage:not(.sf-grid-stage) { padding: clamp(6px, 1.1vmin, 16px) clamp(8px, 1.4vmin, 20px); }
body.sf-clean .sf-deck:not(.sf-grid) .sf-slide.sf-active { max-width: calc((100vh - 20px) * var(--w) / var(--h)); }
@supports (width: 100cqw) {
  body.sf-clean .sf-deck:not(.sf-grid) .sf-slide.sf-active { max-width: none; width: min(100cqw, calc(100cqh * var(--w) / var(--h))); }
}

/* Laser pointer (L key or remote beam from Presenter Console) */
body.sf-laser-on .sf-deck:not(.sf-grid) .sf-frame,
body.sf-laser-on .sf-deck:not(.sf-grid) .sf-frame * { cursor: none !important; }
.sf-laser {
  position: fixed; left: 0; top: 0; width: 12px; height: 12px; border-radius: 50%;
  background: radial-gradient(circle, #ffffff 0%, #ff3b30 42%, #dc2626 100%);
  box-shadow: 0 0 8px 3px rgba(239, 68, 68, .88), 0 0 20px 7px rgba(220, 38, 38, .48);
  pointer-events: none; z-index: 9985; will-change: transform;
}

/* Keyboard shortcuts modal (? key) */
.sf-help {
  position: fixed; inset: 0; z-index: 9988; display: flex; align-items: center; justify-content: center;
  background: rgba(15, 23, 42, .72); backdrop-filter: blur(4px);
}
.sf-help-card {
  width: min(460px, calc(100vw - 32px)); background: #0f172a; border: 1px solid #334155;
  border-radius: 12px; padding: 18px 22px; box-shadow: 0 20px 48px rgba(0, 0, 0, .5);
}
.sf-help-hdr { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; font-weight: 650; font-size: 1rem; }
.sf-help-hdr button { font: inherit; background: none; border: none; color: var(--muted); cursor: pointer; font-size: 1.05rem; padding: 2px 6px; }
.sf-help-hdr button:hover { color: var(--fg); }
.sf-help-grid { display: grid; grid-template-columns: auto 1fr; gap: 7px 16px; font-size: .85rem; align-items: baseline; }
.sf-kbd { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: .78rem; color: #93c5fd; background: #1e293b; border: 1px solid #334155; border-radius: 5px; padding: 2px 7px; white-space: nowrap; }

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
  .sf-bar, .sf-progress, .sf-caption, .sf-laser, .sf-help { display: none !important; }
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
  var cleanMode = false, laserMode = false, laserPos = null;
  var pWin = null, pUi = null;
  var timerElapsedMs = 0, timerStartedAt = null, timerInterval = null;

  var PRESENTER_CSS = [
    ":root { --bg:#0b1120; --panel:#111827; --card:#1e293b; --line:#334155; --fg:#f8fafc; --muted:#94a3b8; --accent:#3b82f6; }",
    "* { box-sizing: border-box; }",
    "[hidden] { display: none !important; }",
    "html, body { height: 100%; margin: 0; font-family: var(--sf-font, system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif); background: var(--bg); color: var(--fg); overflow: hidden; }",
    "body { display: flex; flex-direction: column; }",
    ".sfp-top { height: 52px; flex-shrink: 0; display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 0 16px; background: var(--panel); border-bottom: 1px solid var(--line); user-select: none; }",
    ".sfp-grp { display: flex; align-items: center; gap: 7px; }",
    ".sfp-timer { font-size: 1.25rem; font-weight: 700; font-variant-numeric: tabular-nums; letter-spacing: .02em; min-width: 4.4rem; }",
    ".sfp-clock { font-size: .84rem; color: var(--muted); font-variant-numeric: tabular-nums; margin-left: 4px; }",
    ".sfp-top button, .sfp-top select, .sfp-notes-hdr button { font: inherit; font-size: .82rem; height: 30px; padding: 0 10px; color: var(--fg); background: var(--card); border: 1px solid var(--line); border-radius: 6px; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; gap: 5px; white-space: nowrap; }",
    ".sfp-top button:hover:not(:disabled), .sfp-top select:hover, .sfp-notes-hdr button:hover { background: #273549; border-color: #64748b; }",
    ".sfp-top button:disabled { opacity: .38; cursor: default; }",
    ".sfp-top button[aria-pressed='true'] { border-color: #ef4444; color: #fecaca; background: rgba(239,68,68,.2); }",
    ".sfp-top button.sfp-clean-on { border-color: var(--accent); color: #bfdbfe; background: rgba(59,130,246,.2); }",
    ".sfp-top select { max-width: 18rem; }",
    ".sfp-main { flex: 1; min-height: 0; display: grid; grid-template-columns: 1.28fr 1fr; gap: 14px; padding: 14px 16px; }",
    ".sfp-left { min-height: 0; display: flex; flex-direction: column; gap: 12px; }",
    ".sfp-cur-card { flex: 1; min-height: 0; display: flex; flex-direction: column; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }",
    ".sfp-lbl-row { display: flex; justify-content: space-between; align-items: center; font-size: .74rem; font-weight: 650; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); margin-bottom: 8px; user-select: none; }",
    ".sfp-hint { font-weight: 400; text-transform: none; letter-spacing: 0; color: #64748b; }",
    ".sfp-cur-stage { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; container-type: size; overflow: hidden; }",
    ".sfp-svg-wrap { position: relative; width: min(100cqw, calc(100cqh * var(--w, 16) / var(--h, 9))); border-radius: 6px; overflow: hidden; box-shadow: 0 8px 24px rgba(0,0,0,.4); cursor: crosshair; user-select: none; touch-action: none; }",
    ".sfp-svg-wrap > div > svg, .sfp-svg-wrap > svg { display: block; width: 100%; height: auto; pointer-events: none; }",
    ".sfp-laser { position: absolute; left: 0; top: 0; width: 10px; height: 10px; border-radius: 50%; background: radial-gradient(circle, #fff 0%, #ff3b30 45%, #dc2626 100%); box-shadow: 0 0 7px 2px rgba(239,68,68,.9); pointer-events: none; transform: translate(-50%, -50%); }",
    ".sfp-next-card { height: 148px; flex-shrink: 0; display: flex; align-items: center; gap: 14px; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }",
    ".sfp-next-thumb { height: 124px; aspect-ratio: var(--w, 16) / var(--h, 9); border-radius: 5px; overflow: hidden; background: #0f172a; border: 1px solid var(--line); display: flex; align-items: center; justify-content: center; flex-shrink: 0; }",
    ".sfp-next-thumb > svg { display: block; width: 100%; height: auto; pointer-events: none; }",
    ".katex svg { display: block; position: absolute; width: 100%; height: inherit; max-width: none; max-height: none; pointer-events: none; }",
    ".sfp-next-meta { min-width: 0; display: flex; flex-direction: column; gap: 4px; }",
    ".sfp-next-title { font-size: .92rem; font-weight: 600; color: var(--fg); overflow: hidden; text-overflow: ellipsis; }",
    ".sfp-end { font-size: .82rem; color: var(--muted); font-style: italic; }",
    ".sfp-notes-card { min-height: 0; display: flex; flex-direction: column; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 12px 16px; }",
    ".sfp-notes-hdr { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding-bottom: 10px; border-bottom: 1px solid var(--line); margin-bottom: 10px; user-select: none; }",
    ".sfp-notes-hdr button { height: 26px; padding: 0 8px; font-size: .76rem; }",
    ".sfp-notes-sub { font-size: .85rem; font-weight: 600; color: #cbd5e1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }",
    ".sfp-notes-body { flex: 1; min-height: 0; overflow-y: auto; font-size: 1.08rem; line-height: 1.6; color: #f1f5f9; white-space: pre-wrap; word-break: break-word; padding-right: 4px; }",
    ".sfp-notes-empty { color: #64748b; font-style: italic; }"
  ].join("\n");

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
    var capTtl = el("span");
    SF.setRichText(capTtl, s.t || "Slide " + (i + 1));
    cap.append(el("span", "sf-num", (i + 1) + "."), capTtl);
    art.append(frame, cap);
    art.addEventListener("click", function () {
      if (gridOpen) { setGrid(false); go(i); }
    });
    deck.appendChild(art);

    var optTitle = s.pt || s.t;
    var label = (i + 1) + " / " + total + (optTitle ? " \u00b7 " + optTitle : "");
    jump.appendChild(new Option(label, String(i)));
    return art;
  });

  // ---- Clean-stage toggle (H), Laser Pointer (L), and Shortcut Help (?) ----
  var laserEl = el("div", "sf-laser");
  laserEl.hidden = true;
  document.body.appendChild(laserEl);

  var helpEl = el("div", "sf-help");
  helpEl.hidden = true;
  (function buildHelp() {
    var card = el("div", "sf-help-card");
    var hdr = el("div", "sf-help-hdr");
    var closeB = el("button", null, "\u2715"); closeB.type = "button"; closeB.title = "Close (?)";
    closeB.addEventListener("click", function () { helpEl.hidden = true; });
    hdr.append(el("span", null, "Presentation Shortcuts"), closeB);
    var grid = el("div", "sf-help-grid");
    [
      ["\u2190 / \u2192 / Space", "Previous / next slide"],
      ["1\u20139 + Enter", "Jump directly to slide number"],
      ["Home / End", "First / last slide"],
      ["P", "Open private Presenter Console (notes, timer, next slide)"],
      ["H", "Hide / show bottom control bar (clean window share)"],
      ["L", "Toggle red laser pointer"],
      ["G", "Toggle slide overview grid"],
      ["Z", "Expand active slide in pan/zoom lightbox"],
      ["F", "Toggle fullscreen"],
      ["?", "Toggle this shortcuts guide"]
    ].forEach(function (pair) {
      grid.append(el("span", "sf-kbd", pair[0]), el("span", null, pair[1]));
    });
    card.append(hdr, grid);
    helpEl.appendChild(card);
    helpEl.addEventListener("click", function (e) { if (e.target === helpEl) helpEl.hidden = true; });
    document.body.appendChild(helpEl);
  })();

  function setCleanMode(on) {
    cleanMode = !!on;
    document.body.classList.toggle("sf-clean", cleanMode);
    if (pUi && pUi.cleanBtn) {
      pUi.cleanBtn.classList.toggle("sfp-clean-on", cleanMode);
      pUi.cleanBtn.textContent = cleanMode ? "Bar: Hidden (H)" : "Hide Bar (H)";
    }
    requestAnimationFrame(renderLaserSpot);
  }

  function setLaserMode(on) {
    laserMode = !!on;
    document.body.classList.toggle("sf-laser-on", laserMode);
    if (!laserMode) hideLaserSpot();
    if (pUi && pUi.laserBtn) pUi.laserBtn.setAttribute("aria-pressed", String(laserMode));
  }

  function renderLaserSpot() {
    if (!laserPos || gridOpen || !cards[cur]) {
      laserEl.hidden = true;
      if (pUi && pUi.laserDot) pUi.laserDot.hidden = true;
      return;
    }
    var frame = cards[cur]._frame;
    var rect = frame.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) {
      laserEl.hidden = true;
      return;
    }
    var px = rect.left + laserPos.u * rect.width;
    var py = rect.top + laserPos.v * rect.height;
    laserEl.style.transform = "translate3d(" + px.toFixed(1) + "px," + py.toFixed(1) + "px,0) translate(-50%,-50%)";
    laserEl.hidden = false;
    if (pUi && pUi.laserDot) {
      pUi.laserDot.style.left = (laserPos.u * 100).toFixed(2) + "%";
      pUi.laserDot.style.top = (laserPos.v * 100).toFixed(2) + "%";
      pUi.laserDot.hidden = false;
    }
  }

  function updateLaserUV(u, v) {
    if (u < 0 || u > 1 || v < 0 || v > 1 || gridOpen) {
      hideLaserSpot();
      return;
    }
    laserPos = { u: u, v: v };
    renderLaserSpot();
  }

  function hideLaserSpot() {
    laserPos = null;
    laserEl.hidden = true;
    if (pUi && pUi.laserDot) pUi.laserDot.hidden = true;
  }

  stage.addEventListener("pointermove", function (e) {
    if (!laserMode || gridOpen || !cards[cur]) return;
    var rect = cards[cur]._frame.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    var u = (e.clientX - rect.left) / rect.width;
    var v = (e.clientY - rect.top) / rect.height;
    updateLaserUV(u, v);
  }, { passive: true });
  stage.addEventListener("pointerleave", function () { if (laserMode) hideLaserSpot(); });
  window.addEventListener("resize", function () { if (laserPos) renderLaserSpot(); });

  // ---- Private Detached Presenter Console (P key) --------------------------
  function formatDuration(ms) {
    var sec = Math.max(0, Math.floor(ms / 1000));
    var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    var mm = (m < 10 ? "0" : "") + m, ss = (s < 10 ? "0" : "") + s;
    return h > 0 ? (h + ":" + mm + ":" + ss) : (mm + ":" + ss);
  }

  function currentElapsedMs() {
    return timerElapsedMs + (timerStartedAt !== null ? (Date.now() - timerStartedAt) : 0);
  }

  function tickPresenterClock() {
    if (!pUi || !pWin || pWin.closed) return;
    pUi.timerOut.textContent = formatDuration(currentElapsedMs());
    pUi.clockOut.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function toggleTimerPause() {
    if (timerStartedAt !== null) {
      timerElapsedMs += Date.now() - timerStartedAt;
      timerStartedAt = null;
    } else {
      timerStartedAt = Date.now();
    }
    if (pUi && pUi.pauseBtn) pUi.pauseBtn.textContent = timerStartedAt !== null ? "\u23f8" : "\u25b6";
    tickPresenterClock();
  }

  function resetTimer() {
    timerElapsedMs = 0;
    if (timerStartedAt !== null) timerStartedAt = Date.now();
    tickPresenterClock();
  }

  function syncPresenter() {
    if (!pUi || !pWin || pWin.closed) return;
    var s = slides[cur];
    if (!s) return;
    pUi.jump.value = String(cur);
    pUi.prevBtn.disabled = cur <= 0;
    pUi.nextBtn.disabled = cur >= total - 1;
    pUi.curHdr.textContent = "Current \u00b7 Slide " + (cur + 1) + " / " + total;
    SF.setRichText(pUi.notesTitle, s.t || ("Slide " + (cur + 1)), pWin.document);

    var noteText = s.n || "";
    if (s.nh) {
      pUi.notesBody.innerHTML = s.nh;
      SF.renderMath(pUi.notesBody);
    } else {
      pUi.notesBody.textContent = noteText || "No speaker notes for this slide.";
    }
    pUi.notesBody.classList.toggle("sfp-notes-empty", !noteText);

    pUi.curWrap.style.setProperty("--w", String(s.w));
    pUi.curWrap.style.setProperty("--h", String(s.h));
    var syncIdx = cur;
    withSlideSvg(syncIdx, function (svg) {
      if (!pUi || cur !== syncIdx) return;
      pUi.curSvgBox.innerHTML = svg;
      SF.renderMath(pUi.curSvgBox);
    });

    if (cur + 1 < total) {
      var nxt = slides[cur + 1];
      pUi.nextThumb.hidden = false;
      pUi.nextThumb.style.setProperty("--w", String(nxt.w));
      pUi.nextThumb.style.setProperty("--h", String(nxt.h));
      SF.setRichText(pUi.nextTitle, (cur + 2) + ". " + (nxt.t || ("Slide " + (cur + 2))), pWin.document);
      pUi.nextEnd.hidden = true;
      var nxtIdx = cur + 1;
      withSlideSvg(nxtIdx, function (svg) {
        if (!pUi || cur + 1 !== nxtIdx) return;
        pUi.nextThumb.innerHTML = svg;
        SF.renderMath(pUi.nextThumb);
      });
    } else {
      pUi.nextThumb.hidden = true;
      pUi.nextThumb.replaceChildren();
      pUi.nextTitle.textContent = "";
      pUi.nextEnd.hidden = false;
    }
  }

  function openPresenter() {
    if (pWin && !pWin.closed) {
      pWin.focus();
      syncPresenter();
      return;
    }
    var w = window.open("", "sf_presenter", "popup,width=1060,height=700");
    if (!w) return;
    pWin = w;
    if (timerStartedAt === null && timerElapsedMs === 0) timerStartedAt = Date.now();

    var d = w.document;
    d.open();
    d.write("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'></head><body></body></html>");
    d.close();
    d.title = (DATA.title || "Presentation") + " \u00b7 Presenter Console";

    function pel(tag, cls, text) {
      var e = d.createElement(tag);
      if (cls) e.className = cls;
      if (text !== undefined) e.textContent = text;
      return e;
    }

    var st = pel("style", null, PRESENTER_CSS);
    d.head.appendChild(st);
    var rootFont = getComputedStyle(document.documentElement).getPropertyValue("--sf-font").trim();
    if (rootFont) d.documentElement.style.setProperty("--sf-font", rootFont);
    var srcFonts = document.getElementById("sf-fonts");
    if (srcFonts && srcFonts.textContent.trim()) {
      d.head.appendChild(pel("style", null, srcFonts.textContent));
    }
    var srcKatex = document.getElementById("sf-katex-css");
    if (srcKatex && srcKatex.textContent.trim()) {
      d.head.appendChild(pel("style", null, srcKatex.textContent));
    }

    var top = pel("header", "sfp-top");
    var leftGrp = pel("div", "sfp-grp");
    var timerOut = pel("span", "sfp-timer", "00:00");
    var pauseBtn = pel("button", null, timerStartedAt !== null ? "\u23f8" : "\u25b6");
    pauseBtn.type = "button"; pauseBtn.title = "Pause / resume timer (T)";
    var resetBtn = pel("button", null, "\u21ba");
    resetBtn.type = "button"; resetBtn.title = "Reset timer (R)";
    var clockOut = pel("span", "sfp-clock", "");
    leftGrp.append(timerOut, pauseBtn, resetBtn, clockOut);

    var midGrp = pel("div", "sfp-grp");
    var pPrev = pel("button", null, "\u2039 Prev"); pPrev.type = "button";
    var pJump = pel("select");
    slides.forEach(function (sl, idx) {
      var pOpt = sl.pt || sl.t;
      pJump.appendChild(new w.Option((idx + 1) + " / " + total + (pOpt ? " \u00b7 " + pOpt : ""), String(idx)));
    });
    var pNext = pel("button", null, "Next \u203a"); pNext.type = "button";
    midGrp.append(pPrev, pJump, pNext);

    var rightGrp = pel("div", "sfp-grp");
    var laserBtn = pel("button", null, "\u25cf Laser (L)");
    laserBtn.type = "button"; laserBtn.setAttribute("aria-pressed", String(laserMode));
    laserBtn.title = "Toggle continuous laser pointer (or drag on slide below)";
    var cleanBtn = pel("button", cleanMode ? "sfp-clean-on" : "", cleanMode ? "Bar: Hidden (H)" : "Hide Bar (H)");
    cleanBtn.type = "button"; cleanBtn.title = "Hide/show bottom bar on audience window (H)";
    rightGrp.append(laserBtn, cleanBtn);
    top.append(leftGrp, midGrp, rightGrp);

    var main = pel("main", "sfp-main");
    var leftCol = pel("div", "sfp-left");
    var curCard = pel("section", "sfp-cur-card");
    var curLblRow = pel("div", "sfp-lbl-row");
    var curHdr = pel("span", null, "Current");
    var curHint = pel("span", "sfp-hint", "Hold-drag (or press L) to beam laser to audience");
    curLblRow.append(curHdr, curHint);
    var curStage = pel("div", "sfp-cur-stage");
    var curWrap = pel("div", "sfp-svg-wrap");
    var curSvgBox = pel("div");
    var pLaserDot = pel("div", "sfp-laser");
    pLaserDot.hidden = true;
    curWrap.append(curSvgBox, pLaserDot);
    curStage.appendChild(curWrap);
    curCard.append(curLblRow, curStage);

    var nextCard = pel("section", "sfp-next-card");
    var nextThumb = pel("div", "sfp-next-thumb");
    var nextMeta = pel("div", "sfp-next-meta");
    var nextLbl = pel("div", "sfp-lbl-row", "Up Next");
    nextLbl.style.marginBottom = "2px";
    var nextTitle = pel("div", "sfp-next-title", "");
    var nextEnd = pel("div", "sfp-end", "End of presentation");
    nextEnd.hidden = true;
    nextMeta.append(nextLbl, nextTitle, nextEnd);
    nextCard.append(nextThumb, nextMeta);
    leftCol.append(curCard, nextCard);

    var notesCard = pel("section", "sfp-notes-card");
    var notesHdr = pel("div", "sfp-notes-hdr");
    var notesTitle = pel("div", "sfp-notes-sub", "");
    var fontGrp = pel("div", "sfp-grp");
    var fontDec = pel("button", null, "A\u2212"); fontDec.type = "button"; fontDec.title = "Smaller notes text";
    var fontInc = pel("button", null, "A+"); fontInc.type = "button"; fontInc.title = "Larger notes text";
    fontGrp.append(fontDec, fontInc);
    notesHdr.append(notesTitle, fontGrp);
    var notesBody = pel("div", "sfp-notes-body", "");
    notesCard.append(notesHdr, notesBody);

    main.append(leftCol, notesCard);
    d.body.append(top, main);

    var noteSizeRem = 1.08;
    fontDec.addEventListener("click", function () {
      noteSizeRem = Math.max(0.8, Math.round((noteSizeRem - 0.12) * 100) / 100);
      notesBody.style.fontSize = noteSizeRem + "rem";
    });
    fontInc.addEventListener("click", function () {
      noteSizeRem = Math.min(1.9, Math.round((noteSizeRem + 0.12) * 100) / 100);
      notesBody.style.fontSize = noteSizeRem + "rem";
    });

    pauseBtn.addEventListener("click", toggleTimerPause);
    resetBtn.addEventListener("click", resetTimer);
    pPrev.addEventListener("click", function () { setGrid(false); go(cur - 1); });
    pNext.addEventListener("click", function () { setGrid(false); go(cur + 1); });
    pJump.addEventListener("change", function () { setGrid(false); go(parseInt(pJump.value, 10) || 0); pJump.blur(); });
    laserBtn.addEventListener("click", function () { setLaserMode(!laserMode); });
    cleanBtn.addEventListener("click", function () { setCleanMode(!cleanMode); });

    // Remote laser pointer: works either while laserMode is ON or while holding mouse drag
    var pPointing = false;
    function beamFromEvent(ev) {
      var r = curWrap.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return;
      updateLaserUV((ev.clientX - r.left) / r.width, (ev.clientY - r.top) / r.height);
    }
    curWrap.addEventListener("pointerdown", function (ev) {
      if (ev.button !== 0) return;
      pPointing = true;
      if (curWrap.setPointerCapture) { try { curWrap.setPointerCapture(ev.pointerId); } catch (err) {} }
      beamFromEvent(ev);
    });
    curWrap.addEventListener("pointermove", function (ev) {
      if (pPointing || laserMode) beamFromEvent(ev);
    });
    function stopBeam() {
      if (pPointing) {
        pPointing = false;
        if (!laserMode) hideLaserSpot();
      }
    }
    curWrap.addEventListener("pointerup", stopBeam);
    curWrap.addEventListener("pointercancel", stopBeam);
    curWrap.addEventListener("pointerleave", function () { if (!pPointing && laserMode) hideLaserSpot(); });

    d.addEventListener("keydown", function (e) {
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
      } else if (e.key === "l" || e.key === "L") {
        e.preventDefault(); setLaserMode(!laserMode);
      } else if (e.key === "h" || e.key === "H") {
        e.preventDefault(); setCleanMode(!cleanMode);
      } else if (e.key === "t" || e.key === "T") {
        e.preventDefault(); toggleTimerPause();
      } else if (e.key === "r" || e.key === "R") {
        e.preventDefault(); resetTimer();
      }
    });

    w.addEventListener("pagehide", function () {
      if (!laserMode) hideLaserSpot();
      pUi = null;
    });

    pUi = {
      timerOut: timerOut,
      clockOut: clockOut,
      pauseBtn: pauseBtn,
      jump: pJump,
      prevBtn: pPrev,
      nextBtn: pNext,
      laserBtn: laserBtn,
      cleanBtn: cleanBtn,
      curHdr: curHdr,
      curWrap: curWrap,
      curSvgBox: curSvgBox,
      laserDot: pLaserDot,
      nextThumb: nextThumb,
      nextTitle: nextTitle,
      nextEnd: nextEnd,
      notesTitle: notesTitle,
      notesBody: notesBody
    };

    clearInterval(timerInterval);
    timerInterval = setInterval(tickPresenterClock, 500);
    tickPresenterClock();
    syncPresenter();
  }

  window.addEventListener("pagehide", function () {
    if (pWin && !pWin.closed) pWin.close();
  });

  function setGrid(open) {
    gridOpen = !!open;
    if (gridOpen) hideLaserSpot();
    deck.classList.toggle("sf-grid", gridOpen);
    stage.classList.toggle("sf-grid-stage", gridOpen);
    gridBtn.setAttribute("aria-pressed", String(gridOpen));
    if (gridOpen) {
      cards.forEach(function (c) { if (c._frame && SF.fitBoxes) SF.fitBoxes(c._frame); });
      if (cards[cur]) cards[cur].scrollIntoView({ block: "nearest" });
    } else if (cards[cur] && cards[cur]._frame && SF.fitBoxes) {
      SF.fitBoxes(cards[cur]._frame);
    }
  }

  function writeHash() {
    var h = "#slide=" + (cur + 1);
    try { history.replaceState(null, "", h); } catch (e) {}
  }

  function go(index) {
    if (!total) return;
    cur = Math.max(0, Math.min(total - 1, index));
    cards.forEach(function (c, i) { c.classList.toggle("sf-active", i === cur); });
    if (cards[cur] && cards[cur]._frame && SF.fitBoxes) SF.fitBoxes(cards[cur]._frame);
    jump.value = String(cur);
    prevBtn.disabled = cur <= 0;
    nextBtn.disabled = cur >= total - 1;
    prog.style.width = ((cur + 1) / total * 100).toFixed(2) + "%";
    writeHash();
    syncPresenter();
    if (laserPos) renderLaserSpot();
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

  var numBuf = "", numTimer = null;
  function clearNumBuf() {
    numBuf = "";
    clearTimeout(numTimer);
    numTimer = null;
  }

  document.addEventListener("keydown", function (e) {
    bumpActivity();
    if (SF.isLightboxOpen()) return;
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    var tag = e.target && e.target.tagName;
    if (tag === "SELECT" || tag === "INPUT" || tag === "TEXTAREA") return;
    if (e.key >= "0" && e.key <= "9") {
      if (numBuf.length < 4 && (numBuf.length > 0 || e.key !== "0")) {
        e.preventDefault();
        numBuf += e.key;
        clearTimeout(numTimer);
        numTimer = setTimeout(clearNumBuf, 1800);
        return;
      }
    }
    if (e.key === "Enter" && numBuf) {
      e.preventDefault();
      var targetNum = parseInt(numBuf, 10);
      clearNumBuf();
      if (!isNaN(targetNum) && targetNum >= 1) {
        setGrid(false);
        go(targetNum - 1);
      }
      return;
    }
    if (e.key === "Escape" && numBuf) {
      e.preventDefault();
      clearNumBuf();
      return;
    }
    if (e.key === "Backspace" && numBuf) {
      e.preventDefault();
      numBuf = numBuf.slice(0, -1);
      if (!numBuf) clearNumBuf();
      return;
    }
    clearNumBuf();
    if (e.key === "?") {
      e.preventDefault();
      helpEl.hidden = !helpEl.hidden;
      return;
    }
    if (e.key === "Escape" && !helpEl.hidden) {
      e.preventDefault();
      helpEl.hidden = true;
      return;
    }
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
    } else if (e.key === "p" || e.key === "P") {
      e.preventDefault(); openPresenter();
    } else if (e.key === "h" || e.key === "H") {
      e.preventDefault(); setCleanMode(!cleanMode);
    } else if (e.key === "l" || e.key === "L") {
      e.preventDefault(); setLaserMode(!laserMode);
    } else if (e.key === "Escape" && laserMode) {
      e.preventDefault(); setLaserMode(false);
    } else if (e.key === "Escape" && gridOpen) {
      e.preventDefault(); setGrid(false);
    } else if (e.key === "f" || e.key === "F") {
      e.preventDefault(); toggleFullscreen();
    }
  });

  var touchX = null, touchY = null;
  stage.addEventListener("click", function (e) {
    if (gridOpen || laserMode || SF.isLightboxOpen()) return;
    var link = e.target && e.target.closest && e.target.closest("[data-sf-goto]");
    if (!link) return;
    var idx = parseInt(link.getAttribute("data-sf-goto"), 10);
    if (!isNaN(idx) && idx >= 0 && idx < total) {
      e.preventDefault();
      e.stopPropagation();
      go(idx);
    }
  });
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
    SF.withSvgs([slides[idx]], function (svgs) { frame.innerHTML = svgs[0]; SF.renderMath(frame); }, function (err) {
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


def _split_toc_columns(entries: list[SectionRecord], ncols: int) -> list[list[SectionRecord]]:
    """Partition TOC entries into ``ncols`` columns, keeping subsections with their section when practical."""
    if ncols <= 1 or len(entries) <= 1:
        return [entries]
    if ncols == 2:
        half = len(entries) / 2.0
        sec_starts = [i for i in range(1, len(entries)) if entries[i].level == 1]
        if sec_starts:
            split_idx = min(sec_starts, key=lambda idx: abs(idx - half))
            if 0 < split_idx < len(entries):
                return [entries[:split_idx], entries[split_idx:]]
    chunk = max(1, (len(entries) + ncols - 1) // ncols)
    return [entries[i:i + chunk] for i in range(0, len(entries), chunk)]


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


class _TocSlideSpec:
    """Deferred configuration for a :meth:`Presentation.addTocSlide` slide."""

    def __init__(
        self,
        slide: Slide,
        base_contents_len: int,
        base_defs_len: int,
        columns: int | None,
        show_subsections: bool,
        show_slide_numbers: bool,
        highlight_section: int | None,
        card: bool,
    ) -> None:
        """Record the target slide and layout options for deferred TOC population."""
        self.slide = slide
        self.base_contents_len = base_contents_len
        self.base_defs_len = base_defs_len
        self.columns = columns
        self.show_subsections = show_subsections
        self.show_slide_numbers = show_slide_numbers
        self.highlight_section = highlight_section
        self.card = card


class _BibSlideSpec:
    """Deferred configuration for an explicit :meth:`Presentation.addReferencesSlide` slide."""

    def __init__(
        self,
        slide: Slide,
        base_contents_len: int,
        base_defs_len: int,
        title: str,
        subtitle: str | None,
        card: bool,
        footer: str | None,
        notes: str | Sequence[str] | None,
        style: SlideStyle,
    ) -> None:
        """Record the first bibliography slide and options for deferred population and pagination."""
        self.slide = slide
        self.base_contents_len = base_contents_len
        self.base_defs_len = base_defs_len
        self.title = title
        self.subtitle = subtitle
        self.card = card
        self.footer = footer
        self.notes = notes
        self.style = style


def _collect_canvas_texts(canvas: Canvas) -> list[str]:
    """Recursively collect raw SVG/text fragments from ``canvas`` and any child panel slots."""
    chunks: list[str] = []
    for item in canvas.contents:
        if isinstance(item, str):
            chunks.append(item)
        elif hasattr(item, "plot"):
            chunks.extend(_collect_canvas_texts(item.plot))
    return chunks


class Presentation:
    """A self-contained HTML slide deck of SVG :class:`Slide` figures.

    Build slides with :meth:`addTitleSlide`, :meth:`addTocSlide`,
    :meth:`addSection` and :meth:`addSlide` (or attach any existing
    :class:`~svgflow.Canvas`, :class:`~svgflow.Plot`, :class:`~svgflow.Figure`
    or :class:`~svgflow.Flow` via ``canvas=...``), then call :meth:`save` to
    write one standalone ``.html`` file with no external dependencies.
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
        font: FontInput | None = None,
        footer: str | None = None,
        slide_numbers: bool = True,
        tooltips: bool = True,
        numbering: NumberingMode = "flat",
        references: Mapping[str, Any] | Iterable[Any] | None = None,
        auto_references: bool = True,
        references_title: str = "References",
        math: bool = True,
        executables: ExecutablePaths | None = None,
    ) -> None:
        """Create an empty deck with shared slide dimensions, theme, numbering mode, references and math."""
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
        self._custom_style_padding: bool = isinstance(style, SlideStyle)
        self.style = _resolve_style(style, theme, font=font)
        self.footer = footer
        self.slide_numbers = bool(slide_numbers)
        self.tooltips = bool(tooltips)
        self.numbering = normalize_numbering_mode(numbering)
        self.auto_references = bool(auto_references)
        self.references_title = str(references_title)
        self.math = bool(math)
        self._refs = RefBook(self.numbering)
        self.executables = executables
        self._slides: list[tuple[str | None, Canvas]] = []
        self._toc_specs: list[_TocSlideSpec] = []
        self._bib_spec: _BibSlideSpec | None = None
        self._active_slides: list[tuple[str | None, Canvas]] | None = None
        self._in_render_session: bool = False
        if references is not None:
            self.addReferences(references)

    @property
    def font(self) -> str | None:
        """Default registered font name applied across slides and presentation UI (or ``None``)."""
        return self.style.font

    def registerFont(
        self,
        name: str,
        regular: str | os.PathLike[str],
        bold: str | os.PathLike[str] | None = None,
        italic: str | os.PathLike[str] | None = None,
        bold_italic: str | os.PathLike[str] | None = None,
        *,
        family: str | None = None,
        embed: bool = True,
        make_default: bool = False,
    ) -> FontSpec:
        """Register a TTF/OTF/WOFF font and optionally set it as this presentation's default font."""
        spec = register_font(name, regular, bold, italic, bold_italic, family=family, embed=embed)
        if make_default:
            self.style = self.style.copy(font=spec.name)
        return spec

    def _slideStyle(
        self,
        style: SlideStyle | SlideThemeName | None,
        theme: SlideThemeName | None,
        font: FontInput | None,
    ) -> SlideStyle:
        """Resolve per-slide ``style``/``theme``/``font`` inheriting from ``self.style``."""
        if style is not None or theme is not None:
            return _resolve_style(style, theme, font=font, fallback_font=self.style.font)
        if font is not None:
            return self.style.copy(font=resolve_font(font))
        return self.style

    @property
    def slides(self) -> list[Canvas]:
        """All slide canvases in presentation order."""
        return [canvas for _, canvas in self._slides]

    def __len__(self) -> int:
        """Number of slides in the deck."""
        return len(self._slides)

    def _indexOfSlide(self, target: Canvas) -> int | None:
        """Return the 0-based slide index of ``target`` in the active or stored deck, or ``None``."""
        pool = self._active_slides if self._active_slides is not None else self._slides
        for idx, (_, canvas) in enumerate(pool):
            if canvas is target:
                return idx
        return None

    def _activeSlideCount(self) -> int:
        """Return the total slide count in the active render session (or ``len(self._slides)``)."""
        pool = self._active_slides if self._active_slides is not None else self._slides
        return len(pool)

    def ref(self, label: str) -> str:
        """Return resolved reference text (e.g. ``'Figure 1'``) or a forward ``'{ref:label}'`` token.

        Both backward and forward references work inside slide titles, bullets,
        text boxes and captions; in the HTML viewer, references pointing to
        another slide become clickable links that jump to that slide.
        """
        return self._refs.ref_token_or_text(label)

    def cite(self, keys: str | Sequence[str]) -> str:
        """Return a ``'{cite:...}'`` inline IEEE citation token for one or more reference keys."""
        return self._refs.cite_token(keys)

    def addReference(self, key: str, text: str, *, url: str | None = None) -> "Presentation":
        """Register one reference entry under ``key`` with display ``text`` and an optional ``url``."""
        self._refs.add_reference(key, text, url=url)
        return self

    def addReferences(self, entries: Mapping[str, Any] | Iterable[Any]) -> "Presentation":
        """Register multiple references from a mapping (``{key: text}`` or ``{key: (text, url)}``) or sequence."""
        self._refs.add_references(entries)
        return self

    def addReferencesSlide(
        self,
        title: str | None = None,
        *,
        subtitle: str | None = None,
        card: bool = False,
        footer: str | None = None,
        notes: str | Sequence[str] | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        font: FontInput | None = None,
    ) -> Slide:
        """Append an IEEE-numbered References slide populated automatically from registered references.

        When omitted and ``auto_references=True`` (default), one or more
        References slides are appended automatically at the end of the deck
        whenever any references have been registered. Long reference lists
        paginate across continuation slides automatically at render time.
        """
        s = self._slideStyle(style, theme, font)
        foot = self.footer if footer is None else (footer or None)
        resolved_title = self.references_title if title is None else str(title)
        self._refs.bind_pending_sections(len(self._slides))
        slide = Slide(
            self.height,
            self.width,
            rows=1,
            cols=1,
            title=resolved_title,
            subtitle=subtitle,
            style=s,
            footer=foot,
            notes=notes,
            tooltips=self.tooltips,
            numbering=self.numbering,
            math=self.math,
            executables=self.executables,
            _reserve_footer=bool(foot or self.slide_numbers),
            _custom_style_padding=isinstance(style, SlideStyle) or self._custom_style_padding,
        )
        slide._deck = self
        self._slides.append((resolved_title, slide))
        self._bib_spec = _BibSlideSpec(
            slide=slide,
            base_contents_len=len(slide.contents),
            base_defs_len=len(slide.defs),
            title=resolved_title,
            subtitle=subtitle,
            card=card,
            footer=foot,
            notes=notes,
            style=s,
        )
        return slide

    def addSection(
        self,
        title: str,
        subtitle: str | None = None,
        *,
        divider: bool = False,
        label: str | None = None,
        numbered: bool | None = None,
        notes: str | Sequence[str] | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        font: FontInput | None = None,
    ) -> Slide | None:
        """Start a new numbered section for TOC slides, cross-references and section-scoped numbering.

        When ``divider=False`` (default), no extra slide is added and the TOC
        entry points to the next slide created after this call. When
        ``divider=True``, a centered section-divider :class:`Slide` is appended
        and returned. ``label`` registers the section for ``{ref:label}``.
        """
        div_idx = len(self._slides) if divider else None
        rec = self._refs.add_section(
            title,
            level=1,
            subtitle=subtitle,
            label=label,
            numbered=numbered,
            slide_index=div_idx,
        )
        if not divider:
            return None
        s = self._slideStyle(style, theme, font)
        slide = Slide(
            self.height,
            self.width,
            rows=1,
            cols=1,
            style=s,
            show_rule=False,
            notes=notes,
            tooltips=self.tooltips,
            numbering=self.numbering,
            math=self.math,
            executables=self.executables,
        )
        slide._deck = self
        heading = f"{rec.number}. {title}" if rec.number is not None else title
        slide.title = heading
        slide.subtitle = subtitle

        pad = float(s.padding)
        max_w = float(max(self.width - 2.4 * pad, 80))
        hx = (float(self.width) - max_w) / 2.0
        cx = float(self.width) / 2.0
        ksize = round(0.85 * float(s.body_size), 1)
        tsize = round(1.32 * float(s.title_size), 1)
        ssize = round(1.15 * float(s.subtitle_size), 1)
        kicker = f"SECTION {rec.number}" if rec.number is not None else None
        kh = (1.3 * ksize + 14) if kicker else 0.0
        th = slide._measureHeadingHeight(title, max_w, size=tsize, bold=True, line_height=1.18) if title else 0.0
        sh = slide._measureHeadingHeight(subtitle, max_w, size=ssize, bold=False, line_height=1.3) if subtitle else 0.0
        total = kh + th + (22 + sh if subtitle else 0) + 22
        y = max(pad, (float(self.height) - total) / 2.0)
        if kicker:
            slide.addText(
                kicker,
                cx,
                y,
                color=s.accent_color,
                size=ksize,
                weight="bold",
                anchor="middle",
                baseline="hanging",
            )
            y += kh
        else:
            slide.addLine(cx - 36, y, cx + 36, y, color=s.accent_color, thickness=4.5)
            y += 22
        if title:
            _, th_drawn = slide._addTextOrMathHeading(
                title,
                hx,
                y,
                max_w,
                color=s.title_color,
                size=tsize,
                bold=True,
                line_height=1.18,
                align="center",
            )
            y += th_drawn
        if subtitle:
            y += 20
            slide._addTextOrMathHeading(
                subtitle,
                hx,
                y,
                max_w,
                color=s.subtitle_color,
                size=ssize,
                bold=False,
                line_height=1.3,
                align="center",
            )
        self._slides.append((heading, slide))
        return slide

    def addSubsection(
        self,
        title: str,
        *,
        label: str | None = None,
        numbered: bool | None = None,
    ) -> None:
        """Register a numbered subsection (e.g. ``1.1``) pointing to the next slide."""
        self._refs.add_section(title, level=2, label=label, numbered=numbered, slide_index=None)

    def addTocSlide(
        self,
        title: str = "Outline",
        *,
        subtitle: str | None = None,
        columns: int | None = None,
        show_subsections: bool = True,
        show_slide_numbers: bool = True,
        current_section: bool | int = False,
        card: bool = False,
        footer: str | None = None,
        notes: str | Sequence[str] | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        font: FontInput | None = None,
    ) -> Slide:
        """Append a LaTeX Beamer-style Table of Contents slide populated from all sections.

        May be called at the beginning of the deck *before* :meth:`addSection`
        calls; entries and target slide numbers are filled in automatically
        when the presentation is rendered. Pass ``current_section=True`` after
        :meth:`addSection` to highlight the active section and dim the others.
        In the HTML viewer, clicking any TOC row jumps directly to that slide.
        """
        s = self._slideStyle(style, theme, font)
        foot = self.footer if footer is None else (footer or None)
        slide = Slide(
            self.height,
            self.width,
            rows=1,
            cols=1,
            title=title,
            subtitle=subtitle,
            style=s,
            footer=foot,
            notes=notes,
            tooltips=self.tooltips,
            numbering=self.numbering,
            math=self.math,
            executables=self.executables,
            _reserve_footer=bool(foot or self.slide_numbers),
            _custom_style_padding=isinstance(style, SlideStyle) or self._custom_style_padding,
        )
        slide._deck = self
        if current_section is True:
            hi: int | None = self._refs.current_section_number or 1
        elif current_section is False:
            hi = None
        else:
            hi = int(current_section)
        self._slides.append((title, slide))
        self._toc_specs.append(
            _TocSlideSpec(
                slide=slide,
                base_contents_len=len(slide.contents),
                base_defs_len=len(slide.defs),
                columns=columns,
                show_subsections=show_subsections,
                show_slide_numbers=show_slide_numbers,
                highlight_section=hi,
                card=card,
            )
        )
        return slide

    def _prepareTocSlides(self) -> None:
        """Populate or refresh every registered TOC slide from collected section records."""
        if not self._toc_specs:
            return
        total_slides = max(1, self._activeSlideCount())
        for spec in self._toc_specs:
            slide = spec.slide
            del slide.contents[spec.base_contents_len:]
            del slide.defs[spec.base_defs_len:]
            slide._occupied.clear()
            slide._slots.clear()
            s = slide.slide_style
            ix, iy, iw, ih = slide._prepareTextCell(0, 0, 1, 1, None, spec.card, None, None, 22 if spec.card else 8)
            entries = [
                rec
                for rec in self._refs.sections
                if rec.level == 1 or (spec.show_subsections and rec.level == 2)
            ]
            if not entries:
                slide.addText("No sections defined.", ix, iy + 12, color=s.muted_color, size=s.body_size, anchor="start", baseline="hanging")
                continue

            sec_size = min(float(s.heading_size), 22.0)
            sub_size = round(0.84 * sec_size, 1)
            sec_h = 2.15 * sec_size
            sub_h = 1.62 * sub_size
            if spec.columns is not None:
                ncols = int(spec.columns)
            else:
                one_col_h = sum(sec_h if e.level == 1 else sub_h for e in entries)
                ncols = 2 if (len(entries) >= 4 and one_col_h > ih) else 1
            ncols = max(1, min(ncols, len(entries)))
            cols_entries = _split_toc_columns(entries, ncols)
            col_gap = 38.0 if ncols > 1 else 0.0
            col_w = (iw - col_gap * (ncols - 1)) / ncols
            max_col_h = max(
                sum(sec_h if e.level == 1 else sub_h for e in col_list) for col_list in cols_entries
            )
            if max_col_h > ih and max_col_h > 0:
                shrink = max(0.55, ih / max_col_h)
                sec_size = round(sec_size * shrink, 1)
                sub_size = round(sub_size * shrink, 1)
                sec_h *= shrink
                sub_h *= shrink

            font = slide.default_font or DEFAULT_FONT
            slide.used_fonts.add(font)
            font_esc = xml_escape(get_font(font).css_family(), {'"': "&quot;"})
            badge_bg = _blend_hex(s.card_color, s.accent_color, 0.22)

            for c_idx, col_list in enumerate(cols_entries):
                cx = ix + c_idx * (col_w + col_gap)
                col_total_h = sum(sec_h if e.level == 1 else sub_h for e in col_list)
                cur_y = iy + max(0.0, (ih - col_total_h) * 0.22)
                for entry in col_list:
                    rh = sec_h if entry.level == 1 else sub_h
                    target = entry.slide_index if entry.slide_index is not None else (total_slides - 1)
                    target = max(0, min(total_slides - 1, target))
                    dim = spec.highlight_section is not None and entry.section_num != spec.highlight_section
                    op_attr = ' opacity="0.38"' if dim else ""
                    page_txt = str(target + 1) if spec.show_slide_numbers else ""
                    page_w = (text_width(page_txt, sub_size, font=font) + 14.0) if page_txt else 0.0

                    row_parts = [
                        f'<g class="sf-toc-item" data-sf-goto="{target}"{op_attr}>',
                        f'<rect class="sf-toc-hit" x="{cx:.2f}" y="{cur_y:.2f}" width="{col_w:.2f}" height="{rh:.2f}" rx="8" fill="#000000" fill-opacity="0" stroke="none"/>',
                    ]
                    if entry.level == 1:
                        mid_y = cur_y + rh / 2.0
                        if entry.number is not None:
                            bw = max(34.0, text_width(entry.number, sec_size * 0.88, font=font, bold=True) + 18.0)
                            bh = 1.46 * sec_size
                            by = mid_y - bh / 2.0
                            row_parts.append(
                                f'<rect x="{cx + 6:.2f}" y="{by:.2f}" width="{bw:.2f}" height="{bh:.2f}" rx="7" fill="{badge_bg}" stroke="none"/>'
                            )
                            row_parts.append(
                                f'<text x="{cx + 6 + bw / 2:.2f}" y="{mid_y + 0.32 * sec_size:.2f}" fill="{s.accent_color}" '
                                f'font-family="{font_esc}" font-size="{round(sec_size * 0.88, 1)}" font-weight="bold" text-anchor="middle">{xml_escape(entry.number)}</text>'
                            )
                            tx = cx + 6 + bw + 14.0
                        else:
                            row_parts.append(
                                f'<circle cx="{cx + 14:.2f}" cy="{mid_y:.2f}" r="{max(3.0, 0.2 * sec_size):.2f}" fill="{s.accent_color}" stroke="none"/>'
                            )
                            tx = cx + 28.0
                        avail = max(40.0, col_w - (tx - cx) - page_w - 10.0)
                        lbl = _ellipsize_line(entry.title, sec_size, avail, font, True, enable_math=slide.math)
                        row_parts.append(
                            f'<text x="{tx:.2f}" y="{mid_y + 0.34 * sec_size:.2f}" fill="{s.title_color}" '
                            f'font-family="{font_esc}" font-size="{sec_size}" font-weight="bold" text-anchor="start">{xml_escape(lbl)}</text>'
                        )
                        if page_txt:
                            lx1 = tx + _toc_line_width(lbl, sec_size, font, True, slide.math) + 10.0
                            lx2 = cx + col_w - page_w - 4.0
                            if lx2 - lx1 > 18.0:
                                row_parts.append(
                                    f'<line x1="{lx1:.2f}" y1="{mid_y + 0.12 * sec_size:.2f}" x2="{lx2:.2f}" y2="{mid_y + 0.12 * sec_size:.2f}" '
                                    f'stroke="{s.rule_color}" stroke-width="1.2" stroke-dasharray="2,5"/>'
                                )
                            row_parts.append(
                                f'<text x="{cx + col_w - 8:.2f}" y="{mid_y + 0.32 * sub_size:.2f}" fill="{s.muted_color}" '
                                f'font-family="{font_esc}" font-size="{sub_size}" font-weight="bold" text-anchor="end">{xml_escape(page_txt)}</text>'
                            )
                    else:
                        mid_y = cur_y + rh / 2.0
                        indent_x = cx + 52.0
                        if entry.number is not None:
                            num_w = text_width(entry.number, sub_size, font=font, bold=True)
                            row_parts.append(
                                f'<text x="{indent_x:.2f}" y="{mid_y + 0.33 * sub_size:.2f}" fill="{s.accent_color}" '
                                f'font-family="{font_esc}" font-size="{sub_size}" font-weight="bold" text-anchor="start">{xml_escape(entry.number)}</text>'
                            )
                            tx = indent_x + num_w + 10.0
                        else:
                            tx = indent_x
                        avail = max(30.0, col_w - (tx - cx) - page_w - 10.0)
                        lbl = _ellipsize_line(entry.title, sub_size, avail, font, False, enable_math=slide.math)
                        row_parts.append(
                            f'<text x="{tx:.2f}" y="{mid_y + 0.33 * sub_size:.2f}" fill="{s.text_color}" '
                            f'font-family="{font_esc}" font-size="{sub_size}" text-anchor="start">{xml_escape(lbl)}</text>'
                        )
                        if page_txt:
                            row_parts.append(
                                f'<text x="{cx + col_w - 8:.2f}" y="{mid_y + 0.32 * sub_size:.2f}" fill="{s.muted_color}" '
                                f'font-family="{font_esc}" font-size="{round(sub_size * 0.94, 1)}" text-anchor="end">{xml_escape(page_txt)}</text>'
                            )
                    row_parts.append("</g>")
                    slide.contents.append("\n".join(row_parts))
                    cur_y += rh

    def addTitleSlide(
        self,
        title: str | None = None,
        subtitle: str | None = None,
        *,
        meta: str | None = None,
        notes: str | Sequence[str] | None = None,
        show_slide_number: bool = False,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        font: FontInput | None = None,
    ) -> Slide:
        """Append and return a centered title or section-divider slide.

        When ``title`` is omitted, ``self.title`` (and ``self.subtitle``) are
        used. ``meta`` adds an optional author/date line below the subtitle;
        ``notes`` attaches private speaker notes for the Presenter Console (``P``).
        """
        s = self._slideStyle(style, theme, font)
        main_title = self.title if title is None else title
        sub = (self.subtitle if title is None else None) if subtitle is None else subtitle

        slide = Slide(
            self.height,
            self.width,
            rows=1,
            cols=1,
            style=s,
            show_rule=False,
            notes=notes,
            tooltips=self.tooltips,
            numbering=self.numbering,
            math=self.math,
            executables=self.executables,
        )
        slide._deck = self
        slide._show_slide_number = bool(show_slide_number)
        if self._slides:
            self._refs.bind_pending_sections(len(self._slides))
        slide.title = main_title
        slide.subtitle = sub

        pad = float(s.padding)
        max_w = float(max(self.width - 2.4 * pad, 80))
        hx = (float(self.width) - max_w) / 2.0
        cx = float(self.width) / 2.0
        tsize = round(1.42 * float(s.title_size), 1)
        ssize = round(1.22 * float(s.subtitle_size), 1)
        msize = round(0.85 * float(s.body_size), 1)

        th = slide._measureHeadingHeight(main_title, max_w, size=tsize, bold=True, line_height=1.18) if main_title else 0.0
        sh = slide._measureHeadingHeight(sub, max_w, size=ssize, bold=False, line_height=1.3) if sub else 0.0
        mh = slide._measureHeadingHeight(meta, max_w, size=msize, bold=False, line_height=1.3) if meta else 0.0
        total = th + (26 + sh if sub else 0) + (28 + mh if meta else 0) + 22
        y = max(pad, (float(self.height) - total) / 2.0)

        # Short centered accent bar above the main title.
        slide.addLine(cx - 36, y, cx + 36, y, color=s.accent_color, thickness=4.5)
        y += 24
        if main_title:
            _, th_drawn = slide._addTextOrMathHeading(
                main_title,
                hx,
                y,
                max_w,
                color=s.title_color,
                size=tsize,
                bold=True,
                line_height=1.18,
                align="center",
            )
            y += th_drawn
        if sub:
            y += 20
            _, sh_drawn = slide._addTextOrMathHeading(
                sub,
                hx,
                y,
                max_w,
                color=s.subtitle_color,
                size=ssize,
                bold=False,
                line_height=1.3,
                align="center",
            )
            y += sh_drawn
        if meta:
            y += 28
            slide._addTextOrMathHeading(
                meta,
                hx,
                y,
                max_w,
                color=s.muted_color,
                size=msize,
                bold=False,
                line_height=1.3,
                align="center",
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
        show_slide_number: bool | None = None,
        notes: str | Sequence[str] | None = None,
        caption: str | None = None,
        label: str | None = None,
        numbered: bool | None = None,
        theme: SlideThemeName | None = None,
        style: SlideStyle | SlideThemeName | None = None,
        font: FontInput | None = None,
        tooltips: bool | None = None,
    ) -> Slide:
        """Create, append and return a :class:`Slide` (or wrap an existing ``canvas``).

        Pass ``canvas`` (any :class:`~svgflow.Canvas`, :class:`~svgflow.Plot`,
        :class:`~svgflow.Figure` or :class:`~svgflow.Flow`) to embed an already
        drawn figure as a slide (with optional ``caption``, ``label`` and
        ``numbered``). If ``canvas`` is already a :class:`Slide` and no new
        ``title``/``subtitle``/``caption`` is requested, it is appended directly.
        ``notes`` attaches private speaker notes for the Presenter Console (``P``).
        """
        if canvas is not None and not isinstance(canvas, Canvas):
            raise TypeError("canvas must be an svgflow Canvas (Canvas, Plot, Figure, Flow, Slide)")
        self._refs.bind_pending_sections(len(self._slides))
        if isinstance(canvas, Slide) and title is None and subtitle is None and caption is None and label is None:
            if notes is not None:
                canvas.addNotes(notes)
            canvas._deck = self
            eff_num = self.slide_numbers if show_slide_number is None else bool(show_slide_number)
            if show_slide_number is not None:
                canvas._show_slide_number = bool(show_slide_number)
            if eff_num and canvas._show_slide_number is not False and canvas._slots and canvas._col_x and canvas._row_y:
                short_d = float(min(canvas.height, canvas.width))
                d_sc = (short_d / 720.0) if (short_d < 680.0 or short_d > 820.0) else 1.0
                f_sz = max(12.0, round(0.65 * float(canvas.slide_style.body_size) * d_sc, 1))
                max_gy1 = float(canvas.height) - round(0.9 * float(canvas._effective_pad) + f_sz, 2)
                gx0 = float(canvas._col_x[0])
                gx1 = float(canvas._col_x[-1] + canvas._col_w[-1])
                gy0 = float(canvas._row_y[0])
                gy1 = float(canvas._row_y[-1] + canvas._row_h[-1])
                if gy1 > max_gy1 + 0.5:
                    canvas._reflowSlideGrid(gx0, gy0, max(60.0, gx1 - gx0), max(40.0, max_gy1 - gy0))
            self._slides.append((canvas.title, canvas))
            return canvas

        s = self._slideStyle(style, theme, font)
        foot = self.footer if footer is None else (footer or None)
        eff_show_num = self.slide_numbers if show_slide_number is None else bool(show_slide_number)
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
            notes=notes,
            tooltips=self.tooltips if tooltips is None else tooltips,
            numbering=self.numbering,
            math=self.math,
            executables=self.executables,
            _reserve_footer=bool(foot or eff_show_num),
            _custom_style_padding=isinstance(style, SlideStyle) or self._custom_style_padding,
        )
        slide._deck = self
        slide._show_slide_number = show_slide_number
        self._slides.append((title, slide))
        if canvas is not None:
            slide.placeCanvas(canvas, 0, 0, fit=True, caption=caption, label=label, numbered=numbered)
        return slide

    def _layoutBibEntries(
        self,
        ordered: list[BibEntry],
        iw: float,
        ih: float,
        sz: float,
        font: str,
    ) -> tuple[float, list[tuple[BibEntry, list[str], str | None, bool, float]]]:
        """Measure ``ordered`` bibliography entries at ``sz`` across width ``iw``."""
        lh = 1.32
        url_sz = round(0.88 * sz, 2)
        num_col_w = max(text_width(f"[{max(len(ordered), 1)}]", sz, font=font, bold=True) + 12.0, 2.2 * sz)
        avail_w = max(iw - num_col_w - 4.0, 60.0)
        measured: list[tuple[BibEntry, list[str], str | None, bool, float]] = []
        for entry in ordered:
            lines = wrap_text(entry.text, sz, avail_w, font=font) or [entry.text]
            url_lbl: str | None = None
            url_newline = False
            h = len(lines) * lh * sz
            if entry.url:
                url_lbl = "\u2197 " + format_url_label(entry.url, max_len=60)
                inline_w = text_width(lines[-1], sz, font=font) + 10.0 + text_width(url_lbl, url_sz, font=font)
                if inline_w <= avail_w:
                    url_newline = False
                else:
                    url_newline = True
                    h += 1.24 * url_sz
            measured.append((entry, lines, url_lbl, url_newline, h))
        return num_col_w, measured

    def _drawBibPage(
        self,
        slide: Slide,
        card: bool,
        num_col_w: float,
        sz: float,
        page_items: list[tuple[BibEntry, list[str], str | None, bool, float]],
    ) -> None:
        """Draw one page of measured IEEE bibliography entries onto ``slide``."""
        s = slide.slide_style
        ix, iy, _iw, _ih = slide._prepareTextCell(0, 0, 1, 1, None, card, None, None, 22 if card else 6)
        font = slide.default_font or DEFAULT_FONT
        slide.used_fonts.add(font)
        font_esc = xml_escape(get_font(font).css_family(), {'"': "&quot;"})
        lh = 1.32
        step = lh * sz
        url_sz = round(0.88 * sz, 2)
        item_gap = 0.52 * sz
        tx = ix + num_col_w
        badge_x = ix + num_col_w - 10.0
        cur_y = iy + 4.0

        for entry, lines, url_lbl, url_newline, item_h in page_items:
            base_y = cur_y + 0.82 * sz
            parts: list[str] = [
                f'<g class="sf-bib-entry">',
                f'<text x="{badge_x:.2f}" y="{base_y:.2f}" fill="{s.accent_color}" '
                f'font-family="{font_esc}" font-size="{sz}" font-weight="bold" '
                f'text-anchor="end">[{entry.number}]</text>',
            ]
            for line_i, line in enumerate(lines):
                ly = base_y + line_i * step
                parts.append(
                    f'<text x="{tx:.2f}" y="{ly:.2f}" fill="{s.text_color}" '
                    f'font-family="{font_esc}" font-size="{sz}" text-anchor="start">{xml_escape(line)}</text>'
                )
            if entry.url and url_lbl:
                safe_url = xml_escape(entry.url, {'"': "&quot;"})
                if url_newline:
                    ux = tx
                    uy = base_y + (len(lines) - 1) * step + 1.24 * url_sz
                else:
                    ux = tx + text_width(lines[-1], sz, font=font) + 10.0
                    uy = base_y + (len(lines) - 1) * step
                parts.append(
                    f'<a href="{safe_url}" xlink:href="{safe_url}" target="_blank" rel="noopener noreferrer">'
                    f'<text class="sf-bib-link" x="{ux:.2f}" y="{uy:.2f}" fill="{s.accent_color}" '
                    f'font-family="{font_esc}" font-size="{url_sz}" text-anchor="start">{xml_escape(url_lbl)}</text>'
                    "</a>"
                )
            parts.append("</g>")
            slide.contents.append("\n".join(parts))
            cur_y += item_h + item_gap

    def _buildBibliographySlides(
        self,
        ordered: list[BibEntry],
        first_slide: Slide,
        base_contents_len: int,
        base_defs_len: int,
        base_title: str,
        subtitle: str | None,
        card: bool,
        footer: str | None,
        style: SlideStyle,
    ) -> list[tuple[str, Slide]]:
        """Populate ``first_slide`` and return ``[(title, slide), ...]`` (paginating when needed)."""
        del first_slide.contents[base_contents_len:]
        del first_slide.defs[base_defs_len:]
        first_slide._occupied.clear()
        first_slide._slots.clear()

        if not ordered:
            ix, iy, _iw, _ih = first_slide._prepareTextCell(0, 0, 1, 1, None, card, None, None, 22 if card else 6)
            first_slide.addText(
                "No references defined.",
                ix,
                iy + 12,
                color=style.muted_color,
                size=style.body_size,
                anchor="start",
                baseline="hanging",
            )
            return [(base_title, first_slide)]

        # Probe available cell geometry without permanently claiming the cell:
        _cx, _cy, cell_w, cell_h = first_slide.cellBox(0, 0, 1, 1)
        inner_pad = 22.0 if card else 6.0
        iw = max(cell_w - 2 * inner_pad, 40.0)
        ih = max(cell_h - 2 * inner_pad - 4.0, 40.0)
        font = first_slide.default_font or DEFAULT_FONT

        max_sz = min(round(0.86 * float(style.body_size), 2), 17.5)
        floor_single_sz = 13.0

        def total_height(items: list[tuple[BibEntry, list[str], str | None, bool, float]], sz: float) -> float:
            """Return total vertical height for ``items`` with ``0.52 * sz`` inter-item spacing."""
            if not items:
                return 0.0
            return sum(it[4] for it in items) + 0.52 * sz * (len(items) - 1)

        num_w_max, items_max = self._layoutBibEntries(ordered, iw, ih, max_sz, font)
        if total_height(items_max, max_sz) <= ih:
            self._drawBibPage(first_slide, card, num_w_max, max_sz, items_max)
            return [(base_title, first_slide)]

        num_w_min, items_min = self._layoutBibEntries(ordered, iw, ih, floor_single_sz, font)
        if total_height(items_min, floor_single_sz) <= ih:
            lo, hi = floor_single_sz, max_sz
            best_sz, best_nw, best_items = floor_single_sz, num_w_min, items_min
            for _ in range(12):
                mid = (lo + hi) / 2.0
                nw_m, it_m = self._layoutBibEntries(ordered, iw, ih, mid, font)
                if total_height(it_m, mid) <= ih:
                    lo = mid
                    best_sz, best_nw, best_items = round(mid, 2), nw_m, it_m
                else:
                    hi = mid
            self._drawBibPage(first_slide, card, best_nw, best_sz, best_items)
            return [(base_title, first_slide)]

        # Paginate across multiple slides at a comfortable reading size:
        page_sz = max(14.0, min(max_sz, round(0.76 * float(style.body_size), 2)))
        page_nw, all_items = self._layoutBibEntries(ordered, iw, ih, page_sz, font)
        gap = 0.52 * page_sz
        pages: list[list[tuple[BibEntry, list[str], str | None, bool, float]]] = []
        cur_page: list[tuple[BibEntry, list[str], str | None, bool, float]] = []
        cur_h = 0.0
        for item in all_items:
            add_h = item[4] if not cur_page else (gap + item[4])
            if cur_page and cur_h + add_h > ih:
                pages.append(cur_page)
                cur_page = [item]
                cur_h = item[4]
            else:
                cur_page.append(item)
                cur_h += add_h
        if cur_page:
            pages.append(cur_page)

        n_pages = len(pages)
        out_slides: list[tuple[str, Slide]] = []
        for p_idx, page_entries in enumerate(pages):
            page_title = f"{base_title} ({p_idx + 1}/{n_pages})" if n_pages > 1 else base_title
            if p_idx == 0:
                sl = first_slide
                if n_pages > 1:
                    # Rebuild first_slide header only if paginated, keeping user's slide object for page 1:
                    sl.title = page_title
            else:
                sl = Slide(
                    self.height,
                    self.width,
                    rows=1,
                    cols=1,
                    title=page_title,
                    subtitle=subtitle,
                    style=style,
                    footer=footer,
                    tooltips=self.tooltips,
                    numbering=self.numbering,
                    math=self.math,
                    executables=self.executables,
                    _reserve_footer=bool(footer or self.slide_numbers),
                    _custom_style_padding=self._custom_style_padding,
                )
                sl._deck = self
            self._drawBibPage(sl, card, page_nw, page_sz, page_entries)
            out_slides.append((page_title, sl))
        return out_slides

    def _prepareDeferredSlides(self) -> list[tuple[str | None, Canvas]]:
        """Assign IEEE citation numbers and populate deferred TOC and References slides."""
        raw_chunks: list[str] = []
        for idx, (lbl, canvas) in enumerate(self._slides):
            if self._bib_spec is not None and canvas is self._bib_spec.slide:
                continue
            if lbl:
                raw_chunks.append(str(lbl))
            raw_chunks.extend(_collect_canvas_texts(canvas))

        ordered_bib = self._refs.assign_citation_numbers(raw_chunks, strict=True)
        for e in ordered_bib:
            e.slide_index = None

        render_slides: list[tuple[str | None, Canvas]] = list(self._slides)

        if self._bib_spec is not None:
            spec = self._bib_spec
            pos = next((i for i, (_, c) in enumerate(render_slides) if c is spec.slide), len(render_slides) - 1)
            built = self._buildBibliographySlides(
                ordered_bib,
                spec.slide,
                spec.base_contents_len,
                spec.base_defs_len,
                spec.title,
                spec.subtitle,
                spec.card,
                spec.footer,
                spec.style,
            )
            render_slides[pos : pos + 1] = built
            # Assign each BibEntry's target slide_index to the exact page containing it:
            self._bindBibSlideIndices(ordered_bib, built, pos)
        elif ordered_bib and self.auto_references and render_slides:
            foot = self.footer
            first_auto = Slide(
                self.height,
                self.width,
                rows=1,
                cols=1,
                title=self.references_title,
                style=self.style,
                footer=foot,
                tooltips=self.tooltips,
                numbering=self.numbering,
                math=self.math,
                executables=self.executables,
                _reserve_footer=bool(foot or self.slide_numbers),
                _custom_style_padding=self._custom_style_padding,
            )
            first_auto._deck = self
            start_pos = len(render_slides)
            built = self._buildBibliographySlides(
                ordered_bib,
                first_auto,
                len(first_auto.contents),
                len(first_auto.defs),
                self.references_title,
                None,
                False,
                foot,
                self.style,
            )
            if len(built) > 1:
                # Re-create page 1 with "(1/N)" header so multi-page auto-references match page 2..N:
                first_paged = Slide(
                    self.height,
                    self.width,
                    rows=1,
                    cols=1,
                    title=f"{self.references_title} (1/{len(built)})",
                    style=self.style,
                    footer=foot,
                    tooltips=self.tooltips,
                    numbering=self.numbering,
                    math=self.math,
                    executables=self.executables,
                    _reserve_footer=bool(foot or self.slide_numbers),
                    _custom_style_padding=self._custom_style_padding,
                )
                first_paged._deck = self
                built = self._buildBibliographySlides(
                    ordered_bib,
                    first_paged,
                    len(first_paged.contents),
                    len(first_paged.defs),
                    self.references_title,
                    None,
                    False,
                    foot,
                    self.style,
                )
            render_slides.extend(built)
            self._bindBibSlideIndices(ordered_bib, built, start_pos)

        self._active_slides = render_slides
        self._prepareTocSlides()
        return render_slides

    @staticmethod
    def _bindBibSlideIndices(
        ordered: list[BibEntry],
        built_pages: list[tuple[str, Slide]],
        start_pos: int,
    ) -> None:
        """Map each :class:`BibEntry` to the 0-based deck slide index where ``[N]`` was drawn."""
        for offset, (_, sl) in enumerate(built_pages):
            joined = "\n".join(str(c) for c in sl.contents if isinstance(c, str))
            for entry in ordered:
                if entry.slide_index is None and f">[{entry.number}]</text>" in joined:
                    entry.slide_index = start_pos + offset

    @contextmanager
    def _renderSession(self) -> Iterator[list[tuple[str | None, Canvas]]]:
        """Prepare deferred TOC and References slides for one complete deck serialization pass."""
        saved_sec_idx = [rec.slide_index for rec in self._refs.sections]
        saved_lbl_idx = {k: v.slide_index for k, v in self._refs.labels.items()}
        saved_bib_title = self._bib_spec.slide.title if self._bib_spec is not None else None
        try:
            self._in_render_session = True
            # Temporarily shift section/label slide targets after an expanded multi-page explicit bibliography:
            render_slides = self._prepareDeferredSlides()
            if self._bib_spec is not None and len(render_slides) > len(self._slides):
                extra = len(render_slides) - len(self._slides)
                bib_orig_pos = next(
                    (i for i, (_, c) in enumerate(self._slides) if c is self._bib_spec.slide),
                    len(self._slides),
                )
                for rec in self._refs.sections:
                    if rec.slide_index is not None and rec.slide_index > bib_orig_pos:
                        rec.slide_index += extra
                for entry in self._refs.labels.values():
                    if entry.slide_index is not None and entry.slide_index > bib_orig_pos:
                        entry.slide_index += extra
                self._prepareTocSlides()
            yield render_slides
        finally:
            self._in_render_session = False
            self._active_slides = None
            for rec, orig in zip(self._refs.sections, saved_sec_idx):
                rec.slide_index = orig
            for k, orig_idx in saved_lbl_idx.items():
                if k in self._refs.labels:
                    self._refs.labels[k].slide_index = orig_idx
            if self._bib_spec is not None:
                self._bib_spec.slide.title = saved_bib_title

    def _payload(self, compress: bool = False, *, tex_sink: list[str] | None = None) -> tuple[dict[str, Any], set[str]]:
        """Serialize every slide to ID-uniquified inline SVG and collect used fonts."""
        slides, fonts = [], set()
        if self.style.font is not None:
            fonts.add(self.style.font)
        with self._renderSession() as render_slides:
            for i, (label, canvas) in enumerate(render_slides):
                svg, used = canvas._svgDocument(embed_fonts=False)
                if self.math and getattr(canvas, "math", True):
                    svg = upgrade_svg_math_text(svg)
                fonts |= used
                if tex_sink is not None:
                    scan_markup_math_and_tips(
                        svg,
                        tex_sink,
                        include_tips=bool(self.math and self.tooltips and getattr(canvas, "math", True)),
                    )
                slide_ttl = label or getattr(canvas, "title", None) or ""
                if self.math and tex_sink is not None:
                    collect_math_tex(slide_ttl, tex_sink)
                entry: dict[str, Any] = {
                    "t": slide_ttl,
                    "w": canvas.width,
                    "h": canvas.height,
                    **svg_field(uniquify_svg_ids(svg, f"s{i}"), compress),
                }
                if self.math and slide_ttl and has_math_tokens(slide_ttl):
                    plain_ttl = approx_math_plain_text(slide_ttl)
                    if plain_ttl != slide_ttl:
                        entry["pt"] = plain_ttl
                note_txt = getattr(canvas, "notes", "") or ""
                if note_txt:
                    entry["n"] = note_txt
                    if self.math and has_math_tokens(note_txt):
                        entry["nh"] = format_html_segments(
                            note_txt,
                            html.escape,
                            enable_math=True,
                            tex_sink=tex_sink,
                            xhtml=False,
                        )
                slides.append(entry)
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
        tex_sink: list[str] = []
        payload, fonts = self._payload(compress, tex_sink=tex_sink)
        print_page = f"\n@media print {{ @page {{ size: {self.width}px {self.height}px; margin: 0; }} }}\n"
        page_title = approx_math_plain_text(self.title) if (self.math and has_math_tokens(self.title)) else self.title
        return build_html_page(
            page_title,
            _DECK_CSS + print_page,
            fonts,
            _DECK_BODY,
            payload,
            _DECK_JS,
            page_font=self.style.font,
            katex_tex=tex_sink if tex_sink else None,
        )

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

        with self._renderSession() as render_slides:
            for i, (label, canvas) in enumerate(render_slides):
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

