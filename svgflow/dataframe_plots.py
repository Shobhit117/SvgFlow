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

from .canvas import PALETTES, Canvas, Color, PaletteName, Plot, PlotStyle, _format_tooltip_number
from .text_metrics import DEFAULT_FONT, FontInput, resolve_font, text_width, wrap_text

PlotKind = Literal["line", "scatter", "line+markers", "step", "bar", "bubble"]
PLOT_KINDS = ("line", "scatter", "line+markers", "step", "bar", "bubble")
MISSING_LABEL = "(missing)"
_BUILTIN_TIP_VARS = {"x", "y", "y_start", "series", "x_label", "y_label", "y_start_label"}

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


def _truncate(text: str, limit: int = 24) -> str:
    """Shorten long category labels with an ellipsis."""
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


# --------------------------------------------------------------------------- #
# Public classes
# --------------------------------------------------------------------------- #

class Panel:
    """One rendered key combination: raw ``key`` values, their labels and the canvas."""

    __slots__ = ("key", "labels", "canvas")

    def __init__(self, key: tuple[Any, ...], labels: tuple[str, ...], canvas: Canvas) -> None:
        """Store the raw key tuple, its display labels and the rendered canvas."""
        self.key, self.labels, self.canvas = key, labels, canvas


class DataFramePlots:
    """Plots of ``y`` against ``x`` for every unique combination of ``keys``.

    ``data`` is a pandas/polars DataFrame, a dict of equally long columns or a
    list of row dicts. ``keys`` are the grouping columns, in menu hierarchy
    order; ``x`` is one column and ``y`` one or more columns (one series each).

    ``dropdowns`` is the number of leading key columns controlled by interactive
    widgets in the HTML page (default: all keys, so exactly one plot is shown).
    With ``dropdowns=m < len(keys)``, the page shows every plot that matches
    the first ``m`` selections, one per combination of the remaining keys.
    Pass ``sliders=True`` to render numeric controlled keys as slider bars
    instead of drop-down menus, or ``sliders=["a", "b"]`` to choose specific
    controlled key columns for slider bars.

    Built-in ``kind`` values are ``"line"``, ``"scatter"``,
    ``"line+markers"``, ``"step"``, ``"bar"`` (grouped for several y columns;
    pass ``y_start`` as a column name, finite scalar baseline or per-series
    sequence of column names/scalars/``None`` for floating or range bars)
    and ``"bubble"`` (variable-size circle scatter using ``size="col"``).
    The x column may hold numbers, dates/datetimes or categories (anything else,
    shown in order of first appearance). Missing y values break lines into
    separate segments.

    ``title`` is ``None`` (automatic: the key values that the drop-downs do not
    already show, or all keys when every key has a drop-down), ``""`` (no
    title), a format string using key column names (``"{region}: {product}"``)
    or a callable ``title(key_dict) -> str``.

    ``sharex``/``sharey`` give every plot the same axis range, which makes
    switching between plots easier to compare. Explicit ``x_range``/``y_range``
    override automatic ranges (data outside them is not clipped).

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
        y_start: str | float | Sequence[str | float | None] | None = None,
        size: str | None = None,
        size_range: tuple[float, float] = (4.5, 22.0),
        dropdowns: int | None = None,
        sliders: bool | str | Sequence[str] = False,
        kind: PlotKind = "line",
        width: float = 640,
        height: float = 400,
        theme: PaletteName | str | None = None,
        style: PlotStyle | None = None,
        font: FontInput | None = None,
        title: str | Callable[[dict[str, Any]], str] | None = None,
        xlabel: str | None = None,
        ylabel: str | None = None,
        colors: Sequence[Color] | None = None,
        thickness: float = 2,
        marker_scale: float = 0.8,
        legend: Literal["auto", "NE", "N", "NW", "W", "E", "SW", "S", "SE"] | bool | None = "auto",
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
        if render is None:
            if x is None or not self.y:
                raise ValueError("pass x and y (or a custom render callable)")
            if x in self.keys or set(self.y) & set(self.keys):
                raise ValueError("x and y columns must not also be key columns")
        if len(set(self.keys)) != len(self.keys):
            raise ValueError("key columns must be unique")
        self.dropdowns = len(self.keys) if dropdowns is None else int(dropdowns)
        if not 0 <= self.dropdowns <= len(self.keys):
            raise ValueError(f"dropdowns must be between 0 and the number of keys ({len(self.keys)})")
        if kind not in PLOT_KINDS:
            raise ValueError(f"unknown kind {kind!r}; choose one of {PLOT_KINDS}")
        if kind == "bubble" and size is None:
            raise ValueError("kind='bubble' requires a size column name (pass size='...')")
        self.y_start = y_start
        self._y_starts = self._resolveYStarts(y_start, kind, render is not None)
        self.size = size
        self.size_range = (float(size_range[0]), float(size_range[1]))
        if columns is not None and columns < 1:
            raise ValueError("columns must be a positive integer")
        self.kind, self.width, self.height = kind, width, height
        if theme is not None and style is not None:
            raise ValueError("pass either theme or style, not both")
        default_bg: Color | None = "white"
        if theme is not None:
            from .presentation import SLIDE_THEMES, SlideStyle
            if theme in SLIDE_THEMES and (theme not in PALETTES or "plot_overrides" in SLIDE_THEMES[theme]):
                ss = SlideStyle.theme(theme)  # type: ignore[arg-type]
                resolved_style = ss.plot_style
                default_bg = ss.background
            else:
                resolved_style = PlotStyle.theme(theme, base_size=14)  # type: ignore[arg-type]
        elif style is not None:
            resolved_style = style
        else:
            resolved_style = PlotStyle.scaled(14)
        self.style = resolved_style
        self.font: str | None = resolve_font(font) if font is not None else resolved_style.font
        self.title, self.xlabel, self.ylabel = title, xlabel, ylabel
        self.colors = list(colors) if colors is not None else None
        self.thickness, self.marker_scale = thickness, marker_scale
        self.legend = ("auto" if legend is True else legend) or None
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
            needed = list(dict.fromkeys(self.keys + [x] + self.y + y_start_cols + size_cols + self._tip_extra_cols))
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

    @staticmethod
    def _tooltipValueLabel(v: Any) -> str:
        """Format a table value for hover cards (using 2-decimal rounding on floats)."""
        if _is_number(v):
            return _format_tooltip_number(v)
        return value_label(v)

    def _pointTooltip(self, row_idx: int, series_idx: int) -> tuple[str | None, str] | None:
        """Build the ``(header, body)`` hover tooltip for one table row and y-series."""
        if self.tooltips is False:
            return None
        series_name = self.y[series_idx]
        raw_x = self._columns[self.x][row_idx]
        raw_y = self._columns[series_name][row_idx]
        x_lbl = self._tooltipValueLabel(raw_x)
        y_lbl = self._tooltipValueLabel(raw_y)
        hdr = series_name if len(self.y) > 1 else None
        start_spec = self._y_starts[series_idx] if series_idx < len(self._y_starts) else None
        raw_y0: Any = None
        y0_lbl = ""
        start_line: str | None = None
        if isinstance(start_spec, str):
            raw_y0 = self._columns[start_spec][row_idx]
            y0_lbl = self._tooltipValueLabel(raw_y0)
            start_line = f"{start_spec}: {y0_lbl}"
        elif start_spec is not None:
            raw_y0 = start_spec
            y0_lbl = self._tooltipValueLabel(raw_y0)
            start_line = f"y_start: {y0_lbl}"

        if self.tooltips is True:
            parts = [f"{self.x}: {x_lbl}"]
            if start_line is not None:
                parts.append(start_line)
            parts.append(f"{series_name}: {y_lbl}")
            if self.size is not None and self.size in self._columns:
                parts.append(f"{self.size}: {self._tooltipValueLabel(self._columns[self.size][row_idx])}")
            return (hdr, "\n".join(parts))
        if isinstance(self.tooltips, str):
            ctx: dict[str, Any] = {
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
                ctx["series"] = series_name
            return (None, self.tooltips.format(**ctx))
        if callable(self.tooltips):
            row_dict: dict[str, Any] = {name: col[row_idx] for name, col in self._columns.items()}
            row_dict.setdefault("x", raw_x)
            row_dict.setdefault("y", raw_y)
            if start_spec is not None:
                row_dict.setdefault("y_start", raw_y0)
            row_dict.setdefault("series", series_name)
            res = self.tooltips(row_dict, series_name) if self._tip_callable_arity == 2 else self.tooltips(row_dict)
            if res is None or res is False:
                return None
            if isinstance(res, tuple) and len(res) == 2:
                return (None if res[0] is None else str(res[0]), str(res[1]))
            return (None, str(res))
        lines = [f"{self.x}: {x_lbl}"]
        if start_line is not None:
            lines.append(start_line)
        lines.append(f"{series_name}: {y_lbl}")
        skip_cols = {self.x, series_name}
        if isinstance(start_spec, str):
            skip_cols.add(start_spec)
        for col_name in self._tip_extra_cols:
            if col_name not in skip_cols:
                lines.append(f"{col_name}: {self._tooltipValueLabel(self._columns[col_name][row_idx])}")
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
            return self.title.format(**{k: value_label(v) for k, v in key_dict.items()}) if self.title else ""
        shown = self.keys[self.dropdowns:] if self.dropdowns < len(self.keys) else self.keys
        return " \u00b7 ".join(f"{k} = {value_label(key_dict[k])}" for k in shown)

    def panels(self, *, default_font: FontInput | None = None) -> list[Panel]:
        """Render every key combination and return the :class:`Panel` list."""
        if self.render is not None:
            out = []
            for key, idx in self._groups.items():
                rows = {name: [col[i] for i in idx] for name, col in self._columns.items()}
                canvas = self.render(dict(zip(self.keys, key)), rows)
                if not isinstance(canvas, Canvas):
                    raise TypeError("render must return an svgflow Canvas (Plot, Figure, Flow, ...)")
                out.append(Panel(key, tuple(value_label(v) for v in key), canvas))
            return out
        eff_font = self.font or resolve_font(default_font) or DEFAULT_FONT
        return [Panel(key, tuple(value_label(v) for v in key), canvas) for key, canvas in zip(self._groups, self._renderDefault(eff_font))]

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

    def _renderDefault(self, eff_font: str = DEFAULT_FONT) -> list[Canvas]:
        """Build the built-in plot for every group."""
        x_kind = self._xKind()
        xcol, ycols = self._columns[self.x], [self._columns[c] for c in self.y]
        categories: list[str] = []
        if x_kind == "category":
            categories = list(dict.fromkeys(value_label(v) for v in xcol))
            cat_index = {c: i for i, c in enumerate(categories)}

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

        ystart_sources: list[list[Any] | float | None] = [
            self._columns[s] if isinstance(s, str) else s for s in self._y_starts
        ]

        def bar_pair(j: int, row_i: int) -> tuple[float | None, float | None]:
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

        series_per_group = []
        for idx in self._groups.values():
            pts = []
            for i in idx:
                xv = xnum(xcol[i])
                if xv is None:
                    continue
                pairs = [bar_pair(j, i) for j in range(len(ycols))]
                pts.append((xv, [pr[0] for pr in pairs], i, [pr[1] for pr in pairs]))
            if self.sort_x and x_kind != "category":
                pts.sort(key=lambda p: p[0])
            series_per_group.append(pts)

        def extent(groups: list, axis: str) -> tuple[float, float] | None:
            """Data min/max over ``groups`` along ``axis``, or None without data."""
            if axis == "x":
                vals = [p[0] for g in groups for p in g]
            else:
                vals = [
                    v
                    for g in groups
                    for p in g
                    for y_end, y_base in zip(p[1], p[3])
                    if y_end is not None
                    for v in (y_end, y_base)
                    if v is not None
                ]
            return (min(vals), max(vals)) if vals else None

        shared_x = extent(series_per_group, "x") if self.sharex else None
        shared_y = extent(series_per_group, "y") if self.sharey else None
        if x_kind == "category" and self.sharex:
            shared_x = (0.0, float(len(categories) - 1)) if categories else None
        return [self._plotGroup(pts, x_kind, categories,
                                shared_x or extent([pts], "x"), shared_y or extent([pts], "y"), title, eff_font)
                for pts, title in zip(series_per_group, map(self._titleFor, self._groups))]

    def _emptyCanvas(self, title: str, eff_font: str = DEFAULT_FONT) -> Canvas:
        """Placeholder panel for a group without plottable data."""
        canvas = Canvas(self.height, self.width, background=self.background, font=eff_font)
        if title:
            canvas.addText(title, self.width / 2, self.style.outer_pad + self.style.title_size, color=self.style.ink_color, size=self.style.title_size)
        canvas.addText("no data", self.width / 2, self.height / 2, color="gray", size=self.style.label_size)
        return canvas

    def _plotGroup(self, pts: list, x_kind: str, categories: list[str], xext: tuple[float, float] | None, yext: tuple[float, float] | None, title: str, eff_font: str = DEFAULT_FONT) -> Canvas:
        """Render one group's series into a :class:`Plot`."""
        if not pts or yext is None or xext is None:
            return self._emptyCanvas(title, eff_font)
        s = self.style
        approx_w = max(self.width - 6 * s.tick_size - 2 * s.label_size, 80)
        approx_h = max(self.height - 3 * s.tick_size - 2 * s.label_size - 2 * s.title_size, 60)
        extra_bottom = 0.0
        rotation = 0
        is_bar = self.kind == "bar"

        # ---- x axis
        x_target = max(2, round(approx_w / 85))
        if self.x_range is not None:
            xlo, xhi = map(float, self.x_range)
            xticks = nice_axis(min(xlo, xhi), max(xlo, xhi), x_target, snap=False)[2] if x_kind == "number" else []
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
        if is_bar and x_kind != "category" and self.x_range is None:
            unique = sorted({p[0] for p in pts})
            gap = min((b - a for a, b in zip(unique, unique[1:])), default=(xhi - xlo) or 1.0)
            xlo, xhi = min(xlo, unique[0] - gap / 2), max(xhi, unique[-1] + gap / 2)
            if x_kind == "number":
                xticks = list(nice_axis(xlo, xhi, x_target, snap=False)[2])
        if x_kind == "datetime":
            xticks = datetime_ticks(xlo, xhi, max(2, int(approx_w / (sample_w + 30))))
            xticks = [t for t in xticks if min(xlo, xhi) <= t[0] <= max(xlo, xhi)]
        if x_kind == "category":
            first, last = math.ceil(min(xlo, xhi)), math.floor(max(xlo, xhi))
            shown = [(float(i), _truncate(categories[i])) for i in range(max(first, 0), min(last, len(categories) - 1) + 1)]
            widest = max((text_width(lbl, s.tick_size, eff_font) for _, lbl in shown), default=0.0)
            slot = approx_w / max(len(shown), 1)
            if widest > 0.9 * slot:
                rotation = -40
                every = max(1, math.ceil(1.6 * s.tick_size / slot))
                extra_bottom = widest * math.sin(math.radians(40)) - s.tick_size * 0.5
            else:
                every = 1
            xticks = shown[::every]

        # ---- y axis
        y_target = max(2, round(approx_h / 46))
        if self.y_range is not None:
            ylo, yhi = map(float, self.y_range)
            yticks = nice_axis(min(ylo, yhi), max(ylo, yhi), y_target, snap=False)[2]
        else:
            include_zero = is_bar and any(b is None for b in self._y_starts)
            ylo, yhi, yticks = nice_axis(*yext, y_target, include_zero=include_zero)
        yspan = abs(yhi - ylo)
        y_min_b, y_max_b = min(ylo, yhi), max(ylo, yhi)
        yticks = [t for t in yticks if y_min_b - 1e-9 * yspan <= t[0] <= y_max_b + 1e-9 * yspan]
        if yspan > 0:
            nearest_origin = min((abs(t[0] - ylo) for t in yticks), default=yspan)
            if nearest_origin > 1e-9 * max(1.0, yspan, abs(ylo)):
                if not yticks or (nearest_origin / yspan) * approx_h >= 1.15 * s.tick_size:
                    yticks = [(ylo, _format_bound_tick(ylo, yticks, yspan)), *yticks]

        # Automatic margins assume two-decimal labels of the range ends;
        # make room for wider real labels.
        estimated = max(text_width(f"{v:.2f}", s.tick_size, eff_font) for v in (ylo, yhi))
        widest_y = max((text_width(lbl, s.tick_size, eff_font) for _, lbl in yticks), default=0.0)
        extra_left = max(0.0, widest_y - estimated)
        title_lines = wrap_text(title, s.title_size, max(self.width - 2 * s.outer_pad, 120), eff_font) if title else []
        extra_top = max(0, len(title_lines) - 1) * s.line_height * s.title_size

        plot = Plot(self.height, self.width, x_range=(xlo, xhi), y_range=(ylo, yhi), style=s, font=eff_font,
                    extra_margins=(extra_left, max(extra_bottom, 0.0), 0, extra_top),
                    background=self.background, tooltips=bool(self.tooltips))
        if self.colors:
            plot.style = s.copy(palette=self.colors)
        plot.addAxes(thickness=1.5)
        plot.addTicksX(xticks, notch_thickness=1.5, rotation=rotation, grid=self.grid and not is_bar)
        plot.addTicksY(yticks, notch_thickness=1.5, grid=self.grid)

        labelled = len(self.y) > 1
        if is_bar:
            self._drawBars(plot, pts, labelled)
        else:
            for j, name in enumerate(self.y):
                self._drawSeries(plot, [(p[0], p[1][j], p[2]) for p in pts], name if labelled else None, j)

        default_ylabel: str | None = None
        if len(self.y) == 1:
            s0 = self._y_starts[0]
            default_ylabel = f"{s0} \u2013 {self.y[0]}" if isinstance(s0, str) and s0 != self.y[0] else self.y[0]
        plot.addAxisLabels(self.x if self.xlabel is None else self.xlabel or None,
                           default_ylabel if self.ylabel is None else self.ylabel or None)
        if title_lines:
            plot.addTitle("\n".join(title_lines))
        if labelled and self.legend and plot.legend_items:
            plot.addLegend(anchor=self.legend)
        return plot

    def _drawSeries(self, plot: Plot, xyr: list[tuple[float, float | None, int]], label: str | None, series_idx: int) -> None:
        """Draw one series; ``None`` y values split lines into segments."""
        color = plot.nextColor()
        kind = self.kind
        tips_on = self.tooltips is not False
        valid = [(x, y, r) for x, y, r in xyr if y is not None]
        if kind == "bubble":
            s_col = self._columns[self.size] if self.size else []
            b_pts = [(x, y, float(s_col[r]), r) for x, y, r in valid if _is_number(s_col[r])]
            if b_pts:
                tips = [self._pointTooltip(r, series_idx) for _, _, _, r in b_pts] if tips_on else False
                plot.addBubblePlot(
                    [p[0] for p in b_pts],
                    [p[1] for p in b_pts],
                    [p[2] for p in b_pts],
                    color=color,
                    size_range=self.size_range,
                    size_norm=self._global_size_norm,
                    size_label=self.size or "size",
                    label=label,
                    tooltip=tips,
                )
            return
        if kind == "scatter" or not valid:
            if valid:
                tips = [self._pointTooltip(r, series_idx) for _, _, r in valid] if tips_on else False
                plot.addScatterPlot([p[0] for p in valid], [p[1] for p in valid], color=color, marker_scale=self.marker_scale, label=label, tooltip=tips)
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
        plot._active_series_id = series_idx
        try:
            for seg in segments:
                if len(seg) >= 2:
                    seg_tips: Any = False if (not tips_on or kind == "line+markers") else [self._pointTooltip(r, series_idx) for _, _, r in seg]
                    plot.addPlot([p[0] for p in seg], [p[1] for p in seg], color=color, thickness=self.thickness, step=step, label=pending, tooltip=seg_tips)
                    pending = None
            isolated = [p for seg in segments if len(seg) == 1 for p in seg]
            if kind == "line+markers":
                tips = [self._pointTooltip(r, series_idx) for _, _, r in valid] if tips_on else False
                plot._line_markers = True
                try:
                    plot.addScatterPlot([p[0] for p in valid], [p[1] for p in valid], color=color, marker_scale=self.marker_scale, label=pending, tooltip=tips)
                finally:
                    plot._line_markers = False
            elif isolated:
                iso_tips = [self._pointTooltip(r, series_idx) for _, _, r in isolated] if tips_on else False
                plot._line_markers = True
                try:
                    plot.addScatterPlot([p[0] for p in isolated], [p[1] for p in isolated], color=color, marker_scale=self.marker_scale, label=pending, tooltip=iso_tips)
                finally:
                    plot._line_markers = False
        finally:
            plot._active_series_id = None

    def _drawBars(self, plot: Plot, pts: list, labelled: bool) -> None:
        """Draw (grouped) standard or floating bars; bar widths adapt to the closest x spacing."""
        n = len(self.y)
        unique = sorted({p[0] for p in pts})
        area_w = plot.width - plot.m_x - plot.O_x
        per_unit = area_w / (plot.x_ - plot._x)
        gap = min((b - a for a, b in zip(unique, unique[1:])), default=(plot.x_ - plot._x) / 2)
        group_w = max(min(gap * per_unit * 0.8, area_w / 2), 2.0)
        bar_w = group_w / n
        default_base = 0.0 if min(plot._y, plot.y_) <= 0 <= max(plot._y, plot.y_) else plot._y
        tips_on = self.tooltips is not False
        for j, name in enumerate(self.y):
            offset = (-group_w / 2 + bar_w * (j + 0.5)) / per_unit
            valid_pts = [p for p in pts if p[1][j] is not None]
            xs = [p[0] + offset for p in valid_pts]
            ys = [p[1][j] for p in valid_pts]
            bases = [default_base if p[3][j] is None else p[3][j] for p in valid_pts]
            if xs:
                tips = [self._pointTooltip(p[2], j) for p in valid_pts] if tips_on else False
                plot.addBarPlot(xs, ys, _y=bases, color=plot.nextColor(), bar_width=bar_w * 0.92, label=name if labelled else None, tooltip=tips)

    # ------------------------------------------------------------------ #
    def save(self, filename: str, title: str = "Plots", *, compress: bool = True, **report_options: Any) -> None:
        """Write a single-tab :class:`HtmlReport` containing these plots.

        Plots are gzip-compressed unless ``compress=False`` (see
        :meth:`HtmlReport.toHtml`); other keywords go to :class:`HtmlReport`.
        """
        from .html_report import HtmlReport
        if self.font is not None and "font" not in report_options:
            report_options["font"] = self.font
        report = HtmlReport(title, **report_options)
        report.addTab(self)
        report.save(filename, compress=compress)
