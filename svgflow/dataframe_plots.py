"""One plot per key combination of a table, for interactive HTML reports.

A table (pandas/polars DataFrame, dict of columns or list of row dicts) is
split into groups by its *key* columns. Every group becomes one SVG plot of
the *y* column(s) against the *x* column. :class:`HtmlReport` embeds the plots
in a single, dependency-free HTML page with hierarchical drop-down menus.

pandas is **not** required: any object supporting ``table[column]`` that
returns a sequence works, as do plain Python containers.
"""

from __future__ import annotations

import datetime as _dt
import inspect
import math
import string
from typing import Any, Callable, Iterable, Literal, Mapping, Sequence

import numpy as np

from .canvas import (
    AxisScale,
    LegendAnchor,
    MarkerType,
    PALETTES,
    Canvas,
    Color,
    PaletteName,
    Plot,
    PlotStyle,
    _apply_tick_format,
    _format_tooltip_number,
    _normalize_legend_anchor,
)
from .text_metrics import DEFAULT_FONT, FontInput, resolve_font, text_width, wrap_text

PlotKind = Literal["line", "scatter", "line+markers", "step", "bar", "bubble", "candlestick", "histogram", "ecdf"]
PLOT_KINDS = ("line", "scatter", "line+markers", "step", "bar", "bubble", "candlestick", "histogram", "ecdf")
MISSING_LABEL = "(missing)"
_BUILTIN_TIP_VARS = {"x", "y", "y_start", "series", "x_label", "y_label", "y_start_label"}
_STYLE_DASHES: tuple[bool | str, ...] = (False, True, "2,2.5", "7,3,2,3")
_STYLE_MARKERS: tuple[MarkerType, ...] = ("circle", "square", "cross")

_EPOCH = _dt.datetime(1970, 1, 1)
_EPOCH_UTC = _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc)


# --------------------------------------------------------------------------- #
# Table normalisation
# --------------------------------------------------------------------------- #

def _column_values(col: Any) -> list[Any]:
    """Convert a column (Series, array, list, ...) to a list of Python scalars."""
    if hasattr(col, "to_list"):  # polars Series (and pandas >= 2 alias)
        values = col.to_list()
    elif getattr(getattr(col, "dtype", None), "kind", None) == "M" and hasattr(col, "astype") and not hasattr(col, "dt"):
        values = col.astype("datetime64[us]").tolist()  # numpy datetime64 array
    elif hasattr(col, "tolist"):
        values = col.tolist()
    else:
        values = list(col)
    return [_scalar(v) for v in values]


def _scalar(v: Any) -> Any:
    """Unwrap numpy scalars and normalise every flavour of missing value to ``None``."""
    if isinstance(v, np.datetime64):
        v = v.astype("datetime64[us]").item() if not np.isnat(v) else None
    elif isinstance(v, np.generic):
        v = v.item()
    if v is None:
        return None
    try:
        if v != v:  # NaN, NaT
            return None
    except (TypeError, ValueError):  # pandas.NA and friends refuse truthiness
        return None
    return v


def _table_columns(data: Any, names: Sequence[str] | None) -> dict[str, list[Any]]:
    """Return ``{name: values}`` for ``names`` (all columns when ``None``)."""
    if isinstance(data, Mapping):
        available = list(data.keys())
        getter: Callable[[str], Any] = data.__getitem__
    elif hasattr(data, "columns") and hasattr(data, "__getitem__"):  # pandas / polars DataFrame
        available = [str(c) if not isinstance(c, str) else c for c in data.columns]
        lookup = {str(c): c for c in data.columns}
        getter = lambda name: data[lookup.get(name, name)]
    elif isinstance(data, Iterable) and not isinstance(data, (str, bytes)):
        rows = list(data)
        if not all(isinstance(r, Mapping) for r in rows):
            raise TypeError("a list-like table must contain one mapping (dict) per row")
        available = list(dict.fromkeys(k for r in rows for k in r))
        records = {name: [r.get(name) for r in rows] for name in available}
        getter = records.__getitem__
    else:
        raise TypeError(f"unsupported table type {type(data).__name__}: pass a DataFrame, a dict of columns or a list of row dicts")
    wanted = available if names is None else list(names)
    missing = [n for n in wanted if n not in available]
    if missing:
        raise KeyError(f"column(s) {missing} not found; available columns: {available}")
    columns = {name: _column_values(getter(name)) for name in wanted}
    lengths = {len(v) for v in columns.values()}
    if len(lengths) > 1:
        raise ValueError(f"all columns must have the same length, got lengths {sorted(lengths)}")
    return columns


# --------------------------------------------------------------------------- #
# Value helpers
# --------------------------------------------------------------------------- #

def _is_number(v: Any) -> bool:
    """True for ints and floats, excluding booleans."""
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_datetime(v: Any) -> bool:
    """True for ``datetime.date``/``datetime.datetime`` (incl. pandas Timestamps)."""
    return isinstance(v, (_dt.datetime, _dt.date))


def _to_seconds(v: _dt.date) -> float:
    """Seconds since the Unix epoch; naive datetimes are treated as UTC wall time."""
    if not isinstance(v, _dt.datetime):
        v = _dt.datetime(v.year, v.month, v.day)
    if v.tzinfo is not None:
        return (v - _EPOCH_UTC).total_seconds()
    return (v - _EPOCH).total_seconds()


def _from_seconds(s: float) -> _dt.datetime:
    """Inverse of :func:`_to_seconds` as a naive datetime."""
    return _EPOCH + _dt.timedelta(seconds=float(s))


def value_label(v: Any) -> str:
    """Return the display text used for a key value in menus, sliders and titles."""
    if v is None:
        return MISSING_LABEL
    if isinstance(v, float):
        v = 0.0 if v == 0.0 else v
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else f"{v:.12g}"
    if isinstance(v, _dt.datetime):
        if (v.hour, v.minute, v.second, v.microsecond) == (0, 0, 0, 0) and v.tzinfo is None:
            return v.date().isoformat()
        return v.isoformat(sep=" ")
    if isinstance(v, _dt.date):
        return v.isoformat()
    return str(v)


def _sort_key(v: Any) -> tuple[int, Any]:
    """Total order over mixed key values: numbers, dates, text, then missing."""
    if v is None:
        return (3, 0)
    if isinstance(v, bool) or _is_number(v):
        return (0, float(v))
    if _is_datetime(v):
        return (1, _to_seconds(v))
    return (2, str(v))


# --------------------------------------------------------------------------- #
# Axis helpers
# --------------------------------------------------------------------------- #

def _nice_step(span: float, target: int) -> float:
    """1/2/2.5/5 x 10^k step whose interval count across ``span`` is closest to ``target``."""
    t = max(target, 1)
    raw = span / t
    mag = 10.0 ** math.floor(math.log10(raw))
    candidates = [m * mag for m in (0.5, 1.0, 2.0, 2.5, 5.0, 10.0)]
    return min(candidates, key=lambda s: (abs(span / s - t), -s))


def _format_tick(v: float, step: float) -> str:
    """Format a tick value with just enough decimals for ``step``."""
    mantissa = step / 10.0 ** math.floor(math.log10(step))
    decimals = max(0, int(-math.floor(math.log10(step))) + (1 if abs(mantissa - 2.5) < 1e-9 else 0))
    if abs(v) >= 1e7 or decimals > 6:
        return f"{v:.6g}"
    label = f"{v:.{decimals}f}"
    return "0" if label.strip("-0.") == "" else label


def _format_bound_tick(v: float, ticks: Sequence[tuple[float, str]], span: float) -> str:
    """Format an explicit axis bound (such as ``ylo`` at the origin) to harmonize with ``ticks``."""
    v = 0.0 if abs(v) <= 1e-12 * max(span, 1e-30) else v
    step_est = abs(ticks[1][0] - ticks[0][0]) if len(ticks) >= 2 else (span / 5.0 if span > 0 else 1.0)
    step_exp = math.floor(math.log10(step_est))
    mantissa = step_est / (10.0 ** step_exp)
    step_dec = max(0, int(-step_exp) + (1 if abs(mantissa - 2.5) < 1e-6 else 0))
    if abs(v - round(v, step_dec)) <= 1e-9 * max(1.0, abs(v)):
        return _format_tick(v, step_est)
    max_dec = step_dec + 2
    if abs(v) >= 1e7 or max_dec > 6:
        return f"{v:.6g}"
    label = f"{round(v, max_dec):.{max_dec}f}".rstrip("0").rstrip(".")
    return "0" if label in ("", "-0") else label


def nice_axis(lo: float, hi: float, target: int = 6, *, include_zero: bool = False, snap: bool = True) -> tuple[float, float, list[tuple[float, str]]]:
    """Return ``(lo, hi, ticks)`` for a numeric axis with round tick values.

    ``snap=True`` widens the range to the nearest tick on each side.
    ``snap=False`` keeps ``(lo, hi)`` fixed and picks a ``1/2/2.5/5 x 10^k`` step
    that preserves tick density near ``target`` and favors endpoint alignment.
    Degenerate (single-value) ranges are widened symmetrically.
    """
    if include_zero:
        lo, hi = min(lo, 0.0), max(hi, 0.0)
    if hi - lo <= 1e-12 * max(1.0, abs(lo), abs(hi)):
        pad = abs(lo) * 0.1 or 1.0
        lo, hi = lo - pad, hi + pad
    span = hi - lo
    t = max(target, 1)
    raw = span / t
    base_exp = math.floor(math.log10(raw))
    mult_pen = {1.0: 0.0, 2.0: 0.05, 5.0: 0.10, 2.5: 0.20}
    best_score: float | None = None
    step = _nice_step(span, t)
    for exp in (base_exp - 1, base_exp, base_exp + 1):
        mag = 10.0 ** exp
        for mult in (1.0, 2.0, 2.5, 5.0):
            s = mult * mag
            if snap:
                slo = math.floor(lo / s + 1e-9) * s
                shi = math.ceil(hi / s - 1e-9) * s
                n_int = max(1, round((shi - slo) / s))
                diff = n_int - t
                err = abs(diff) * 1.35 if diff < 0 else float(diff)
                if t >= 2 and n_int < 2:
                    err += 10.0
                waste = ((shi - slo) - span) / span
                score = err + 0.15 * waste + mult_pen[mult]
            else:
                k0_c = math.ceil(lo / s - 1e-9)
                k1_c = math.floor(hi / s + 1e-9)
                n_ticks = max(0, k1_c - k0_c + 1)
                want = t + 1
                diff = n_ticks - want
                err = abs(diff) * 1.35 if diff < 0 else float(diff) * 0.9
                if n_ticks < 2:
                    err += 20.0 + (2 - n_ticks) * 10.0
                elif t >= 3 and n_ticks < 3:
                    err += 5.0
                lo_hit = n_ticks > 0 and abs(k0_c * s - lo) <= 1e-9 * max(1.0, abs(lo), s)
                hi_hit = n_ticks > 0 and abs(k1_c * s - hi) <= 1e-9 * max(1.0, abs(hi), s)
                bonus = (0.45 if lo_hit else 0.0) + (0.25 if hi_hit else 0.0)
                score = err - bonus + mult_pen[mult]
            if best_score is None or score < best_score:
                best_score = score
                step = s
    if snap:
        lo = math.floor(lo / step + 1e-9) * step
        hi = math.ceil(hi / step - 1e-9) * step
    k0, k1 = math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9)
    ticks = []
    for k in range(k0, k1 + 1):
        v = k * step
        v = 0.0 if abs(v) < 1e-12 * step else v
        ticks.append((v, _format_tick(v, step)))
    return lo, hi, ticks


_TIME_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 2 * 86400, 7 * 86400, 14 * 86400]
_MONTH_STEPS = [1, 2, 3, 6, 12, 24, 60, 120, 240, 600]


def datetime_ticks(lo: float, hi: float, target: int = 6) -> list[tuple[float, str]]:
    """Ticks for an axis in epoch seconds, aligned to calendar units."""
    span = hi - lo
    raw = span / max(target, 1)
    if raw <= _TIME_STEPS[-1]:
        step = next((s for s in _TIME_STEPS if s >= raw), _TIME_STEPS[-1])
        if step < 86400:
            fmt = "%H:%M:%S" if step < 60 else "%H:%M"
            if span > 86400:
                fmt = "%m-%d " + fmt
        else:
            fmt = "%Y-%m-%d"
        first = math.ceil(lo / step - 1e-9) * step
        values = [first + i * step for i in range(int((hi - first) // step) + 1)]
        return [(v, _from_seconds(v).strftime(fmt)) for v in values]
    months = next((m for m in _MONTH_STEPS if m * 30.44 * 86400 >= raw), _MONTH_STEPS[-1])
    fmt = "%Y" if months % 12 == 0 else "%Y-%m"
    start = _from_seconds(lo)
    index = start.year * 12 + start.month - 1
    if (start.day, start.hour, start.minute, start.second) != (1, 0, 0, 0):
        index += 1
    index = math.ceil(index / months) * months
    ticks = []
    while True:
        moment = _dt.datetime(index // 12, index % 12 + 1, 1)
        s = _to_seconds(moment)
        if s > hi + 1e-6:
            break
        ticks.append((s, moment.strftime(fmt)))
        index += months
    return ticks


def _truncate(text: str, limit: int = 40) -> str:
    """Shorten overly long category label lines with an ellipsis."""
    return "\n".join(ln if len(ln) <= limit else ln[: limit - 1] + "\u2026" for ln in text.split("\n"))


# --------------------------------------------------------------------------- #
# Public classes
# --------------------------------------------------------------------------- #

class Panel:
    """One rendered key combination: raw ``key`` values, their labels and the canvas."""

    __slots__ = ("key", "labels", "canvas")

    def __init__(self, key: tuple[Any, ...], labels: tuple[str, ...], canvas: Canvas) -> None:
        """Store the raw key tuple, its display labels and the rendered canvas."""
        self.key, self.labels, self.canvas = key, labels, canvas


class _SeriesSpec:
    """Internal visual and data specification for one rendered series in :class:`DataFramePlots`."""

    __slots__ = ("index", "y_col", "start_spec", "raw_name", "display_name", "color", "dashed", "marker")

    def __init__(
        self,
        index: int,
        y_col: str,
        start_spec: str | float | None,
        raw_name: str,
        display_name: str,
        color: Color,
        dashed: bool | str = False,
        marker: MarkerType | None = None,
    ) -> None:
        """Store resolved column bindings, display label, color, dash pattern, and marker style."""
        self.index = index
        self.y_col = y_col
        self.start_spec = start_spec
        self.raw_name = raw_name
        self.display_name = display_name
        self.color = color
        self.dashed = dashed
        self.marker = marker


class DataFramePlots:
    """Plots of ``y`` against ``x`` for every unique combination of ``keys``.

    ``data`` is a pandas/polars DataFrame, a dict of equally long columns or a
    list of row dicts. ``keys`` are the grouping columns, in menu hierarchy
    order; ``x`` is one column and ``y`` one or more columns (one series each),
    or pass ``hue="col"`` (alias ``series="col"``) and optional
    ``style="family_col"`` (alias ``style_col=``) for long-form tidy DataFrames
    where series do not share common ``x`` coordinates.

    ``dropdowns`` is the number of leading key columns controlled by interactive
    widgets in the HTML page (default: all keys, so exactly one plot is shown).
    With ``dropdowns=m < len(keys)``, the page shows every plot that matches
    the first ``m`` selections, one per combination of the remaining keys.
    Pass ``sliders=True`` to render numeric controlled keys as slider bars
    instead of drop-down menus, or ``sliders=["a", "b"]`` to choose specific
    controlled key columns for slider bars.

    Built-in ``kind`` values are ``"line"``, ``"scatter"``,
    ``"line+markers"``, ``"step"``, ``"bar"`` (grouped by default, ``stacked=True``
    for stacked bars, or ``y_start`` for floating/range bars) and ``"bubble"``
    (variable-size circle scatter using ``size="col"``). Pass ``stacked=True``
    with ``"line"`` / ``"line+markers"`` / ``"step"`` for stacked area charts.
    Declarative reference lines are supported via ``hline=``, ``vline=``, and
    ``abline=True`` (alias ``diagonal=True`` for ``y = x``, or ``abline=(slope, intercept)``).
    Pass ``xformat`` / ``yformat`` (e.g. ``"{:.1%}"``, ``"${:,.0f}"``) and
    ``labels`` (alias ``label_map``) to format ticks, tooltips and display names.

    ``legend`` accepts ``"auto"`` (collision-avoiding inside the plot), any
    compass anchor (``"NE"``, ``"NW"``, ...), outside panel anchors ``"right"``,
    ``"bottom"``, ``"top"``, or ``False`` / ``None``.

    For full control pass ``render(key_dict, rows) -> Canvas``; ``rows`` is a
    dict mapping every column of the table to the group's values (in table
    order). Any :class:`Canvas` (``Plot``, ``Figure``, ``Flow`` ...) may be
    returned; the built-in options above are then ignored.
    """

    def __init__(
        self,
        data: Any,
        *,
        keys: str | Sequence[str] = (),
        x: str | None = None,
        y: str | Sequence[str] | None = None,
        hue: str | None = None,
        series: str | None = None,
        style_col: str | None = None,
        y_start: str | float | Sequence[str | float | None] | None = None,
        stacked: bool = False,
        size: str | None = None,
        size_range: tuple[float, float] = (4.5, 22.0),
        open: str | None = None,
        high: str | None = None,
        low: str | None = None,
        close: str | None = None,
        bins: int | str | Sequence[float] = "auto",
        density: bool = False,
        kde: bool = False,
        complementary: bool = False,
        xscale: AxisScale = "linear",
        yscale: AxisScale = "linear",
        xbase: float = 10.0,
        ybase: float = 10.0,
        dropdowns: int | None = None,
        sliders: bool | str | Sequence[str] = False,
        kind: PlotKind = "line",
        width: float = 640,
        height: float = 400,
        theme: PaletteName | str | None = None,
        style: PlotStyle | str | None = None,
        font: FontInput | None = None,
        title: str | Callable[[dict[str, Any]], str] | None = None,
        xlabel: str | None = None,
        ylabel: str | None = None,
        xformat: str | Callable[[Any], str] | None = None,
        yformat: str | Callable[[Any], str] | None = None,
        labels: Mapping[Any, str] | Callable[[Any], str] | None = None,
        label_map: Mapping[Any, str] | Callable[[Any], str] | None = None,
        colors: Sequence[Color] | None = None,
        thickness: float = 2,
        marker_scale: float = 0.8,
        legend: LegendAnchor | bool | None = "auto",
        legend_columns: int | None = None,
        legend_title: str | None = None,
        hline: Any = None,
        vline: Any = None,
        abline: bool | tuple[Any, ...] | Mapping[str, Any] | None = False,
        diagonal: bool = False,
        grid: bool = True,
        sharex: bool = False,
        sharey: bool = False,
        x_range: tuple[float, float] | None = None,
        y_range: tuple[float, float] | None = None,
        sort_keys: bool = True,
        sort_x: bool = True,
        background: Color | None = None,
        tooltips: bool | str | Sequence[str] | Callable[..., Any] = True,
        render: Callable[[dict[str, Any], dict[str, list[Any]]], Canvas] | None = None,
        name: str | None = None,
        description: str | None = None,
        columns: int | None = None,
    ) -> None:
        """Validate options and extract the needed columns (plots render lazily)."""
        self.keys = [keys] if isinstance(keys, str) else list(keys)
        self.y = [] if y is None else [y] if isinstance(y, str) else list(y)
        self.x = x

        if hue is not None and series is not None and hue != series:
            raise ValueError("pass either hue or series (they are aliases), not both")
        self.hue: str | None = hue if hue is not None else series

        plot_style_arg: PlotStyle | None
        if isinstance(style, str):
            if style_col is not None and style_col != style:
                raise ValueError("pass style column either via style='...' or style_col='...', not both")
            self.style_col: str | None = style
            plot_style_arg = None
        elif style is None or isinstance(style, PlotStyle):
            self.style_col = style_col
            plot_style_arg = style
        else:
            raise TypeError("style must be a PlotStyle instance, a column name string, or None")

        if labels is not None and label_map is not None and labels is not label_map:
            raise ValueError("pass either labels or label_map (they are aliases), not both")
        raw_mapper = labels if labels is not None else label_map
        if raw_mapper is not None and not callable(raw_mapper) and not isinstance(raw_mapper, Mapping):
            raise TypeError("labels / label_map must be a dict/Mapping, callable, or None")
        self.labels = raw_mapper
        self._label_mapper = raw_mapper
        self.xscale: AxisScale = Plot._normalizeAxisScale(xscale, "xscale")
        self.yscale: AxisScale = Plot._normalizeAxisScale(yscale, "yscale")
        self.xbase: float = float(xbase)
        self.ybase: float = float(ybase)
        if not (math.isfinite(self.xbase) and self.xbase > 1.0):
            raise ValueError(f"xbase must be > 1, got {xbase!r}")
        if not (math.isfinite(self.ybase) and self.ybase > 1.0):
            raise ValueError(f"ybase must be > 1, got {ybase!r}")
        self.bins = bins
        self.density = bool(density)
        self.kde = bool(kde)
        self.complementary = bool(complementary)
        self.ohlc: tuple[str, str, str, str] | None = None

        if kind not in PLOT_KINDS:
            raise ValueError(f"unknown kind {kind!r}; choose one of {PLOT_KINDS}")

        if render is None:
            if kind == "candlestick":
                if open is not None and high is not None and low is not None and close is not None:
                    self.ohlc = (open, high, low, close)
                elif len(self.y) == 4:
                    self.ohlc = (self.y[0], self.y[1], self.y[2], self.y[3])
                else:
                    raise ValueError("kind='candlestick' requires open=, high=, low=, close= column names (or y=[open, high, low, close])")
                if x is None:
                    raise ValueError("kind='candlestick' requires x column name")
                if x in self.keys or set(self.ohlc) & set(self.keys):
                    raise ValueError("x and OHLC columns must not also be key columns")
                if not self.y:
                    self.y = list(self.ohlc)
            elif kind in ("histogram", "ecdf"):
                if x is None and self.y:
                    self.x = x = self.y[0]
                elif x is not None and not self.y:
                    self.y = [x]
                if x is None or not self.y:
                    raise ValueError(f"kind={kind!r} requires x (or y) sample column(s)")
                if set(self.y) & set(self.keys) or (x in self.keys):
                    raise ValueError("sample columns must not also be key columns")
                if (self.hue is not None or self.style_col is not None) and len(self.y) != 1:
                    raise ValueError(f"hue/series grouping with kind={kind!r} requires a single sample column")
            else:
                if x is None or not self.y:
                    raise ValueError("pass x and y (or a custom render callable)")
                if x in self.keys or set(self.y) & set(self.keys):
                    raise ValueError("x and y columns must not also be key columns")
                if self.hue is not None or self.style_col is not None:
                    if len(self.y) != 1:
                        raise ValueError(f"hue/series/style grouping requires a single y column, got {self.y!r}")
                    if self.hue in self.keys or self.style_col in self.keys:
                        raise ValueError("hue/series/style columns must not also be key columns")
        if len(set(self.keys)) != len(self.keys):
            raise ValueError("key columns must be unique")
        self.dropdowns = len(self.keys) if dropdowns is None else int(dropdowns)
        if not 0 <= self.dropdowns <= len(self.keys):
            raise ValueError(f"dropdowns must be between 0 and the number of keys ({len(self.keys)})")
        if kind == "bubble" and size is None:
            raise ValueError("kind='bubble' requires a size column name (pass size='...')")
        self.stacked = bool(stacked)
        if self.stacked and render is None:
            if y_start is not None:
                raise ValueError("stacked=True cannot be combined with y_start")
            if kind not in ("bar", "line", "line+markers", "step"):
                raise ValueError(f"stacked=True is only supported for 'bar', 'line', 'line+markers' and 'step', got {kind!r}")
        self.y_start = y_start
        self._y_starts = self._resolveYStarts(y_start, kind, render is not None)
        self.size = size
        self.size_range = (float(size_range[0]), float(size_range[1]))
        if columns is not None and columns < 1:
            raise ValueError("columns must be a positive integer")
        if legend_columns is not None and legend_columns < 1:
            raise ValueError("legend_columns must be a positive integer")
        self.kind, self.width, self.height = kind, width, height
        if theme is not None and plot_style_arg is not None:
            raise ValueError("pass either theme or style=PlotStyle(...), not both")
        self._theme_name: str | None = theme if isinstance(theme, str) else None
        self._explicit_plot_theme: bool = (theme is not None or plot_style_arg is not None)
        self._explicit_background: bool = (background is not None)
        default_bg: Color | None = "white"
        if theme is not None:
            from .presentation import SLIDE_THEMES, SlideStyle, normalize_slide_theme_name
            norm_th = normalize_slide_theme_name(theme) if isinstance(theme, str) else theme
            if norm_th in SLIDE_THEMES and (norm_th not in PALETTES or "plot_overrides" in SLIDE_THEMES[norm_th]):
                ss = SlideStyle.theme(norm_th)  # type: ignore[arg-type]
                resolved_style = ss.plot_style
                default_bg = ss.background
            else:
                resolved_style = PlotStyle.theme(theme, base_size=14)  # type: ignore[arg-type]
        elif plot_style_arg is not None:
            resolved_style = plot_style_arg
        else:
            resolved_style = PlotStyle.scaled(14)
        self.style = resolved_style
        self.font: str | None = resolve_font(font) if font is not None else resolved_style.font
        self.title, self.xlabel, self.ylabel = title, xlabel, ylabel
        self.xformat = xformat
        self.yformat = yformat
        if xformat is not None and not (isinstance(xformat, str) or callable(xformat)):
            raise TypeError("xformat must be a format string, callable, or None")
        if yformat is not None and not (isinstance(yformat, str) or callable(yformat)):
            raise TypeError("yformat must be a format string, callable, or None")
        self.colors = list(colors) if colors is not None else None
        self.thickness, self.marker_scale = thickness, marker_scale
        self.legend: str | None = _normalize_legend_anchor(legend)
        self.legend_columns = legend_columns
        self.legend_title = legend_title
        self.hline, self.vline = hline, vline
        self.diagonal = bool(diagonal)
        self.abline = abline
        self._hlines = self._parseRefLines(hline, "y") if render is None else []
        self._vlines = self._parseRefLines(vline, "x") if render is None else []
        self._ablines = self._parseAbLines(abline, diagonal) if render is None else []
        self.grid, self.sharex, self.sharey = grid, sharex, sharey
        self.x_range, self.y_range = x_range, y_range
        self.sort_keys, self.sort_x = sort_keys, sort_x
        self.background = default_bg if background is None else background
        self.tooltips = False if tooltips is None else tooltips
        self._tip_extra_cols, self._tip_callable_arity = self._parseTooltipsSpec(self.tooltips)
        self.render = render
        self.name, self.description, self.columns = name, description, columns

        if render is not None or callable(self.tooltips):
            needed = None
        else:
            y_start_cols = [s for s in self._y_starts if isinstance(s, str)]
            size_cols = [size] if size is not None else []
            ohlc_cols = list(self.ohlc) if self.ohlc is not None else []
            hue_cols = [c for c in (self.hue, self.style_col) if c is not None]
            x_cols = [self.x] if self.x is not None else []
            needed = list(dict.fromkeys(self.keys + x_cols + self.y + ohlc_cols + hue_cols + y_start_cols + size_cols + self._tip_extra_cols))
        self._columns = _table_columns(data, needed)
        self._global_size_norm: tuple[float, float] | None = None
        if self.size is not None and self.size in self._columns:
            s_vals = [float(v) for v in self._columns[self.size] if _is_number(v)]
            if s_vals:
                self._global_size_norm = (min(s_vals), max(s_vals))
        self._nrows = len(next(iter(self._columns.values()), []))
        self.sliders = self._resolveSliders(sliders)
        self._groups = self._group()

    def _resolveYStarts(
        self,
        y_start: str | float | Sequence[str | float | None] | None,
        kind: str,
        has_custom_render: bool,
    ) -> list[str | float | None]:
        """Validate ``y_start`` and return one start spec (column name, float, or ``None``) per ``y`` series."""
        if has_custom_render or y_start is None:
            return [None] * len(self.y)
        if kind != "bar":
            raise ValueError("y_start is only supported when kind='bar'")

        def norm_one(item: Any) -> str | float | None:
            """Normalize a single series start entry into a column name, finite float, or ``None``."""
            if item is None:
                return None
            if isinstance(item, str):
                return item
            s_val = _scalar(item)
            if _is_number(s_val):
                f = float(s_val)
                if not math.isfinite(f):
                    raise ValueError("y_start numeric baseline must be finite")
                return f
            raise TypeError("y_start entries must be column names, finite numbers, or None")

        if isinstance(y_start, str) or _is_number(_scalar(y_start)):
            resolved = [norm_one(y_start)] * len(self.y)
        elif isinstance(y_start, Sequence) and not isinstance(y_start, (str, bytes)):
            items = list(y_start)
            if len(items) != len(self.y):
                raise ValueError(f"y_start sequence length ({len(items)}) must match y series count ({len(self.y)})")
            resolved = [norm_one(it) for it in items]
        else:
            raise TypeError("y_start must be a column name, finite number, sequence matching y, or None")

        y_start_cols = [s for s in resolved if isinstance(s, str)]
        if set(y_start_cols) & set(self.keys):
            raise ValueError("x, y and y_start columns must not also be key columns")
        return resolved

    @staticmethod
    def _parseTooltipsSpec(tooltips: Any) -> tuple[list[str], int]:
        """Validate ``tooltips`` and return ``(extra_column_names, callable_arity)``."""
        if isinstance(tooltips, bool):
            return ([], 0)
        if isinstance(tooltips, str):
            cols: list[str] = []
            for _, field_name, _, _ in string.Formatter().parse(tooltips):
                if not field_name:
                    continue
                root = field_name.split(".")[0].split("[")[0]
                if root and not root.isdigit() and root not in _BUILTIN_TIP_VARS and root not in cols:
                    cols.append(root)
            return (cols, 0)
        if callable(tooltips):
            arity = 1
            try:
                params = [
                    p for p in inspect.signature(tooltips).parameters.values()
                    if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
                ]
                has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in inspect.signature(tooltips).parameters.values())
                if len(params) >= 2 or (len(params) == 1 and has_varargs):
                    arity = 2
            except (TypeError, ValueError):
                arity = 1
            return ([], arity)
        if isinstance(tooltips, Sequence) and not isinstance(tooltips, (str, bytes)):
            return ([str(c) for c in tooltips], 0)
        raise TypeError("tooltips must be a bool, format string, sequence of column names, or callable")

    def _displayLabel(self, raw: Any, fallback: str | None = None) -> str:
        """Map a column name, series value or category value through ``labels`` / ``label_map``."""
        fb = value_label(raw) if fallback is None else fallback
        mapper = self._label_mapper
        if mapper is None:
            return fb
        if callable(mapper):
            res = mapper(raw if raw is not None else fb)
            return fb if res is None else str(res)
        if raw is not None:
            try:
                if raw in mapper:
                    return str(mapper[raw])
            except TypeError:
                pass
        if fb in mapper:
            return str(mapper[fb])
        return fb

    @property
    def keyDisplayLabels(self) -> list[str]:
        """Display labels for ``keys`` after applying ``labels`` / ``label_map``."""
        return [self._displayLabel(k, str(k)) for k in self.keys]

    @classmethod
    def _parseRefLines(cls, spec: Any, axis: str) -> list[dict[str, Any]]:
        """Normalize ``hline`` or ``vline`` into a list of line dictionaries."""
        if spec is None or spec is False:
            return []
        if isinstance(spec, bool):
            raise TypeError(f"{axis}line cannot be True; pass a numeric/date coordinate or (value, label) tuple")
        if _is_number(_scalar(spec)) or _is_datetime(spec) or isinstance(spec, str):
            return [{"value": _scalar(spec), "label": None, "color": None, "dashed": True, "thickness": 1.5, "opacity": 0.72}]
        if isinstance(spec, Mapping):
            val = spec.get("value", spec.get(axis))
            if val is None:
                raise ValueError(f"{axis}line mapping must specify 'value' or {axis!r}")
            return [{
                "value": _scalar(val),
                "label": spec.get("label"),
                "color": spec.get("color"),
                "dashed": spec.get("dashed", True),
                "thickness": float(spec.get("thickness", 1.5)),
                "opacity": float(spec.get("opacity", 0.72)),
            }]
        if isinstance(spec, tuple) and len(spec) in (2, 3):
            second = spec[1]
            if second is None or (isinstance(second, str) and not isinstance(spec[0], str)):
                col = spec[2] if len(spec) == 3 else None
                return [{
                    "value": _scalar(spec[0]),
                    "label": None if second is None else str(second),
                    "color": None if col is None else str(col),
                    "dashed": True,
                    "thickness": 1.5,
                    "opacity": 0.72,
                }]
            if len(spec) == 3 and (second is None or isinstance(second, str)):
                return [{
                    "value": _scalar(spec[0]),
                    "label": None if second is None else str(second),
                    "color": None if spec[2] is None else str(spec[2]),
                    "dashed": True,
                    "thickness": 1.5,
                    "opacity": 0.72,
                }]
        if isinstance(spec, Sequence) and not isinstance(spec, (str, bytes)):
            out: list[dict[str, Any]] = []
            for item in spec:
                out.extend(cls._parseRefLines(item, axis))
            return out
        raise TypeError(f"invalid {axis}line specification: {spec!r}")

    @staticmethod
    def _parseAbLines(abline: Any, diagonal: bool) -> list[dict[str, Any]]:
        """Normalize ``abline`` and ``diagonal`` into a list of ``(slope, intercept, ...)`` dicts."""
        eff = True if (diagonal and (abline is False or abline is None)) else abline
        if eff is False or eff is None:
            return []
        if eff is True:
            return [{"slope": 1.0, "intercept": 0.0, "label": None, "color": None, "dashed": True, "thickness": 1.5, "opacity": 0.65}]
        if isinstance(eff, Mapping):
            return [{
                "slope": float(eff.get("slope", 1.0)),
                "intercept": float(eff.get("intercept", 0.0)),
                "label": eff.get("label"),
                "color": eff.get("color"),
                "dashed": eff.get("dashed", True),
                "thickness": float(eff.get("thickness", 1.5)),
                "opacity": float(eff.get("opacity", 0.65)),
            }]
        if isinstance(eff, tuple) and 2 <= len(eff) <= 4 and _is_number(_scalar(eff[0])) and _is_number(_scalar(eff[1])):
            return [{
                "slope": float(_scalar(eff[0])),
                "intercept": float(_scalar(eff[1])),
                "label": None if len(eff) < 3 or eff[2] is None else str(eff[2]),
                "color": None if len(eff) < 4 or eff[3] is None else str(eff[3]),
                "dashed": True,
                "thickness": 1.5,
                "opacity": 0.65,
            }]
        if isinstance(eff, list):
            out: list[dict[str, Any]] = []
            for item in eff:
                out.extend(DataFramePlots._parseAbLines(item, False))
            return out
        raise TypeError(f"invalid abline specification: {abline!r}")

    @staticmethod
    def _tooltipValueLabel(v: Any) -> str:
        """Format a table value for hover cards (using 2-decimal rounding on floats)."""
        if _is_number(v):
            return _format_tooltip_number(v)
        return value_label(v)

    def _formatXTooltip(self, raw_x: Any, x_kind: str) -> str:
        """Format an x value for hover cards using ``xformat`` or ``labels``."""
        if raw_x is None:
            return MISSING_LABEL
        if x_kind == "category":
            if self.xformat is not None:
                return _apply_tick_format(raw_x, self.xformat)
            return self._displayLabel(raw_x)
        if self.xformat is not None:
            return _apply_tick_format(raw_x, self.xformat)
        return self._tooltipValueLabel(raw_x)

    def _formatYTooltip(self, raw_y: Any) -> str:
        """Format a y value for hover cards using ``yformat`` when set."""
        if raw_y is None:
            return MISSING_LABEL
        if self.yformat is not None:
            return _apply_tick_format(raw_y, self.yformat)
        return self._tooltipValueLabel(raw_y)

    def _pointTooltip(
        self,
        row_idx: int | None,
        spec: _SeriesSpec,
        labelled: bool,
        x_kind: str,
        *,
        override_x: Any = None,
        override_y: Any = None,
    ) -> tuple[str | None, str] | None:
        """Build the ``(header, body)`` hover tooltip for one table row and series."""
        if self.tooltips is False:
            return None
        series_col = spec.y_col
        series_disp = spec.display_name
        raw_x = self._columns[self.x][row_idx] if row_idx is not None else override_x
        raw_y = (self._columns[series_col][row_idx] if override_y is None and row_idx is not None else override_y)
        x_lbl = self._formatXTooltip(raw_x, x_kind)
        y_lbl = self._formatYTooltip(raw_y)
        hdr = series_disp if labelled else None
        x_disp_col = self._displayLabel(self.x, str(self.x))
        y_disp_col = series_disp if (len(self.y) > 1) else self._displayLabel(series_col, series_col)

        start_spec = spec.start_spec
        raw_y0: Any = None
        y0_lbl = ""
        start_line: str | None = None
        if isinstance(start_spec, str) and row_idx is not None:
            raw_y0 = self._columns[start_spec][row_idx]
            y0_lbl = self._formatYTooltip(raw_y0)
            start_line = f"{self._displayLabel(start_spec, start_spec)}: {y0_lbl}"
        elif start_spec is not None and not isinstance(start_spec, str):
            raw_y0 = start_spec
            y0_lbl = self._formatYTooltip(raw_y0)
            start_line = f"y_start: {y0_lbl}"

        if self.tooltips is True:
            parts = [f"{x_disp_col}: {x_lbl}"]
            if start_line is not None:
                parts.append(start_line)
            parts.append(f"{y_disp_col}: {y_lbl}")
            if self.size is not None and self.size in self._columns and row_idx is not None:
                sz_lbl = self._displayLabel(self.size, self.size)
                parts.append(f"{sz_lbl}: {self._tooltipValueLabel(self._columns[self.size][row_idx])}")
            return (hdr, "\n".join(parts))
        if isinstance(self.tooltips, str):
            ctx: dict[str, Any] = {}
            if row_idx is not None:
                ctx = {
                    name: (MISSING_LABEL if col[row_idx] is None else col[row_idx])
                    for name, col in self._columns.items()
                }
            ctx["x"] = MISSING_LABEL if raw_x is None else raw_x
            ctx["y"] = MISSING_LABEL if raw_y is None else raw_y
            ctx["x_label"] = x_lbl
            ctx["y_label"] = y_lbl
            if "y_start" not in self._columns:
                ctx["y_start"] = MISSING_LABEL if raw_y0 is None else raw_y0
            if "y_start_label" not in self._columns:
                ctx["y_start_label"] = MISSING_LABEL if raw_y0 is None else y0_lbl
            if "series" not in self._columns:
                ctx["series"] = series_disp
            return (None, self.tooltips.format(**ctx))
        if callable(self.tooltips):
            row_dict: dict[str, Any] = {name: col[row_idx] for name, col in self._columns.items()} if row_idx is not None else {}
            row_dict.setdefault("x", raw_x)
            row_dict.setdefault("y", raw_y)
            if start_spec is not None:
                row_dict.setdefault("y_start", raw_y0)
            row_dict.setdefault("series", series_disp)
            res = self.tooltips(row_dict, series_disp) if self._tip_callable_arity == 2 else self.tooltips(row_dict)
            if res is None or res is False:
                return None
            if isinstance(res, tuple) and len(res) == 2:
                return (None if res[0] is None else str(res[0]), str(res[1]))
            return (None, str(res))
        lines = [f"{x_disp_col}: {x_lbl}"]
        if start_line is not None:
            lines.append(start_line)
        lines.append(f"{y_disp_col}: {y_lbl}")
        skip_cols = {self.x, series_col}
        if self.hue is not None:
            skip_cols.add(self.hue)
        if isinstance(start_spec, str):
            skip_cols.add(start_spec)
        if row_idx is not None:
            for col_name in self._tip_extra_cols:
                if col_name not in skip_cols:
                    c_disp = self._displayLabel(col_name, col_name)
                    raw_extra = self._columns[col_name][row_idx]
                    v_disp = self._tooltipValueLabel(raw_extra) if _is_number(raw_extra) else self._displayLabel(raw_extra)
                    lines.append(f"{c_disp}: {v_disp}")
        return (hdr, "\n".join(lines))

    def _resolveSliders(self, sliders: bool | str | Sequence[str]) -> list[str]:
        """Validate ``sliders`` and return the subset of controlled key columns rendered as sliders."""
        controlled = self.keys[: self.dropdowns]
        if sliders is False or sliders is None:
            return []
        if sliders is True:
            out = []
            for k in controlled:
                vals = [v for v in self._columns[k] if v is not None]
                if vals and all(_is_number(v) for v in vals):
                    out.append(k)
            return out
        wanted = [sliders] if isinstance(sliders, str) else list(sliders)
        for col in wanted:
            if col not in self.keys:
                raise ValueError(f"slider column {col!r} must also be listed in keys")
            if col not in controlled:
                raise ValueError(f"slider column {col!r} is outside the first dropdowns={self.dropdowns} controlled keys")
        wanted_set = set(wanted)
        return [k for k in controlled if k in wanted_set]

    # ------------------------------------------------------------------ #
    @property
    def groupKeys(self) -> list[tuple[Any, ...]]:
        """Unique key combinations in display order."""
        return list(self._groups)

    def __len__(self) -> int:
        """Number of plots (unique key combinations)."""
        return len(self._groups)

    def _group(self) -> dict[tuple[Any, ...], list[int]]:
        """Map each key combination to its row indices (missing keys -> ``None``)."""
        key_cols = [self._columns[k] for k in self.keys]
        groups: dict[tuple[Any, ...], list[int]] = {}
        for i in range(self._nrows):
            groups.setdefault(tuple(col[i] for col in key_cols), []).append(i)
        if self.sort_keys:
            groups = dict(sorted(groups.items(), key=lambda kv: tuple(_sort_key(v) for v in kv[0])))
        return groups

    def _titleFor(self, key: tuple[Any, ...]) -> str:
        """Resolve the per-plot title option for one key combination."""
        key_dict = dict(zip(self.keys, key))
        if callable(self.title):
            return str(self.title(key_dict))
        if isinstance(self.title, str):
            return self.title.format(**{k: self._displayLabel(v) for k, v in key_dict.items()}) if self.title else ""
        shown = self.keys[self.dropdowns:] if self.dropdowns < len(self.keys) else self.keys
        return " \u00b7 ".join(
            f"{self._displayLabel(k, str(k))} = {self._displayLabel(key_dict[k])}"
            for k in shown
        )

    def panels(self, *, default_font: FontInput | None = None) -> list[Panel]:
        """Render every key combination and return the :class:`Panel` list."""
        if self.render is not None:
            out = []
            for key, idx in self._groups.items():
                rows = {name: [col[i] for i in idx] for name, col in self._columns.items()}
                canvas = self.render(dict(zip(self.keys, key)), rows)
                if not isinstance(canvas, Canvas):
                    raise TypeError("render must return an svgflow Canvas (Plot, Figure, Flow, ...)")
                out.append(Panel(key, tuple(self._displayLabel(v) for v in key), canvas))
            return out
        eff_font = self.font or resolve_font(default_font) or DEFAULT_FONT
        return [
            Panel(key, tuple(self._displayLabel(v) for v in key), canvas)
            for key, canvas in zip(self._groups, self._renderDefault(eff_font))
        ]

    # ------------------------------------------------------------------ #
    # Built-in renderer
    # ------------------------------------------------------------------ #

    def _xKind(self) -> str:
        """Classify the x column as ``"number"``, ``"datetime"`` or ``"category"``."""
        values = [v for v in self._columns[self.x] if v is not None]
        if values and all(_is_number(v) for v in values):
            return "number"
        if values and all(_is_datetime(v) for v in values):
            return "datetime"
        return "category"

    def _buildSeriesSpecs(self) -> tuple[list[_SeriesSpec], dict[tuple[Any, Any], int] | None, bool]:
        """Build global series definitions (consistent colors & styles across all panels)."""
        palette = tuple(self.colors) if self.colors else self.style.palette
        default_marker: MarkerType | None = "circle" if self.kind in ("scatter", "line+markers") else None
        is_long = (self.hue is not None) or (self.style_col is not None)

        if not is_long:
            specs = [
                _SeriesSpec(
                    index=j,
                    y_col=col_name,
                    start_spec=self._y_starts[j],
                    raw_name=col_name,
                    display_name=self._displayLabel(col_name, col_name),
                    color=palette[j % len(palette)],
                    dashed=False,
                    marker=default_marker,
                )
                for j, col_name in enumerate(self.y)
            ]
            return specs, None, len(specs) > 1

        hue_col_vals = self._columns[self.hue] if self.hue is not None else [None] * self._nrows
        sty_col_vals = self._columns[self.style_col] if self.style_col is not None else [None] * self._nrows

        unique_hues: list[Any] = []
        hue_seen: set[Any] = set()
        unique_styles: list[Any] = []
        sty_seen: set[Any] = set()
        unique_pairs: list[tuple[Any, Any]] = []
        pair_seen: set[tuple[Any, Any]] = set()
        hue_to_styles: dict[Any, set[Any]] = {}

        for i in range(self._nrows):
            hv = hue_col_vals[i]
            sv = sty_col_vals[i]
            hk = value_label(hv) if self.hue is not None else ""
            sk = value_label(sv) if self.style_col is not None else ""
            if hk not in hue_seen:
                hue_seen.add(hk)
                unique_hues.append((hk, hv))
            if sk not in sty_seen:
                sty_seen.add(sk)
                unique_styles.append((sk, sv))
            pk = (hk, sk)
            if pk not in pair_seen:
                pair_seen.add(pk)
                unique_pairs.append((hk, hv, sk, sv))
            hue_to_styles.setdefault(hk, set()).add(sk)

        hue_idx_map = {hk: idx for idx, (hk, _) in enumerate(unique_hues)}
        sty_idx_map = {sk: idx for idx, (sk, _) in enumerate(unique_styles)}
        crossed = (self.hue is not None and self.style_col is not None and self.hue != self.style_col
                   and any(len(s_set) > 1 for s_set in hue_to_styles.values()))

        specs = []
        pair_to_idx: dict[tuple[str, str], int] = {}
        y0_col = self.y[0]
        y0_start = self._y_starts[0] if self._y_starts else None
        for idx, (hk, hv, sk, sv) in enumerate(unique_pairs):
            pair_to_idx[(hk, sk)] = idx
            if self.hue is not None:
                c_idx = hue_idx_map[hk]
            else:
                c_idx = sty_idx_map[sk]
            color = palette[c_idx % len(palette)]

            dashed: bool | str = False
            marker: MarkerType | None = default_marker
            if self.style_col is not None:
                s_i = sty_idx_map[sk]
                if self.kind in ("line", "line+markers", "step"):
                    dashed = _STYLE_DASHES[s_i % len(_STYLE_DASHES)]
                if self.kind in ("scatter", "line+markers"):
                    marker = _STYLE_MARKERS[s_i % len(_STYLE_MARKERS)]

            if self.hue is not None and crossed:
                h_disp = self._displayLabel(hv, hk)
                s_disp = self._displayLabel(sv, sk)
                disp = f"{h_disp} ({s_disp})"
                raw_n = f"{hk} ({sk})"
            elif self.hue is not None:
                disp = self._displayLabel(hv, hk)
                raw_n = hk
            else:
                disp = self._displayLabel(sv, sk)
                raw_n = sk

            specs.append(
                _SeriesSpec(
                    index=idx,
                    y_col=y0_col,
                    start_spec=y0_start,
                    raw_name=raw_n,
                    display_name=disp,
                    color=color,
                    dashed=dashed,
                    marker=marker,
                )
            )
        return specs, pair_to_idx, True

    def _resolveRefCoordinate(
        self,
        raw_val: Any,
        kind: str,
        cat_index: Mapping[str, int],
    ) -> float | None:
        """Convert a reference line coordinate (number, datetime, or category name) to plot units."""
        if raw_val is None:
            return None
        if kind == "category":
            if _is_number(raw_val) and not isinstance(raw_val, bool):
                return float(raw_val)
            key = value_label(raw_val)
            if key in cat_index:
                return float(cat_index[key])
            # Also allow matching by display label
            for raw_k, idx in cat_index.items():
                if self._displayLabel(raw_k, raw_k) == str(raw_val):
                    return float(idx)
            return None
        if kind == "datetime":
            if _is_datetime(raw_val):
                return _to_seconds(raw_val)
            if _is_number(raw_val):
                return float(raw_val)
            return None
        if _is_number(raw_val):
            f = float(raw_val)
            return f if math.isfinite(f) else None
        return None

    def _harmonizePlotList(self, canvases: list[Canvas]) -> list[Canvas]:
        """Harmonize margins and outer dimensions across a list of generated :class:`Plot` panels."""
        eligible: list[tuple[int, Plot, float, float, float, float]] = []
        for idx, c in enumerate(canvases):
            if not isinstance(c, Plot) or c._has_raw_canvas or not (c._auto_origin or c._auto_margins):
                continue
            if c._pre_legend_margins is not None and c._last_legend_anchor in ("right", "bottom", "top"):
                ox, bot, mx, my = c._pre_legend_margins
            else:
                dx_0, dy_0 = float(c._left_shift_x), float(c._top_shift_y)
                ox = float(c.O_x) + dx_0
                bot = (float(c.height) - dy_0) - float(c.O_y)
                mx = float(c.m_x) - dx_0
                my = float(c.m_y) + dy_0
            eligible.append((idx, c, ox, bot, mx, my))

        if len(eligible) >= 2:
            tgt_l = max(e[2] for e in eligible)
            bot_vals = [e[3] for e in eligible if e[1]._last_legend_anchor != "bottom"]
            tgt_b = max(bot_vals) if bot_vals else max(e[3] for e in eligible)
            right_vals = [e[4] for e in eligible if e[1]._last_legend_anchor != "right" and getattr(e[1], "_cbar_seq", 0) == 0]
            tgt_r = max(right_vals) if right_vals else 0.0
            top_vals = [e[5] for e in eligible if e[1]._last_legend_anchor != "top"]
            tgt_t = max(top_vals) if top_vals else max(e[5] for e in eligible)

            max_horiz = max(0.0, float(self.width) - 45.0)
            if tgt_l + tgt_r > max_horiz:
                tgt_l = max(0.0, max_horiz - tgt_r)
            max_vert = max(0.0, float(self.height) - 45.0)
            if tgt_t + tgt_b > max_vert:
                tgt_b = max(0.0, max_vert - tgt_t)

            hmin = {"left": tgt_l, "bottom": tgt_b, "right": tgt_r, "top": tgt_t}
            for _, p, ox, bot, mx, my in eligible:
                chk_b = tgt_b if p._last_legend_anchor != "bottom" else bot
                chk_r = tgt_r if (p._last_legend_anchor != "right" and getattr(p, "_cbar_seq", 0) == 0) else mx
                chk_t = tgt_t if p._last_legend_anchor != "top" else my
                if (
                    tgt_l > ox + 0.25
                    or chk_b > bot + 0.25
                    or chk_r > mx + 0.25
                    or chk_t > my + 0.25
                ):
                    p._harmonized_min = dict(hmin)
                    if p._plot_ops:
                        p._replayPlotOps()

            plot_canvases = [c for c in canvases if isinstance(c, Plot)]
            if len(plot_canvases) >= 2:
                max_pw = max(float(p.width) for p in plot_canvases)
                max_ph = max(float(p.height) for p in plot_canvases)
                for p in plot_canvases:
                    if float(p.width) < max_pw - 0.25:
                        dw = round(max_pw - float(p.width), 2)
                        p.width = round(float(p.width) + dw, 2)
                        p.m_x = float(p.m_x) + dw
                    if float(p.height) < max_ph - 0.25:
                        p.height = round(max_ph, 2)
        return canvases

    def _renderSpecialKind(self, eff_font: str = DEFAULT_FONT) -> list[Canvas]:
        """Build panels for ``kind='candlestick'``, ``'histogram'``, or ``'ecdf'``."""
        s = self.style
        canvases: list[Canvas] = []

        if self.kind == "candlestick":
            assert self.ohlc is not None and self.x is not None
            o_col, h_col, l_col, c_col = (self._columns[col] for col in self.ohlc)
            x_col = self._columns[self.x]
            x_kind = self._xKind()
            for g_key, idx in self._groups.items():
                title = self._titleFor(g_key)
                rows_valid = []
                for r_i in idx:
                    xv_raw = x_col[r_i]
                    ov, hv, lv, cv = o_col[r_i], h_col[r_i], l_col[r_i], c_col[r_i]
                    if xv_raw is None or not all(_is_number(v) for v in (ov, hv, lv, cv)):
                        continue
                    rows_valid.append((xv_raw, float(ov), float(hv), float(lv), float(cv)))
                if not rows_valid:
                    canvases.append(self._emptyCanvas(title, eff_font))
                    continue
                if x_kind == "number":
                    if self.sort_x:
                        rows_valid.sort(key=lambda r: float(r[0]))
                    xs = [float(r[0]) for r in rows_valid]
                    x_lbls = None
                elif x_kind == "datetime":
                    if self.sort_x:
                        rows_valid.sort(key=lambda r: _to_seconds(r[0]))
                    xs = [float(k) for k in range(len(rows_valid))]
                    x_lbls = [
                        _apply_tick_format(r[0], self.xformat) if self.xformat is not None else value_label(r[0])
                        for r in rows_valid
                    ]
                else:
                    xs = [float(k) for k in range(len(rows_valid))]
                    x_lbls = [self._displayLabel(r[0], value_label(r[0])) for r in rows_valid]

                plot = Plot(
                    self.height,
                    self.width,
                    x_range=self.x_range if self.x_range is not None else "auto",
                    y_range=self.y_range if self.y_range is not None else "auto",
                    style=s,
                    font=eff_font,
                    xformat=self.xformat if x_kind == "number" else None,
                    yformat=self.yformat,
                    xscale=self.xscale if x_kind == "number" else "linear",
                    yscale=self.yscale,
                    xbase=self.xbase,
                    ybase=self.ybase,
                    background=self.background,
                    tooltips=bool(self.tooltips),
                )
                if self.colors:
                    plot.style = s.copy(palette=self.colors)
                if x_lbls is not None:
                    step_lbl = max(1, math.ceil(len(xs) / max(3, int(self.width / 80))))
                    plot.addAxes(thickness=1.5, directed=False)
                    plot.addCandlestick(
                        xs,
                        [r[1] for r in rows_valid],
                        [r[2] for r in rows_valid],
                        [r[3] for r in rows_valid],
                        [r[4] for r in rows_valid],
                    )
                    plot.addTicksX([(xs[k], x_lbls[k]) for k in range(0, len(xs), step_lbl)], notch_thickness=1.5, grid=False)
                    y_t, _ = (
                        plot._niceLogTicks(plot._y, plot.y_, 5, base=self.ybase)
                        if self.yscale == "log"
                        else (plot._niceTicks(plot._y, plot.y_, 6), [])
                    )
                    if self.yformat is not None:
                        y_t = [(vy, _apply_tick_format(vy, self.yformat)) for vy, _ in y_t]
                    plot.addTicksY(y_t, notch_thickness=1.5, grid=self.grid)
                else:
                    plot.easyAxes(directed=False, grid=self.grid, xformat=self.xformat, yformat=self.yformat)
                    plot.addCandlestick(
                        xs,
                        [r[1] for r in rows_valid],
                        [r[2] for r in rows_valid],
                        [r[3] for r in rows_valid],
                        [r[4] for r in rows_valid],
                    )
                eff_xl = self._displayLabel(self.x, str(self.x)) if self.xlabel is None else (self.xlabel or None)
                eff_yl = "Price" if self.ylabel is None else (self.ylabel or None)
                plot.addAxisLabels(eff_xl, eff_yl)
                if title:
                    plot.addTitle(title)
                canvases.append(plot)
        else:
            # kind in ("histogram", "ecdf")
            specs, pair_to_idx, labelled = self._buildSeriesSpecs()
            hue_col_vals = self._columns[self.hue] if self.hue is not None else None
            sty_col_vals = self._columns[self.style_col] if self.style_col is not None else None
            for g_key, idx in self._groups.items():
                title = self._titleFor(g_key)
                series_samples: list[list[float]] = [[] for _ in specs]
                if pair_to_idx is None:
                    for j, sp in enumerate(specs):
                        col_v = self._columns[sp.y_col]
                        series_samples[j] = [float(col_v[r_i]) for r_i in idx if _is_number(col_v[r_i]) and math.isfinite(float(col_v[r_i]))]
                else:
                    col_v = self._columns[specs[0].y_col]
                    for r_i in idx:
                        v = col_v[r_i]
                        if not (_is_number(v) and math.isfinite(float(v))):
                            continue
                        hk = value_label(hue_col_vals[r_i]) if hue_col_vals is not None else ""
                        sk = value_label(sty_col_vals[r_i]) if sty_col_vals is not None else ""
                        s_i = pair_to_idx.get((hk, sk))
                        if s_i is not None:
                            series_samples[s_i].append(float(v))
                if not any(series_samples):
                    canvases.append(self._emptyCanvas(title, eff_font))
                    continue
                plot = Plot(
                    self.height,
                    self.width,
                    x_range=self.x_range if self.x_range is not None else "auto",
                    y_range=self.y_range if self.y_range is not None else "auto",
                    style=s,
                    font=eff_font,
                    xformat=self.xformat,
                    yformat=self.yformat,
                    xscale=self.xscale,
                    yscale=self.yscale,
                    xbase=self.xbase,
                    ybase=self.ybase,
                    background=self.background,
                    tooltips=bool(self.tooltips),
                )
                if self.colors:
                    plot.style = s.copy(palette=self.colors)
                plot.easyAxes(directed=False, grid=self.grid, xformat=self.xformat, yformat=self.yformat)
                multi = sum(1 for smp in series_samples if smp) > 1
                for sp, smp in zip(specs, series_samples):
                    if not smp:
                        continue
                    plot._active_series_id = sp.index
                    try:
                        if self.kind == "histogram":
                            plot.addHistogram(
                                smp,
                                bins=self.bins,
                                density=self.density,
                                kde=self.kde,
                                histtype="stepfilled" if multi else "bar",
                                opacity=0.62 if multi else 0.78,
                                color=sp.color,
                                label=sp.display_name if labelled else None,
                            )
                        else:
                            plot.addEcdf(
                                smp,
                                complementary=self.complementary,
                                color=sp.color,
                                thickness=self.thickness,
                                dashed=sp.dashed,
                                label=sp.display_name if labelled else None,
                            )
                    finally:
                        plot._active_series_id = None
                default_xl = self._displayLabel(self.y[0], str(self.y[0])) if len(self.y) == 1 else "Value"
                default_yl = (
                    ("Density" if self.density else "Count")
                    if self.kind == "histogram"
                    else ("Survival 1 - F(x)" if self.complementary else "Empirical CDF")
                )
                eff_xl = default_xl if self.xlabel is None else (self.xlabel or None)
                eff_yl = default_yl if self.ylabel is None else (self.ylabel or None)
                plot.addAxisLabels(eff_xl, eff_yl)
                if title:
                    plot.addTitle(title)
                if labelled and self.legend and plot.legend_items:
                    plot.addLegend(anchor=self.legend, columns=self.legend_columns, title=self.legend_title)  # type: ignore[arg-type]
                canvases.append(plot)

        if (self.sharex or self.sharey) and sum(isinstance(c, Plot) for c in canvases) >= 2:
            plts = [c for c in canvases if isinstance(c, Plot)]
            gx0 = min(float(p._x) for p in plts)
            gx1 = max(float(p.x_) for p in plts)
            gy0 = min(float(p._y) for p in plts)
            gy1 = max(float(p.y_) for p in plts)
            for p in plts:
                changed_r = False
                if self.sharex and (abs(float(p._x) - gx0) > 1e-11 or abs(float(p.x_) - gx1) > 1e-11):
                    p._x, p.x_ = gx0, gx1
                    p._auto_x = False
                    changed_r = True
                if self.sharey and (abs(float(p._y) - gy0) > 1e-11 or abs(float(p.y_) - gy1) > 1e-11):
                    p._y, p.y_ = gy0, gy1
                    p._auto_y = False
                    changed_r = True
                if changed_r and p._plot_ops:
                    p._replayPlotOps()

        return self._harmonizePlotList(canvases)

    def _renderDefault(self, eff_font: str = DEFAULT_FONT) -> list[Canvas]:
        """Build the built-in plot for every group."""
        if self.kind in ("candlestick", "histogram", "ecdf"):
            return self._renderSpecialKind(eff_font)
        x_kind = self._xKind()
        xcol = self._columns[self.x]
        raw_categories: list[Any] = []
        categories: list[str] = []
        cat_index: dict[str, int] = {}
        if x_kind == "category":
            seen_cats: dict[str, Any] = {}
            for v in xcol:
                kl = value_label(v)
                if kl not in seen_cats:
                    seen_cats[kl] = v
            cat_index = {kl: i for i, kl in enumerate(seen_cats)}
            raw_categories = list(seen_cats.values())
            categories = [
                (_apply_tick_format(rv, self.xformat) if self.xformat is not None else self._displayLabel(rv, kl))
                for kl, rv in seen_cats.items()
            ]

        specs, pair_to_idx, labelled = self._buildSeriesSpecs()
        n_series = len(specs)
        ycols = [self._columns[sp.y_col] for sp in specs]
        ystart_sources: list[list[Any] | float | None] = [
            self._columns[sp.start_spec] if isinstance(sp.start_spec, str) else sp.start_spec
            for sp in specs
        ]

        def xnum(v: Any) -> float | None:
            """Map an x value to plot coordinates (None when missing)."""
            if x_kind == "category":
                return float(cat_index[value_label(v)])
            if v is None:
                return None
            f = _to_seconds(v) if x_kind == "datetime" else float(v)
            return f if math.isfinite(f) else None

        def ynum(v: Any) -> float | None:
            """Map a y value to a finite float (None when missing)."""
            if not (isinstance(v, bool) or _is_number(v)):
                return None  # missing or non-numeric
            f = float(v)
            return f if math.isfinite(f) else None

        def val_pair(j: int, row_i: int) -> tuple[float | None, float | None]:
            """Return ``(y_end, y_start)`` for series ``j`` at ``row_i`` (``(None, None)`` when unplottable)."""
            yv = ynum(ycols[j][row_i])
            if yv is None:
                return (None, None)
            src = ystart_sources[j]
            if src is None:
                return (yv, None)
            if isinstance(src, float):
                return (yv, src)
            y0 = ynum(src[row_i])
            return (None, None) if y0 is None else (yv, y0)

        hue_col_vals = self._columns[self.hue] if self.hue is not None else None
        sty_col_vals = self._columns[self.style_col] if self.style_col is not None else None

        # Each group holds per_series_pts: list[list[tuple[float, float | None, int, float | None]]]
        groups_data: list[list[list[tuple[float, float | None, int, float | None]]]] = []
        for idx in self._groups.values():
            per_series: list[list[tuple[float, float | None, int, float | None]]] = [[] for _ in range(n_series)]
            if pair_to_idx is None:
                for i in idx:
                    xv = xnum(xcol[i])
                    if xv is None:
                        continue
                    for j in range(n_series):
                        ye, yb = val_pair(j, i)
                        per_series[j].append((xv, ye, i, yb))
            else:
                for i in idx:
                    xv = xnum(xcol[i])
                    if xv is None:
                        continue
                    hk = value_label(hue_col_vals[i]) if hue_col_vals is not None else ""
                    sk = value_label(sty_col_vals[i]) if sty_col_vals is not None else ""
                    s_idx = pair_to_idx.get((hk, sk))
                    if s_idx is None:
                        continue
                    ye, yb = val_pair(s_idx, i)
                    per_series[s_idx].append((xv, ye, i, yb))
            if self.sort_x and x_kind != "category":
                for s_pts in per_series:
                    s_pts.sort(key=lambda p: p[0])
            groups_data.append(per_series)

        ref_x_vals = [
            rv
            for rl in self._vlines
            for rv in [self._resolveRefCoordinate(rl["value"], x_kind, cat_index)]
            if rv is not None
        ]
        ref_y_vals = [
            float(rl["value"])
            for rl in self._hlines
            if _is_number(rl["value"]) and math.isfinite(float(rl["value"]))
        ]

        def group_has_data(per_series: list[list[tuple[float, float | None, int, float | None]]]) -> bool:
            """Return True if at least one series in ``per_series`` contains a non-null y value."""
            return any(ye is not None for s_pts in per_series for _, ye, _, _ in s_pts)

        def extent(group_list: list[list[list[tuple[float, float | None, int, float | None]]]], axis: str) -> tuple[float, float] | None:
            """Data min/max over ``group_list`` along ``axis`` (accounting for stacking, log scale and ref lines)."""
            if axis == "x":
                is_xlog = self.xscale == "log" and x_kind == "number"
                vals = [
                    xv for grp in group_list for s_pts in grp for xv, ye, _, _ in s_pts
                    if ye is not None and (not is_xlog or xv > 0.0)
                ]
                if not vals:
                    vals = [
                        xv for grp in group_list for s_pts in grp for xv, _, _, _ in s_pts
                        if (not is_xlog or xv > 0.0)
                    ]
                if vals and ref_x_vals:
                    vals.extend(v for v in ref_x_vals if (not is_xlog or v > 0.0))
                return (min(vals), max(vals)) if vals else None

            is_ylog = self.yscale == "log"
            if self.stacked:
                vals_y: list[float] = []
                for grp in group_list:
                    by_x: dict[float, list[float]] = {}
                    for s_pts in grp:
                        s_map: dict[float, float] = {}
                        for xv, ye, _, _ in s_pts:
                            if ye is not None:
                                s_map[xv] = ye
                        for xv, ye in s_map.items():
                            by_x.setdefault(xv, []).append(ye)
                    for ys_at_x in by_x.values():
                        pos_sum = sum(v for v in ys_at_x if v >= 0)
                        neg_sum = sum(v for v in ys_at_x if v < 0)
                        if is_ylog:
                            vals_y.extend(v for v in ys_at_x if v > 0)
                            if pos_sum > 0:
                                vals_y.append(pos_sum)
                        else:
                            vals_y.extend((0.0, pos_sum, neg_sum))
                if vals_y and ref_y_vals:
                    vals_y.extend(v for v in ref_y_vals if (not is_ylog or v > 0.0))
                return (min(vals_y), max(vals_y)) if vals_y else None

            vals = [
                v
                for grp in group_list
                for s_pts in grp
                for _, ye, _, yb in s_pts
                if ye is not None
                for v in (ye, yb)
                if v is not None and (not is_ylog or v > 0.0)
            ]
            if vals and ref_y_vals:
                vals.extend(v for v in ref_y_vals if (not is_ylog or v > 0.0))
            return (min(vals), max(vals)) if vals else None

        shared_x = extent(groups_data, "x") if self.sharex else None
        shared_y = extent(groups_data, "y") if self.sharey else None
        if x_kind == "category" and self.sharex:
            shared_x = (0.0, float(len(categories) - 1)) if categories else None
        group_args = [
            (
                per_series,
                specs,
                labelled,
                x_kind,
                categories,
                raw_categories,
                cat_index,
                (shared_x or extent([per_series], "x")) if group_has_data(per_series) else None,
                (shared_y or extent([per_series], "y")) if group_has_data(per_series) else None,
                title,
                eff_font,
            )
            for per_series, title in zip(groups_data, map(self._titleFor, self._groups))
        ]
        canvases = [self._plotGroup(*ga) for ga in group_args]

        eligible: list[tuple[int, Plot, float, float, float, float]] = []
        for idx, c in enumerate(canvases):
            if not isinstance(c, Plot) or c._has_raw_canvas or not (c._auto_origin or c._auto_margins):
                continue
            if c._pre_legend_margins is not None and c._last_legend_anchor in ("right", "bottom", "top"):
                ox, bot, mx, my = c._pre_legend_margins
            else:
                dx_0, dy_0 = float(c._left_shift_x), float(c._top_shift_y)
                ox = float(c.O_x) + dx_0
                bot = (float(c.height) - dy_0) - float(c.O_y)
                mx = float(c.m_x) - dx_0
                my = float(c.m_y) + dy_0
            eligible.append((idx, c, ox, bot, mx, my))

        if len(eligible) >= 2:
            tgt_l = max(e[2] for e in eligible)
            bot_vals = [e[3] for e in eligible if e[1]._last_legend_anchor != "bottom"]
            tgt_b = max(bot_vals) if bot_vals else max(e[3] for e in eligible)
            right_vals = [e[4] for e in eligible if e[1]._last_legend_anchor != "right" and getattr(e[1], "_cbar_seq", 0) == 0]
            tgt_r = max(right_vals) if right_vals else 0.0
            top_vals = [e[5] for e in eligible if e[1]._last_legend_anchor != "top"]
            tgt_t = max(top_vals) if top_vals else max(e[5] for e in eligible)

            max_horiz = max(0.0, float(self.width) - 45.0)
            if tgt_l + tgt_r > max_horiz:
                tgt_l = max(0.0, max_horiz - tgt_r)
            max_vert = max(0.0, float(self.height) - 45.0)
            if tgt_t + tgt_b > max_vert:
                tgt_b = max(0.0, max_vert - tgt_t)

            hmin = {"left": tgt_l, "bottom": tgt_b, "right": tgt_r, "top": tgt_t}
            for idx, p, ox, bot, mx, my in eligible:
                chk_b = tgt_b if p._last_legend_anchor != "bottom" else bot
                chk_r = tgt_r if (p._last_legend_anchor != "right" and getattr(p, "_cbar_seq", 0) == 0) else mx
                chk_t = tgt_t if p._last_legend_anchor != "top" else my
                if (
                    tgt_l > ox + 0.25
                    or chk_b > bot + 0.25
                    or chk_r > mx + 0.25
                    or chk_t > my + 0.25
                ):
                    canvases[idx] = self._plotGroup(*group_args[idx], harmonized_min=hmin)

            plot_canvases = [c for c in canvases if isinstance(c, Plot)]
            if len(plot_canvases) >= 2:
                max_pw = max(float(p.width) for p in plot_canvases)
                max_ph = max(float(p.height) for p in plot_canvases)
                for p in plot_canvases:
                    if float(p.width) < max_pw - 0.25:
                        dw = round(max_pw - float(p.width), 2)
                        p.width = round(float(p.width) + dw, 2)
                        p.m_x = float(p.m_x) + dw
                    if float(p.height) < max_ph - 0.25:
                        p.height = round(max_ph, 2)

        return canvases

    def _emptyCanvas(self, title: str, eff_font: str = DEFAULT_FONT) -> Canvas:
        """Placeholder panel for a group without plottable data."""
        canvas = Canvas(self.height, self.width, background=self.background, font=eff_font)
        if title:
            canvas.addText(title, self.width / 2, self.style.outer_pad + self.style.title_size, color=self.style.ink_color, size=self.style.title_size)
        canvas.addText("no data", self.width / 2, self.height / 2, color="gray", size=self.style.label_size)
        return canvas

    def _plotGroup(
        self,
        per_series: list[list[tuple[float, float | None, int, float | None]]],
        specs: list[_SeriesSpec],
        labelled: bool,
        x_kind: str,
        categories: list[str],
        raw_categories: list[Any],
        cat_index: Mapping[str, int],
        xext: tuple[float, float] | None,
        yext: tuple[float, float] | None,
        title: str,
        eff_font: str = DEFAULT_FONT,
        *,
        harmonized_min: Mapping[str, float] | None = None,
    ) -> Canvas:
        """Render one group's series into a :class:`Plot`."""
        if yext is None or xext is None or not any(ye is not None for s_pts in per_series for _, ye, _, _ in s_pts):
            return self._emptyCanvas(title, eff_font)
        s = self.style
        approx_w = max(self.width - 6 * s.tick_size - 2 * s.label_size, 80)
        approx_h = max(self.height - 3 * s.tick_size - 2 * s.label_size - 2 * s.title_size, 60)
        is_bar = self.kind == "bar"

        # ---- x axis
        eff_xscale: AxisScale = self.xscale if x_kind == "number" else "linear"
        x_target = max(2, round(approx_w / 85))
        if self.x_range is not None:
            xlo, xhi = map(float, self.x_range)
            if eff_xscale == "log":
                xticks = Plot._niceLogTicks(min(xlo, xhi), max(xlo, xhi), x_target, base=self.xbase)[0]
            else:
                xticks = nice_axis(min(xlo, xhi), max(xlo, xhi), x_target, snap=False)[2] if x_kind == "number" else []
        elif x_kind == "number" and eff_xscale == "log":
            xlo, xhi = Plot._resolveNiceLogAutoSpan(*xext, base=self.xbase)
            xticks = Plot._niceLogTicks(xlo, xhi, x_target, base=self.xbase)[0]
        elif x_kind == "number":
            xlo, xhi, xticks = nice_axis(*xext, x_target, snap=False)
        elif x_kind == "datetime":
            xlo, xhi = xext
            if xhi - xlo < 1:
                xlo, xhi = xlo - 43200, xhi + 43200
            sample_w = text_width("2000-00-00", s.tick_size, eff_font)
            xticks = []
        else:
            xlo, xhi = xext[0] - 0.5, xext[1] + 0.5
            xticks = []
        if is_bar and x_kind != "category" and self.x_range is None and eff_xscale != "log":
            unique = sorted({xv for s_pts in per_series for xv, ye, _, _ in s_pts if ye is not None})
            gap = min((b - a for a, b in zip(unique, unique[1:])), default=(xhi - xlo) or 1.0)
            if unique:
                xlo, xhi = min(xlo, unique[0] - gap / 2), max(xhi, unique[-1] + gap / 2)
            if x_kind == "number":
                xticks = list(nice_axis(xlo, xhi, x_target, snap=False)[2])
        if x_kind == "datetime":
            xticks = datetime_ticks(xlo, xhi, max(2, int(approx_w / (sample_w + 30))))
            xticks = [t for t in xticks if min(xlo, xhi) <= t[0] <= max(xlo, xhi)]
            if self.xformat is not None:
                xticks = [(tv, _apply_tick_format(_from_seconds(tv), self.xformat)) for tv, _ in xticks]
        elif x_kind == "number" and self.xformat is not None:
            xticks = [(tv, _apply_tick_format(tv, self.xformat)) for tv, _ in xticks]
        elif x_kind == "category":
            first, last = math.ceil(min(xlo, xhi)), math.floor(max(xlo, xhi))
            shown = [(float(i), _truncate(categories[i])) for i in range(max(first, 0), min(last, len(categories) - 1) + 1)]
            slot = approx_w / max(len(shown), 1)
            every = max(1, math.ceil(1.35 * s.tick_size / slot)) if slot < 1.35 * s.tick_size else 1
            xticks = shown[::every]

        # ---- y axis
        y_target = max(2, round(approx_h / 46))
        if self.yscale == "log":
            if self.y_range is not None:
                ylo, yhi = map(float, self.y_range)
            else:
                ylo, yhi = Plot._resolveNiceLogAutoSpan(*yext, base=self.ybase)
            yticks = Plot._niceLogTicks(min(ylo, yhi), max(ylo, yhi), y_target, base=self.ybase)[0]
            if self.yformat is not None:
                yticks = [(tv, _apply_tick_format(tv, self.yformat)) for tv, _ in yticks]
        else:
            if self.y_range is not None:
                ylo, yhi = map(float, self.y_range)
                yticks = nice_axis(min(ylo, yhi), max(ylo, yhi), y_target, snap=False)[2]
            else:
                include_zero = self.stacked or (is_bar and any(b is None for b in self._y_starts))
                ylo, yhi, yticks = nice_axis(*yext, y_target, include_zero=include_zero)
            yspan = abs(yhi - ylo)
            y_min_b, y_max_b = min(ylo, yhi), max(ylo, yhi)
            yticks = [t for t in yticks if y_min_b - 1e-9 * yspan <= t[0] <= y_max_b + 1e-9 * yspan]
            if yspan > 0:
                nearest_origin = min((abs(t[0] - ylo) for t in yticks), default=yspan)
                if nearest_origin > 1e-9 * max(1.0, yspan, abs(ylo)):
                    if not yticks or (nearest_origin / yspan) * approx_h >= 1.15 * s.tick_size:
                        yticks = [(ylo, _format_bound_tick(ylo, yticks, yspan)), *yticks]
            if self.yformat is not None:
                yticks = [(tv, _apply_tick_format(tv, self.yformat)) for tv, _ in yticks]

        title_lines = wrap_text(title, s.title_size, max(self.width - 2 * s.outer_pad, 120), eff_font) if title else []
        extra_top = max(0, len(title_lines) - 1) * s.line_height * s.title_size

        plot = Plot(
            self.height,
            self.width,
            x_range=(xlo, xhi),
            y_range=(ylo, yhi),
            style=s,
            font=eff_font,
            extra_margins=(0, 0, 0, extra_top),
            xformat=self.xformat if x_kind == "number" else None,
            yformat=self.yformat,
            xscale=eff_xscale,
            yscale=self.yscale,
            xbase=self.xbase,
            ybase=self.ybase,
            background=self.background,
            tooltips=bool(self.tooltips),
        )
        if harmonized_min:
            plot._harmonized_min = dict(harmonized_min)
            plot._setLayout("auto", "auto", _keep_spec=True)
        if self.colors:
            plot.style = s.copy(palette=self.colors)
        plot.addAxes(thickness=1.5)
        plot.addTicksY(yticks, notch_thickness=1.5, grid=self.grid)
        plot.addTicksX(xticks, notch_thickness=1.5, rotation="auto", grid=self.grid and not is_bar)

        plot._series_seq = len(specs)
        if is_bar:
            if self.stacked:
                self._drawStackedBars(plot, per_series, specs, labelled, x_kind)
            else:
                self._drawBars(plot, per_series, specs, labelled, x_kind)
        elif self.stacked:
            self._drawStackedArea(plot, per_series, specs, labelled, x_kind, raw_categories)
        else:
            for spec, s_pts in zip(specs, per_series):
                self._drawSeries(plot, [(p[0], p[1], p[2]) for p in s_pts], spec, labelled, x_kind)

        # ---- Reference lines (hline, vline, abline / diagonal)
        for hl in self._hlines:
            yv_ref = self._resolveRefCoordinate(hl["value"], "number", {})
            if yv_ref is not None:
                plot.addHLine(
                    yv_ref,
                    color=hl["color"],
                    thickness=hl["thickness"],
                    dashed=hl["dashed"],
                    opacity=hl["opacity"],
                    label=hl["label"],
                )
        for vl in self._vlines:
            xv_ref = self._resolveRefCoordinate(vl["value"], x_kind, cat_index)
            if xv_ref is not None:
                plot.addVLine(
                    xv_ref,
                    color=vl["color"],
                    thickness=vl["thickness"],
                    dashed=vl["dashed"],
                    opacity=vl["opacity"],
                    label=vl["label"],
                )
        for abl in self._ablines:
            plot.addAbLine(
                abl["slope"],
                abl["intercept"],
                color=abl["color"],
                thickness=abl["thickness"],
                dashed=abl["dashed"],
                opacity=abl["opacity"],
                label=abl["label"],
            )

        default_xlabel = self._displayLabel(self.x, str(self.x))
        default_ylabel: str | None = None
        if len(self.y) == 1:
            s0 = self._y_starts[0]
            y0_disp = self._displayLabel(self.y[0], self.y[0])
            if isinstance(s0, str) and s0 != self.y[0]:
                default_ylabel = f"{self._displayLabel(s0, s0)} \u2013 {y0_disp}"
            else:
                default_ylabel = y0_disp
        eff_xlabel = default_xlabel if self.xlabel is None else (self.xlabel or None)
        eff_ylabel = default_ylabel if self.ylabel is None else (self.ylabel or None)
        plot.addAxisLabels(eff_xlabel, eff_ylabel)
        if title_lines:
            plot.addTitle("\n".join(title_lines))
        if (labelled or any(rl["label"] for rl in (*self._hlines, *self._vlines, *self._ablines))) and self.legend and plot.legend_items:
            leg_title = self.legend_title
            plot.addLegend(anchor=self.legend, columns=self.legend_columns, title=leg_title)  # type: ignore[arg-type]
        return plot

    def _drawSeries(
        self,
        plot: Plot,
        xyr: list[tuple[float, float | None, int]],
        spec: _SeriesSpec,
        labelled: bool,
        x_kind: str,
    ) -> None:
        """Draw one series; ``None`` y values split lines into segments."""
        color = spec.color
        label = spec.display_name if labelled else None
        series_idx = spec.index
        kind = self.kind
        tips_on = self.tooltips is not False
        valid = [(x, y, r) for x, y, r in xyr if y is not None]
        if not valid:
            return
        if kind == "bubble":
            s_col = self._columns[self.size] if self.size else []
            b_pts = [(x, y, float(s_col[r]), r) for x, y, r in valid if _is_number(s_col[r])]
            if b_pts:
                tips = [self._pointTooltip(r, spec, labelled, x_kind) for _, _, _, r in b_pts] if tips_on else False
                plot._active_series_id = series_idx
                try:
                    plot.addBubblePlot(
                        [p[0] for p in b_pts],
                        [p[1] for p in b_pts],
                        [p[2] for p in b_pts],
                        color=color,
                        size_range=self.size_range,
                        size_norm=self._global_size_norm,
                        size_label=self._displayLabel(self.size, self.size or "size") if self.size else "size",
                        label=label,
                        tooltip=tips,
                    )
                finally:
                    plot._active_series_id = None
            return
        if kind == "scatter":
            tips = [self._pointTooltip(r, spec, labelled, x_kind) for _, _, r in valid] if tips_on else False
            plot._active_series_id = series_idx
            try:
                plot.addScatterPlot(
                    [p[0] for p in valid],
                    [p[1] for p in valid],
                    color=color,
                    marker_type=spec.marker or "circle",
                    marker_scale=self.marker_scale,
                    label=label,
                    tooltip=tips,
                )
            finally:
                plot._active_series_id = None
            return

        segments: list[list[tuple[float, float, int]]] = []
        current: list[tuple[float, float, int]] = []
        for x, y, r in xyr:
            if y is None:
                if current:
                    segments.append(current)
                current = []
            else:
                current.append((x, y, r))
        if current:
            segments.append(current)
        step = "post" if kind == "step" else None
        pending = label
        has_line_markers = kind == "line+markers"
        m_type: MarkerType = spec.marker or "circle"
        plot._active_series_id = series_idx
        try:
            for seg in segments:
                if len(seg) >= 2:
                    seg_tips: Any = False if (not tips_on or has_line_markers) else [self._pointTooltip(r, spec, labelled, x_kind) for _, _, r in seg]
                    plot.addPlot(
                        [p[0] for p in seg],
                        [p[1] for p in seg],
                        color=color,
                        thickness=self.thickness,
                        dashed=spec.dashed,
                        step=step,
                        label=pending,
                        tooltip=seg_tips,
                    )
                    if pending is not None and has_line_markers and plot.legend_items:
                        plot.legend_items[-1][1]["marker_type"] = m_type
                        plot.legend_items[-1][1]["marker_scale"] = float(self.marker_scale)
                    pending = None
            isolated = [p for seg in segments if len(seg) == 1 for p in seg]
            if has_line_markers:
                tips = [self._pointTooltip(r, spec, labelled, x_kind) for _, _, r in valid] if tips_on else False
                plot._line_markers = True
                try:
                    plot.addScatterPlot(
                        [p[0] for p in valid],
                        [p[1] for p in valid],
                        color=color,
                        marker_type=m_type,
                        marker_scale=self.marker_scale,
                        label=pending,
                        tooltip=tips,
                    )
                finally:
                    plot._line_markers = False
            elif isolated:
                iso_tips = [self._pointTooltip(r, spec, labelled, x_kind) for _, _, r in isolated] if tips_on else False
                plot._line_markers = True
                try:
                    plot.addScatterPlot(
                        [p[0] for p in isolated],
                        [p[1] for p in isolated],
                        color=color,
                        marker_type=m_type,
                        marker_scale=self.marker_scale,
                        label=pending,
                        tooltip=iso_tips,
                    )
                finally:
                    plot._line_markers = False
        finally:
            plot._active_series_id = None

    def _drawStackedArea(
        self,
        plot: Plot,
        per_series: list[list[tuple[float, float | None, int, float | None]]],
        specs: list[_SeriesSpec],
        labelled: bool,
        x_kind: str,
        raw_categories: list[Any],
    ) -> None:
        """Draw stacked area/line/step series over the group's union of x coordinates."""
        x_set = {xv for s_pts in per_series for xv, ye, _, _ in s_pts if ye is not None}
        if not x_set:
            return
        if x_kind == "category" and not self.sort_x:
            seen_x: list[float] = []
            for s_pts in per_series:
                for xv, ye, _, _ in s_pts:
                    if ye is not None and xv not in seen_x:
                        seen_x.append(xv)
            unique_xs = seen_x
        else:
            unique_xs = sorted(x_set)

        def raw_x_for(xv: float) -> Any:
            """Convert numeric x coordinate ``xv`` back to its original category label or datetime."""
            if x_kind == "category":
                idx = int(round(xv))
                return raw_categories[idx] if 0 <= idx < len(raw_categories) else xv
            if x_kind == "datetime":
                return _from_seconds(xv)
            return int(xv) if float(xv).is_integer() else xv

        step_mode = "post" if self.kind == "step" else None
        has_markers = self.kind == "line+markers"
        tips_on = self.tooltips is not False
        running_pos = [0.0] * len(unique_xs)

        for spec, s_pts in zip(specs, per_series):
            val_by_x: dict[float, tuple[float, int]] = {}
            for xv, ye, r_idx, _ in s_pts:
                if ye is not None:
                    val_by_x[xv] = (ye, r_idx)
            if not val_by_x:
                continue
            lows = list(running_pos)
            highs: list[float] = []
            point_tips: list[Any] = []
            for k, xv in enumerate(unique_xs):
                if xv in val_by_x:
                    yv, r_idx = val_by_x[xv]
                    top_v = running_pos[k] + yv
                    highs.append(top_v)
                    running_pos[k] = top_v
                    if tips_on:
                        point_tips.append(self._pointTooltip(r_idx, spec, labelled, x_kind))
                else:
                    highs.append(running_pos[k])
                    if tips_on:
                        point_tips.append(self._pointTooltip(None, spec, labelled, x_kind, override_x=raw_x_for(xv), override_y=0.0))

            lbl = spec.display_name if labelled else None
            plot._active_series_id = spec.index
            try:
                if len(unique_xs) >= 2:
                    if step_mode == "post":
                        exp_x: list[float] = []
                        exp_lo: list[float] = []
                        exp_hi: list[float] = []
                        for k in range(len(unique_xs) - 1):
                            exp_x.extend((unique_xs[k], unique_xs[k + 1]))
                            exp_lo.extend((lows[k], lows[k]))
                            exp_hi.extend((highs[k], highs[k]))
                        exp_x.append(unique_xs[-1])
                        exp_lo.append(lows[-1])
                        exp_hi.append(highs[-1])
                        plot.addFillBetween(exp_x, exp_hi, exp_lo, color=spec.color, opacity=0.28, tooltip=False)
                    else:
                        plot.addFillBetween(unique_xs, highs, lows, color=spec.color, opacity=0.28, tooltip=False)
                    plot.addPlot(
                        unique_xs,
                        highs,
                        color=spec.color,
                        thickness=self.thickness,
                        dashed=spec.dashed,
                        step=step_mode,
                        marker=(spec.marker or "circle") if has_markers else None,
                        marker_scale=self.marker_scale,
                        label=lbl,
                        tooltip=point_tips if tips_on else False,
                    )
                else:
                    plot._line_markers = True
                    try:
                        plot.addScatterPlot(
                            unique_xs,
                            highs,
                            color=spec.color,
                            marker_type=spec.marker or "circle",
                            marker_scale=self.marker_scale,
                            label=lbl,
                            tooltip=point_tips if tips_on else False,
                        )
                    finally:
                        plot._line_markers = False
            finally:
                plot._active_series_id = None

    def _drawBars(
        self,
        plot: Plot,
        per_series: list[list[tuple[float, float | None, int, float | None]]],
        specs: list[_SeriesSpec],
        labelled: bool,
        x_kind: str,
    ) -> None:
        """Draw grouped standard or floating bars; bar widths adapt to the closest x spacing."""
        active_indices = [j for j, s_pts in enumerate(per_series) if any(p[1] is not None for p in s_pts)]
        if not active_indices:
            return
        # Keep consistent slot count across wide-form y columns; use active count for sparse long-form hue groups.
        use_slots = list(range(len(specs))) if (self.hue is None and self.style_col is None) else active_indices
        n = max(len(use_slots), 1)
        unique = sorted({xv for s_pts in per_series for xv, ye, _, _ in s_pts if ye is not None})
        area_w = plot.width - plot.m_x - plot.O_x
        per_unit = area_w / (plot.x_ - plot._x)
        gap = min((b - a for a, b in zip(unique, unique[1:])), default=(plot.x_ - plot._x) / 2)
        group_w = max(min(gap * per_unit * 0.8, area_w / 2), 2.0)
        bar_w = group_w / n
        default_base = 0.0 if min(plot._y, plot.y_) <= 0 <= max(plot._y, plot.y_) else plot._y
        tips_on = self.tooltips is not False
        for slot_pos, j in enumerate(use_slots):
            spec = specs[j]
            offset = (-group_w / 2 + bar_w * (slot_pos + 0.5)) / per_unit
            valid_pts = [p for p in per_series[j] if p[1] is not None]
            xs = [p[0] + offset for p in valid_pts]
            ys = [p[1] for p in valid_pts]
            bases = [default_base if p[3] is None else p[3] for p in valid_pts]
            if xs:
                tips = [self._pointTooltip(p[2], spec, labelled, x_kind) for p in valid_pts] if tips_on else False
                plot._active_series_id = spec.index
                try:
                    plot.addBarPlot(
                        xs,
                        ys,  # type: ignore[arg-type]
                        _y=bases,
                        color=spec.color,
                        bar_width=bar_w * 0.92,
                        label=spec.display_name if labelled else None,
                        tooltip=tips,
                    )
                finally:
                    plot._active_series_id = None

    def _drawStackedBars(
        self,
        plot: Plot,
        per_series: list[list[tuple[float, float | None, int, float | None]]],
        specs: list[_SeriesSpec],
        labelled: bool,
        x_kind: str,
    ) -> None:
        """Draw stacked vertical bars (supporting positive and negative components)."""
        unique = sorted({xv for s_pts in per_series for xv, ye, _, _ in s_pts if ye is not None})
        if not unique:
            return
        area_w = plot.width - plot.m_x - plot.O_x
        per_unit = area_w / (plot.x_ - plot._x)
        gap = min((b - a for a, b in zip(unique, unique[1:])), default=(plot.x_ - plot._x) / 2)
        bar_w = max(min(gap * per_unit * 0.72, area_w * 0.45), 2.0)
        pos_acc: dict[float, float] = {xv: 0.0 for xv in unique}
        neg_acc: dict[float, float] = {xv: 0.0 for xv in unique}
        tips_on = self.tooltips is not False

        for spec, s_pts in zip(specs, per_series):
            xs: list[float] = []
            ys: list[float] = []
            bases: list[float] = []
            tips: list[Any] = []
            for xv, ye, r_idx, _ in s_pts:
                if ye is None:
                    continue
                yv = float(ye)
                if yv >= 0.0:
                    b0 = pos_acc.get(xv, 0.0)
                    b1 = b0 + yv
                    pos_acc[xv] = b1
                else:
                    b0 = neg_acc.get(xv, 0.0)
                    b1 = b0 + yv
                    neg_acc[xv] = b1
                xs.append(xv)
                bases.append(b0)
                ys.append(b1)
                if tips_on:
                    tips.append(self._pointTooltip(r_idx, spec, labelled, x_kind))
            if xs:
                plot._active_series_id = spec.index
                try:
                    plot.addBarPlot(
                        xs,
                        ys,
                        _y=bases,
                        color=spec.color,
                        bar_width=bar_w,
                        label=spec.display_name if labelled else None,
                        tooltip=tips if tips_on else False,
                    )
                finally:
                    plot._active_series_id = None

    # ------------------------------------------------------------------ #
    def toHtml(self, title: str = "Plots", *, compress: bool = True, **report_options: Any) -> str:
        """Render a standalone single-tab :class:`HtmlReport` HTML string containing these plots."""
        from .html_report import REPORT_THEMES, HtmlReport, normalize_report_theme_name
        if self.font is not None and "font" not in report_options:
            report_options["font"] = self.font
        if (
            self._theme_name is not None
            and "theme" not in report_options
            and "style" not in report_options
            and normalize_report_theme_name(self._theme_name) in REPORT_THEMES
        ):
            report_options["theme"] = self._theme_name
        report = HtmlReport(title, **report_options)
        report.addTab(self)
        return report.toHtml(compress=compress)

    def save(self, filename: str, title: str = "Plots", *, compress: bool = True, **report_options: Any) -> None:
        """Write a single-tab :class:`HtmlReport` containing these plots.

        Plots are gzip-compressed unless ``compress=False`` (see
        :meth:`HtmlReport.toHtml`); other keywords go to :class:`HtmlReport`.
        """
        from .html_report import REPORT_THEMES, HtmlReport, normalize_report_theme_name
        if self.font is not None and "font" not in report_options:
            report_options["font"] = self.font
        if (
            self._theme_name is not None
            and "theme" not in report_options
            and "style" not in report_options
            and normalize_report_theme_name(self._theme_name) in REPORT_THEMES
        ):
            report_options["theme"] = self._theme_name
        report = HtmlReport(title, **report_options)
        report.addTab(self)
        report.save(filename, compress=compress)
