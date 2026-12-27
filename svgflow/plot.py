"""2D data plotting engine (:class:`Plot` and :class:`PlotStyle`)."""

from __future__ import annotations

import math
import re
import warnings
from typing import TYPE_CHECKING, Any, Iterable, Literal, Sequence
from xml.sax.saxutils import escape as xml_escape
import numpy as np

from . import _plot_charts, canvas as _canvas_mod
from ._palettes import (
    ARROW_SHAPES,
    COLORMAPS,
    PALETTES,
    ArrowStyle,
    AxisScale,
    Color,
    ColormapName,
    Directed,
    LegendAnchor,
    MarkerType,
    Number,
    PaletteName,
    Point,
    TextAnchor,
    TextBaseline,
    TooltipSpec,
    _PALETTE_ALIASES,
    _SUPERSCRIPT_MAP,
    _parse_rgb_stop,
    _resolve_colormap,
    _sample_colormap,
)
from .canvas import (
    Canvas,
    _LEGEND_LINE_LEN,
    _LEGEND_PAD_LEFT,
    _LEGEND_ROW_LH,
    _LEGEND_SWATCH_W,
    _LEGEND_TEXT_GAP,
    _apply_tick_format,
    _format_tooltip_number,
    _layout_legend_columns,
    _legend_dash_spec,
    _measure_legend_entries,
    _measure_line_metrics,
    _measure_text_width,
    _normalize_legend_anchor,
    _tooltip_attrs,
    _wrap_text_math_aware,
)
from .external_figures import ExecutablePaths, tex2svg
from .katex_bundle import approx_math_plain_text, has_math_tokens, has_tall_math
from .text_metrics import FontInput, is_bold, is_italic, resolve_font, text_width, wrap_text

if TYPE_CHECKING:
    from .figure import Figure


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
        ``"earth"``, ``"solarized"``, ``"neon"``, ``"sunlight"``, ``"amber"``,
        ``"emerald"``, ``"teal"``, ``"ember"``, ``"evergreen"``.
        """
        key = name
        if isinstance(name, str) and key not in PALETTES:
            norm = name.strip().lower().replace("-", "_").replace(" ", "_")
            key = _PALETTE_ALIASES.get(norm, norm)  # type: ignore[assignment]
        if key not in PALETTES:
            raise ValueError(f"unknown theme {name!r}; available themes: {', '.join(PALETTES)}")
        overrides = dict(palette=PALETTES[key], **overrides)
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
                _, w, h = _canvas_mod.tex2svg(str(tex), self.curr_latex_eq_num, executables=self.executables)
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

    # Statistical, financial, and 2D scientific chart methods (implemented in _plot_charts.py)
    addBoxPlot = _plot_charts.addBoxPlot
    addGantt = _plot_charts.addGantt
    _drawColorbar = _plot_charts._drawColorbar
    addHeatmap = _plot_charts.addHeatmap
    addBubblePlot = _plot_charts.addBubblePlot
    addCandlestick = _plot_charts.addCandlestick
    addContour = _plot_charts.addContour
    addHistogram = _plot_charts.addHistogram
    addEcdf = _plot_charts.addEcdf
    addViolinPlot = _plot_charts.addViolinPlot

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
