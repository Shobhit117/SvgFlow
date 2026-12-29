"""Declarative zero-coordinate layouts (row, column, grid, group, Sugiyama DAG, swimlanes) for :class:`~svgflow.Flow`."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Literal, Mapping, Sequence
from xml.sax.saxutils import escape as xml_escape
import numpy as np

from ._palettes import Color, Directed, NodeShape, Number, Point, TextAnchor, TextBaseline, _parse_rgb_stop
from .vpsc import SeparationConstraint, VpscInfeasibleError, solve_vpsc

if TYPE_CHECKING:
    from .flow import Flow


# ------------------------------------------------------------------ #
# Automatic layout helpers (row, column, grid)
# ------------------------------------------------------------------ #

def _normalizeLayoutNode(
    self,
    spec: Any,
    used_ids: set[str],
    default_shape: NodeShape | None,
    shared_kwargs: Mapping[str, Any],
) -> dict[str, Any]:
    """Normalize a string, tuple or dict node entry into :meth:`addNode` keyword arguments."""
    cfg: dict[str, Any] = dict(shared_kwargs)
    if isinstance(spec, Mapping):
        cfg.update(spec)
        raw_label = cfg.get("label")
        raw_id = cfg.get("id", raw_label)
    elif isinstance(spec, tuple):
        if len(spec) == 2:
            raw_id, raw_label = spec
        elif len(spec) == 3:
            raw_id, raw_label, tip = spec
            cfg.setdefault("tooltip", tip)
        else:
            raise ValueError("tuple node specs must be (id, label) or (id, label, tooltip)")
    else:
        raw_label = spec
        raw_id = spec

    if raw_id is None:
        base_id = "node"
    elif isinstance(raw_id, (list, tuple)):
        base_id = "_".join(str(part) for part in raw_id)
    else:
        base_id = str(raw_id)

    node_id = base_id
    if not isinstance(spec, (Mapping, tuple)) or (isinstance(spec, Mapping) and "id" not in spec):
        seq = 2
        while node_id in self.nodes or node_id in used_ids:
            node_id = f"{base_id}_{seq}"
            seq += 1
    used_ids.add(node_id)

    cfg["id"] = node_id
    cfg["label"] = raw_label
    if "shape" not in cfg or cfg["shape"] is None:
        cfg["shape"] = default_shape
    return cfg

def _resolveLayoutShapeAndBox(
    self,
    cfg: dict[str, Any],
    *,
    max_auto_text_w: float | None = None,
    force_wrap: bool = False,
) -> tuple[NodeShape, float, float, bool]:
    """Compute ``(resolved_shape, width, height, is_auto)`` via :meth:`_computeNodeGeometry`."""
    s = self.style
    tsize = float(s.text_size if cfg.get("text_size") is None else cfg["text_size"])
    tstyle = s.text_style if cfg.get("text_style") is None else cfg["text_style"]
    is_tex = bool(cfg.get("latex", False))
    lbl = cfg.get("_orig_label", cfg.get("label"))
    cfg["_orig_label"] = lbl

    geom = self._computeNodeGeometry(
        cfg.get("shape"),
        lbl,
        tsize,
        tstyle,
        is_tex,
        max_auto_text_w=max_auto_text_w,
        force_wrap=force_wrap,
        for_layout=True,
    )
    cfg["label"] = geom["label"]
    return geom["resolved_shape"], float(geom["w"]), float(geom["h"]), bool(geom["is_auto"])

@staticmethod
def _unifyAutoShapes(
    entries: list[tuple[dict[str, Any], NodeShape, float, float, bool]],
) -> list[tuple[dict[str, Any], float, float]]:
    """Unify dimensions gently across auto-sized box nodes without bloating circles or specialty shapes."""
    box_ws = [
        w for _, sh, w, _, auto in entries
        if auto and not isinstance(sh, str) and sh[0] in ("rectangle", "stadium")
    ]
    box_hs = [
        h for _, sh, _, h, auto in entries
        if auto and not isinstance(sh, str) and sh[0] in ("rectangle", "stadium")
    ]
    if not box_ws or not box_hs:
        for cfg, sh, _, _, _ in entries:
            cfg["shape"] = sh
        return [(cfg, w, h) for cfg, _, w, h, _ in entries]
    uw, uh = max(box_ws), max(box_hs)
    out: list[tuple[dict[str, Any], float, float]] = []
    for cfg, sh, w, h, auto in entries:
        if not auto or isinstance(sh, str):
            cfg["shape"] = sh
            out.append((cfg, w, h))
            continue
        ntype = sh[0]
        if ntype == "rectangle":
            corner = sh[3] if len(sh) >= 4 else 0
            cfg["shape"] = ("rectangle", uh, uw, corner)
            out.append((cfg, uw, uh))
        elif ntype == "stadium":
            cfg["shape"] = ("stadium", uh, max(uw, uh))
            out.append((cfg, max(uw, uh), uh))
        else:
            cfg["shape"] = sh
            out.append((cfg, w, h))
    return out

@staticmethod
def _distributeExtents(
    sizes: Sequence[float],
    lo: float,
    hi: float,
    min_gaps: Sequence[float] | None = None,
) -> list[float]:
    """Place ``len(sizes)`` intervals across ``[lo, hi]`` with equal gaps (widening only gaps whose ``min_gaps`` exceed uniform spacing)."""
    n = len(sizes)
    if n == 0:
        return []
    if n == 1:
        return [0.5 * (lo + hi)]
    req_gaps = [0.0] * (n - 1) if min_gaps is None else [max(0.0, float(g)) for g in min_gaps]
    span = hi - lo
    tot_min = sum(sizes) + sum(req_gaps)
    if tot_min <= span + 1e-6:
        # Water-filling: keep all gaps strictly equal unless a specific min_gap exceeds uniform gap.
        final_gaps = [0.0] * (n - 1)
        free = set(range(n - 1))
        rem = max(0.0, span - sum(sizes))
        while free:
            uniform_g = rem / len(free)
            pinned = [i for i in free if req_gaps[i] > uniform_g + 1e-9]
            if not pinned:
                for i in free:
                    final_gaps[i] = uniform_g
                break
            for i in pinned:
                final_gaps[i] = req_gaps[i]
                rem = max(0.0, rem - req_gaps[i])
                free.remove(i)
        centers: list[float] = []
        cursor = lo
        for i, sz in enumerate(sizes):
            centers.append(cursor + sz / 2.0)
            if i < n - 1:
                cursor += sz + final_gaps[i]
        return centers
    # Constrained explicit range: scale proportionally while preserving minimum relative gaps.
    centers = []
    cursor = lo
    scale = span / max(tot_min, 1e-6) if span > 0 else 1.0
    for i, sz in enumerate(sizes):
        centers.append(cursor + 0.5 * sz * scale)
        if i < n - 1:
            cursor += (sz + req_gaps[i]) * scale
    return centers

def _emitNodeFromDict(self, cfg: dict[str, Any], x: float, y: float) -> str:
    """Invoke :meth:`addNode` from a normalized spec dictionary and return its node ID."""
    nid = str(cfg["id"])
    self.addNode(
        nid,
        x,
        y,
        shape=cfg.get("shape"),
        label=cfg.get("label"),
        color=cfg.get("color"),
        border=cfg.get("border"),
        thickness=cfg.get("thickness"),
        opacity=cfg.get("opacity", 1),
        text_color=cfg.get("text_color"),
        text_size=cfg.get("text_size"),
        text_style=cfg.get("text_style"),
        latex=bool(cfg.get("latex", False)),
        tooltip=cfg.get("tooltip"),
    )
    return nid

@staticmethod
def _resolveFlowGaps(
    spec: Number | Sequence[Number] | None,
    count: int,
    param_name: str,
) -> list[float] | None:
    """Normalize an optional scalar or per-corridor ``gap`` / ``col_gap`` / ``row_gap`` into ``count`` pixel values."""
    if spec is None:
        return None
    if isinstance(spec, (int, float, np.number)) and not isinstance(spec, bool):
        val = float(spec)
        if not math.isfinite(val) or val < 0.0:
            raise ValueError(f"{param_name} must be a non-negative finite number")
        return [val] * count
    if isinstance(spec, Sequence) and not isinstance(spec, (str, bytes)):
        if len(spec) != count:
            raise ValueError(f"{param_name} sequence must have {count} entries, got {len(spec)}")
        out: list[float] = []
        for item in spec:
            if isinstance(item, bool) or not isinstance(item, (int, float, np.number)):
                raise TypeError(f"{param_name} entries must be finite non-negative numbers")
            val = float(item)
            if not math.isfinite(val) or val < 0.0:
                raise ValueError(f"{param_name} entries must be non-negative finite numbers")
            out.append(val)
        return out
    raise TypeError(f"{param_name} must be a non-negative number, a sequence of {count} numbers, or None")

def addRow(
    self,
    nodes: Sequence[Any],
    *,
    y: Number | None = None,
    x_range: Point | None = None,
    pad: Number = 24,
    gap: Number | Sequence[Number] | None = None,
    connect: bool = True,
    directed: Directed = True,
    elbow: bool = False,
    edge_labels: Sequence[Any] | None = None,
    shape: NodeShape | None = "auto",
    uniform_size: bool = True,
    color: Color | None = None,
    border: Color | None = None,
    thickness: Number | None = None,
    text_color: Color | None = None,
    text_size: Number | None = None,
    latex: bool = False,
) -> list[str]:
    """Auto-size and place ``nodes`` horizontally with label- and arrow-aware gaps (or explicit ``gap`` px), returning node IDs."""
    items = list(nodes)
    if not items:
        return []
    n_gaps = max(len(items) - 1, 0)
    if edge_labels is not None and len(edge_labels) != n_gaps:
        raise ValueError("edge_labels must have len(nodes) - 1 entries")
    user_gaps = self._resolveFlowGaps(gap, n_gaps, "gap")
    shared = {
        k: v
        for k, v in {
            "color": color,
            "border": border,
            "thickness": thickness,
            "text_color": text_color,
            "text_size": text_size,
            "latex": latex if latex else None,
        }.items()
        if v is not None
    }
    s = self.style
    eff_tsize = float(s.text_size if text_size is None else text_size)
    eff_etsize = self._defaultEdgeTextSize() if text_size is None else round(0.875 * eff_tsize, 2)
    arrow_len = self._arrowLength(s.edge_thickness, s.arrow_size, s.arrow_style) if (connect and directed) else 0.0
    base_gap = (max(24.0, 1.45 * eff_tsize) + 0.6 * arrow_len) if connect else max(14.0, 0.9 * eff_tsize)
    min_gaps: list[float] = []
    max_lbl_h = 0.0
    for idx in range(max(len(items) - 1, 0)):
        elbl = edge_labels[idx] if edge_labels is not None else None
        lw, lh = self._measureEdgeLabelSpan(elbl, eff_etsize, None, latex) if elbl is not None else (0.0, 0.0)
        max_lbl_h = max(max_lbl_h, lh)
        lbl_gap = (lw + 1.25 * eff_etsize + 0.75 * arrow_len) if lw > 0 else 0.0
        min_gaps.append(max(base_gap, lbl_gap))

    used: set[str] = set()
    cfgs = [self._normalizeLayoutNode(item, used, shape, shared) for item in items]

    def _measure_with_wrap(wrap_w: float | None, force_w: bool) -> list[tuple[dict[str, Any], float, float]]:
        """Resolve and unify 1D row/column node shapes under candidate wrap width ``wrap_w``."""
        m_list = []
        for c_item in cfgs:
            c_copy = dict(c_item)
            sh_r, w_r, h_r, auto_r = self._resolveLayoutShapeAndBox(
                c_copy, max_auto_text_w=wrap_w, force_wrap=force_w
            )
            m_list.append((c_copy, sh_r, w_r, h_r, auto_r))
        if uniform_size:
            return self._unifyAutoShapes(m_list)
        for c_copy, sh_r, _, _, _ in m_list:
            c_copy["shape"] = sh_r
        return [(c_copy, w_r, h_r) for c_copy, _, w_r, h_r, _ in m_list]

    final = _measure_with_wrap(None, False)
    p = float(pad)
    if user_gaps is not None:
        min_gaps = list(user_gaps)
    else:
        for idx_g in range(len(min_gaps)):
            sh_a, sh_b = final[idx_g][0].get("shape"), final[idx_g + 1][0].get("shape")
            d_cnt = (1 if isinstance(sh_a, tuple) and sh_a and sh_a[0] == "diamond" else 0) + (
                1 if isinstance(sh_b, tuple) and sh_b and sh_b[0] == "diamond" else 0
            )
            if d_cnt >= 2:
                min_gaps[idx_g] = max(min_gaps[idx_g], 5.4 * eff_tsize)
            elif d_cnt == 1:
                min_gaps[idx_g] = max(min_gaps[idx_g], 4.2 * eff_tsize)

    if x_range is None and self._auto_width:
        nat_gaps = list(min_gaps) if user_gaps is not None else [max(mg, 3.5 * eff_tsize) for mg in min_gaps]
        nat_w = round(sum(w for _, w, _ in final) + sum(nat_gaps) + 2.0 * p, 2)
        self._base_width = nat_w
        self.width = nat_w
        self._auto_width = False

    x_lo, x_hi = (p, float(self.width) - p) if x_range is None else (float(x_range[0]), float(x_range[1]))
    avail_span = x_hi - x_lo
    req_span = sum(w for _, w, _ in final) + sum(min_gaps)

    if req_span > avail_span + 0.5 and len(items) >= 1:
        if user_gaps is None:
            # Try wrapping long node labels more compactly first before expanding canvas width.
            per_node_budget = max(68.0, (avail_span - sum(min_gaps)) / len(items) - 2.2 * eff_tsize)
            wrapped_try = _measure_with_wrap(per_node_budget, True)
            if sum(w for _, w, _ in wrapped_try) < sum(w for _, w, _ in final) - 1.0:
                final = wrapped_try
                req_span = sum(w for _, w, _ in final) + sum(min_gaps)
        if req_span > avail_span + 0.5 and x_range is None and self.auto_bounds:
            new_w = round(req_span + 2.0 * p, 2)
            self._base_width = new_w
            self.width = new_w
            x_hi = new_w - p

    max_node_h = max((h for _, _, h in final), default=44.0)
    lbl_headroom = (max_lbl_h + float(s.label_gap) * eff_etsize + 4.0) if max_lbl_h > 0 else 0.0
    req_h = max_node_h + 2.0 * p + lbl_headroom
    if y is None and (self._auto_height or (self.auto_bounds and req_h > float(self.height) + 0.5)):
        new_h = round(req_h, 2)
        self._base_height = new_h
        self.height = new_h
        self._auto_height = False

    self._used_auto_layout = True
    cy = float((float(self.height) + lbl_headroom * 0.4) / 2.0 if y is None else y)
    if x_range is None and len(final) >= 2:
        cap_gaps = list(min_gaps) if user_gaps is not None else [max(mg, 7.2 * eff_tsize) for mg in min_gaps]
        max_r_span = sum(w for _, w, _ in final) + sum(cap_gaps)
        if (x_hi - x_lo) > max_r_span + 1.0:
            mid_x = 0.5 * (x_lo + x_hi)
            x_lo, x_hi = mid_x - 0.5 * max_r_span, mid_x + 0.5 * max_r_span
    xs = self._distributeExtents([w for _, w, _ in final], x_lo, x_hi, min_gaps=min_gaps)
    with self.batch():
        ids = [self._emitNodeFromDict(cfg, cx, cy) for (cfg, _, _), cx in zip(final, xs)]
        if connect and len(ids) >= 2:
            for idx, (u, v) in enumerate(zip(ids, ids[1:])):
                elbl = edge_labels[idx] if edge_labels is not None else None
                if elbow:
                    self.addElbowEdge(u, v, label=elbl, directed=directed)
                else:
                    self.addEdge(u, v, label=elbl, directed=directed)
    return ids

def addColumn(
    self,
    nodes: Sequence[Any],
    *,
    x: Number | None = None,
    y_range: Point | None = None,
    pad: Number = 24,
    gap: Number | Sequence[Number] | None = None,
    connect: bool = True,
    directed: Directed = True,
    elbow: bool = False,
    edge_labels: Sequence[Any] | None = None,
    shape: NodeShape | None = "auto",
    uniform_size: bool = True,
    color: Color | None = None,
    border: Color | None = None,
    thickness: Number | None = None,
    text_color: Color | None = None,
    text_size: Number | None = None,
    latex: bool = False,
) -> list[str]:
    """Auto-size and place ``nodes`` vertically top-to-bottom with label- and arrow-aware gaps (or explicit ``gap`` px)."""
    items = list(nodes)
    if not items:
        return []
    n_gaps = max(len(items) - 1, 0)
    if edge_labels is not None and len(edge_labels) != n_gaps:
        raise ValueError("edge_labels must have len(nodes) - 1 entries")
    user_gaps = self._resolveFlowGaps(gap, n_gaps, "gap")
    shared = {
        k: v
        for k, v in {
            "color": color,
            "border": border,
            "thickness": thickness,
            "text_color": text_color,
            "text_size": text_size,
            "latex": latex if latex else None,
        }.items()
        if v is not None
    }
    s = self.style
    eff_tsize = float(s.text_size if text_size is None else text_size)
    eff_etsize = self._defaultEdgeTextSize() if text_size is None else round(0.875 * eff_tsize, 2)
    arrow_len = self._arrowLength(s.edge_thickness, s.arrow_size, s.arrow_style) if (connect and directed) else 0.0
    base_gap = (max(24.0, 1.5 * eff_tsize) + 0.6 * arrow_len) if connect else max(14.0, 0.9 * eff_tsize)
    min_gaps: list[float] = []
    max_side_lbl_w = 0.0
    for idx in range(max(len(items) - 1, 0)):
        elbl = edge_labels[idx] if edge_labels is not None else None
        lw, lh = self._measureEdgeLabelSpan(elbl, eff_etsize, None, latex) if elbl is not None else (0.0, 0.0)
        if elbow and lw > 0:
            max_side_lbl_w = max(max_side_lbl_w, lw + float(s.label_gap) * eff_etsize + 8.0)
            lbl_v = lh + 1.0 * eff_etsize + 0.6 * arrow_len
        elif lw > 0:
            lbl_v = lw + 1.2 * eff_etsize + 0.6 * arrow_len
        else:
            lbl_v = 0.0
        min_gaps.append(max(base_gap, lbl_v))

    used: set[str] = set()
    measured = []
    for item in items:
        cfg = self._normalizeLayoutNode(item, used, shape, shared)
        sh, w, h, auto = self._resolveLayoutShapeAndBox(cfg)
        measured.append((cfg, sh, w, h, auto))
    if uniform_size:
        final = self._unifyAutoShapes(measured)
    else:
        for cfg, sh, _, _, _ in measured:
            cfg["shape"] = sh
        final = [(cfg, w, h) for cfg, _, w, h, _ in measured]

    if user_gaps is not None:
        min_gaps = list(user_gaps)
    else:
        for idx_g in range(len(min_gaps)):
            sh_a, sh_b = final[idx_g][0].get("shape"), final[idx_g + 1][0].get("shape")
            d_cnt = (1 if isinstance(sh_a, tuple) and sh_a and sh_a[0] == "diamond" else 0) + (
                1 if isinstance(sh_b, tuple) and sh_b and sh_b[0] == "diamond" else 0
            )
            if d_cnt >= 2:
                min_gaps[idx_g] = max(min_gaps[idx_g], 4.4 * eff_tsize)
            elif d_cnt == 1:
                min_gaps[idx_g] = max(min_gaps[idx_g], 3.2 * eff_tsize)

    p = float(pad)
    max_node_w = max((w for _, w, _ in final), default=80.0)
    req_w = max_node_w + 2.0 * p + 2.0 * max_side_lbl_w
    if x is None and (self._auto_width or (self.auto_bounds and req_w > float(self.width) + 0.5)):
        new_w = round(req_w, 2)
        self._base_width = new_w
        self.width = new_w
        self._auto_width = False

    if y_range is None and self._auto_height:
        nat_gaps = list(min_gaps) if user_gaps is not None else [max(mg, 2.2 * eff_tsize) for mg in min_gaps]
        nat_h = round(sum(h for _, _, h in final) + sum(nat_gaps) + 2.0 * p, 2)
        self._base_height = nat_h
        self.height = nat_h
        self._auto_height = False

    y_lo, y_hi = (p, float(self.height) - p) if y_range is None else (float(y_range[0]), float(y_range[1]))
    req_span = sum(h for _, _, h in final) + sum(min_gaps)
    if req_span > (y_hi - y_lo) + 0.5 and y_range is None and self.auto_bounds:
        new_h = round(req_span + 2.0 * p, 2)
        self._base_height = new_h
        self.height = new_h
        y_hi = new_h - p

    self._used_auto_layout = True
    cx = float(self.width / 2.0 if x is None else x)
    if y_range is None and len(final) >= 2:
        cap_cgaps = list(min_gaps) if user_gaps is not None else [max(mg, 5.0 * eff_tsize) for mg in min_gaps]
        max_c_span = sum(h for _, _, h in final) + sum(cap_cgaps)
        if (y_hi - y_lo) > max_c_span + 1.0:
            mid_y = 0.5 * (y_lo + y_hi)
            y_lo, y_hi = mid_y - 0.5 * max_c_span, mid_y + 0.5 * max_c_span
    ys = self._distributeExtents([h for _, _, h in final], y_lo, y_hi, min_gaps=min_gaps)
    with self.batch():
        ids = [self._emitNodeFromDict(cfg, cx, cy) for (cfg, _, _), cy in zip(final, ys)]
        if connect and len(ids) >= 2:
            for idx, (u, v) in enumerate(zip(ids, ids[1:])):
                elbl = edge_labels[idx] if edge_labels is not None else None
                if elbow:
                    self.addElbowEdge(u, v, label=elbl, directed=directed)
                else:
                    self.addEdge(u, v, label=elbl, directed=directed)
    return ids

def addGrid(
    self,
    grid: Sequence[Sequence[Any]],
    *,
    pad: Number = 24,
    gap: Number | None = None,
    col_gap: Number | Sequence[Number] | None = None,
    row_gap: Number | Sequence[Number] | None = None,
    x_range: Point | None = None,
    y_range: Point | None = None,
    connect: Literal["rows", "cols"] | Sequence[tuple[Any, ...]] | bool | None = None,
    directed: Directed = True,
    elbow: bool = False,
    shape: NodeShape | None = "auto",
    uniform_size: bool = True,
    color: Color | None = None,
    border: Color | None = None,
    thickness: Number | None = None,
    text_color: Color | None = None,
    text_size: Number | None = None,
    latex: bool = False,
) -> list[list[str | None]]:
    """Auto-size and place a 2D ``rows x cols`` matrix of nodes (``None`` leaves empty cells)."""
    rows_list = [list(r) for r in grid]
    if not rows_list or not any(rows_list):
        return []
    nrows = len(rows_list)
    ncols = max(len(r) for r in rows_list)
    for r in rows_list:
        if len(r) < ncols:
            r.extend([None] * (ncols - len(r)))
    user_cgaps = self._resolveFlowGaps(
        gap if col_gap is None else col_gap,
        max(ncols - 1, 0),
        "col_gap" if col_gap is not None else "gap",
    )
    user_rgaps = self._resolveFlowGaps(
        gap if row_gap is None else row_gap,
        max(nrows - 1, 0),
        "row_gap" if row_gap is not None else "gap",
    )

    if connect not in (None, False, True, "rows", "cols") and not (
        isinstance(connect, Sequence) and not isinstance(connect, (str, bytes))
    ):
        raise ValueError("connect must be None, False, True/'rows', 'cols', or a sequence of (u, v[, label]) tuples")
    explicit_edges: list[tuple[str, str, Any]] = []
    if isinstance(connect, Sequence) and not isinstance(connect, (str, bytes)):
        for edge in connect:
            if len(edge) == 2:
                explicit_edges.append((str(edge[0]), str(edge[1]), None))
            elif len(edge) == 3:
                explicit_edges.append((str(edge[0]), str(edge[1]), edge[2]))
            else:
                raise ValueError("each connect edge tuple must be (u, v) or (u, v, label)")

    shared = {
        k: v
        for k, v in {
            "color": color,
            "border": border,
            "thickness": thickness,
            "text_color": text_color,
            "text_size": text_size,
            "latex": latex if latex else None,
        }.items()
        if v is not None
    }
    used: set[str] = set()
    coords: list[tuple[int, int]] = []
    cfgs: list[dict[str, Any]] = []
    id_to_rc: dict[str, tuple[int, int]] = {}
    for r_idx in range(nrows):
        for c_idx in range(ncols):
            cell = rows_list[r_idx][c_idx]
            if cell is None:
                continue
            cfg = self._normalizeLayoutNode(cell, used, shape, shared)
            coords.append((r_idx, c_idx))
            cfgs.append(cfg)
            id_to_rc[str(cfg["id"])] = (r_idx, c_idx)

    if not cfgs:
        return [[None] * ncols for _ in range(nrows)]

    s = self.style
    eff_tsize = float(s.text_size if text_size is None else text_size)
    eff_etsize = self._defaultEdgeTextSize() if text_size is None else round(0.875 * eff_tsize, 2)
    arrow_len = self._arrowLength(s.edge_thickness, s.arrow_size, s.arrow_style) if directed else 0.0
    has_edges = bool(connect)
    base_col_gap = (max(36.0, 2.8 * eff_tsize) + 0.6 * arrow_len) if has_edges else max(42.0, 3.5 * eff_tsize)
    base_row_gap = (max(26.0, 1.75 * eff_tsize) + 0.5 * arrow_len) if has_edges else max(28.0, 2.2 * eff_tsize)
    col_min_gaps = [base_col_gap] * max(ncols - 1, 0)
    row_min_gaps = [base_row_gap] * max(nrows - 1, 0)

    for u_id, v_id, elbl in explicit_edges:
        if elbl is None or u_id not in id_to_rc or v_id not in id_to_rc:
            continue
        lw, lh = self._measureEdgeLabelSpan(elbl, eff_etsize, None, latex)
        if lw <= 0 and lh <= 0:
            continue
        ru, cu = id_to_rc[u_id]
        rv, cv = id_to_rc[v_id]
        if cu != cv:
            c0, c1 = min(cu, cv), max(cu, cv)
            per_gap = (lw + 1.3 * eff_etsize + 0.75 * arrow_len) / (c1 - c0)
            for cg in range(c0, c1):
                col_min_gaps[cg] = max(col_min_gaps[cg], per_gap)
            if ru == rv and ru > 0:
                row_min_gaps[ru - 1] = max(row_min_gaps[ru - 1], lh + 1.1 * eff_etsize)
        elif ru != rv:
            r0, r1 = min(ru, rv), max(ru, rv)
            v_need = ((lh + 1.0 * eff_etsize) if elbow else (lw + 1.2 * eff_etsize)) + 0.6 * arrow_len
            per_rgap = v_need / (r1 - r0)
            for rg in range(r0, r1):
                row_min_gaps[rg] = max(row_min_gaps[rg], per_rgap)

    def _measure_grid(wrap_w: float | None, force_w: bool) -> tuple[list[tuple[dict[str, Any], float, float]], list[float], list[float]]:
        """Resolve 2D grid node boxes and per-column/per-row max spans under ``wrap_w``."""
        m_list = []
        for c_item in cfgs:
            c_copy = dict(c_item)
            sh_r, w_r, h_r, auto_r = self._resolveLayoutShapeAndBox(
                c_copy, max_auto_text_w=wrap_w, force_wrap=force_w
            )
            m_list.append((c_copy, sh_r, w_r, h_r, auto_r))
        if uniform_size:
            fin = self._unifyAutoShapes(m_list)
        else:
            for c_copy, sh_r, _, _, _ in m_list:
                c_copy["shape"] = sh_r
            fin = [(c_copy, w_r, h_r) for c_copy, _, w_r, h_r, _ in m_list]
        c_ws = [0.0] * ncols
        r_hs = [0.0] * nrows
        for (ri, ci), (_, wr, hr) in zip(coords, fin):
            c_ws[ci] = max(c_ws[ci], wr)
            r_hs[ri] = max(r_hs[ri], hr)
        def_w = max(c_ws) if any(c_ws) else 80.0
        def_h = max(r_hs) if any(r_hs) else 44.0
        c_ws = [wr if wr > 0 else def_w for wr in c_ws]
        r_hs = [hr if hr > 0 else def_h for hr in r_hs]
        return fin, c_ws, r_hs

    final, col_ws, row_hs = _measure_grid(None, False)
    p = float(pad)

    # Widen tip-to-tip gaps where diamond nodes face adjacent rows or columns so
    # cardinal vertices, arrowheads, and side labels never crowd each other.
    cell_types: dict[tuple[int, int], str] = {}
    for (ri, ci), (cfg_f, _, _) in zip(coords, final):
        sh_f = cfg_f.get("shape")
        cell_types[(ri, ci)] = sh_f[0] if isinstance(sh_f, tuple) and sh_f else str(sh_f or "")
    for rg in range(max(nrows - 1, 0)):
        max_d_stack = max(
            (
                (1 if cell_types.get((rg, ci)) == "diamond" else 0)
                + (1 if cell_types.get((rg + 1, ci)) == "diamond" else 0)
                for ci in range(ncols)
            ),
            default=0,
        )
        if max_d_stack >= 2:
            row_min_gaps[rg] = max(row_min_gaps[rg], 4.6 * eff_tsize)
        elif max_d_stack == 1:
            row_min_gaps[rg] = max(row_min_gaps[rg], 3.9 * eff_tsize)
    for cg in range(max(ncols - 1, 0)):
        max_d_pair = max(
            (
                (1 if cell_types.get((ri, cg)) == "diamond" else 0)
                + (1 if cell_types.get((ri, cg + 1)) == "diamond" else 0)
                for ri in range(nrows)
            ),
            default=0,
        )
        if max_d_pair >= 2:
            col_min_gaps[cg] = max(col_min_gaps[cg], 6.0 * eff_tsize)
        elif max_d_pair == 1:
            col_min_gaps[cg] = max(col_min_gaps[cg], 5.5 * eff_tsize)

    if user_cgaps is not None:
        col_min_gaps = list(user_cgaps)
    if user_rgaps is not None:
        row_min_gaps = list(user_rgaps)

    if x_range is None and self._auto_width:
        nat_cgaps = list(col_min_gaps) if user_cgaps is not None else [max(g, 5.2 * eff_tsize) for g in col_min_gaps]
        nat_w = round(sum(col_ws) + sum(nat_cgaps) + 2.0 * p, 2)
        self._base_width = nat_w
        self.width = nat_w
        self._auto_width = False

    if y_range is None and self._auto_height:
        nat_rgaps = list(row_min_gaps) if user_rgaps is not None else [max(g, 3.5 * eff_tsize) for g in row_min_gaps]
        nat_h = round(sum(row_hs) + sum(nat_rgaps) + 2.0 * p, 2)
        self._base_height = nat_h
        self.height = nat_h
        self._auto_height = False

    x_lo, x_hi = (p, float(self.width) - p) if x_range is None else (float(x_range[0]), float(x_range[1]))
    y_lo, y_hi = (p, float(self.height) - p) if y_range is None else (float(y_range[0]), float(y_range[1]))

    req_w_span = sum(col_ws) + sum(col_min_gaps)
    if req_w_span > (x_hi - x_lo) + 0.5 and ncols >= 1:
        if user_cgaps is None:
            budget_w = max(68.0, ((x_hi - x_lo) - sum(col_min_gaps)) / ncols - 2.2 * eff_tsize)
            fin_try, cw_try, rh_try = _measure_grid(budget_w, True)
            if sum(cw_try) < sum(col_ws) - 1.0:
                final, col_ws, row_hs = fin_try, cw_try, rh_try
                req_w_span = sum(col_ws) + sum(col_min_gaps)
        if req_w_span > (x_hi - x_lo) + 0.5 and x_range is None and self.auto_bounds:
            new_w = round(req_w_span + 2.0 * p, 2)
            self._base_width = new_w
            self.width = new_w
            x_hi = new_w - p

    req_h_span = sum(row_hs) + sum(row_min_gaps)
    if req_h_span > (y_hi - y_lo) + 0.5 and y_range is None and self.auto_bounds:
        new_h = round(req_h_span + 2.0 * p, 2)
        self._base_height = new_h
        self.height = new_h
        y_hi = new_h - p

    self._used_auto_layout = True
    if x_range is None and ncols >= 2:
        cap_gx = list(col_min_gaps) if user_cgaps is not None else [max(g, 7.2 * eff_tsize) for g in col_min_gaps]
        max_gx_span = sum(col_ws) + sum(cap_gx)
        if (x_hi - x_lo) > max_gx_span + 1.0:
            mid_gx = 0.5 * (x_lo + x_hi)
            x_lo, x_hi = mid_gx - 0.5 * max_gx_span, mid_gx + 0.5 * max_gx_span
    if y_range is None and nrows >= 2:
        cap_gy = list(row_min_gaps) if user_rgaps is not None else [max(g, 5.4 * eff_tsize) for g in row_min_gaps]
        max_gy_span = sum(row_hs) + sum(cap_gy)
        if (y_hi - y_lo) > max_gy_span + 1.0:
            mid_gy = 0.5 * (y_lo + y_hi)
            y_lo, y_hi = mid_gy - 0.5 * max_gy_span, mid_gy + 0.5 * max_gy_span

    col_xs = self._distributeExtents(col_ws, x_lo, x_hi, min_gaps=col_min_gaps)
    row_ys = self._distributeExtents(row_hs, y_lo, y_hi, min_gaps=row_min_gaps)

    id_grid: list[list[str | None]] = [[None] * ncols for _ in range(nrows)]
    with self.batch():
        for (r_idx, c_idx), (cfg, _, _) in zip(coords, final):
            id_grid[r_idx][c_idx] = self._emitNodeFromDict(cfg, col_xs[c_idx], row_ys[r_idx])

        def link_pair(u: str, v: str, lbl: Any = None) -> None:
            """Connect two grid nodes with either an elbow or straight edge."""
            if elbow:
                self.addElbowEdge(u, v, label=lbl, directed=directed)
            else:
                self.addEdge(u, v, label=lbl, directed=directed)

        if connect == "rows" or connect is True:
            for r_idx in range(nrows):
                present = [nid for nid in id_grid[r_idx] if nid is not None]
                for u, v in zip(present, present[1:]):
                    link_pair(u, v)
        elif connect == "cols":
            for c_idx in range(ncols):
                present = [id_grid[r_idx][c_idx] for r_idx in range(nrows) if id_grid[r_idx][c_idx] is not None]
                for u, v in zip(present, present[1:]):
                    link_pair(u, v)
        elif explicit_edges:
            for u_id, v_id, elbl in explicit_edges:
                link_pair(u_id, v_id, elbl)
    return id_grid

# ------------------------------------------------------------------ #
# Subgraph containers (addGroup), swimlanes (addSwimlanes), and
# automatic Sugiyama DAG layering (addDag)
# ------------------------------------------------------------------ #

def _isDarkFlowTheme(self) -> bool:
    """Return True when the active FlowStyle/background uses a dark palette."""
    for col in (self.background, self.style.node_color):
        if col and isinstance(col, str) and col != "none" and not col.startswith("url("):
            try:
                r, g, b = _parse_rgb_stop(col)
                return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0 < 0.35
            except ValueError:
                continue
    return False

def _resolveGroupPalette(
    self,
    color: Color | None,
    border: Color | None,
    text_color: Color | None,
    *,
    variant: int = 0,
    semi_transparent: bool = False,
) -> tuple[Color, Color, Color, Color]:
    """Return ``(fill_color, border_color, header_band_fill, title_color)`` harmonized with :attr:`style`."""
    s = self.style
    dark = self._isDarkFlowTheme()
    try:
        br, bg, bb = _parse_rgb_stop(str(s.node_border))
    except ValueError:
        br, bg, bb = (100, 116, 139) if dark else (51, 65, 85)
    try:
        nr, ng, nb = _parse_rgb_stop(str(s.node_color))
    except ValueError:
        nr, ng, nb = (30, 41, 59) if dark else (248, 250, 252)

    def _mix(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> str:
        """Linearly blend two RGB triples by ``t`` into a ``#rrggbb`` string."""
        r = int(round(c1[0] * (1.0 - t) + c2[0] * t))
        g = int(round(c1[1] * (1.0 - t) + c2[1] * t))
        b = int(round(c1[2] * (1.0 - t) + c2[2] * t))
        return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"

    if dark:
        try:
            base_c = _parse_rgb_stop(str(self.background)) if self.background else (int(nr * 0.55), int(ng * 0.55), int(nb * 0.55))
        except ValueError:
            base_c = (int(nr * 0.55), int(ng * 0.55), int(nb * 0.55))
        if semi_transparent:
            t_fill = 0.42 if (variant % 2 == 0) else 0.56
        else:
            t_fill = 0.24 if (variant % 2 == 0) else 0.34
        def_fill = _mix(base_c, (nr, ng, nb), t_fill)
        def_border = _mix((nr, ng, nb), (br, bg, bb), 0.58)
        band_fill = _mix(base_c, (br, bg, bb), 0.26)
    else:
        white = (255, 255, 255)
        if semi_transparent:
            t_fill = 0.19 if (variant % 2 == 0) else 0.29
        else:
            t_fill = 0.08 if (variant % 2 == 0) else 0.13
        def_fill = _mix(white, (br, bg, bb), t_fill)
        def_border = _mix(white, (br, bg, bb), 0.52)
        band_fill = _mix(white, (br, bg, bb), 0.17)

    eff_fill = def_fill if color is None else color
    eff_border = def_border if border is None else border
    if color is not None and isinstance(color, str) and color != "none" and not color.startswith("url("):
        try:
            cr, cg, cb = _parse_rgb_stop(color)
            band_fill = _mix((cr, cg, cb), (br, bg, bb), 0.18 if dark else 0.12)
        except ValueError:
            pass
    eff_text = (s.text_color if text_color is None else text_color)
    return eff_fill, eff_border, band_fill, eff_text

def _insertBackgroundGroupMarkup(
    self,
    svg_group: str,
    record: dict[str, Any],
    svg_header: str | None = None,
) -> None:
    """Insert ``svg_group`` behind all group headers and nodes/edges, and ``svg_header`` above all group backgrounds."""
    area = float(record["area"])
    r_members = record.get("members") or frozenset()
    r_box = record["box"]
    bg_cursor = getattr(self, "_group_bg_cursor", self._group_cursor)
    bg_ins = bg_cursor
    for g in self._groups:
        g_members = g.get("members") or frozenset()
        is_nested_outer = bool(g_members and r_members and g_members.issubset(r_members) and g_members != r_members)
        is_overlapping_larger = (
            self._boxOverlapArea(r_box, g["box"]) > 1e-3 and float(g["area"]) < area - 1e-3
        )
        if is_nested_outer or is_overlapping_larger:
            bg_ins = min(bg_ins, int(g["content_idx"]))

    self.contents.insert(bg_ins, svg_group)
    self._group_bg_cursor = bg_cursor + 1
    self._group_cursor += 1
    for g in self._groups:
        if int(g["content_idx"]) >= bg_ins:
            g["content_idx"] = int(g["content_idx"]) + 1
        h_idx = g.get("header_content_idx")
        if h_idx is not None and int(h_idx) >= bg_ins:
            g["header_content_idx"] = int(h_idx) + 1
    for rec in self._elbow_records:
        if int(rec["content_start"]) >= bg_ins:
            rec["content_start"] = int(rec["content_start"]) + 1
        if int(rec["content_end"]) >= bg_ins:
            rec["content_end"] = int(rec["content_end"]) + 1
    record["content_idx"] = bg_ins

    if svg_header:
        hdr_ins = self._group_cursor
        for g in self._groups:
            h_idx = g.get("header_content_idx")
            if h_idx is not None and int(g["content_idx"]) > bg_ins:
                hdr_ins = min(hdr_ins, int(h_idx))
        self.contents.insert(hdr_ins, svg_header)
        self._group_cursor += 1
        for g in self._groups:
            h_idx = g.get("header_content_idx")
            if h_idx is not None and int(h_idx) >= hdr_ins:
                g["header_content_idx"] = int(h_idx) + 1
        for rec in self._elbow_records:
            if int(rec["content_start"]) >= hdr_ins:
                rec["content_start"] = int(rec["content_start"]) + 1
            if int(rec["content_end"]) >= hdr_ins:
                rec["content_end"] = int(rec["content_end"]) + 1
        record["header_content_idx"] = hdr_ins
    else:
        record["header_content_idx"] = None

    self._groups.append(record)

@staticmethod
def _unpackGroupPad(pad: Number | Sequence[Number]) -> tuple[float, float, float, float]:
    """Normalize scalar, 2-tuple ``(px, py)``, or 4-tuple ``(l, t, r, b)`` padding."""
    if isinstance(pad, (int, float, np.number)) and not isinstance(pad, bool):
        v = float(pad)
        if v < 0.0 or not math.isfinite(v):
            raise ValueError("pad must be a non-negative finite number")
        return (v, v, v, v)
    if isinstance(pad, Sequence) and not isinstance(pad, (str, bytes)):
        vals = [float(x) for x in pad]
        if any(v < 0.0 or not math.isfinite(v) for v in vals):
            raise ValueError("pad values must be non-negative finite numbers")
        if len(vals) == 2:
            return (vals[0], vals[1], vals[0], vals[1])
        if len(vals) == 4:
            return (vals[0], vals[1], vals[2], vals[3])
    raise ValueError("pad must be a non-negative number, (pad_x, pad_y), or (left, top, right, bottom)")

def addGroup(
    self,
    nodes: Sequence[str] = (),
    label: Any | None = None,
    *,
    id: str | None = None,
    pad: Number | Sequence[Number] = 18,
    header_align: Literal["left", "center", "right"] = "left",
    header_band: bool = False,
    color: Color | None = None,
    border: Color | None = None,
    thickness: Number = 1.5,
    dashed: bool | str = False,
    corner_radius: Number = 12,
    opacity: Number = 1.0,
    fill_opacity: Number | None = None,
    text_color: Color | None = None,
    text_size: Number | None = None,
    text_style: str | None = "bold",
    latex: bool = False,
    avoid_non_members: bool = True,
    box: tuple[Number, Number, Number, Number] | None = None,
    tooltip: str | tuple[str | None, str] | None = None,
) -> tuple[float, float, float, float]:
    """Draw a background subgraph container around ``nodes`` (and/or nested group IDs) and return ``(x0, y0, x1, y1)``.

    Containers always render behind nodes and edges (with larger outer groups
    automatically layered behind nested inner groups), reserve headroom for
    ``label``, and integrate with obstacle-aware elbow routing so external
    non-member arrows detour cleanly around the group when ``avoid_non_members=True``.
    """
    if id is not None and id in self.groups:
        raise KeyError(f"another group with id: {id} already exists")
    if header_align not in ("left", "center", "right"):
        raise ValueError(f"header_align must be 'left', 'center', or 'right', got {header_align!r}")

    pad_l, pad_t, pad_r, pad_b = self._unpackGroupPad(pad)
    member_nodes: set[str] = set()
    member_boxes: list[tuple[float, float, float, float]] = []

    for item_id in nodes:
        key = str(item_id)
        if key in self.nodes:
            member_nodes.add(key)
            member_boxes.append(self._nodeBBox(key, pad=0.0))
        elif key in self.groups:
            sub = self.groups[key]
            member_nodes.update(sub["members"])
            member_boxes.append(sub["box"])
        else:
            raise KeyError(f"node or group {key!r} does not exist")

    if box is not None:
        gx0, gy0, gx1, gy1 = float(box[0]), float(box[1]), float(box[2]), float(box[3])
    else:
        if not member_boxes:
            raise ValueError("addGroup requires at least one node/group ID in nodes (or an explicit box=...)")
        gx0 = min(b[0] for b in member_boxes) - pad_l
        gy0 = min(b[1] for b in member_boxes) - pad_t
        gx1 = max(b[2] for b in member_boxes) + pad_r
        gy1 = max(b[3] for b in member_boxes) + pad_b

    s = self.style
    eff_tsize = float(round(0.92 * float(s.text_size), 2) if text_size is None else text_size)
    auto_semi = fill_opacity is None and color is None
    eff_fill, eff_border, band_fill, eff_tcol = self._resolveGroupPalette(
        color, border, text_color, variant=len(self._groups), semi_transparent=auto_semi
    )
    eff_fill_op = (
        (0.48 if self._isDarkFlowTheme() else 0.44)
        if auto_semi
        else fill_opacity
    )

    header_h = 0.0
    tw = th = 0.0
    has_label = label is not None and str(label) != ""
    if has_label:
        tw, th = self._measureEdgeLabelSpan(label, eff_tsize, text_style, latex)
        header_h = th + (14.0 if header_band else 10.0)
        if box is None:
            gy0 -= header_h
            min_w = tw + 24.0
            cur_w = gx1 - gx0
            if cur_w < min_w:
                extra_w = 0.5 * (min_w - cur_w)
                gx0 -= extra_w
                gx1 += extra_w

    gw = max(8.0, gx1 - gx0)
    gh = max(8.0, gy1 - gy0)
    gx1 = gx0 + gw
    gy1 = gy0 + gh
    rx = max(0.0, min(float(corner_radius), 0.5 * gw, 0.5 * gh))

    saved_len = len(self.contents)
    dash_attr = ""
    if dashed is True:
        dash_attr = ' stroke-dasharray="6,4"'
    elif isinstance(dashed, str) and dashed.strip():
        dash_attr = f' stroke-dasharray="{xml_escape(dashed.strip())}"'
    fill_op_attr = f' fill-opacity="{float(eff_fill_op):.3f}"' if eff_fill_op is not None else ""
    band_op_attr = f' fill-opacity="{min(1.0, float(eff_fill_op) + 0.16):.3f}"' if eff_fill_op is not None else ""

    self.contents.append(
        f'<rect x="{gx0:.2f}" y="{gy0:.2f}" width="{gw:.2f}" height="{gh:.2f}" rx="{rx:.2f}"'
        f' fill="{eff_fill}"{fill_op_attr} stroke="{eff_border}" stroke-width="{float(thickness):.2f}"'
        f'{dash_attr} opacity="{float(opacity):.3f}"/>'
    )

    header_box: tuple[float, float, float, float] | None = None
    ty = gy0
    t_base: TextBaseline = "middle"
    if has_label:
        if header_band and gh > header_h + 4.0:
            bh = min(gh, header_h + 4.0)
            r_top = min(rx, bh)
            band_d = (
                f"M{gx0:.2f} {gy0 + bh:.2f} "
                f"L{gx0:.2f} {gy0 + r_top:.2f} "
                f"Q{gx0:.2f} {gy0:.2f} {gx0 + r_top:.2f} {gy0:.2f} "
                f"L{gx1 - r_top:.2f} {gy0:.2f} "
                f"Q{gx1:.2f} {gy0:.2f} {gx1:.2f} {gy0 + r_top:.2f} "
                f"L{gx1:.2f} {gy0 + bh:.2f} Z"
            )
            self.contents.append(
                f'<path d="{band_d}" fill="{band_fill}"{band_op_attr} stroke="none" opacity="{float(opacity):.3f}"/>'
            )
            self.contents.append(
                f'<line x1="{gx0:.2f}" y1="{gy0 + bh:.2f}" x2="{gx1:.2f}" y2="{gy0 + bh:.2f}"'
                f' stroke="{eff_border}" stroke-width="{max(1.0, 0.75 * float(thickness)):.2f}" opacity="{float(opacity):.3f}"/>'
            )
            ty = gy0 + 0.5 * bh
            t_base = "middle"
        else:
            ty = gy0 + 7.0 + 0.5 * th
            t_base = "middle"

    self._wrapFlowTooltip(saved_len, tooltip, default_header=label, latex_header=latex, accent_color=eff_border)
    bg_els = self.contents[saved_len:]
    del self.contents[saved_len:]
    svg_bg_frag = (
        bg_els[0]
        if len(bg_els) == 1 and bg_els[0].startswith("<g")
        else '<g class="sf-flow-group">\n' + "\n".join(bg_els) + "\n</g>"
    )

    svg_hdr_frag: str | None = None
    if has_label:
        hdr_saved_len = len(self.contents)
        if header_align == "left":
            tx = gx0 + 12.0
            t_anc: TextAnchor = "start"
            hx0, hx1 = tx - 2.0, tx + tw + 2.0
        elif header_align == "right":
            tx = gx1 - 12.0
            t_anc = "end"
            hx0, hx1 = tx - tw - 2.0, tx + 2.0
        else:
            tx = 0.5 * (gx0 + gx1)
            t_anc = "middle"
            hx0, hx1 = tx - 0.5 * tw - 2.0, tx + 0.5 * tw + 2.0

        if latex:
            self.addLaTeX(label, tx, ty, scale=eff_tsize / 16.0, baseline="middle", anchor=t_anc, color=eff_tcol)
        else:
            wt = "bold" if (text_style and "bold" in str(text_style).lower()) else None
            st_clean = (
                "italic"
                if (text_style and "italic" in str(text_style).lower())
                else (None if wt else text_style)
            )
            self.addText(label, tx, ty, color=eff_tcol, baseline=t_base, anchor=t_anc, size=eff_tsize, style=st_clean, weight=wt)

        header_box = (
            max(gx0, hx0),
            gy0,
            min(gx1, hx1),
            gy0 + (min(gh, header_h + 4.0) if header_band else (header_h + 2.0)),
        )
        self._static_label_boxes.append(header_box)
        self._wrapFlowTooltip(hdr_saved_len, tooltip, default_header=label, latex_header=latex, accent_color=eff_border)
        hdr_els = self.contents[hdr_saved_len:]
        del self.contents[hdr_saved_len:]
        svg_hdr_frag = (
            hdr_els[0]
            if len(hdr_els) == 1 and hdr_els[0].startswith("<g")
            else '<g class="sf-flow-group-header">\n' + "\n".join(hdr_els) + "\n</g>"
        )

    grp_id = id if id is not None else f"group_{len(self._groups) + 1}"
    while id is None and grp_id in self.groups:
        grp_id = f"{grp_id}_"
    th_half = 0.5 * float(thickness)
    outer_bounds = (gx0 - th_half, gy0 - th_half, gx1 + th_half, gy1 + th_half)
    rec = {
        "id": grp_id,
        "label": label,
        "members": frozenset(member_nodes),
        "box": (gx0, gy0, gx1, gy1),
        "header_box": header_box,
        "avoid_non_members": bool(avoid_non_members),
        "area": gw * gh,
        "content_idx": 0,
        "header_content_idx": None,
    }
    self.groups[grp_id] = rec
    self._insertBackgroundGroupMarkup(svg_bg_frag, rec, svg_header=svg_hdr_frag)
    self._recordStaticBounds(*outer_bounds)
    if self._elbow_records and self._batch_depth == 0:
        self._rebuildAllElbows()
    return (gx0, gy0, gx1, gy1)

@staticmethod
def _normalizeEdgeSpecs(edges: Sequence[Any] | None) -> list[tuple[str, str, dict[str, Any]]]:
    """Normalize edge tuples ``(u, v[, label_or_dict])`` or dicts ``{'from': u, 'to': v, ...}``."""
    if not edges:
        return []
    out: list[tuple[str, str, dict[str, Any]]] = []
    for item in edges:
        if isinstance(item, Mapping):
            d = dict(item)
            u = d.pop("from", d.pop("u", d.pop("source", d.pop("node1", None))))
            v = d.pop("to", d.pop("v", d.pop("target", d.pop("node2", None))))
            if u is None or v is None:
                raise ValueError(f"edge dict must specify 'from'/'to' (or 'u'/'v'): got {item!r}")
            out.append((str(u), str(v), d))
        elif isinstance(item, (tuple, list)):
            if len(item) == 2:
                out.append((str(item[0]), str(item[1]), {}))
            elif len(item) == 3:
                third = item[2]
                if isinstance(third, Mapping):
                    out.append((str(item[0]), str(item[1]), dict(third)))
                else:
                    out.append((str(item[0]), str(item[1]), {"label": third}))
            elif len(item) == 4 and isinstance(item[3], Mapping):
                kw = dict(item[3])
                kw.setdefault("label", item[2])
                out.append((str(item[0]), str(item[1]), kw))
            else:
                raise ValueError("edge tuples must be (u, v), (u, v, label), or (u, v, kwargs_dict)")
        else:
            raise TypeError(f"unsupported edge specification {item!r}")
    return out

def _emitNormalizedEdge(
    self,
    u: str,
    v: str,
    kw: Mapping[str, Any],
    *,
    default_elbow: bool = True,
    default_directed: Directed = True,
    default_latex: bool = False,
) -> None:
    """Emit a single normalized edge via :meth:`addSelfEdge`, :meth:`addElbowEdge`, or :meth:`addEdge`."""
    opts = dict(kw)
    use_elbow = bool(opts.pop("elbow", default_elbow))
    opts.setdefault("directed", default_directed)
    if default_latex:
        opts.setdefault("latex", True)
    if u == v:
        opts.pop("from_port", None)
        opts.pop("to_port", None)
        opts.pop("waypoints", None)
        opts.pop("stub", None)
        opts.pop("corner_radius", None)
        opts.pop("label_segment", None)
        self.addSelfEdge(u, **opts)
    elif use_elbow and "curvature" not in opts:
        self.addElbowEdge(u, v, **opts)
    else:
        opts.pop("from_port", None)
        opts.pop("to_port", None)
        opts.pop("waypoints", None)
        opts.pop("stub", None)
        opts.pop("corner_radius", None)
        opts.pop("label_segment", None)
        self.addEdge(u, v, **opts)

@staticmethod
def _assignDagRanks(
    node_ids: Sequence[str],
    edges: Sequence[tuple[str, str]],
    pinned_ranks: Mapping[str, int] | None = None,
) -> tuple[dict[str, int], set[int]]:
    """Break cycles greedily (Eades-Lin-Smyth) and assign tight topological layer ranks ``0..L-1``.

    Returns ``(rank_by_node, reversed_edge_indices)``. If the input graph is
    already acyclic, ``reversed_edge_indices`` is guaranteed empty.
    """
    ids = list(node_ids)
    if not ids:
        return {}, set()
    idx_of = {nid: i for i, nid in enumerate(ids)}
    valid_edges: list[tuple[int, str, str]] = [
        (ei, u, v) for ei, (u, v) in enumerate(edges) if u != v and u in idx_of and v in idx_of
    ]

    # 1) Greedy cycle removal (Eades, Lin & Smyth) preserving declaration order on ties.
    rem: set[str] = set(ids)
    out_adj: dict[str, list[str]] = {nid: [] for nid in ids}
    in_adj: dict[str, list[str]] = {nid: [] for nid in ids}
    for _, u, v in valid_edges:
        out_adj[u].append(v)
        in_adj[v].append(u)
    out_deg = {nid: len(out_adj[nid]) for nid in ids}
    in_deg = {nid: len(in_adj[nid]) for nid in ids}

    left_seq: list[str] = []
    right_seq: list[str] = []

    def _remove_v(v_rm: str) -> None:
        """Remove vertex ``v_rm`` from the active set and decrement neighbor degrees."""
        rem.remove(v_rm)
        for w in out_adj[v_rm]:
            if w in rem:
                in_deg[w] -= 1
        for u_p in in_adj[v_rm]:
            if u_p in rem:
                out_deg[u_p] -= 1

    while rem:
        progressed = True
        while progressed and rem:
            progressed = False
            sinks = sorted((v for v in rem if out_deg[v] == 0), key=lambda x: -idx_of[x])
            for sk in sinks:
                if sk in rem and out_deg[sk] == 0:
                    right_seq.append(sk)
                    _remove_v(sk)
                    progressed = True
            sources = sorted((v for v in rem if in_deg[v] == 0), key=lambda x: idx_of[x])
            for sr in sources:
                if sr in rem and in_deg[sr] == 0:
                    left_seq.append(sr)
                    _remove_v(sr)
                    progressed = True
        if rem:
            best_v = max(rem, key=lambda v: (out_deg[v] - in_deg[v], -idx_of[v]))
            left_seq.append(best_v)
            _remove_v(best_v)

    right_seq.reverse()
    lin_order = left_seq + right_seq
    pos_in_order = {nid: pos for pos, nid in enumerate(lin_order)}

    reversed_indices: set[int] = set()
    dag_out: dict[str, list[str]] = {nid: [] for nid in ids}
    dag_in: dict[str, list[str]] = {nid: [] for nid in ids}
    for ei, u, v in valid_edges:
        if pos_in_order[u] < pos_in_order[v]:
            dag_out[u].append(v)
            dag_in[v].append(u)
        else:
            reversed_indices.add(ei)
            dag_out[v].append(u)
            dag_in[u].append(v)

    # 2) Topological order of the resulting DAG + longest-path initial ranks
    indeg_dag = {nid: len(dag_in[nid]) for nid in ids}
    ready = sorted((nid for nid in ids if indeg_dag[nid] == 0), key=lambda x: idx_of[x])
    topo: list[str] = []
    while ready:
        cur = ready.pop(0)
        topo.append(cur)
        for nxt in dag_out[cur]:
            indeg_dag[nxt] -= 1
            if indeg_dag[nxt] == 0:
                ready.append(nxt)
                ready.sort(key=lambda x: idx_of[x])

    pinned = dict(pinned_ranks or {})
    rank: dict[str, int] = {nid: int(pinned.get(nid, 0)) for nid in ids}
    for u in topo:
        for v in dag_out[u]:
            if v in pinned:
                continue
            if rank[v] < rank[u] + 1:
                rank[v] = rank[u] + 1

    # 3) Slack tightening: pull floating sources & slack internal vertices toward neighbors
    #    so late-joining inputs sit directly beside the stage they feed.
    for _ in range(6):
        changed = False
        for u in reversed(topo):
            if u in pinned:
                continue
            succs = dag_out[u]
            preds = dag_in[u]
            lo_r = max((rank[p] + 1 for p in preds), default=None)
            hi_r = min((rank[s] - 1 for s in succs), default=None)
            if lo_r is None and hi_r is not None:
                if rank[u] != hi_r:
                    rank[u] = hi_r
                    changed = True
            elif lo_r is not None and hi_r is not None and lo_r < hi_r:
                nbr_ranks = sorted([*(rank[p] + 1 for p in preds), *(rank[s] - 1 for s in succs)])
                target = nbr_ranks[len(nbr_ranks) // 2]
                clamped = min(hi_r, max(lo_r, target))
                if clamped != rank[u]:
                    rank[u] = clamped
                    changed = True
        if not changed:
            break

    # Re-zero and compact any empty rank indices (unless pinned explicitly)
    if not pinned:
        unique_ranks = sorted(set(rank.values()))
        remap = {old_r: new_r for new_r, old_r in enumerate(unique_ranks)}
        rank = {nid: remap[r] for nid, r in rank.items()}
    else:
        min_r = min(rank.values(), default=0)
        if min_r != 0:
            rank = {nid: r - min_r for nid, r in rank.items()}
    return rank, reversed_indices

@staticmethod
def _projectOrderedCenters(
    desired: Sequence[float],
    sizes: Sequence[float],
    min_gaps: Sequence[float],
    weights: Sequence[float] | None = None,
) -> list[float]:
    """Solve ``min sum_i w_i (c_i - desired_i)^2`` subject to ``c_{i+1} - c_i >= 0.5*sz_i + gap_i + 0.5*sz_{i+1}``."""
    n = len(desired)
    if n == 0:
        return []
    if n == 1:
        return [float(desired[0])]
    seps = [0.5 * float(sizes[i]) + float(min_gaps[i]) + 0.5 * float(sizes[i + 1]) for i in range(n - 1)]
    offsets = [0.0] * n
    for i in range(1, n):
        offsets[i] = offsets[i - 1] + seps[i - 1]
    # Shift variable y_i = c_i - offsets[i], turning constraints into monotonicity y_0 <= y_1 <= ... <= y_{n-1}
    ys = [float(desired[i]) - offsets[i] for i in range(n)]
    ws = [1.0] * n if weights is None else [max(0.05, float(w)) for w in weights]
    # Pool-Adjacent-Violators (exact L2 isotonic regression in O(n))
    blocks: list[list[float]] = []  # [weighted_sum, total_weight, count]
    for y_val, w_val in zip(ys, ws):
        blocks.append([y_val * w_val, w_val, 1])
        while len(blocks) >= 2:
            b_prev, b_cur = blocks[-2], blocks[-1]
            if (b_prev[0] / b_prev[1]) <= (b_cur[0] / b_cur[1]) + 1e-9:
                break
            b_prev[0] += b_cur[0]
            b_prev[1] += b_cur[1]
            b_prev[2] += b_cur[2]
            blocks.pop()
    out_y: list[float] = []
    for w_sum, w_tot, cnt in blocks:
        val = w_sum / w_tot
        out_y.extend([val] * int(cnt))
    return [out_y[i] + offsets[i] for i in range(n)]

def addDag(
    self,
    nodes: Sequence[Any] | Mapping[str, Any] | None = None,
    edges: Sequence[Any] = (),
    *,
    direction: Literal["LR", "TB", "RL", "BT"] = "LR",
    groups: Sequence[Any] | Mapping[str, Sequence[str]] | None = None,
    pad: Number = 24,
    gap: Number | None = None,
    layer_gap: Number | Sequence[Number] | None = None,
    node_gap: Number | None = None,
    elbow: bool = True,
    directed: Directed = True,
    shape: NodeShape | None = "auto",
    uniform_size: bool = False,
    color: Color | None = None,
    border: Color | None = None,
    thickness: Number | None = None,
    text_color: Color | None = None,
    text_size: Number | None = None,
    latex: bool = False,
) -> list[list[str]]:
    """Automatically layer, order, align, and route an arbitrary directed graph or cyclic flowchart.

    Implements a 5-phase Sugiyama layout in pure Python (greedy feedback-arc
    cycle breaking, slack-tightened topological ranking, virtual dummy corridors
    with 2-sided barycenter + transpose crossing minimization, exact isotonic
    barycentric coordinate alignment, and batch obstacle-aware routing), returning
    ``layers: list[list[str]]`` of node IDs from source rank to sink rank.
    """
    dir_up = str(direction).strip().upper()
    if dir_up not in ("LR", "TB", "RL", "BT"):
        raise ValueError(f"direction must be 'LR', 'TB', 'RL', or 'BT', got {direction!r}")
    horiz = dir_up in ("LR", "RL")
    rev_dir = dir_up in ("RL", "BT")

    norm_edges = self._normalizeEdgeSpecs(edges)
    shared = {
        k: v
        for k, v in {
            "color": color,
            "border": border,
            "thickness": thickness,
            "text_color": text_color,
            "text_size": text_size,
            "latex": latex if latex else None,
        }.items()
        if v is not None
    }

    raw_node_list: list[Any] = []
    if isinstance(nodes, Mapping):
        for k_id, v_spec in nodes.items():
            if isinstance(v_spec, Mapping):
                d_cp = dict(v_spec)
                d_cp.setdefault("id", k_id)
                raw_node_list.append(d_cp)
            else:
                raw_node_list.append((str(k_id), v_spec))
    elif nodes is not None:
        raw_node_list.extend(nodes)

    used_ids: set[str] = set()
    cfgs_by_id: dict[str, dict[str, Any]] = {}
    ordered_ids: list[str] = []
    pinned_ranks: dict[str, int] = {}
    inline_groups: dict[str, list[str]] = {}

    for spec in raw_node_list:
        if spec is None:
            continue
        cfg = self._normalizeLayoutNode(spec, used_ids, shape, shared)
        nid = str(cfg["id"])
        if "rank" in cfg and cfg["rank"] is not None:
            pinned_ranks[nid] = int(cfg["rank"])
        elif "layer" in cfg and isinstance(cfg["layer"], (int, np.integer)):
            pinned_ranks[nid] = int(cfg["layer"])
        grp_name = cfg.get("group")
        if grp_name is not None:
            inline_groups.setdefault(str(grp_name), []).append(nid)
        cfgs_by_id[nid] = cfg
        ordered_ids.append(nid)

    for u_id, v_id, _ in norm_edges:
        for ep_id in (u_id, v_id):
            if ep_id not in cfgs_by_id and ep_id not in self.nodes:
                cfg = self._normalizeLayoutNode((ep_id, ep_id), used_ids, shape, shared)
                cfgs_by_id[ep_id] = cfg
                ordered_ids.append(ep_id)

    if not ordered_ids:
        return []

    # Normalize optional declarative groups (including transitive nested group references)
    group_specs: list[dict[str, Any]] = []
    node_to_group: dict[str, int] = {}
    node_groups: dict[str, list[int]] = {}
    for g_lbl, g_members in inline_groups.items():
        group_specs.append({"label": g_lbl, "nodes": list(g_members)})
    if groups is not None:
        if isinstance(groups, Mapping):
            for g_lbl, g_members in groups.items():
                group_specs.append({"label": g_lbl, "nodes": [str(m) for m in g_members]})
        else:
            for g_item in groups:
                if isinstance(g_item, Mapping):
                    gd = dict(g_item)
                    gd["nodes"] = [str(m) for m in gd.get("nodes", ())]
                    group_specs.append(gd)
                elif isinstance(g_item, (tuple, list)) and len(g_item) >= 2:
                    gd = {"label": g_item[0], "nodes": [str(m) for m in g_item[1]]}
                    if len(g_item) >= 3 and isinstance(g_item[2], Mapping):
                        gd.update(g_item[2])
                    elif len(g_item) >= 3:
                        gd["color"] = g_item[2]
                    group_specs.append(gd)
                else:
                    raise ValueError(f"unsupported group spec in addDag: {g_item!r}")

    grp_id_to_idx: dict[str, int] = {}
    for g_idx, gd in enumerate(group_specs):
        if gd.get("id") is not None:
            grp_id_to_idx[str(gd["id"])] = g_idx

    grp_real_members: list[list[str]] = []
    for g_idx in range(len(group_specs)):
        seen_g: set[int] = set()
        real_m: list[str] = []
        seen_m: set[str] = set()

        def _collect_g(gi: int) -> None:
            if gi in seen_g:
                return
            seen_g.add(gi)
            for item_id in group_specs[gi]["nodes"]:
                sid = str(item_id)
                if sid in cfgs_by_id:
                    if sid not in seen_m:
                        seen_m.add(sid)
                        real_m.append(sid)
                elif sid in grp_id_to_idx:
                    _collect_g(grp_id_to_idx[sid])

        _collect_g(g_idx)
        grp_real_members.append(real_m)
        for m_id in real_m:
            node_to_group.setdefault(m_id, g_idx)
            node_groups.setdefault(m_id, []).append(g_idx)

    # Phase 1 & 2: Cycle breaking + slack-tightened rank assignment
    rank_map, rev_set = self._assignDagRanks(
        ordered_ids,
        [(u, v) for u, v, _ in norm_edges],
        pinned_ranks=pinned_ranks,
    )
    n_layers = max(rank_map.values(), default=0) + 1

    # Measure all real nodes via unified _resolveLayoutShapeAndBox
    s = self.style
    eff_tsize = float(s.text_size if text_size is None else text_size)
    eff_etsize = self._defaultEdgeTextSize() if text_size is None else round(0.875 * eff_tsize, 2)
    arrow_len = self._arrowLength(s.edge_thickness, s.arrow_size, s.arrow_style) if directed else 0.0

    m_entries = []
    for nid in ordered_ids:
        c_item = cfgs_by_id[nid]
        sh_r, w_r, h_r, auto_r = self._resolveLayoutShapeAndBox(c_item)
        m_entries.append((c_item, sh_r, w_r, h_r, auto_r))
    if uniform_size:
        fin_nodes = self._unifyAutoShapes(m_entries)
    else:
        for c_item, sh_r, _, _, _ in m_entries:
            c_item["shape"] = sh_r
        fin_nodes = [(c_item, w_r, h_r) for c_item, _, w_r, h_r, _ in m_entries]
    size_by_id: dict[str, tuple[float, float]] = {
        str(c_item["id"]): (w_r, h_r) for c_item, w_r, h_r in fin_nodes
    }

    # Pre-measure exact group padding and header dimensions for layout separation
    grp_meta: list[dict[str, Any]] = []
    for g_idx, gd in enumerate(group_specs):
        g_pad_l, g_pad_t, g_pad_r, g_pad_b = self._unpackGroupPad(gd.get("pad", 18))
        g_lbl = gd.get("label", gd.get("title"))
        g_tsize = float(round(0.92 * float(s.text_size), 2) if gd.get("text_size") is None else gd["text_size"])
        g_tstyle = gd.get("text_style", "bold")
        g_latex = bool(gd.get("latex", latex))
        g_hband = bool(gd.get("header_band", False))
        if g_lbl is not None and str(g_lbl) != "":
            g_tw, g_th = self._measureEdgeLabelSpan(g_lbl, g_tsize, g_tstyle, g_latex)
            g_hdr_h = g_th + (14.0 if g_hband else 10.0)
            g_min_w = g_tw + 24.0
        else:
            g_hdr_h = 0.0
            g_min_w = 0.0
        g_pad_t_full = g_pad_t + g_hdr_h
        m_list = grp_real_members[g_idx]
        if m_list:
            r_min_g = min(rank_map[m] for m in m_list)
            r_max_g = max(rank_map[m] for m in m_list)
            max_mw = max(size_by_id[m][0] for m in m_list)
        else:
            r_min_g, r_max_g, max_mw = 0, -1, 0.0
        extra_w_each = (
            0.5 * max(0.0, g_min_w - (max_mw + g_pad_l + g_pad_r))
            if (m_list and ((horiz and r_min_g == r_max_g) or (not horiz and len(m_list) == 1)))
            else 0.0
        )
        if horiz:
            cross_lo = g_pad_t_full
            cross_hi = g_pad_b
            prim_rank_lo = (g_pad_r if rev_dir else g_pad_l) + extra_w_each
            prim_rank_hi = (g_pad_l if rev_dir else g_pad_r) + extra_w_each
        else:
            cross_lo = g_pad_l + extra_w_each
            cross_hi = g_pad_r + extra_w_each
            prim_rank_lo = g_pad_b if rev_dir else g_pad_t_full
            prim_rank_hi = g_pad_t_full if rev_dir else g_pad_b
        grp_meta.append({
            "pad_l": g_pad_l,
            "pad_t_full": g_pad_t_full,
            "pad_r": g_pad_r,
            "pad_b": g_pad_b,
            "min_w": g_min_w,
            "r_min": r_min_g,
            "r_max": r_max_g,
            "cross_lo": cross_lo,
            "cross_hi": cross_hi,
            "prim_rank_lo": prim_rank_lo,
            "prim_rank_hi": prim_rank_hi,
        })

    # Phase 3: Proper layering with virtual dummy corridor vertices for skip-rank edges
    layer_vertices: list[list[str]] = [[] for _ in range(n_layers)]
    decl_idx = {nid: i for i, nid in enumerate(ordered_ids)}
    for nid in ordered_ids:
        layer_vertices[rank_map[nid]].append(nid)

    dummy_cross_span: dict[str, float] = {}
    proper_down: dict[str, list[str]] = {nid: [] for nid in ordered_ids}
    proper_up: dict[str, list[str]] = {nid: [] for nid in ordered_ids}
    dummy_seq = 0
    corridor_cross = max(26.0, 2.2 * eff_etsize)

    for ei, (orig_u, orig_v, ekw) in enumerate(norm_edges):
        if orig_u == orig_v or orig_u not in rank_map or orig_v not in rank_map:
            continue
        u, v = (orig_v, orig_u) if ei in rev_set else (orig_u, orig_v)
        ru, rv = rank_map[u], rank_map[v]
        if ru == rv:
            continue
        if ru > rv:
            u, v, ru, rv = v, u, rv, ru
        elbl = ekw.get("label")
        lw, lh = self._measureEdgeLabelSpan(elbl, eff_etsize, None, latex) if elbl is not None else (0.0, 0.0)
        d_span = max(corridor_cross, (lh if horiz else lw) + 18.0)
        shared_grps = [g for g in node_groups.get(u, ()) if g in node_groups.get(v, ())]
        prev_v = u
        for r_mid in range(ru + 1, rv):
            d_id = f"__dag_dummy_{dummy_seq}"
            dummy_seq += 1
            dummy_cross_span[d_id] = d_span
            decl_idx[d_id] = len(ordered_ids) + dummy_seq
            if shared_grps:
                node_groups[d_id] = list(shared_grps)
                node_to_group[d_id] = shared_grps[0]
            layer_vertices[r_mid].append(d_id)
            proper_down.setdefault(prev_v, []).append(d_id)
            proper_up.setdefault(d_id, []).append(prev_v)
            proper_down.setdefault(d_id, [])
            prev_v = d_id
        proper_down.setdefault(prev_v, []).append(v)
        proper_up.setdefault(v, []).append(prev_v)

    def _bipartite_crossings(upper: list[str], lower: list[str]) -> int:
        """Count edge crossings between two adjacent layer orderings."""
        pos_low = {v_l: idx_l for idx_l, v_l in enumerate(lower)}
        pairs: list[tuple[int, int]] = []
        for idx_u, v_u in enumerate(upper):
            for nb_v in proper_down.get(v_u, ()):
                if nb_v in pos_low:
                    pairs.append((idx_u, pos_low[nb_v]))
        pairs.sort()
        # Inversion count in pairs[k][1]
        cross = 0
        m_p = len(pairs)
        for a_i in range(m_p):
            ya = pairs[a_i][1]
            for b_i in range(a_i + 1, m_p):
                if pairs[a_i][0] < pairs[b_i][0] and ya > pairs[b_i][1]:
                    cross += 1
        return cross

    # Initial within-layer sort by group affinity + declaration order
    for r_i in range(n_layers):
        layer_vertices[r_i].sort(key=lambda v: (node_to_group.get(v, 9999), decl_idx.get(v, 0)))

    # 2-sided barycenter sweeps + adjacent-transpose local crossing reduction
    for sweep in range(12):
        rng_layers = range(1, n_layers) if (sweep % 2 == 0) else range(n_layers - 2, -1, -1)
        for r_i in rng_layers:
            cur_list = layer_vertices[r_i]
            if len(cur_list) <= 1:
                continue
            pos_prev = {v: i for i, v in enumerate(layer_vertices[r_i - 1])} if r_i > 0 else {}
            pos_next = {v: i for i, v in enumerate(layer_vertices[r_i + 1])} if (r_i + 1 < n_layers) else {}
            cur_pos = {v: i for i, v in enumerate(cur_list)}
            bary: dict[str, float] = {}
            for v in cur_list:
                nbr_coords: list[float] = []
                if sweep % 2 == 0:
                    nbr_coords.extend(float(pos_prev[p]) for p in proper_up.get(v, ()) if p in pos_prev)
                    if not nbr_coords:
                        nbr_coords.extend(float(pos_next[nx]) for nx in proper_down.get(v, ()) if nx in pos_next)
                else:
                    nbr_coords.extend(float(pos_next[nx]) for nx in proper_down.get(v, ()) if nx in pos_next)
                    if not nbr_coords:
                        nbr_coords.extend(float(pos_prev[p]) for p in proper_up.get(v, ()) if p in pos_prev)
                bary[v] = (sum(nbr_coords) / len(nbr_coords)) if nbr_coords else float(cur_pos[v])
            cur_list.sort(key=lambda v: (round(bary[v], 4), node_to_group.get(v, 9999), cur_pos[v]))

            # Local adjacent-swap polish strictly reducing crossings
            improved = True
            while improved:
                improved = False
                for i_sw in range(len(cur_list) - 1):
                    v_a, v_b = cur_list[i_sw], cur_list[i_sw + 1]
                    c_before = (
                        (_bipartite_crossings(layer_vertices[r_i - 1], cur_list) if r_i > 0 else 0)
                        + (_bipartite_crossings(cur_list, layer_vertices[r_i + 1]) if (r_i + 1 < n_layers) else 0)
                    )
                    cur_list[i_sw], cur_list[i_sw + 1] = v_b, v_a
                    c_after = (
                        (_bipartite_crossings(layer_vertices[r_i - 1], cur_list) if r_i > 0 else 0)
                        + (_bipartite_crossings(cur_list, layer_vertices[r_i + 1]) if (r_i + 1 < n_layers) else 0)
                    )
                    if c_after < c_before:
                        improved = True
                    else:
                        cur_list[i_sw], cur_list[i_sw + 1] = v_a, v_b

    # Phase 4: Transverse & primary-axis coordinate assignment
    base_node_gap = float(node_gap) if node_gap is not None else max(26.0, 2.1 * eff_tsize)
    if node_gap is not None and float(node_gap) < 0.0:
        raise ValueError("node_gap must be a non-negative number")
    group_gap = max(20.0, 1.5 * eff_tsize, 0.75 * base_node_gap)

    layer_cross_sizes: list[list[float]] = []
    layer_cross_gaps: list[list[float]] = []
    layer_prim_spans: list[float] = []
    cross_size_by_v: dict[str, float] = {}

    for r_i in range(n_layers):
        v_list = layer_vertices[r_i]
        c_sizes: list[float] = []
        p_max = 40.0
        for v in v_list:
            if v in size_by_id:
                nw, nh = size_by_id[v]
                csz = nh if horiz else nw
                c_sizes.append(csz)
                cross_size_by_v[v] = csz
                p_max = max(p_max, nw if horiz else nh)
            else:
                csz = dummy_cross_span[v]
                c_sizes.append(csz)
                cross_size_by_v[v] = csz
        c_gaps: list[float] = []
        for i_g in range(max(len(v_list) - 1, 0)):
            va, vb = v_list[i_g], v_list[i_g + 1]
            g_val = base_node_gap
            if node_gap is None:
                sha = cfgs_by_id[va].get("shape") if va in cfgs_by_id else None
                shb = cfgs_by_id[vb].get("shape") if vb in cfgs_by_id else None
                d_cnt = (1 if isinstance(sha, tuple) and sha and sha[0] == "diamond" else 0) + (
                    1 if isinstance(shb, tuple) and shb and shb[0] == "diamond" else 0
                )
                if d_cnt >= 2:
                    g_val = max(g_val, (4.6 if horiz else 5.8) * eff_tsize)
                elif d_cnt == 1:
                    g_val = max(g_val, (3.6 if horiz else 4.6) * eff_tsize)
            ga_set = set(node_groups.get(va, ()))
            gb_set = set(node_groups.get(vb, ()))
            exited_g = ga_set - gb_set
            entered_g = gb_set - ga_set
            if exited_g or entered_g:
                exit_wall = sum(float(grp_meta[g]["cross_hi"]) for g in exited_g)
                enter_wall = sum(float(grp_meta[g]["cross_lo"]) for g in entered_g)
                g_val = max(g_val, exit_wall + group_gap + enter_wall)
            c_gaps.append(g_val)
        layer_cross_sizes.append(c_sizes)
        layer_cross_gaps.append(c_gaps)
        layer_prim_spans.append(p_max)

    # Initialize each layer centered around transverse coordinate 0.0, then refine via weighted isotonic passes
    cross_pos: dict[str, float] = {}
    for r_i, v_list in enumerate(layer_vertices):
        szs = layer_cross_sizes[r_i]
        gps = layer_cross_gaps[r_i]
        tot = sum(szs) + sum(gps)
        cur = -0.5 * tot
        for i_v, v in enumerate(v_list):
            cross_pos[v] = cur + 0.5 * szs[i_v]
            if i_v < len(v_list) - 1:
                cur += szs[i_v] + gps[i_v]

    def _edge_pull_weight(src_v: str, dst_v: str) -> float:
        """Higher alignment stiffness for intra-group and 1-to-1 chain links."""
        w_e = 2.4 if (len(proper_down.get(src_v, ())) == 1 and len(proper_up.get(dst_v, ())) == 1) else 1.0
        ga_v, gb_v = node_to_group.get(src_v), node_to_group.get(dst_v)
        if ga_v is not None and ga_v == gb_v:
            w_e += 1.2
        return w_e

    for it_align in range(12):
        bidir = it_align >= 10
        rng_l = range(1, n_layers) if (it_align % 2 == 0) else range(n_layers - 2, -1, -1)
        for r_i in rng_l:
            v_list = layer_vertices[r_i]
            if not v_list:
                continue
            desired: list[float] = []
            weights: list[float] = []
            for v in v_list:
                ups = proper_up.get(v, ())
                downs = proper_down.get(v, ())
                use_up = ups and (bidir or it_align % 2 == 0 or not downs)
                use_dn = downs and (bidir or it_align % 2 == 1 or not ups)
                w_sum = 0.0
                w_tot = 0.0
                if use_up:
                    for nb in ups:
                        we = _edge_pull_weight(nb, v)
                        w_sum += we * cross_pos[nb]
                        w_tot += we
                if use_dn:
                    for nb in downs:
                        we = _edge_pull_weight(v, nb)
                        w_sum += we * cross_pos[nb]
                        w_tot += we
                if w_tot > 0.0:
                    avg_c = w_sum / w_tot
                    damp = 0.92 if bidir else 0.80
                    desired.append(damp * avg_c + (1.0 - damp) * cross_pos[v])
                    weights.append(2.5 if v in dummy_cross_span else (1.0 + 0.25 * (len(ups) + len(downs))))
                else:
                    desired.append(cross_pos[v])
                    weights.append(0.5)
            proj = self._projectOrderedCenters(desired, layer_cross_sizes[r_i], layer_cross_gaps[r_i], weights=weights)
            for v, c_val in zip(v_list, proj):
                cross_pos[v] = c_val

    # Inter-layer primary gaps (accounting for group walls, labels, KaTeX math headroom, diamonds, and fan-out)
    user_lgaps = self._resolveFlowGaps(
        gap if layer_gap is None else layer_gap,
        max(n_layers - 1, 0),
        "layer_gap" if layer_gap is not None else "gap",
    )
    base_lgap = (max(48.0, 3.8 * eff_tsize) if horiz else max(42.0, 3.3 * eff_tsize)) + 0.75 * arrow_len
    n_corridors = max(n_layers - 1, 0)
    clear_lgaps = [base_lgap] * n_corridors
    cross_counts = [0] * n_corridors
    wall_hi = [0.0] * n_corridors
    wall_lo = [0.0] * n_corridors

    for g_idx, g_members in enumerate(grp_real_members):
        if not g_members:
            continue
        gm = grp_meta[g_idx]
        r_min_g, r_max_g = int(gm["r_min"]), int(gm["r_max"])
        if 0 <= r_max_g < n_corridors:
            m_prim = max(
                (size_by_id[m][0] if horiz else size_by_id[m][1])
                for m in g_members if rank_map[m] == r_max_g
            )
            ov_hi = max(0.0, 0.5 * m_prim + float(gm["prim_rank_hi"]) - 0.5 * layer_prim_spans[r_max_g])
            wall_hi[r_max_g] = max(wall_hi[r_max_g], ov_hi)
        if 0 < r_min_g <= n_corridors:
            rg_in = r_min_g - 1
            m_prim = max(
                (size_by_id[m][0] if horiz else size_by_id[m][1])
                for m in g_members if rank_map[m] == r_min_g
            )
            ov_lo = max(0.0, 0.5 * m_prim + float(gm["prim_rank_lo"]) - 0.5 * layer_prim_spans[r_min_g])
            wall_lo[rg_in] = max(wall_lo[rg_in], ov_lo)

    for u_id, v_id, ekw in norm_edges:
        if u_id == v_id or u_id not in rank_map or v_id not in rank_map:
            continue
        ru, rv = rank_map[u_id], rank_map[v_id]
        if ru == rv:
            continue
        r0, r1 = min(ru, rv), max(ru, rv)
        for rg in range(r0, r1):
            cross_counts[rg] += 1
        elbl = ekw.get("label")
        if elbl is not None:
            lw, lh = self._measureEdgeLabelSpan(elbl, eff_etsize, None, latex)
            has_math = bool(latex or ekw.get("latex") or ("$" in str(elbl)) or ("\\(" in str(elbl)))
            math_pad = 10.0 if has_math else 0.0
            sha_u = cfgs_by_id[u_id].get("shape") if u_id in cfgs_by_id else None
            sha_v = cfgs_by_id[v_id].get("shape") if v_id in cfgs_by_id else None
            has_d_end = (isinstance(sha_u, tuple) and bool(sha_u) and sha_u[0] == "diamond") or (
                isinstance(sha_v, tuple) and bool(sha_v) and sha_v[0] == "diamond"
            )
            tip_pad = 8.0 if has_d_end else 0.0
            need = (
                (lw + max(22.0, 1.95 * eff_etsize) + 0.9 * arrow_len + math_pad + tip_pad)
                if horiz
                else (lh + max(20.0, 1.8 * eff_etsize) + 0.75 * arrow_len + math_pad + tip_pad)
            )
            mid_spans = sum(layer_prim_spans[rm] for rm in range(r0 + 1, r1))
            per_g = max(0.0, need - mid_spans) / (r1 - r0)
            for rg in range(r0, r1):
                clear_lgaps[rg] = max(clear_lgaps[rg], per_g)

    lgaps: list[float] = []
    for rg in range(n_corridors):
        clr = clear_lgaps[rg] + min(48.0, 8.0 * max(0, cross_counts[rg] - 2))
        has_d0 = any(
            isinstance(cfgs_by_id[v].get("shape"), tuple) and cfgs_by_id[v]["shape"][0] == "diamond"
            for v in layer_vertices[rg] if v in cfgs_by_id
        )
        has_d1 = any(
            isinstance(cfgs_by_id[v].get("shape"), tuple) and cfgs_by_id[v]["shape"][0] == "diamond"
            for v in layer_vertices[rg + 1] if v in cfgs_by_id
        )
        if has_d0 and has_d1:
            clr = max(clr, (6.0 if horiz else 4.8) * eff_tsize)
        elif has_d0 or has_d1:
            clr = max(clr, (5.2 if horiz else 4.0) * eff_tsize)
        if wall_hi[rg] > 0.0 and wall_lo[rg] > 0.0:
            clr = max(clr, group_gap + 16.0)
        elif wall_hi[rg] > 0.0 or wall_lo[rg] > 0.0:
            clr = max(clr, base_lgap + 10.0)
        lgaps.append(wall_hi[rg] + clr + wall_lo[rg])

    if user_lgaps is not None:
        lgaps = list(user_lgaps)

    # Provisional primary coordinates for 2D group de-overlap and straight-chain snapping
    eff_prim_spans_tmp = list(reversed(layer_prim_spans)) if rev_dir else list(layer_prim_spans)
    eff_lgaps_tmp = list(reversed(lgaps)) if rev_dir else list(lgaps)
    rel_prim_ordered: list[float] = []
    p_cur = 0.0
    for idx_l, sp_l in enumerate(eff_prim_spans_tmp):
        rel_prim_ordered.append(p_cur + 0.5 * sp_l)
        if idx_l < len(eff_lgaps_tmp):
            p_cur += sp_l + eff_lgaps_tmp[idx_l]
    if rev_dir:
        rel_prim_ordered.reverse()

    p0_node: dict[str, float] = {}
    p1_node: dict[str, float] = {}
    for nid in ordered_ids:
        pc = rel_prim_ordered[rank_map[nid]]
        psz = size_by_id[nid][0] if horiz else size_by_id[nid][1]
        p0_node[nid] = pc - 0.5 * psz
        p1_node[nid] = pc + 0.5 * psz

    p0_grp: list[float] = [0.0] * len(group_specs)
    p1_grp: list[float] = [0.0] * len(group_specs)
    for g_idx, g_members in enumerate(grp_real_members):
        if not g_members:
            continue
        gm = grp_meta[g_idx]
        gp0 = min(p0_node[m] for m in g_members) - (float(gm["pad_l"]) if horiz else float(gm["pad_t_full"]))
        gp1 = max(p1_node[m] for m in g_members) + (float(gm["pad_r"]) if horiz else float(gm["pad_b"]))
        if horiz and gp1 - gp0 < float(gm["min_w"]):
            ext = 0.5 * (float(gm["min_w"]) - (gp1 - gp0))
            gp0 -= ext
            gp1 += ext
        p0_grp[g_idx], p1_grp[g_idx] = gp0, gp1

    # Global cross-axis VPSC: enforces within-layer node gaps + 2D disjoint group & non-member node clearance
    all_verts = [v for r_i in range(n_layers) for v in layer_vertices[r_i]]
    v_to_idx = {v: i for i, v in enumerate(all_verts)}
    vpsc_desired = [cross_pos[v] for v in all_verts]
    vpsc_weights = [
        2.5 if v in dummy_cross_span else (1.0 + 0.25 * (len(proper_up.get(v, ())) + len(proper_down.get(v, ()))))
        for v in all_verts
    ]
    vpsc_cons: list[SeparationConstraint] = []
    n_base_v = len(all_verts)
    reach_adj: list[set[int]] = [set() for _ in range(n_base_v)]

    def _can_reach(src_i: int, dst_i: int) -> bool:
        """Return True if ordering graph already has a directed path ``src_i -> ... -> dst_i``."""
        if src_i == dst_i:
            return True
        stack = [src_i]
        seen = {src_i}
        while stack:
            cur_i = stack.pop()
            for nxt_i in reach_adj[cur_i]:
                if nxt_i == dst_i:
                    return True
                if nxt_i not in seen:
                    seen.add(nxt_i)
                    stack.append(nxt_i)
        return False

    for r_i, v_list in enumerate(layer_vertices):
        szs = layer_cross_sizes[r_i]
        gps = layer_cross_gaps[r_i]
        for i_g in range(max(len(v_list) - 1, 0)):
            ia, ib = v_to_idx[v_list[i_g]], v_to_idx[v_list[i_g + 1]]
            vpsc_cons.append(SeparationConstraint(ia, ib, 0.5 * szs[i_g] + gps[i_g] + 0.5 * szs[i_g + 1]))
            reach_adj[ia].add(ib)

    if group_specs:
        c_lo_prov: list[float] = [0.0] * len(group_specs)
        c_hi_prov: list[float] = [0.0] * len(group_specs)
        for g_idx, g_members in enumerate(grp_real_members):
            if not g_members:
                continue
            gm = grp_meta[g_idx]
            clo = min(cross_pos[m] - 0.5 * cross_size_by_v[m] for m in g_members) - float(gm["cross_lo"])
            chi = max(cross_pos[m] + 0.5 * cross_size_by_v[m] for m in g_members) + float(gm["cross_hi"])
            if not horiz and chi - clo < float(gm["min_w"]):
                ext = 0.5 * (float(gm["min_w"]) - (chi - clo))
                clo -= ext
                chi += ext
            c_lo_prov[g_idx], c_hi_prov[g_idx] = clo, chi

        # 1) Disjoint group pairs whose primary-axis intervals overlap
        for ga in range(len(group_specs)):
            ma = grp_real_members[ga]
            if not ma:
                continue
            set_a = set(ma)
            for gb in range(ga + 1, len(group_specs)):
                mb = grp_real_members[gb]
                if not mb or not set_a.isdisjoint(mb):
                    continue
                if min(p1_grp[ga], p1_grp[gb]) <= max(p0_grp[ga], p0_grp[gb]) - 8.0:
                    continue
                mid_a = 0.5 * (c_lo_prov[ga] + c_hi_prov[ga])
                mid_b = 0.5 * (c_lo_prov[gb] + c_hi_prov[gb])
                top_g, bot_g = (ga, gb) if mid_a <= mid_b else (gb, ga)
                top_m, bot_m = grp_real_members[top_g], grp_real_members[bot_g]
                if any(_can_reach(v_to_idx[bm], v_to_idx[tm]) for bm in bot_m for tm in top_m):
                    if not any(_can_reach(v_to_idx[tm], v_to_idx[bm]) for tm in top_m for bm in bot_m):
                        top_g, bot_g = bot_g, top_g
                        top_m, bot_m = bot_m, top_m
                    else:
                        continue
                sep_idx = len(vpsc_desired)
                vpsc_desired.append(0.5 * (c_hi_prov[top_g] + c_lo_prov[bot_g]))
                vpsc_weights.append(1e-5)
                top_pad = float(grp_meta[top_g]["cross_hi"])
                bot_pad = float(grp_meta[bot_g]["cross_lo"])
                if not horiz:
                    raw_span_top = max(cross_pos[m] + 0.5 * cross_size_by_v[m] for m in top_m) - min(
                        cross_pos[m] - 0.5 * cross_size_by_v[m] for m in top_m
                    ) + float(grp_meta[top_g]["pad_l"]) + float(grp_meta[top_g]["pad_r"])
                    top_pad = max(top_pad, float(grp_meta[top_g]["pad_r"]) + 0.5 * max(0.0, float(grp_meta[top_g]["min_w"]) - raw_span_top))
                    raw_span_bot = max(cross_pos[m] + 0.5 * cross_size_by_v[m] for m in bot_m) - min(
                        cross_pos[m] - 0.5 * cross_size_by_v[m] for m in bot_m
                    ) + float(grp_meta[bot_g]["pad_l"]) + float(grp_meta[bot_g]["pad_r"])
                    bot_pad = max(bot_pad, float(grp_meta[bot_g]["pad_l"]) + 0.5 * max(0.0, float(grp_meta[bot_g]["min_w"]) - raw_span_bot))
                for tm in top_m:
                    vpsc_cons.append(SeparationConstraint(v_to_idx[tm], sep_idx, 0.5 * cross_size_by_v[tm] + top_pad + 0.5 * group_gap))
                for bm in bot_m:
                    vpsc_cons.append(SeparationConstraint(sep_idx, v_to_idx[bm], 0.5 * cross_size_by_v[bm] + bot_pad + 0.5 * group_gap))
                for tm in top_m:
                    for bm in bot_m:
                        reach_adj[v_to_idx[tm]].add(v_to_idx[bm])

        # 2) Ungrouped nodes whose primary-axis intervals overlap a group box
        for g_idx, g_members in enumerate(grp_real_members):
            if not g_members:
                continue
            g_mid = 0.5 * (c_lo_prov[g_idx] + c_hi_prov[g_idx])
            gm = grp_meta[g_idx]
            for w_id in ordered_ids:
                if node_groups.get(w_id):
                    continue
                if min(p1_node[w_id], p1_grp[g_idx]) <= max(p0_node[w_id], p0_grp[g_idx]) - 6.0:
                    continue
                iw = v_to_idx[w_id]
                w_above = cross_pos[w_id] <= g_mid
                if w_above and any(_can_reach(v_to_idx[m], iw) for m in g_members):
                    if not any(_can_reach(iw, v_to_idx[m]) for m in g_members):
                        w_above = False
                    else:
                        continue
                elif not w_above and any(_can_reach(iw, v_to_idx[m]) for m in g_members):
                    if not any(_can_reach(v_to_idx[m], iw) for m in g_members):
                        w_above = True
                    else:
                        continue
                if w_above:
                    for m in g_members:
                        im = v_to_idx[m]
                        vpsc_cons.append(
                            SeparationConstraint(iw, im, 0.5 * cross_size_by_v[w_id] + group_gap + float(gm["cross_lo"]) + 0.5 * cross_size_by_v[m])
                        )
                        reach_adj[iw].add(im)
                else:
                    for m in g_members:
                        im = v_to_idx[m]
                        vpsc_cons.append(
                            SeparationConstraint(im, iw, 0.5 * cross_size_by_v[m] + float(gm["cross_hi"]) + group_gap + 0.5 * cross_size_by_v[w_id])
                        )
                        reach_adj[im].add(iw)

    if vpsc_cons:
        try:
            v_res = solve_vpsc(vpsc_desired, vpsc_weights, vpsc_cons)
            for v in all_verts:
                cross_pos[v] = float(v_res.positions[v_to_idx[v]])
        except VpscInfeasibleError:
            pass

    # Straight-chain & near-collinear centerline snapping pass (eliminating micro-jogs on 1-to-1 / intra-group chains)
    def _is_symmetrically_balanced(vid: str, nbrs_list: Sequence[str]) -> bool:
        """Return True if multi-branch vertex ``vid`` sits symmetrically near the midpoint of ``nbrs_list``."""
        if len(nbrs_list) < 2:
            return False
        cs = [cross_pos[nb] for nb in nbrs_list if nb in cross_pos]
        if len(cs) < 2:
            return False
        lo_c, hi_c = min(cs), max(cs)
        if not (lo_c + 2.0 < cross_pos[vid] < hi_c - 2.0):
            return False
        return abs(cross_pos[vid] - 0.5 * (lo_c + hi_c)) <= 0.28 * (hi_c - lo_c)

    snap_cands: list[tuple[int, float, str, str]] = []
    seen_snap_pairs: set[tuple[str, str]] = set()
    for orig_u, orig_v, _ in norm_edges:
        if orig_u == orig_v or orig_u not in cfgs_by_id or orig_v not in cfgs_by_id:
            continue
        ru, rv = rank_map[orig_u], rank_map[orig_v]
        if abs(ru - rv) != 1:
            continue
        u_l, v_r = (orig_u, orig_v) if ru < rv else (orig_v, orig_u)
        if (u_l, v_r) in seen_snap_pairs:
            continue
        seen_snap_pairs.add((u_l, v_r))
        dy_uv = abs(cross_pos[u_l] - cross_pos[v_r])
        out_u = proper_down.get(u_l, ())
        in_v = proper_up.get(v_r, ())
        same_g = node_to_group.get(u_l) is not None and node_to_group.get(u_l) == node_to_group.get(v_r)
        is_1to1 = len(out_u) == 1 and len(in_v) == 1
        if is_1to1:
            if dy_uv <= max(64.0, 4.8 * eff_tsize):
                snap_cands.append((0 if same_g else 1, dy_uv, u_l, v_r))
        elif len(out_u) == 1 or len(in_v) == 1:
            if _is_symmetrically_balanced(u_l, out_u) or _is_symmetrically_balanced(v_r, in_v):
                continue
            thresh = max(40.0, 3.0 * eff_tsize) if same_g else max(28.0, 2.1 * eff_tsize)
            if dy_uv <= thresh:
                snap_cands.append((2 if same_g else 3, dy_uv, u_l, v_r))

    if snap_cands:
        snap_cands.sort(key=lambda item: (item[0], item[1]))
        snap_desired = list(vpsc_desired)
        for v in all_verts:
            snap_desired[v_to_idx[v]] = cross_pos[v]
        active_cons = list(vpsc_cons)
        snapped_out: set[str] = set()
        snapped_in: set[str] = set()
        for _, dy_orig, u_l, v_r in snap_cands:
            if u_l in snapped_out or v_r in snapped_in:
                continue
            iu, iv = v_to_idx[u_l], v_to_idx[v_r]
            cur_dy = abs(cross_pos[u_l] - cross_pos[v_r])
            if cur_dy <= 1e-4:
                snapped_out.add(u_l)
                snapped_in.add(v_r)
                active_cons.append(SeparationConstraint(iu, iv, 0.0, True))
                continue
            trial_cons = [*active_cons, SeparationConstraint(iu, iv, 0.0, True)]
            try:
                s_res = solve_vpsc(snap_desired, vpsc_weights, trial_cons)
            except VpscInfeasibleError:
                continue
            max_collateral = max(
                (
                    abs(float(s_res.positions[v_to_idx[nid]]) - cross_pos[nid])
                    for nid in ordered_ids if nid not in (u_l, v_r)
                ),
                default=0.0,
            )
            if max_collateral <= max(38.0, 0.85 * max(dy_orig, cur_dy) + 12.0):
                active_cons = trial_cons
                snapped_out.add(u_l)
                snapped_in.add(v_r)
                for v in all_verts:
                    cross_pos[v] = float(s_res.positions[v_to_idx[v]])

    # Shift transverse and primary coordinates using exact node + group outer envelopes
    p = float(pad)
    min_cross = min(
        (cross_pos[nid] - 0.5 * (size_by_id[nid][1] if horiz else size_by_id[nid][0]) for nid in ordered_ids),
        default=0.0,
    )
    max_cross = max(
        (cross_pos[nid] + 0.5 * (size_by_id[nid][1] if horiz else size_by_id[nid][0]) for nid in ordered_ids),
        default=80.0,
    )
    prim_extra_lo = 0.0
    prim_extra_hi = 0.0
    rel_total_prim = sum(eff_prim_spans_tmp) + sum(eff_lgaps_tmp)
    for g_idx, g_members in enumerate(grp_real_members):
        if not g_members:
            continue
        gm = grp_meta[g_idx]
        g_clo = min(cross_pos[m] - 0.5 * cross_size_by_v[m] for m in g_members) - float(gm["cross_lo"])
        g_chi = max(cross_pos[m] + 0.5 * cross_size_by_v[m] for m in g_members) + float(gm["cross_hi"])
        if not horiz and g_chi - g_clo < float(gm["min_w"]):
            ext = 0.5 * (float(gm["min_w"]) - (g_chi - g_clo))
            g_clo -= ext
            g_chi += ext
        min_cross = min(min_cross, g_clo)
        max_cross = max(max_cross, g_chi)
        prim_extra_lo = max(prim_extra_lo, -p0_grp[g_idx])
        prim_extra_hi = max(prim_extra_hi, p1_grp[g_idx] - rel_total_prim)

    cross_span_total = (max_cross - min_cross) + 2.0 * p
    prim_span_total = rel_total_prim + prim_extra_lo + prim_extra_hi + 2.0 * p

    req_w = prim_span_total if horiz else cross_span_total
    req_h = cross_span_total if horiz else prim_span_total

    if self._auto_width or (self.auto_bounds and req_w > float(self.width) + 0.5):
        self._base_width = round(req_w, 2)
        self.width = self._base_width
        self._auto_width = False
    if self._auto_height or (self.auto_bounds and req_h > float(self.height) + 0.5):
        self._base_height = round(req_h, 2)
        self.height = self._base_height
        self._auto_height = False

    self._used_auto_layout = True
    eff_prim_spans = list(reversed(layer_prim_spans)) if rev_dir else layer_prim_spans
    eff_lgaps = list(reversed(lgaps)) if rev_dir else lgaps

    prim_lo = p + prim_extra_lo
    prim_hi = (float(self.width) if horiz else float(self.height)) - (p + prim_extra_hi)
    max_cap_span = sum(eff_prim_spans) + sum(eff_lgaps)
    if prim_hi - prim_lo > max_cap_span + 1.0:
        mid_p = 0.5 * (prim_lo + prim_hi)
        prim_lo, prim_hi = mid_p - 0.5 * max_cap_span, mid_p + 0.5 * max_cap_span
    prim_centers_ordered = self._distributeExtents(eff_prim_spans, prim_lo, prim_hi, min_gaps=eff_lgaps)
    if rev_dir:
        prim_centers_ordered.reverse()

    cross_avail = float(self.height) if horiz else float(self.width)
    cross_shift = 0.5 * cross_avail - 0.5 * (min_cross + max_cross)

    # Phase 5: Emit nodes, optional subgraph groups, and routed edges in a single batch
    layers_out: list[list[str]] = [
        [v for v in layer_vertices[r_i] if v in cfgs_by_id] for r_i in range(n_layers)
    ]
    with self.batch():
        for r_i, real_ids in enumerate(layers_out):
            p_coord = prim_centers_ordered[r_i]
            for nid in real_ids:
                c_coord = cross_pos[nid] + cross_shift
                nx, ny = (p_coord, c_coord) if horiz else (c_coord, p_coord)
                self._emitNodeFromDict(cfgs_by_id[nid], nx, ny)

        for gd in group_specs:
            g_nodes = [m for m in gd["nodes"] if m in self.nodes or m in self.groups]
            if not g_nodes:
                continue
            g_kw = {
                k: v
                for k, v in gd.items()
                if k not in ("nodes", "label", "title")
            }
            g_lbl = gd.get("label", gd.get("title"))
            self.addGroup(g_nodes, label=g_lbl, **g_kw)

        for u_id, v_id, ekw in norm_edges:
            self._emitNormalizedEdge(
                u_id,
                v_id,
                ekw,
                default_elbow=elbow,
                default_directed=directed,
                default_latex=latex,
            )

    return layers_out

def addSwimlanes(
    self,
    lanes: Sequence[Any] | Mapping[str, Sequence[Any]],
    *,
    edges: Sequence[Any] | None = None,
    orientation: Literal["horizontal", "vertical"] = "horizontal",
    auto_rank: bool = False,
    header_size: Number | None = None,
    header_rotate: bool = False,
    lane_gap: Number = 0,
    pad: Number = 20,
    col_gap: Number | Sequence[Number] | None = None,
    row_gap: Number | Sequence[Number] | None = None,
    elbow: bool = True,
    directed: Directed = True,
    shape: NodeShape | None = "auto",
    uniform_size: bool = True,
    corner_radius: Number = 10,
    latex: bool = False,
) -> list[list[str | None]]:
    """Build a horizontal (row-band) or vertical (column-band) swimlane diagram with cross-lane routing.

    ``lanes`` may be a dict ``{"Client": [...], "Service": [...]}`` or a
    sequence of ``(title, nodes[, color])`` tuples / ``{"title": ..., "nodes": [...]}``
    dicts. Use ``None`` placeholders in ``nodes`` to align stages explicitly across
    lanes, or set ``auto_rank=True`` to assign topological stages automatically from ``edges``.
    """
    orient = str(orientation).strip().lower()
    if orient not in ("horizontal", "vertical"):
        raise ValueError(f"orientation must be 'horizontal' or 'vertical', got {orientation!r}")
    is_horiz = orient == "horizontal"
    lgap_px = float(lane_gap)
    if lgap_px < 0.0 or not math.isfinite(lgap_px):
        raise ValueError("lane_gap must be a non-negative finite number")

    raw_lanes: list[dict[str, Any]] = []
    if isinstance(lanes, Mapping):
        for k_title, v_nodes in lanes.items():
            raw_lanes.append({"title": k_title, "nodes": list(v_nodes)})
    else:
        for item in lanes:
            if isinstance(item, Mapping):
                d = dict(item)
                d.setdefault("title", d.get("label", ""))
                d["nodes"] = list(d.get("nodes", ()))
                raw_lanes.append(d)
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                d = {"title": item[0], "nodes": list(item[1])}
                if len(item) >= 3:
                    if isinstance(item[2], Mapping):
                        d.update(item[2])
                    else:
                        d["color"] = item[2]
                raw_lanes.append(d)
            else:
                raise ValueError(f"each swimlane must be (title, nodes[, color]) or a dict, got {item!r}")

    if not raw_lanes:
        return []

    norm_edges = self._normalizeEdgeSpecs(edges)
    s = self.style
    eff_tsize = float(s.text_size)
    eff_etsize = self._defaultEdgeTextSize()
    arrow_len = self._arrowLength(s.edge_thickness, s.arrow_size, s.arrow_style) if directed else 0.0
    shared = {"latex": True} if latex else {}

    used_ids: set[str] = set()
    lane_entries: list[list[dict[str, Any] | None]] = []
    all_cfgs: list[dict[str, Any]] = []
    ordered_ids: list[str] = []
    node_lane_idx: dict[str, int] = {}

    for l_idx, l_spec in enumerate(raw_lanes):
        row_out: list[dict[str, Any] | None] = []
        for cell in l_spec["nodes"]:
            if cell is None:
                row_out.append(None)
            else:
                cfg = self._normalizeLayoutNode(cell, used_ids, shape, shared)
                nid = str(cfg["id"])
                row_out.append(cfg)
                all_cfgs.append(cfg)
                ordered_ids.append(nid)
                node_lane_idx[nid] = l_idx
        lane_entries.append(row_out)

    m_list = []
    for cfg in all_cfgs:
        sh_r, w_r, h_r, auto_r = self._resolveLayoutShapeAndBox(cfg)
        m_list.append((cfg, sh_r, w_r, h_r, auto_r))
    if uniform_size and m_list:
        fin_list = self._unifyAutoShapes(m_list)
    else:
        for cfg, sh_r, _, _, _ in m_list:
            cfg["shape"] = sh_r
        fin_list = [(cfg, w_r, h_r) for cfg, _, w_r, h_r, _ in m_list]
    dims_by_id = {str(c["id"]): (w_r, h_r) for c, w_r, h_r in fin_list}
    cfg_by_id = {str(c["id"]): c for c, _, _ in fin_list}

    n_lanes = len(raw_lanes)
    # Determine stage index and sub-track (when auto_rank places >=2 nodes of the same lane in one stage)
    placement: dict[str, tuple[int, int, int]] = {}  # nid -> (lane_idx, stage_idx, sub_idx)
    lane_sub_counts: list[int] = [1] * n_lanes

    if auto_rank and ordered_ids:
        rank_map, _ = self._assignDagRanks(ordered_ids, [(u, v) for u, v, _ in norm_edges])
        n_stages = max(rank_map.values(), default=0) + 1
        buckets: dict[tuple[int, int], list[str]] = {}
        for nid in ordered_ids:
            li = node_lane_idx[nid]
            st_i = rank_map[nid]
            buckets.setdefault((li, st_i), []).append(nid)
        for (li, st_i), members in buckets.items():
            lane_sub_counts[li] = max(lane_sub_counts[li], len(members))
            for sub_i, nid in enumerate(members):
                placement[nid] = (li, st_i, sub_i)
    else:
        n_stages = max((len(le) for le in lane_entries), default=1)
        n_stages = max(n_stages, 1)
        for li, le in enumerate(lane_entries):
            for st_i, cfg_or_none in enumerate(le):
                if cfg_or_none is not None:
                    placement[str(cfg_or_none["id"])] = (li, st_i, 0)

    # Compute stage spans (columns for horizontal swimlanes, rows for vertical swimlanes)
    stage_spans = [0.0] * n_stages
    lane_inner_spans = [0.0] * n_lanes
    sub_gap = max(20.0, 1.7 * eff_tsize)

    for li in range(n_lanes):
        n_subs = lane_sub_counts[li]
        sub_max = [0.0] * n_subs
        for nid, (p_li, p_st, p_sub) in placement.items():
            if p_li != li:
                continue
            nw, nh = dims_by_id[nid]
            stage_spans[p_st] = max(stage_spans[p_st], nw if is_horiz else nh)
            sub_max[p_sub] = max(sub_max[p_sub], nh if is_horiz else nw)
        raw_inner = sum(s_m if s_m > 0 else 44.0 for s_m in sub_max) + sub_gap * max(n_subs - 1, 0)
        lane_inner_spans[li] = max(52.0, raw_inner)

    def_stage = max(stage_spans, default=96.0)
    stage_spans = [sp if sp > 0 else (def_stage if def_stage > 0 else 96.0) for sp in stage_spans]

    # Stage gaps & internal lane breathing room
    base_sgap = (max(44.0, 3.4 * eff_tsize) if is_horiz else max(36.0, 2.8 * eff_tsize)) + 0.7 * arrow_len
    stage_gaps = [base_sgap] * max(n_stages - 1, 0)
    lane_pad_cross = [max(24.0, 1.9 * eff_tsize)] * n_lanes

    for u_id, v_id, ekw in norm_edges:
        if u_id not in placement or v_id not in placement or u_id == v_id:
            continue
        lu, su, _ = placement[u_id]
        lv, sv, _ = placement[v_id]
        elbl = ekw.get("label")
        lw, lh = self._measureEdgeLabelSpan(elbl, eff_etsize, None, latex) if elbl is not None else (0.0, 0.0)
        if su != sv:
            s0, s1 = min(su, sv), max(su, sv)
            if lw > 0 or lh > 0:
                need = ((lw + 1.4 * eff_etsize + 0.8 * arrow_len) if is_horiz else (lh + 1.3 * eff_etsize + 0.6 * arrow_len))
                per_s = need / (s1 - s0)
                for sg in range(s0, s1):
                    stage_gaps[sg] = max(stage_gaps[sg], per_s)
            if lu == lv and abs(sv - su) > 1:
                # Intra-lane skip/feedback edge needs extra lane corridor height/width!
                lane_pad_cross[lu] = max(lane_pad_cross[lu], 34.0 + (lh if is_horiz else lw))
        elif lu != lv and (lw > 0 or lh > 0):
            l0, l1 = min(lu, lv), max(lu, lv)
            extra_c = ((lh + 1.1 * eff_etsize) if is_horiz else (lw + 1.2 * eff_etsize)) / max(1, l1 - l0)
            lane_pad_cross[l0] = max(lane_pad_cross[l0], 0.5 * extra_c + 16.0)
            lane_pad_cross[l1] = max(lane_pad_cross[l1], 0.5 * extra_c + 16.0)

    user_sgaps = self._resolveFlowGaps(
        col_gap if is_horiz else row_gap,
        max(n_stages - 1, 0),
        "col_gap" if is_horiz else "row_gap",
    )
    if user_sgaps is not None:
        stage_gaps = list(user_sgaps)
    user_lgaps_override = self._resolveFlowGaps(
        row_gap if is_horiz else col_gap,
        max(n_lanes - 1, 0),
        "row_gap" if is_horiz else "col_gap",
    )

    # Measure header banner size
    hdr_tsize = round(0.95 * eff_tsize, 2)
    title_dims = [
        self._measureEdgeLabelSpan(ls.get("title", ""), hdr_tsize, "bold", latex)
        for ls in raw_lanes
    ]
    if header_size is not None:
        hdr_span = max(28.0, float(header_size))
    elif is_horiz:
        if header_rotate:
            hdr_span = max((th for _, th in title_dims), default=16.0) + 24.0
        else:
            hdr_span = max((tw for tw, _ in title_dims), default=72.0) + 30.0
    else:
        hdr_span = max((th for _, th in title_dims), default=16.0) + 24.0

    lane_band_spans: list[float] = []
    for li in range(n_lanes):
        min_for_title = (title_dims[li][0] + 24.0) if (not is_horiz or header_rotate) else (title_dims[li][1] + 24.0)
        band_sz = max(min_for_title, lane_inner_spans[li] + 2.0 * lane_pad_cross[li])
        if user_lgaps_override is not None and li < n_lanes - 1:
            band_sz = max(band_sz, lane_inner_spans[li] + float(user_lgaps_override[li]))
        lane_band_spans.append(band_sz)

    p = float(pad)
    body_pad = max(24.0, 1.9 * eff_tsize)
    stages_total = sum(stage_spans) + sum(stage_gaps) + 2.0 * body_pad
    lanes_total = sum(lane_band_spans) + lgap_px * max(n_lanes - 1, 0)

    total_w = (hdr_span + stages_total if is_horiz else lanes_total) + 2.0 * p
    total_h = (lanes_total if is_horiz else hdr_span + stages_total) + 2.0 * p

    if self._auto_width or (self.auto_bounds and total_w > float(self.width) + 0.5):
        self._base_width = round(total_w, 2)
        self.width = self._base_width
        self._auto_width = False
    if self._auto_height or (self.auto_bounds and total_h > float(self.height) + 0.5):
        self._base_height = round(total_h, 2)
        self.height = self._base_height
        self._auto_height = False

    self._used_auto_layout = True
    x0_outer = 0.5 * (float(self.width) - (total_w - 2.0 * p))
    y0_outer = 0.5 * (float(self.height) - (total_h - 2.0 * p))

    # Stage center coordinates along the flow axis
    st_lo = (x0_outer + hdr_span + body_pad) if is_horiz else (y0_outer + hdr_span + body_pad)
    st_hi = st_lo + sum(stage_spans) + sum(stage_gaps)
    stage_centers = self._distributeExtents(stage_spans, st_lo, st_hi, min_gaps=stage_gaps)

    # Lane band intervals along the cross-lane axis
    lane_intervals: list[tuple[float, float]] = []
    cur_l = y0_outer if is_horiz else x0_outer
    for li, b_sp in enumerate(lane_band_spans):
        lane_intervals.append((cur_l, cur_l + b_sp))
        cur_l += b_sp + lgap_px

    lane_ids_out: list[list[str | None]] = []
    with self.batch():
        # 1) Emit nodes inside their assigned (lane, stage, sub-track) cells
        for li, le in enumerate(lane_entries):
            l_lo, l_hi = lane_intervals[li]
            n_subs = lane_sub_counts[li]
            sub_centers = self._distributeExtents(
                [lane_inner_spans[li] / n_subs] * n_subs,
                l_lo + lane_pad_cross[li],
                l_hi - lane_pad_cross[li],
                min_gaps=[sub_gap * 0.5] * max(n_subs - 1, 0),
            )
            row_ids: list[str | None] = []
            for cell in le:
                if cell is None:
                    row_ids.append(None)
                    continue
                nid = str(cell["id"])
                _, st_i, sub_i = placement[nid]
                sc = stage_centers[st_i]
                lc = sub_centers[min(sub_i, len(sub_centers) - 1)]
                nx, ny = (sc, lc) if is_horiz else (lc, sc)
                self._emitNodeFromDict(cfg_by_id[nid], nx, ny)
                row_ids.append(nid)
            lane_ids_out.append(row_ids)

        # 2) Emit swimlane bands + header cells behind all nodes and edges
        full_stage_span = hdr_span + stages_total
        for li, l_spec in enumerate(raw_lanes):
            l_lo, l_hi = lane_intervals[li]
            l_members = [nid for nid, (pli, _, _) in placement.items() if pli == li]
            fill_c, border_c, band_c, txt_c = self._resolveGroupPalette(
                l_spec.get("color"),
                l_spec.get("border"),
                l_spec.get("text_color"),
                variant=li,
            )
            if is_horiz:
                bx0, by0, bx1, by1 = x0_outer, l_lo, x0_outer + full_stage_span, l_hi
                hx0, hy0, hx1, hy1 = bx0, by0, bx0 + hdr_span, by1
            else:
                bx0, by0, bx1, by1 = l_lo, y0_outer, l_hi, y0_outer + full_stage_span
                hx0, hy0, hx1, hy1 = bx0, by0, bx1, by0 + hdr_span

            bw, bh = bx1 - bx0, by1 - by0
            rx = (
                max(0.0, min(float(corner_radius), 0.5 * bw, 0.5 * bh))
                if (lgap_px > 0.5 or n_lanes == 1)
                else 0.0
            )
            saved_len = len(self.contents)
            self.contents.append(
                f'<rect x="{bx0:.2f}" y="{by0:.2f}" width="{bw:.2f}" height="{bh:.2f}" rx="{rx:.2f}"'
                f' fill="{fill_c}" stroke="{border_c}" stroke-width="1.40"/>'
            )
            hw_box, hh_box = hx1 - hx0, hy1 - hy0
            self.contents.append(
                f'<rect x="{hx0:.2f}" y="{hy0:.2f}" width="{hw_box:.2f}" height="{hh_box:.2f}" rx="{rx:.2f}"'
                f' fill="{band_c}" stroke="{border_c}" stroke-width="1.40"/>'
            )
            title_val = l_spec.get("title", "")
            if title_val is not None and str(title_val) != "":
                tx, ty = 0.5 * (hx0 + hx1), 0.5 * (hy0 + hy1)
                rot_deg = -90.0 if (is_horiz and header_rotate) else 0.0
                if latex:
                    self.addLaTeX(title_val, tx, ty, scale=hdr_tsize / 16.0, rot=rot_deg, baseline="middle", anchor="middle", color=txt_c)
                else:
                    self.addText(title_val, tx, ty, color=txt_c, rotation=rot_deg, baseline="middle", anchor="middle", size=hdr_tsize, weight="bold")
            self._wrapFlowTooltip(saved_len, l_spec.get("tooltip"), default_header=title_val, latex_header=latex, accent_color=border_c)
            els = self.contents[saved_len:]
            del self.contents[saved_len:]
            frag = (
                els[0]
                if len(els) == 1 and els[0].startswith("<g")
                else '<g class="sf-flow-swimlane">\n' + "\n".join(els) + "\n</g>"
            )
            hbar_box = (hx0, hy0, hx1, hy1)
            self._static_label_boxes.append(hbar_box)
            lane_id = str(l_spec.get("id") or f"lane_{li + 1}")
            rec = {
                "id": lane_id,
                "label": title_val,
                "members": frozenset(l_members),
                "box": (bx0, by0, bx1, by1),
                "header_box": hbar_box,
                "avoid_non_members": False,
                "area": bw * bh,
                "content_idx": 0,
            }
            self.groups[lane_id] = rec
            self._insertBackgroundGroupMarkup(frag, rec)
            self._recordStaticBounds(bx0 - 1.0, by0 - 1.0, bx1 + 1.0, by1 + 1.0)

        # 3) Emit cross-lane and intra-lane edges
        for u_id, v_id, ekw in norm_edges:
            self._emitNormalizedEdge(
                u_id,
                v_id,
                ekw,
                default_elbow=elbow,
                default_directed=directed,
                default_latex=latex,
            )

    return lane_ids_out
