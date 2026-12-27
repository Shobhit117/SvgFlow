"""Statistical, financial, and 2D scientific chart methods for :class:`~svgflow.Plot`."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Iterable, Literal, Sequence
from xml.sax.saxutils import escape as xml_escape
import numpy as np

from ._palettes import (
    COLORMAPS,
    PALETTES,
    Color,
    ColormapName,
    Number,
    Point,
    TooltipSpec,
    _parse_rgb_stop,
    _resolve_colormap,
    _sample_colormap,
)
from ._scientific_plots import (
    auto_contour_levels,
    gaussian_kde_1d,
    marching_squares_bands,
    marching_squares_lines,
)
from .canvas import _apply_tick_format, _format_tooltip_number, _measure_text_width, _tooltip_attrs
from .katex_bundle import has_math_tokens
from .text_metrics import get_font, is_bold, is_italic, text_width

if TYPE_CHECKING:
    from .plot import Plot


def addBoxPlot(self, data: Sequence[Sequence[Number] | dict[str, Any]], positions: Sequence[Number] | None = None, *, box_width: Number | Literal["auto"] = "auto", color: Color | Sequence[Color] | None = None, border: Color = "#1e293b", thickness: Number = 1.5, opacity: Number = 0.78, median_color: Color | None = None, whisker_scale: Number = 1.5, cap_width: Number | None = None, show_outliers: bool = True, show_means: bool = False, labels: Sequence[str] | None = None, x_rotation: Number | Literal["auto"] = "auto", grid: bool = False, label: str | None = None, tooltip: TooltipSpec = None) -> None:
    """Draw box-and-whisker distributions at ``positions`` along the x axis (``box_width='auto'`` by default)."""
    data_list = [dict(d) if isinstance(d, dict) else list(d) for d in data]
    n = len(data_list)
    if n == 0:
        return
    tip_spec = self._materializeTooltipSeq(tooltip)
    if positions is None:
        if self._auto_x:
            pos_list = [float(i + 1) for i in range(n)]
        elif self._x <= 0 and abs(self.x_ - n) < 1e-9:
            pos_list = [i + 0.5 for i in range(n)]
        elif self._x > 0:
            pos_list = [float(i + 1) for i in range(n)]
        else:
            pos_list = [float(i) for i in range(n)]
    else:
        pos_list = [float(p) for p in positions]

    # Precompute box stats so auto y_range accounts for whiskers, means, and outliers.
    stats_list: list[tuple[float, float, float, float, float, list[float], float | None]] = []
    y_ext: list[float] = []
    for item in data_list:
        if isinstance(item, dict):
            q1 = float(item['q1'])
            med = float(item['median'])
            q3 = float(item['q3'])
            wlo = float(item.get('whislo', item.get('whisker_low', q1)))
            whi = float(item.get('whishi', item.get('whisker_high', q3)))
            fliers = [float(v) for v in item.get('fliers', item.get('outliers', ()))]
            mean_val = float(item['mean']) if 'mean' in item and item['mean'] is not None else None
        else:
            arr = np.asarray(list(item), dtype=float)
            if arr.size == 0:
                raise ValueError("each sample in addBoxPlot must contain at least one value")
            q1, med, q3 = (float(v) for v in np.percentile(arr, [25, 50, 75]))
            iqr = q3 - q1
            lo_fence = q1 - whisker_scale * iqr
            hi_fence = q3 + whisker_scale * iqr
            inside = arr[(arr >= lo_fence) & (arr <= hi_fence)]
            wlo = float(np.min(inside)) if inside.size else q1
            whi = float(np.max(inside)) if inside.size else q3
            fliers = [float(v) for v in arr[(arr < lo_fence) | (arr > hi_fence)]]
            mean_val = float(np.mean(arr))
        stats_list.append((q1, med, q3, wlo, whi, fliers, mean_val))
        y_ext.extend((q1, med, q3, wlo, whi))
        if show_means and mean_val is not None:
            y_ext.append(mean_val)
        if show_outliers and fliers:
            y_ext.extend(fliers)

    ux = sorted({round(p, 9) for p in pos_list if np.isfinite(p)})
    if len(ux) >= 2:
        step_x = min((b - a for a, b in zip(ux[:-1], ux[1:]) if b - a > 1e-8), default=1.0)
        xb: tuple[float, float, bool] | None = (ux[0] - 0.6 * step_x, ux[-1] + 0.6 * step_x, True)
    elif len(ux) == 1:
        xb = (ux[0] - 0.6, ux[0] + 0.6, True)
    else:
        xb = None
    fin_y = [v for v in y_ext if np.isfinite(v)]
    yb = (min(fin_y), max(fin_y), False, False) if fin_y else None
    labels_arg = list(labels) if labels is not None else None

    if self._beginPlotOp(
        "addBoxPlot",
        (data_list, pos_list),
        {
            "box_width": box_width,
            "color": color,
            "border": border,
            "thickness": thickness,
            "opacity": opacity,
            "median_color": median_color,
            "whisker_scale": whisker_scale,
            "cap_width": cap_width,
            "show_outliers": show_outliers,
            "show_means": show_means,
            "labels": labels_arg,
            "x_rotation": x_rotation,
            "grid": grid,
            "label": label,
            "tooltip": tip_spec,
        },
        x_bounds=xb,
        y_bounds=yb,
    ):
        return
    self._internal_depth += 1
    try:
        is_auto_bw = self._isAutoSizeSpec(box_width)
        eff_bw = self._resolveAutoBarWidth(pos_list, frac=0.52, max_px=54.0, min_px=5.0) if is_auto_bw else float(box_width)  # type: ignore[arg-type]

        if color is None:
            base_color = self.nextColor()
            box_colors = [base_color] * n
        elif isinstance(color, str):
            if color == "cycle":
                box_colors = [self.nextColor() for _ in range(n)]
            else:
                box_colors = [color] * n
        else:
            palette_seq = list(color)
            if not palette_seq:
                raise ValueError("color sequence for addBoxPlot must not be empty")
            box_colors = [palette_seq[i % len(palette_seq)] for i in range(n)]

        ticks_drawn = False
        if labels_arg is not None and self._canAdjustAutoLayout():
            self.addTicksX(list(zip(pos_list, labels_arg)), rotation=x_rotation, grid=grid)
            ticks_drawn = True

        cap_w = eff_bw * 0.5 if cap_width is None else float(cap_width)
        med_col = border if median_color is None else median_color
        tips_active = tip_spec is not False and (tip_spec is not None or self.tooltips)
        sid = self._nextSeriesId()
        before_all_boxes = len(self.contents)

        for i, ((q1, med, q3, wlo, whi, fliers, mean_val), x_pos) in enumerate(zip(stats_list, pos_list)):
            b_color = box_colors[i]
            has_lbl = labels_arg is not None and i < len(labels_arg)
            box_name = str(labels_arg[i]) if has_lbl else self._formatAxisValue("x", x_pos)
            default_hdr = f"{label} \u00b7 {box_name}" if (label and has_lbl) else (box_name if has_lbl else (label or f"x = {box_name}"))
            summary_lines = [
                f"median: {_format_tooltip_number(med)}",
                f"Q1 \u2013 Q3: {_format_tooltip_number(q1)} \u2013 {_format_tooltip_number(q3)}",
                f"whiskers: {_format_tooltip_number(wlo)} \u2013 {_format_tooltip_number(whi)}",
            ]
            if mean_val is not None and show_means:
                summary_lines.append(f"mean: {_format_tooltip_number(mean_val)}")
            stats_info = {
                "i": i,
                "x": x_pos,
                "label": box_name,
                "series": label or "",
                "q1": q1,
                "median": med,
                "q3": q3,
                "iqr": q3 - q1,
                "whislo": wlo,
                "whishi": whi,
                "mean": mean_val,
                "outliers": len(fliers),
            }
            box_hdr, box_body = self._resolveItemTooltip(tip_spec, i, stats_info, default_hdr, "\n".join(summary_lines))

            (cx, y_q1) = self.mapToCanvas(x_pos, q1)
            (_, y_q3) = self.mapToCanvas(x_pos, q3)
            (_, y_med) = self.mapToCanvas(x_pos, med)
            (_, y_wlo) = self.mapToCanvas(x_pos, wlo)
            (_, y_whi) = self.mapToCanvas(x_pos, whi)

            before_box = len(self.contents)
            self.addLine(cx, y_q1, cx, y_wlo, color=border, thickness=thickness)
            self.addLine(cx, y_q3, cx, y_whi, color=border, thickness=thickness)
            if cap_w > 0:
                self.addLine(cx - cap_w / 2, y_wlo, cx + cap_w / 2, y_wlo, color=border, thickness=thickness)
                self.addLine(cx - cap_w / 2, y_whi, cx + cap_w / 2, y_whi, color=border, thickness=thickness)

            top = min(y_q1, y_q3)
            box_h = max(abs(y_q1 - y_q3), 1.0)
            self.addRectangle(height=box_h, width=eff_bw, x=cx - eff_bw / 2, y=top, color=b_color, border=border, thickness=thickness, opacity=opacity, corner_radius=2)
            self._recordObstacleRect(cx - eff_bw / 2, top, cx + eff_bw / 2, top + box_h)
            self._recordObstacleSeg(cx, y_wlo, cx, y_whi, float(thickness) / 2.0)
            self.addLine(cx - eff_bw / 2, y_med, cx + eff_bw / 2, y_med, color=med_col, thickness=round(thickness * 1.4, 2))
            self._tagLast(box_body, header=box_hdr, color=b_color, count=len(self.contents) - before_box)

            if show_means and mean_val is not None:
                (_, y_mean) = self.mapToCanvas(x_pos, mean_val)
                self.addCircle(cx, y_mean, 3.5, color="white", border=border, thickness=thickness)
                if tips_active:
                    m_hdr = f"{box_name} (mean)" if has_lbl else (f"{label} (mean)" if label else "mean")
                    self._tagLast(f"x: {box_name}\nmean: {_format_tooltip_number(mean_val)}", header=m_hdr, color=b_color)

            if show_outliers and fliers:
                out_border = b_color if border == "none" else border
                o_hdr = f"{box_name} (outlier)" if has_lbl else (f"{label} (outlier)" if label else "outlier")
                for out_v in fliers:
                    (_, y_out) = self.mapToCanvas(x_pos, out_v)
                    self.addCircle(cx, y_out, 3.5, color="none", border=out_border, thickness=max(1.0, round(thickness * 0.85, 2)), opacity=0.85)
                    if tips_active:
                        self._tagLast(f"x: {box_name}\ny: {_format_tooltip_number(out_v)}", header=o_hdr, color=b_color)

        self._tagAttrLast(f' data-sf-s="{sid}"', count=len(self.contents) - before_all_boxes)

        if labels_arg is not None and not ticks_drawn:
            self.addTicksX(list(zip(pos_list, labels_arg)), rotation=x_rotation, grid=grid)

        if label is not None:
            self.legend_items.append((label, {'type': 'bar', 'marker_type': 'square', 'marker_scale': 1, 'color': box_colors[0], 'sid': sid}))
    finally:
        self._internal_depth -= 1
        self._endPlotOp()

def addGantt(self, tasks: Iterable[tuple[Any, ...] | dict[str, Any]], *, bar_height: Number | Literal["auto"] = "auto", color: Color | Sequence[Color] | None = None, opacity: Number = 0.9, border: Color = "none", thickness: Number = 1, corner_radius: Number = 4, show_labels: bool = True, text_color: Color | None = None, text_size: Number | None = None, grid: bool = True, show_durations: bool = False, label: str | None = None, tooltip: TooltipSpec = None) -> None:
    """Draw a horizontal Gantt chart from task intervals (``bar_height='auto'`` by default)."""
    tip_spec = self._materializeTooltipSeq(tooltip)
    tasks_list = [dict(t) if isinstance(t, dict) else tuple(t) for t in tasks]
    parsed: list[dict[str, Any]] = []
    unique_names: list[str] = []
    for item in tasks_list:
        if isinstance(item, dict):
            name = str(item.get('task', item.get('name', item.get('label', ''))))
            start = float(item['start'])
            end = float(item['end']) if 'end' in item else start + float(item['duration'])
            item_color = item.get('color')
            progress = item.get('progress')
            row = item.get('row', item.get('y'))
            note = item.get('text')
        else:
            seq = tuple(item)
            if len(seq) < 3:
                raise ValueError("each Gantt task tuple must have at least (name, start, end)")
            name = str(seq[0])
            start = float(seq[1])
            end = float(seq[2])
            item_color = seq[3] if len(seq) >= 4 else None
            progress = seq[4] if len(seq) >= 5 else None
            row = None
            note = None
        if name not in unique_names:
            unique_names.append(name)
        parsed.append({
            'name': name,
            'start': start,
            'end': end,
            'color': item_color,
            'progress': float(progress) if progress is not None else None,
            'row': float(row) if row is not None else None,
            'text': note,
        })

    if not parsed:
        return

    m = len(unique_names)
    x_vals = [v for e in parsed for v in (e['start'], e['end']) if np.isfinite(v)]
    custom_rows = [e['row'] for e in parsed if e['row'] is not None and np.isfinite(e['row'])]
    xb = (min(x_vals), max(x_vals), False) if x_vals else None
    if custom_rows and len(custom_rows) == len(parsed):
        yb: tuple[float, float, bool, bool] = (min(custom_rows) - 0.6, max(custom_rows) + 0.6, False, True)
    else:
        yb = (0.0, float(m), False, True)

    if self._beginPlotOp(
        "addGantt",
        (tasks_list,),
        {
            "bar_height": bar_height,
            "color": color,
            "opacity": opacity,
            "border": border,
            "thickness": thickness,
            "corner_radius": corner_radius,
            "show_labels": show_labels,
            "text_color": text_color,
            "text_size": text_size,
            "grid": grid,
            "show_durations": show_durations,
            "label": label,
            "tooltip": tip_spec,
        },
        x_bounds=xb,
        y_bounds=yb,
    ):
        return
    self._internal_depth += 1
    try:
        if self._y == 0 and abs(self.y_ - m) < 1e-9:
            name_to_y = {name: m - 0.5 - idx for idx, name in enumerate(unique_names)}
        else:
            name_to_y = {name: float(m - 1 - idx) for idx, name in enumerate(unique_names)}

        if color is None:
            default_color = self.nextColor()
            row_colors = {name: default_color for name in unique_names}
        elif isinstance(color, str):
            if color == "cycle":
                row_colors = {name: self.nextColor() for name in unique_names}
            else:
                row_colors = {name: color for name in unique_names}
        else:
            palette_seq = list(color)
            if not palette_seq:
                raise ValueError("color sequence for addGantt must not be empty")
            row_colors = {name: palette_seq[idx % len(palette_seq)] for idx, name in enumerate(unique_names)}

        text_color = self.style.ink_color if text_color is None else text_color
        if show_labels:
            y_ticks = [(name_to_y[name], name) for name in reversed(unique_names)]
            self.addTicksY(y_ticks, color=text_color, text_size=text_size, grid=grid)

        is_auto_bh = self._isAutoSizeSpec(bar_height)
        if is_auto_bh:
            ys_u = sorted({round(float(e['row'] if e['row'] is not None else name_to_y[e['name']]), 8) for e in parsed})
            plot_h = max(20.0, abs(float(self.O_y) - float(self.m_y)))
            if len(ys_u) >= 2:
                min_dy = min((b - a for a, b in zip(ys_u[:-1], ys_u[1:]) if b - a > 1e-8), default=1.0)
                pitch_y = abs(float(self.mapToCanvas(self._x, ys_u[0] + min_dy)[1]) - float(self.mapToCanvas(self._x, ys_u[0])[1]))
            else:
                pitch_y = 0.5 * plot_h
            eff_bh = round(min(34.0, max(6.0, 0.58 * pitch_y)), 2)
        else:
            eff_bh = float(bar_height)  # type: ignore[arg-type]

        annot_size = max(10, round(0.8 * (self.style.tick_size if text_size is None else text_size), 2))
        first_color = None
        sid = self._nextSeriesId()
        before_gantt_bars = len(self.contents)
        for idx, entry in enumerate(parsed):
            y_val = entry['row'] if entry['row'] is not None else name_to_y[entry['name']]
            t_color = entry['color'] if entry['color'] is not None else row_colors[entry['name']]
            if first_color is None:
                first_color = t_color
            start, end = entry['start'], entry['end']
            prog = entry['progress']
            dur = end - start

            if abs(dur) < 1e-9:
                default_lines = [f"milestone: {self._formatAxisValue('x', start)}"]
            else:
                default_lines = [
                    f"range: {self._formatAxisValue('x', start)} \u2013 {self._formatAxisValue('x', end)}",
                    f"duration: {_format_tooltip_number(abs(dur))}",
                ]
            if prog is not None:
                default_lines.append(f"progress: {_format_tooltip_number(max(0.0, min(1.0, prog)) * 100)}%")
            if entry['text'] is not None:
                default_lines.append(f"note: {entry['text']}")

            task_info = {
                "i": idx,
                "name": entry['name'],
                "task": entry['name'],
                "start": start,
                "end": end,
                "duration": dur,
                "progress": prog,
                "text": "" if entry['text'] is None else str(entry['text']),
                "row": y_val,
            }
            t_hdr, t_body = self._resolveItemTooltip(tip_spec, idx, task_info, entry['name'] or label, "\n".join(default_lines))
            bar_tip: bool | tuple[str | None, str | None] = (t_hdr, t_body) if t_body else False

            if abs(dur) < 1e-9:
                (cx, cy) = self.mapToCanvas(start, y_val)
                r = eff_bh * 0.45
                pts = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
                self.addPolygon(pts, color=t_color, border=border if border != "none" else "white", thickness=max(1.0, thickness), opacity=opacity)
                self._recordObstacleCircle(cx, cy, r)
                self._tagLast(t_body, header=t_hdr, color=t_color)
            elif prog is not None:
                prog_clamped = max(0.0, min(1.0, prog))
                self.addHorizontalBar(y_val, end, eff_bh, x_start=start, bar_color=t_color, opacity=round(opacity * 0.35, 3), border=border, thickness=thickness, corner_radius=corner_radius, tooltip=bar_tip)
                if prog_clamped > 0:
                    p_end = start + prog_clamped * (end - start)
                    self.addHorizontalBar(y_val, p_end, eff_bh, x_start=start, bar_color=t_color, opacity=opacity, border="none", corner_radius=corner_radius, tooltip=bar_tip)
            else:
                self.addHorizontalBar(y_val, end, eff_bh, x_start=start, bar_color=t_color, opacity=opacity, border=border, thickness=thickness, corner_radius=corner_radius, tooltip=bar_tip)

            note = entry['text']
            if note is None and show_durations and abs(dur) >= 1e-9:
                abs_dur = abs(dur)
                note = f"{int(round(abs_dur))}" if abs(abs_dur - round(abs_dur)) < 1e-9 else f"{abs_dur:g}"
            if note is not None:
                (x1, cy) = self.mapToCanvas(start, y_val)
                (x2, _) = self.mapToCanvas(end, y_val)
                bar_w = abs(x2 - x1)
                note_w = text_width(str(note), annot_size, self.default_font)
                if bar_w >= note_w + 10:
                    self.addText(str(note), 0.5 * (x1 + x2), cy, color="white", size=annot_size, baseline="middle", anchor="middle", style="bold")
                else:
                    nx = max(x1, x2) + 6
                    self.addText(str(note), nx, cy, color=text_color, size=annot_size, baseline="middle", anchor="start")
                    self._recordObstacleRect(
                        nx,
                        cy - 0.55 * float(annot_size),
                        nx + note_w,
                        cy + 0.55 * float(annot_size),
                    )
                    self._ensureCanvasBounds(x_max=float(nx + note_w))
                self._tagLast(t_body, header=t_hdr, color=t_color)

        self._tagAttrLast(f' data-sf-s="{sid}"', count=len(self.contents) - before_gantt_bars)

        if label is not None and first_color is not None:
            self.legend_items.append((label, {'type': 'bar', 'marker_type': 'square', 'marker_scale': 1, 'color': first_color, 'sid': sid}))
    finally:
        self._internal_depth -= 1
        self._endPlotOp()

def _drawColorbar(
    self,
    stops: Sequence[tuple[int, int, int]],
    vmin: float,
    vmax: float,
    *,
    label: str | None = None,
    bar_width: Number = 14,
    pad: Number = 14,
    reserve_margin: bool = False,
) -> None:
    """Draw a vertical continuous colorbar to the right of the plot area."""
    s = self.style
    bw = float(bar_width)
    bpad = float(pad)
    ticks = self._niceTicks(vmin, vmax, 5)
    if not ticks:
        ticks = [(vmin, _format_tooltip_number(vmin)), (vmax, _format_tooltip_number(vmax))]
    max_lbl_w = max((text_width(lbl, s.tick_size, self.default_font) for _, lbl in ticks), default=0.0)
    lbl_h = self._blockSize(label, s.label_size)[1] if label else 0.0
    lbl_extra = (lbl_h + s.label_pad * s.label_size) if label else 0.0
    extra_right = getattr(self, "_extra_margins", (0, 0, 0, 0))[2]
    needed_right = bpad + bw + 5.0 + s.tick_pad * s.tick_size + max_lbl_w + lbl_extra + s.outer_pad + extra_right
    if reserve_margin:
        if self._canAdjustAutoLayout():
            self._expandAutoLayout(needed_right=needed_right)
        elif needed_right > self.m_x and self.O_x + 40.0 < self.width - needed_right:
            self.m_x = needed_right

    x0 = float(self.width - self.m_x) + bpad
    y_top = min(float(self.m_y), float(self.O_y))
    y_bot = max(float(self.m_y), float(self.O_y))
    bh = max(y_bot - y_top, 10.0)

    cbar_seq = getattr(self, "_cbar_seq", 0)
    self._cbar_seq = cbar_seq + 1
    grad_id = f"sf_cbar_{cbar_seq}"
    n_stops = 11
    stop_pts = [round(i / (n_stops - 1), 4) for i in range(n_stops)]
    stop_cols = [_sample_colormap(stops, p)[0] for p in stop_pts]
    self.defineLinearGradient(grad_id, x1=0, y1=1, x2=0, y2=0, stop_points=stop_pts, stop_colors=stop_cols)

    self.addRectangle(bh, bw, x0, y_top, color=self.getGradient(grad_id), border=s.ink_color, thickness=1.0)

    span = vmax - vmin
    tick_x0 = x0 + bw
    tick_x1 = tick_x0 + 4.5
    txt_x = tick_x1 + s.tick_pad * s.tick_size
    right_ink = txt_x + max_lbl_w
    min_ty = y_top
    max_ty = y_bot
    for tval, tlbl in ticks:
        frac = 0.5 if abs(span) < 1e-12 else (tval - vmin) / span
        if frac < -1e-6 or frac > 1.0 + 1e-6:
            continue
        ty = y_bot - max(0.0, min(1.0, frac)) * bh
        self.addLine(tick_x0, ty, tick_x1, ty, color=s.ink_color, thickness=1.2)
        self.addText(tlbl, txt_x, ty, color=s.ink_color, size=s.tick_size, anchor="start", baseline="middle")
        min_ty = min(min_ty, ty - 0.5 * float(s.tick_size))
        max_ty = max(max_ty, ty + 0.5 * float(s.tick_size))

    if label:
        lx = txt_x + max_lbl_w + s.label_pad * s.label_size + 0.5 * lbl_h
        self.addText(
            label,
            lx,
            y_top + bh / 2.0,
            color=s.ink_color,
            size=s.label_size,
            rotation=-90,
            anchor="middle",
            baseline="middle",
        )
        bx0, by0, bx1, by1 = self._textBounds(label, lx, y_top + bh / 2.0, s.label_size, rotation=-90, anchor="middle", baseline="middle")
        right_ink = max(right_ink, bx1)
        min_ty = min(min_ty, by0)
        max_ty = max(max_ty, by1)
    self._ensureCanvasBounds(x_max=right_ink, y_min=min_ty, y_max=max_ty)

def addHeatmap(
    self,
    data: Any,
    *,
    x_labels: Sequence[Any] | None = None,
    y_labels: Sequence[Any] | None = None,
    x_rotation: Number | Literal["auto"] = "auto",
    x_edges: Sequence[Number] | None = None,
    y_edges: Sequence[Number] | None = None,
    cmap: ColormapName | Sequence[Color] = "viridis",
    vmin: Number | None = None,
    vmax: Number | None = None,
    colorbar: bool = True,
    colorbar_label: str | None = None,
    colorbar_width: Number = 14,
    colorbar_pad: Number = 14,
    annotate: bool | str = False,
    text_color: Color | Literal["auto"] = "auto",
    text_size: Number | None = None,
    cell_border: Color = "none",
    cell_thickness: Number = 0.6,
    nan_color: Color = "none",
    frame: bool = True,
    opacity: Number = 1,
    origin: Literal["upper", "lower"] = "upper",
    tooltip: TooltipSpec = None,
) -> None:
    """Draw a 2D heatmap with an optional continuous colorbar and per-cell hover tooltips.

    ``data`` is a 2D array-like of shape ``(nrows, ncols)``. Cells span
    ``x_edges`` / ``y_edges`` when supplied, or divide the plot's ``x_range``
    and ``y_range`` into ``ncols`` and ``nrows`` equal bands. ``origin="upper"``
    (default) places row ``0`` at the top of the plot; ``"lower"`` places row
    ``0`` at the bottom. Pass ``x_labels`` / ``y_labels`` to draw centered
    category ticks automatically.

    ``cmap`` selects any preset in :data:`COLORMAPS` (``"viridis"``,
    ``"plasma"``, ``"coolwarm"``, ``"rdbu"``, ``"blues"``, ...) or a custom
    sequence of ``>= 2`` colors. When ``colorbar=True`` and ``addHeatmap`` is
    called before drawing axes, right-margin space is reserved automatically.
    ``annotate=True`` (or a format string like ``"{:.1f}"``) prints cell
    values inside each rectangle with automatic contrast text color.
    ``tooltip`` customizes or disables per-cell hover cards (format string
    with ``row``, ``col``, ``x``, ``y``, ``x_label``, ``y_label``, ``value``;
    flat/2D sequence; or ``callable(cell_dict)``).
    """
    if origin not in ("upper", "lower"):
        raise ValueError(f"invalid origin {origin!r}; choose 'upper' or 'lower'")
    arr = np.asarray(data, dtype=float)
    if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] == 0:
        raise ValueError("heatmap data must be a non-empty 2D array")
    nrows, ncols = arr.shape
    x_labels_m = None if x_labels is None else list(x_labels)
    y_labels_m = None if y_labels is None else list(y_labels)
    if x_labels_m is not None and len(x_labels_m) != ncols:
        raise ValueError(f"x_labels length ({len(x_labels_m)}) must match column count ({ncols})")
    if y_labels_m is not None and len(y_labels_m) != nrows:
        raise ValueError(f"y_labels length ({len(y_labels_m)}) must match row count ({nrows})")
    x_edges_m = None if x_edges is None else [float(v) for v in x_edges]
    y_edges_m = None if y_edges is None else [float(v) for v in y_edges]
    if x_edges_m is not None and len(x_edges_m) != ncols + 1:
        raise ValueError("x_edges must have ncols + 1 entries and y_edges must have nrows + 1 entries")
    if y_edges_m is not None and len(y_edges_m) != nrows + 1:
        raise ValueError("x_edges must have ncols + 1 entries and y_edges must have nrows + 1 entries")
    stops = _resolve_colormap(cmap)

    tip_spec = tooltip
    flat_tips: list[Any] | None = None
    if tip_spec is not None and not isinstance(tip_spec, (bool, str, bytes)) and not callable(tip_spec):
        seq = list(tip_spec)
        if seq and isinstance(seq[0], Sequence) and not isinstance(seq[0], (str, bytes)):
            flat_tips = [item for sub in seq for item in sub]
        else:
            flat_tips = seq

    xb = (min(x_edges_m), max(x_edges_m), True) if x_edges_m is not None else None
    yb = (min(y_edges_m), max(y_edges_m), False, True) if y_edges_m is not None else None
    if self._beginPlotOp(
        "addHeatmap",
        (arr,),
        {
            "x_labels": x_labels_m,
            "y_labels": y_labels_m,
            "x_rotation": x_rotation,
            "x_edges": x_edges_m,
            "y_edges": y_edges_m,
            "cmap": cmap,
            "vmin": vmin,
            "vmax": vmax,
            "colorbar": colorbar,
            "colorbar_label": colorbar_label,
            "colorbar_width": colorbar_width,
            "colorbar_pad": colorbar_pad,
            "annotate": annotate,
            "text_color": text_color,
            "text_size": text_size,
            "cell_border": cell_border,
            "cell_thickness": cell_thickness,
            "nan_color": nan_color,
            "frame": frame,
            "opacity": opacity,
            "origin": origin,
            "tooltip": flat_tips if flat_tips is not None else tip_spec,
        },
        x_bounds=xb,
        y_bounds=yb,
    ):
        return

    self._internal_depth += 1
    try:
        xe = np.linspace(float(self._x), float(self.x_), ncols + 1) if x_edges_m is None else np.asarray(x_edges_m, dtype=float)
        ye = np.linspace(float(self._y), float(self.y_), nrows + 1) if y_edges_m is None else np.asarray(y_edges_m, dtype=float)

        finite = arr[np.isfinite(arr)]
        lo = float(np.min(finite)) if (vmin is None and finite.size) else float(0.0 if vmin is None else vmin)
        hi = float(np.max(finite)) if (vmax is None and finite.size) else float(1.0 if vmax is None else vmax)
        span = hi - lo

        if colorbar:
            # Reserve right margin before mapping cells/ticks so everything aligns cleanly.
            s = self.style
            probe_ticks = self._niceTicks(lo, hi, 5) or [(lo, _format_tooltip_number(lo)), (hi, _format_tooltip_number(hi))]
            max_lbl_w = max((text_width(lbl, s.tick_size, self.default_font) for _, lbl in probe_ticks), default=0.0)
            lbl_h = self._blockSize(colorbar_label, s.label_size)[1] if colorbar_label else 0.0
            lbl_extra = (lbl_h + s.label_pad * s.label_size) if colorbar_label else 0.0
            extra_right = getattr(self, "_extra_margins", (0, 0, 0, 0))[2]
            needed_right = float(colorbar_pad) + float(colorbar_width) + 5.0 + s.tick_pad * s.tick_size + max_lbl_w + lbl_extra + s.outer_pad + extra_right
            if self._canAdjustAutoLayout():
                self._expandAutoLayout(needed_right=needed_right)
            elif len(self.contents) == 0 and needed_right > self.m_x and self.O_x + 40.0 < self.width - needed_right:
                self.m_x = needed_right

        if y_labels_m is not None:
            y_centers = []
            for i in range(nrows):
                band_idx = (nrows - 1 - i) if origin == "upper" else i
                y_centers.append((0.5 * (ye[band_idx] + ye[band_idx + 1]), str(y_labels_m[i])))
            self.addTicksY(y_centers, grid=False)
        if x_labels_m is not None:
            x_centers = [(0.5 * (xe[j] + xe[j + 1]), str(x_labels_m[j])) for j in range(ncols)]
            self.addTicksX(x_centers, rotation=x_rotation, grid=False)

        ann_size = float(0.82 * self.style.tick_size if text_size is None else text_size)
        font_esc = xml_escape(get_font(self.default_font).css_family(), {'"': "&quot;"})
        if annotate:
            self.used_fonts.add(self.default_font)
        crisp = ' shape-rendering="crispEdges"' if cell_border == "none" else ""
        stroke_attr = f' stroke="{cell_border}" stroke-width="{cell_thickness}"' if cell_border != "none" else ' stroke="none"'
        alpha_attr = "" if opacity == 1 else f' opacity="{opacity}"'

        flat_idx = 0
        for i in range(nrows):
            band_i = (nrows - 1 - i) if origin == "upper" else i
            yd0, yd1 = float(ye[band_i]), float(ye[band_i + 1])
            y_mid = 0.5 * (yd0 + yd1)
            row_name = str(y_labels_m[i]) if y_labels_m is not None else self._formatAxisValue("y", y_mid)
            for j in range(ncols):
                val = float(arr[i, j])
                xd0, xd1 = float(xe[j]), float(xe[j + 1])
                x_mid = 0.5 * (xd0 + xd1)
                col_name = str(x_labels_m[j]) if x_labels_m is not None else self._formatAxisValue("x", x_mid)
                (cx0, cy0) = self.mapToCanvas(xd0, yd0)
                (cx1, cy1) = self.mapToCanvas(xd1, yd1)
                rx = min(cx0, cx1)
                ry = min(cy0, cy1)
                rw = abs(cx1 - cx0)
                rh = abs(cy1 - cy0)

                is_valid = bool(np.isfinite(val))
                if not is_valid:
                    if nan_color and nan_color != "none":
                        self.contents.append(
                            f'<rect x="{rx:.2f}" y="{ry:.2f}" width="{rw:.2f}" height="{rh:.2f}" '
                            f'fill="{nan_color}"{stroke_attr}{alpha_attr}{crisp}/>'
                        )
                        self._recordObstacleRect(rx, ry, rx + rw, ry + rh)
                    flat_idx += 1
                    continue

                t = 0.5 if abs(span) < 1e-12 else (val - lo) / span
                fill_hex, lum = _sample_colormap(stops, t)
                val_str = _format_tooltip_number(val)
                info = {
                    "row": i,
                    "col": j,
                    "x": x_mid,
                    "y": y_mid,
                    "x_label": col_name,
                    "y_label": row_name,
                    "value": val,
                    "v": val,
                }
                def_hdr = f"{row_name} \u00b7 {col_name}" if (x_labels_m is not None or y_labels_m is not None) else None
                def_body = f"value: {val_str}" if def_hdr else f"x: {col_name}\ny: {row_name}\nvalue: {val_str}"
                hdr, body = self._resolveItemTooltip(
                    flat_tips if flat_tips is not None else tip_spec,
                    flat_idx,
                    info,
                    def_hdr,
                    def_body,
                )
                tip_attrs = _tooltip_attrs(body, header=hdr, color=fill_hex, cls="sf-mark") if body else ""
                self.contents.append(
                    f'<rect x="{rx:.2f}" y="{ry:.2f}" width="{rw:.2f}" height="{rh:.2f}" '
                    f'fill="{fill_hex}"{stroke_attr}{alpha_attr}{crisp}{tip_attrs}/>'
                )
                self._recordObstacleRect(rx, ry, rx + rw, ry + rh)

                if annotate:
                    if isinstance(annotate, str):
                        ann_txt = annotate.format(val) if "{" in annotate else format(val, annotate)
                    else:
                        ann_txt = val_str
                    fg = ("#ffffff" if lum < 0.53 else "#0f172a") if text_color == "auto" else text_color
                    self.contents.append(
                        f'<text x="{rx + rw / 2:.2f}" y="{ry + rh / 2:.2f}" fill="{fg}" '
                        f'font-family="{font_esc}" font-size="{ann_size}" text-anchor="middle" '
                        f'dominant-baseline="middle" pointer-events="none">{xml_escape(ann_txt)}</text>'
                    )
                flat_idx += 1

        if frame:
            (fx0, fy0) = self.mapToCanvas(float(xe[0]), float(ye[0]))
            (fx1, fy1) = self.mapToCanvas(float(xe[-1]), float(ye[-1]))
            self.addRectangle(
                abs(fy1 - fy0),
                abs(fx1 - fx0),
                min(fx0, fx1),
                min(fy0, fy1),
                color="none",
                border=self.style.ink_color,
                thickness=1.2,
            )

        if colorbar:
            self._drawColorbar(
                stops,
                lo,
                hi,
                label=colorbar_label,
                bar_width=colorbar_width,
                pad=colorbar_pad,
                reserve_margin=False,
            )
    finally:
        self._internal_depth -= 1
        self._endPlotOp()

def addBubblePlot(
    self,
    x: Iterable[Number],
    y: Iterable[Number],
    sizes: Iterable[Number],
    *,
    color: Color | Sequence[Color] | Iterable[Number] | None = None,
    cmap: ColormapName | Sequence[Color] = "viridis",
    vmin: Number | None = None,
    vmax: Number | None = None,
    colorbar: bool = False,
    colorbar_label: str | None = None,
    size_range: tuple[Number, Number] = (4.5, 22.0),
    size_norm: tuple[Number, Number] | None = None,
    scale_by: Literal["area", "radius"] = "area",
    opacity: Number = 0.74,
    border: Color | None = "#ffffff",
    thickness: Number = 1.2,
    size_label: str = "size",
    label: str | None = None,
    tooltip: TooltipSpec = None,
) -> None:
    """Draw a Plotly-style variable-size circle scatter (bubble) plot.

    Each point ``(x_i, y_i)`` is drawn as a circle whose size encodes
    ``sizes_i``. When ``scale_by="area"`` (default), circle *area* scales
    linearly between ``size_range=(r_min, r_max)`` user-unit radii so visual
    area is proportional to magnitude; ``scale_by="radius"`` maps radius
    linearly. Pass ``size_norm=(s_min, s_max)`` to share a common size scale
    across multiple series. Larger bubbles are drawn behind smaller ones so
    overlapping inner bubbles remain visible and hoverable.

    ``color`` may be omitted (next palette color), a single color string, a
    sequence of per-point color strings, or a numeric sequence mapped
    through ``cmap`` (with optional ``colorbar=True``). ``label`` registers
    an interactive legend entry; ``tooltip`` customizes or disables hover
    cards (exposing ``x``, ``y``, ``x_label``, ``y_label``, ``size``, ``c``,
    ``label``, ``i``).
    """
    if scale_by not in ("area", "radius"):
        raise ValueError(f"invalid scale_by {scale_by!r}; choose 'area' or 'radius'")
    r_min, r_max = float(size_range[0]), float(size_range[1])
    if r_min <= 0 or r_max < r_min:
        raise ValueError("size_range=(r_min, r_max) must satisfy 0 < r_min <= r_max")

    xs = list(x)
    ys = list(y)
    ss = list(sizes)
    n = min(len(xs), len(ys), len(ss))
    if n == 0:
        return
    xs, ys, ss = xs[:n], ys[:n], ss[:n]
    color_m: Any = color if (color is None or isinstance(color, str)) else list(color)
    if isinstance(color_m, list) and len(color_m) < n:
        raise ValueError(f"color sequence length ({len(color_m)}) is shorter than point count ({n})")

    tip_spec = self._materializeTooltipSeq(tooltip)
    fx_vals = [float(vx) for vx in xs if np.isfinite(float(vx))]
    fy_vals = [float(vy) for vy in ys if np.isfinite(float(vy))]
    xb = (min(fx_vals), max(fx_vals), False) if fx_vals else None
    yb = (min(fy_vals), max(fy_vals), False, False) if fy_vals else None
    if self._beginPlotOp(
        "addBubblePlot",
        (xs, ys, ss),
        {
            "color": color_m,
            "cmap": cmap,
            "vmin": vmin,
            "vmax": vmax,
            "colorbar": colorbar,
            "colorbar_label": colorbar_label,
            "size_range": size_range,
            "size_norm": size_norm,
            "scale_by": scale_by,
            "opacity": opacity,
            "border": border,
            "thickness": thickness,
            "size_label": size_label,
            "label": label,
            "tooltip": tip_spec,
        },
        x_bounds=xb,
        y_bounds=yb,
    ):
        return

    self._internal_depth += 1
    try:
        stops: list[tuple[int, int, int]] | None = None
        c_lo, c_hi = 0.0, 1.0
        c_nums: list[float] | None = None
        pt_colors: list[Color] = []

        if color_m is None:
            base_col = self.nextColor()
            pt_colors = [base_col] * n
        elif isinstance(color_m, str):
            base_col = color_m
            pt_colors = [color_m] * n
        else:
            c_seq = color_m[:n]
            if all(isinstance(v, (int, float, np.number)) and not isinstance(v, bool) for v in c_seq):
                c_nums = [float(v) for v in c_seq]
                stops = _resolve_colormap(cmap)
                finite_c = [v for v in c_nums if np.isfinite(v)]
                c_lo = float(min(finite_c)) if (vmin is None and finite_c) else float(0.0 if vmin is None else vmin)
                c_hi = float(max(finite_c)) if (vmax is None and finite_c) else float(1.0 if vmax is None else vmax)
                c_span = c_hi - c_lo
                for cv in c_nums:
                    t = 0.5 if (not np.isfinite(cv) or abs(c_span) < 1e-12) else (cv - c_lo) / c_span
                    pt_colors.append(_sample_colormap(stops, t)[0])
                base_col = pt_colors[0]
            else:
                pt_colors = [str(v) for v in c_seq]
                base_col = pt_colors[0]

        if colorbar and stops is not None:
            s_st = self.style
            probe_ticks = self._niceTicks(c_lo, c_hi, 5) or [(c_lo, _format_tooltip_number(c_lo)), (c_hi, _format_tooltip_number(c_hi))]
            max_lbl_w = max((text_width(lbl, s_st.tick_size, self.default_font) for _, lbl in probe_ticks), default=0.0)
            lbl_h = self._blockSize(colorbar_label, s_st.label_size)[1] if colorbar_label else 0.0
            lbl_extra = (lbl_h + s_st.label_pad * s_st.label_size) if colorbar_label else 0.0
            extra_right = getattr(self, "_extra_margins", (0, 0, 0, 0))[2]
            needed_right = 14.0 + 14.0 + 5.0 + s_st.tick_pad * s_st.tick_size + max_lbl_w + lbl_extra + s_st.outer_pad + extra_right
            if self._canAdjustAutoLayout():
                self._expandAutoLayout(needed_right=needed_right)
            elif len(self.contents) == 0 and needed_right > self.m_x and self.O_x + 40.0 < self.width - needed_right:
                self.m_x = needed_right

        s_floats = [float(v) for v in ss]
        finite_s = [v for v in s_floats if np.isfinite(v)]
        if size_norm is not None:
            s_min, s_max = float(size_norm[0]), float(size_norm[1])
        elif finite_s:
            s_min, s_max = min(finite_s), max(finite_s)
        else:
            s_min, s_max = 0.0, 1.0
        s_span = s_max - s_min

        radii: list[float] = []
        a_min, a_max = r_min * r_min, r_max * r_max
        for sv in s_floats:
            if not np.isfinite(sv):
                radii.append(0.0)
                continue
            u = 0.5 if abs(s_span) < 1e-12 else max(0.0, min(1.0, (sv - s_min) / s_span))
            if scale_by == "area":
                radii.append(float(np.sqrt(a_min + u * (a_max - a_min))))
            else:
                radii.append(r_min + u * (r_max - r_min))

        sid = self._nextSeriesId()
        stroke_col = "none" if border is None else border
        order = sorted(range(n), key=lambda idx: radii[idx], reverse=True)
        c_key = colorbar_label or "color"
        for i in order:
            r = radii[i]
            if r <= 0 or not np.isfinite(float(xs[i])) or not np.isfinite(float(ys[i])):
                continue
            (cx, cy) = self.mapToCanvas(float(xs[i]), float(ys[i]))
            raw_s = self._unwrapNum(ss[i])
            s_fmt = _format_tooltip_number(float(raw_s))
            x_lbl = self._formatAxisValue("x", xs[i])
            y_lbl = self._formatAxisValue("y", ys[i])
            def_lines = [f"x: {x_lbl}", f"y: {y_lbl}", f"{size_label}: {s_fmt}"]
            extra: dict[str, Any] = {"size": raw_s, "s": raw_s}
            if c_nums is not None:
                c_raw = c_nums[i]
                def_lines.append(f"{c_key}: {_format_tooltip_number(c_raw)}")
                extra["c"] = c_raw
                extra["color_val"] = c_raw
            hdr, body = self._resolvePointTooltip(
                tip_spec,
                i,
                xs[i],
                ys[i],
                label=label,
                default_body="\n".join(def_lines),
                extra=extra,
            )
            self.addCircle(cx, cy, r, color=pt_colors[i], border=stroke_col, thickness=thickness, opacity=opacity)
            self._recordObstacleCircle(cx, cy, r)
            if body:
                self._tagLast(
                    body,
                    header=hdr,
                    color=pt_colors[i],
                    cls="sf-mark",
                    series_id=sid,
                    xy=(float(cx), float(cy)),
                )
            else:
                self._tagAttrLast(f' data-sf-s="{sid}"', count=1)

        if colorbar and stops is not None:
            self._drawColorbar(stops, c_lo, c_hi, label=colorbar_label, reserve_margin=False)

        if label is not None:
            self.legend_items.append(
                (label, {"type": "scatter", "color": base_col, "marker_type": "circle", "marker_scale": 1.15, "sid": sid})
            )
    finally:
        self._internal_depth -= 1
        self._endPlotOp()

def addCandlestick(
    self,
    x: Iterable[Number],
    open: Iterable[Number],
    high: Iterable[Number],
    low: Iterable[Number],
    close: Iterable[Number],
    *,
    bar_width: Number | Literal["auto"] = "auto",
    up_color: Color = "#16a34a",
    down_color: Color = "#dc2626",
    hollow_up: bool = False,
    wick_color: Color | None = None,
    wick_thickness: Number = 1.4,
    border_thickness: Number = 1.2,
    opacity: Number = 1.0,
    corner_radius: Number = 1.5,
    labels: Sequence[Any] | None = None,
    x_rotation: Number | Literal["auto"] = "auto",
    grid: bool = False,
    label: str | None = None,
    tooltip: TooltipSpec = None,
) -> None:
    """Draw financial / interval OHLC candlesticks at ``x``.

    Candles with ``close >= open`` use ``up_color`` (hollow when
    ``hollow_up=True``); candles with ``close < open`` use ``down_color``.
    ``bar_width="auto"`` sizes bodies from adjacent ``x`` spacing, and
    ``y_range="auto"`` spans ``(min(low), max(high))`` tightly without
    forcing ``y = 0``. Pass ``labels=[...]`` to draw categorical/date
    x-axis ticks automatically.
    """
    xs = [float(v) for v in x]
    opens = [float(v) for v in open]
    highs = [float(v) for v in high]
    lows = [float(v) for v in low]
    closes = [float(v) for v in close]
    n = min(len(xs), len(opens), len(highs), len(lows), len(closes))
    if n == 0:
        return
    xs, opens, highs, lows, closes = xs[:n], opens[:n], highs[:n], lows[:n], closes[:n]
    labels_m = None if labels is None else list(labels)[:n]
    tip_spec = self._materializeTooltipSeq(tooltip)
    is_auto_bw = self._isAutoSizeSpec(bar_width)

    all_y = [
        v
        for row in zip(opens, highs, lows, closes)
        if all(np.isfinite(c) for c in row)
        for v in row
    ]
    xb = self._makeXBounds(xs, bar_pad=True)
    yb = self._makeYBounds(all_y, include_zero=False)
    if self._beginPlotOp(
        "addCandlestick",
        (xs, opens, highs, lows, closes),
        {
            "bar_width": bar_width,
            "up_color": up_color,
            "down_color": down_color,
            "hollow_up": hollow_up,
            "wick_color": wick_color,
            "wick_thickness": wick_thickness,
            "border_thickness": border_thickness,
            "opacity": opacity,
            "corner_radius": corner_radius,
            "labels": labels_m,
            "x_rotation": x_rotation,
            "grid": grid,
            "label": label,
            "tooltip": tip_spec,
        },
        x_bounds=xb,
        y_bounds=yb,
        auto_bar_xs=[v for v in xs if np.isfinite(v)] if is_auto_bw else None,
    ):
        return

    self._internal_depth += 1
    try:
        ticks_drawn = False
        if labels_m is not None and self._canAdjustAutoLayout():
            self.addTicksX(list(zip(xs, labels_m)), rotation=x_rotation, grid=grid)
            ticks_drawn = True

        eff_bw = self._resolveAutoBarWidth(xs, frac=0.64, max_px=42.0, min_px=2.0, use_grouped_pool=True) if is_auto_bw else float(bar_width)  # type: ignore[arg-type]
        sid = self._nextSeriesId()
        tips_active = tip_spec is not False and (tip_spec is not None or self.tooltips)
        hollow_bg = self.background if (self.background and self.background != "none") else "#ffffff"
        rx = max(0.0, float(corner_radius))
        rx_attr = f' rx="{rx:.2f}" ry="{rx:.2f}"' if rx > 0 else ""
        alpha_attr = "" if opacity == 1 else f' opacity="{opacity}"'

        for i in range(n):
            xv, ov, hv, lv, cv = xs[i], opens[i], highs[i], lows[i], closes[i]
            if not all(np.isfinite(val) for val in (xv, ov, hv, lv, cv)):
                continue
            if (self.xscale == "log" and xv <= 0.0) or (self.yscale == "log" and min(ov, hv, lv, cv) <= 0.0):
                continue
            hi_v = max(hv, ov, cv)
            lo_v = min(lv, ov, cv)
            is_up = cv >= ov
            col = up_color if is_up else down_color
            w_col = col if wick_color is None else wick_color

            (cx, cy_o) = self.mapToCanvas(xv, ov)
            (_, cy_c) = self.mapToCanvas(xv, cv)
            (_, cy_h) = self.mapToCanvas(xv, hi_v)
            (_, cy_l) = self.mapToCanvas(xv, lo_v)

            b_top = min(cy_o, cy_c)
            b_bot = max(cy_o, cy_c)
            b_h = b_bot - b_top
            left_x = cx - eff_bw / 2.0

            parts: list[str] = []
            if cy_h < b_top - 0.1:
                parts.append(
                    f'<line x1="{cx:.2f}" y1="{cy_h:.2f}" x2="{cx:.2f}" y2="{b_top:.2f}" '
                    f'stroke="{w_col}" stroke-width="{wick_thickness}" stroke-linecap="round"/>'
                )
            if cy_l > b_bot + 0.1:
                parts.append(
                    f'<line x1="{cx:.2f}" y1="{b_bot:.2f}" x2="{cx:.2f}" y2="{cy_l:.2f}" '
                    f'stroke="{w_col}" stroke-width="{wick_thickness}" stroke-linecap="round"/>'
                )
            if b_h < 1.5:
                mid_y = 0.5 * (b_top + b_bot)
                parts.append(
                    f'<line x1="{left_x:.2f}" y1="{mid_y:.2f}" x2="{left_x + eff_bw:.2f}" y2="{mid_y:.2f}" '
                    f'stroke="{col}" stroke-width="{max(1.8, float(border_thickness) * 1.25):.2f}" stroke-linecap="round"/>'
                )
            else:
                fill_c = hollow_bg if (is_up and hollow_up) else col
                parts.append(
                    f'<rect x="{left_x:.2f}" y="{b_top:.2f}" width="{eff_bw:.2f}" height="{b_h:.2f}"'
                    f'{rx_attr} fill="{fill_c}" stroke="{col}" stroke-width="{border_thickness}"/>'
                )

            self._recordObstacleRect(left_x, min(cy_h, b_top), left_x + eff_bw, max(cy_l, b_bot))
            tip_attrs = ""
            if tips_active:
                x_lbl = str(labels_m[i]) if labels_m is not None else self._formatAxisValue("x", xv)
                chg = cv - ov
                pct = (chg / abs(ov) * 100.0) if abs(ov) > 1e-12 else 0.0
                sgn = "+" if chg >= 0 else ""
                info = {
                    "i": i,
                    "x": xv,
                    "x_label": x_lbl,
                    "open": ov,
                    "high": hv,
                    "low": lv,
                    "close": cv,
                    "change": chg,
                    "pct_change": pct,
                    "direction": "up" if is_up else "down",
                }
                def_hdr = f"{label} \u00b7 {x_lbl}" if label else x_lbl
                def_body = (
                    f"open: {self._formatAxisValue('y', ov)}\n"
                    f"high: {self._formatAxisValue('y', hv)}\n"
                    f"low: {self._formatAxisValue('y', lv)}\n"
                    f"close: {self._formatAxisValue('y', cv)}\n"
                    f"change: {sgn}{_format_tooltip_number(chg)} ({sgn}{pct:.2f}%)"
                )
                hdr, body = self._resolveItemTooltip(tip_spec, i, info, def_hdr, def_body)
                if body:
                    tip_attrs = _tooltip_attrs(body, header=hdr, color=col, cls="sf-mark", series_id=sid, xy=(float(cx), float(cy_c)))
            if not tip_attrs:
                tip_attrs = f' data-sf-s="{sid}"'
            self.contents.append(f"<g{alpha_attr}{tip_attrs}>{''.join(parts)}</g>")

        if labels_m is not None and not ticks_drawn:
            self.addTicksX(list(zip(xs, labels_m)), rotation=x_rotation, grid=grid)

        if label is not None:
            self.legend_items.append(
                (label, {"type": "bar", "marker_type": "square", "marker_scale": 1, "color": up_color, "sid": sid})
            )
    finally:
        self._internal_depth -= 1
        self._endPlotOp()

def addContour(
    self,
    z: Any,
    x: Any = None,
    y: Any = None,
    *,
    levels: int | Sequence[Number] = 10,
    filled: bool = False,
    cmap: ColormapName | Sequence[Color] = "viridis",
    color: Color | None = None,
    colors: Color | Sequence[Color] | None = None,
    vmin: Number | None = None,
    vmax: Number | None = None,
    colorbar: bool | None = None,
    colorbar_label: str | None = None,
    colorbar_width: Number = 14,
    colorbar_pad: Number = 14,
    thickness: Number = 1.6,
    dashed: bool | str = False,
    opacity: Number = 1.0,
    inline_labels: bool = False,
    label_size: Number | None = None,
    label_fmt: Any = None,
    frame: bool = True,
    label: str | None = None,
    tooltip: TooltipSpec = None,
) -> None:
    """Draw 2D iso-line contours (``filled=False``) or filled iso-band contours (``filled=True``).

    Accepts either ``addContour(Z, x=..., y=...)`` or Matplotlib-style
    ``addContour(x, y, Z)`` where ``Z`` is a 2D array of shape ``(ny, nx)``
    or a callable ``Z(X, Y)`` evaluated on ``np.meshgrid(x, y)``. Pure-NumPy
    Marching Squares with a 4-triangle bilinear saddle resolver produces
    watertight vector SVG paths without external dependencies. Pass
    ``inline_labels=True`` on line contours to print level values directly
    along curves with a readable background stroke halo, or
    ``dashed="negative"`` to dash negative levels.
    """
    # Support both addContour(Z, x, y) and Matplotlib-style addContour(x, y, Z):
    if y is not None and x is not None and not callable(z):
        if callable(y) or (np.ndim(z) == 1 and np.ndim(x) == 1 and np.ndim(y) == 2):
            z, x, y = y, z, x

    x_m = None if x is None else [float(v) for v in x]
    y_m = None if y is None else [float(v) for v in y]
    if callable(z):
        if x_m is None or y_m is None:
            raise ValueError("callable z(X, Y) requires explicit 1D x and y coordinate sequences")
        xg, yg = np.meshgrid(np.asarray(x_m, dtype=float), np.asarray(y_m, dtype=float))
        arr = np.asarray(z(xg, yg), dtype=float)
    else:
        arr = np.asarray(z, dtype=float)
    if arr.ndim != 2 or arr.shape[0] < 2 or arr.shape[1] < 2:
        raise ValueError("contour z must be a 2D array with shape (ny >= 2, nx >= 2)")
    ny, nx = arr.shape
    if x_m is not None and len(x_m) != nx:
        raise ValueError(f"x length ({len(x_m)}) must match z column count ({nx})")
    if y_m is not None and len(y_m) != ny:
        raise ValueError(f"y length ({len(y_m)}) must match z row count ({ny})")

    color_seq: list[Color] | None = None
    eff_color = color
    if colors is not None:
        if isinstance(colors, str):
            eff_color = colors
        else:
            color_seq = list(colors)
            if not color_seq:
                raise ValueError("colors sequence for addContour must not be empty")

    stops = _resolve_colormap(cmap)
    levels_arg: Any = int(levels) if isinstance(levels, (int, np.integer)) else [float(v) for v in levels]
    tip_spec = self._materializeTooltipSeq(tooltip)

    xb = self._makeXBounds(x_m, exact=True) if x_m is not None else (
        (0.0, float(nx - 1), True) if (self._auto_x and not self._data_x_bounds and self.xscale != "log") else None
    )
    yb = self._makeYBounds(y_m, exact=True) if y_m is not None else (
        (0.0, float(ny - 1), False, True) if (self._auto_y and not self._data_y_bounds and self.yscale != "log") else None
    )
    if self._beginPlotOp(
        "addContour",
        (arr, x_m, y_m),
        {
            "levels": levels_arg,
            "filled": filled,
            "cmap": cmap,
            "color": eff_color,
            "colors": color_seq,
            "vmin": vmin,
            "vmax": vmax,
            "colorbar": colorbar,
            "colorbar_label": colorbar_label,
            "colorbar_width": colorbar_width,
            "colorbar_pad": colorbar_pad,
            "thickness": thickness,
            "dashed": dashed,
            "opacity": opacity,
            "inline_labels": inline_labels,
            "label_size": label_size,
            "label_fmt": label_fmt,
            "frame": frame,
            "label": label,
            "tooltip": tip_spec,
        },
        x_bounds=xb,
        y_bounds=yb,
    ):
        return

    self._internal_depth += 1
    try:
        xs = np.linspace(float(self._x), float(self.x_), nx) if x_m is None else np.asarray(x_m, dtype=float)
        ys = np.linspace(float(self._y), float(self.y_), ny) if y_m is None else np.asarray(y_m, dtype=float)

        finite = arr[np.isfinite(arr)]
        lo = float(np.min(finite)) if (vmin is None and finite.size) else float(0.0 if vmin is None else vmin)
        hi = float(np.max(finite)) if (vmax is None and finite.size) else float(1.0 if vmax is None else vmax)
        span = hi - lo
        show_cbar = bool(filled) if colorbar is None else bool(colorbar)

        if show_cbar:
            s = self.style
            probe_ticks = self._niceTicks(lo, hi, 5) or [(lo, _format_tooltip_number(lo)), (hi, _format_tooltip_number(hi))]
            max_lbl_w = max((text_width(lbl, s.tick_size, self.default_font) for _, lbl in probe_ticks), default=0.0)
            lbl_h = self._blockSize(colorbar_label, s.label_size)[1] if colorbar_label else 0.0
            lbl_extra = (lbl_h + s.label_pad * s.label_size) if colorbar_label else 0.0
            extra_right = getattr(self, "_extra_margins", (0, 0, 0, 0))[2]
            needed_right = float(colorbar_pad) + float(colorbar_width) + 5.0 + s.tick_pad * s.tick_size + max_lbl_w + lbl_extra + s.outer_pad + extra_right
            if self._canAdjustAutoLayout():
                self._expandAutoLayout(needed_right=needed_right)
            elif len(self.contents) == 0 and needed_right > self.m_x and self.O_x + 40.0 < self.width - needed_right:
                self.m_x = needed_right

        lvls = auto_contour_levels(lo, hi, levels_arg)
        sid = self._nextSeriesId()
        alpha_attr = "" if opacity == 1 else f' opacity="{opacity}"'
        tips_active = tip_spec is not False and (tip_spec is not None or self.tooltips)

        if filled:
            bounds = [min(lo, lvls[0])]
            for v in lvls:
                if v > bounds[-1] + 1e-12 * max(1.0, abs(span)):
                    bounds.append(v)
            top_b = max(hi, lvls[-1])
            if top_b > bounds[-1] + 1e-12 * max(1.0, abs(span)):
                bounds.append(top_b)
            if len(bounds) < 2:
                bounds = [lo, hi if hi > lo else lo + 1.0]
            band_pairs = list(zip(bounds[:-1], bounds[1:]))
            band_polys = marching_squares_bands(xs, ys, arr, band_pairs)

            for b_idx, ((b_lo, b_hi), polys) in enumerate(zip(band_pairs, band_polys)):
                if not polys:
                    continue
                b_mid = 0.5 * (b_lo + b_hi)
                t = 0.5 if abs(span) < 1e-12 else max(0.0, min(1.0, (b_mid - lo) / span))
                fill_hex = color_seq[b_idx % len(color_seq)] if color_seq is not None else _sample_colormap(stops, t)[0]
                subpaths: list[str] = []
                for poly in polys:
                    c_pts = [self.mapToCanvas(px, py) for px, py in poly]
                    coords = " L ".join(f"{cx:.2f} {cy:.2f}" for cx, cy in c_pts)
                    subpaths.append(f"M {coords} Z")
                d_str = " ".join(subpaths)
                tip_attrs = ""
                if tips_active:
                    lo_s = _apply_tick_format(b_lo, label_fmt) if label_fmt is not None else _format_tooltip_number(b_lo)
                    hi_s = _apply_tick_format(b_hi, label_fmt) if label_fmt is not None else _format_tooltip_number(b_hi)
                    info = {"band": b_idx, "low": b_lo, "high": b_hi, "mid": b_mid, "level": b_mid}
                    hdr, body = self._resolveItemTooltip(tip_spec, b_idx, info, label, f"level: {lo_s} \u2013 {hi_s}")
                    if body:
                        tip_attrs = _tooltip_attrs(body, header=hdr, color=fill_hex, cls="sf-mark sf-contour-band", series_id=sid)
                if not tip_attrs:
                    tip_attrs = f' class="sf-contour-band" data-sf-s="{sid}"'
                self.contents.append(
                    f'<path d="{d_str}" fill="{fill_hex}" stroke="{fill_hex}" stroke-width="0.45" '
                    f'stroke-linejoin="round"{alpha_attr}{tip_attrs}/>'
                )
        else:
            level_lines = marching_squares_lines(xs, ys, arr, lvls)
            lbl_sz = float(0.84 * self.style.tick_size if label_size is None else label_size)
            font_esc = xml_escape(get_font(self.default_font).css_family(), {'"': "&quot;"})
            halo_col = self.background if (self.background and self.background != "none") else "#ffffff"
            placed_lbls: list[tuple[float, float]] = []
            if inline_labels:
                self.used_fonts.add(self.default_font)

            for l_idx, (lvl, polylines) in enumerate(zip(lvls, level_lines)):
                if not polylines:
                    continue
                t = 0.5 if abs(span) < 1e-12 else max(0.0, min(1.0, (lvl - lo) / span))
                if color_seq is not None:
                    l_col = color_seq[l_idx % len(color_seq)]
                elif eff_color is not None:
                    l_col = eff_color
                else:
                    l_col = _sample_colormap(stops, t)[0]
                if dashed == "negative":
                    dash_attr = ' stroke-dasharray="5,3.5"' if lvl < -1e-12 else ""
                elif isinstance(dashed, str) and dashed:
                    dash_attr = f' stroke-dasharray="{xml_escape(dashed)}"'
                elif dashed:
                    dash_attr = ' stroke-dasharray="6,4"'
                else:
                    dash_attr = ""

                mapped_chains: list[list[Point]] = []
                subpaths = []
                for chain in polylines:
                    if len(chain) < 2:
                        continue
                    c_chain = [self.mapToCanvas(px, py) for px, py in chain]
                    mapped_chains.append(c_chain)
                    subpaths.append("M " + " L ".join(f"{cx:.2f} {cy:.2f}" for cx, cy in c_chain))
                    for (ax_c, ay_c), (bx_c, by_c) in zip(c_chain[:-1], c_chain[1:]):
                        self._recordObstacleSeg(ax_c, ay_c, bx_c, by_c, float(thickness) / 2.0)
                if not subpaths:
                    continue

                lvl_str = _apply_tick_format(lvl, label_fmt) if label_fmt is not None else _format_tooltip_number(lvl)
                tip_attrs = ""
                if tips_active:
                    info = {"i": l_idx, "level": lvl, "value": lvl}
                    hdr, body = self._resolveItemTooltip(tip_spec, l_idx, info, label, f"level: {lvl_str}")
                    if body:
                        tip_attrs = _tooltip_attrs(body, header=hdr, color=l_col, cls="sf-mark sf-contour-line", series_id=sid)
                if not tip_attrs:
                    tip_attrs = f' class="sf-contour-line" data-sf-s="{sid}"'

                self.contents.append(
                    f'<path d="{" ".join(subpaths)}" fill="none" stroke="{l_col}" stroke-width="{thickness}" '
                    f'stroke-linecap="round" stroke-linejoin="round"{dash_attr}{alpha_attr}{tip_attrs}/>'
                )

                if inline_labels and mapped_chains:
                    lw_txt = text_width(lvl_str, lbl_sz, self.default_font)
                    # Pick longest polyline and choose an interior segment away from prior labels
                    best_pos: tuple[float, float, float] | None = None
                    best_score = -1e9
                    for c_chain in mapped_chains:
                        seg_lens = [
                            float(math.hypot(b[0] - a[0], b[1] - a[1]))
                            for a, b in zip(c_chain[:-1], c_chain[1:])
                        ]
                        tot_len = sum(seg_lens)
                        if tot_len < max(2.2 * lw_txt, 26.0):
                            continue
                        cum = 0.0
                        for s_k, slen in enumerate(seg_lens):
                            mid_s = cum + 0.5 * slen
                            cum += slen
                            frac_s = mid_s / tot_len
                            if frac_s < 0.18 or frac_s > 0.82 or slen < 1.5:
                                continue
                            mx_p = 0.5 * (float(c_chain[s_k][0]) + float(c_chain[s_k + 1][0]))
                            my_p = 0.5 * (float(c_chain[s_k][1]) + float(c_chain[s_k + 1][1]))
                            min_d = min(
                                (math.hypot(mx_p - px, my_p - py) for px, py in placed_lbls),
                                default=120.0,
                            )
                            ang = math.degrees(
                                math.atan2(
                                    float(c_chain[s_k + 1][1]) - float(c_chain[s_k][1]),
                                    float(c_chain[s_k + 1][0]) - float(c_chain[s_k][0]),
                                )
                            )
                            if ang > 90.0:
                                ang -= 180.0
                            elif ang < -90.0:
                                ang += 180.0
                            # Prefer gentle angles, central arc fraction, and clearance from earlier labels
                            sc = min(min_d, 80.0) - 24.0 * abs(frac_s - 0.5) - 0.18 * abs(ang) + 0.05 * tot_len
                            if min_d >= max(24.0, 0.85 * lw_txt) and sc > best_score:
                                best_score = sc
                                best_pos = (mx_p, my_p, ang)
                    if best_pos is not None:
                        lx_c, ly_c, l_ang = best_pos
                        placed_lbls.append((lx_c, ly_c))
                        rot_tf = f' transform="rotate({l_ang:.2f} {lx_c:.2f} {ly_c:.2f})"' if abs(l_ang) > 0.5 else ""
                        lc_norm = str(l_col).strip().lower()
                        is_light_lbl = lc_norm in (
                            "white", "snow", "ivory", "whitesmoke", "aliceblue", "ghostwhite", "yellow", "lightyellow"
                        )
                        if not is_light_lbl:
                            try:
                                r_l, g_l, b_l = _parse_rgb_stop(lc_norm)
                                is_light_lbl = (0.2126 * r_l + 0.7152 * g_l + 0.0722 * b_l) / 255.0 > 0.58
                            except ValueError:
                                is_light_lbl = False
                        if is_light_lbl:
                            eff_halo = "#0f172a"
                        else:
                            bg_is_light = True
                            if halo_col and str(halo_col).strip().lower() not in ("white", "#fff", "#ffffff"):
                                try:
                                    rb, gb, bb = _parse_rgb_stop(str(halo_col).strip().lower())
                                    bg_is_light = (0.2126 * rb + 0.7152 * gb + 0.0722 * bb) / 255.0 > 0.45
                                except ValueError:
                                    bg_is_light = True
                            eff_halo = halo_col if bg_is_light else "#ffffff"
                        halo_w = max(2.0, min(2.8, 0.22 * lbl_sz))
                        self.contents.append(
                            f'<text x="{lx_c:.2f}" y="{ly_c:.2f}"{rot_tf} fill="{l_col}" '
                            f'stroke="{eff_halo}" stroke-width="{halo_w:.2f}" stroke-opacity="0.84" '
                            f'stroke-linejoin="round" stroke-linecap="round" paint-order="stroke" '
                            f'style="paint-order:stroke fill" '
                            f'font-family="{font_esc}" font-size="{lbl_sz:.2f}" font-weight="600" '
                            f'text-anchor="middle" dominant-baseline="middle" pointer-events="none" '
                            f'data-sf-s="{sid}">{xml_escape(lvl_str)}</text>'
                        )

        if frame:
            (fx0, fy0) = self.mapToCanvas(float(xs[0]), float(ys[0]))
            (fx1, fy1) = self.mapToCanvas(float(xs[-1]), float(ys[-1]))
            self.addRectangle(
                abs(fy1 - fy0),
                abs(fx1 - fx0),
                min(fx0, fx1),
                min(fy0, fy1),
                color="none",
                border=self.style.ink_color,
                thickness=1.2,
            )

        if show_cbar:
            self._drawColorbar(
                stops,
                lo,
                hi,
                label=colorbar_label,
                bar_width=colorbar_width,
                pad=colorbar_pad,
                reserve_margin=False,
            )

        if label is not None:
            rep_col = eff_color if (not filled and eff_color is not None) else (color_seq[0] if color_seq is not None else _sample_colormap(stops, 0.6)[0])
            if filled:
                self.legend_items.append((label, {"type": "bar", "marker_type": "square", "marker_scale": 1, "color": rep_col, "sid": sid}))
            else:
                self.legend_items.append((label, {"type": "plot", "color": rep_col, "thickness": thickness, "opacity": opacity, "dashed": bool(dashed and dashed != "negative"), "sid": sid}))
    finally:
        self._internal_depth -= 1
        self._endPlotOp()

def addHistogram(
    self,
    data: Iterable[Number],
    *,
    bins: int | str | Sequence[Number] = "auto",
    range: tuple[Number, Number] | None = None,
    density: bool = False,
    cumulative: bool = False,
    histtype: Literal["bar", "stepfilled", "step"] = "bar",
    kde: bool = False,
    kde_bandwidth: Literal["scott", "silverman"] | float = "scott",
    kde_color: Color | None = None,
    kde_thickness: Number = 2.2,
    color: Color | None = None,
    opacity: Number = 0.76,
    border: Color | None = "#ffffff",
    thickness: Number = 1.2,
    corner_radius: Number = 1.5,
    label: str | None = None,
    kde_label: str | None = None,
    tooltip: TooltipSpec = None,
) -> None:
    """Draw a 1D histogram (``bar``, ``stepfilled``, or ``step``) with an optional Gaussian KDE overlay.

    ``bins`` accepts ``"auto"`` (default Freedman-Diaconis / Sturges),
    ``"fd"``, ``"sturges"``, ``"scott"``, ``"sqrt"``, a positive bin count,
    or explicit bin edges. When ``kde=True``, a pure-NumPy Gaussian kernel
    density curve is overlaid automatically—scaled to probability density
    when ``density=True`` or bin-scaled sample counts when ``density=False``.
    """
    if histtype not in ("bar", "stepfilled", "step"):
        raise ValueError(f"invalid histtype {histtype!r}; choose 'bar', 'stepfilled' or 'step'")
    arr = np.asarray(list(data), dtype=float).ravel()
    arr = arr[np.isfinite(arr)]
    if self.xscale == "log":
        arr = arr[arr > 0.0]
    if arr.size == 0:
        raise ValueError("addHistogram requires at least one finite sample")

    bins_arg: Any = list(bins) if (isinstance(bins, Sequence) and not isinstance(bins, (str, bytes))) else bins
    rng_arg = None if range is None else (float(range[0]), float(range[1]))
    if self.xscale == "log" and isinstance(bins_arg, (int, str)):
        lo_v = max(float(np.min(arr)), 1e-300) if rng_arg is None else max(float(rng_arg[0]), 1e-300)
        hi_v = float(np.max(arr)) if rng_arg is None else float(rng_arg[1])
        if hi_v <= lo_v:
            hi_v = lo_v * self.xbase
        nb = int(bins_arg) if isinstance(bins_arg, int) else max(8, min(40, int(round(2.0 * (arr.size ** (1.0 / 3.0))))))
        edges_arr = np.geomspace(lo_v, hi_v, max(2, nb) + 1)
        raw_counts, edges = np.histogram(arr, bins=edges_arr)
    else:
        raw_counts, edges = np.histogram(arr, bins=bins_arg, range=rng_arg)

    widths = np.diff(edges)
    n_tot = float(arr.size)
    if cumulative:
        cum_counts = np.cumsum(raw_counts).astype(float)
        heights = (cum_counts / n_tot) if density else cum_counts
    elif density:
        heights = raw_counts.astype(float) / np.maximum(n_tot * widths, 1e-300)
    else:
        heights = raw_counts.astype(float)

    kde_xs: np.ndarray | None = None
    kde_ys: np.ndarray | None = None
    if kde and arr.size >= 2 and not cumulative:
        kx, ky, _ = gaussian_kde_1d(arr, bandwidth=kde_bandwidth, cut=0.5)
        if self.xscale == "log":
            pos_mask = kx > 0.0
            kx, ky = kx[pos_mask], ky[pos_mask]
        scale_fac = 1.0 if density else (n_tot * float(np.mean(widths)))
        kde_xs = kx
        kde_ys = ky * scale_fac

    x_ext = [float(edges[0]), float(edges[-1])]
    if kde_xs is not None and kde_xs.size:
        x_ext.extend((float(np.min(kde_xs)), float(np.max(kde_xs))))
    y_ext = [float(v) for v in heights if np.isfinite(float(v)) and (self.yscale != "log" or float(v) > 0.0)]
    if kde_ys is not None and kde_ys.size:
        y_ext.extend(float(v) for v in kde_ys if np.isfinite(float(v)) and (self.yscale != "log" or float(v) > 0.0))

    tip_spec = self._materializeTooltipSeq(tooltip)
    xb = self._makeXBounds(x_ext)
    yb = self._makeYBounds(y_ext if y_ext else [1.0], include_zero=True)
    if self._beginPlotOp(
        "addHistogram",
        (arr.tolist(),),
        {
            "bins": bins_arg,
            "range": rng_arg,
            "density": density,
            "cumulative": cumulative,
            "histtype": histtype,
            "kde": kde,
            "kde_bandwidth": kde_bandwidth,
            "kde_color": kde_color,
            "kde_thickness": kde_thickness,
            "color": color,
            "opacity": opacity,
            "border": border,
            "thickness": thickness,
            "corner_radius": corner_radius,
            "label": label,
            "kde_label": kde_label,
            "tooltip": tip_spec,
        },
        x_bounds=xb,
        y_bounds=yb,
    ):
        return

    self._internal_depth += 1
    try:
        col = self.nextColor() if color is None else color
        sid = self._nextSeriesId()
        base_y = min(float(self._y), float(self.y_)) if self.yscale == "log" else (
            0.0 if (min(float(self._y), float(self.y_)) <= 0.0 <= max(float(self._y), float(self.y_))) else float(self._y)
        )
        (_, cy_base) = self.mapToCanvas(float(edges[0]), base_y)
        tips_active = tip_spec is not False and (tip_spec is not None or self.tooltips)

        if histtype == "bar":
            stroke_c = "none" if border is None else border
            for i, h_raw in enumerate(heights):
                h_val = float(h_raw)
                cnt_i = int(raw_counts[i])
                if self.yscale == "log" and h_val <= 0.0:
                    continue
                e0, e1 = float(edges[i]), float(edges[i + 1])
                (cx0, _) = self.mapToCanvas(e0, base_y)
                (cx1, cy_top) = self.mapToCanvas(e1, max(h_val, base_y) if self.yscale == "log" else h_val)
                rx_left = min(cx0, cx1)
                rw = max(0.5, abs(cx1 - cx0))
                ry_top = min(cy_base, cy_top)
                rh = abs(cy_base - cy_top)
                self.addRectangle(
                    height=rh,
                    width=rw,
                    x=rx_left,
                    y=ry_top,
                    color=col,
                    border=stroke_c,
                    thickness=thickness,
                    opacity=opacity,
                    corner_radius=corner_radius,
                )
                self._recordObstacleRect(rx_left, ry_top, rx_left + rw, ry_top + rh)
                if tips_active:
                    b0_s = self._formatAxisValue("x", e0)
                    b1_s = self._formatAxisValue("x", e1)
                    br_r = "]" if i == len(heights) - 1 else ")"
                    pct = (cnt_i / n_tot * 100.0) if n_tot > 0 else 0.0
                    info = {
                        "i": i,
                        "bin_left": e0,
                        "bin_right": e1,
                        "count": cnt_i,
                        "height": h_val,
                        "pct": pct,
                    }
                    metric_line = (
                        f"density: {_format_tooltip_number(h_val)}\ncount: {cnt_i} ({pct:.1f}%)"
                        if density
                        else f"count: {_format_tooltip_number(h_val)} ({pct:.1f}%)"
                    )
                    hdr, body = self._resolveItemTooltip(
                        tip_spec, i, info, label, f"bin: [{b0_s}, {b1_s}{br_r}\n{metric_line}"
                    )
                    if body:
                        self._tagLast(body, header=hdr, color=col, cls="sf-mark", series_id=sid, xy=(float(rx_left + rw / 2.0), float(ry_top)))
                    else:
                        self._tagAttrLast(f' data-sf-s="{sid}"')
                else:
                    self._tagAttrLast(f' data-sf-s="{sid}"')
        else:
            step_pts: list[Point] = [(self.mapToCanvas(float(edges[0]), base_y))]
            for i, h_val in enumerate(heights):
                eff_h = max(float(h_val), base_y) if self.yscale == "log" else float(h_val)
                e0, e1 = float(edges[i]), float(edges[i + 1])
                p_l = self.mapToCanvas(e0, eff_h)
                p_r = self.mapToCanvas(e1, eff_h)
                step_pts.append(p_l)
                step_pts.append(p_r)
                if histtype == "stepfilled" and abs(float(p_l[1]) - float(cy_base)) > 0.5:
                    self._recordObstacleRect(min(p_l[0], p_r[0]), min(cy_base, p_l[1]), max(p_l[0], p_r[0]), max(cy_base, p_l[1]))
            step_pts.append(self.mapToCanvas(float(edges[-1]), base_y))

            if histtype == "stepfilled":
                self.addPolygon(step_pts, color=col, border="none", opacity=opacity * 0.45)
                self._tagAttrLast(f' data-sf-s="{sid}"')
            stroke_col = col if (border is None or border == "#ffffff" or histtype == "step") else border
            self.addLinePath(step_pts, color=stroke_col, thickness=max(1.6, float(thickness)), opacity=1.0 if histtype == "stepfilled" else opacity)
            self._tagAttrLast(f' data-sf-s="{sid}"')
            for (px0, py0), (px1, py1) in zip(step_pts[:-1], step_pts[1:]):
                self._recordObstacleSeg(px0, py0, px1, py1, float(thickness) / 2.0)

        if label is not None:
            if histtype == "step":
                self.legend_items.append((label, {"type": "plot", "color": col, "thickness": max(1.6, float(thickness)), "opacity": opacity, "dashed": False, "sid": sid}))
            else:
                self.legend_items.append((label, {"type": "bar", "marker_type": "square", "marker_scale": 1, "color": col, "sid": sid}))

        if kde_xs is not None and kde_ys is not None and kde_xs.size >= 2:
            k_col = col if kde_color is None else kde_color
            k_lbl = kde_label if kde_label is not None else (f"{label} (KDE)" if (label and kde_color is not None) else None)
            prev_sid = self._active_series_id
            if k_lbl is None:
                self._active_series_id = sid
            try:
                self.addPlot(kde_xs.tolist(), kde_ys.tolist(), color=k_col, thickness=kde_thickness, label=k_lbl, tooltip=False)
            finally:
                self._active_series_id = prev_sid
    finally:
        self._internal_depth -= 1
        self._endPlotOp()

def addEcdf(
    self,
    data: Iterable[Number],
    *,
    complementary: bool = False,
    color: Color | None = None,
    thickness: Number = 2.2,
    dashed: bool | str = False,
    opacity: Number = 1.0,
    pad_ends: bool = True,
    label: str | None = None,
    tooltip: TooltipSpec = None,
) -> None:
    """Draw an exact empirical cumulative distribution step curve ``F_n(x)`` (or survival ``1 - F_n(x)`` when ``complementary=True``)."""
    arr = np.asarray(list(data), dtype=float).ravel()
    arr = arr[np.isfinite(arr)]
    if self.xscale == "log":
        arr = arr[arr > 0.0]
    if arr.size == 0:
        raise ValueError("addEcdf requires at least one finite sample")
    arr.sort()
    ux, counts = np.unique(arr, return_counts=True)
    cum = np.cumsum(counts).astype(float) / float(arr.size)
    ys_step = (1.0 - cum + counts.astype(float) / float(arr.size)) if complementary else cum
    if complementary:
        # Exact right-continuous survival P(X > x) = 1 - F_n(x)
        surv = 1.0 - cum
        xs_pts = [float(v) for v in ux]
        ys_pts = [float(v) for v in surv]
        if pad_ends and self.yscale != "log":
            span_x = float(ux[-1] - ux[0]) or max(1.0, abs(float(ux[0])) * 0.1)
            if self.xscale != "log":
                xs_pts = [float(ux[0]) - 0.04 * span_x, *xs_pts]
                ys_pts = [1.0, *ys_pts]
        if self.yscale == "log":
            pairs = [(xv, yv) for xv, yv in zip(xs_pts, ys_pts) if yv > 0.0]
            if not pairs:
                pairs = [(float(ux[0]), 1.0 / float(arr.size))]
            xs_pts = [p[0] for p in pairs]
            ys_pts = [p[1] for p in pairs]
    else:
        xs_pts = [float(v) for v in ux]
        ys_pts = [float(v) for v in ys_step]
        if pad_ends and self.xscale != "log" and self.yscale != "log":
            span_x = float(ux[-1] - ux[0]) or max(1.0, abs(float(ux[0])) * 0.1)
            xs_pts = [float(ux[0]) - 0.04 * span_x, *xs_pts, float(ux[-1]) + 0.04 * span_x]
            ys_pts = [0.0, *ys_pts, 1.0]

    tip_spec = self._materializeTooltipSeq(tooltip)
    xb = self._makeXBounds(xs_pts)
    yb = self._makeYBounds(ys_pts, include_zero=(not complementary and self.yscale != "log"))
    if self._beginPlotOp(
        "addEcdf",
        (arr.tolist(),),
        {
            "complementary": complementary,
            "color": color,
            "thickness": thickness,
            "dashed": dashed,
            "opacity": opacity,
            "pad_ends": pad_ends,
            "label": label,
            "tooltip": tip_spec,
        },
        x_bounds=xb,
        y_bounds=yb,
    ):
        return

    self._internal_depth += 1
    try:
        self.addPlot(
            xs_pts,
            ys_pts,
            color=color,
            thickness=thickness,
            dashed=dashed,
            opacity=opacity,
            step="post",
            label=label,
            tooltip=tip_spec,
        )
    finally:
        self._internal_depth -= 1
        self._endPlotOp()

def addViolinPlot(
    self,
    data: Sequence[Sequence[Number]],
    positions: Sequence[Number] | None = None,
    *,
    violin_width: Number | Literal["auto"] = "auto",
    side: Literal["both", "left", "right"] = "both",
    bandwidth: Literal["scott", "silverman"] | float = "scott",
    cut: Number = 0.0,
    grid_size: int = 96,
    color: Color | Sequence[Color] | None = None,
    border: Color | None = None,
    thickness: Number = 1.5,
    opacity: Number = 0.72,
    show_box: bool = True,
    show_median: bool = True,
    show_means: bool = False,
    show_points: bool = False,
    jitter: Number = 0.22,
    point_scale: Number = 0.48,
    labels: Sequence[str] | None = None,
    x_rotation: Number | Literal["auto"] = "auto",
    grid: bool = False,
    label: str | None = None,
    tooltip: TooltipSpec = None,
) -> None:
    """Draw kernel-density violin distributions at ``positions`` along the x axis.

    Uses a pure-NumPy Gaussian KDE with automatic ``violin_width="auto"``
    sizing. ``side="both"`` draws classic symmetric violins, while
    ``"left"`` / ``"right"`` draw half-violins (pairable with
    ``show_points=True`` for raincloud-style plots). ``show_box=True`` draws
    a compact inner Tukey whisker spine, IQR capsule, and white median dot.
    Pass ``color="cycle"`` for one palette color per violin and
    ``labels=[...]`` for auto-rotating categorical x-ticks.
    """
    if side not in ("both", "left", "right"):
        raise ValueError(f"invalid side {side!r}; choose 'both', 'left' or 'right'")
    samples_list: list[np.ndarray] = []
    for s_in in data:
        arr = np.asarray(list(s_in), dtype=float).ravel()
        arr = arr[np.isfinite(arr)]
        if self.yscale == "log":
            arr = arr[arr > 0.0]
        if arr.size == 0:
            raise ValueError("each sample in addViolinPlot must contain at least one finite value")
        samples_list.append(arr)
    n = len(samples_list)
    if n == 0:
        return

    if positions is None:
        if self._auto_x:
            pos_list = [float(i + 1) for i in range(n)]
        elif self._x <= 0 and abs(self.x_ - n) < 1e-9:
            pos_list = [i + 0.5 for i in range(n)]
        elif self._x > 0:
            pos_list = [float(i + 1) for i in range(n)]
        else:
            pos_list = [float(i) for i in range(n)]
    else:
        pos_list = [float(p) for p in positions]
        if len(pos_list) != n:
            raise ValueError(f"positions length ({len(pos_list)}) must match sample count ({n})")

    profiles: list[tuple[np.ndarray, np.ndarray, float, float, float, float, float, float, float, float]] = []
    y_ext: list[float] = []
    for arr in samples_list:
        q1, med, q3 = (float(v) for v in np.percentile(arr, [25, 50, 75]))
        iqr = q3 - q1
        lo_f, hi_f = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        inside = arr[(arr >= lo_f) & (arr <= hi_f)]
        wlo = float(np.min(inside)) if inside.size else q1
        whi = float(np.max(inside)) if inside.size else q3
        mean_v = float(np.mean(arr))
        min_v, max_v = float(np.min(arr)), float(np.max(arr))
        if self.yscale == "log":
            log_arr = np.log10(arr)
            g_log, dens_log, _ = gaussian_kde_1d(log_arr, bandwidth=bandwidth, cut=float(cut), grid_size=grid_size)
            grid_y = 10.0 ** g_log
            dens = dens_log
        else:
            grid_y, dens, _ = gaussian_kde_1d(arr, bandwidth=bandwidth, cut=float(cut), grid_size=grid_size)
        profiles.append((grid_y, dens, q1, med, q3, wlo, whi, mean_v, min_v, max_v))
        y_ext.extend((float(grid_y[0]), float(grid_y[-1]), min_v, max_v))

    tip_spec = self._materializeTooltipSeq(tooltip)
    labels_arg = None if labels is None else list(labels)
    xb = self._makeXBounds(pos_list, bar_pad=True)
    yb = self._makeYBounds(y_ext, include_zero=False)
    if self._beginPlotOp(
        "addViolinPlot",
        ([a.tolist() for a in samples_list], pos_list),
        {
            "violin_width": violin_width,
            "side": side,
            "bandwidth": bandwidth,
            "cut": cut,
            "grid_size": grid_size,
            "color": color,
            "border": border,
            "thickness": thickness,
            "opacity": opacity,
            "show_box": show_box,
            "show_median": show_median,
            "show_means": show_means,
            "show_points": show_points,
            "jitter": jitter,
            "point_scale": point_scale,
            "labels": labels_arg,
            "x_rotation": x_rotation,
            "grid": grid,
            "label": label,
            "tooltip": tip_spec,
        },
        x_bounds=xb,
        y_bounds=yb,
    ):
        return

    self._internal_depth += 1
    try:
        is_auto_vw = self._isAutoSizeSpec(violin_width)
        eff_vw = self._resolveAutoBarWidth(pos_list, frac=0.66, max_px=72.0, min_px=10.0) if is_auto_vw else float(violin_width)  # type: ignore[arg-type]
        half_w = eff_vw / 2.0

        if color is None:
            base_color = self.nextColor()
            v_colors = [base_color] * n
        elif isinstance(color, str):
            if color == "cycle":
                v_colors = [self.nextColor() for _ in range(n)]
            else:
                v_colors = [color] * n
        else:
            c_seq = list(color)
            if not c_seq:
                raise ValueError("color sequence for addViolinPlot must not be empty")
            v_colors = [c_seq[i % len(c_seq)] for i in range(n)]

        ticks_drawn = False
        if labels_arg is not None and self._canAdjustAutoLayout():
            self.addTicksX(list(zip(pos_list, labels_arg)), rotation=x_rotation, grid=grid)
            ticks_drawn = True

        sid = self._nextSeriesId()
        tips_active = tip_spec is not False and (tip_spec is not None or self.tooltips)

        for i, (arr, (grid_y, dens, q1, med, q3, wlo, whi, mean_v, min_v, max_v), x_pos) in enumerate(
            zip(samples_list, profiles, pos_list)
        ):
            v_col = v_colors[i]
            edge_col = v_col if border is None else border
            d_max = float(np.max(dens)) if dens.size else 1.0
            norm_d = (dens / d_max) if d_max > 1e-15 else np.zeros_like(dens)

            (cx, _) = self.mapToCanvas(x_pos, med)
            cys = [float(self.mapToCanvas(x_pos, float(yv))[1]) for yv in grid_y]
            dxs = [float(nd) * half_w for nd in norm_d]

            if side == "both":
                right_side = [(cx + dx, cy) for dx, cy in zip(dxs, cys)]
                left_side = [(cx - dx, cy) for dx, cy in zip(reversed(dxs), reversed(cys))]
                poly_pts = right_side + left_side
            elif side == "right":
                poly_pts = [(cx, cys[0])] + [(cx + dx, cy) for dx, cy in zip(dxs, cys)] + [(cx, cys[-1])]
            else:
                poly_pts = [(cx, cys[0])] + [(cx - dx, cy) for dx, cy in zip(dxs, cys)] + [(cx, cys[-1])]

            before_v = len(self.contents)
            self.addPolygon(poly_pts, color=v_col, border=edge_col, thickness=thickness, opacity=opacity)
            self._recordObstacleRect(
                cx - (half_w if side != "right" else 0.0),
                min(cys),
                cx + (half_w if side != "left" else 0.0),
                max(cys),
            )

            spine_col = "#1e293b" if (border is None or border == "none") else border
            box_shift = 0.0 if side == "both" else (0.16 * half_w if side == "right" else -0.16 * half_w)
            bx_c = cx + box_shift
            if show_box:
                (_, cy_wlo) = self.mapToCanvas(x_pos, wlo)
                (_, cy_whi) = self.mapToCanvas(x_pos, whi)
                (_, cy_q1) = self.mapToCanvas(x_pos, q1)
                (_, cy_q3) = self.mapToCanvas(x_pos, q3)
                iqr_w = max(4.0, min(8.5, 0.16 * eff_vw))
                self.addLine(bx_c, cy_wlo, bx_c, cy_whi, color=spine_col, thickness=1.35)
                self.addRectangle(
                    height=max(1.5, abs(cy_q1 - cy_q3)),
                    width=iqr_w,
                    x=bx_c - iqr_w / 2.0,
                    y=min(cy_q1, cy_q3),
                    color=spine_col,
                    border=spine_col,
                    thickness=0.8,
                    corner_radius=iqr_w / 2.0,
                )
            if show_median:
                (_, cy_med) = self.mapToCanvas(x_pos, med)
                dot_r = max(2.2, min(3.6, 0.065 * eff_vw))
                self.addCircle(bx_c, cy_med, dot_r, color="#ffffff", border=spine_col, thickness=1.2)
            if show_means:
                (_, cy_mean) = self.mapToCanvas(x_pos, mean_v)
                m_r = max(2.4, min(3.8, 0.07 * eff_vw))
                self.addPolygon(
                    [(bx_c, cy_mean - m_r), (bx_c + m_r, cy_mean), (bx_c, cy_mean + m_r), (bx_c - m_r, cy_mean)],
                    color="#fbbf24",
                    border=spine_col,
                    thickness=1.0,
                )

            v_elems = "".join(str(x_el) for x_el in self.contents[before_v:])
            del self.contents[before_v:]

            has_lbl = labels_arg is not None and i < len(labels_arg)
            v_name = str(labels_arg[i]) if has_lbl else self._formatAxisValue("x", x_pos)
            tip_attrs = ""
            if tips_active:
                def_hdr = f"{label} \u00b7 {v_name}" if (label and has_lbl) else (v_name if has_lbl else (label or f"x = {v_name}"))
                lines_tip = [
                    f"median: {_format_tooltip_number(med)}",
                    f"Q1 \u2013 Q3: {_format_tooltip_number(q1)} \u2013 {_format_tooltip_number(q3)}",
                    f"min \u2013 max: {_format_tooltip_number(min_v)} \u2013 {_format_tooltip_number(max_v)}",
                    f"n: {int(arr.size)}",
                ]
                if show_means:
                    lines_tip.insert(2, f"mean: {_format_tooltip_number(mean_v)}")
                info = {
                    "i": i,
                    "x": x_pos,
                    "label": v_name,
                    "q1": q1,
                    "median": med,
                    "q3": q3,
                    "whislo": wlo,
                    "whishi": whi,
                    "mean": mean_v,
                    "min": min_v,
                    "max": max_v,
                    "n": int(arr.size),
                }
                hdr, body = self._resolveItemTooltip(tip_spec, i, info, def_hdr, "\n".join(lines_tip))
                if body:
                    (_, cy_med_xy) = self.mapToCanvas(x_pos, med)
                    tip_attrs = _tooltip_attrs(body, header=hdr, color=v_col, cls="sf-mark", series_id=sid, xy=(float(cx), float(cy_med_xy)))
            if not tip_attrs:
                tip_attrs = f' data-sf-s="{sid}"'
            self.contents.append(f"<g{tip_attrs}>{v_elems}</g>")

            if show_points:
                # Deterministic golden-ratio quasi-random horizontal jitter for clean raincloud/strip points
                j_max = float(jitter) * half_w
                phi = 0.6180339887498949
                for p_idx, pv in enumerate(arr):
                    u_j = ((p_idx * phi + 0.37 * (i + 1)) % 1.0)
                    if side == "left":
                        jx = cx + 0.14 * half_w + u_j * max(4.0, j_max)
                    elif side == "right":
                        jx = cx - 0.14 * half_w - u_j * max(4.0, j_max)
                    else:
                        jx = cx + (2.0 * u_j - 1.0) * j_max
                    (_, py_c) = self.mapToCanvas(x_pos, float(pv))
                    r_pt = 5.0 * float(point_scale)
                    self.addCircle(jx, py_c, r_pt, color=v_col, border="#ffffff", thickness=0.7, opacity=0.78)
                    self._recordObstacleCircle(jx, py_c, r_pt)
                    self._tagAttrLast(f' data-sf-s="{sid}"')

        if labels_arg is not None and not ticks_drawn:
            self.addTicksX(list(zip(pos_list, labels_arg)), rotation=x_rotation, grid=grid)

        if label is not None:
            self.legend_items.append(
                (label, {"type": "bar", "marker_type": "square", "marker_scale": 1, "color": v_colors[0], "sid": sid})
            )
    finally:
        self._internal_depth -= 1
        self._endPlotOp()
