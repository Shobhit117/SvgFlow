# Author: Shobhit Bhatnagar
# email: shb.bhatnagar.96@gmail.com
# Optional external tools are configured through ExecutablePaths.

"""Core vector SVG canvas primitives (:class:`Canvas`) and shared layout helpers."""

from __future__ import annotations

import math
import os
import re
from subprocess import CalledProcessError, run
import tempfile
from typing import Any, Iterable, Literal, Mapping, Sequence
from xml.sax.saxutils import escape as xml_escape
import numpy as np

from ._palettes import (
    ARROW_SHAPES,
    COLORMAPS,
    FLOW_THEMES,
    NAMED_COLORS,
    PALETTES,
    ArrowStyle,
    AxisScale,
    Color,
    ColormapName,
    Directed,
    ExportBackend,
    ExportType,
    FlowThemeName,
    GradientSpread,
    ImageFit,
    LegendAnchor,
    MarkerType,
    NodeShape,
    Number,
    PaletteName,
    Point,
    Port,
    PositionBaseline,
    SvgBackend,
    TextAnchor,
    TextBaseline,
    TooltipSpec,
    _FLOW_THEME_ALIASES,
    _NAMED_RGB,
    _PALETTE_ALIASES,
    _SUPERSCRIPT_MAP,
    _parse_rgb_stop,
    _resolve_colormap,
    _sample_colormap,
)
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
from .tables import (
    TableAlign,
    TableLines,
    TableStyle,
    normalize_table,
    render_svg_table,
    resolve_table_style,
)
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

    def toSvg(self, *, embed_fonts: bool = True, katex: bool = False) -> str:
        """Return a complete SVG document without clearing the drawing.

        Includes definitions, embedded file-backed fonts and any subplots.
        No file is written; the string can be embedded in a web page or passed
        to another SVG consumer. The background remains transparent unless
        ``background`` was set. ``embed_fonts=False`` omits the ``@font-face``
        rules (e.g. when a host page declares them once for many SVGs).

        Pass ``katex=True`` (requires optional ``svgflow[playwright]``) to
        hydrate any ``$...$`` / ``\\(...\\)`` / ``$$...$$`` math spans into
        self-contained, zero-JavaScript offline KaTeX ``<foreignObject>`` markup
        with embedded WOFF2 math fonts.
        """
        if katex:
            from .playwright_export import render_standalone_katex_svg

            return render_standalone_katex_svg(self, embed_fonts=embed_fonts)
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

    def save(self, filename: str | os.PathLike[str], *, katex: bool = False) -> None:
        """Write :meth:`toSvg` to a UTF-8 file, replacing existing contents.

        Accepts strings and path-like objects. Parent directories must already
        exist. Saving does not clear the canvas and needs no external program
        unless ``katex=True`` is requested (which pre-renders offline KaTeX
        ``<foreignObject>`` math into a standalone ``.svg`` via Playwright).
        """
        with open(filename, 'w', encoding="utf-8") as f:
            f.write(self.toSvg(katex=katex))
    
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

    def export(
        self,
        filename: str | os.PathLike[str],
        export_type: ExportType = 'png',
        dpi: int = 200,
        *,
        backend: ExportBackend = 'inkscape',
        katex: bool | Literal['auto'] = 'auto',
    ) -> None:
        """Export the canvas to PNG, PDF, or standalone KaTeX SVG via Inkscape or Playwright.

        * ``backend="inkscape"`` (default): exports ``'png'`` or ``'pdf'`` using
          Inkscape CLI, exposing registered file-backed fonts via a temporary
          fontconfig setup.
        * ``backend="playwright"`` (requires ``pip install "svgflow[playwright]"``):
          exports ``'png'``, ``'pdf'``, or standalone ``'svg'`` using headless
          Chromium, natively rendering ``@font-face`` fonts and offline KaTeX
          ``$...$`` math (when ``katex`` is ``'auto'`` or ``True``) without
          requiring Inkscape or ``pdflatex``.
        * ``backend="auto"``: selects ``'playwright'`` when installed (or for
          ``export_type='svg'``), falling back to ``'inkscape'`` otherwise.
        """
        from .playwright_export import export_canvas_playwright, resolve_export_backend

        eff_backend = resolve_export_backend(backend, export_type=export_type)
        if eff_backend == 'playwright':
            use_katex = katex is not False
            export_canvas_playwright(self, filename, export_type=export_type, dpi=dpi, katex=use_katex)
            return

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


# Backward-compatible re-exports for callers importing subclasses from svgflow.canvas
from .plot import Plot, PlotStyle  # noqa: E402
from .flow import Flow, FlowStyle  # noqa: E402
from .figure import Figure, _SubplotSlot  # noqa: E402
