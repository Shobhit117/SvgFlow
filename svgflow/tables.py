"""Customizable vector-SVG and native-HTML table layout and rendering.

Tables accept pandas/polars DataFrames, column ``dict`` mappings, sequences of
row ``dict`` mappings, or 2D row sequences (including NumPy 2D arrays). On
:class:`~svgflow.Canvas` and :class:`~svgflow.Slide`, tables render as pure SVG
primitives using SvgFlow's font metrics so they scale sharply and survive
Inkscape PDF/PNG export. In :class:`~svgflow.HtmlReport`, the same inputs and
:class:`TableStyle` settings render native HTML ``<table>`` elements for
copy-paste, scrolling and column sorting.
"""

from __future__ import annotations

import datetime as _dt
import html
from typing import Any, Callable, Iterable, Literal, Mapping, Sequence, TypeAlias
from xml.sax.saxutils import escape as xml_escape

import numpy as np

from .katex_bundle import approx_math_plain_text, format_html_segments, has_math_tokens, measure_mixed_line_metrics
from .text_metrics import DEFAULT_FONT, FontInput, get_font, is_bold, resolve_font, text_width, wrap_text

Number: TypeAlias = int | float | np.number
Color: TypeAlias = str
TableLines: TypeAlias = Literal["horizontal", "booktabs", "grid", "outer", "none"]
TableAlign: TypeAlias = Literal["left", "center", "right"]

TABLE_LINE_MODES: tuple[str, ...] = ("horizontal", "booktabs", "grid", "outer", "none")
TABLE_ALIGNS: tuple[str, ...] = ("left", "center", "right")


def _unwrap_scalar(v: Any) -> Any:
    """Convert NumPy scalars to Python values and normalize NaN/NaT to ``None``."""
    if isinstance(v, np.datetime64):
        return v.astype("datetime64[us]").item() if not np.isnat(v) else None
    if isinstance(v, np.generic):
        v = v.item()
    if v is None:
        return None
    try:
        if v != v:
            return None
    except (TypeError, ValueError):
        return None
    return v


def _is_num(v: Any) -> bool:
    """Return True for int/float scalars (excluding booleans)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _format_cell(v: Any, decimals: int | None, fmt: Any, missing: str) -> str:
    """Format a single raw table value using an explicit formatter or numeric default."""
    if v is None:
        return missing
    if fmt is not None:
        if callable(fmt):
            return str(fmt(v))
        if isinstance(fmt, str):
            try:
                return fmt.format(v) if "{" in fmt else format(v, fmt)
            except (ValueError, TypeError, KeyError):
                return str(v)
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        v = 0.0 if v == 0.0 else v
        if decimals is not None:
            return f"{v:.{decimals}f}"
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else f"{v:.6g}"
    if isinstance(v, _dt.datetime):
        if (v.hour, v.minute, v.second, v.microsecond) == (0, 0, 0, 0) and v.tzinfo is None:
            return v.date().isoformat()
        return v.isoformat(sep=" ")
    if isinstance(v, _dt.date):
        return v.isoformat()
    return str(v)


class NormalizedTable:
    """Normalized table headers, formatted strings, raw values and column alignments."""

    def __init__(
        self,
        headers: list[str] | None,
        rows: list[list[str]],
        raw_rows: list[list[Any]],
        aligns: list[TableAlign],
        col_keys: list[Any],
    ) -> None:
        """Store normalized table cells and column metadata."""
        self.headers = headers
        self.rows = rows
        self.raw_rows = raw_rows
        self.aligns = aligns
        self.col_keys = col_keys
        self.ncols = len(col_keys)
        self.nrows = len(rows)


def normalize_table(
    data: Any,
    *,
    headers: Sequence[str] | bool | None = None,
    columns: Sequence[str] | None = None,
    align: TableAlign | Sequence[TableAlign] | Mapping[Any, TableAlign] | None = None,
    decimals: int | None = 2,
    formats: Mapping[Any, Any] | Sequence[Any] | None = None,
    missing: str = "\u2014",
) -> NormalizedTable:
    """Normalize a DataFrame, column dict, list of row dicts, or 2D sequence into cells.

    ``headers=None`` uses column names when ``data`` has named columns and omits
    the header row for plain 2D sequences; ``headers=False`` always hides the
    header row; ``headers=True`` promotes the first row of a 2D sequence; and a
    sequence of strings supplies explicit column headers.
    """
    raw_cols: list[list[Any]] = []
    col_keys: list[Any] = []
    default_headers: list[str] | None = None

    if isinstance(data, Mapping):
        avail = list(data.keys())
        wanted = avail if columns is None else list(columns)
        for k in wanted:
            if k not in data:
                raise KeyError(f"column {k!r} not found; available columns: {avail}")
            seq = data[k]
            vals = seq.to_list() if hasattr(seq, "to_list") else (seq.tolist() if hasattr(seq, "tolist") else list(seq))
            raw_cols.append([_unwrap_scalar(v) for v in vals])
        col_keys = list(wanted)
        default_headers = [str(k) for k in wanted]
    elif hasattr(data, "columns") and hasattr(data, "__getitem__"):
        avail_raw = list(data.columns)
        lookup = {str(c): c for c in avail_raw}
        avail = [c if isinstance(c, str) else str(c) for c in avail_raw]
        wanted = avail if columns is None else [str(c) for c in columns]
        for k in wanted:
            if k not in lookup:
                raise KeyError(f"column {k!r} not found; available columns: {avail}")
            col = data[lookup[k]]
            vals = col.to_list() if hasattr(col, "to_list") else (col.tolist() if hasattr(col, "tolist") else list(col))
            raw_cols.append([_unwrap_scalar(v) for v in vals])
        col_keys = list(wanted)
        default_headers = [str(k) for k in wanted]
    elif isinstance(data, np.ndarray):
        if data.ndim == 1:
            mat = [[_unwrap_scalar(v)] for v in data.tolist()]
        elif data.ndim == 2:
            mat = [[_unwrap_scalar(v) for v in row] for row in data.tolist()]
        else:
            raise ValueError("NumPy table arrays must be 1D or 2D")
        raw_cols, col_keys, default_headers, headers = _consume_matrix(mat, headers)
    elif isinstance(data, Iterable) and not isinstance(data, (str, bytes)):
        seq_rows = list(data)
        if seq_rows and all(isinstance(r, Mapping) for r in seq_rows):
            avail = list(dict.fromkeys(k for r in seq_rows for k in r))
            wanted = avail if columns is None else list(columns)
            for k in wanted:
                raw_cols.append([_unwrap_scalar(r.get(k)) for r in seq_rows])
            col_keys = list(wanted)
            default_headers = [str(k) for k in wanted]
        else:
            mat = []
            for r in seq_rows:
                if isinstance(r, (str, bytes)) or not isinstance(r, Iterable):
                    mat.append([_unwrap_scalar(r)])
                else:
                    mat.append([_unwrap_scalar(v) for v in r])
            raw_cols, col_keys, default_headers, headers = _consume_matrix(mat, headers)
    else:
        raise TypeError(
            f"unsupported table type {type(data).__name__}: pass a DataFrame, dict of columns, "
            "list of row dicts, or 2D sequence of rows"
        )

    if not col_keys:
        raise ValueError("table must contain at least one column")
    lengths = {len(c) for c in raw_cols}
    if len(lengths) > 1:
        raise ValueError(f"all table columns must have the same length, got {sorted(lengths)}")
    ncols = len(col_keys)
    nrows = len(raw_cols[0]) if raw_cols else 0

    if headers is False:
        final_headers = None
    elif headers is None or headers is True:
        final_headers = default_headers
    else:
        hdr_list = [str(h) for h in headers]
        if len(hdr_list) != ncols:
            raise ValueError(f"headers length ({len(hdr_list)}) does not match column count ({ncols})")
        final_headers = hdr_list

    col_fmts: list[Any] = [None] * ncols
    if formats is not None:
        if isinstance(formats, Mapping):
            for idx, key in enumerate(col_keys):
                hdr_name = final_headers[idx] if final_headers else None
                if key in formats:
                    col_fmts[idx] = formats[key]
                elif idx in formats:
                    col_fmts[idx] = formats[idx]
                elif hdr_name is not None and hdr_name in formats:
                    col_fmts[idx] = formats[hdr_name]
        else:
            fmt_seq = list(formats)
            if len(fmt_seq) != ncols:
                raise ValueError(f"formats sequence length ({len(fmt_seq)}) does not match column count ({ncols})")
            col_fmts = fmt_seq

    col_aligns: list[TableAlign] = []
    for idx in range(ncols):
        non_null = [v for v in raw_cols[idx] if v is not None]
        is_numeric_col = bool(non_null) and all(_is_num(v) for v in non_null)
        col_aligns.append("right" if is_numeric_col else "left")

    if align is not None:
        if isinstance(align, str):
            if align not in TABLE_ALIGNS:
                raise ValueError(f"invalid align {align!r}; choose from {TABLE_ALIGNS}")
            col_aligns = [align] * ncols  # type: ignore[list-item]
        elif isinstance(align, Mapping):
            for idx, key in enumerate(col_keys):
                hdr_name = final_headers[idx] if final_headers else None
                chosen = align.get(key, align.get(idx, align.get(hdr_name) if hdr_name else None))
                if chosen is not None:
                    if chosen not in TABLE_ALIGNS:
                        raise ValueError(f"invalid align {chosen!r}; choose from {TABLE_ALIGNS}")
                    col_aligns[idx] = chosen
        else:
            al_seq = list(align)
            if len(al_seq) != ncols:
                raise ValueError(f"align sequence length ({len(al_seq)}) does not match column count ({ncols})")
            for a in al_seq:
                if a not in TABLE_ALIGNS:
                    raise ValueError(f"invalid align {a!r}; choose from {TABLE_ALIGNS}")
            col_aligns = al_seq  # type: ignore[assignment]

    raw_rows = [[raw_cols[c][r] for c in range(ncols)] for r in range(nrows)]
    str_rows = [
        [_format_cell(raw_cols[c][r], decimals, col_fmts[c], missing) for c in range(ncols)]
        for r in range(nrows)
    ]
    return NormalizedTable(final_headers, str_rows, raw_rows, col_aligns, col_keys)


def _consume_matrix(
    mat: list[list[Any]],
    headers: Sequence[str] | bool | None,
) -> tuple[list[list[Any]], list[int], list[str] | None, Sequence[str] | bool | None]:
    """Convert a 2D list of rows into column lists and optional promoted headers."""
    if not mat:
        if isinstance(headers, Sequence) and not isinstance(headers, (str, bytes)):
            hdrs = [str(h) for h in headers]
            return [[] for _ in hdrs], list(range(len(hdrs))), hdrs, hdrs
        raise ValueError("empty 2D table requires explicit headers")
    widths = {len(r) for r in mat}
    if len(widths) > 1:
        raise ValueError(f"all rows in a 2D table must have the same length, got {sorted(widths)}")
    ncols = len(mat[0])
    if ncols == 0:
        raise ValueError("table rows must contain at least one column")
    default_headers: list[str] | None = None
    body = mat
    if headers is True:
        default_headers = ["" if v is None else str(v) for v in mat[0]]
        body = mat[1:]
        headers = None
    raw_cols = [[row[c] for row in body] for c in range(ncols)]
    return raw_cols, list(range(ncols)), default_headers, headers


class TableStyle:
    """Colors, rule geometry, typography and cell padding for SVG and HTML tables.

    ``lines`` chooses a rule preset:

    - ``"horizontal"`` (default): rounded outer border, header rule and horizontal row dividers.
    - ``"booktabs"``: LaTeX-style top rule, header mid-rule and bottom rule (no vertical rules or rounded frame).
    - ``"grid"``: full outer border plus horizontal row and vertical column rules.
    - ``"outer"``: outer border and header rule only.
    - ``"none"``: no rules (pair with ``stripe_fill`` for borderless striped tables).

    Individual booleans (``row_lines``, ``col_lines``, ``outer_lines``, ``header_line``)
    override the preset when set. Pass ``stripe_fill="none"`` (or ``None``) to
    turn off alternating row shading.
    """

    def __init__(
        self,
        *,
        lines: TableLines = "horizontal",
        header_fill: Color | None = None,
        header_color: Color = "#0f172a",
        row_fill: Color = "#ffffff",
        stripe_fill: Color | None = "auto",
        text_color: Color = "#1e293b",
        line_color: Color = "#cbd5e1",
        header_line_color: Color | None = None,
        outer_border: Color | None = None,
        thickness: Number = 1.0,
        header_thickness: Number = 1.6,
        outer_thickness: Number = 1.5,
        corner_radius: Number | None = None,
        row_lines: bool | None = None,
        col_lines: bool | None = None,
        outer_lines: bool | None = None,
        header_line: bool | None = None,
        font_size: Number = 14,
        header_size: Number | None = None,
        header_weight: str | Number = "bold",
        font: FontInput | None = None,
        pad_x: Number = 12,
        pad_y: Number = 7,
        line_height: Number = 1.25,
    ) -> None:
        """Configure rule mode, fills, line thicknesses, font sizes, font family and cell padding."""
        if lines not in TABLE_LINE_MODES:
            raise ValueError(f"invalid table lines mode {lines!r}; choose from {TABLE_LINE_MODES}")
        self.lines: TableLines = lines
        self.header_fill: Color = (
            ("none" if lines == "booktabs" else "#f1f5f9") if header_fill is None else header_fill
        )
        self.header_color = header_color
        self.row_fill = row_fill
        if stripe_fill == "auto":
            self.stripe_fill: Color | None = None if lines == "booktabs" else "#f8fafc"
        else:
            self.stripe_fill = None if stripe_fill == "none" else stripe_fill
        self.text_color = text_color
        self.line_color = line_color
        self.header_line_color = header_line_color
        self.outer_border = outer_border
        self.thickness = float(thickness)
        self.header_thickness = float(header_thickness)
        self.outer_thickness = float(outer_thickness)
        self.corner_radius: float = (
            (0.0 if lines in ("booktabs", "none") else 8.0) if corner_radius is None else float(corner_radius)
        )
        self.row_lines = row_lines
        self.col_lines = col_lines
        self.outer_lines = outer_lines
        self.header_line = header_line
        self.font_size = float(font_size)
        self.header_size = float(font_size if header_size is None else header_size)
        self.header_weight = header_weight
        self.font: str | None = resolve_font(font)
        self.pad_x = float(pad_x)
        self.pad_y = float(pad_y)
        self.line_height = float(line_height)

    def resolved_rules(self) -> tuple[bool, bool, bool, bool, bool]:
        """Return ``(outer_box, booktabs_bars, header_rule, row_rules, col_rules)``."""
        mode = self.lines
        booktabs = mode == "booktabs" and self.outer_lines is not True
        outer_box = (mode in ("horizontal", "grid", "outer")) if self.outer_lines is None else bool(self.outer_lines)
        hdr_rule = (mode != "none") if self.header_line is None else bool(self.header_line)
        r_rules = (mode in ("horizontal", "grid")) if self.row_lines is None else bool(self.row_lines)
        c_rules = (mode == "grid") if self.col_lines is None else bool(self.col_lines)
        return outer_box, booktabs, hdr_rule, r_rules, c_rules

    def copy(self, **overrides: Any) -> "TableStyle":
        """Return a new :class:`TableStyle` with selected attributes replaced."""
        params: dict[str, Any] = {
            "lines": self.lines,
            "header_fill": self.header_fill,
            "header_color": self.header_color,
            "row_fill": self.row_fill,
            "stripe_fill": self.stripe_fill,
            "text_color": self.text_color,
            "line_color": self.line_color,
            "header_line_color": self.header_line_color,
            "outer_border": self.outer_border,
            "thickness": self.thickness,
            "header_thickness": self.header_thickness,
            "outer_thickness": self.outer_thickness,
            "corner_radius": self.corner_radius,
            "row_lines": self.row_lines,
            "col_lines": self.col_lines,
            "outer_lines": self.outer_lines,
            "header_line": self.header_line,
            "font_size": self.font_size,
            "header_size": self.header_size,
            "header_weight": self.header_weight,
            "font": self.font,
            "pad_x": self.pad_x,
            "pad_y": self.pad_y,
            "line_height": self.line_height,
        }
        # If the user switches lines mode in copy() without explicitly overriding
        # mode-dependent defaults, reset corner_radius / fills appropriately.
        if "lines" in overrides and overrides["lines"] != self.lines:
            if "corner_radius" not in overrides:
                params["corner_radius"] = None
            if "header_fill" not in overrides and self.header_fill in ("#f1f5f9", "none"):
                params["header_fill"] = None
            if "stripe_fill" not in overrides and self.stripe_fill in ("#f8fafc", None):
                params["stripe_fill"] = "auto"
        params.update(overrides)
        return TableStyle(**params)


def resolve_table_style(base: TableStyle | None, overrides: Mapping[str, Any]) -> TableStyle:
    """Merge non-``None`` inline keyword overrides onto ``base`` (or a fresh :class:`TableStyle`)."""
    clean = {k: v for k, v in overrides.items() if v is not None}
    if base is None:
        return TableStyle(**clean)
    return base.copy(**clean) if clean else base


def _compute_column_widths(
    table: NormalizedTable,
    style: TableStyle,
    font: str,
    target_width: float | None,
    col_widths: Sequence[Number] | None,
) -> list[float]:
    """Compute user-unit column widths from explicit sizes, ratios or measured cell text."""
    ncols = table.ncols
    hdr_bold = is_bold(style.header_weight)
    pad2 = 2.0 * style.pad_x

    if col_widths is not None:
        cw = [float(w) for w in col_widths]
        if len(cw) != ncols or any(w <= 0 for w in cw):
            raise ValueError(f"col_widths must have {ncols} positive numbers")
        if target_width is not None:
            total = sum(cw)
            return [target_width * w / total for w in cw]
        return cw

    def _line_w(raw: str, sz: float, bold_flag: bool) -> float:
        """Measure mixed prose and inline-KaTeX cell width at ``sz``."""
        return measure_mixed_line_metrics(raw, sz, lambda seg_s: text_width(seg_s, sz, font=font, bold=bold_flag))[0]

    natural: list[float] = []
    min_w: list[float] = []
    for c in range(ncols):
        max_line = 0.0
        longest_word = style.font_size * 1.5
        if table.headers is not None:
            raw_hdr = str(table.headers[c])
            for line in raw_hdr.split("\n"):
                max_line = max(max_line, _line_w(line, style.header_size, hdr_bold))
            hdr_probe = approx_math_plain_text(raw_hdr) if has_math_tokens(raw_hdr) else raw_hdr
            for word in hdr_probe.split():
                longest_word = max(longest_word, text_width(word, style.header_size, font=font, bold=hdr_bold))
        for r in range(table.nrows):
            raw_cell = table.rows[r][c]
            for line in raw_cell.split("\n"):
                max_line = max(max_line, _line_w(line, style.font_size, False))
            cell_probe = approx_math_plain_text(raw_cell) if has_math_tokens(raw_cell) else raw_cell
            for word in cell_probe.split():
                longest_word = max(longest_word, text_width(word, style.font_size, font=font))
        nat = max(max_line + pad2 + 2.0, pad2 + style.font_size * 1.5)
        mn = min(nat, max(longest_word + pad2 + 2.0, pad2 + style.font_size * 1.8))
        natural.append(nat)
        min_w.append(mn)

    if target_width is None:
        return natural

    nat_sum = sum(natural)
    if nat_sum <= target_width:
        if nat_sum <= 0:
            return [target_width / ncols] * ncols
        extra = target_width - nat_sum
        return [w + extra * (w / nat_sum) for w in natural]

    min_sum = sum(min_w)
    if target_width <= min_sum:
        return [target_width * (w / min_sum) for w in min_w]

    flex = [max(0.0, n - m) for n, m in zip(natural, min_w)]
    flex_sum = sum(flex) or 1.0
    budget = target_width - min_sum
    return [m + budget * (f / flex_sum) for m, f in zip(min_w, flex)]


def _wrap_cell(text: str, avail_w: float, size: float, font: str, bold: bool) -> list[str]:
    """Wrap cell text across ``avail_w`` user units, preserving explicit newlines."""
    if avail_w <= 4:
        return [text]
    return wrap_text(text, size, avail_w, font=font, bold=bold) or [""]


def render_svg_table(
    canvas: Any,
    table: NormalizedTable,
    x: float,
    y: float,
    *,
    width: float | None = None,
    height: float | None = None,
    col_widths: Sequence[Number] | None = None,
    scale: float = 1.0,
    rot: float = 0.0,
    baseline: Literal["hanging", "middle", "text-top"] = "middle",
    anchor: Literal["start", "middle", "end"] = "middle",
    style: TableStyle | None = None,
    bold_rows: Sequence[int] | None = None,
    row_fills: Mapping[int, Color] | None = None,
    caption: str | None = None,
    caption_prefix: str | None = None,
    caption_position: Literal["top", "bottom"] = "top",
    caption_size: float | None = None,
    caption_color: Color | None = None,
) -> tuple[float, float]:
    """Draw a vector SVG table onto ``canvas`` and return ``(drawn_width, drawn_height)``."""
    st = TableStyle() if style is None else style
    font = resolve_font(st.font) or canvas.default_font or DEFAULT_FONT
    canvas.used_fonts.add(font)

    cwidths = _compute_column_widths(table, st, font, width, col_widths)
    tbl_w = sum(cwidths)
    hdr_bold = is_bold(st.header_weight)
    bold_set = {r if r >= 0 else table.nrows + r for r in (bold_rows or ())}
    custom_fills = {(r if r >= 0 else table.nrows + r): col for r, col in (row_fills or {}).items()}
    enable_math = bool(getattr(canvas, "math", False))

    hdr_wrapped: list[list[str]] | None = None
    hdr_math: list[bool] = []
    hdr_h = 0.0
    if table.headers is not None:
        hdr_wrapped = []
        max_hdr_content_h = 0.0
        for c in range(table.ncols):
            raw_h_str = str(table.headers[c])
            has_m_h = has_math_tokens(raw_h_str)
            is_m = enable_math and has_m_h
            hdr_math.append(is_m)
            measure_h_str = approx_math_plain_text(raw_h_str) if is_m else raw_h_str
            wrapped_h = _wrap_cell(measure_h_str, max(cwidths[c] - 2 * st.pad_x, 8.0), st.header_size, font, hdr_bold)
            hdr_wrapped.append(wrapped_h)
            if has_m_h:
                cell_mh = sum(
                    max(
                        st.header_size * st.line_height,
                        sum(measure_mixed_line_metrics(ln, st.header_size, lambda seg_s: text_width(seg_s, st.header_size, font=font, bold=hdr_bold))[1:])
                        + 0.24 * st.header_size,
                    )
                    for ln in raw_h_str.split("\n")
                )
                max_hdr_content_h = max(max_hdr_content_h, cell_mh, len(wrapped_h) * st.header_size * st.line_height)
            else:
                max_hdr_content_h = max(max_hdr_content_h, len(wrapped_h) * st.header_size * st.line_height)
        hdr_h = max_hdr_content_h + 2 * st.pad_y

    body_wrapped: list[list[list[str]]] = []
    body_math: list[list[bool]] = []
    row_heights: list[float] = []
    for r in range(table.nrows):
        is_b = r in bold_set
        r_cells: list[list[str]] = []
        r_mflags: list[bool] = []
        row_content_h = 0.0
        for c in range(table.ncols):
            raw_c_str = table.rows[r][c]
            has_m_c = has_math_tokens(raw_c_str)
            is_m = enable_math and has_m_c
            r_mflags.append(is_m)
            measure_c_str = approx_math_plain_text(raw_c_str) if is_m else raw_c_str
            wrapped_c = _wrap_cell(measure_c_str, max(cwidths[c] - 2 * st.pad_x, 8.0), st.font_size, font, is_b)
            r_cells.append(wrapped_c)
            if has_m_c:
                cell_ch = sum(
                    max(
                        st.font_size * st.line_height,
                        sum(measure_mixed_line_metrics(ln, st.font_size, lambda seg_s: text_width(seg_s, st.font_size, font=font, bold=is_b))[1:])
                        + 0.24 * st.font_size,
                    )
                    for ln in raw_c_str.split("\n")
                )
                row_content_h = max(row_content_h, cell_ch, len(wrapped_c) * st.font_size * st.line_height)
            else:
                row_content_h = max(row_content_h, len(wrapped_c) * st.font_size * st.line_height)
        body_wrapped.append(r_cells)
        body_math.append(r_mflags)
        row_heights.append(max(row_content_h, st.font_size * st.line_height) + 2 * st.pad_y)

    tbl_h = hdr_h + sum(row_heights)
    if tbl_h <= 0:
        tbl_h = st.font_size + 2 * st.pad_y

    cap_size = float(0.92 * st.font_size if caption_size is None else caption_size)
    cap_col = st.text_color if caption_color is None else caption_color
    has_cap = bool(caption or caption_prefix)
    cap_lines: list[str] = []
    cap_block_h = 0.0
    cap_gap = 0.55 * cap_size
    if has_cap:
        full_cap = f"{caption_prefix} {caption}".strip() if caption_prefix and caption else (caption_prefix or caption or "")
        cap_lines = _wrap_cell(full_cap, max(tbl_w, 40.0), cap_size, font, False)
        cap_block_h = len(cap_lines) * cap_size * 1.25 + cap_gap

    total_w = tbl_w
    total_h = tbl_h + cap_block_h

    fit_scale = float(scale)
    if height is not None and height > 0 and total_h * fit_scale > float(height):
        fit_scale = min(fit_scale, float(height) / total_h)
    if width is not None and width > 0 and total_w * fit_scale > float(width) * 1.001:
        fit_scale = min(fit_scale, float(width) / total_w)

    dx, dy = canvas._getRotShift(total_w, total_h, fit_scale, rot, baseline, anchor)
    tx, ty = float(x) + dx, float(y) + dy

    parts: list[str] = [
        f'<g class="sf-svg-table" transform="translate({tx:.2f} {ty:.2f}) rotate({float(rot):.2f}) scale({fit_scale:.4f})">'
    ]

    tbl_y = cap_block_h if (has_cap and caption_position == "top") else 0.0
    if has_cap:
        cap_y = 0.0 if caption_position == "top" else (tbl_h + cap_gap)
        parts.extend(_svg_caption_lines(cap_lines, caption_prefix, caption, tbl_w / 2.0, cap_y, cap_size, cap_col, font))

    outer_box, booktabs, hdr_rule, r_rules, c_rules = st.resolved_rules()
    rx = max(0.0, st.corner_radius) if outer_box else 0.0
    clip_attr = ""
    if rx > 0:
        clip_idx = getattr(canvas, "_table_clip_seq", 0)
        canvas._table_clip_seq = clip_idx + 1
        clip_id = f"sf_tbl_clip_{clip_idx}"
        canvas.defs.append(
            f'<clipPath id="{clip_id}"><rect x="0" y="{tbl_y:.2f}" width="{tbl_w:.2f}" height="{tbl_h:.2f}" rx="{rx:.2f}"/></clipPath>'
        )
        clip_attr = f' clip-path="url(#{clip_id})"'

    # 1. Row & header background fills
    bg_rects: list[str] = []
    if st.row_fill and st.row_fill != "none":
        bg_rects.append(f'<rect x="0" y="{tbl_y:.2f}" width="{tbl_w:.2f}" height="{tbl_h:.2f}" fill="{st.row_fill}" stroke="none"/>')
    if hdr_wrapped is not None and st.header_fill and st.header_fill != "none":
        bg_rects.append(f'<rect x="0" y="{tbl_y:.2f}" width="{tbl_w:.2f}" height="{hdr_h:.2f}" fill="{st.header_fill}" stroke="none"/>')
    cur_y = tbl_y + hdr_h
    for r, rh in enumerate(row_heights):
        rfill = custom_fills.get(r)
        if rfill is None and r % 2 == 1 and st.stripe_fill and st.stripe_fill != "none":
            rfill = st.stripe_fill
        if rfill and rfill != "none":
            bg_rects.append(f'<rect x="0" y="{cur_y:.2f}" width="{tbl_w:.2f}" height="{rh:.2f}" fill="{rfill}" stroke="none"/>')
        cur_y += rh
    if bg_rects:
        parts.append(f"<g{clip_attr}>" + "".join(bg_rects) + "</g>")

    # 2. Inner grid lines & rules
    col_x: list[float] = [0.0]
    for w in cwidths:
        col_x.append(col_x[-1] + w)

    if c_rules and st.thickness > 0 and st.line_color != "none":
        for cx in col_x[1:-1]:
            parts.append(
                f'<line x1="{cx:.2f}" y1="{tbl_y:.2f}" x2="{cx:.2f}" y2="{tbl_y + tbl_h:.2f}" '
                f'stroke="{st.line_color}" stroke-width="{st.thickness}"/>'
            )

    if r_rules and st.thickness > 0 and st.line_color != "none":
        ry = tbl_y + hdr_h
        for rh in row_heights[:-1]:
            ry += rh
            parts.append(
                f'<line x1="0" y1="{ry:.2f}" x2="{tbl_w:.2f}" y2="{ry:.2f}" '
                f'stroke="{st.line_color}" stroke-width="{st.thickness}"/>'
            )

    hdr_rule_col = st.header_line_color or ("#475569" if booktabs else st.line_color)
    if hdr_wrapped is not None and hdr_rule and st.header_thickness > 0 and hdr_rule_col != "none":
        hy = tbl_y + hdr_h
        parts.append(
            f'<line x1="0" y1="{hy:.2f}" x2="{tbl_w:.2f}" y2="{hy:.2f}" '
            f'stroke="{hdr_rule_col}" stroke-width="{st.header_thickness}"/>'
        )

    outer_col = st.outer_border or (hdr_rule_col if booktabs else st.line_color)
    if booktabs and st.outer_thickness > 0 and outer_col != "none":
        parts.append(
            f'<line x1="0" y1="{tbl_y:.2f}" x2="{tbl_w:.2f}" y2="{tbl_y:.2f}" '
            f'stroke="{outer_col}" stroke-width="{st.outer_thickness}"/>'
        )
        parts.append(
            f'<line x1="0" y1="{tbl_y + tbl_h:.2f}" x2="{tbl_w:.2f}" y2="{tbl_y + tbl_h:.2f}" '
            f'stroke="{outer_col}" stroke-width="{st.outer_thickness}"/>'
        )
    elif outer_box and st.outer_thickness > 0 and outer_col != "none":
        parts.append(
            f'<rect x="0" y="{tbl_y:.2f}" width="{tbl_w:.2f}" height="{tbl_h:.2f}" rx="{rx:.2f}" '
            f'fill="none" stroke="{outer_col}" stroke-width="{st.outer_thickness}"/>'
        )

    # 3. Header & cell text (using KaTeX <foreignObject> when a cell contains math delimiters)
    font_esc = xml_escape(get_font(font).css_family(), {'"': "&quot;"})
    if hdr_wrapped is not None and table.headers is not None:
        for c, lines in enumerate(hdr_wrapped):
            if hdr_math[c]:
                parts.append(
                    _svg_math_cell(
                        str(table.headers[c]),
                        col_x[c],
                        tbl_y,
                        cwidths[c],
                        hdr_h,
                        table.aligns[c],
                        st.pad_x,
                        st.header_size,
                        st.line_height,
                        st.header_color,
                        font_esc,
                        st.header_weight,
                    )
                )
            else:
                parts.extend(
                    _svg_cell_text(
                        lines,
                        col_x[c],
                        tbl_y,
                        cwidths[c],
                        hdr_h,
                        table.aligns[c],
                        st.pad_x,
                        st.header_size,
                        st.line_height,
                        st.header_color,
                        font_esc,
                        st.header_weight,
                    )
                )

    ry = tbl_y + hdr_h
    for r, r_cells in enumerate(body_wrapped):
        rh = row_heights[r]
        weight: str | Number | None = "bold" if r in bold_set else None
        for c, lines in enumerate(r_cells):
            if body_math[r][c]:
                parts.append(
                    _svg_math_cell(
                        table.rows[r][c],
                        col_x[c],
                        ry,
                        cwidths[c],
                        rh,
                        table.aligns[c],
                        st.pad_x,
                        st.font_size,
                        st.line_height,
                        st.text_color,
                        font_esc,
                        weight,
                    )
                )
            else:
                parts.extend(
                    _svg_cell_text(
                        lines,
                        col_x[c],
                        ry,
                        cwidths[c],
                        rh,
                        table.aligns[c],
                        st.pad_x,
                        st.font_size,
                        st.line_height,
                        st.text_color,
                        font_esc,
                        weight,
                    )
                )
        ry += rh

    parts.append("</g>")
    canvas.contents.append("\n".join(parts))
    return total_w * fit_scale, total_h * fit_scale


def _svg_math_cell(
    raw_text: str,
    cx: float,
    cy: float,
    cw: float,
    ch: float,
    align: TableAlign,
    pad_x: float,
    size: float,
    line_height: float,
    color: Color,
    font_esc: str,
    weight: str | Number | None,
) -> str:
    """Render an SVG table cell containing KaTeX math inside an XHTML ``<foreignObject>``."""
    just_h = "flex-start" if align == "left" else ("flex-end" if align == "right" else "center")
    wt = xml_escape(str(weight)) if weight is not None else "400"
    col_esc = xml_escape(str(color))
    inner_xhtml = format_html_segments(raw_text, xml_escape, enable_math=True, xhtml=True)
    return (
        f'<foreignObject x="{cx:.2f}" y="{cy:.2f}" width="{cw:.2f}" height="{ch:.2f}">'
        f'<div xmlns="http://www.w3.org/1999/xhtml" '
        f'style="display:flex;align-items:center;justify-content:{just_h};width:100%;height:100%;'
        f'padding:0 {pad_x:.2f}px;box-sizing:border-box;font-family:{font_esc};'
        f'font-size:{size}px;font-weight:{wt};line-height:{line_height};color:{col_esc};text-align:{align};">'
        f'<div style="white-space:pre-line;">{inner_xhtml}</div>'
        "</div></foreignObject>"
    )


def _svg_cell_text(
    lines: list[str],
    cx: float,
    cy: float,
    cw: float,
    ch: float,
    align: TableAlign,
    pad_x: float,
    size: float,
    line_height: float,
    color: Color,
    font_esc: str,
    weight: str | Number | None,
) -> list[str]:
    """Render vertically centered, aligned multi-line cell text elements."""
    if align == "left":
        tx, anc = cx + pad_x, "start"
    elif align == "right":
        tx, anc = cx + cw - pad_x, "end"
    else:
        tx, anc = cx + cw / 2.0, "middle"
    step = size * line_height
    block_h = len(lines) * step
    start_y = cy + (ch - block_h) / 2.0 + 0.78 * size
    w_attr = f' font-weight="{weight}"' if weight is not None else ""
    out: list[str] = []
    for i, line in enumerate(lines):
        if not line:
            continue
        ly = start_y + i * step
        out.append(
            f'<text x="{tx:.2f}" y="{ly:.2f}" fill="{color}" font-family="{font_esc}" '
            f'font-size="{size}"{w_attr} text-anchor="{anc}">{xml_escape(line)}</text>'
        )
    return out


def _svg_caption_lines(
    lines: list[str],
    prefix: str | None,
    body: str | None,
    center_x: float,
    top_y: float,
    size: float,
    color: Color,
    font: str,
) -> list[str]:
    """Render a centered SVG caption with an optional bold ``Table N:`` / ``Figure N:`` prefix."""
    font_esc = xml_escape(get_font(font).css_family(), {'"': "&quot;"})
    step = size * 1.25
    out: list[str] = []
    for i, line in enumerate(lines):
        ly = top_y + i * step + 0.82 * size
        if i == 0 and prefix and line.startswith(prefix):
            rest = line[len(prefix):]
            inner = f'<tspan font-weight="bold">{xml_escape(prefix)}</tspan>{xml_escape(rest)}'
        else:
            inner = xml_escape(line)
        out.append(
            f'<text x="{center_x:.2f}" y="{ly:.2f}" fill="{color}" font-family="{font_esc}" '
            f'font-size="{size}" text-anchor="middle">{inner}</text>'
        )
    return out


def render_html_table(
    table: NormalizedTable,
    *,
    style: TableStyle | None = None,
    bold_rows: Sequence[int] | None = None,
    row_fills: Mapping[int, Color] | None = None,
    caption_html: str | None = None,
    caption_position: Literal["top", "bottom"] = "top",
    sortable: bool = True,
    searchable: bool | Literal["auto"] = "auto",
    export_csv: bool = True,
    base_name: str = "table",
    max_height: Number | None = None,
    anchor_id: str | None = None,
    block_align: Literal["left", "center", "right"] = "left",
    cell_formatter: Callable[[str], str] | None = None,
) -> str:
    """Render a self-contained HTML ``<figure>`` containing a styled ``<table>``."""
    if searchable != "auto" and not isinstance(searchable, bool):
        raise ValueError("searchable must be True, False or 'auto'")
    st = TableStyle() if style is None else style
    outer_box, booktabs, hdr_rule, r_rules, c_rules = st.resolved_rules()
    bold_set = {r if r >= 0 else table.nrows + r for r in (bold_rows or ())}
    custom_fills = {(r if r >= 0 else table.nrows + r): col for r, col in (row_fills or {}).items()}
    show_search = (table.nrows >= 15) if searchable == "auto" else bool(searchable)

    hdr_rule_col = st.header_line_color or ("#475569" if booktabs else st.line_color)
    outer_col = st.outer_border or (hdr_rule_col if booktabs else st.line_color)
    rx = max(0.0, st.corner_radius) if outer_box else 0.0

    solid_row_bg = "var(--card, #ffffff)" if st.row_fill == "none" else st.row_fill
    th_bg = solid_row_bg if st.header_fill == "none" else st.header_fill
    wrap_styles = [
        f"--sf-tf-size:{st.font_size}px",
        f"--sf-th-size:{st.header_size}px",
        f"--sf-tpad-x:{st.pad_x}px",
        f"--sf-tpad-y:{st.pad_y}px",
        f"--sf-tlh:{st.line_height}",
        f"--sf-th-bg:{th_bg}",
        f"--sf-th-fg:{st.header_color}",
        f"--sf-th-wt:{st.header_weight}",
        f"--sf-tr-bg:{'transparent' if st.row_fill == 'none' else st.row_fill}",
        f"--sf-tr-alt:{'transparent' if not st.stripe_fill or st.stripe_fill == 'none' else st.stripe_fill}",
        f"--sf-tr-fg:{st.text_color}",
    ]
    if st.font is not None:
        resolved_tfont = resolve_font(st.font)
        if resolved_tfont is not None:
            wrap_styles.append(f"--sf-tfont:{html.escape(get_font(resolved_tfont).css_family(), quote=True)}")
    if outer_box and st.outer_thickness > 0 and outer_col != "none":
        wrap_styles.append(f"border:{st.outer_thickness}px solid {outer_col}")
        wrap_styles.append(f"border-radius:{rx}px")
    elif booktabs and st.outer_thickness > 0 and outer_col != "none":
        wrap_styles.append(f"border-top:{st.outer_thickness}px solid {outer_col}")
        wrap_styles.append(f"border-bottom:{st.outer_thickness}px solid {outer_col}")
        wrap_styles.append("border-radius:0")
    if max_height is not None:
        wrap_styles.append(f"max-height:{float(max_height):.0f}px")
        wrap_styles.append("overflow-y:auto")

    hdr_border = (
        f"border-bottom:{st.header_thickness}px solid {hdr_rule_col};"
        if (hdr_rule and st.header_thickness > 0 and hdr_rule_col != "none")
        else "border-bottom:none;"
    )
    row_border = (
        f"border-top:{st.thickness}px solid {st.line_color};"
        if (r_rules and st.thickness > 0 and st.line_color != "none")
        else "border-top:none;"
    )
    col_border = (
        f"border-left:{st.thickness}px solid {st.line_color};"
        if (c_rules and st.thickness > 0 and st.line_color != "none")
        else ""
    )

    id_attr = f' id="{html.escape(anchor_id, quote=True)}"' if anchor_id else ""
    safe_base = html.escape(base_name, quote=True)
    cap_el = f'<figcaption class="sf-tbl-cap">{caption_html}</figcaption>' if caption_html else ""
    align_cls = f" sf-align-{block_align}" if block_align in ("center", "right") else ""

    parts: list[str] = [f'<figure class="sf-table-block{align_cls}" data-sf-tname="{safe_base}"{id_attr}>']
    if cap_el and caption_position == "top":
        parts.append(cap_el)
    parts.append('<div class="sf-tbl-box">')
    if show_search or export_csv:
        bar_cls = "sf-tbl-tools sf-tbl-tools-open" if show_search else "sf-tbl-tools"
        parts.append(f'<div class="{bar_cls}">')
        if show_search:
            parts.append(
                '<input type="search" class="sf-tbl-search" placeholder="Filter rows\u2026" aria-label="Filter table rows">'
                f'<span class="sf-tbl-count" data-sf-total="{table.nrows}">{table.nrows} rows</span>'
            )
        if export_csv:
            parts.append(
                '<span class="sf-tbl-acts">'
                '<button type="button" class="sf-act sf-tbl-copy" title="Copy table for Excel / Sheets">\u29c9 Copy</button>'
                '<button type="button" class="sf-act sf-tbl-csv" title="Download table as CSV">\u2913 CSV</button>'
                "</span>"
            )
        parts.append("</div>")
    parts.append(f'<div class="sf-table-wrap" style="{";".join(wrap_styles)}">')
    sort_attr = ' data-sf-sortable="1"' if (sortable and table.headers is not None and table.nrows > 1) else ""
    parts.append(f'<table class="sf-table"{sort_attr}>')

    fmt_cell: Callable[[str], str] = html.escape if cell_formatter is None else cell_formatter
    if table.headers is not None:
        parts.append("<thead><tr>")
        for c, hdr in enumerate(table.headers):
            al = table.aligns[c]
            cb = col_border if c > 0 else ""
            parts.append(
                f'<th style="text-align:{al};{hdr_border}{cb}">{fmt_cell(str(hdr))}</th>'
            )
        parts.append("</tr></thead>")

    parts.append("<tbody>")
    for r in range(table.nrows):
        tr_styles: list[str] = []
        if r in bold_set:
            tr_styles.append("font-weight:700")
        if r in custom_fills and custom_fills[r] != "none":
            tr_styles.append(f"background:{custom_fills[r]}")
        tr_attr = f' style="{";".join(tr_styles)}"' if tr_styles else ""
        parts.append(f"<tr{tr_attr}>")
        rb = row_border if r > 0 else ""
        for c in range(table.ncols):
            al = table.aligns[c]
            cb = col_border if c > 0 else ""
            raw = table.raw_rows[r][c]
            sort_val = ""
            if _is_num(raw):
                sort_val = f' data-sf-num="{float(raw)}"'
            elif isinstance(raw, (_dt.datetime, _dt.date)):
                sort_val = f' data-sf-str="{html.escape(raw.isoformat(), quote=True)}"'
            parts.append(
                f'<td{sort_val} style="text-align:{al};{rb}{cb}">{fmt_cell(table.rows[r][c])}</td>'
            )
        parts.append("</tr>")
    parts.append("</tbody></table></div></div>")
    if cap_el and caption_position == "bottom":
        parts.append(cap_el)
    parts.append("</figure>")
    return "".join(parts)
