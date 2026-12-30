"""Optional Hybrid Path-MILP + Continuous VPSC router for :class:`~svgflow.flow.Flow`.

Implements the two-stage optimization architecture documented in
``docs/flow-layout-optimization.md`` (Section 4):

1. **Candidate generation** - for each elbow edge, generate a compact, order-independent,
   topologically diverse pool of obstacle-free routes (across candidate port pairs,
   2-point opposing-face straight chords, and corridor-penalized obstacle detours)
   together with discrete candidate label anchor boxes measured from exact font and
   vendored KaTeX metrics.
2. **Global sparse HiGHS MILP** - select one route (and linked label anchor) per edge,
   minimizing crossings (transversal + shared-corridor topological inversions via
   star-aggregated linearizations), bends, wirelength, port off-center drift, face/corridor
   crowding, and label-arrow intersections subject to hard conflict-clique non-overlap
   and straight-chord compatibility constraints.
3. **Continuous 1D VPSC refinement** - hand the MILP-selected discrete topology to
   :mod:`svgflow.vpsc` / :mod:`svgflow._flow_vpsc` for exact corner-safe port attachment
   coordinates and parallel corridor track nudging.

SciPy (``scipy>=1.9``) is imported lazily only when ``Flow(..., solver="milp")`` is used.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import time
from typing import TYPE_CHECKING, Any, Sequence

from . import _flow_vpsc
from .flow_validator import (
    NodeGeometry,
    _rect_node_interior_overlap_area,
    _rect_overlap_area,
    _segment_intersects_rect,
    _segments_properly_cross,
    _simplify_polyline,
    count_polyline_crossings,
)

if TYPE_CHECKING:
    from ._palettes import Point
    from .flow import Flow

__all__ = [
    "MilpSolverDiagnostics",
    "corridor_track_capacity",
    "decompose_crossing_bicliques",
    "require_scipy_milp",
    "solve_all_elbows_milp",
]

Point2D = tuple[float, float]
BBox = tuple[float, float, float, float]

_OPPOSITE: dict[str, str] = {"E": "W", "W": "E", "N": "S", "S": "N"}
_DIRS: dict[str, tuple[int, int]] = {"E": (1, 0), "S": (0, 1), "W": (-1, 0), "N": (0, -1)}

W_CROSS = 240.0
W_BEND = 54.0
W_LEN = 0.36
W_PORT_DISP = 0.85
W_RANK = 6.5
W_STRAIGHT_BONUS = -18.0
W_FACE_OVERFLOW = 460.0
W_CORRIDOR_SHARE = 32.0
W_CORRIDOR_OVERFLOW = 1400.0
W_LBL_EDGE = 265.0
W_LBL_EDGE_SLACK = 2200.0
W_LBL_CLIQUE_SLACK = 25000.0
W_BENDERS_SLACK = 35000.0
CORRIDOR_WALL_CLEAR = 8.0
MAX_BENDERS_CUTS = 3
MAX_CANDS_PER_EDGE = 12
MAX_CANDS_LARGE_GRAPH = 10
MAX_LABELS_PER_CAND = 6
MAX_POST_VPSC_LABELS = 10


@dataclass(frozen=True)
class MilpSolverDiagnostics:
    """Structured telemetry and status returned by the optional HiGHS MILP flow router."""

    status: str
    used_fallback: bool
    num_edges: int
    num_candidates: int
    num_label_candidates: int
    num_variables: int
    num_constraints: int
    candidate_gen_ms: float
    model_build_ms: float
    milp_solve_ms: float
    refinement_ms: float
    objective: float | None
    mip_gap: float | None
    message: str


@dataclass(frozen=True)
class _RouteCandidate:
    """Single discrete route option ``p in P_e`` for elbow edge ``edge_idx``."""

    edge_idx: int
    cand_idx: int
    from_port: str
    to_port: str
    points: tuple[Point2D, ...]
    bbox: BBox
    is_straight: bool
    straight_interval: tuple[float, float] | None
    bends: int
    length: float
    port_disp: float
    base_cost: float
    corridor_buckets: tuple[tuple[int, int, int], ...]
    fixed_segments: tuple[tuple[int, float, float, float, tuple[tuple[str, str], ...]], ...]


@dataclass(frozen=True)
class _LabelCandidate:
    """Single discrete label anchor option ``l in L_{e,p}`` linked to a route candidate."""

    edge_idx: int
    cand_idx: int
    lbl_idx: int
    bbox: BBox
    pad_bbox: BBox
    pierce_bbox: BBox
    inset_bbox: BBox
    seg_idx: int
    t_frac: float
    side_idx: int
    side_sgn: int
    seg_axis: int
    trans_extent: float
    is_wrapped: bool
    base_cost: float
    render_spec: tuple[Any, float, float, str, str, str, BBox]


def require_scipy_milp() -> tuple[Any, Any, Any, Any]:
    """Lazily import ``(milp, LinearConstraint, Bounds, csc_matrix)`` from SciPy."""
    try:
        from scipy.optimize import Bounds, LinearConstraint, milp
        from scipy.sparse import csc_matrix
    except ImportError as exc:
        raise ImportError(
            'Flow(solver="milp") requires SciPy>=1.9 (HiGHS); install it with `pip install "svgflow[optimize]"`.'
        ) from exc
    return milp, LinearConstraint, Bounds, csc_matrix


def _build_node_geoms(flow: "Flow") -> dict[str, NodeGeometry]:
    """Convert ``flow.nodes`` into immutable :class:`NodeGeometry` records for exact convex checks."""
    out: dict[str, NodeGeometry] = {}
    for nid, raw in flow.nodes.items():
        st = str(raw.get("type", "rectangle"))
        if st == "paralellogram":
            st = "parallelogram"
        pts = tuple((float(p[0]), float(p[1])) for p in raw.get("points", ()))
        out[nid] = NodeGeometry(
            id=nid,
            shape_type=st,
            x=float(raw["x"]),
            y=float(raw["y"]),
            w=float(raw["w"]),
            h=float(raw["h"]),
            rx=float(raw.get("rx", 0.0)),
            r=float(raw.get("r", 0.0)),
            a=float(raw.get("a", 0.0)),
            b=float(raw.get("b", 0.0)),
            points=pts,
        )
    return out


def _extract_fixed_segments(
    pts: Sequence[Point2D],
    u: str,
    fp: str,
    v: str,
    tp: str,
) -> tuple[tuple[int, float, float, float, tuple[tuple[str, str], ...]], ...]:
    """Return port-locked orthogonal segments ``(axis, coord, lo, hi, owner_faces)``."""
    n = len(pts)
    if n < 2:
        return ()
    out: list[tuple[int, float, float, float, tuple[tuple[str, str], ...]]] = []
    for i in range(n - 1):
        is_fixed = (n <= 3) or (i == 0) or (i == n - 2)
        if not is_fixed:
            continue
        pa, pb = pts[i], pts[i + 1]
        owners: list[tuple[str, str]] = []
        if i == 0:
            owners.append((u, fp))
        if i == n - 2:
            owners.append((v, tp))
        ow_tup = tuple(owners)
        if abs(pa[0] - pb[0]) <= 1e-3 and abs(pa[1] - pb[1]) > 1.0:
            out.append((0, 0.5 * (pa[0] + pb[0]), min(pa[1], pb[1]), max(pa[1], pb[1]), ow_tup))
        elif abs(pa[1] - pb[1]) <= 1e-3 and abs(pa[0] - pb[0]) > 1.0:
            out.append((1, 0.5 * (pa[1] + pb[1]), min(pa[0], pb[0]), max(pa[0], pb[0]), ow_tup))
    return tuple(out)


def _facing_gap_blocker(
    flow: "Flow",
    nid: str,
    pt: Point,
    port: str,
    stub: float,
) -> tuple[Point, Point] | None:
    """Return a virtual blocker segment across the midpoint to a closely facing collinear node, if any."""
    d = _DIRS[port]
    px, py = float(pt[0]), float(pt[1])
    best_gap = 4.8 * max(12.0, stub)
    best_mid: float | None = None
    for other_id in flow.nodes:
        if other_id == nid:
            continue
        bx0, by0, bx1, by1 = flow._nodeBBox(other_id, pad=0.0)
        if d[0] != 0:
            if py < by0 - 4.0 or py > by1 + 4.0:
                continue
            wall_x = bx0 if d[0] > 0 else bx1
            gap = (wall_x - px) * d[0]
            if 16.0 < gap < best_gap:
                best_gap = gap
                best_mid = px + 0.44 * gap * d[0]
        else:
            if px < bx0 - 4.0 or px > bx1 + 4.0:
                continue
            wall_y = by0 if d[1] > 0 else by1
            gap = (wall_y - py) * d[1]
            if 16.0 < gap < best_gap:
                best_gap = gap
                best_mid = py + 0.44 * gap * d[1]
    if best_mid is None:
        return None
    if d[0] != 0:
        return ((best_mid, py - 24.0), (best_mid, py + 24.0))
    return ((px - 24.0, best_mid), (px + 24.0, best_mid))
def _polyline_bbox(pts: Sequence[Point2D], pad: float = 1.0) -> BBox:
    """Return padded axis-aligned bounding box ``(x0, y0, x1, y1)`` of ``pts``."""
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def _extract_corridor_buckets(pts: Sequence[Point2D]) -> tuple[tuple[int, int, int], ...]:
    """Quantize interior orthogonal segments into ``(axis, coord_bin, span_bin)`` corridor keys."""
    if len(pts) < 4:
        return ()
    buckets: set[tuple[int, int, int]] = set()
    for pa, pb in zip(pts[1:-2], pts[2:-1]):
        if abs(pa[0] - pb[0]) <= 1e-3 and abs(pa[1] - pb[1]) > 8.0:
            x_bin = int(round(0.5 * (pa[0] + pb[0]) / 12.0))
            lo_b = int(math.floor(min(pa[1], pb[1]) / 64.0))
            hi_b = int(math.floor(max(pa[1], pb[1]) / 64.0))
            for sb in range(lo_b, hi_b + 1):
                buckets.add((0, x_bin, sb))
        elif abs(pa[1] - pb[1]) <= 1e-3 and abs(pa[0] - pb[0]) > 8.0:
            y_bin = int(round(0.5 * (pa[1] + pb[1]) / 12.0))
            lo_b = int(math.floor(min(pa[0], pb[0]) / 64.0))
            hi_b = int(math.floor(max(pa[0], pb[0]) / 64.0))
            for sb in range(lo_b, hi_b + 1):
                buckets.add((1, y_bin, sb))
    return tuple(sorted(buckets))


def corridor_track_capacity(width: float, wall_clear: float, track_sep: float) -> int:
    """Return exact maximum parallel tracks in a corridor of ``width`` (0 when ``width < 2 * wall_clear``)."""
    if track_sep <= 0.0:
        raise ValueError("track_sep must be positive")
    usable = width - 2.0 * wall_clear
    if usable < -1e-9:
        return 0
    return int(math.floor((usable + 1e-9) / track_sep)) + 1


@dataclass(frozen=True)
class _CorridorCapRow:
    """Precomputed linear capacity inequality for a bounded inter-obstacle corridor cross-section."""

    x_terms: tuple[tuple[tuple[int, int], float], ...]
    y_terms: tuple[tuple[int, float], ...]
    rhs: float
    force_elastic: bool


def _extract_bounded_corridors(flow: "Flow") -> list[tuple[int, float, float, float, float]]:
    """Decompose empty space between universal node obstacles into maximal 2-walled corridors ``(axis, w1, w2, lo, hi)``."""
    obs = [flow._nodeBBox(nid, pad=0.0) for nid in flow.nodes]
    if len(obs) < 2:
        return []

    corridors: list[tuple[int, float, float, float, float]] = []
    for c in (0, 1):
        e = 1 - c
        e_pts = sorted({round(float(b[e]), 4) for b in obs} | {round(float(b[e + 2]), 4) for b in obs})
        active_runs: dict[tuple[float, float], tuple[float, float, float, float]] = {}

        for k in range(len(e_pts) - 1):
            s_lo, s_hi = e_pts[k], e_pts[k + 1]
            if s_hi - s_lo <= 1e-3:
                continue
            s_mid = 0.5 * (s_lo + s_hi)
            c_ivs = sorted(
                (float(b[c]), float(b[c + 2]))
                for b in obs
                if float(b[e]) <= s_mid <= float(b[e + 2]) and float(b[e + 2]) - float(b[e]) > 1e-3
            )
            if len(c_ivs) < 2:
                for rw1, rw2, r_lo, r_hi in active_runs.values():
                    if r_hi - r_lo > 8.0:
                        corridors.append((c, rw1, rw2, r_lo, r_hi))
                active_runs.clear()
                continue

            merged_c: list[tuple[float, float]] = []
            for ic0, ic1 in c_ivs:
                if merged_c and ic0 <= merged_c[-1][1] + 1e-3:
                    merged_c[-1] = (merged_c[-1][0], max(merged_c[-1][1], ic1))
                else:
                    merged_c.append((ic0, ic1))

            step_walls: dict[tuple[float, float], tuple[float, float]] = {}
            for j in range(len(merged_c) - 1):
                w1, w2 = merged_c[j][1], merged_c[j + 1][0]
                if w2 - w1 > 1.0:
                    step_walls[(round(w1, 3), round(w2, 3))] = (w1, w2)

            for wk in list(active_runs.keys()):
                if wk not in step_walls:
                    rw1, rw2, r_lo, r_hi = active_runs.pop(wk)
                    if r_hi - r_lo > 8.0:
                        corridors.append((c, rw1, rw2, r_lo, r_hi))

            for wk, (w1, w2) in step_walls.items():
                if wk in active_runs:
                    rw1, rw2, r_lo, _ = active_runs[wk]
                    active_runs[wk] = (rw1, rw2, r_lo, s_hi)
                else:
                    active_runs[wk] = (w1, w2, s_lo, s_hi)

        for rw1, rw2, r_lo, r_hi in active_runs.values():
            if r_hi - r_lo > 8.0:
                corridors.append((c, rw1, rw2, r_lo, r_hi))

    return corridors


def _extract_corridor_capacity_rows(
    flow: "Flow",
    records: Sequence[dict[str, Any]],
    edge_cands: Sequence[Sequence[_RouteCandidate]],
    flat_labels: Sequence[tuple[int, _LabelCandidate]],
    static_segs: Sequence[tuple[Point, Point]],
) -> list[_CorridorCapRow]:
    """Build exact obstacle-bounded corridor track & side-label width packing inequalities."""
    corridors = _extract_bounded_corridors(flow)
    if not corridors:
        return []

    n_edges = len(records)
    chan = max(18.0, 1.35 * flow._defaultEdgeTextSize())
    track_sep = max(10.0, 0.7 * chan)
    d_wall = CORRIDOR_WALL_CLEAR

    # Pre-extract orthogonal segments for every candidate: (axis, coord, lo, hi, is_movable, owner_faces)
    cand_ortho_segs: dict[
        tuple[int, int],
        list[tuple[int, float, float, float, bool, tuple[tuple[str, str], ...]]],
    ] = {}
    for e_pos, rec in enumerate(records):
        u, v = str(rec["node1"]), str(rec["node2"])
        for rc in edge_cands[e_pos]:
            simp = _simplify_polyline(rc.points)
            n_s = len(simp)
            segs_rc: list[tuple[int, float, float, float, bool, tuple[tuple[str, str], ...]]] = []
            for si in range(n_s - 1):
                pa, pb = simp[si], simp[si + 1]
                if abs(pa[0] - pb[0]) <= 1e-3 and abs(pa[1] - pb[1]) > 1.0:
                    ax_s = 0
                elif abs(pa[1] - pb[1]) <= 1e-3 and abs(pa[0] - pb[0]) > 1.0:
                    ax_s = 1
                else:
                    continue
                e_s = 1 - ax_s
                coord_s = 0.5 * (pa[ax_s] + pb[ax_s])
                s0, s1 = min(pa[e_s], pb[e_s]), max(pa[e_s], pb[e_s])
                is_mov = n_s >= 4 and 1 <= si <= n_s - 3
                owners: list[tuple[str, str]] = []
                if si == 0:
                    owners.append((u, rc.from_port))
                if si == n_s - 2:
                    owners.append((v, rc.to_port))
                segs_rc.append((ax_s, coord_s, s0, s1, is_mov, tuple(owners)))
            cand_ortho_segs[(e_pos, rc.cand_idx)] = segs_rc

    # Index side-attached labels by (edge_idx, cand_idx, seg_axis)
    lbls_by_cand_axis: dict[tuple[int, int, int], list[tuple[int, _LabelCandidate]]] = {}
    for flat_idx, lc in flat_labels:
        if lc.side_sgn in (-1, 1) and lc.trans_extent > 0.0:
            lbls_by_cand_axis.setdefault((lc.edge_idx, lc.cand_idx, lc.seg_axis), []).append((flat_idx, lc))

    static_ortho: list[tuple[int, float, float, float]] = []
    for sa, sb in static_segs:
        sax, say = float(sa[0]), float(sa[1])
        sbx, sby = float(sb[0]), float(sb[1])
        if abs(sax - sbx) <= 1e-3 and abs(say - sby) > 1.0:
            static_ortho.append((0, 0.5 * (sax + sbx), min(say, sby), max(say, sby)))
        elif abs(say - sby) <= 1e-3 and abs(sax - sbx) > 1.0:
            static_ortho.append((1, 0.5 * (say + sby), min(sax, sbx), max(sax, sbx)))

    # Map canonical signature (x_terms, y_terms) -> minimum rhs across all cross-sections
    raw_rows: dict[
        tuple[tuple[tuple[tuple[int, int], float], ...], tuple[tuple[int, float], ...]],
        float,
    ] = {}

    for c, w1, w2, span_lo, span_hi in corridors:
        width = w2 - w1
        cap_tracks = corridor_track_capacity(width, d_wall, track_sep)
        if cap_tracks >= n_edges + len(static_ortho) + 3 and width >= 2.0 * d_wall + (n_edges + 3) * track_sep + 120.0:
            continue

        e_ax = 1 - c
        stat_ivs: list[tuple[float, float]] = []
        for ax_st, c_st, st0, st1 in static_ortho:
            if ax_st != c or not (w1 + 0.5 < c_st < w2 - 0.5):
                continue
            cl0, cl1 = max(st0, span_lo), min(st1, span_hi)
            if cl1 - cl0 > 8.0:
                stat_ivs.append((cl0 + 3.0, cl1 - 3.0))

        # Collect candidate route segments traversing (w1, w2) x [span_lo, span_hi]
        route_ivs: list[tuple[int, int, float, float, bool, tuple[tuple[str, str], ...]]] = []
        active_cand_keys: set[tuple[int, int]] = set()
        for e_pos in range(n_edges):
            for rc in edge_cands[e_pos]:
                b_rc = rc.bbox
                rc_c0, rc_c1 = (b_rc[0], b_rc[2]) if c == 0 else (b_rc[1], b_rc[3])
                rc_e0, rc_e1 = (b_rc[1], b_rc[3]) if c == 0 else (b_rc[0], b_rc[2])
                if rc_c1 <= w1 or rc_c0 >= w2 or rc_e1 <= span_lo or rc_e0 >= span_hi:
                    continue
                for ax_s, coord_s, s0, s1, is_mov, ow_tup in cand_ortho_segs[(e_pos, rc.cand_idx)]:
                    if ax_s != c or not (w1 + 0.5 < coord_s < w2 - 0.5):
                        continue
                    cl0, cl1 = max(s0, span_lo), min(s1, span_hi)
                    if cl1 - cl0 > 8.0:
                        route_ivs.append((e_pos, rc.cand_idx, cl0 + 3.0, cl1 - 3.0, is_mov, ow_tup))
                        active_cand_keys.add((e_pos, rc.cand_idx))

        if not route_ivs:
            continue

        # Collect side-attached labels belonging to active parallel candidates in this corridor
        lbl_ivs: list[tuple[int, int, int, float, float, float]] = []
        if cap_tracks >= 1:
            for e_pos, c_idx in sorted(active_cand_keys):
                for flat_idx, lc in lbls_by_cand_axis.get((e_pos, c_idx, c), ()):
                    tb = lc.bbox
                    tb_c0, tb_c1 = (tb[0], tb[2]) if c == 0 else (tb[1], tb[3])
                    tb_e0, tb_e1 = (tb[1], tb[3]) if c == 0 else (tb[0], tb[2])
                    ov_c = min(w2, tb_c1) - max(w1, tb_c0)
                    if ov_c <= 2.0:
                        continue
                    le0, le1 = max(tb_e0, span_lo), min(tb_e1, span_hi)
                    if le1 - le0 <= 2.0:
                        continue
                    eff_ext = min(lc.trans_extent, ov_c + 4.5)
                    extra_px = max(0.0, eff_ext + 2.5 - track_sep)
                    y_coeff = round(extra_px / track_sep, 4)
                    if y_coeff > 0.05:
                        lbl_ivs.append((flat_idx, e_pos, c_idx, le0, le1, y_coeff))

        # 1D Helly cross-section sweep across longitudinal interval endpoints
        ev_set: set[float] = set()
        for a0, a1 in stat_ivs:
            ev_set.add(round(a0, 3))
            ev_set.add(round(a1, 3))
        for _, _, a0, a1, _, _ in route_ivs:
            ev_set.add(round(a0, 3))
            ev_set.add(round(a1, 3))
        for _, _, _, a0, a1, _ in lbl_ivs:
            ev_set.add(round(a0, 3))
            ev_set.add(round(a1, 3))
        ev_pts = sorted(ev_set)
        if len(ev_pts) < 2:
            continue

        for q in range(len(ev_pts) - 1):
            if ev_pts[q + 1] - ev_pts[q] <= 0.5:
                continue
            mid = 0.5 * (ev_pts[q] + ev_pts[q + 1])
            n_stat = sum(1 for a0, a1 in stat_ivs if a0 <= mid <= a1)

            mult_by_cand: dict[tuple[int, int], int] = {}
            any_movable = False
            owner_sets: list[set[tuple[str, str]]] = []
            for e_pos, c_idx, a0, a1, is_mov, ow_tup in route_ivs:
                if a0 <= mid <= a1:
                    key_ec = (e_pos, c_idx)
                    mult_by_cand[key_ec] = mult_by_cand.get(key_ec, 0) + 1
                    if is_mov:
                        any_movable = True
                    else:
                        owner_sets.append(set(ow_tup))

            if not mult_by_cand:
                continue
            # Pure shared-face port-approach stubs (with zero interior movable trunks) are spaced
            # at PORT_MIN_SEP by _solve_port_attachments and already bounded by face capacity (2).
            if not any_movable and owner_sets and set.intersection(*owner_sets):
                continue

            max_by_e: dict[int, int] = {}
            for (e_pos, _), mult in mult_by_cand.items():
                if mult > max_by_e.get(e_pos, 0):
                    max_by_e[e_pos] = mult
            max_possible_tracks = n_stat + sum(max_by_e.values())

            x_terms = tuple((k_ec, float(mult_by_cand[k_ec])) for k_ec in sorted(mult_by_cand))
            if cap_tracks == 0 or max_possible_tracks > cap_tracks:
                rhs_tr = 0.0 if cap_tracks == 0 else float(max(0, cap_tracks - n_stat))
                sig_tr = (x_terms, ())
                if sig_tr not in raw_rows or rhs_tr < raw_rows[sig_tr]:
                    raw_rows[sig_tr] = rhs_tr

            if cap_tracks >= 1 and lbl_ivs:
                active_y: list[tuple[int, float]] = []
                max_y_by_cand: dict[tuple[int, int], float] = {}
                for flat_idx, e_pos, c_idx, le0, le1, y_coeff in lbl_ivs:
                    if (e_pos, c_idx) in mult_by_cand and le0 <= mid <= le1:
                        active_y.append((flat_idx, y_coeff))
                        if y_coeff > max_y_by_cand.get((e_pos, c_idx), 0.0):
                            max_y_by_cand[(e_pos, c_idx)] = y_coeff
                if active_y:
                    rhs_bud = round((width - 2.0 * d_wall) / track_sep + 1.0 - float(n_stat), 4)
                    max_comb_by_e: dict[int, float] = {}
                    for (e_pos, c_idx), mult in mult_by_cand.items():
                        val_ec = float(mult) + max_y_by_cand.get((e_pos, c_idx), 0.0)
                        if val_ec > max_comb_by_e.get(e_pos, 0.0):
                            max_comb_by_e[e_pos] = val_ec
                    if sum(max_comb_by_e.values()) > rhs_bud + 1e-4:
                        y_terms = tuple(sorted(active_y))
                        sig_cb = (x_terms, y_terms)
                        if sig_cb not in raw_rows or rhs_bud < raw_rows[sig_cb]:
                            raw_rows[sig_cb] = rhs_bud

    if not raw_rows:
        return []

    # Prune dominated pure-track unit-coefficient rows (S1 subset S2 with rhs2 <= rhs1)
    unit_pure = [
        (sig, rhs, {k_ec for k_ec, mult in sig[0]})
        for sig, rhs in raw_rows.items()
        if not sig[1] and all(abs(mult - 1.0) <= 1e-9 for _, mult in sig[0])
    ]
    dropped_sigs: set[Any] = set()
    for i1, (sig1, rhs1, set1) in enumerate(unit_pure):
        if any(
            i2 != i1 and rhs2 <= rhs1 + 1e-9 and set1.issubset(set2)
            for i2, (_, rhs2, set2) in enumerate(unit_pure)
        ):
            dropped_sigs.add(sig1)

    out_rows: list[_CorridorCapRow] = []
    for (x_terms, y_terms), rhs_val in raw_rows.items():
        if (x_terms, y_terms) in dropped_sigs:
            continue
        # Check whether the minimum achievable LHS across all candidate options already exceeds rhs_val
        x_by_e: dict[int, dict[int, float]] = {}
        for (e_pos, c_idx), coeff_x in x_terms:
            x_by_e.setdefault(e_pos, {})[c_idx] = coeff_x
        y_by_ec: dict[tuple[int, int], dict[int, float]] = {}
        for flat_idx, coeff_y in y_terms:
            lc_f = flat_labels[flat_idx][1]
            y_by_ec.setdefault((lc_f.edge_idx, lc_f.cand_idx), {})[lc_f.lbl_idx] = coeff_y

        min_lhs = 0.0
        for e_pos, c_map in x_by_e.items():
            if len(c_map) < len(edge_cands[e_pos]):
                continue
            # Every candidate of edge e_pos participates in this corridor row!
            e_min = math.inf
            for rc_e in edge_cands[e_pos]:
                base_v = c_map.get(rc_e.cand_idx, 0.0)
                if y_terms:
                    lcs_ec = flat_labels  # check if all labels of (e_pos, rc_e.cand_idx) are in y_by_ec
                    ym = y_by_ec.get((e_pos, rc_e.cand_idx))
                    if ym:
                        # Count total label options generated for (e_pos, rc_e.cand_idx)
                        n_tot_l = sum(
                            1 for _, l_obj in lcs_ec if l_obj.edge_idx == e_pos and l_obj.cand_idx == rc_e.cand_idx
                        )
                        if len(ym) >= n_tot_l and n_tot_l > 0:
                            base_v += min(ym.values())
                if base_v < e_min:
                    e_min = base_v
            if math.isfinite(e_min):
                min_lhs += e_min

        out_rows.append(
            _CorridorCapRow(
                x_terms=x_terms,
                y_terms=y_terms,
                rhs=rhs_val,
                force_elastic=(min_lhs > rhs_val + 1e-6),
            )
        )
    return out_rows


def _ranked_port_pairs(
    flow: "Flow",
    node1: str,
    node2: str,
    orig_fp: str | None,
    orig_tp: str | None,
) -> list[tuple[str, str]]:
    """Return an order-independent ranked list of candidate ``(from_port, to_port)`` pairs."""
    auto1, auto2 = flow._autoPorts(node1, node2)
    f0 = (orig_fp or auto1).upper()
    t0 = (orig_tp or auto2).upper()
    if orig_fp is not None and orig_tp is not None:
        return [(f0, t0)]
    if orig_fp is not None:
        return [(f0, t0)] + [(f0, tp) for tp in ("W", "E", "N", "S") if tp != t0]
    if orig_tp is not None:
        return [(f0, t0)] + [(fp, t0) for fp in ("E", "W", "S", "N") if fp != f0]

    dx = float(flow.nodes[node2]["x"]) - float(flow.nodes[node1]["x"])
    dy = float(flow.nodes[node2]["y"]) - float(flow.nodes[node1]["y"])
    cands: list[tuple[str, str]] = [(f0, t0)]
    if abs(dx) > 18.0 and abs(dy) > 18.0:
        v_out, v_in = ("S", "N") if dy > 0 else ("N", "S")
        h_out, h_in = ("E", "W") if dx > 0 else ("W", "E")
        if abs(dy) >= abs(dx):
            cands.extend([(v_out, v_in), (v_out, h_in), (h_out, v_in), (h_out, h_in)])
        else:
            cands.extend([(h_out, h_in), (v_out, h_in), (h_out, v_in), (v_out, v_in)])
        cands.extend([(v_out, v_out), (v_in, v_in), (h_out, h_out), (h_in, h_in), (v_in, h_out), (h_in, v_out)])
    elif abs(dx) >= abs(dy):
        if dx < 0:
            cands.extend([("S", "S"), ("N", "N"), ("S", "E"), ("N", "E"), ("S", "W"), ("N", "W")])
        else:
            cands.extend([("N", "N"), ("S", "S"), ("N", "W"), ("S", "W"), ("E", "N"), ("E", "S")])
    else:
        v_in = "N" if dy > 0 else "S"
        v_out = "S" if dy > 0 else "N"
        cands.extend([("E", "E"), ("W", "W"), ("E", v_in), ("W", v_in), (v_out, "E"), (v_out, "W")])

    dedup: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for pair in cands:
        if pair not in seen:
            seen.add(pair)
            dedup.append(pair)
    return dedup


def _generate_edge_candidates(
    flow: "Flow",
    rec: dict[str, Any],
    static_segs: Sequence[tuple[Point, Point]],
    max_cands: int = MAX_CANDS_PER_EDGE,
) -> list[_RouteCandidate]:
    """Generate topologically diverse, order-independent route candidates for ``rec``."""
    idx = int(rec["idx"])
    u, v = str(rec["node1"]), str(rec["node2"])
    p = rec["params"]
    wp_list = p["waypoints"]
    stub = float(p["stub"])
    clearance = max(8.0, 0.45 * max(8.0, stub))

    if wp_list:
        fp = str(rec["from_port"]).upper()
        tp = str(rec["to_port"]).upper()
        pts_wp = flow._simplifyPath([flow.getPort(u, fp), *wp_list, flow.getPort(v, tp)])  # type: ignore[arg-type]
        t_pts = tuple((float(pt[0]), float(pt[1])) for pt in pts_wp)
        simp = _simplify_polyline(t_pts)
        bends = max(0, len(simp) - 2)
        plen = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(t_pts[:-1], t_pts[1:]))
        return [
            _RouteCandidate(
                edge_idx=idx,
                cand_idx=0,
                from_port=fp,
                to_port=tp,
                points=t_pts,
                bbox=_polyline_bbox(t_pts),
                is_straight=(len(simp) == 2),
                straight_interval=None,
                bends=bends,
                length=plen,
                port_disp=0.0,
                base_cost=0.0,
                corridor_buckets=(),
                fixed_segments=_extract_fixed_segments(t_pts, u, fp, v, tp),
            )
        ]

    orig_fp = rec.get("orig_from_port")
    orig_tp = rec.get("orig_to_port")
    port_pairs = _ranked_port_pairs(flow, u, v, orig_fp, orig_tp)
    f0, t0 = port_pairs[0]

    dx = float(flow.nodes[v]["x"]) - float(flow.nodes[u]["x"])
    dy = float(flow.nodes[v]["y"]) - float(flow.nodes[u]["y"])
    same_row_backward_tight = False
    if (
        orig_fp is None
        and orig_tp is None
        and dx < -1e-3
        and abs(dy) <= 0.65 * (float(flow.nodes[u]["h"]) + float(flow.nodes[v]["h"]))
    ):
        raw_p1_x = float(flow.getPort(u, f0)[0])  # type: ignore[arg-type]
        raw_p2_x = float(flow.getPort(v, t0)[0])  # type: ignore[arg-type]
        clear_gap = raw_p1_x - raw_p2_x
        if clear_gap < 2.2 * stub:
            same_row_backward_tight = True
        elif p["label"] is not None:
            etsz = float(p["text_size"])
            lw, _ = flow._measureEdgeLabelSpan(p["label"], etsz, p["text_style"], p["latex"])
            if lw > clear_gap - 6.0:
                same_row_backward_tight = True

    raw_pool: list[tuple[float, str, str, tuple[Point2D, ...], bool, tuple[float, float] | None]] = []
    seen_sigs: set[tuple[Any, ...]] = set()

    def _try_add(
        fp: str,
        tp: str,
        pts_seq: Sequence[Point],
        rank_i: int,
        is_str: bool,
        str_iv: tuple[float, float] | None,
    ) -> tuple[Point2D, ...] | None:
        """Validate, deduplicate, score, and record one candidate polyline."""
        t_pts = tuple((float(pt[0]), float(pt[1])) for pt in pts_seq)
        if len(t_pts) < 2:
            return None
        if flow._routeHitsObstacles(t_pts, u, v, clearance * 0.62, ()):
            return None
        simp = _simplify_polyline(t_pts)
        sig = (fp, tp, is_str, tuple((int(round(x / 5.0)), int(round(y / 5.0))) for x, y in simp))
        if sig in seen_sigs:
            return None
        seen_sigs.add(sig)

        bends = max(0, len(simp) - 2)
        plen = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(t_pts[:-1], t_pts[1:]))
        static_cross = sum(
            1
            for sa, sb in static_segs
            for pa, pb in zip(simp[:-1], simp[1:])
            if _segments_properly_cross(pa, pb, (float(sa[0]), float(sa[1])), (float(sb[0]), float(sb[1])))
        )
        u_c = float(flow.nodes[u]["y"] if fp in ("E", "W") else flow.nodes[u]["x"])
        v_c = float(flow.nodes[v]["y"] if tp in ("E", "W") else flow.nodes[v]["x"])
        p_disp = (
            abs(t_pts[0][1 if fp in ("E", "W") else 0] - u_c)
            + abs(t_pts[-1][1 if tp in ("E", "W") else 0] - v_c)
        )
        tight_p = 540.0 if (same_row_backward_tight and (fp, tp) == (f0, t0)) else 0.0
        str_bonus = W_STRAIGHT_BONUS if is_str else 0.0
        cost = (
            W_CROSS * static_cross
            + W_BEND * bends
            + W_LEN * plen
            + W_PORT_DISP * p_disp
            + W_RANK * rank_i
            + tight_p
            + str_bonus
        )
        raw_pool.append((cost, fp, tp, t_pts, is_str, str_iv))
        return t_pts

    for rank_i, (fp, tp) in enumerate(port_pairs):
        p1 = flow.getPort(u, fp)  # type: ignore[arg-type]
        p2 = flow.getPort(v, tp)  # type: ignore[arg-type]

        # 1. Opposing-face 2-point straight chord probe over shared flat-wall overlap
        if _OPPOSITE[fp] == tp and u != v:
            ax = 1 if fp in ("E", "W") else 0
            main = 1 - ax
            c1 = float(p1[ax])
            c2 = float(p2[ax])
            lo1, hi1 = flow._portWallRange(u, fp, 2, c1)
            lo2, hi2 = flow._portWallRange(v, tp, 2, c2)
            ov_lo, ov_hi = max(lo1, lo2), min(hi1, hi2)
            if ov_lo <= ov_hi + 1e-6:
                u_half = max(4.0, 0.5 * (hi1 - lo1))
                v_half = max(4.0, 0.5 * (hi2 - lo2))
                w1, w2 = 1.0 / (u_half * u_half), 1.0 / (v_half * v_half)
                t_ideal = (w1 * c1 + w2 * c2) / (w1 + w2)
                m_lo = min(float(p1[main]), float(p2[main])) + 2.0
                m_hi = max(float(p1[main]), float(p2[main])) - 2.0
                open_ivs: list[tuple[float, float]] = [(ov_lo, ov_hi)]
                if m_hi > m_lo:
                    for other_id in flow.nodes:
                        if other_id == u or other_id == v:
                            continue
                        ob = flow._nodeBBox(other_id, pad=clearance)
                        ob_m0, ob_m1 = (ob[0], ob[2]) if main == 0 else (ob[1], ob[3])
                        if ob_m1 <= m_lo or ob_m0 >= m_hi:
                            continue
                        ob_t0, ob_t1 = (ob[1], ob[3]) if main == 0 else (ob[0], ob[2])
                        nxt_ivs: list[tuple[float, float]] = []
                        for s_lo, s_hi in open_ivs:
                            if ob_t1 <= s_lo + 1e-6 or ob_t0 >= s_hi - 1e-6:
                                nxt_ivs.append((s_lo, s_hi))
                            else:
                                if ob_t0 > s_lo + 1e-6:
                                    nxt_ivs.append((s_lo, ob_t0))
                                if ob_t1 < s_hi - 1e-6:
                                    nxt_ivs.append((ob_t1, s_hi))
                        open_ivs = nxt_ivs
                        if not open_ivs:
                            break
                if open_ivs:
                    open_ivs.sort(key=lambda iv: abs(min(max(t_ideal, iv[0]), iv[1]) - t_ideal))
                    for sub_lo, sub_hi in open_ivs:
                        t_opt = min(max(t_ideal, sub_lo), sub_hi)
                        q1 = flow._portPointAtTransverse(u, fp, t_opt)
                        q2 = flow._portPointAtTransverse(v, tp, t_opt)
                        fwd = (float(q2[main]) - float(q1[main])) * _DIRS[fp][main]
                        if fwd > 4.0 and abs(float(q1[ax]) - float(q2[ax])) <= 1e-4:
                            if not flow._routeHitsObstacles([q1, q2], u, v, clearance, static_segs):
                                _try_add(fp, tp, [q1, q2], rank_i, True, (sub_lo, sub_hi))
                                break

        # 2. Primary shortest obstacle-avoiding Hanan route
        pts_1 = flow._routeWithObstacles(u, p1, fp, v, p2, tp, stub, static_segs)
        added_1 = _try_add(fp, tp, pts_1, rank_i, False, None)

        # 2b. Early-turn short-stub variant when another node sits directly opposite p1 or p2
        if rank_i < 3:
            blk1 = _facing_gap_blocker(flow, u, p1, fp, stub)
            blk2 = _facing_gap_blocker(flow, v, p2, tp, stub)
            extra_blks = [b for b in (blk1, blk2) if b is not None]
            if extra_blks:
                pts_short = flow._routeWithObstacles(u, p1, fp, v, p2, tp, stub, [*static_segs, *(extra_blks * 4)])
                _try_add(fp, tp, pts_short, rank_i, False, None)

        # 3. Corridor-diversified detour variants (penalize interior trunks to uncover opposite flanks)
        if added_1 is not None and len(added_1) >= 4 and rank_i < 4:
            interior_1 = list(zip(added_1[1:-2], added_1[2:-1]))
            if interior_1:
                pen_1 = [*static_segs, *(interior_1 * 4)]
                pts_2 = flow._routeWithObstacles(u, p1, fp, v, p2, tp, stub, pen_1)
                added_2 = _try_add(fp, tp, pts_2, rank_i, False, None)
                if added_2 is not None and len(added_2) >= 4 and rank_i < 2:
                    interior_2 = list(zip(added_2[1:-2], added_2[2:-1]))
                    if interior_2:
                        pen_12 = [*pen_1, *(interior_2 * 4)]
                        pts_3 = flow._routeWithObstacles(u, p1, fp, v, p2, tp, stub, pen_12)
                        _try_add(fp, tp, pts_3, rank_i, False, None)

    # Fallback if every candidate clipped a tight manual obstacle margin
    if not raw_pool:
        p1_f = flow.getPort(u, f0)  # type: ignore[arg-type]
        p2_f = flow.getPort(v, t0)  # type: ignore[arg-type]
        pts_f = flow._routeWithObstacles(u, p1_f, f0, v, p2_f, t0, stub, static_segs)
        t_pts_f = tuple((float(pt[0]), float(pt[1])) for pt in pts_f)
        simp_f = _simplify_polyline(t_pts_f)
        plen_f = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(t_pts_f[:-1], t_pts_f[1:]))
        raw_pool.append((W_LEN * plen_f, f0, t0, t_pts_f, False, None))

    # Select up to max_cands while guaranteeing port-pair diversity (best route per distinct (fp, tp)
    # before secondary same-port detours, so outer perimeter wraps like E->E are never crowded out!).
    straight_items = sorted([it for it in raw_pool if it[4]], key=lambda it: it[0])
    by_pair: dict[tuple[str, str], list[tuple[float, str, str, tuple[Point2D, ...], bool, tuple[float, float] | None]]] = {}
    for it in raw_pool:
        if not it[4]:
            by_pair.setdefault((it[1], it[2]), []).append(it)
    for grp_p in by_pair.values():
        grp_p.sort(key=lambda it: it[0])
    ordered_groups = sorted(by_pair.values(), key=lambda g: g[0][0])

    selected = list(straight_items[:max_cands])
    round_k = 0
    while len(selected) < max_cands:
        added_any = False
        for grp_p in ordered_groups:
            if round_k < len(grp_p):
                selected.append(grp_p[round_k])
                added_any = True
                if len(selected) >= max_cands:
                    break
        if not added_any:
            break
        round_k += 1

    out: list[_RouteCandidate] = []
    for c_idx, (cost, fp, tp, t_pts, is_str, str_iv) in enumerate(selected):
        simp = _simplify_polyline(t_pts)
        bends = max(0, len(simp) - 2)
        plen = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(t_pts[:-1], t_pts[1:]))
        u_c = float(flow.nodes[u]["y"] if fp in ("E", "W") else flow.nodes[u]["x"])
        v_c = float(flow.nodes[v]["y"] if tp in ("E", "W") else flow.nodes[v]["x"])
        p_disp = (
            abs(t_pts[0][1 if fp in ("E", "W") else 0] - u_c)
            + abs(t_pts[-1][1 if tp in ("E", "W") else 0] - v_c)
        )
        out.append(
            _RouteCandidate(
                edge_idx=idx,
                cand_idx=c_idx,
                from_port=fp,
                to_port=tp,
                points=t_pts,
                bbox=_polyline_bbox(t_pts),
                is_straight=is_str,
                straight_interval=str_iv,
                bends=bends,
                length=plen,
                port_disp=p_disp,
                base_cost=cost,
                corridor_buckets=_extract_corridor_buckets(simp),
                fixed_segments=_extract_fixed_segments(simp, u, fp, v, tp),
            )
        )
    return out


def _enumerate_polyline_label_candidates(
    flow: "Flow",
    rec: dict[str, Any],
    edge_idx: int,
    cand_idx: int,
    points: Sequence[Point2D],
    node_geoms: dict[str, NodeGeometry],
    group_header_boxes: Sequence[BBox],
    static_label_boxes: Sequence[BBox],
    static_segs: Sequence[tuple[Point, Point]],
    *,
    other_elbow_segs: Sequence[tuple[int, Point2D, Point2D]] = (),
    stage1_hint: _LabelCandidate | None = None,
    max_keep: int = MAX_LABELS_PER_CAND,
) -> list[_LabelCandidate]:
    """Enumerate, score, and diversify discrete label anchor candidates along ``points``."""
    p = rec["params"]
    label = p["label"]
    if label is None or str(label) == "":
        return []

    u, v = str(rec["node1"]), str(rec["node2"])
    label_segment = p["label_segment"]
    text_size = p["text_size"]
    text_style = p["text_style"]
    latex = bool(p["latex"])
    gap = float(text_size) * float(flow.style.label_gap) + float(p["thickness"]) / 2.0

    segments = list(zip(points[:-1], points[1:]))
    if not segments:
        return []
    seg_lens = [float(math.hypot(b[0] - a[0], b[1] - a[1])) for a, b in segments]
    max_len = max(seg_lens, default=0.0)
    if label_segment == "longest":
        cand_indices = sorted(
            [i for i, sl in enumerate(seg_lens) if sl >= max(16.0, 0.28 * max_len)],
            key=lambda i: -seg_lens[i],
        )[:3]
        if not cand_indices:
            cand_indices = [max(range(len(segments)), key=lambda i: seg_lens[i])]
    else:
        s_pin = max(0, min(len(segments) - 1, int(label_segment)))
        cand_indices = [s_pin]

    node_boxes_pad = [flow._nodeBBox(nid, 3.0) for nid in flow.nodes]
    soft_node_boxes = [flow._nodeBBox(nid, 10.0) for nid in flow.nodes]
    port_boxes = [
        (float(ep[0]) - 10.0, float(ep[1]) - 10.0, float(ep[0]) + 10.0, float(ep[1]) + 10.0)
        for ep in (points[0], points[-1])
    ]
    group_borders = [
        ((float(ga[0]), float(ga[1])), (float(gb[0]), float(gb[1])))
        for ga, gb in flow._groupBorderSegments()
    ]
    scored_raw: list[
        tuple[
            float,
            float,
            BBox,
            BBox,
            BBox,
            BBox,
            int,
            float,
            int,
            int,
            int,
            float,
            bool,
            tuple[Any, float, float, str, str, str, BBox],
        ]
    ] = []

    for s_idx in cand_indices:
        (ax, ay), (bx, by) = points[s_idx], points[s_idx + 1]
        slen = seg_lens[s_idx]
        is_horiz = abs(ay - by) < 1e-5
        seg_axis = 1 if is_horiz else 0
        prev_pt = points[s_idx - 1] if s_idx > 0 else (float(flow.nodes[u]["x"]), float(flow.nodes[u]["y"]))
        next_pt = (
            points[s_idx + 2]
            if (s_idx + 2) < len(points)
            else (float(flow.nodes[v]["x"]), float(flow.nodes[v]["y"]))
        )

        label_variants: list[tuple[Any, bool]] = [(label, False)]
        if label_segment == "longest":
            base_tf = [0.5, 0.28, 0.72, 0.16, 0.84] if slen >= 72.0 else ([0.5, 0.28, 0.72] if slen >= 40.0 else [0.5])
            t_list = list(flow._segmentWallSplitFracs((ax, ay), (bx, by), base_tf))
        else:
            t_list = [0.5]

        if is_horiz:
            comp = flow._compactEdgeLabelForSpan(label, max(slen - 6.0, 28.0), text_size, text_style, latex)
            if comp != label:
                label_variants.append((comp, True))
            if label_segment == "longest" and slen >= 72.0 and abs(bx - ax) > 1e-3:
                seg_x0, seg_x1 = min(ax, bx), max(ax, bx)
                band_y = gap + 2.4 * float(text_size)
                occ = sorted(
                    (max(seg_x0, nb[0]), min(seg_x1, nb[2]))
                    for nb in node_boxes_pad
                    if nb[1] - band_y <= ay <= nb[3] + band_y and nb[2] > seg_x0 and nb[0] < seg_x1
                )
                merged_occ: list[tuple[float, float]] = []
                for ox0, ox1 in occ:
                    if merged_occ and ox0 <= merged_occ[-1][1] + 1.0:
                        merged_occ[-1] = (merged_occ[-1][0], max(merged_occ[-1][1], ox1))
                    else:
                        merged_occ.append((ox0, ox1))
                open_pockets: list[tuple[float, float]] = []
                cur_x = seg_x0
                for ox0, ox1 in merged_occ:
                    if ox0 - cur_x >= 24.0:
                        open_pockets.append((cur_x, ox0))
                    cur_x = max(cur_x, ox1)
                if seg_x1 - cur_x >= 24.0:
                    open_pockets.append((cur_x, seg_x1))
                best_pocket_w = 0.0
                for gx0, gx1 in open_pockets:
                    gmx = 0.5 * (gx0 + gx1)
                    tf_p = min(0.90, max(0.10, (gmx - ax) / (bx - ax)))
                    if all(abs(tf_p - et) > 0.025 for et in t_list):
                        t_list.append(tf_p)
                    best_pocket_w = max(best_pocket_w, gx1 - gx0)
                if best_pocket_w >= 28.0:
                    comp_p = flow._compactEdgeLabelForSpan(label, max(best_pocket_w - 6.0, 28.0), text_size, text_style, latex)
                    if comp_p != label and all(comp_p != lv for lv, _ in label_variants):
                        label_variants.append((comp_p, True))

        t_fracs = tuple(t_list)
        seg_lo = min(float(ax), float(bx)) if is_horiz else min(float(ay), float(by))
        seg_hi = max(float(ax), float(bx)) if is_horiz else max(float(ay), float(by))

        for eff_lbl, is_wrapped in label_variants:
            for tf in t_fracs:
                px = ax + tf * (bx - ax)
                py = ay + tf * (by - ay)
                if is_horiz:
                    both_above = (prev_pt[1] < py - 1e-5) and (next_pt[1] < py - 1e-5)
                    both_below = (prev_pt[1] > py + 1e-5) and (next_pt[1] > py + 1e-5)
                    if both_above and not both_below:
                        side_specs: list[tuple[float, float, str, str, str, int, int, float]] = [
                            (px, py + gap, "middle", "hanging", "hanging", 0, 1, 0.0),
                            (px, py - gap, "middle", "auto", "text-top", 1, -1, 95.0),
                        ]
                    elif both_below and not both_above:
                        side_specs = [
                            (px, py - gap, "middle", "auto", "text-top", 0, -1, 0.0),
                            (px, py + gap, "middle", "hanging", "hanging", 1, 1, 95.0),
                        ]
                    else:
                        side_specs = [
                            (px, py - gap, "middle", "auto", "text-top", 0, -1, 0.0),
                            (px, py + gap, "middle", "hanging", "hanging", 1, 1, 12.0),
                        ]
                    probe_w, _ = flow._measureEdgeLabelSpan(eff_lbl, text_size, text_style, latex)
                    if probe_w > slen - 4.0:
                        span_x0, span_x1 = px - 0.5 * probe_w - 2.0, px + 0.5 * probe_w + 2.0
                        flank_tops = [
                            nb[1] for nb in node_boxes_pad if nb[2] > span_x0 and nb[0] < span_x1 and nb[1] <= py <= nb[3]
                        ]
                        flank_bots = [
                            nb[3] for nb in node_boxes_pad if nb[2] > span_x0 and nb[0] < span_x1 and nb[1] <= py <= nb[3]
                        ]
                        if flank_tops:
                            ct_y = min(flank_tops) - 2.5
                            if ct_y < py - gap - 1.0:
                                side_specs.append((px, ct_y, "middle", "auto", "text-top", 2, 0, 42.0 + 0.35 * (py - ct_y)))
                        if flank_bots:
                            cb_y = max(flank_bots) + 2.5
                            if cb_y > py + gap + 1.0:
                                side_specs.append((px, cb_y, "middle", "hanging", "hanging", 3, 0, 54.0 + 0.35 * (cb_y - py)))
                else:
                    both_right = (prev_pt[0] > px + 1e-5) and (next_pt[0] > px + 1e-5)
                    both_left = (prev_pt[0] < px - 1e-5) and (next_pt[0] < px - 1e-5)
                    if both_right and not both_left:
                        side_specs = [
                            (px - gap, py, "end", "middle", "middle", 0, -1, 0.0),
                            (px + gap, py, "start", "middle", "middle", 1, 1, 95.0),
                        ]
                    elif both_left and not both_right:
                        side_specs = [
                            (px + gap, py, "start", "middle", "middle", 0, 1, 0.0),
                            (px - gap, py, "end", "middle", "middle", 1, -1, 95.0),
                        ]
                    else:
                        side_specs = [
                            (px + gap, py, "start", "middle", "middle", 0, 1, 0.0),
                            (px - gap, py, "end", "middle", "middle", 1, -1, 12.0),
                        ]

                for lx, ly, anc, base_svg, base_tex, side_i, side_sgn, side_pen in side_specs:
                    tb_raw = flow._flowTextBounds(
                        eff_lbl, lx, ly, text_size, anchor=anc, baseline=base_svg, text_style=text_style, latex=latex
                    )
                    tb = (float(tb_raw[0]), float(tb_raw[1]), float(tb_raw[2]), float(tb_raw[3]))
                    pad_tb = (tb[0] - 2.0, tb[1] - 1.5, tb[2] + 2.0, tb[3] + 1.5)
                    breath_tb = (tb[0] - 8.0, tb[1] - 6.0, tb[2] + 8.0, tb[3] + 6.0)
                    inset_tb = (tb[0] + 1.5, tb[1] + 1.5, tb[2] - 1.5, tb[3] - 1.5)
                    pierce_tb = (tb[0] + 1.0, tb[1] + 1.0, tb[2] - 1.0, tb[3] - 1.0)
                    if pierce_tb[2] <= pierce_tb[0] or pierce_tb[3] <= pierce_tb[1]:
                        pierce_tb = tb

                    if side_sgn == -1:
                        trans_ext = max(0.0, (py - tb[1]) if is_horiz else (px - tb[0]))
                    elif side_sgn == 1:
                        trans_ext = max(0.0, (tb[3] - py) if is_horiz else (tb[2] - px))
                    else:
                        trans_ext = 0.0

                    node_ov = 0.0
                    for ng in node_geoms.values():
                        if _rect_overlap_area(pad_tb, ng.bbox) > 0.0:
                            node_ov += _rect_node_interior_overlap_area(pad_tb, ng, inset=1.0)
                    for ghb in group_header_boxes:
                        node_ov += _rect_overlap_area(pad_tb, ghb)
                    soft_ov = sum(_rect_overlap_area(tb, snb) for snb in soft_node_boxes)
                    port_ov_hits = sum(1 for pbx in port_boxes if _rect_overlap_area(tb, pbx) > 0.0)

                    stat_lbl_ov = sum(_rect_overlap_area(pad_tb, slb) for slb in static_label_boxes)
                    own_seg_hits = sum(
                        1
                        for sg_j, (qa, qb) in enumerate(segments)
                        if sg_j != s_idx and _segment_intersects_rect(qa, qb, pad_tb)
                    )
                    own_corner_near = sum(
                        1
                        for sg_j, (qa, qb) in enumerate(segments)
                        if sg_j != s_idx and _segment_intersects_rect(qa, qb, breath_tb)
                    )
                    stat_seg_hits = sum(
                        1
                        for sa, sb in static_segs
                        if _segment_intersects_rect((float(sa[0]), float(sa[1])), (float(sb[0]), float(sb[1])), pierce_tb)
                    )
                    grp_border_hits = sum(1 for ga, gb in group_borders if _segment_intersects_rect(ga, gb, tb))
                    grp_border_near = sum(
                        1 for ga, gb in group_borders if _segment_intersects_rect(ga, gb, pad_tb)
                    ) - grp_border_hits

                    other_pierce_edges: set[int] = set()
                    other_pad_edges: set[int] = set()
                    if other_elbow_segs:
                        for f_idx, qa_o, qb_o in other_elbow_segs:
                            if f_idx == edge_idx:
                                continue
                            if f_idx not in other_pad_edges and _segment_intersects_rect(qa_o, qb_o, pad_tb):
                                other_pad_edges.add(f_idx)
                                if (
                                    inset_tb[2] > inset_tb[0]
                                    and inset_tb[3] > inset_tb[1]
                                    and _segment_intersects_rect(qa_o, qb_o, inset_tb)
                                ):
                                    other_pierce_edges.add(f_idx)

                    lbl_lo, lbl_hi = (tb[0], tb[2]) if is_horiz else (tb[1], tb[3])
                    lbl_span = lbl_hi - lbl_lo
                    crowd_pen = 0.0
                    if side_sgn != 0:
                        if slen < lbl_span + 18.0:
                            crowd_pen += 3.0 * (lbl_span + 18.0 - slen)
                            if len(segments) > 1 and slen < lbl_span + 6.0:
                                crowd_pen += 55.0
                        if lbl_lo - seg_lo < 8.0:
                            crowd_pen += 6.5 * (8.0 - max(-12.0, lbl_lo - seg_lo))
                        if seg_hi - lbl_hi < 8.0:
                            crowd_pen += 6.5 * (8.0 - max(-12.0, seg_hi - lbl_hi))

                    hint_bonus = 0.0
                    if stage1_hint is not None and side_sgn == stage1_hint.side_sgn and is_wrapped == stage1_hint.is_wrapped:
                        hcx = 0.5 * (stage1_hint.bbox[0] + stage1_hint.bbox[2])
                        hcy = 0.5 * (stage1_hint.bbox[1] + stage1_hint.bbox[3])
                        tcx = 0.5 * (tb[0] + tb[2])
                        tcy = 0.5 * (tb[1] + tb[3])
                        if math.hypot(tcx - hcx, tcy - hcy) <= 28.0:
                            hint_bonus = -4.0

                    n_other_pierce = len(other_pierce_edges)
                    n_other_halo = max(0, len(other_pad_edges) - n_other_pierce)
                    base_c = (
                        side_pen
                        + 26.0 * abs(tf - 0.5)
                        - 0.14 * min(slen, 220.0)
                        + (16.0 if is_wrapped else 0.0)
                        + crowd_pen
                        + 38.0 * port_ov_hits
                        + (65.0 + 1.0 * soft_ov if soft_ov > 0.0 else 0.0)
                        + 220.0 * own_seg_hits
                        + 85.0 * own_corner_near
                        + W_LBL_EDGE_SLACK * (stat_seg_hits + n_other_pierce)
                        + 95.0 * n_other_halo
                        + 1100.0 * grp_border_hits
                        + 340.0 * max(0, grp_border_near)
                        + (4500.0 + 20.0 * stat_lbl_ov if stat_lbl_ov > 0.5 else 0.0)
                        + (2400.0 + 14.0 * node_ov if node_ov > 0.5 else 0.0)
                        + hint_bonus
                    )
                    defect = node_ov + stat_lbl_ov + 1000.0 * (stat_seg_hits + n_other_pierce)
                    render_spec = (eff_lbl, lx, ly, anc, base_svg, base_tex, tb)
                    scored_raw.append(
                        (
                            defect,
                            base_c,
                            tb,
                            pad_tb,
                            pierce_tb,
                            inset_tb,
                            s_idx,
                            tf,
                            side_i,
                            side_sgn,
                            seg_axis,
                            trans_ext,
                            is_wrapped,
                            render_spec,
                        )
                    )

    if not scored_raw:
        return []

    clean = [it for it in scored_raw if it[0] <= 0.5]
    source_list = clean if clean else scored_raw
    source_list.sort(key=lambda it: (it[0], it[1]))

    chosen: list[_LabelCandidate] = []

    def _overlaps_chosen(tb_box: BBox) -> bool:
        a_area = max(1.0, (tb_box[2] - tb_box[0]) * (tb_box[3] - tb_box[1]))
        return any(
            _rect_overlap_area(tb_box, prev.bbox)
            > 0.72 * min(a_area, max(1.0, (prev.bbox[2] - prev.bbox[0]) * (prev.bbox[3] - prev.bbox[1])))
            for prev in chosen
        )

    def _append_item(it: tuple[Any, ...]) -> None:
        (_, base_c, tb, pad_tb, pierce_tb, inset_tb, s_idx, tf, side_i, side_sgn, seg_axis, trans_ext, is_wrapped, rspec) = it
        chosen.append(
            _LabelCandidate(
                edge_idx=edge_idx,
                cand_idx=cand_idx,
                lbl_idx=len(chosen),
                bbox=tb,
                pad_bbox=pad_tb,
                pierce_bbox=pierce_tb,
                inset_bbox=inset_tb,
                seg_idx=s_idx,
                t_frac=tf,
                side_idx=side_i,
                side_sgn=side_sgn,
                seg_axis=seg_axis,
                trans_extent=trans_ext,
                is_wrapped=is_wrapped,
                base_cost=base_c,
                render_spec=rspec,
            )
        )

    # First pass: guarantee segment & side diversity (best candidate per distinct (seg_idx, side_sgn))
    seen_buckets: set[tuple[int, int]] = set()
    used_indices: set[int] = set()
    for idx_it, it in enumerate(source_list):
        b_key = (int(it[6]), int(it[9]))
        if b_key in seen_buckets or _overlaps_chosen(it[2]):
            continue
        seen_buckets.add(b_key)
        used_indices.add(idx_it)
        _append_item(it)
        if len(chosen) >= max_keep:
            return chosen

    # Second pass: fill remaining capacity with lowest-cost geometrically distinct shifted/wrapped anchors
    for idx_it, it in enumerate(source_list):
        if idx_it in used_indices or _overlaps_chosen(it[2]):
            continue
        _append_item(it)
        if len(chosen) >= max_keep:
            break
    return chosen


def _generate_label_candidates_for_route(
    flow: "Flow",
    rec: dict[str, Any],
    route: _RouteCandidate,
    node_geoms: dict[str, NodeGeometry],
    group_header_boxes: Sequence[BBox],
    static_label_boxes: Sequence[BBox],
    static_segs: Sequence[tuple[Point, Point]],
) -> list[_LabelCandidate]:
    """Generate diverse discrete label anchor boxes ``L_{e,p}`` along ``route``."""
    return _enumerate_polyline_label_candidates(
        flow,
        rec,
        route.edge_idx,
        route.cand_idx,
        route.points,
        node_geoms,
        group_header_boxes,
        static_label_boxes,
        static_segs,
        max_keep=MAX_LABELS_PER_CAND,
    )


def _extract_maximal_label_cliques(
    label_vars: Sequence[tuple[int, _LabelCandidate]],
) -> list[tuple[int, ...]]:
    """Build multi-choice conflict cliques over overlapping label boxes across distinct edges.

    Because every edge selects at most one label anchor overall (``sum_{p,l} y_{e,p,l} <= 1``),
    any two label variables of the *same* edge are automatically mutually exclusive. Including
    same-edge SOS1 exclusivity inside the conflict graph lifts cross-product pairwise overlaps
    into compact RLT-tight spatial cliques ``sum_{y in Q} y <= 1`` with 10-40x fewer rows.
    """
    m = len(label_vars)
    if m < 2:
        return []

    cross_adj: list[set[int]] = [set() for _ in range(m)]
    same_edge: dict[int, set[int]] = {}
    for i in range(m):
        same_edge.setdefault(label_vars[i][1].edge_idx, set()).add(i)

    conflict_edges: list[tuple[int, int]] = []
    for i in range(m):
        _, la = label_vars[i]
        ba = la.pad_bbox
        for j in range(i + 1, m):
            _, lb = label_vars[j]
            if la.edge_idx == lb.edge_idx:
                continue
            bb = lb.pad_bbox
            if ba[2] <= bb[0] or bb[2] <= ba[0] or ba[3] <= bb[1] or bb[3] <= ba[1]:
                continue
            if _rect_overlap_area(ba, bb) > 0.5:
                cross_adj[i].add(j)
                cross_adj[j].add(i)
                conflict_edges.append((i, j))

    if not conflict_edges:
        return []

    covered: set[tuple[int, int]] = set()
    cliques: list[tuple[int, ...]] = []
    conflict_edges.sort(key=lambda e: -(len(cross_adj[e[0]]) + len(cross_adj[e[1]])))

    for u_i, v_i in conflict_edges:
        if (u_i, v_i) in covered:
            continue
        clique = [u_i, v_i]
        eu = label_vars[u_i][1].edge_idx
        ev = label_vars[v_i][1].edge_idx
        cand_pool = (
            (cross_adj[u_i] & cross_adj[v_i])
            | ((same_edge[eu] & cross_adj[v_i]) - {u_i})
            | ((same_edge[ev] & cross_adj[u_i]) - {v_i})
        )
        for w_i in sorted(cand_pool, key=lambda idx_w: -len(cross_adj[idx_w])):
            ew = label_vars[w_i][1].edge_idx
            if all((ew == label_vars[c_i][1].edge_idx) or (w_i in cross_adj[c_i]) for c_i in clique):
                clique.append(w_i)
        for idx_a in range(len(clique)):
            ea = label_vars[clique[idx_a]][1].edge_idx
            for idx_b in range(idx_a + 1, len(clique)):
                eb = label_vars[clique[idx_b]][1].edge_idx
                if ea == eb:
                    continue
                a_c, b_c = clique[idx_a], clique[idx_b]
                covered.add((a_c, b_c) if a_c < b_c else (b_c, a_c))
        cliques.append(tuple(label_vars[c_i][0] for c_i in clique))
    return cliques


def decompose_crossing_bicliques(
    mat: Sequence[Sequence[int]],
) -> list[tuple[tuple[int, ...], tuple[int, ...]]]:
    """Partition an integer crossing matrix ``mat`` into a minimum-cardinality set of disjoint level-set bicliques.

    For every level ``l in 1..max(mat)``, the binary matrix ``B_{i,j}^{(l)} = 1[mat[i][j] >= l]`` is
    partitioned into disjoint combinatorial rectangles ``A_t x C_t`` so that:
      * ``sum_t 1[(i, j) in A_t x C_t] == mat[i][j]`` for every candidate pair ``(i, j)`` (exact, zero double-counting),
      * each rectangle becomes one RLT-strengthened MILP row ``sum_{i in A_t} x_{e1,i} + sum_{j in C_t} x_{e2,j} - z_t <= 1``.
    """
    k1 = len(mat)
    if k1 == 0:
        return []
    k2 = len(mat[0])
    if k2 == 0:
        return []
    m_max = max((max(row) for row in mat), default=0)
    if m_max <= 0:
        return []

    def _mask_to_indices(mask: int, limit: int) -> tuple[int, ...]:
        return tuple(idx for idx in range(limit) if (mask >> idx) & 1)

    out: list[tuple[tuple[int, ...], tuple[int, ...]]] = []
    for level in range(1, m_max + 1):
        row_masks = [
            sum((1 << j) for j in range(k2) if mat[i][j] >= level)
            for i in range(k1)
        ]
        if not any(row_masks):
            continue

        # Strategy 1: Merge twin rows sharing identical non-zero column bitmasks
        by_rmask: dict[int, list[int]] = {}
        for i, rm in enumerate(row_masks):
            if rm:
                by_rmask.setdefault(rm, []).append(i)
        part_rows = [(tuple(r_list), _mask_to_indices(rm, k2)) for rm, r_list in by_rmask.items()]

        # Strategy 2: Merge twin columns sharing identical non-zero row bitmasks
        by_cmask: dict[int, list[int]] = {}
        for j in range(k2):
            cm = sum((1 << i) for i in range(k1) if (row_masks[i] >> j) & 1)
            if cm:
                by_cmask.setdefault(cm, []).append(j)
        part_cols = [(_mask_to_indices(cm, k1), tuple(c_list)) for cm, c_list in by_cmask.items()]

        best_part = part_rows if len(part_rows) <= len(part_cols) else part_cols
        if len(best_part) <= 1:
            out.extend(best_part)
            continue

        # Strategy 3: Greedy maximal-area disjoint sub-rectangle peeling
        rem = list(row_masks)
        part_greedy: list[tuple[tuple[int, ...], tuple[int, ...]]] = []
        while any(rem):
            best_area = 0
            best_rows: tuple[int, ...] = ()
            best_cmask = 0
            active_rows = [i for i, rm in enumerate(rem) if rm]
            for i0 in active_rows:
                m0 = rem[i0]
                full0 = tuple(r for r in active_rows if (rem[r] & m0) == m0)
                area0 = len(full0) * m0.bit_count()
                if area0 > best_area:
                    best_area = area0
                    best_rows = full0
                    best_cmask = m0
                cur_m = m0
                others = sorted(
                    (r for r in active_rows if r != i0 and (rem[r] & cur_m)),
                    key=lambda r: -(rem[r] & cur_m).bit_count(),
                )
                for r_nxt in others:
                    inter = cur_m & rem[r_nxt]
                    if not inter:
                        break
                    full_inter = tuple(r for r in active_rows if (rem[r] & inter) == inter)
                    area_i = len(full_inter) * inter.bit_count()
                    if area_i > best_area:
                        best_area = area_i
                        best_rows = full_inter
                        best_cmask = inter
                    cur_m = inter
            part_greedy.append((best_rows, _mask_to_indices(best_cmask, k2)))
            for r_cov in best_rows:
                rem[r_cov] &= ~best_cmask
            if len(part_greedy) >= len(best_part):
                break

        if not any(rem) and len(part_greedy) < len(best_part):
            best_part = part_greedy
        out.extend(best_part)

    return out


def _shared_face_stub_crossings(
    flow: "Flow",
    rec1: dict[str, Any],
    rc1: _RouteCandidate,
    rec2: dict[str, Any],
    rc2: _RouteCandidate,
) -> int:
    """Count crossings induced after VPSC port slotting when ``rc1`` and ``rc2`` share a face."""
    u1, v1 = str(rec1["node1"]), str(rec1["node2"])
    u2, v2 = str(rec2["node1"]), str(rec2["node2"])
    ends1 = (("from", u1, rc1.from_port, v1, rc1.to_port), ("to", v1, rc1.to_port, u1, rc1.from_port))
    ends2 = (("from", u2, rc2.from_port, v2, rc2.to_port), ("to", v2, rc2.to_port, u2, rc2.from_port))

    extra = 0
    for side1, nid1, port1, opp1, opp_p1 in ends1:
        for side2, nid2, port2, opp2, opp_p2 in ends2:
            if nid1 != nid2 or port1 != port2:
                continue
            hx, hy = float(flow.nodes[nid1]["x"]), float(flow.nodes[nid1]["y"])
            ox1, oy1 = float(flow.nodes[opp1]["x"]), float(flow.nodes[opp1]["y"])
            ox2, oy2 = float(flow.nodes[opp2]["x"]), float(flow.nodes[opp2]["y"])
            d1_k = (oy1 - hy) if port1 in ("E", "W") else (ox1 - hx)
            d2_k = (oy2 - hy) if port1 in ("E", "W") else (ox2 - hx)
            k1 = (1.0 / d1_k) if (port1 == opp_p1 and abs(d1_k) > 1e-3) else d1_k
            k2 = (1.0 / d2_k) if (port1 == opp_p2 and abs(d2_k) > 1e-3) else d2_k
            slot_pref = -1 if (k1, rc1.edge_idx) < (k2, rc2.edge_idx) else 1

            s1 = _simplify_polyline(rc1.points if side1 == "from" else list(reversed(rc1.points)))
            s2 = _simplify_polyline(rc2.points if side2 == "from" else list(reversed(rc2.points)))
            if len(s1) < 2 or len(s2) < 2:
                continue

            axis = 0 if port1 in ("E", "W") else 1
            trans = 1 - axis
            d_sign = _DIRS[port1][axis]
            len1 = (s1[1][axis] - s1[0][axis]) * d_sign
            len2 = (s2[1][axis] - s2[0][axis]) * d_sign
            t1 = (
                (1 if s1[2][trans] - s1[1][trans] > 1e-3 else (-1 if s1[2][trans] - s1[1][trans] < -1e-3 else 0))
                if len(s1) >= 3
                else 0
            )
            t2 = (
                (1 if s2[2][trans] - s2[1][trans] > 1e-3 else (-1 if s2[2][trans] - s2[1][trans] < -1e-3 else 0))
                if len(s2) >= 3
                else 0
            )

            if len1 < len2 - 1e-3:
                if t1 != 0 and slot_pref == -t1:
                    extra += 1
            elif len2 < len1 - 1e-3:
                if t2 != 0 and slot_pref == t2:
                    extra += 1
            else:
                if t1 != 0 and t2 == -t1 and slot_pref == -t1:
                    extra += 1
    return extra


def _face_slot_sort_key(
    flow: "Flow",
    nid: str,
    port: str,
    rec: dict[str, Any],
    rc: _RouteCandidate,
    side: str,
) -> tuple[float, int]:
    """Return the exact ``_computePortSlots`` sort key ``(sort_k, edge_idx)`` on ``(nid, port)``."""
    u, v = str(rec["node1"]), str(rec["node2"])
    opp_id = v if side == "from" else u
    opp_port = rc.to_port if side == "from" else rc.from_port
    hx, hy = float(flow.nodes[nid]["x"]), float(flow.nodes[nid]["y"])
    ox, oy = float(flow.nodes[opp_id]["x"]), float(flow.nodes[opp_id]["y"])
    delta = (oy - hy) if port in ("E", "W") else (ox - hx)
    sort_k = (1.0 / delta) if (port == opp_port and abs(delta) > 1e-3) else delta
    return (sort_k, rc.edge_idx)


def _map_label_to_raw_vpsc_spec(
    rc: _RouteCandidate,
    lc: _LabelCandidate,
    raw_pts: Sequence[Sequence[float]],
) -> tuple[int, int, int, float, float, float] | None:
    """Map Stage-1 chosen ``lc`` onto an interior movable segment of ``raw_pts`` for label-aware VPSC."""
    if lc.side_sgn not in (-1, 1) or len(raw_pts) < 4 or lc.seg_idx >= len(rc.points) - 1:
        return None
    oa, ob = rc.points[lc.seg_idx], rc.points[lc.seg_idx + 1]
    c = lc.seg_axis
    e = 1 - c
    oc = 0.5 * (oa[c] + ob[c])
    oe0, oe1 = min(oa[e], ob[e]), max(oa[e], ob[e])
    span_lo, span_hi = (lc.bbox[1], lc.bbox[3]) if c == 0 else (lc.bbox[0], lc.bbox[2])

    best_i: int | None = None
    best_ov = 2.0
    for i in range(1, len(raw_pts) - 2):
        pa, pb = raw_pts[i], raw_pts[i + 1]
        if abs(pa[c] - pb[c]) > 1e-4 or abs(pa[e] - pb[e]) <= 1.0:
            continue
        if abs(pa[c] - oc) > 2.5:
            continue
        re0, re1 = min(pa[e], pb[e]), max(pa[e], pb[e])
        ov = min(oe1, re1) - max(oe0, re0)
        if ov > best_ov:
            best_ov = ov
            best_i = i
    if best_i is None:
        return None
    return (best_i, c, lc.side_sgn, lc.trans_extent, span_lo, span_hi)


def _polish_labels_post_vpsc(
    flow: "Flow",
    records: Sequence[dict[str, Any]],
    nudged: dict[int, list[Point]],
    chosen_labels: dict[int, _LabelCandidate],
    node_geoms: dict[str, NodeGeometry],
    group_hdrs: Sequence[BBox],
    static_lbls: Sequence[BBox],
    static_segs: Sequence[tuple[Point, Point]],
    milp_fn: Any,
    LinearConstraint: Any,
    Bounds: Any,
    csc_matrix: Any,
) -> bool:
    """Re-solve exact global label placement on post-VPSC polylines; return True if any hard defect remained."""
    final_elbow_segs: list[tuple[int, Point2D, Point2D]] = []
    for e_pos in range(len(records)):
        pts_f = nudged[e_pos]
        for pa, pb in zip(pts_f[:-1], pts_f[1:]):
            final_elbow_segs.append((e_pos, (float(pa[0]), float(pa[1])), (float(pb[0]), float(pb[1]))))

    post_cands: dict[int, list[_LabelCandidate]] = {}
    for e_pos, rec in enumerate(records):
        rec.pop("_milp_placed_label", None)
        rec.pop("_milp_placed_pts", None)
        lbl_val = rec["params"]["label"]
        if lbl_val is None or str(lbl_val) == "":
            continue
        pts_e = [(float(pt[0]), float(pt[1])) for pt in nudged[e_pos]]
        if len(pts_e) < 2:
            continue
        lcs_post = _enumerate_polyline_label_candidates(
            flow,
            rec,
            e_pos,
            0,
            pts_e,
            node_geoms,
            group_hdrs,
            static_lbls,
            static_segs,
            other_elbow_segs=final_elbow_segs,
            stage1_hint=chosen_labels.get(e_pos),
            max_keep=MAX_POST_VPSC_LABELS,
        )
        if lcs_post:
            post_cands[e_pos] = lcs_post

    if not post_cands:
        return False

    def _has_hard_post_defect(winners: dict[int, _LabelCandidate]) -> bool:
        win_list = list(winners.values())
        if any(lc.base_cost >= W_LBL_EDGE_SLACK - 100.0 for lc in win_list):
            return True
        for i in range(len(win_list)):
            ba = win_list[i].bbox
            for j in range(i + 1, len(win_list)):
                if _rect_overlap_area(ba, win_list[j].bbox) > 3.5:
                    return True
        return False

    # Fast path (0.02 ms): if independent per-edge argmins have zero pairwise overlap,
    # they attain the unconstrained global lower bound and are provably integer-optimal!
    indep_best = {e_pos: min(lcs, key=lambda lc: lc.base_cost) for e_pos, lcs in post_cands.items()}
    indep_items = list(indep_best.items())
    any_indep_conflict = False
    for i in range(len(indep_items)):
        ba = indep_items[i][1].pad_bbox
        for j in range(i + 1, len(indep_items)):
            bb = indep_items[j][1].pad_bbox
            if ba[2] <= bb[0] or bb[2] <= ba[0] or ba[3] <= bb[1] or bb[3] <= ba[1]:
                continue
            if _rect_overlap_area(ba, bb) > 0.5:
                any_indep_conflict = True
                break
        if any_indep_conflict:
            break

    if not any_indep_conflict:
        for e_pos, lc_win in indep_best.items():
            records[e_pos]["_milp_placed_label"] = lc_win.render_spec
            records[e_pos]["_milp_placed_pts"] = list(nudged[e_pos])
        return _has_hard_post_defect(indep_best)

    # Build tiny independent-set IP over edges participating in post-VPSC label conflicts
    all_post_flat: list[tuple[int, _LabelCandidate]] = []
    for e_pos in sorted(post_cands):
        for lc in post_cands[e_pos]:
            all_post_flat.append((len(all_post_flat), lc))

    cliques_post = _extract_maximal_label_cliques(all_post_flat)
    if not cliques_post:
        for e_pos, lc_win in indep_best.items():
            records[e_pos]["_milp_placed_label"] = lc_win.render_spec
            records[e_pos]["_milp_placed_pts"] = list(nudged[e_pos])
        return _has_hard_post_defect(indep_best)

    def _solve_post_ip(strict_clq: bool) -> tuple[Any, dict[tuple[int, int], int]]:
        c_p: list[float] = []
        lb_p: list[float] = []
        ub_p: list[float] = []
        int_p: list[int] = []
        v_map: dict[tuple[int, int], int] = {}
        for col_i, lc in all_post_flat:
            c_p.append(lc.base_cost)
            lb_p.append(0.0)
            ub_p.append(1.0)
            int_p.append(1)
            v_map[(lc.edge_idx, lc.lbl_idx)] = col_i

        r_idx: list[int] = []
        c_idx: list[int] = []
        vals: list[float] = []
        r_lo: list[float] = []
        r_hi: list[float] = []

        for e_pos, lcs in post_cands.items():
            rid = len(r_lo)
            for lc in lcs:
                r_idx.append(rid)
                c_idx.append(v_map[(e_pos, lc.lbl_idx)])
                vals.append(1.0)
            r_lo.append(1.0)
            r_hi.append(1.0)

        for clq in cliques_post:
            rid = len(r_lo)
            for col_y in clq:
                r_idx.append(rid)
                c_idx.append(col_y)
                vals.append(1.0)
            if not strict_clq:
                sv_col = len(c_p)
                c_p.append(W_LBL_CLIQUE_SLACK)
                lb_p.append(0.0)
                ub_p.append(float(len(clq)))
                int_p.append(0)
                r_idx.append(rid)
                c_idx.append(sv_col)
                vals.append(-1.0)
            r_lo.append(-math.inf)
            r_hi.append(1.0)

        mat_p = csc_matrix((vals, (r_idx, c_idx)), shape=(len(r_lo), len(c_p)))
        opts_p: dict[str, Any] = {"disp": False, "mip_rel_gap": 0.0, "time_limit": 0.5}
        res_p = milp_fn(
            c=c_p,
            integrality=int_p,
            bounds=Bounds(lb_p, ub_p),
            constraints=LinearConstraint(mat_p, r_lo, r_hi),
            options=opts_p,
        )
        return res_p, v_map

    res_p, v_map = _solve_post_ip(strict_clq=True)
    if res_p.x is None:
        res_p, v_map = _solve_post_ip(strict_clq=False)

    chosen_post: dict[int, _LabelCandidate] = {}
    if res_p.x is not None:
        for e_pos, lcs in post_cands.items():
            best_lc = max(lcs, key=lambda lc: float(res_p.x[v_map[(e_pos, lc.lbl_idx)]]))
            chosen_post[e_pos] = best_lc
            records[e_pos]["_milp_placed_label"] = best_lc.render_spec
            records[e_pos]["_milp_placed_pts"] = list(nudged[e_pos])
    else:
        placed_boxes: list[BBox] = []
        for e_pos in sorted(post_cands):
            lcs = post_cands[e_pos]
            best_lc = min(
                lcs,
                key=lambda lc: lc.base_cost
                + sum(W_LBL_CLIQUE_SLACK for pb in placed_boxes if _rect_overlap_area(lc.pad_bbox, pb) > 0.5),
            )
            chosen_post[e_pos] = best_lc
            placed_boxes.append(best_lc.pad_bbox)
            records[e_pos]["_milp_placed_label"] = best_lc.render_spec
            records[e_pos]["_milp_placed_pts"] = list(nudged[e_pos])
    return _has_hard_post_defect(chosen_post)


def _graft_vpsc_endpoints(
    flow: "Flow",
    rec: dict[str, Any],
    cand: _RouteCandidate,
    p1: Point2D,
    p2: Point2D,
    is_shared_straight: bool,
) -> list[Point2D]:
    """Attach VPSC-refined port points ``p1, p2`` onto ``cand.points`` while preserving corridor topology."""
    u, v = str(rec["node1"]), str(rec["node2"])
    fp, tp = cand.from_port, cand.to_port
    stub = float(rec["params"]["stub"])

    if is_shared_straight:
        return [p1, p2]
    if cand.is_straight:
        routed = flow._routeWithObstacles(u, p1, fp, v, p2, tp, stub, flow._static_edge_segs)
        return [(float(pt[0]), float(pt[1])) for pt in routed]

    c_pts = cand.points
    d1, d2 = _DIRS[fp], _DIRS[tp]

    if len(c_pts) == 3 and (fp in ("E", "W")) != (tp in ("E", "W")):
        corner = (p2[0], p1[1]) if fp in ("E", "W") else (p1[0], p2[1])
        out_ok = (corner[0] - p1[0]) * d1[0] + (corner[1] - p1[1]) * d1[1] > 2.5
        in_ok = (p2[0] - corner[0]) * (-d2[0]) + (p2[1] - corner[1]) * (-d2[1]) > 2.5
        if out_ok and in_ok and not flow._routeHitsObstacles([p1, corner, p2], u, v, 3.0, ()):
            return [p1, corner, p2]

    if len(c_pts) >= 4:
        pts = [[pt[0], pt[1]] for pt in c_pts]
        pts[0] = [p1[0], p1[1]]
        if fp in ("E", "W"):
            pts[1][1] = p1[1]
        else:
            pts[1][0] = p1[0]

        pts[-1] = [p2[0], p2[1]]
        if tp in ("E", "W"):
            pts[-2][1] = p2[1]
        else:
            pts[-2][0] = p2[0]

        out_len = (pts[1][0] - pts[0][0]) * d1[0] + (pts[1][1] - pts[0][1]) * d1[1]
        in_len = (pts[-1][0] - pts[-2][0]) * (-d2[0]) + (pts[-1][1] - pts[-2][1]) * (-d2[1])
        if out_len >= 3.5 and in_len >= 3.5:
            simp_g = flow._simplifyPath([(pt[0], pt[1]) for pt in pts])
            t_g = [(float(pt[0]), float(pt[1])) for pt in simp_g]
            ortho_ok = all(
                abs(a[0] - b[0]) <= 1e-4 or abs(a[1] - b[1]) <= 1e-4 for a, b in zip(t_g[:-1], t_g[1:])
            )
            if ortho_ok and not flow._routeHitsObstacles(t_g, u, v, 3.0, ()):
                return t_g

    routed_fb = flow._routeWithObstacles(u, p1, fp, v, p2, tp, stub, flow._static_edge_segs)
    return [(float(pt[0]), float(pt[1])) for pt in routed_fb]


def solve_all_elbows_milp(flow: "Flow") -> MilpSolverDiagnostics:
    """Jointly optimize ports, routes, label anchors, and VPSC refinement across all elbow edges."""
    milp_fn, LinearConstraint, Bounds, csc_matrix = require_scipy_milp()

    records = flow._elbow_records
    n_edges = len(records)
    if n_edges == 0:
        diag = MilpSolverDiagnostics(
            status="trivial",
            used_fallback=False,
            num_edges=0,
            num_candidates=0,
            num_label_candidates=0,
            num_variables=0,
            num_constraints=0,
            candidate_gen_ms=0.0,
            model_build_ms=0.0,
            milp_solve_ms=0.0,
            refinement_ms=0.0,
            objective=0.0,
            mip_gap=0.0,
            message="No elbow edges to optimize.",
        )
        flow.solver_diagnostics = diag
        return diag

    # ------------------------------------------------------------------ #
    # Phase 1: Order-independent candidate route & label generation
    # ------------------------------------------------------------------ #
    t0 = time.perf_counter()
    static_segs = list(flow._static_edge_segs)
    static_lbls = [(float(b[0]), float(b[1]), float(b[2]), float(b[3])) for b in flow._static_label_boxes]
    group_hdrs = [
        (float(hb[0]) - 2.0, float(hb[1]) - 2.0, float(hb[2]) + 2.0, float(hb[3]) + 2.0)
        for g in flow._groups
        for hb in (g.get("header_box"),)
        if hb is not None
    ]
    node_geoms = _build_node_geoms(flow)

    edge_cands: list[list[_RouteCandidate]] = []
    label_cands: dict[tuple[int, int], list[_LabelCandidate]] = {}
    total_cands = 0
    total_lbl_cands = 0

    cand_cap = MAX_CANDS_LARGE_GRAPH if n_edges >= 24 else MAX_CANDS_PER_EDGE
    for e_pos, rec in enumerate(records):
        rec["idx"] = e_pos
        cands_e = _generate_edge_candidates(flow, rec, static_segs, max_cands=cand_cap)
        edge_cands.append(cands_e)
        total_cands += len(cands_e)
        for rc in cands_e:
            lcs = _generate_label_candidates_for_route(
                flow, rec, rc, node_geoms, group_hdrs, static_lbls, static_segs
            )
            if lcs:
                label_cands[(e_pos, rc.cand_idx)] = lcs
                total_lbl_cands += len(lcs)

    t1 = time.perf_counter()
    cand_gen_ms = (t1 - t0) * 1000.0

    # ------------------------------------------------------------------ #
    # Phase 2: Build sparse HiGHS MILP (zero Big-M constraints)
    # ------------------------------------------------------------------ #
    t_build0 = time.perf_counter()

    # Precompute edge union boxes, flat label list, maximal label cliques, and label-route hits once
    edge_union_boxes: list[BBox] = [
        (
            min(rc.bbox[0] for rc in cands_e),
            min(rc.bbox[1] for rc in cands_e),
            max(rc.bbox[2] for rc in cands_e),
            max(rc.bbox[3] for rc in cands_e),
        )
        for cands_e in edge_cands
    ]

    flat_labels: list[tuple[int, _LabelCandidate]] = []
    flat_lbl_lookup: dict[tuple[int, int, int], int] = {}
    for e_pos, cands_e in enumerate(edge_cands):
        for rc in cands_e:
            for lc in label_cands.get((e_pos, rc.cand_idx), ()):
                f_id = len(flat_labels)
                flat_labels.append((f_id, lc))
                flat_lbl_lookup[(e_pos, rc.cand_idx, lc.lbl_idx)] = f_id

    pre_label_cliques = _extract_maximal_label_cliques(flat_labels)

    # Map (flat_lbl_idx, other_edge_idx) -> tuple of piercing cand_idx on other_edge_idx
    pre_label_route_hits: dict[tuple[int, int], tuple[int, ...]] = {}
    for flat_idx, lc in flat_labels:
        pb = lc.pierce_bbox
        if pb[2] <= pb[0] or pb[3] <= pb[1]:
            continue
        for f_pos in range(n_edges):
            if f_pos == lc.edge_idx:
                continue
            ub_f = edge_union_boxes[f_pos]
            if pb[2] < ub_f[0] or ub_f[2] < pb[0] or pb[3] < ub_f[1] or ub_f[3] < pb[1]:
                continue
            hit_cands: list[int] = []
            for rc_f in edge_cands[f_pos]:
                bf = rc_f.bbox
                if pb[2] < bf[0] or bf[2] < pb[0] or pb[3] < bf[1] or bf[3] < pb[1]:
                    continue
                pts_f = rc_f.points
                if any(_segment_intersects_rect(pa, pb_pt, pb) for pa, pb_pt in zip(pts_f[:-1], pts_f[1:])):
                    hit_cands.append(rc_f.cand_idx)
            if hit_cands:
                pre_label_route_hits[(flat_idx, f_pos)] = tuple(hit_cands)

    pre_corridor_rows = _extract_corridor_capacity_rows(
        flow, records, edge_cands, flat_labels, static_segs
    )

    # Precompute two-sided RLT biclique crossing partitions across all candidate pairs once!
    pre_crossing_bicliques: list[tuple[int, tuple[int, ...], int, tuple[int, ...]]] = []
    for e1 in range(n_edges):
        ub1 = edge_union_boxes[e1]
        cands_1 = edge_cands[e1]
        for e2 in range(e1 + 1, n_edges):
            ub2 = edge_union_boxes[e2]
            if ub1[2] < ub2[0] or ub2[2] < ub1[0] or ub1[3] < ub2[1] or ub2[3] < ub1[1]:
                continue
            cands_2 = edge_cands[e2]
            k1, k2 = len(cands_1), len(cands_2)
            mat_c: list[list[int]] = [[0] * k2 for _ in range(k1)]
            any_cross = False
            for i1, rc1 in enumerate(cands_1):
                b1 = rc1.bbox
                for i2, rc2 in enumerate(cands_2):
                    b2 = rc2.bbox
                    if b1[2] < b2[0] or b2[2] < b1[0] or b1[3] < b2[1] or b2[3] < b1[1]:
                        continue
                    cnt = count_polyline_crossings(rc1.points, rc2.points) + _shared_face_stub_crossings(
                        flow, records[e1], rc1, records[e2], rc2
                    )
                    if cnt > 0:
                        mat_c[i1][i2] = cnt
                        any_cross = True
            if not any_cross:
                continue
            for rows_a, cols_b in decompose_crossing_bicliques(mat_c):
                pre_crossing_bicliques.append(
                    (
                        e1,
                        tuple(cands_1[i1].cand_idx for i1 in rows_a),
                        e2,
                        tuple(cands_2[i2].cand_idx for i2 in cols_b),
                    )
                )

    # Dynamic logic-based Benders feasibility cuts added if VPSC IIS detects multi-resource conflict:
    # each cut is (sx_keys: tuple[(e_pos, cand_idx), ...], sy_flat_idxs: tuple[int, ...], rhs: float)
    benders_cuts: list[tuple[tuple[tuple[int, int], ...], tuple[int, ...], float]] = []

    def _assemble_and_solve(
        strict_corridor_cap: bool,
        strict_label_cliques: bool,
        strict_label_pierce: bool,
        time_budget_s: float | None = None,
    ) -> tuple[Any, dict[tuple[int, int], int], dict[tuple[int, int, int], int], int, int, float, float]:
        """Build CSC constraint matrix and solve via ``scipy.optimize.milp``."""
        c_obj: list[float] = []
        lb_vec: list[float] = []
        ub_vec: list[float] = []
        integ_vec: list[int] = []

        def _add_var(cost: float, lo: float, hi: float, is_binary: bool) -> int:
            """Register one MILP variable and return its column index."""
            v_id = len(c_obj)
            c_obj.append(cost)
            lb_vec.append(lo)
            ub_vec.append(hi)
            integ_vec.append(1 if is_binary else 0)
            return v_id

        x_var: dict[tuple[int, int], int] = {}
        y_var: dict[tuple[int, int, int], int] = {}
        flat_y_col: list[int] = []

        for e_pos, cands_e in enumerate(edge_cands):
            for rc in cands_e:
                xv = _add_var(rc.base_cost, 0.0, 1.0, True)
                x_var[(e_pos, rc.cand_idx)] = xv
                for lc in label_cands.get((e_pos, rc.cand_idx), ()):
                    yv = _add_var(lc.base_cost, 0.0, 1.0, True)
                    y_var[(e_pos, rc.cand_idx, lc.lbl_idx)] = yv
                    flat_y_col.append(yv)

        coo_rows: list[int] = []
        coo_cols: list[int] = []
        coo_vals: list[float] = []
        row_lo: list[float] = []
        row_hi: list[float] = []

        def _add_row(entries: Sequence[tuple[int, float]], lo: float, hi: float) -> None:
            """Append one sparse linear constraint ``lo <= sum a_j v_j <= hi``."""
            r_id = len(row_lo)
            for col_j, val_j in entries:
                coo_rows.append(r_id)
                coo_cols.append(col_j)
                coo_vals.append(val_j)
            row_lo.append(lo)
            row_hi.append(hi)

        # (1) Unique path per edge & linked label selection sum_l y_{e,p,l} == x_{e,p}
        for e_pos, cands_e in enumerate(edge_cands):
            _add_row([(x_var[(e_pos, rc.cand_idx)], 1.0) for rc in cands_e], 1.0, 1.0)
            for rc in cands_e:
                lcs = label_cands.get((e_pos, rc.cand_idx))
                if lcs:
                    entries = [(y_var[(e_pos, rc.cand_idx, lc.lbl_idx)], 1.0) for lc in lcs]
                    entries.append((x_var[(e_pos, rc.cand_idx)], -1.0))
                    _add_row(entries, 0.0, 0.0)

        # (2) Elastic port-face slot capacity & convex piecewise-linear post-VPSC slot-spread staircase
        face_users: dict[tuple[str, str], dict[int, list[int]]] = {}
        face_stair_users: dict[tuple[str, str], dict[int, list[int]]] = {}
        face_cands_meta: dict[tuple[str, str], list[tuple[int, tuple[float, int], int]]] = {}
        face_wall_caps: dict[tuple[str, str], tuple[float, float, int]] = {}
        for e_pos, rec in enumerate(records):
            u, v = str(rec["node1"]), str(rec["node2"])
            is_auto = bool(rec.get("auto_ports", False)) and not bool(rec["params"]["waypoints"])
            for rc in edge_cands[e_pos]:
                xv = x_var[(e_pos, rc.cand_idx)]
                face_users.setdefault((u, rc.from_port), {}).setdefault(e_pos, []).append(xv)
                face_users.setdefault((v, rc.to_port), {}).setdefault(e_pos, []).append(xv)
                if is_auto:
                    k_from = _face_slot_sort_key(flow, u, rc.from_port, rec, rc, "from")
                    k_to = _face_slot_sort_key(flow, v, rc.to_port, rec, rc, "to")
                    face_cands_meta.setdefault((u, rc.from_port), []).append((e_pos, k_from, xv))
                    face_cands_meta.setdefault((v, rc.to_port), []).append((e_pos, k_to, xv))
                    u_c = float(flow.nodes[u]["y"] if rc.from_port in ("E", "W") else flow.nodes[u]["x"])
                    v_c = float(flow.nodes[v]["y"] if rc.to_port in ("E", "W") else flow.nodes[v]["x"])
                    d_u = abs(rc.points[0][1 if rc.from_port in ("E", "W") else 0] - u_c)
                    d_v = abs(rc.points[-1][1 if rc.to_port in ("E", "W") else 0] - v_c)
                    if (not rc.is_straight) or d_u < 0.5 * _flow_vpsc.PORT_MIN_SEP:
                        face_stair_users.setdefault((u, rc.from_port), {}).setdefault(e_pos, []).append(xv)
                    if (not rc.is_straight) or d_v < 0.5 * _flow_vpsc.PORT_MIN_SEP:
                        face_stair_users.setdefault((v, rc.to_port), {}).setdefault(e_pos, []).append(xv)

        slot_disp_unit_cost = W_PORT_DISP * _flow_vpsc.PORT_MIN_SEP
        for (nid, port), by_edge_x in face_users.items():
            uniq_x = [col_x for cols_e in by_edge_x.values() for col_x in dict.fromkeys(cols_e)]
            center = float(flow.nodes[nid]["y"] if port in ("E", "W") else flow.nodes[nid]["x"])
            lo_w, hi_w = flow._portWallRange(nid, port, 2, center)
            cap = max(1, 1 + int((hi_w - lo_w) / _flow_vpsc.PORT_MIN_SEP + 1e-9))
            face_wall_caps[(nid, port)] = (lo_w, hi_w, cap)
            m_dist_edges = len(by_edge_x)
            if m_dist_edges > cap:
                sv = _add_var(W_FACE_OVERFLOW, 0.0, float(m_dist_edges - cap), False)
                _add_row([(xv, 1.0) for xv in uniq_x] + [(sv, -1.0)], -math.inf, float(cap))
            # Exact convex staircase: floor(n_f^2 / 4) == sum_{j>=1} max(0, n_f - (2j - 1))
            stair_by_e = face_stair_users.get((nid, port))
            if stair_by_e and len(stair_by_e) >= 2:
                m_stair = len(stair_by_e)
                stair_x = [col_x for cols_e in stair_by_e.values() for col_x in dict.fromkeys(cols_e)]
                for thresh in range(1, m_stair, 2):
                    tv = _add_var(slot_disp_unit_cost, 0.0, float(m_stair - thresh), False)
                    _add_row([(xv, 1.0) for xv in stair_x] + [(tv, -1.0)], -math.inf, float(thresh))

        # (3) Opposing-face straight-chord joint feasibility cuts:
        #     (a) Window-packing inequalities sum_{i in W(L, U)} x_i <= floor((U - L)/delta) + 1
        #     (b) Pairwise order/span cuts x_a + x_b <= 1
        #     (c) Lifted ordered-span cuts Delta*(x_a + x_b) + sum_{a<r<b} x_r <= 2*Delta + C_ab - 2
        #     (d) Boundary-push cuts against non-straight neighbors sharing the face
        straight_by_face: dict[tuple[str, str], list[tuple[tuple[float, int], int, _RouteCandidate]]] = {}
        straight_by_pair: dict[tuple[str, str, str, str], list[tuple[int, _RouteCandidate]]] = {}
        for e_pos, rec in enumerate(records):
            if not rec.get("auto_ports", False) or rec["params"]["waypoints"]:
                continue
            u, v = str(rec["node1"]), str(rec["node2"])
            for rc in edge_cands[e_pos]:
                if not rc.is_straight or rc.straight_interval is None:
                    continue
                xv = x_var[(e_pos, rc.cand_idx)]
                k_u = _face_slot_sort_key(flow, u, rc.from_port, rec, rc, "from")
                k_v = _face_slot_sort_key(flow, v, rc.to_port, rec, rc, "to")
                straight_by_face.setdefault((u, rc.from_port), []).append((k_u, xv, rc))
                straight_by_face.setdefault((v, rc.to_port), []).append((k_v, xv, rc))
                key_uv = (
                    (u, rc.from_port, v, rc.to_port)
                    if (u, rc.from_port) <= (v, rc.to_port)
                    else (v, rc.to_port, u, rc.from_port)
                )
                straight_by_pair.setdefault(key_uv, []).append((xv, rc))

        for key_uv, grp in straight_by_pair.items():
            if len(grp) < 2:
                continue
            ivs = [rc.straight_interval for _, rc in grp if rc.straight_interval is not None]
            ov_lo = max(iv[0] for iv in ivs)
            ov_hi = min(iv[1] for iv in ivs)
            span_ov = max(0.0, ov_hi - ov_lo)
            cap_str = 1 + int(span_ov / _flow_vpsc.PORT_MIN_SEP + 1e-9)
            if len(grp) > cap_str:
                _add_row([(xv, 1.0) for xv, _ in grp], -math.inf, float(cap_str))

            # If >= 3 straight chords connect the same opposing faces and are labeled, only the 2 outer
            # chords have open outer flanks for their labels; each interior labeled chord needs transverse
            # room >= (label_extent + 2.5 px) on at least one side to avoid being skewered post-VPSC!
            labeled_grp: list[tuple[int, float]] = []
            for xv_g, rc_g in grp:
                lcs_g = label_cands.get((rc_g.edge_idx, rc_g.cand_idx))
                if lcs_g:
                    min_ext = min((lc.trans_extent for lc in lcs_g if lc.trans_extent > 0.0), default=0.0)
                    if min_ext > 0.0:
                        labeled_grp.append((xv_g, min_ext + 2.5))
            if len(labeled_grp) >= 3:
                req_ext = max(_flow_vpsc.PORT_MIN_SEP, min(ext for _, ext in labeled_grp))
                if span_ov < _flow_vpsc.PORT_MIN_SEP + 1e-6:
                    cap_lbl_str = 1
                else:
                    cap_lbl_str = 2 + int(max(0.0, span_ov - _flow_vpsc.PORT_MIN_SEP) / req_ext + 1e-9)
                if len(labeled_grp) > cap_lbl_str:
                    if strict_label_pierce:
                        _add_row([(xv_l, 1.0) for xv_l, _ in labeled_grp], -math.inf, float(cap_lbl_str))
                    else:
                        sv_ls = _add_var(W_LBL_EDGE_SLACK, 0.0, float(len(labeled_grp)), False)
                        _add_row([(xv_l, 1.0) for xv_l, _ in labeled_grp] + [(sv_ls, -1.0)], -math.inf, float(cap_lbl_str))

        added_str_cuts: set[tuple[int, int]] = set()
        for (nid, port), raw_grp in straight_by_face.items():
            ordered_grp = sorted(raw_grp, key=lambda it: it[0])
            m_str = len(ordered_grp)
            if m_str >= 2:
                xv_ord = [it[1] for it in ordered_grp]
                rc_ord = [it[2] for it in ordered_grp]
                iv_ord = [rc.straight_interval for rc in rc_ord]
                assert all(iv is not None for iv in iv_ord)

                # (3a) Unconditional 1D window-packing cuts across all [L, U] interval windows
                lowers_u = sorted({iv[0] for iv in iv_ord if iv is not None})
                uppers_u = sorted({iv[1] for iv in iv_ord if iv is not None})
                win_caps: dict[tuple[int, ...], int] = {}
                for l_val in lowers_u:
                    for u_val in uppers_u:
                        if u_val < l_val - 1e-9:
                            continue
                        mems_list: list[int] = []
                        seen_e_w: set[int] = set()
                        for idx_m in range(m_str):
                            iv_m = iv_ord[idx_m]
                            assert iv_m is not None
                            if iv_m[0] >= l_val - 1e-9 and iv_m[1] <= u_val + 1e-9:
                                e_m = rc_ord[idx_m].edge_idx
                                if e_m not in seen_e_w:
                                    seen_e_w.add(e_m)
                                    mems_list.append(xv_ord[idx_m])
                        cap_w = 1 + max(0, int(math.floor((max(0.0, u_val - l_val) + 1e-6) / _flow_vpsc.PORT_MIN_SEP)))
                        if len(mems_list) > cap_w:
                            mems_t = tuple(mems_list)
                            if mems_t not in win_caps or cap_w < win_caps[mems_t]:
                                win_caps[mems_t] = cap_w

                non_dom_wins: dict[tuple[int, ...], int] = {}
                win_items = list(win_caps.items())
                for idx_w1, (w1, c1) in enumerate(win_items):
                    s1 = set(w1)
                    dominated = any(
                        idx_w2 != idx_w1 and c2 <= c1 and s1.issubset(w2)
                        for idx_w2, (w2, c2) in enumerate(win_items)
                    )
                    if not dominated:
                        non_dom_wins[w1] = c1

                for mems_t, cap_w in non_dom_wins.items():
                    if cap_w == 1 and len(mems_t) == 2:
                        pk = (mems_t[0], mems_t[1]) if mems_t[0] < mems_t[1] else (mems_t[1], mems_t[0])
                        if pk not in added_str_cuts:
                            added_str_cuts.add(pk)
                            _add_row([(v_col, 1.0) for v_col in mems_t], -math.inf, 1.0)
                    else:
                        _add_row([(v_col, 1.0) for v_col in mems_t], -math.inf, float(cap_w))
                        if cap_w == 1:
                            for ia in range(len(mems_t)):
                                for ib in range(ia + 1, len(mems_t)):
                                    va, vb = mems_t[ia], mems_t[ib]
                                    added_str_cuts.add((va, vb) if va < vb else (vb, va))

                # (3b) Pairwise order/span cuts & (3c) Lifted ordered-span chain cuts
                for a_i in range(m_str):
                    xv_a = xv_ord[a_i]
                    iv_a = iv_ord[a_i]
                    assert iv_a is not None
                    for b_i in range(a_i + 1, m_str):
                        if rc_ord[a_i].edge_idx == rc_ord[b_i].edge_idx:
                            continue
                        xv_b = xv_ord[b_i]
                        iv_b = iv_ord[b_i]
                        assert iv_b is not None
                        span_ab = iv_b[1] - iv_a[0]
                        if span_ab < _flow_vpsc.PORT_MIN_SEP - 1e-6:
                            pair_k = (xv_a, xv_b) if xv_a < xv_b else (xv_b, xv_a)
                            if pair_k not in added_str_cuts:
                                added_str_cuts.add(pair_k)
                                _add_row([(xv_a, 1.0), (xv_b, 1.0)], -math.inf, 1.0)
                        elif b_i - a_i >= 2:
                            k_len = b_i - a_i + 1
                            c_ab = 1 + int(math.floor((span_ab + 1e-6) / _flow_vpsc.PORT_MIN_SEP))
                            if 2 <= c_ab < k_len:
                                chain_vars = xv_ord[a_i : b_i + 1]
                                chain_set = set(chain_vars)
                                already_dom = any(
                                    cap_w <= c_ab and chain_set.issubset(w_mems)
                                    for w_mems, cap_w in non_dom_wins.items()
                                )
                                if not already_dom:
                                    delta_k = float(k_len - c_ab)
                                    rhs_k = 2.0 * delta_k + float(c_ab - 2)
                                    entries_k = [
                                        (xv_a, delta_k),
                                        *[(xv_ord[r_i], 1.0) for r_i in range(a_i + 1, b_i)],
                                        (xv_b, delta_k),
                                    ]
                                    _add_row(entries_k, -math.inf, rhs_k)

            # (3d) Boundary-push cuts against non-straight neighbors sharing (nid, port)
            all_meta = face_cands_meta.get((nid, port), ())
            lo_w, hi_w, cap_f = face_wall_caps[(nid, port)]
            distinct_face_edges = len({e_m for e_m, _, _ in all_meta})
            if distinct_face_edges <= cap_f and distinct_face_edges >= 2:
                for k_s, xv_s, rc_s in ordered_grp:
                    iv_s = rc_s.straight_interval
                    assert iv_s is not None
                    e_s = rc_s.edge_idx
                    b_lo = max(0, int(math.floor((iv_s[1] - lo_w + 1e-6) / _flow_vpsc.PORT_MIN_SEP)))
                    bef_by_e: dict[int, list[int]] = {}
                    aft_by_e: dict[int, list[int]] = {}
                    for e_o, k_o, xv_o in all_meta:
                        if e_o == e_s:
                            continue
                        if k_o < k_s:
                            bef_by_e.setdefault(e_o, []).append(xv_o)
                        elif k_o > k_s:
                            aft_by_e.setdefault(e_o, []).append(xv_o)
                    m_bef = len(bef_by_e)
                    if m_bef > b_lo:
                        d_bef = float(m_bef - b_lo)
                        bef_cols = [col_o for cols_e in bef_by_e.values() for col_o in dict.fromkeys(cols_e)]
                        _add_row([(xv_s, d_bef), *[(col_o, 1.0) for col_o in bef_cols]], -math.inf, float(m_bef))
                    b_hi = max(0, int(math.floor((hi_w - iv_s[0] + 1e-6) / _flow_vpsc.PORT_MIN_SEP)))
                    m_aft = len(aft_by_e)
                    if m_aft > b_hi:
                        d_aft = float(m_aft - b_hi)
                        aft_cols = [col_o for cols_e in aft_by_e.values() for col_o in dict.fromkeys(cols_e)]
                        _add_row([(xv_s, d_aft), *[(col_o, 1.0) for col_o in aft_cols]], -math.inf, float(m_aft))

        # (3e) Non-nudgeable fixed-segment collinear overlap incompatibility cuts
        for e1 in range(n_edges):
            for rc1 in edge_cands[e1]:
                if not rc1.fixed_segments:
                    continue
                xv1 = x_var[(e1, rc1.cand_idx)]
                b1 = rc1.bbox
                for e2 in range(e1 + 1, n_edges):
                    for rc2 in edge_cands[e2]:
                        if not rc2.fixed_segments:
                            continue
                        b2 = rc2.bbox
                        if b1[2] + 5.0 < b2[0] or b2[2] + 5.0 < b1[0] or b1[3] + 5.0 < b2[1] or b2[3] + 5.0 < b1[1]:
                            continue
                        xv2 = x_var[(e2, rc2.cand_idx)]
                        pair_k = (xv1, xv2) if xv1 < xv2 else (xv2, xv1)
                        if pair_k in added_str_cuts:
                            continue
                        clash = False
                        for ax1, c1, lo1, hi1, ow1 in rc1.fixed_segments:
                            for ax2, c2, lo2, hi2, ow2 in rc2.fixed_segments:
                                if ax1 != ax2 or abs(c1 - c2) > 4.8:
                                    continue
                                if min(hi1, hi2) - max(lo1, lo2) <= 12.0:
                                    continue
                                shared_ok = False
                                for fnid, fport in set(ow1) & set(ow2):
                                    center_f = float(flow.nodes[fnid]["y" if fport in ("E", "W") else "x"])
                                    w_lo, w_hi = flow._portWallRange(fnid, fport, 2, center_f)
                                    if w_hi - w_lo >= 5.0:
                                        shared_ok = True
                                        break
                                if shared_ok:
                                    continue
                                clash = True
                                break
                            if clash:
                                break
                        if clash:
                            added_str_cuts.add(pair_k)
                            if strict_label_cliques:
                                _add_row([(xv1, 1.0), (xv2, 1.0)], -math.inf, 1.0)
                            else:
                                sv_f = _add_var(30000.0, 0.0, 1.0, False)
                                _add_row([(xv1, 1.0), (xv2, 1.0), (sv_f, -1.0)], -math.inf, 1.0)

        # (4) Exact obstacle-bounded corridor track & side-label width packing constraints
        for crow in pre_corridor_rows:
            entries_c: list[tuple[int, float]] = [
                (x_var[k_ec], coeff_x) for k_ec, coeff_x in crow.x_terms
            ]
            for flat_idx_y, coeff_y in crow.y_terms:
                entries_c.append((flat_y_col[flat_idx_y], coeff_y))
            if strict_corridor_cap and not crow.force_elastic:
                _add_row(entries_c, -math.inf, crow.rhs)
            else:
                max_ov = max(1.0, sum(cx for _, cx in crow.x_terms) + sum(cy for _, cy in crow.y_terms))
                sv_c = _add_var(W_CORRIDOR_OVERFLOW, 0.0, max_ov, False)
                entries_c.append((sv_c, -1.0))
                _add_row(entries_c, -math.inf, crow.rhs)

        # (4b) Mild corridor-sharing load-balancing dispersion across distinct edges
        bucket_edges: dict[tuple[int, int, int], dict[int, list[int]]] = {}
        for e_pos, cands_e in enumerate(edge_cands):
            for rc in cands_e:
                xv = x_var[(e_pos, rc.cand_idx)]
                for b_key in rc.corridor_buckets:
                    bucket_edges.setdefault(b_key, {}).setdefault(e_pos, []).append(xv)

        for e_map in bucket_edges.values():
            if len(e_map) < 2:
                continue
            gv = _add_var(W_CORRIDOR_SHARE, 0.0, float(len(e_map)), False)
            entries_b = [(xv, 1.0) for x_list in e_map.values() for xv in x_list]
            entries_b.append((gv, -1.0))
            _add_row(entries_b, -math.inf, 1.0)

        # (5) Two-sided RLT biclique-aggregated edge crossings (transversal + shared-corridor inversions)
        for e1, c1_idxs, e2, c2_idxs in pre_crossing_bicliques:
            zv = _add_var(W_CROSS, 0.0, 1.0, False)
            _add_row(
                [(x_var[(e1, c1)], 1.0) for c1 in c1_idxs]
                + [(x_var[(e2, c2)], 1.0) for c2 in c2_idxs]
                + [(zv, -1.0)],
                -math.inf,
                1.0,
            )

        # (6) Unified conflict cliques: label-label + lifted mixed (label, route) cliques
        covered_pierce: set[tuple[int, int, int]] = set()
        for clq_flat in pre_label_cliques:
            clq_yvs = [flat_y_col[idx_l] for idx_l in clq_flat]
            if strict_label_cliques and strict_label_pierce:
                clq_edges = {flat_labels[idx_l][1].edge_idx for idx_l in clq_flat}
                lifted_any = False
                for f_pos in range(n_edges):
                    if f_pos in clq_edges:
                        continue
                    first_hits = pre_label_route_hits.get((clq_flat[0], f_pos))
                    if not first_hits:
                        continue
                    common_cands = set(first_hits)
                    for idx_l in clq_flat[1:]:
                        nxt_hits = pre_label_route_hits.get((idx_l, f_pos))
                        if not nxt_hits:
                            common_cands.clear()
                            break
                        common_cands &= set(nxt_hits)
                        if not common_cands:
                            break
                    if common_cands:
                        lifted_any = True
                        ord_common = sorted(common_cands)
                        _add_row(
                            [(yv, 1.0) for yv in clq_yvs]
                            + [(x_var[(f_pos, c_f)], 1.0) for c_f in ord_common],
                            -math.inf,
                            1.0,
                        )
                        for idx_l in clq_flat:
                            for c_f in ord_common:
                                covered_pierce.add((idx_l, f_pos, c_f))
                if not lifted_any:
                    _add_row([(yv, 1.0) for yv in clq_yvs], -math.inf, 1.0)
            elif strict_label_cliques:
                _add_row([(yv, 1.0) for yv in clq_yvs], -math.inf, 1.0)
            else:
                sv_l = _add_var(W_LBL_CLIQUE_SLACK, 0.0, float(len(clq_yvs)), False)
                _add_row([(yv, 1.0) for yv in clq_yvs] + [(sv_l, -1.0)], -math.inf, 1.0)

        # (7) Remaining group-aggregated label-route non-piercing constraints (hard in Tier 1, elastic in Tiers 2-3)
        for (flat_idx, f_pos), hit_cands in pre_label_route_hits.items():
            rem_cands = [c_f for c_f in hit_cands if (flat_idx, f_pos, c_f) not in covered_pierce]
            if not rem_cands:
                continue
            yv = flat_y_col[flat_idx]
            rem_x = [x_var[(f_pos, c_f)] for c_f in rem_cands]
            if strict_label_pierce:
                _add_row([(yv, 1.0), *[(hx, 1.0) for hx in rem_x]], -math.inf, 1.0)
            else:
                wv = _add_var(W_LBL_EDGE_SLACK, 0.0, 1.0, False)
                _add_row([(yv, 1.0), *[(hx, 1.0) for hx in rem_x], (wv, -1.0)], -math.inf, 1.0)

        # (8) Logic-based Benders feasibility cuts generated from Bellman-Ford VPSC IIS certificates
        for sx_keys, sy_flats, rhs_b in benders_cuts:
            b_entries = [(x_var[k_ec], 1.0) for k_ec in sx_keys] + [(flat_y_col[f_y], 1.0) for f_y in sy_flats]
            if strict_corridor_cap and strict_label_cliques:
                _add_row(b_entries, -math.inf, rhs_b)
            else:
                sv_b = _add_var(W_BENDERS_SLACK, 0.0, float(len(b_entries)), False)
                b_entries.append((sv_b, -1.0))
                _add_row(b_entries, -math.inf, rhs_b)

        n_v = len(c_obj)
        n_c = len(row_lo)
        A_csc = csc_matrix((coo_vals, (coo_rows, coo_cols)), shape=(n_c, n_v))
        constraints = LinearConstraint(A_csc, row_lo, row_hi)
        bounds = Bounds(lb_vec, ub_vec)

        opts: dict[str, Any] = {"disp": False, "mip_rel_gap": float(flow.mip_rel_gap)}
        eff_tl = time_budget_s if time_budget_s is not None else (float(flow.time_limit) if flow.time_limit is not None else None)
        if eff_tl is not None:
            opts["time_limit"] = max(0.05, float(eff_tl))

        t_mat_done = time.perf_counter()
        res = milp_fn(c=c_obj, integrality=integ_vec, bounds=bounds, constraints=constraints, options=opts)
        t_milp_done = time.perf_counter()
        return res, x_var, y_var, n_v, n_c, t_mat_done, t_milp_done

    # 4-tier feasibility ladder:
    #   Tier 1: Hard corridor capacities + Hard label-label cliques + Hard mixed (label, route) cliques
    #   Tier 2: Elastic corridor overflow + Hard label-label cliques + Hard mixed (label, route) cliques
    #   Tier 3: Elastic corridor overflow + Hard label-label cliques + Elastic label-route slacks
    #   Tier 4: All elastic slacks (ultra-cramped fixed layouts)
    ladder = (
        (True, True, True),
        (False, True, True),
        (False, True, False),
        (False, False, False),
    )

    def _solve_master_with_ladder(rem_budget: float | None = None) -> tuple[Any, dict[tuple[int, int], int], dict[tuple[int, int, int], int], int, int, int, float, float]:
        t_b0 = time.perf_counter()
        r_m, xv_m, yv_m, nv_m, nc_m, tm_1, ts_1 = _assemble_and_solve(*ladder[0], time_budget_s=rem_budget)
        b_ms = (tm_1 - t_b0) * 1000.0
        s_ms = (ts_1 - tm_1) * 1000.0
        t_used = 0
        for idx_t, t_flags in enumerate(ladder[1:], start=1):
            if not (r_m.x is None and r_m.status == 2):
                break
            t_r0 = time.perf_counter()
            r_m, xv_m, yv_m, nv_m, nc_m, tm_r, ts_r = _assemble_and_solve(*t_flags, time_budget_s=rem_budget)
            b_ms += (tm_r - t_r0) * 1000.0
            s_ms += (ts_r - tm_r) * 1000.0
            t_used = idx_t
        return r_m, xv_m, yv_m, nv_m, nc_m, t_used, b_ms, s_ms

    pre_ms = (time.perf_counter() - t_build0) * 1000.0
    res, x_var, y_var, n_vars, n_cons, tier_used, b_ms0, s_ms0 = _solve_master_with_ladder()
    build_ms = pre_ms + b_ms0
    solve_ms = s_ms0

    if res.x is None:
        status_map = {
            1: "time_limit_no_incumbent",
            2: "infeasible_candidates",
            3: "unbounded",
            4: "solver_error",
        }
        st_code = status_map.get(int(getattr(res, "status", 4)), "solver_error")
        msg = str(getattr(res, "message", "HiGHS returned no feasible incumbent."))
        if not flow.fallback:
            diag_fail = MilpSolverDiagnostics(
                status=st_code,
                used_fallback=False,
                num_edges=n_edges,
                num_candidates=total_cands,
                num_label_candidates=total_lbl_cands,
                num_variables=n_vars,
                num_constraints=n_cons,
                candidate_gen_ms=round(cand_gen_ms, 2),
                model_build_ms=build_ms,
                milp_solve_ms=solve_ms,
                refinement_ms=0.0,
                objective=None,
                mip_gap=None,
                message=msg,
            )
            flow.solver_diagnostics = diag_fail
            raise RuntimeError(f"Flow MILP solver failed ({st_code}): {msg}")

        t_ref0 = time.perf_counter()
        _flow_vpsc.route_all_elbows(flow)
        ref_ms = (time.perf_counter() - t_ref0) * 1000.0
        diag_fb = MilpSolverDiagnostics(
            status=st_code,
            used_fallback=True,
            num_edges=n_edges,
            num_candidates=total_cands,
            num_label_candidates=total_lbl_cands,
            num_variables=n_vars,
            num_constraints=n_cons,
            candidate_gen_ms=round(cand_gen_ms, 2),
            model_build_ms=build_ms,
            milp_solve_ms=solve_ms,
            refinement_ms=round(ref_ms, 2),
            objective=None,
            mip_gap=None,
            message=f"{msg} (fell back to fast VPSC solver)",
        )
        flow.solver_diagnostics = diag_fb
        return diag_fb

    # ------------------------------------------------------------------ #
    # Phase 3: Extract solution, run label-aware VPSC + IIS Benders loop, & polish labels
    # ------------------------------------------------------------------ #
    ref_acc_ms = 0.0
    seen_benders: set[tuple[tuple[tuple[int, int], ...], tuple[int, ...]]] = set()

    for benders_it in range(MAX_BENDERS_CUTS + 1):
        t_ref_iter = time.perf_counter()
        sol = res.x
        chosen_routes: list[_RouteCandidate] = []
        chosen_labels: dict[int, _LabelCandidate] = {}
        for e_pos, rec in enumerate(records):
            cands_e = edge_cands[e_pos]
            best_rc = max(cands_e, key=lambda rc: float(sol[x_var[(e_pos, rc.cand_idx)]]))
            chosen_routes.append(best_rc)
            rec["from_port"] = best_rc.from_port
            rec["to_port"] = best_rc.to_port

            lcs = label_cands.get((e_pos, best_rc.cand_idx))
            if lcs:
                best_lc = max(lcs, key=lambda lc: float(sol[y_var[(e_pos, best_rc.cand_idx, lc.lbl_idx)]]))
                chosen_labels[e_pos] = best_lc
                rec["_milp_label_hint"] = (
                    len(best_rc.points),
                    best_lc.seg_idx,
                    best_lc.t_frac,
                    best_lc.side_idx,
                    best_lc.is_wrapped,
                )
            else:
                rec.pop("_milp_label_hint", None)

        slot_map = flow._computePortSlots()
        elapsed_total = time.perf_counter() - t0
        can_cut = (
            benders_it < MAX_BENDERS_CUTS
            and tier_used <= 1
            and (flow.time_limit is None or elapsed_total < 0.78 * float(flow.time_limit))
        )

        # (A) Check whether coupled multi-face straight chords admit joint VPSC port slotting
        if can_cut:
            desired_str = {e_pos for e_pos, rc in enumerate(chosen_routes) if rc.is_straight}
            port_iis = _flow_vpsc.extract_port_slot_iis(flow, slot_map, desired_str)
            if port_iis is not None and len(port_iis) >= 2:
                sx_port = tuple(sorted((e_i, chosen_routes[e_i].cand_idx) for e_i in port_iis))
                sig_p = (sx_port, ())
                if sig_p not in seen_benders:
                    seen_benders.add(sig_p)
                    benders_cuts.append((sx_port, (), float(len(sx_port) - 1)))
                    ref_acc_ms += (time.perf_counter() - t_ref_iter) * 1000.0
                    rem_tl = None if flow.time_limit is None else max(0.1, float(flow.time_limit) - (time.perf_counter() - t0))
                    r_nxt, xv_nxt, yv_nxt, nv_nxt, nc_nxt, tu_nxt, b_add, s_add = _solve_master_with_ladder(rem_tl)
                    build_ms += b_add
                    solve_ms += s_add
                    if r_nxt.x is not None:
                        res, x_var, y_var, n_vars, n_cons, tier_used = r_nxt, xv_nxt, yv_nxt, nv_nxt, nc_nxt, tu_nxt
                        continue

        attach, straight_set = _flow_vpsc._solve_port_attachments(flow, slot_map)

        for e_pos, rec in enumerate(records):
            rc = chosen_routes[e_pos]
            fs = slot_map.get((e_pos, "from"), (0, 1))
            ts = slot_map.get((e_pos, "to"), (0, 1))
            rec["from_slot"], rec["to_slot"] = fs, ts
            if not rec.get("auto_ports", False) or rec["params"]["waypoints"] or (e_pos, "from") not in attach:
                raw_pts = list(rc.points)
            else:
                p1_att = (float(attach[(e_pos, "from")][0]), float(attach[(e_pos, "from")][1]))
                p2_att = (float(attach[(e_pos, "to")][0]), float(attach[(e_pos, "to")][1]))
                raw_pts = _graft_vpsc_endpoints(
                    flow,
                    rec,
                    rc,
                    p1_att,
                    p2_att,
                    is_shared_straight=(rc.is_straight and e_pos in straight_set),
                )
            rec["_vpsc_raw"] = [[pt[0], pt[1]] for pt in raw_pts]
            lc_sel = chosen_labels.get(e_pos)
            if lc_sel is not None:
                vpsc_spec = _map_label_to_raw_vpsc_spec(rc, lc_sel, rec["_vpsc_raw"])
                if vpsc_spec is not None:
                    rec["_vpsc_label_spec"] = vpsc_spec
                else:
                    rec.pop("_vpsc_label_spec", None)
            else:
                rec.pop("_vpsc_label_spec", None)

        corridor_iis: list[tuple[set[int], set[int], bool]] = []
        nudged = _flow_vpsc._nudge_corridors(flow, iis_out=(corridor_iis if can_cut else None))
        for e_pos, rec in enumerate(records):
            rec.pop("_vpsc_label_spec", None)
            pts_final = nudged[e_pos]
            rec["points"][:] = pts_final
            rec["segments"] = list(zip(pts_final[:-1], pts_final[1:])) if len(pts_final) >= 2 else []
            rec.pop("cached_emitted", None)

        post_lbl_defect = _polish_labels_post_vpsc(
            flow,
            records,
            nudged,
            chosen_labels,
            node_geoms,
            group_hdrs,
            static_lbls,
            static_segs,
            milp_fn,
            LinearConstraint,
            Bounds,
            csc_matrix,
        )
        ref_acc_ms += (time.perf_counter() - t_ref_iter) * 1000.0

        # (B) Check whether coupled multi-corridor VPSC failed at full scale=1.0 separation
        if can_cut and corridor_iis:
            pure_fails = [(rt_e, lbl_e) for rt_e, lbl_e, was_lbl in corridor_iis if not was_lbl]
            lbl_fails = [(rt_e, lbl_e) for rt_e, lbl_e, was_lbl in corridor_iis if was_lbl]
            chosen_fail: tuple[set[int], set[int]] | None = None
            if pure_fails:
                chosen_fail = pure_fails[0]
            elif post_lbl_defect and lbl_fails:
                chosen_fail = lbl_fails[0]

            if chosen_fail is not None:
                rt_f, lbl_f = chosen_fail
                sx_list: list[tuple[int, int]] = []
                sy_list: list[int] = []
                for e_i in sorted(lbl_f):
                    lc_i = chosen_labels.get(e_i)
                    if lc_i is not None:
                        sy_list.append(flat_lbl_lookup[(e_i, chosen_routes[e_i].cand_idx, lc_i.lbl_idx)])
                    else:
                        sx_list.append((e_i, chosen_routes[e_i].cand_idx))
                for e_i in sorted(rt_f):
                    if e_i not in lbl_f:
                        sx_list.append((e_i, chosen_routes[e_i].cand_idx))
                sx_t = tuple(sorted(sx_list))
                sy_t = tuple(sorted(sy_list))
                n_terms = len(sx_t) + len(sy_t)
                if n_terms >= 2 and (sx_t, sy_t) not in seen_benders:
                    seen_benders.add((sx_t, sy_t))
                    benders_cuts.append((sx_t, sy_t, float(n_terms - 1)))
                    rem_tl = None if flow.time_limit is None else max(0.1, float(flow.time_limit) - (time.perf_counter() - t0))
                    r_nxt, xv_nxt, yv_nxt, nv_nxt, nc_nxt, tu_nxt, b_add, s_add = _solve_master_with_ladder(rem_tl)
                    build_ms += b_add
                    solve_ms += s_add
                    if r_nxt.x is not None:
                        res, x_var, y_var, n_vars, n_cons, tier_used = r_nxt, xv_nxt, yv_nxt, nv_nxt, nc_nxt, tu_nxt
                        continue
        break

    build_ms = round(build_ms, 2)
    solve_ms = round(solve_ms, 2)
    ref_ms = ref_acc_ms
    mip_gap_val = getattr(res, "mip_gap", None)
    gap_f = None if (mip_gap_val is None or not math.isfinite(float(mip_gap_val))) else round(float(mip_gap_val), 6)
    st_int = int(getattr(res, "status", 0))
    if st_int == 0:
        status_str = "optimal" if (gap_f is None or gap_f <= float(flow.mip_rel_gap) + 1e-6) else "feasible_gap"
    elif st_int == 1:
        status_str = "feasible_time_limit"
    else:
        status_str = f"status_{st_int}"

    diag_ok = MilpSolverDiagnostics(
        status=status_str,
        used_fallback=False,
        num_edges=n_edges,
        num_candidates=total_cands,
        num_label_candidates=total_lbl_cands,
        num_variables=n_vars,
        num_constraints=n_cons,
        candidate_gen_ms=round(cand_gen_ms, 2),
        model_build_ms=build_ms,
        milp_solve_ms=solve_ms,
        refinement_ms=round(ref_ms, 2),
        objective=round(float(res.fun), 3) if getattr(res, "fun", None) is not None else None,
        mip_gap=gap_f,
        message=str(getattr(res, "message", "Solved successfully.")),
    )
    flow.solver_diagnostics = diag_ok
    return diag_ok
