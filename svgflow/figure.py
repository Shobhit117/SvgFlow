"""Multi-panel composite SVG figure grids (:class:`Figure`)."""

from __future__ import annotations

import math
import re
from typing import Any, Literal, Mapping, Sequence
from xml.sax.saxutils import escape as xml_escape
import numpy as np

from ._palettes import AxisScale, Color, FlowSolver, LegendAnchor, Number, Point
from .canvas import (
    Canvas,
    _LEGEND_LINE_LEN,
    _LEGEND_PAD_LEFT,
    _LEGEND_ROW_LH,
    _LEGEND_SWATCH_W,
    _LEGEND_TEXT_GAP,
    _layout_legend_columns,
    _legend_dash_spec,
    _measure_legend_entries,
    _measure_line_metrics,
    _measure_text_width,
    _normalize_legend_anchor,
    _tooltip_attrs,
    _wrap_text_math_aware,
)
from .external_figures import ExecutablePaths, uniquify_svg_ids
from .flow import Flow, FlowStyle
from .katex_bundle import has_math_tokens
from .numbering import BibEntry, CaptionPosition, NumberingMode, RefBook, RefEntry
from .plot import Plot, PlotStyle
from .tables import _svg_caption_lines, _wrap_cell
from .text_metrics import DEFAULT_FONT, FontInput, resolve_font, text_width


class _SubplotSlot:
    # Placeholder stored in Figure.contents marking where (in z-order) a
    # child canvas (Plot, Flow, Canvas, ...) is rendered.
    """Retain a live child canvas, cell span metadata, and dynamic transform within figure drawing order."""
    __slots__ = (
        "plot", "x", "y", "index", "scale", "base_scale",
        "row", "col", "rowspan", "colspan",
        "cell_x", "cell_y", "cell_w", "cell_h",
        "offset_x", "offset_y", "fit_cell", "caption_spec",
    )

    def __init__(
        self,
        plot: Canvas,
        x: float,
        y: float,
        index: int,
        scale: float = 1.0,
        *,
        cells: Sequence[tuple[int, int]] = (),
        cell_box: tuple[float, float, float, float] | None = None,
        fit_cell: bool = False,
        caption_spec: tuple[Any, ...] | None = None,
    ) -> None:
        """Store a child canvas, figure-space offset, cell span, scale factor and optional caption spec."""
        self.plot, self.x, self.y, self.index, self.scale = plot, float(x), float(y), index, float(scale)
        self.base_scale = float(scale)
        if cells:
            rows = [r for r, _ in cells]
            cols = [c for _, c in cells]
            self.row, self.col = min(rows), min(cols)
            self.rowspan = max(rows) - self.row + 1
            self.colspan = max(cols) - self.col + 1
        else:
            self.row = self.col = 0
            self.rowspan = self.colspan = 1
        if cell_box is not None:
            self.cell_x, self.cell_y, self.cell_w, self.cell_h = (float(v) for v in cell_box)
        else:
            self.cell_x, self.cell_y = float(x), float(y)
            self.cell_w = float(plot.width) * float(scale)
            self.cell_h = float(plot.height) * float(scale)
        self.offset_x = float(x) - self.cell_x
        self.offset_y = float(y) - self.cell_y
        self.fit_cell = bool(fit_cell)
        self.caption_spec = caption_spec


class Figure(Canvas):
    """A canvas holding a grid of :class:`Plot`, :class:`Flow` or :class:`Canvas` panels.

    The figure area (minus ``padding`` and an optional title band) is split
    into ``rows`` x ``cols`` cells separated by ``wspace``/``hspace``. Calls
    to :meth:`subplot`, :meth:`subflow` and :meth:`subcanvas` return an
    ordinary :class:`Plot`, :class:`Flow` or :class:`Canvas` sized to its
    cell(s) and drawn in its own local coordinates; :meth:`placeCanvas` embeds
    an existing canvas into a cell. On save, every panel is translated into
    place and its SVG ids are prefixed so markers, gradients, LaTeX glyphs,
    etc. never collide. The figure is itself a :class:`Canvas`, so you can draw
    annotations (e.g. arrows between panels) in figure coordinates; use
    :meth:`mapToFigure` to convert panel coordinates.

    ``style`` is the default :class:`PlotStyle` for all subplots. Subplots
    use ``origin="auto"``/``margins="auto"`` by default so that subplots
    sharing a style and compatible label-width estimates get aligned plot areas.
    """

    def __init__(self, height: Number, width: Number, rows: int = 1, cols: int = 1, *, title: str | None = None, title_size: Number | None = None, title_color: Color | None = None, style: PlotStyle | None = None, font: FontInput | None = None, wspace: Number | Literal["auto"] = "auto", hspace: Number | Literal["auto"] = "auto", padding: Number | Literal["auto"] = "auto", width_ratios: Sequence[Number] | None = None, height_ratios: Sequence[Number] | None = None, background: Color | None = None, tooltips: bool = True, numbering: NumberingMode = False, align_axes: bool = True, executables: ExecutablePaths | None = None) -> None:
        """Create a grid with automatic font-scaled (or explicit) padding, inter-cell gaps and title band.

        ``rows``/``cols`` must be positive. ``wspace``, ``hspace`` and ``padding``
        default to ``"auto"`` (scaled proportionally to ``style.label_size``).
        ``align_axes=True`` (default) automatically aligns subplot data boxes across
        shared rows and columns even when y-tick widths or rotated x-ticks differ.
        ``width_ratios`` and ``height_ratios`` need one positive entry per column/row
        and divide space after gaps and padding. Invalid ratios or insufficient grid
        space raise ``ValueError``.
        """
        resolved_style = style if style is not None else PlotStyle()
        eff_font = resolve_font(font) if font is not None else resolved_style.font
        Canvas.__init__(self, height, width, background=background, font=eff_font, executables=executables)
        self.style = resolved_style
        self.tooltips = bool(tooltips)
        self.align_axes = bool(align_axes)
        self._refs = RefBook(numbering)
        self._validateGridArgs(rows, cols, width_ratios, height_ratios)

        b = float(self.style.label_size)
        auto_pad = round(min(max(12.0, 1.0 * b), 0.12 * min(float(width), float(height))), 2)
        auto_ws = round(min(max(16.0, 1.25 * b), 0.18 * float(width) / max(cols, 1)), 2)
        auto_hs = round(min(max(18.0, 1.45 * b), 0.18 * float(height) / max(rows, 1)), 2)
        eff_pad = self._resolveAutoSpacingSpec(padding, auto_pad, "padding")
        eff_ws = self._resolveAutoSpacingSpec(wspace, auto_ws, "wspace")
        eff_hs = self._resolveAutoSpacingSpec(hspace, auto_hs, "hspace")

        top = eff_pad
        if title is not None:
            size = round(1.25 * self.style.title_size, 2) if title_size is None else title_size
            t_col = self.style.ink_color if title_color is None else title_color
            max_tw = max(120.0, float(width) - 2.0 * float(eff_pad))
            _, h = self.addText(title, width / 2, top, color=t_col, size=size, baseline="hanging", valign="top", max_width=max_tw)
            top += h + self.style.title_pad * size
        self._initGrid(top, rows, cols, eff_ws, eff_hs, eff_pad, width_ratios, height_ratios)

    @staticmethod
    def _resolveAutoSpacingSpec(val: Number | Literal["auto"], default_px: float, name: str) -> float:
        """Resolve a numeric or ``'auto'`` spacing parameter into canvas units."""
        if isinstance(val, str):
            if val.strip().lower() == "auto":
                return default_px
            raise ValueError(f"{name} must be a number or 'auto', got {val!r}")
        return float(val)

    @staticmethod
    def _validateGridArgs(rows: int, cols: int, width_ratios: Sequence[Number] | None, height_ratios: Sequence[Number] | None) -> tuple[list[Number], list[Number]]:
        """Validate grid dimensions and positive cell ratios, returning normalized ratio lists."""
        if rows < 1 or cols < 1:
            raise ValueError("rows and cols must both be >= 1")
        wr = [1] * cols if width_ratios is None else list(width_ratios)
        hr = [1] * rows if height_ratios is None else list(height_ratios)
        if len(wr) != cols or len(hr) != rows:
            raise ValueError("width_ratios must have `cols` entries and height_ratios must have `rows` entries")
        if min(wr) <= 0 or min(hr) <= 0:
            raise ValueError("width/height ratios must be positive")
        return wr, hr

    def _initGrid(self, top: Number, rows: int, cols: int, wspace: Number, hspace: Number, padding: Number, width_ratios: Sequence[Number] | None, height_ratios: Sequence[Number] | None, bottom: Number | None = None) -> None:
        """Partition the canvas area from ``top`` down to ``height - bottom`` into grid cells."""
        wr, hr = self._validateGridArgs(rows, cols, width_ratios, height_ratios)
        bottom_pad = padding if bottom is None else bottom
        grid_w = self.width - 2 * padding - wspace * (cols - 1)
        grid_h = self.height - top - bottom_pad - hspace * (rows - 1)
        if grid_w <= 0 or grid_h <= 0:
            raise ValueError("figure is too small for the requested padding/spacing")
        self.rows, self.cols = rows, cols
        self._slots: list[_SubplotSlot] = []
        self._occupied: dict[tuple[int, int], int] = {}
        col_w = [grid_w * r / sum(wr) for r in wr]
        row_h = [grid_h * r / sum(hr) for r in hr]
        self._col_x = [padding + sum(col_w[:i]) + wspace * i for i in range(cols)]
        self._row_y = [top + sum(row_h[:i]) + hspace * i for i in range(rows)]
        self._col_w, self._row_h = col_w, row_h
        self.wspace, self.hspace, self.padding = wspace, hspace, padding
        self._uniform_width_ratios = (len({round(float(r), 6) for r in wr}) <= 1)
        self._harmonizing = False
        if not hasattr(self, "align_axes"):
            self.align_axes = True
        self._base_fig_width = float(self.width)
        self._base_fig_height = float(self.height)
        self._base_col_x = [float(v) for v in self._col_x]
        self._base_row_y = [float(v) for v in self._row_y]
        self._fig_extra_w = 0.0
        self._fig_extra_h = 0.0
        self._fig_top_shift_y = 0.0
        self._pending_caption: tuple[Any, ...] | None = None
        self._pending_cell_box: tuple[float, float, float, float] | None = None
        self._fig_legend_hits: list[tuple[float, float, float, float, int]] = []
        self._fig_legend_sid_map: dict[tuple[int, int], int] = {}

    def _harmonizePlotMargins(self) -> None:
        """Align subplot data-area margins across shared rows and columns."""
        if not getattr(self, "align_axes", True) or getattr(self, "_harmonizing", False) or len(self._slots) < 2:
            return

        eligible: list[tuple[_SubplotSlot, Plot, float, float, float, float]] = []
        col_left: dict[int, float] = {}
        col_right: dict[int, float] = {}
        row_top: dict[int, float] = {}
        row_bot: dict[int, float] = {}

        for slot in self._slots:
            if not isinstance(slot.plot, Plot) or slot.fit_cell or slot.plot._has_raw_canvas:
                continue
            p = slot.plot
            if not (p._auto_origin or p._auto_margins):
                continue
            if p._pre_legend_margins is not None and p._last_legend_anchor in ("right", "bottom", "top"):
                ox, bot, mx, my = p._pre_legend_margins
            else:
                dx_0, dy_0 = float(p._left_shift_x), float(p._top_shift_y)
                ox = float(p.O_x) + dx_0
                bot = (float(p.height) - dy_0) - float(p.O_y)
                mx = float(p.m_x) - dx_0
                my = float(p.m_y) + dy_0
            eligible.append((slot, p, ox, bot, mx, my))

            c_start = slot.col
            c_end = slot.col + slot.colspan - 1
            r_start = slot.row
            r_end = slot.row + slot.rowspan - 1
            if p._auto_origin:
                col_left[c_start] = max(col_left.get(c_start, 0.0), ox)
                if p._last_legend_anchor != "bottom":
                    row_bot[r_end] = max(row_bot.get(r_end, 0.0), bot)
            if p._auto_margins:
                if getattr(p, "_cbar_seq", 0) == 0 and p._last_legend_anchor != "right":
                    col_right[c_end] = max(col_right.get(c_end, 0.0), mx)
                if p._last_legend_anchor != "top":
                    row_top[r_start] = max(row_top.get(r_start, 0.0), my)

        if len(eligible) < 2:
            return

        if getattr(self, "_uniform_width_ratios", False) and self._col_w:
            min_cw = min(float(w) for w in self._col_w)
            if len(col_left) >= 2 and (max(col_left.values()) - min(col_left.values())) <= 0.28 * min_cw:
                u_left = max(col_left.values())
                for c in list(col_left):
                    col_left[c] = u_left
            if len(col_right) >= 2 and (max(col_right.values()) - min(col_right.values())) <= 0.20 * min_cw:
                u_right = max(col_right.values())
                for c in list(col_right):
                    col_right[c] = u_right

        self._harmonizing = True
        any_replayed = False
        try:
            for slot, p, ox, bot, mx, my in eligible:
                c_start = slot.col
                c_end = slot.col + slot.colspan - 1
                r_start = slot.row
                r_end = slot.row + slot.rowspan - 1

                tgt_l = col_left.get(c_start, ox) if p._auto_origin else ox
                tgt_b = row_bot.get(r_end, bot) if (p._auto_origin and p._last_legend_anchor != "bottom") else bot
                tgt_r = (
                    col_right.get(c_end, mx)
                    if (p._auto_margins and getattr(p, "_cbar_seq", 0) == 0 and p._last_legend_anchor != "right")
                    else mx
                )
                tgt_t = row_top.get(r_start, my) if (p._auto_margins and p._last_legend_anchor != "top") else my

                # Clamp so small panels always retain a positive plot box without triggering fallback warnings.
                max_horiz = max(0.0, float(p._init_width) - 45.0)
                if tgt_l + tgt_r > max_horiz and (ox + mx) <= max_horiz:
                    tgt_l = min(tgt_l, max(ox, max_horiz - tgt_r))
                max_vert = max(0.0, float(p._init_height) - 45.0)
                if tgt_t + tgt_b > max_vert and (my + bot) <= max_vert:
                    tgt_b = min(tgt_b, max(bot, max_vert - tgt_t))

                if (
                    tgt_l > ox + 0.25
                    or tgt_b > bot + 0.25
                    or tgt_r > mx + 0.25
                    or tgt_t > my + 0.25
                ):
                    prev_h = p._harmonized_min or {}
                    p._harmonized_min = {
                        "left": max(prev_h.get("left", 0.0), tgt_l),
                        "bottom": max(prev_h.get("bottom", 0.0), tgt_b),
                        "right": max(prev_h.get("right", 0.0), tgt_r),
                        "top": max(prev_h.get("top", 0.0), tgt_t),
                    }
                    if p._plot_ops:
                        p._replayPlotOps()
                    elif not p.contents:
                        p._setLayout(p._origin_spec, p._margins_spec, _keep_spec=True)
                    any_replayed = True
        finally:
            self._harmonizing = False

        if any_replayed:
            self._syncSubplotGrowth()

    def cellBox(self, row: int, col: int, rowspan: int = 1, colspan: int = 1) -> tuple[float, float, float, float]:
        """Return ``(x, y, width, height)`` of a (possibly spanning) grid cell in figure coordinates."""
        if rowspan < 1 or colspan < 1:
            raise ValueError("rowspan and colspan must be >= 1")
        if not (0 <= row and row + rowspan <= self.rows and 0 <= col and col + colspan <= self.cols):
            raise IndexError(f"cell (row={row}, col={col}, rowspan={rowspan}, colspan={colspan}) is outside the {self.rows}x{self.cols} grid")
        x, y = self._col_x[col], self._row_y[row]
        w = sum(self._col_w[col:col + colspan]) + self.wspace * (colspan - 1)
        h = sum(self._row_h[row:row + rowspan]) + self.hspace * (rowspan - 1)
        return x, y, w, h

    def _claimCells(self, row: int, col: int, rowspan: int, colspan: int) -> tuple[float, float, float, float, list[tuple[int, int]]]:
        """Validate and check availability of a cell span, returning its box and cell list."""
        x, y, w, h = self.cellBox(row, col, rowspan, colspan)
        cells = [(r, c) for r in range(row, row + rowspan) for c in range(col, col + colspan)]
        taken = [cell for cell in cells if cell in self._occupied]
        if taken:
            raise ValueError(f"grid cell(s) {taken} are already used by another subplot")
        return x, y, w, h, cells

    def _attachPanel(self, panel: Canvas, x: float, y: float, cells: Sequence[tuple[int, int]], scale: float = 1.0, *, fit_cell: bool = False) -> None:
        """Register ``panel`` in a new slot occupying ``cells`` and append it to ``contents``."""
        cbox = self._pending_cell_box
        cspec = self._pending_caption
        self._pending_cell_box = None
        self._pending_caption = None
        slot = _SubplotSlot(
            panel,
            x,
            y,
            len(self._slots),
            scale,
            cells=cells,
            cell_box=cbox,
            fit_cell=fit_cell,
            caption_spec=cspec,
        )
        if isinstance(panel, (Plot, Flow)):
            panel._parent_figure = self
        for cell in cells:
            self._occupied[cell] = slot.index
        self._slots.append(slot)
        self.contents.append(slot)

    def _syncSubplotGrowth(self) -> None:
        """Recalculate column/row offsets and figure dimensions when any child subplot grows."""
        if not self._slots:
            return
        for slot in self._slots:
            if isinstance(slot.plot, Flow) and getattr(slot.plot, "_milp_dirty", False):
                slot.plot._ensureMilpSolved()
        if hasattr(self, "slide_style"):
            # Presentation slides keep fixed slide dimensions; coordinate scale and vertical
            # plot-box alignment across sibling Plot slots in the same row.
            handled_slots: set[int] = set()
            if getattr(self, "align_axes", True):
                row_groups: dict[tuple[int, int], list[_SubplotSlot]] = {}
                for slot in self._slots:
                    if (
                        isinstance(slot.plot, Plot)
                        and abs(slot.base_scale - 1.0) < 1e-6
                        and getattr(slot.plot, "_last_legend_anchor", None) not in ("right", "bottom", "top")
                    ):
                        row_groups.setdefault((slot.row, slot.rowspan), []).append(slot)
                for grp in row_groups.values():
                    if len(grp) < 2:
                        continue
                    indiv_scales = []
                    for sl in grp:
                        pw_i, ph_i = float(sl.plot.width), float(sl.plot.height)
                        cap_s = min(sl.cell_w / max(pw_i, 1.0), sl.cell_h / max(ph_i, 1.0))
                        indiv_scales.append(cap_s if sl.fit_cell else min(1.0, cap_s))
                    row_s = min(indiv_scales)
                    ref_top = max(float(sl.plot.m_y) + float(sl.plot._top_shift_y) for sl in grp)
                    ref_bot = max(
                        max(0.0, float(sl.plot.height) - (float(sl.plot.m_y) + float(sl.plot._top_shift_y)))
                        for sl in grp
                    )
                    min_ch = min(sl.cell_h for sl in grp)
                    if (ref_top + ref_bot) * row_s > min_ch + 0.5:
                        row_s = min(row_s, min_ch / max(ref_top + ref_bot, 1.0))
                    heights_differ = (
                        max(float(sl.plot.height) for sl in grp) - min(float(sl.plot.height) for sl in grp) > 0.5
                    )
                    if row_s < 1.0 - 1e-6 or heights_differ or any(sl.fit_cell for sl in grp):
                        for sl in grp:
                            pw_i = float(sl.plot.width)
                            top_v = float(sl.plot.m_y) + float(sl.plot._top_shift_y)
                            y_data_top = sl.cell_y + (sl.cell_h - (ref_top + ref_bot) * row_s) / 2.0 + ref_top * row_s
                            sl.scale = row_s
                            sl.x = sl.cell_x + (sl.cell_w - pw_i * row_s) / 2.0
                            sl.y = y_data_top - top_v * row_s
                            handled_slots.add(sl.index)
                    else:
                        for sl in grp:
                            sl.scale = sl.base_scale
                            sl.x = sl.cell_x + sl.offset_x
                            sl.y = sl.cell_y + sl.offset_y
                            handled_slots.add(sl.index)

            for slot in self._slots:
                if slot.index in handled_slots:
                    continue
                pw, ph = float(slot.plot.width), float(slot.plot.height)
                tight_flow = isinstance(slot.plot, Flow) and getattr(slot.plot, "_tight_in_slide", False) and getattr(slot.plot, "_used_auto_layout", False)
                if tight_flow:
                    s_fit = min(1.18, slot.cell_w / max(pw, 1.0), slot.cell_h / max(ph, 1.0))
                    slot.scale = s_fit
                    slot.x = slot.cell_x + (slot.cell_w - pw * s_fit) / 2.0
                    slot.y = slot.cell_y + (slot.cell_h - ph * s_fit) / 2.0
                elif pw * slot.base_scale > slot.cell_w + 0.5 or ph * slot.base_scale > slot.cell_h + 0.5 or slot.fit_cell:
                    s_fit = min(slot.cell_w / max(pw, 1.0), slot.cell_h / max(ph, 1.0))
                    slot.scale = s_fit
                    slot.x = slot.cell_x + (slot.cell_w - pw * s_fit) / 2.0
                    slot.y = slot.cell_y + (slot.cell_h - ph * s_fit) / 2.0
                else:
                    slot.scale = slot.base_scale
                    slot.x = slot.cell_x + slot.offset_x
                    slot.y = slot.cell_y + slot.offset_y
            return

        col_extra = [0.0] * self.cols
        row_extra = [0.0] * self.rows
        for slot in self._slots:
            if not slot.fit_cell and slot.colspan == 1:
                dw = max(0.0, float(slot.plot.width) * slot.base_scale - slot.cell_w)
                col_extra[slot.col] = max(col_extra[slot.col], dw)
            if not slot.fit_cell and slot.rowspan == 1:
                dh = max(0.0, float(slot.plot.height) * slot.base_scale - slot.cell_h)
                row_extra[slot.row] = max(row_extra[slot.row], dh)
        for slot in self._slots:
            if not slot.fit_cell and slot.colspan > 1:
                cur_w = slot.cell_w + sum(col_extra[slot.col : slot.col + slot.colspan])
                rem_w = max(0.0, float(slot.plot.width) * slot.base_scale - cur_w)
                if rem_w > 0:
                    share_w = rem_w / slot.colspan
                    for c in range(slot.col, slot.col + slot.colspan):
                        col_extra[c] += share_w
            if not slot.fit_cell and slot.rowspan > 1:
                cur_h = slot.cell_h + sum(row_extra[slot.row : slot.row + slot.rowspan])
                rem_h = max(0.0, float(slot.plot.height) * slot.base_scale - cur_h)
                if rem_h > 0:
                    share_h = rem_h / slot.rowspan
                    for r in range(slot.row, slot.row + slot.rowspan):
                        row_extra[r] += share_h

        self._col_x = [self._base_col_x[c] + sum(col_extra[:c]) for c in range(self.cols)]
        self._row_y = [self._base_row_y[r] + self._fig_top_shift_y + sum(row_extra[:r]) for r in range(self.rows)]
        for slot in self._slots:
            if slot.fit_cell:
                pw, ph = float(slot.plot.width), float(slot.plot.height)
                s_fit = min(slot.cell_w / max(pw, 1.0), slot.cell_h / max(ph, 1.0))
                slot.scale = s_fit
                slot.x = self._col_x[slot.col] + (slot.cell_w - pw * s_fit) / 2.0
                slot.y = self._row_y[slot.row] + (slot.cell_h - ph * s_fit) / 2.0
            else:
                slot.x = self._col_x[slot.col] + slot.offset_x
                slot.y = self._row_y[slot.row] + slot.offset_y

        self.width = round(self._base_fig_width + sum(col_extra) + self._fig_extra_w, 2)
        self.height = round(self._base_fig_height + self._fig_top_shift_y + sum(row_extra) + self._fig_extra_h, 2)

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
        anchor: Literal["right", "outside-right", "bottom", "outside-bottom", "top", "outside-top"] | None = "right",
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
        pad: Number = 14,
    ) -> None:
        """Add one shared legend for all subplots in an outside ``"right"`` / ``"bottom"`` / ``"top"`` panel.

        Deduplicates series entries by label across all :class:`Plot` panels in
        this figure, recalculates the figure's ``width`` and/or ``height``, and
        wires interactive click-to-toggle / hover-highlight / solo across every
        subplot simultaneously in :class:`HtmlReport` and :class:`Presentation`.
        """
        self._harmonizePlotMargins()
        self._syncSubplotGrowth()
        if columns is not None and int(columns) < 1:
            raise ValueError("columns must be a positive integer")
        raw_entries: list[tuple[int, str, dict[str, Any]]] = []
        for slot in self._slots:
            if isinstance(slot.plot, Plot):
                for lbl, pinfo in slot.plot.legend_items:
                    raw_entries.append((slot.index, lbl, pinfo))
        if not raw_entries:
            return
        raw_entries.sort(key=lambda t: t[2]['type'])

        unique_items: list[tuple[str, dict[str, Any]]] = []
        label_to_fid: dict[str, int] = {}
        for slot_idx, lbl, pinfo in raw_entries:
            if lbl not in label_to_fid:
                fid = len(unique_items)
                label_to_fid[lbl] = fid
                info_copy = dict(pinfo)
                info_copy['fleg_id'] = fid
                unique_items.append((lbl, info_copy))
            else:
                fid = label_to_fid[lbl]
            if 'sid' in pinfo and pinfo['sid'] is not None:
                self._fig_legend_sid_map[(slot_idx, int(pinfo['sid']))] = fid

        s = self.style
        t_size = float(s.tick_size if text_size is None else text_size)
        t_color = s.ink_color if text_color is None else text_color
        b_color = s.legend_bg if box_color is None else box_color
        b_border = s.legend_border if box_border_color is None else box_border_color
        m_scale = float(marker_scale)
        p_gap = float(pad)
        outer_p = float(self.padding)

        lines = [it[0] for it in unique_items]
        n_items = len(lines)
        has_title = bool(title)
        line_widths, item_row_heights, title_w, title_req_h, any_leg_math = _measure_legend_entries(
            lines, t_size, self.default_font, title=title if has_title else None
        )

        def measure_cols(c: int) -> tuple[int, float, float]:
            """Return ``(effective_cols, box_width, box_height)`` for a ``c``-column figure legend trial."""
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

        norm_anchor = None if position is not None else _normalize_legend_anchor(anchor)
        if position is None and anchor is None:
            raise ValueError("pass position=(x, y) when anchor=None")
        if norm_anchor not in (None, "right", "bottom", "top"):
            raise ValueError(
                f"Figure.addLegend supports outside anchors 'right', 'bottom', 'top' (or explicit position=), got {anchor!r}"
            )

        grid_top = float(self._row_y[0]) if self._row_y else outer_p
        is_slide = hasattr(self, "slide_style") and bool(self._col_x) and bool(self._row_y)
        if position is not None:
            ncols = 1 if columns is None else int(columns)
            x, y = float(position[0]), float(position[1])
        elif is_slide:
            gx0 = float(self._col_x[0])
            gx1 = float(self._col_x[-1] + self._col_w[-1])
            gy0 = float(self._row_y[0])
            gy1 = float(self._row_y[-1] + self._row_h[-1])
            gw = max(gx1 - gx0, 80.0)
            gh = max(gy1 - gy0, 1.2 * t_size)
            if norm_anchor == "right":
                if columns is not None:
                    ncols = int(columns)
                else:
                    ncols = 1
                    while ncols < min(3, n_items) and measure_cols(ncols)[2] > gh:
                        ncols += 1
                _, leg_w, leg_h = measure_cols(ncols)
                box_x = max(gx0 + 60.0, gx1 - leg_w)
                x = box_x + _LEGEND_PAD_LEFT * m_scale
                y = gy0 + max(0.0, (gh - leg_h) / 2.0)
                self._reflowSlideGrid(gx0, gy0, max(60.0, box_x - p_gap - gx0), gh)
            elif norm_anchor == "bottom":
                if columns is not None:
                    ncols = int(columns)
                else:
                    ncols = 1
                    for cand_c in range(min(n_items, 8), 0, -1):
                        if measure_cols(cand_c)[1] <= gw:
                            ncols = cand_c
                            break
                _, leg_w, leg_h = measure_cols(ncols)
                box_x = gx0 + max(0.0, (gw - leg_w) / 2.0)
                x = box_x + _LEGEND_PAD_LEFT * m_scale
                y = max(gy0 + 40.0, gy1 - leg_h)
                self._reflowSlideGrid(gx0, gy0, gw, max(40.0, y - p_gap - gy0))
            else:  # "top"
                if columns is not None:
                    ncols = int(columns)
                else:
                    ncols = 1
                    for cand_c in range(min(n_items, 8), 0, -1):
                        if measure_cols(cand_c)[1] <= gw:
                            ncols = cand_c
                            break
                _, leg_w, leg_h = measure_cols(ncols)
                box_x = gx0 + max(0.0, (gw - leg_w) / 2.0)
                x = box_x + _LEGEND_PAD_LEFT * m_scale
                y = gy0
                new_gy0 = min(gy1 - 40.0, gy0 + leg_h + p_gap)
                self._reflowSlideGrid(gx0, new_gy0, gw, max(40.0, gy1 - new_gy0))
        elif norm_anchor == "right":
            avail_h = max(float(self.height) - grid_top - outer_p, 1.2 * t_size)
            if columns is not None:
                ncols = int(columns)
            else:
                ncols = 1
                while ncols < min(3, n_items) and measure_cols(ncols)[2] > avail_h:
                    ncols += 1
            _, leg_w, leg_h = measure_cols(ncols)
            box_x = float(self.width) - outer_p + p_gap
            x = box_x + _LEGEND_PAD_LEFT * m_scale
            grid_h_span = max(float(self.height) - grid_top - outer_p, leg_h)
            if leg_h <= grid_h_span:
                y = grid_top + max(0.0, (grid_h_span - leg_h) / 2.0)
            else:
                y = max(outer_p, float(self.height) - outer_p - leg_h)
            new_w = round(box_x + leg_w + outer_p, 2)
            self._fig_extra_w += max(0.0, new_w - float(self.width))
            self.width = new_w
            req_h = round(y + leg_h + outer_p, 2)
            if req_h > float(self.height):
                self._fig_extra_h += req_h - float(self.height)
                self.height = req_h
        elif norm_anchor == "bottom":
            avail_w = max(float(self.width) - 2.0 * outer_p, 80.0)
            if columns is not None:
                ncols = int(columns)
            else:
                ncols = 1
                for cand_c in range(min(n_items, 8), 0, -1):
                    if measure_cols(cand_c)[1] <= avail_w:
                        ncols = cand_c
                        break
            _, leg_w, leg_h = measure_cols(ncols)
            box_x = max(outer_p, (float(self.width) - leg_w) / 2.0)
            x = box_x + _LEGEND_PAD_LEFT * m_scale
            y = float(self.height) - outer_p + p_gap
            req_w = round(box_x + leg_w + outer_p, 2)
            if req_w > float(self.width):
                self._fig_extra_w += req_w - float(self.width)
                self.width = req_w
            new_h = round(y + leg_h + outer_p, 2)
            self._fig_extra_h += max(0.0, new_h - float(self.height))
            self.height = new_h
        else:  # "top"
            avail_w = max(float(self.width) - 2.0 * outer_p, 80.0)
            if columns is not None:
                ncols = int(columns)
            else:
                ncols = 1
                for cand_c in range(min(n_items, 8), 0, -1):
                    if measure_cols(cand_c)[1] <= avail_w:
                        ncols = cand_c
                        break
            _, leg_w, leg_h = measure_cols(ncols)
            box_x = max(outer_p, (float(self.width) - leg_w) / 2.0)
            x = box_x + _LEGEND_PAD_LEFT * m_scale
            y = grid_top
            dy = leg_h + p_gap
            self._fig_top_shift_y += dy
            req_w = round(box_x + leg_w + outer_p, 2)
            if req_w > float(self.width):
                self._fig_extra_w += req_w - float(self.width)
                self.width = req_w
            self._syncSubplotGrowth()

        self._drawLegendBox(
            unique_items,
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
            id_key="fleg_id",
            txt_attr="data-sf-fleg-txt",
            sw_attr="data-sf-fleg-sw",
            hits_out=self._fig_legend_hits,
        )

    def _refBook(self) -> RefBook:
        """Return the active numbering/reference registry for this figure or its parent deck."""
        deck = getattr(self, "_deck", None)
        if deck is not None:
            return deck._refs
        if not hasattr(self, "_refs"):
            self._refs = RefBook(False)
        return self._refs

    def _slideIndex(self) -> int | None:
        """Return this slide's 0-based index in its parent deck, or ``None`` if standalone."""
        deck = getattr(self, "_deck", None)
        if deck is not None:
            return deck._indexOfSlide(self)
        return None

    def _captionStyle(self) -> tuple[float, Color]:
        """Return ``(font_size, color)`` used for panel captions on this figure."""
        slide_st = getattr(self, "slide_style", None)
        if slide_st is not None:
            return float(0.75 * slide_st.body_size), slide_st.muted_color
        return float(0.85 * self.style.label_size), self.style.ink_color

    def _allocateItemCaption(
        self,
        kind: Literal["figure", "table", "equation"],
        caption: str | None,
        label: str | None,
        numbered: bool | None,
    ) -> tuple[str | None, str | None]:
        """Allocate an optional ``Figure N:`` / ``Table N:`` prefix and return ``(prefix, caption)``."""
        _, prefix, _ = self._refBook().allocate(
            kind,
            caption,
            label=label,
            numbered=numbered,
            slide_index=self._slideIndex(),
        )
        return prefix, caption

    def _claimCellsWithCaption(
        self,
        row: int,
        col: int,
        rowspan: int,
        colspan: int,
        caption: str | None,
        label: str | None,
        numbered: bool | None,
        kind: Literal["figure", "table"] = "figure",
    ) -> tuple[float, float, float, float, list[tuple[int, int]]]:
        """Claim grid cell(s), reserve space for a bottom caption when requested, and return inner box."""
        x, y, w, h, cells = self._claimCells(row, col, rowspan, colspan)
        prefix, body = self._allocateItemCaption(kind, caption, label, numbered)
        if not prefix and not body:
            self._pending_caption = None
            self._pending_cell_box = (float(x), float(y), float(w), float(h))
            return x, y, w, h, cells
        csize, ccol = self._captionStyle()
        font = self.default_font or DEFAULT_FONT
        self.used_fonts.add(font)
        full = f"{prefix} {body}".strip() if (prefix and body) else (prefix or body or "")
        lines = (
            _wrap_text_math_aware(full, csize, max(w, 30.0), font, False)
            if has_math_tokens(full)
            else _wrap_cell(full, max(w, 30.0), csize, font, False)
        )
        gap = 0.45 * csize
        cap_h = len(lines) * 1.25 * csize + gap
        box_h = max(h - cap_h, 20.0)
        self._pending_caption = (lines, prefix, body, csize, ccol, font, gap)
        self._pending_cell_box = (float(x), float(y), float(w), float(box_h))
        return x, y, w, box_h, cells

    def ref(self, label: str) -> str:
        """Return resolved reference text (e.g. ``'Figure 1'``) or a forward ``'{ref:label}'`` token."""
        return self._refBook().ref_token_or_text(label)

    def subplot(self, row: int = 0, col: int = 0, rowspan: int = 1, colspan: int = 1, *, x_range: Point | Literal["auto"] | None = "auto", y_range: Point | Literal["auto"] | None = "auto", origin: Point | Literal["auto"] | None = "auto", margins: Point | Literal["auto"] | None = "auto", style: PlotStyle | None = None, font: FontInput | None = None, extra_margins: Sequence[Number] = (0, 0, 0, 0), xformat: Any = None, yformat: Any = None, xscale: AxisScale = "linear", yscale: AxisScale = "linear", xbase: Number = 10, ybase: Number = 10, tooltips: bool | None = None, caption: str | None = None, label: str | None = None, numbered: bool | None = None) -> Plot:
        """Create a :class:`Plot` occupying the given grid cell(s) and return it.

        ``row``/``col`` are zero-based. ``origin``/``margins`` are in the
        subplot's local coordinates (see :class:`Plot`). ``xscale``/``yscale``
        select ``"linear"`` or ``"log"`` scaling. ``caption`` draws a centered
        caption strip beneath the plot; ``label`` registers it for
        ``{ref:label}`` cross-references; ``numbered`` controls automatic
        ``Figure N:`` numbering.
        """
        x, y, w, h, cells = self._claimCellsWithCaption(row, col, rowspan, colspan, caption, label, numbered, "figure")
        use_tips = getattr(self, "tooltips", True) if tooltips is None else tooltips
        sub_style = style if style is not None else self.style
        sub_font = resolve_font(font) if font is not None else (sub_style.font if sub_style.font is not None else self.default_font)
        plot = Plot(h, w, None, None, x_range, y_range, style=sub_style, font=sub_font, extra_margins=extra_margins, xformat=xformat, yformat=yformat, xscale=xscale, yscale=yscale, xbase=xbase, ybase=ybase, tooltips=use_tips, executables=self.executables)
        plot.arrow_style = self.arrow_style
        plot._setLayout(origin, margins)  # re-run now that the figure's font is set
        self._attachPanel(plot, x, y, cells)
        return plot

    def subflow(self, row: int = 0, col: int = 0, rowspan: int = 1, colspan: int = 1, *, style: FlowStyle | None = None, font: FontInput | None = None, background: Color | None = None, solver: FlowSolver = "fast", caption: str | None = None, label: str | None = None, numbered: bool | None = None) -> Flow:
        """Create a :class:`Flow` occupying the given grid cell(s) and return it.

        ``row``/``col`` are zero-based. The returned :class:`Flow` is sized to
        the cell's ``(height, width)`` (minus any ``caption`` strip), inherits
        font, arrow-style and executable defaults from this figure, and uses
        local cell coordinates. Pass ``solver="milp"`` to optimize the subflow's
        routing and labels with the optional HiGHS MILP backend.
        """
        x, y, w, h, cells = self._claimCellsWithCaption(row, col, rowspan, colspan, caption, label, numbered, "figure")
        sub_font = resolve_font(font) if font is not None else ((style.font if style is not None else None) or self.default_font)
        flow = Flow(h, w, style=style, font=sub_font, background=background, solver=solver, executables=self.executables)
        if style is None or style.arrow_style is None:
            flow.arrow_style = self.arrow_style
        self._attachPanel(flow, x, y, cells)
        return flow

    def subcanvas(self, row: int = 0, col: int = 0, rowspan: int = 1, colspan: int = 1, *, font: FontInput | None = None, background: Color | None = None, caption: str | None = None, label: str | None = None, numbered: bool | None = None) -> Canvas:
        """Create a plain :class:`Canvas` occupying the given grid cell(s) and return it.

        ``row``/``col`` are zero-based. The returned :class:`Canvas` is sized to
        the cell's ``(height, width)`` (minus any ``caption`` strip) and inherits
        font, arrow-style and executable defaults from this figure.
        """
        x, y, w, h, cells = self._claimCellsWithCaption(row, col, rowspan, colspan, caption, label, numbered, "figure")
        sub_font = resolve_font(font) if font is not None else self.default_font
        canvas = Canvas(h, w, background=background, font=sub_font, executables=self.executables)
        canvas.arrow_style = self.arrow_style
        self._attachPanel(canvas, x, y, cells)
        return canvas

    def placeCanvas(self, canvas: Canvas, row: int = 0, col: int = 0, rowspan: int = 1, colspan: int = 1, *, fit: bool = True, caption: str | None = None, label: str | None = None, numbered: bool | None = None) -> Canvas:
        """Place an existing :class:`Canvas` (``Plot``, ``Flow``, ``Figure`` ...) into grid cell(s).

        When ``fit=True`` (default), ``canvas`` is scaled uniformly to fit
        inside the cell while preserving its aspect ratio, and centered within
        the cell. When ``fit=False``, ``canvas`` is centered at its native size.
        ``caption`` / ``label`` / ``numbered`` attach an optional figure caption
        and cross-reference label. Returns ``canvas``.
        """
        if not isinstance(canvas, Canvas):
            raise TypeError("placeCanvas expects a Canvas instance (Canvas, Plot, Flow, Figure, ...)")
        if canvas is self:
            raise ValueError("cannot place a figure inside itself")
        x, y, w, h, cells = self._claimCellsWithCaption(row, col, rowspan, colspan, caption, label, numbered, "figure")
        scale = min(w / canvas.width, h / canvas.height) if fit else 1.0
        ox = x + (w - canvas.width * scale) / 2
        oy = y + (h - canvas.height * scale) / 2
        self._attachPanel(canvas, ox, oy, cells, scale=scale, fit_cell=fit)
        return canvas

    def subplots(self, *, x_range: Point | Literal["auto"] | None = "auto", y_range: Point | Literal["auto"] | None = "auto", xscale: AxisScale = "linear", yscale: AxisScale = "linear", xbase: Number = 10, ybase: Number = 10, style: PlotStyle | None = None) -> list[list[Plot]]:
        """Fill an empty grid and return a nested list ``axes[row][col]``."""
        return [[self.subplot(r, c, x_range=x_range, y_range=y_range, xscale=xscale, yscale=yscale, xbase=xbase, ybase=ybase, style=style) for c in range(self.cols)] for r in range(self.rows)]

    @property
    def plots(self) -> list[Plot]:
        """All :class:`Plot` subplots in creation order."""
        return [slot.plot for slot in self._slots if isinstance(slot.plot, Plot)]

    def _slotOf(self, plot: Canvas) -> _SubplotSlot:
        """Find a panel slot by identity, raising KeyError for foreign canvases."""
        for slot in self._slots:
            if slot.plot is plot:
                return slot
        raise KeyError("plot is not a subplot of this figure")

    def mapToFigure(self, plot: Canvas, x: Number, y: Number, data: bool = True) -> Point:
        """Convert a point of a child panel (``Plot``, ``Flow`` or ``Canvas``) to figure coordinates.

        When ``plot`` is a :class:`Plot` and ``data=True`` (default), ``(x, y)``
        are data coordinates; otherwise they are the panel's local canvas
        coordinates. A canvas belonging to another figure raises ``KeyError``.
        """
        self._harmonizePlotMargins()
        self._syncSubplotGrowth()
        slot = self._slotOf(plot)
        if data and isinstance(plot, Plot):
            (x, y) = plot.mapToCanvas(x, y)
        if isinstance(plot, (Plot, Flow)):
            x = float(x) + float(plot._left_shift_x)
            y = float(y) + float(plot._top_shift_y)
        return (slot.x + x * slot.scale, slot.y + y * slot.scale)

    def _renderParts(self) -> tuple[list[str], list[str], set[str]]:
        """Collect definitions, drawing markup and used fonts for final serialization."""
        self._harmonizePlotMargins()
        self._syncSubplotGrowth()
        bg = [f'<rect width="{self.width}" height="{self.height}" fill="{self.background}" stroke="none"/>'] if self.background and self.background != "none" else []
        defs, body_items, fonts = list(self.defs), [], set(self.used_fonts)
        separator = '\n<!--svgflow:defs-end-->\n'
        has_fig_leg = bool(self._fig_legend_hits)
        for item in self.contents:
            if not isinstance(item, _SubplotSlot):
                body_items.append(item)
                continue
            if item.caption_spec is not None:
                lines, prefix, body, csize, ccol, cfont, gap = item.caption_spec
                if hasattr(self, "slide_style") or item.fit_cell:
                    cap_cx = item.cell_x + item.cell_w / 2.0
                    tight_flow = (
                        hasattr(self, "slide_style")
                        and isinstance(item.plot, Flow)
                        and getattr(item.plot, "_tight_in_slide", False)
                        and getattr(item.plot, "_used_auto_layout", False)
                    )
                    sole_in_row = tight_flow and sum(
                        1 for sl in self._slots if sl.row == item.row and sl.rowspan == item.rowspan and sl.caption_spec is not None
                    ) == 1
                    if sole_in_row:
                        cap_y = min(
                            item.cell_y + item.cell_h + gap,
                            item.y + float(item.plot.height) * item.scale + gap + 2.0,
                        )
                    else:
                        cap_y = item.cell_y + item.cell_h + gap
                else:
                    eff_w = max(float(item.plot.width) * item.scale, item.cell_w)
                    eff_h = max(float(item.plot.height) * item.scale, item.cell_h)
                    cap_cx = item.x - item.offset_x + eff_w / 2.0
                    cap_y = item.y - item.offset_y + eff_h + gap
                body_items.extend(_svg_caption_lines(lines, prefix, body, cap_cx, cap_y, csize, ccol, cfont))
            sub_defs, sub_contents, sub_fonts = item.plot._renderParts()
            block = '\n'.join(sub_defs) + separator + '\n'.join(sub_contents)
            block = uniquify_svg_ids(block, f'sp{item.index}')
            sub_defs_txt, sub_contents_txt = block.split(separator)
            if has_fig_leg and self._fig_legend_sid_map:
                def _tag_fig_sid(m: re.Match[str]) -> str:
                    """Append shared figure-level series ID attribute ``data-sf-fs`` onto subplot elements."""
                    lsid = int(m.group(1))
                    fid = self._fig_legend_sid_map.get((item.index, lsid))
                    return f'{m.group(0)} data-sf-fs="{fid}"' if fid is not None else m.group(0)
                sub_contents_txt = re.sub(r'data-sf-s="(\d+)"', _tag_fig_sid, sub_contents_txt)
            if sub_defs_txt:
                defs.append(sub_defs_txt)
            transform = (
                f'translate({item.x:.2f} {item.y:.2f})'
                if abs(item.scale - 1.0) < 1e-9
                else f'translate({item.x:.2f} {item.y:.2f}) scale({item.scale:.4f})'
            )
            body_items.append(f'<g transform="{transform}">\n{sub_contents_txt}\n</g>')
            fonts |= sub_fonts
        if has_fig_leg:
            fleg_rects = [
                f'<rect class="sf-leg-hit" data-sf-fleg="{fid}" x="{lx:.2f}" y="{ly:.2f}" width="{lw:.2f}" height="{lh:.2f}" rx="4" fill="#64748b" fill-opacity="0" stroke="none"><title>Click to toggle series \u00b7 Double-click or Alt-click to solo</title></rect>'
                for (lx, ly, lw, lh, fid) in self._fig_legend_hits
            ]
            contents = bg + ['<g class="sf-fig-scope">', *body_items, *fleg_rects, '</g>']
        else:
            contents = bg + body_items
        contents = self._resolveSvgRefs(contents)
        return defs, contents, fonts

    def _resolveSvgRefs(self, contents: list[str]) -> list[str]:
        """Resolve ``{ref:label}`` and ``{cite:key}`` placeholders in serialized SVG fragments."""
        book = self._refBook()
        slide_idx = self._slideIndex()
        cite_strict = getattr(self, "_deck", None) is not None or bool(book.bibliography)
        tips_on = bool(getattr(self, "tooltips", True))
        tag_or_ref = re.compile(r"(<[^>]*>)|\{ref:([A-Za-z0-9_.:-]+)\}|\{cite:([A-Za-z0-9_.,:\s-]+)\}")

        def attr_fmt(entry: RefEntry) -> str:
            """Format a cross-reference safely inside an XML attribute value."""
            return xml_escape(entry.display, {'"': "&quot;"})

        def cite_attr_fmt(entries: list[BibEntry]) -> str:
            """Format a bracketed citation safely inside an XML attribute value."""
            txt = "[" + ", ".join(str(e.number) for e in entries) + "]"
            return xml_escape(txt, {'"': "&quot;"})

        in_fo = False

        def cite_fmt_for(span_tag: str) -> Any:
            """Build an SVG or XHTML citation bracket formatter using ``span_tag``."""
            def _fmt(entries: list[BibEntry]) -> str:
                """Format ``entries`` as clickable ``[1, 2]`` spans with hover tooltips."""
                parts: list[str] = []
                for e in entries:
                    num_txt = xml_escape(str(e.number))
                    can_jump = e.slide_index is not None and e.slide_index != slide_idx
                    goto_attr = f' data-sf-goto="{e.slide_index}"' if can_jump else ""
                    cls = "sf-ref sf-cite" if can_jump else "sf-cite"
                    if tips_on:
                        t_attrs = _tooltip_attrs(e.tooltip_text, header=f"Reference [{e.number}]", cls=cls)
                        parts.append(f"<{span_tag}{goto_attr}{t_attrs}>{num_txt}</{span_tag}>")
                    elif can_jump:
                        parts.append(f'<{span_tag} class="{cls}"{goto_attr}>{num_txt}</{span_tag}>')
                    else:
                        parts.append(num_txt)
                return "[" + ", ".join(parts) + "]"
            return _fmt

        def sub_chunk(match: re.Match[str]) -> str:
            """Replace ``{ref:...}`` or ``{cite:...}`` inside an XML tag or in text content."""
            nonlocal in_fo
            tag = match.group(1)
            if tag is not None:
                if tag.startswith("<foreignObject"):
                    in_fo = True
                elif tag.startswith("</foreignObject"):
                    in_fo = False
                out_tag = book.resolve_string(tag, strict=True, formatter=attr_fmt) if "{ref:" in tag else tag
                if "{cite:" in out_tag:
                    out_tag = book.resolve_citations(out_tag, strict=cite_strict, formatter=cite_attr_fmt)
                return out_tag
            span_tag = "span" if in_fo else "tspan"
            ref_key = match.group(2)
            if ref_key is not None:
                entry = book.labels.get(ref_key)
                if entry is None:
                    raise KeyError(f"unknown reference label {ref_key!r}")
                disp = xml_escape(entry.display)
                if entry.slide_index is not None and entry.slide_index != slide_idx:
                    return f'<{span_tag} class="sf-ref" data-sf-goto="{entry.slide_index}">{disp}</{span_tag}>'
                return disp
            return book.resolve_citations(match.group(0), strict=cite_strict, formatter=cite_fmt_for(span_tag))

        out: list[str] = []
        for frag in contents:
            in_fo = False
            has_tok = ("{ref:" in frag) or ("{cite:" in frag)
            out.append(tag_or_ref.sub(sub_chunk, frag) if has_tok else frag)
        return out
