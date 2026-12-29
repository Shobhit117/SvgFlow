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
W_LBL_EDGE = 265.0
MAX_CANDS_PER_EDGE = 12
MAX_CANDS_LARGE_GRAPH = 10
MAX_LABELS_PER_CAND = 4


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
    inset_bbox: BBox
    seg_idx: int
    t_frac: float
    side_idx: int
    is_wrapped: bool
    base_cost: float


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
                t_opt = min(max((w1 * c1 + w2 * c2) / (w1 + w2), ov_lo), ov_hi)
                q1 = flow._portPointAtTransverse(u, fp, t_opt)
                q2 = flow._portPointAtTransverse(v, tp, t_opt)
                fwd = (float(q2[main]) - float(q1[main])) * _DIRS[fp][main]
                if fwd > 4.0 and abs(float(q1[ax]) - float(q2[ax])) <= 1e-4:
                    if not flow._routeHitsObstacles([q1, q2], u, v, clearance, static_segs):
                        _try_add(fp, tp, [q1, q2], rank_i, True, (ov_lo, ov_hi))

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

    points = route.points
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
    group_borders = [
        ((float(ga[0]), float(ga[1])), (float(gb[0]), float(gb[1])))
        for ga, gb in flow._groupBorderSegments()
    ]
    scored_raw: list[tuple[float, float, BBox, BBox, BBox, int, float, int, bool]] = []

    for s_idx in cand_indices:
        (ax, ay), (bx, by) = points[s_idx], points[s_idx + 1]
        slen = seg_lens[s_idx]
        is_horiz = abs(ay - by) < 1e-5
        prev_pt = points[s_idx - 1] if s_idx > 0 else (float(flow.nodes[u]["x"]), float(flow.nodes[u]["y"]))
        next_pt = (
            points[s_idx + 2]
            if (s_idx + 2) < len(points)
            else (float(flow.nodes[v]["x"]), float(flow.nodes[v]["y"]))
        )

        label_variants: list[tuple[Any, bool]] = [(label, False)]
        if is_horiz:
            comp = flow._compactEdgeLabelForSpan(label, max(slen - 6.0, 28.0), text_size, text_style, latex)
            if comp != label:
                label_variants.append((comp, True))

        if label_segment == "longest":
            base_tf = [0.5, 0.28, 0.72] if slen >= 40.0 else [0.5]
            t_fracs = tuple(flow._segmentWallSplitFracs((ax, ay), (bx, by), base_tf))
        else:
            t_fracs = (0.5,)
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
                        side_specs = [
                            (px, py + gap, "middle", "hanging", 0, 0.0),
                            (px, py - gap, "middle", "auto", 1, 95.0),
                        ]
                    elif both_below and not both_above:
                        side_specs = [
                            (px, py - gap, "middle", "auto", 0, 0.0),
                            (px, py + gap, "middle", "hanging", 1, 95.0),
                        ]
                    else:
                        side_specs = [
                            (px, py - gap, "middle", "auto", 0, 0.0),
                            (px, py + gap, "middle", "hanging", 1, 12.0),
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
                                side_specs.append((px, ct_y, "middle", "auto", 2, 42.0 + 0.35 * (py - ct_y)))
                        if flank_bots:
                            cb_y = max(flank_bots) + 2.5
                            if cb_y > py + gap + 1.0:
                                side_specs.append((px, cb_y, "middle", "hanging", 3, 54.0 + 0.35 * (cb_y - py)))
                else:
                    both_right = (prev_pt[0] > px + 1e-5) and (next_pt[0] > px + 1e-5)
                    both_left = (prev_pt[0] < px - 1e-5) and (next_pt[0] < px - 1e-5)
                    if both_right and not both_left:
                        side_specs = [
                            (px - gap, py, "end", "middle", 0, 0.0),
                            (px + gap, py, "start", "middle", 1, 95.0),
                        ]
                    elif both_left and not both_right:
                        side_specs = [
                            (px + gap, py, "start", "middle", 0, 0.0),
                            (px - gap, py, "end", "middle", 1, 95.0),
                        ]
                    else:
                        side_specs = [
                            (px + gap, py, "start", "middle", 0, 0.0),
                            (px - gap, py, "end", "middle", 1, 12.0),
                        ]

                for lx, ly, anc, base_svg, side_i, side_pen in side_specs:
                    tb_raw = flow._flowTextBounds(
                        eff_lbl, lx, ly, text_size, anchor=anc, baseline=base_svg, text_style=text_style, latex=latex
                    )
                    tb = (float(tb_raw[0]), float(tb_raw[1]), float(tb_raw[2]), float(tb_raw[3]))
                    pad_tb = (tb[0] - 2.0, tb[1] - 1.5, tb[2] + 2.0, tb[3] + 1.5)
                    breath_tb = (tb[0] - 8.0, tb[1] - 6.0, tb[2] + 8.0, tb[3] + 6.0)
                    inset_tb = (tb[0] + 1.5, tb[1] + 1.5, tb[2] - 1.5, tb[3] - 1.5)

                    node_ov = 0.0
                    for ng in node_geoms.values():
                        if _rect_overlap_area(pad_tb, ng.bbox) > 0.0:
                            node_ov += _rect_node_interior_overlap_area(pad_tb, ng, inset=1.0)
                    for ghb in group_header_boxes:
                        node_ov += _rect_overlap_area(pad_tb, ghb)
                    soft_ov = sum(_rect_overlap_area(tb, snb) for snb in soft_node_boxes)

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
                        if _segment_intersects_rect((float(sa[0]), float(sa[1])), (float(sb[0]), float(sb[1])), pad_tb)
                    )
                    grp_border_hits = sum(1 for ga, gb in group_borders if _segment_intersects_rect(ga, gb, tb))
                    grp_border_near = sum(
                        1 for ga, gb in group_borders if _segment_intersects_rect(ga, gb, pad_tb)
                    ) - grp_border_hits

                    lbl_lo, lbl_hi = (tb[0], tb[2]) if is_horiz else (tb[1], tb[3])
                    lbl_span = lbl_hi - lbl_lo
                    crowd_pen = 0.0
                    if slen < lbl_span + 18.0:
                        crowd_pen += 3.0 * (lbl_span + 18.0 - slen)
                        if len(segments) > 1 and slen < lbl_span + 6.0:
                            crowd_pen += 55.0
                    if lbl_lo - seg_lo < 8.0:
                        crowd_pen += 6.5 * (8.0 - max(-12.0, lbl_lo - seg_lo))
                    if seg_hi - lbl_hi < 8.0:
                        crowd_pen += 6.5 * (8.0 - max(-12.0, seg_hi - lbl_hi))

                    base_c = (
                        side_pen
                        + 26.0 * abs(tf - 0.5)
                        - 0.14 * min(slen, 220.0)
                        + (16.0 if is_wrapped else 0.0)
                        + crowd_pen
                        + (65.0 + 1.0 * soft_ov if soft_ov > 0.0 else 0.0)
                        + 220.0 * own_seg_hits
                        + 85.0 * own_corner_near
                        + W_LBL_EDGE * stat_seg_hits
                        + 1100.0 * grp_border_hits
                        + 340.0 * max(0, grp_border_near)
                        + (4500.0 + 20.0 * stat_lbl_ov if stat_lbl_ov > 0.5 else 0.0)
                        + (2400.0 + 14.0 * node_ov if node_ov > 0.5 else 0.0)
                    )
                    scored_raw.append((node_ov + stat_lbl_ov, base_c, tb, pad_tb, inset_tb, s_idx, tf, side_i, is_wrapped))

    if not scored_raw:
        return []

    # Prefer zero-node-overlap placements, keeping geometrically distinct anchor boxes
    clean = [it for it in scored_raw if it[0] <= 0.5]
    source_list = clean if clean else scored_raw
    source_list.sort(key=lambda it: (it[0], it[1]))

    chosen: list[_LabelCandidate] = []
    for _, base_c, tb, pad_tb, inset_tb, s_idx, tf, side_i, is_wrapped in source_list:
        if any(
            _rect_overlap_area(tb, prev.bbox) > 0.72 * min(
                max(1.0, (tb[2] - tb[0]) * (tb[3] - tb[1])),
                max(1.0, (prev.bbox[2] - prev.bbox[0]) * (prev.bbox[3] - prev.bbox[1])),
            )
            for prev in chosen
        ):
            continue
        chosen.append(
            _LabelCandidate(
                edge_idx=route.edge_idx,
                cand_idx=route.cand_idx,
                lbl_idx=len(chosen),
                bbox=tb,
                pad_bbox=pad_tb,
                inset_bbox=inset_tb,
                seg_idx=s_idx,
                t_frac=tf,
                side_idx=side_i,
                is_wrapped=is_wrapped,
                base_cost=base_c,
            )
        )
        if len(chosen) >= MAX_LABELS_PER_CAND:
            break
    return chosen


def _extract_maximal_label_cliques(
    label_vars: Sequence[tuple[int, _LabelCandidate]],
) -> list[tuple[int, ...]]:
    """Build conflict graph over overlapping label boxes of distinct edges and extract maximal cliques."""
    m = len(label_vars)
    if m < 2:
        return []

    adj: list[set[int]] = [set() for _ in range(m)]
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
                adj[i].add(j)
                adj[j].add(i)
                conflict_edges.append((i, j))

    if not conflict_edges:
        return []

    covered: set[tuple[int, int]] = set()
    cliques: list[tuple[int, ...]] = []
    # Process highest-degree conflict pairs first so large cliques absorb many pairwise edges at once.
    conflict_edges.sort(key=lambda e: -(len(adj[e[0]]) + len(adj[e[1]])))

    for u_i, v_i in conflict_edges:
        if (u_i, v_i) in covered:
            continue
        clique = [u_i, v_i]
        used_edges = {label_vars[u_i][1].edge_idx, label_vars[v_i][1].edge_idx}
        common = adj[u_i] & adj[v_i]
        for w_i in sorted(common, key=lambda idx_w: -len(adj[idx_w])):
            e_w = label_vars[w_i][1].edge_idx
            if e_w in used_edges:
                continue
            if all(w_i in adj[c_i] for c_i in clique):
                clique.append(w_i)
                used_edges.add(e_w)
        for idx_a in range(len(clique)):
            for idx_b in range(idx_a + 1, len(clique)):
                a_c, b_c = clique[idx_a], clique[idx_b]
                covered.add((a_c, b_c) if a_c < b_c else (b_c, a_c))
        cliques.append(tuple(label_vars[c_i][0] for c_i in clique))
    return cliques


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
    def _assemble_and_solve(strict_label_cliques: bool) -> tuple[Any, dict[tuple[int, int], int], dict[tuple[int, int, int], int], int, int]:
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
        all_label_vars: list[tuple[int, _LabelCandidate]] = []

        for e_pos, cands_e in enumerate(edge_cands):
            for rc in cands_e:
                xv = _add_var(rc.base_cost, 0.0, 1.0, True)
                x_var[(e_pos, rc.cand_idx)] = xv
                for lc in label_cands.get((e_pos, rc.cand_idx), ()):
                    yv = _add_var(lc.base_cost, 0.0, 1.0, True)
                    y_var[(e_pos, rc.cand_idx, lc.lbl_idx)] = yv
                    all_label_vars.append((yv, lc))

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

        # (2) Elastic port-face slot capacity constraints: sum x - sigma <= C_{v,s}
        face_users: dict[tuple[str, str], list[int]] = {}
        for e_pos, rec in enumerate(records):
            u, v = str(rec["node1"]), str(rec["node2"])
            for rc in edge_cands[e_pos]:
                xv = x_var[(e_pos, rc.cand_idx)]
                face_users.setdefault((u, rc.from_port), []).append(xv)
                face_users.setdefault((v, rc.to_port), []).append(xv)

        for (nid, port), x_list in face_users.items():
            # Deduplicate variable IDs if an edge somehow touched same face twice (never for u != v)
            uniq_x = list(dict.fromkeys(x_list))
            center = float(flow.nodes[nid]["y"] if port in ("E", "W") else flow.nodes[nid]["x"])
            lo_w, hi_w = flow._portWallRange(nid, port, 2, center)
            cap = max(1, 1 + int((hi_w - lo_w) / _flow_vpsc.PORT_MIN_SEP + 1e-9))
            if len(uniq_x) > cap:
                sv = _add_var(W_FACE_OVERFLOW, 0.0, float(len(uniq_x)), False)
                _add_row([(xv, 1.0) for xv in uniq_x] + [(sv, -1.0)], -math.inf, float(cap))

        # (3) Opposing-face straight-chord compatibility cuts
        straight_by_face: dict[tuple[str, str], list[tuple[int, _RouteCandidate]]] = {}
        straight_by_pair: dict[tuple[str, str, str, str], list[tuple[int, _RouteCandidate]]] = {}
        for e_pos, rec in enumerate(records):
            u, v = str(rec["node1"]), str(rec["node2"])
            for rc in edge_cands[e_pos]:
                if not rc.is_straight or rc.straight_interval is None:
                    continue
                xv = x_var[(e_pos, rc.cand_idx)]
                straight_by_face.setdefault((u, rc.from_port), []).append((xv, rc))
                straight_by_face.setdefault((v, rc.to_port), []).append((xv, rc))
                key_uv = (u, rc.from_port, v, rc.to_port) if (u, rc.from_port) <= (v, rc.to_port) else (v, rc.to_port, u, rc.from_port)
                straight_by_pair.setdefault(key_uv, []).append((xv, rc))

        for grp in straight_by_pair.values():
            if len(grp) < 2:
                continue
            ivs = [rc.straight_interval for _, rc in grp if rc.straight_interval is not None]
            ov_lo = max(iv[0] for iv in ivs)
            ov_hi = min(iv[1] for iv in ivs)
            cap_str = 1 + max(0, int((ov_hi - ov_lo) / _flow_vpsc.PORT_MIN_SEP + 1e-9))
            if len(grp) > cap_str:
                _add_row([(xv, 1.0) for xv, _ in grp], -math.inf, float(cap_str))

        added_str_cuts: set[tuple[int, int]] = set()
        for (nid, port), grp in straight_by_face.items():
            if len(grp) < 2:
                continue
            ax = 1 if port in ("E", "W") else 0
            for i in range(len(grp)):
                xv_a, rc_a = grp[i]
                rec_a = records[rc_a.edge_idx]
                opp_a = str(rec_a["node2"]) if str(rec_a["node1"]) == nid and rc_a.from_port == port else str(rec_a["node1"])
                ca = float(flow.nodes[opp_a]["y" if ax == 1 else "x"])
                iv_a = rc_a.straight_interval
                assert iv_a is not None
                for j in range(i + 1, len(grp)):
                    xv_b, rc_b = grp[j]
                    if rc_a.edge_idx == rc_b.edge_idx:
                        continue
                    rec_b = records[rc_b.edge_idx]
                    opp_b = str(rec_b["node2"]) if str(rec_b["node1"]) == nid and rc_b.from_port == port else str(rec_b["node1"])
                    if opp_a == opp_b:
                        continue
                    cb = float(flow.nodes[opp_b]["y" if ax == 1 else "x"])
                    iv_b = rc_b.straight_interval
                    assert iv_b is not None
                    compatible = (
                        (iv_b[1] - iv_a[0] >= _flow_vpsc.PORT_MIN_SEP - 1e-6)
                        if ca <= cb
                        else (iv_a[1] - iv_b[0] >= _flow_vpsc.PORT_MIN_SEP - 1e-6)
                    )
                    if not compatible:
                        pair_k = (xv_a, xv_b) if xv_a < xv_b else (xv_b, xv_a)
                        if pair_k not in added_str_cuts:
                            added_str_cuts.add(pair_k)
                            _add_row([(xv_a, 1.0), (xv_b, 1.0)], -math.inf, 1.0)

        # (3b) Non-nudgeable fixed-segment collinear overlap incompatibility cuts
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
                                # Same shared face gets spread transversely by VPSC port slotting if flat wall permits!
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

        # (4) Mild corridor-sharing dispersion across distinct edges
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

        # (5) Star-aggregated edge crossings (transversal + shared-corridor topological inversions)
        edge_union_boxes: list[BBox] = []
        for cands_e in edge_cands:
            edge_union_boxes.append(
                (
                    min(rc.bbox[0] for rc in cands_e),
                    min(rc.bbox[1] for rc in cands_e),
                    max(rc.bbox[2] for rc in cands_e),
                    max(rc.bbox[3] for rc in cands_e),
                )
            )

        for e1 in range(n_edges):
            ub1 = edge_union_boxes[e1]
            cands_1 = edge_cands[e1]
            for e2 in range(e1 + 1, n_edges):
                ub2 = edge_union_boxes[e2]
                if ub1[2] < ub2[0] or ub2[2] < ub1[0] or ub1[3] < ub2[1] or ub2[3] < ub1[1]:
                    continue
                cands_2 = edge_cands[e2]
                k1, k2 = len(cands_1), len(cands_2)
                mat: list[list[int]] = [[0] * k2 for _ in range(k1)]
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
                            mat[i1][i2] = cnt
                            any_cross = True
                if not any_cross:
                    continue

                rows_dir1 = sum(max(mat[i1]) for i1 in range(k1))
                rows_dir2 = sum(max(mat[i1][i2] for i1 in range(k1)) for i2 in range(k2))
                if rows_dir1 <= rows_dir2:
                    for i1, rc1 in enumerate(cands_1):
                        m_max = max(mat[i1])
                        if m_max == 0:
                            continue
                        xv1 = x_var[(e1, rc1.cand_idx)]
                        for level in range(1, m_max + 1):
                            q_cols = [x_var[(e2, cands_2[i2].cand_idx)] for i2 in range(k2) if mat[i1][i2] >= level]
                            zv = _add_var(W_CROSS, 0.0, 1.0, False)
                            _add_row([(xv1, 1.0), *[(qc, 1.0) for qc in q_cols], (zv, -1.0)], -math.inf, 1.0)
                else:
                    for i2, rc2 in enumerate(cands_2):
                        m_max = max(mat[i1][i2] for i1 in range(k1))
                        if m_max == 0:
                            continue
                        xv2 = x_var[(e2, rc2.cand_idx)]
                        for level in range(1, m_max + 1):
                            p_cols = [x_var[(e1, cands_1[i1].cand_idx)] for i1 in range(k1) if mat[i1][i2] >= level]
                            zv = _add_var(W_CROSS, 0.0, 1.0, False)
                            _add_row([(xv2, 1.0), *[(pc, 1.0) for pc in p_cols], (zv, -1.0)], -math.inf, 1.0)

        # (6) Maximal label-label non-overlap conflict cliques
        cliques = _extract_maximal_label_cliques(all_label_vars)
        for clq in cliques:
            if strict_label_cliques:
                _add_row([(yv, 1.0) for yv in clq], -math.inf, 1.0)
            else:
                sv_l = _add_var(25000.0, 0.0, float(len(clq)), False)
                _add_row([(yv, 1.0) for yv in clq] + [(sv_l, -1.0)], -math.inf, 1.0)

        # (7) Group-aggregated label-other-edge piercing indicators
        for yv, lc in all_label_vars:
            ib = lc.inset_bbox
            if ib[2] <= ib[0] or ib[3] <= ib[1]:
                continue
            for f_pos in range(n_edges):
                if f_pos == lc.edge_idx:
                    continue
                ub_f = edge_union_boxes[f_pos]
                if ib[2] < ub_f[0] or ub_f[2] < ib[0] or ib[3] < ub_f[1] or ub_f[3] < ib[1]:
                    continue
                hit_x: list[int] = []
                for rc_f in edge_cands[f_pos]:
                    bf = rc_f.bbox
                    if ib[2] < bf[0] or bf[2] < ib[0] or ib[3] < bf[1] or bf[3] < ib[1]:
                        continue
                    pts_f = rc_f.points
                    if any(_segment_intersects_rect(pa, pb, ib) for pa, pb in zip(pts_f[:-1], pts_f[1:])):
                        hit_x.append(x_var[(f_pos, rc_f.cand_idx)])
                if hit_x:
                    wv = _add_var(W_LBL_EDGE, 0.0, 1.0, False)
                    _add_row([(yv, 1.0), *[(hx, 1.0) for hx in hit_x], (wv, -1.0)], -math.inf, 1.0)

        n_v = len(c_obj)
        n_c = len(row_lo)
        A_csc = csc_matrix((coo_vals, (coo_rows, coo_cols)), shape=(n_c, n_v))
        constraints = LinearConstraint(A_csc, row_lo, row_hi)
        bounds = Bounds(lb_vec, ub_vec)

        opts: dict[str, Any] = {"disp": False, "mip_rel_gap": float(flow.mip_rel_gap)}
        if flow.time_limit is not None:
            opts["time_limit"] = float(flow.time_limit)

        t_mat_done = time.perf_counter()
        res = milp_fn(c=c_obj, integrality=integ_vec, bounds=bounds, constraints=constraints, options=opts)
        t_milp_done = time.perf_counter()
        return res, x_var, y_var, n_v, n_c, t_mat_done, t_milp_done

    t_build0 = time.perf_counter()
    res, x_var, y_var, n_vars, n_cons, t_mat1, t_milp1 = _assemble_and_solve(strict_label_cliques=True)
    build_ms = (t_mat1 - t_build0) * 1000.0
    solve_ms = (t_milp1 - t_mat1) * 1000.0
    if res.x is None and res.status == 2:
        # Strict zero-overlap label cliques were unsatisfiable on an ultra-cramped graph;
        # retry once with penalized elastic clique slacks so we still optimize globally.
        t_retry0 = time.perf_counter()
        res, x_var, y_var, n_vars, n_cons, t_mat2, t_milp2 = _assemble_and_solve(strict_label_cliques=False)
        build_ms += (t_mat2 - t_retry0) * 1000.0
        solve_ms += (t_milp2 - t_mat2) * 1000.0
    build_ms = round(build_ms, 2)
    solve_ms = round(solve_ms, 2)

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
    # Phase 3: Extract discrete solution & refine continuously via 1D VPSC
    # ------------------------------------------------------------------ #
    t_ref0 = time.perf_counter()
    sol = res.x
    chosen_routes: list[_RouteCandidate] = []
    for e_pos, rec in enumerate(records):
        cands_e = edge_cands[e_pos]
        best_rc = max(cands_e, key=lambda rc: float(sol[x_var[(e_pos, rc.cand_idx)]]))
        chosen_routes.append(best_rc)
        rec["from_port"] = best_rc.from_port
        rec["to_port"] = best_rc.to_port

        lcs = label_cands.get((e_pos, best_rc.cand_idx))
        if lcs:
            best_lc = max(lcs, key=lambda lc: float(sol[y_var[(e_pos, best_rc.cand_idx, lc.lbl_idx)]]))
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

    nudged = _flow_vpsc._nudge_corridors(flow)
    for e_pos, rec in enumerate(records):
        pts_final = nudged[e_pos]
        rec["points"][:] = pts_final
        rec["segments"] = list(zip(pts_final[:-1], pts_final[1:])) if len(pts_final) >= 2 else []
        rec.pop("cached_emitted", None)

    ref_ms = (time.perf_counter() - t_ref0) * 1000.0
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
