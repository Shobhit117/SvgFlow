"""Solver-agnostic geometric validator and aesthetic scoreboard for :class:`svgflow.Flow`.

This module inspects finalized diagram geometry without relying on any internal
routing or collision helper methods of :class:`~svgflow.Flow` (neither the fast
VPSC backend nor any future MILP backend). Either a live :class:`~svgflow.Flow`
instance or a standalone :class:`FlowGeometrySnapshot` (e.g. emitted directly by
an optimization prototype before SVG rendering) can be validated and scored with
the exact same geometric invariants and objective metrics.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING, Any, Literal, Sequence

if TYPE_CHECKING:
    from .flow import Flow

__all__ = [
    "FlowAestheticMetrics",
    "FlowGeometrySnapshot",
    "FlowValidationReport",
    "FlowViolation",
    "NodeGeometry",
    "RoutedEdgeGeometry",
    "ValidationThresholds",
    "count_polyline_crossings",
    "extract_flow_geometry",
    "node_signed_distance",
    "segment_to_node_distance",
    "summarize_scoreboard",
    "validate_flow",
]

Point2D = tuple[float, float]
BBox = tuple[float, float, float, float]
Severity = Literal["error", "warning"]

_PORT_DIRS: dict[str, Point2D] = {
    "E": (1.0, 0.0),
    "W": (-1.0, 0.0),
    "S": (0.0, 1.0),
    "N": (0.0, -1.0),
}


@dataclass(frozen=True)
class NodeGeometry:
    """Immutable geometric description of one rendered Flow node shape."""

    id: str
    shape_type: str
    x: float
    y: float
    w: float
    h: float
    rx: float = 0.0
    r: float = 0.0
    a: float = 0.0
    b: float = 0.0
    points: tuple[Point2D, ...] = ()

    @property
    def bbox(self) -> BBox:
        """Return the unshifted axis-aligned bounding box ``(x0, y0, x1, y1)``."""
        hw = 0.5 * self.w
        hh = 0.5 * self.h
        return (self.x - hw, self.y - hh, self.x + hw, self.y + hh)


@dataclass(frozen=True)
class RoutedEdgeGeometry:
    """Immutable geometric description of one routed orthogonal (elbow) edge."""

    idx: int
    node1: str
    node2: str
    from_port: str
    to_port: str
    points: tuple[Point2D, ...]
    orig_from_port: str | None = None
    orig_to_port: str | None = None
    has_waypoints: bool = False
    label_text: str | None = None
    label_bbox: BBox | None = None


@dataclass(frozen=True)
class FlowGeometrySnapshot:
    """Solver-independent geometric snapshot of a complete Flow diagram."""

    width: float
    height: float
    shift_x: float
    shift_y: float
    nodes: dict[str, NodeGeometry]
    elbow_edges: tuple[RoutedEdgeGeometry, ...]
    static_edge_segments: tuple[tuple[Point2D, Point2D], ...] = ()
    static_label_boxes: tuple[BBox, ...] = ()


@dataclass(frozen=True)
class ValidationThresholds:
    """Configurable tolerances and minimum clearance thresholds (in canvas pixels)."""

    canvas_clip_tol: float = 0.5
    label_clip_tol: float = 1.0
    node_overlap_tol: float = 0.5
    orthogonality_tol: float = 1e-2
    port_attach_tol: float = 2.25
    node_penetration_tol: float = 1.5
    endpoint_reentry_tol: float = 2.0
    min_obstacle_clearance: float = 2.0
    collinear_tol: float = 4.5
    max_collinear_overlap: float = 14.0
    min_parallel_sep: float = 7.5
    stacked_port_tol: float = 1.0
    min_port_sep: float = 6.0
    label_node_inset: float = 2.0
    max_label_node_overlap_area: float = 6.0
    max_label_label_overlap_area: float = 4.0
    label_edge_inset: float = 1.5
    label_edge_as_error: bool = False


@dataclass(frozen=True)
class FlowViolation:
    """Single hard geometric defect (``'error'``) or proximity advisory (``'warning'``)."""

    kind: str
    severity: Severity
    message: str
    edge_idx: int | None = None
    nodes: tuple[str, ...] = ()
    value: float | None = None


@dataclass(frozen=True)
class FlowAestheticMetrics:
    """Quantitative layout and routing quality scoreboard for one Flow diagram."""

    num_nodes: int
    num_elbow_edges: int
    num_labeled_edges: int
    edge_crossings: int
    total_bends: int
    max_bends_per_edge: int
    straight_edges: int
    total_edge_length: float
    canvas_width: float
    canvas_height: float
    canvas_area: float
    total_port_displacement: float
    max_port_displacement: float
    total_label_displacement: float
    min_obstacle_clearance: float
    min_parallel_separation: float
    label_other_edge_overlaps: int


@dataclass(frozen=True)
class FlowValidationReport:
    """Combined hard-constraint validation report and aesthetic metrics scoreboard."""

    name: str
    violations: tuple[FlowViolation, ...]
    metrics: FlowAestheticMetrics

    @property
    def errors(self) -> tuple[FlowViolation, ...]:
        """Return all hard geometric constraint violations (``severity == 'error'``)."""
        return tuple(v for v in self.violations if v.severity == "error")

    @property
    def warnings(self) -> tuple[FlowViolation, ...]:
        """Return all soft proximity or haloed-overlap advisories (``severity == 'warning'``)."""
        return tuple(v for v in self.violations if v.severity == "warning")

    @property
    def is_valid(self) -> bool:
        """Return ``True`` when the diagram satisfies every hard geometric invariant."""
        return not any(v.severity == "error" for v in self.violations)

    def error_messages(self) -> list[str]:
        """Format hard errors as ``'[name] ...'`` strings compatible with test assertions."""
        return [f"[{self.name}] {v.message}" for v in self.errors]

    def to_dict(self) -> dict[str, Any]:
        """Convert summary counts and aesthetic metrics into a flat dictionary."""
        m = self.metrics
        return {
            "name": self.name,
            "valid": self.is_valid,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "nodes": m.num_nodes,
            "elbow_edges": m.num_elbow_edges,
            "labeled_edges": m.num_labeled_edges,
            "crossings": m.edge_crossings,
            "bends": m.total_bends,
            "max_bends": m.max_bends_per_edge,
            "straight_edges": m.straight_edges,
            "total_length_px": round(m.total_edge_length, 2),
            "canvas_area_px2": round(m.canvas_area, 1),
            "port_disp_px": round(m.total_port_displacement, 2),
            "label_disp_px": round(m.total_label_displacement, 2),
            "min_clearance_px": (
                None if not math.isfinite(m.min_obstacle_clearance) else round(m.min_obstacle_clearance, 2)
            ),
            "min_parallel_sep_px": (
                None if not math.isfinite(m.min_parallel_separation) else round(m.min_parallel_separation, 2)
            ),
            "label_edge_overlaps": m.label_other_edge_overlaps,
        }


# ---------------------------------------------------------------------------
# Pure 2D Computational Geometry & Exact Convex Shape Signed Distances
# ---------------------------------------------------------------------------
def _point_to_segment_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    """Return exact Euclidean distance from point ``(px, py)`` to segment ``[a, b]``."""
    vx, vy = bx - ax, by - ay
    denom = vx * vx + vy * vy
    if denom <= 1e-18:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / denom))
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


def _rounded_rect_sdf(px: float, py: float, cx: float, cy: float, w: float, h: float, rx: float) -> float:
    """Return exact signed distance from ``(px, py)`` to a rounded rectangle (``< 0`` inside)."""
    hw = max(0.0, 0.5 * w)
    hh = max(0.0, 0.5 * h)
    r = min(max(0.0, rx), hw, hh)
    qx = abs(px - cx) - (hw - r)
    qy = abs(py - cy) - (hh - r)
    out_d = math.hypot(max(qx, 0.0), max(qy, 0.0))
    in_d = min(max(qx, qy), 0.0)
    return out_d + in_d - r


def _convex_polygon_sdf(px: float, py: float, pts: Sequence[Point2D]) -> float:
    """Return exact signed distance from ``(px, py)`` to a convex polygon (``< 0`` inside)."""
    n = len(pts)
    if n == 0:
        return math.inf
    min_d = math.inf
    pos = 0
    neg = 0
    for i in range(n):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % n]
        d = _point_to_segment_dist(px, py, ax, ay, bx, by)
        if d < min_d:
            min_d = d
        cross = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
        if cross > 1e-9:
            pos += 1
        elif cross < -1e-9:
            neg += 1
    inside = (pos == 0) or (neg == 0)
    return -min_d if inside else min_d


def _ellipse_sdf(px: float, py: float, cx: float, cy: float, a: float, b: float) -> float:
    """Return exact Euclidean signed distance from ``(px, py)`` to an axis-aligned ellipse."""
    ea = max(abs(a), 1e-9)
    eb = max(abs(b), 1e-9)
    u = abs(px - cx)
    v = abs(py - cy)
    if abs(ea - eb) <= 1e-9:
        return math.hypot(u, v) - ea

    # Ensure major semi-axis >= minor semi-axis for Eberly's monotone rational root.
    if ea < eb:
        ea, eb = eb, ea
        u, v = v, u

    norm_sq = (u / ea) ** 2 + (v / eb) ** 2
    sign = -1.0 if norm_sq < 1.0 else 1.0

    if v <= 1e-12:
        c_sq = ea * ea - eb * eb
        if u * ea < c_sq:
            x0 = (ea * ea * u) / c_sq
            y0 = eb * math.sqrt(max(0.0, 1.0 - (x0 / ea) ** 2))
            return sign * math.hypot(u - x0, y0)
        return u - ea

    if u <= 1e-12:
        return v - eb

    # Solve g(t) = (ea*u / (t + ea^2))^2 + (eb*v / (t + eb^2))^2 - 1 = 0 on t in (-eb^2, inf).
    t_lo = -eb * eb + eb * v
    t_hi = -eb * eb + math.hypot(ea * u, eb * v)
    if norm_sq < 1.0:
        t_lo = -eb * eb + 1e-12 * eb * eb
        while (ea * u / (t_lo + ea * ea)) ** 2 + (eb * v / (t_lo + eb * eb)) ** 2 - 1.0 <= 0.0:
            t_lo = -eb * eb + 0.5 * (t_lo + eb * eb)
            if t_lo <= -eb * eb + 1e-15:
                break

    for _ in range(52):
        t_mid = 0.5 * (t_lo + t_hi)
        r0 = (ea * u) / (t_mid + ea * ea)
        r1 = (eb * v) / (t_mid + eb * eb)
        g_val = r0 * r0 + r1 * r1 - 1.0
        if g_val > 0.0:
            t_lo = t_mid
        else:
            t_hi = t_mid
    t_star = 0.5 * (t_lo + t_hi)
    x_proj = (ea * ea * u) / (t_star + ea * ea)
    y_proj = (eb * eb * v) / (t_star + eb * eb)
    return sign * math.hypot(u - x_proj, v - y_proj)


def node_signed_distance(node: NodeGeometry, px: float, py: float) -> float:
    """Return exact signed Euclidean distance from ``(px, py)`` to ``node``'s boundary.

    Negative values indicate points strictly inside ``node``, ``0`` indicates the
    true analytical perimeter, and positive values give exact pixel clearance.
    """
    st = node.shape_type
    if st == "circle":
        r = node.r if node.r > 0.0 else 0.5 * min(node.w, node.h)
        return math.hypot(px - node.x, py - node.y) - r
    if st == "stadium":
        r_pill = 0.5 * min(node.w, node.h)
        return _rounded_rect_sdf(px, py, node.x, node.y, node.w, node.h, r_pill)
    if st == "rectangle":
        return _rounded_rect_sdf(px, py, node.x, node.y, node.w, node.h, node.rx)
    if st == "ellipse":
        a = node.a if node.a > 0.0 else 0.5 * node.w
        b = node.b if node.b > 0.0 else 0.5 * node.h
        return _ellipse_sdf(px, py, node.x, node.y, a, b)
    if st in ("diamond", "parallelogram", "paralellogram"):
        if node.points:
            return _convex_polygon_sdf(px, py, node.points)
        hw, hh = 0.5 * node.w, 0.5 * node.h
        pts = ((node.x, node.y - hh), (node.x + hw, node.y), (node.x, node.y + hh), (node.x - hw, node.y))
        return _convex_polygon_sdf(px, py, pts)
    return _rounded_rect_sdf(px, py, node.x, node.y, node.w, node.h, 0.0)


def segment_to_node_distance(pa: Point2D, pb: Point2D, node: NodeGeometry) -> float:
    """Return the minimum signed distance along segment ``[pa, pb]`` to ``node``.

    Because every supported Flow node shape is convex, ``t -> sdf((1 - t)*pa + t*pb)``
    is globally convex on ``[0, 1]``, so golden-section search finds the exact global
    minimum without bounding-box corner false positives.
    """
    ax, ay = pa
    bx, by = pb
    dx, dy = bx - ax, by - ay
    if abs(dx) <= 1e-12 and abs(dy) <= 1e-12:
        return node_signed_distance(node, ax, ay)

    phi = 0.5 * (math.sqrt(5.0) - 1.0)
    lo, hi = 0.0, 1.0
    t1 = hi - phi * (hi - lo)
    t2 = lo + phi * (hi - lo)
    f1 = node_signed_distance(node, ax + t1 * dx, ay + t1 * dy)
    f2 = node_signed_distance(node, ax + t2 * dx, ay + t2 * dy)
    for _ in range(34):
        if f1 <= f2:
            hi = t2
            t2, f2 = t1, f1
            t1 = hi - phi * (hi - lo)
            f1 = node_signed_distance(node, ax + t1 * dx, ay + t1 * dy)
        else:
            lo = t1
            t1, f1 = t2, f2
            t2 = lo + phi * (hi - lo)
            f2 = node_signed_distance(node, ax + t2 * dx, ay + t2 * dy)
    t_mid = 0.5 * (lo + hi)
    return min(
        node_signed_distance(node, ax, ay),
        node_signed_distance(node, bx, by),
        node_signed_distance(node, ax + t_mid * dx, ay + t_mid * dy),
    )


def _rect_overlap_area(a: BBox, b: BBox) -> float:
    """Return intersection area of two axis-aligned boxes ``(x0, y0, x1, y1)``."""
    ox = min(a[2], b[2]) - max(a[0], b[0])
    oy = min(a[3], b[3]) - max(a[1], b[1])
    if ox <= 0.0 or oy <= 0.0:
        return 0.0
    return ox * oy


def _rect_node_interior_overlap_area(rect: BBox, node: NodeGeometry, inset: float) -> float:
    """Estimate true intersection area between ``rect`` and ``node`` shrunk by ``inset`` px."""
    nb = node.bbox
    shrunk_nb = (nb[0] + inset, nb[1] + inset, nb[2] - inset, nb[3] - inset)
    if shrunk_nb[2] <= shrunk_nb[0] or shrunk_nb[3] <= shrunk_nb[1]:
        return 0.0
    ix0 = max(rect[0], shrunk_nb[0])
    iy0 = max(rect[1], shrunk_nb[1])
    ix1 = min(rect[2], shrunk_nb[2])
    iy1 = min(rect[3], shrunk_nb[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    if node.shape_type == "rectangle" and node.rx <= inset + 0.5:
        return (ix1 - ix0) * (iy1 - iy0)

    # 8x8 midpoint quadrature over the small candidate overlap box for non-rectangular shapes.
    n_grid = 8
    step_x = (ix1 - ix0) / n_grid
    step_y = (iy1 - iy0) / n_grid
    cell_area = step_x * step_y
    inside_cells = 0
    for gx in range(n_grid):
        px = ix0 + (gx + 0.5) * step_x
        for gy in range(n_grid):
            py = iy0 + (gy + 0.5) * step_y
            if node_signed_distance(node, px, py) < -inset:
                inside_cells += 1
    return inside_cells * cell_area


def _convex_nodes_penetration(u: NodeGeometry, v: NodeGeometry) -> float:
    """Return penetration depth (``> 0`` when interiors overlap) between two convex nodes."""
    ub, vb = u.bbox, v.bbox
    ix0, iy0 = max(ub[0], vb[0]), max(ub[1], vb[1])
    ix1, iy1 = min(ub[2], vb[2]), min(ub[3], vb[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0

    # Minimize convex max(sdf_u(p), sdf_v(p)) over [ix0, ix1] x [iy0, iy1] by coarse-to-fine grid search.
    lo_x, hi_x = ix0, ix1
    lo_y, hi_y = iy0, iy1
    best_val = math.inf
    best_pt = (0.5 * (ix0 + ix1), 0.5 * (iy0 + iy1))
    for _ in range(4):
        n_s = 7
        sx = (hi_x - lo_x) / max(n_s - 1, 1)
        sy = (hi_y - lo_y) / max(n_s - 1, 1)
        for i in range(n_s):
            px = lo_x + i * sx
            for j in range(n_s):
                py = lo_y + j * sy
                val = max(node_signed_distance(u, px, py), node_signed_distance(v, px, py))
                if val < best_val:
                    best_val = val
                    best_pt = (px, py)
        lo_x = max(ix0, best_pt[0] - sx)
        hi_x = min(ix1, best_pt[0] + sx)
        lo_y = max(iy0, best_pt[1] - sy)
        hi_y = min(iy1, best_pt[1] + sy)
    return max(0.0, -best_val)


def _segments_properly_cross(a0: Point2D, a1: Point2D, b0: Point2D, b1: Point2D, eps: float = 1e-4) -> bool:
    """Return ``True`` when segments ``[a0, a1]`` and ``[b0, b1]`` cross transversely (excluding shared endpoints)."""
    if (
        max(a0[0], a1[0]) < min(b0[0], b1[0]) - eps
        or max(b0[0], b1[0]) < min(a0[0], a1[0]) - eps
        or max(a0[1], a1[1]) < min(b0[1], b1[1]) - eps
        or max(b0[1], b1[1]) < min(a0[1], a1[1]) - eps
    ):
        return False

    # Ignore shared endpoints.
    for pa in (a0, a1):
        for pb in (b0, b1):
            if math.hypot(pa[0] - pb[0], pa[1] - pb[1]) <= 1e-3:
                return False

    d1x, d1y = a1[0] - a0[0], a1[1] - a0[1]
    d2x, d2y = b1[0] - b0[0], b1[1] - b0[1]
    cross_denom = d1x * d2y - d1y * d2x
    if abs(cross_denom) <= 1e-8:
        return False

    dx, dy = b0[0] - a0[0], b0[1] - a0[1]
    t = (dx * d2y - dy * d2x) / cross_denom
    u = (dx * d1y - dy * d1x) / cross_denom
    return (eps < t < 1.0 - eps) and (eps < u < 1.0 - eps)


def _segment_intersects_rect(pa: Point2D, pb: Point2D, rect: BBox) -> bool:
    """Return ``True`` if segment ``[pa, pb]`` intersects closed rectangle ``(x0, y0, x1, y1)``."""
    x0, y0, x1, y1 = rect
    if x1 < x0 or y1 < y0:
        return False
    # Liang-Barsky parametric segment clipping.
    dx = pb[0] - pa[0]
    dy = pb[1] - pa[1]
    t0, t1 = 0.0, 1.0
    for p_val, q_val in ((-dx, pa[0] - x0), (dx, x1 - pa[0]), (-dy, pa[1] - y0), (dy, y1 - pa[1])):
        if abs(p_val) <= 1e-12:
            if q_val < 0.0:
                return False
        else:
            r = q_val / p_val
            if p_val < 0.0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 <= t1


def _simplify_polyline(pts: Sequence[Point2D], eps: float = 1e-4) -> list[Point2D]:
    """Remove duplicate consecutive vertices and merge collinear consecutive segments."""
    if not pts:
        return []
    dedup: list[Point2D] = [(float(pts[0][0]), float(pts[0][1]))]
    for px, py in pts[1:]:
        fpt = (float(px), float(py))
        if math.hypot(fpt[0] - dedup[-1][0], fpt[1] - dedup[-1][1]) > eps:
            dedup.append(fpt)
    if len(dedup) <= 2:
        return dedup

    out: list[Point2D] = [dedup[0]]
    for i in range(1, len(dedup) - 1):
        prev_pt = out[-1]
        cur_pt = dedup[i]
        next_pt = dedup[i + 1]
        v1x, v1y = cur_pt[0] - prev_pt[0], cur_pt[1] - prev_pt[1]
        v2x, v2y = next_pt[0] - cur_pt[0], next_pt[1] - cur_pt[1]
        n1 = math.hypot(v1x, v1y)
        n2 = math.hypot(v2x, v2y)
        if n1 > eps and n2 > eps:
            cross = abs(v1x * v2y - v1y * v2x) / (n1 * n2)
            dot = (v1x * v2x + v1y * v2y) / (n1 * n2)
            if cross <= 1e-3 and dot > 0.0:
                continue
        out.append(cur_pt)
    out.append(dedup[-1])
    return out


def _turn_side_at_end(
    pts: Sequence[Point2D],
    seg_idx: int,
    axis: int,
    end_coord: float,
    eps: float = 1e-3,
) -> int:
    """Return transverse turn sign (``-1``, ``0``, ``+1``) where ``pts[seg_idx]`` meets ``end_coord``."""
    p0 = pts[seg_idx]
    p1 = pts[seg_idx + 1]
    trans = 1 - axis
    c_trans = 0.5 * (p0[trans] + p1[trans])
    if abs(p0[axis] - end_coord) <= eps and seg_idx > 0:
        prev_pt = pts[seg_idx - 1]
        delta = prev_pt[trans] - c_trans
        return 1 if delta > eps else (-1 if delta < -eps else 0)
    if abs(p1[axis] - end_coord) <= eps and seg_idx + 2 < len(pts):
        next_pt = pts[seg_idx + 2]
        delta = next_pt[trans] - c_trans
        return 1 if delta > eps else (-1 if delta < -eps else 0)
    return 0


def count_polyline_crossings(
    pts_a: Sequence[Point2D],
    pts_b: Sequence[Point2D],
    *,
    collinear_eps: float = 1e-2,
) -> int:
    """Count geometric and forced topological shared-corridor crossings between two polylines.

    Handles both transversal intersections and un-nudged Hanan-grid candidate paths
    that share a collinear trunk segment: when two paths enter and exit a shared
    collinear span with inverted side preferences (``pref_lo == -pref_hi != 0``),
    every continuous track separation incurs at least one crossing.
    """
    sa = _simplify_polyline(pts_a)
    sb = _simplify_polyline(pts_b)
    if len(sa) < 2 or len(sb) < 2:
        return 0

    crossings = 0
    for i in range(len(sa) - 1):
        a0, a1 = sa[i], sa[i + 1]
        a_h = abs(a0[1] - a1[1]) <= collinear_eps
        a_v = abs(a0[0] - a1[0]) <= collinear_eps
        for j in range(len(sb) - 1):
            b0, b1 = sb[j], sb[j + 1]
            b_h = abs(b0[1] - b1[1]) <= collinear_eps
            b_v = abs(b0[0] - b1[0]) <= collinear_eps

            # Check shared collinear orthogonal trunk inversions (before continuous nudging).
            if (a_v and b_v and abs(0.5 * (a0[0] + a1[0]) - 0.5 * (b0[0] + b1[0])) <= collinear_eps) or (
                a_h and b_h and abs(0.5 * (a0[1] + a1[1]) - 0.5 * (b0[1] + b1[1])) <= collinear_eps
            ):
                axis = 1 if (a_v and b_v) else 0
                a_lo, a_hi = min(a0[axis], a1[axis]), max(a0[axis], a1[axis])
                b_lo, b_hi = min(b0[axis], b1[axis]), max(b0[axis], b1[axis])
                ov_lo, ov_hi = max(a_lo, b_lo), min(a_hi, b_hi)
                if ov_hi - ov_lo > collinear_eps:
                    prefs: list[int] = []
                    for end_c, is_lo in ((ov_lo, True), (ov_hi, False)):
                        a_cont = (a_lo < end_c - collinear_eps) if is_lo else (a_hi > end_c + collinear_eps)
                        b_cont = (b_lo < end_c - collinear_eps) if is_lo else (b_hi > end_c + collinear_eps)
                        s_a = _turn_side_at_end(sa, i, axis, end_c, collinear_eps)
                        s_b = _turn_side_at_end(sb, j, axis, end_c, collinear_eps)
                        pref = 0
                        if a_cont and not b_cont and s_b != 0:
                            pref = -s_b
                        elif b_cont and not a_cont and s_a != 0:
                            pref = s_a
                        elif not a_cont and not b_cont and s_a != 0 and s_b == -s_a:
                            pref = s_a
                        prefs.append(pref)
                    if prefs[0] != 0 and prefs[1] != 0 and prefs[0] == -prefs[1]:
                        crossings += 1
                continue

            if _segments_properly_cross(a0, a1, b0, b1):
                crossings += 1
    return crossings


# ---------------------------------------------------------------------------
# Snapshot Extraction & Solver-Independent Validation Entry Points
# ---------------------------------------------------------------------------
def extract_flow_geometry(flow: "Flow") -> FlowGeometrySnapshot:
    """Extract an immutable :class:`FlowGeometrySnapshot` from a finalized :class:`~svgflow.Flow`."""
    _ = flow.toSvg()
    nodes: dict[str, NodeGeometry] = {}
    for nid, raw in flow.nodes.items():
        raw_type = str(raw.get("type", "rectangle"))
        if raw_type == "paralellogram":
            raw_type = "parallelogram"
        pts = tuple((float(p[0]), float(p[1])) for p in raw.get("points", ()))
        nodes[nid] = NodeGeometry(
            id=nid,
            shape_type=raw_type,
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

    elbows: list[RoutedEdgeGeometry] = []
    for rec in flow._elbow_records:
        p = rec["params"]
        raw_lbl = p.get("label")
        if raw_lbl is None:
            lbl_text = None
        elif isinstance(raw_lbl, (list, tuple)):
            lbl_text = "\n".join(str(x) for x in raw_lbl)
        else:
            lbl_text = str(raw_lbl)
        raw_tb = rec.get("label_bbox")
        if raw_tb is None:
            raw_tb = rec.get("cached_lbl_tb")
        lbl_tb: BBox | None = None
        if raw_tb is not None:
            lbl_tb = (float(raw_tb[0]), float(raw_tb[1]), float(raw_tb[2]), float(raw_tb[3]))
        elbows.append(
            RoutedEdgeGeometry(
                idx=int(rec["idx"]),
                node1=str(rec["node1"]),
                node2=str(rec["node2"]),
                from_port=str(rec["from_port"]).upper(),
                to_port=str(rec["to_port"]).upper(),
                points=tuple((float(pt[0]), float(pt[1])) for pt in rec["points"]),
                orig_from_port=(None if rec.get("orig_from_port") is None else str(rec["orig_from_port"]).upper()),
                orig_to_port=(None if rec.get("orig_to_port") is None else str(rec["orig_to_port"]).upper()),
                has_waypoints=bool(p.get("waypoints")),
                label_text=lbl_text,
                label_bbox=lbl_tb,
            )
        )

    static_segs = tuple(
        ((float(sa[0]), float(sa[1])), (float(sb[0]), float(sb[1]))) for sa, sb in flow._static_edge_segs
    )
    static_lbls = tuple(
        (float(tb[0]), float(tb[1]), float(tb[2]), float(tb[3])) for tb in flow._static_label_boxes
    )
    return FlowGeometrySnapshot(
        width=float(flow.width),
        height=float(flow.height),
        shift_x=float(flow._left_shift_x),
        shift_y=float(flow._top_shift_y),
        nodes=nodes,
        elbow_edges=tuple(elbows),
        static_edge_segments=static_segs,
        static_label_boxes=static_lbls,
    )


def _check_port_face_side(node: NodeGeometry, port: str, pt: Point2D, tol: float = 2.25) -> bool:
    """Return ``True`` when ``pt`` lies on the declared cardinal face of ``node``."""
    if node.shape_type == "parallelogram" and len(node.points) == 4:
        p1, p2, p3, p4 = node.points
        face_map = {"E": (p1, p2), "S": (p2, p3), "W": (p3, p4), "N": (p4, p1)}
        seg = face_map.get(port)
        if seg is not None:
            return _point_to_segment_dist(pt[0], pt[1], seg[0][0], seg[0][1], seg[1][0], seg[1][1]) <= tol
    if port == "E":
        return pt[0] >= node.x - tol
    if port == "W":
        return pt[0] <= node.x + tol
    if port == "S":
        return pt[1] >= node.y - tol
    if port == "N":
        return pt[1] <= node.y + tol
    return False


def _parallel_segment_relation(
    a0: Point2D,
    a1: Point2D,
    b0: Point2D,
    b1: Point2D,
    ortho_eps: float = 1e-2,
) -> tuple[float, float] | None:
    """Return ``(transverse_distance, shared_span_length)`` for parallel orthogonal segments, else ``None``."""
    a_h = abs(a0[1] - a1[1]) <= ortho_eps
    b_h = abs(b0[1] - b1[1]) <= ortho_eps
    if a_h and b_h:
        ya = 0.5 * (a0[1] + a1[1])
        yb = 0.5 * (b0[1] + b1[1])
        ov = min(max(a0[0], a1[0]), max(b0[0], b1[0])) - max(min(a0[0], a1[0]), min(b0[0], b1[0]))
        return (abs(ya - yb), max(0.0, ov))

    a_v = abs(a0[0] - a1[0]) <= ortho_eps
    b_v = abs(b0[0] - b1[0]) <= ortho_eps
    if a_v and b_v:
        xa = 0.5 * (a0[0] + a1[0])
        xb = 0.5 * (b0[0] + b1[0])
        ov = min(max(a0[1], a1[1]), max(b0[1], b1[1])) - max(min(a0[1], a1[1]), min(b0[1], b1[1]))
        return (abs(xa - xb), max(0.0, ov))
    return None


def validate_flow(
    target: "Flow | FlowGeometrySnapshot",
    *,
    name: str = "flow",
    thresholds: ValidationThresholds | None = None,
) -> FlowValidationReport:
    """Validate all hard geometric constraints and compute aesthetic metrics for ``target``.

    Parameters
    ----------
    target:
        Either a :class:`~svgflow.Flow` diagram or a standalone :class:`FlowGeometrySnapshot`.
    name:
        Human-readable identifier included in formatted error messages and scoreboard dicts.
    thresholds:
        Optional custom :class:`ValidationThresholds`; defaults to standard SvgFlow tolerances.
    """
    cfg = ValidationThresholds() if thresholds is None else thresholds
    snap = target if isinstance(target, FlowGeometrySnapshot) else extract_flow_geometry(target)
    violations: list[FlowViolation] = []

    W, H = snap.width, snap.height
    dx, dy = snap.shift_x, snap.shift_y
    nids = list(snap.nodes.keys())

    # 1. Node bounds & node-node overlap checks
    for i, uid in enumerate(nids):
        nu = snap.nodes[uid]
        ux0, uy0, ux1, uy1 = nu.bbox
        if (
            ux0 + dx < -cfg.canvas_clip_tol
            or uy0 + dy < -cfg.canvas_clip_tol
            or ux1 + dx > W + cfg.canvas_clip_tol
            or uy1 + dy > H + cfg.canvas_clip_tol
        ):
            violations.append(
                FlowViolation(
                    kind="canvas_clipping",
                    severity="error",
                    message=(
                        f"Node {uid!r} clipped by canvas ({W:.1f}x{H:.1f}): "
                        f"shifted=({ux0 + dx:.1f}, {uy0 + dy:.1f}, {ux1 + dx:.1f}, {uy1 + dy:.1f})"
                    ),
                    nodes=(uid,),
                )
            )
        for vid in nids[i + 1 :]:
            nv = snap.nodes[vid]
            if _rect_overlap_area(nu.bbox, nv.bbox) > cfg.node_overlap_tol:
                pen = _convex_nodes_penetration(nu, nv)
                if pen > cfg.node_overlap_tol:
                    violations.append(
                        FlowViolation(
                            kind="node_overlap",
                            severity="error",
                            message=f"Nodes {uid!r} and {vid!r} overlap (penetration {pen:.2f} px)",
                            nodes=(uid, vid),
                            value=pen,
                        )
                    )

    # 2. Per-edge validity, port attachments, obstacle clearance & aesthetic tallies
    all_elbow_segs: list[tuple[int, str, str, Point2D, Point2D]] = []
    elbow_label_boxes: list[tuple[int, str, BBox]] = []
    face_attachments: dict[tuple[str, str], list[tuple[int, Point2D, bool]]] = {}

    total_bends = 0
    max_bends = 0
    straight_edges = 0
    total_length = 0.0
    total_port_disp = 0.0
    max_port_disp = 0.0
    total_label_disp = 0.0
    num_labeled = 0
    min_obs_clearance = math.inf

    for edge in snap.elbow_edges:
        idx = edge.idx
        u, v = edge.node1, edge.node2
        fp, tp = edge.from_port, edge.to_port
        pts = edge.points

        # Explicit user-specified port checks
        if edge.orig_from_port is not None and edge.orig_from_port != fp:
            violations.append(
                FlowViolation(
                    kind="user_port_violation",
                    severity="error",
                    message=f"Elbow #{idx} ({u}->{v}) changed explicit from_port {edge.orig_from_port!r} to {fp!r}",
                    edge_idx=idx,
                    nodes=(u, v),
                )
            )
        if edge.orig_to_port is not None and edge.orig_to_port != tp:
            violations.append(
                FlowViolation(
                    kind="user_port_violation",
                    severity="error",
                    message=f"Elbow #{idx} ({u}->{v}) changed explicit to_port {edge.orig_to_port!r} to {tp!r}",
                    edge_idx=idx,
                    nodes=(u, v),
                )
            )

        if len(pts) < 2:
            violations.append(
                FlowViolation(
                    kind="non_orthogonal_segment",
                    severity="error",
                    message=f"Elbow #{idx} ({u}->{v}) has fewer than 2 points ({len(pts)})",
                    edge_idx=idx,
                    nodes=(u, v),
                )
            )
            continue

        # Canvas bounds for polyline points
        for pt_i, (px, py) in enumerate(pts):
            if (
                px + dx < -cfg.canvas_clip_tol
                or py + dy < -cfg.canvas_clip_tol
                or px + dx > W + cfg.canvas_clip_tol
                or py + dy > H + cfg.canvas_clip_tol
            ):
                violations.append(
                    FlowViolation(
                        kind="canvas_clipping",
                        severity="error",
                        message=(
                            f"Elbow #{idx} ({u}->{v}) point[{pt_i}]="
                            f"({px + dx:.1f}, {py + dy:.1f}) outside canvas ({W:.1f}x{H:.1f})"
                        ),
                        edge_idx=idx,
                        nodes=(u, v),
                    )
                )

        # Port attachment perimeter & direction checks
        for end_nid, port, pt_end, is_src in ((u, fp, pts[0], True), (v, tp, pts[-1], False)):
            face_attachments.setdefault((end_nid, port), []).append((idx, pt_end, edge.has_waypoints))
            node_obj = snap.nodes.get(end_nid)
            if node_obj is not None:
                p_sdf = abs(node_signed_distance(node_obj, pt_end[0], pt_end[1]))
                side_ok = _check_port_face_side(node_obj, port, pt_end, tol=cfg.port_attach_tol)
                if p_sdf > cfg.port_attach_tol or not side_ok:
                    role = "source" if is_src else "target"
                    violations.append(
                        FlowViolation(
                            kind="invalid_port_attachment",
                            severity="error",
                            message=(
                                f"Elbow #{idx} ({u}->{v}) {role} point ({pt_end[0]:.1f}, {pt_end[1]:.1f}) "
                                f"detached from {end_nid}:{port} perimeter (dist={p_sdf:.2f} px)"
                            ),
                            edge_idx=idx,
                            nodes=(end_nid,),
                            value=p_sdf,
                        )
                    )
                disp = abs(pt_end[1] - node_obj.y) if port in ("E", "W") else abs(pt_end[0] - node_obj.x)
                total_port_disp += disp
                if disp > max_port_disp:
                    max_port_disp = disp

        d1 = _PORT_DIRS.get(fp, (1.0, 0.0))
        v_out = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
        if v_out[0] * d1[0] + v_out[1] * d1[1] < -1e-4:
            violations.append(
                FlowViolation(
                    kind="port_stub_reversal",
                    severity="error",
                    message=f"Elbow #{idx} ({u}:{fp}->{v}:{tp}) reverses backward into source port {fp}",
                    edge_idx=idx,
                    nodes=(u, v),
                )
            )

        d2 = _PORT_DIRS.get(tp, (-1.0, 0.0))
        v_in = (pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1])
        if v_in[0] * d2[0] + v_in[1] * d2[1] > 1e-4:
            violations.append(
                FlowViolation(
                    kind="port_stub_reversal",
                    severity="error",
                    message=f"Elbow #{idx} ({u}:{fp}->{v}:{tp}) enters target port {tp} from wrong side",
                    edge_idx=idx,
                    nodes=(u, v),
                )
            )

        # Segment orthogonality, length, bends, self-intersections, and obstacle checks
        edge_len = 0.0
        for s_i, (pa, pb) in enumerate(zip(pts[:-1], pts[1:])):
            seg_dx = abs(pb[0] - pa[0])
            seg_dy = abs(pb[1] - pa[1])
            seg_len = math.hypot(seg_dx, seg_dy)
            edge_len += seg_len
            all_elbow_segs.append((idx, u, v, pa, pb))

            if not edge.has_waypoints and min(seg_dx, seg_dy) > cfg.orthogonality_tol:
                violations.append(
                    FlowViolation(
                        kind="non_orthogonal_segment",
                        severity="error",
                        message=(
                            f"Elbow #{idx} ({u}->{v}) seg[{s_i}] is non-orthogonal "
                            f"(dx={seg_dx:.3f}, dy={seg_dy:.3f})"
                        ),
                        edge_idx=idx,
                        nodes=(u, v),
                    )
                )

            # Consecutive 180-degree fold-back check
            if s_i + 1 < len(pts) - 1:
                pc = pts[s_i + 2]
                v1x, v1y = pb[0] - pa[0], pb[1] - pa[1]
                v2x, v2y = pc[0] - pb[0], pc[1] - pb[1]
                n1, n2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
                if n1 > 1e-4 and n2 > 1e-4 and (v1x * v2x + v1y * v2y) / (n1 * n2) < -0.99:
                    violations.append(
                        FlowViolation(
                            kind="self_intersection",
                            severity="error",
                            message=f"Elbow #{idx} ({u}->{v}) folds back 180 degrees at vertex {s_i + 1}",
                            edge_idx=idx,
                            nodes=(u, v),
                        )
                    )

            # Non-adjacent self-intersection check
            for s_j in range(s_i + 2, len(pts) - 1):
                qa, qb = pts[s_j], pts[s_j + 1]
                par = _parallel_segment_relation(pa, pb, qa, qb, cfg.orthogonality_tol)
                if _segments_properly_cross(pa, pb, qa, qb) or (par is not None and par[0] <= 0.5 and par[1] > 0.5):
                    violations.append(
                        FlowViolation(
                            kind="self_intersection",
                            severity="error",
                            message=f"Elbow #{idx} ({u}->{v}) self-intersects between seg[{s_i}] and seg[{s_j}]",
                            edge_idx=idx,
                            nodes=(u, v),
                        )
                    )

            # Exact convex shape obstacle collision & clearance checks
            for nid, node_obj in snap.nodes.items():
                if nid not in (u, v):
                    d_obs = segment_to_node_distance(pa, pb, node_obj)
                    if d_obs < min_obs_clearance:
                        min_obs_clearance = d_obs
                    if d_obs < -cfg.node_penetration_tol:
                        violations.append(
                            FlowViolation(
                                kind="node_edge_collision",
                                severity="error",
                                message=(
                                    f"Elbow #{idx} ({u}->{v}) seg[{s_i}] cuts through obstacle {nid!r} "
                                    f"(penetration {-d_obs:.2f} px)"
                                ),
                                edge_idx=idx,
                                nodes=(u, v, nid),
                                value=-d_obs,
                            )
                        )
                    elif d_obs < cfg.min_obstacle_clearance:
                        violations.append(
                            FlowViolation(
                                kind="obstacle_clearance",
                                severity="warning",
                                message=(
                                    f"Elbow #{idx} ({u}->{v}) seg[{s_i}] passes within {d_obs:.2f} px "
                                    f"of obstacle {nid!r}"
                                ),
                                edge_idx=idx,
                                nodes=(u, v, nid),
                                value=d_obs,
                            )
                        )
                elif nid == u and s_i > 0:
                    d_src = segment_to_node_distance(pa, pb, node_obj)
                    if d_src < -cfg.endpoint_reentry_tol:
                        violations.append(
                            FlowViolation(
                                kind="node_edge_collision",
                                severity="error",
                                message=f"Elbow #{idx} ({u}->{v}) seg[{s_i}] cuts back through source {u!r}",
                                edge_idx=idx,
                                nodes=(u, v),
                                value=-d_src,
                            )
                        )
                elif nid == v and s_i < len(pts) - 2:
                    d_dst = segment_to_node_distance(pa, pb, node_obj)
                    if d_dst < -cfg.endpoint_reentry_tol:
                        violations.append(
                            FlowViolation(
                                kind="node_edge_collision",
                                severity="error",
                                message=f"Elbow #{idx} ({u}->{v}) seg[{s_i}] cuts through target {v!r}",
                                edge_idx=idx,
                                nodes=(u, v),
                                value=-d_dst,
                            )
                        )

        simp_pts = _simplify_polyline(pts)
        bends = max(0, len(simp_pts) - 2)
        total_bends += bends
        if bends > max_bends:
            max_bends = bends
        if bends == 0:
            straight_edges += 1
        total_length += edge_len

        if edge.label_bbox is not None:
            num_labeled += 1
            tb = edge.label_bbox
            elbow_label_boxes.append((idx, f"{u}->{v} ({edge.label_text!r})", tb))
            if (
                tb[0] + dx < -cfg.label_clip_tol
                or tb[1] + dy < -cfg.label_clip_tol
                or tb[2] + dx > W + cfg.label_clip_tol
                or tb[3] + dy > H + cfg.label_clip_tol
            ):
                violations.append(
                    FlowViolation(
                        kind="canvas_clipping",
                        severity="error",
                        message=(
                            f"Label on {u}->{v} clipped by canvas ({W:.1f}x{H:.1f}): "
                            f"({tb[0] + dx:.1f}, {tb[1] + dy:.1f}, {tb[2] + dx:.1f}, {tb[3] + dy:.1f})"
                        ),
                        edge_idx=idx,
                        nodes=(u, v),
                    )
                )
            lcx = 0.5 * (tb[0] + tb[2])
            lcy = 0.5 * (tb[1] + tb[3])
            lbl_d = min(
                _point_to_segment_dist(lcx, lcy, pa[0], pa[1], pb[0], pb[1]) for pa, pb in zip(pts[:-1], pts[1:])
            )
            total_label_disp += lbl_d

    # 3. Port separation on shared faces
    for (nid, port), att_list in face_attachments.items():
        if len(att_list) < 2:
            continue
        node_obj = snap.nodes.get(nid)
        if node_obj is not None and min(node_obj.w, node_obj.h) < 12.0:
            continue
        for i in range(len(att_list)):
            idx_a, pt_a, wp_a = att_list[i]
            for j in range(i + 1, len(att_list)):
                idx_b, pt_b, wp_b = att_list[j]
                if wp_a or wp_b:
                    continue
                d_port = math.hypot(pt_a[0] - pt_b[0], pt_a[1] - pt_b[1])
                if d_port < cfg.stacked_port_tol:
                    violations.append(
                        FlowViolation(
                            kind="port_crowding",
                            severity="error",
                            message=(
                                f"Stacked port attachments ({d_port:.2f} px) on {nid}:{port} "
                                f"between edges #{idx_a} and #{idx_b}"
                            ),
                            nodes=(nid,),
                            value=d_port,
                        )
                    )
                elif d_port < cfg.min_port_sep:
                    violations.append(
                        FlowViolation(
                            kind="port_crowding",
                            severity="warning",
                            message=(
                                f"Tight port separation ({d_port:.2f} px) on {nid}:{port} "
                                f"between edges #{idx_a} and #{idx_b}"
                            ),
                            nodes=(nid,),
                            value=d_port,
                        )
                    )

    # 4. Pairwise parallel segment separation & collinear overlaps
    min_parallel_sep = math.inf
    for i in range(len(all_elbow_segs)):
        idx_a, ua, va, pa0, pa1 = all_elbow_segs[i]
        for j in range(i + 1, len(all_elbow_segs)):
            idx_b, ub, vb, pb0, pb1 = all_elbow_segs[j]
            if idx_a == idx_b:
                continue
            rel = _parallel_segment_relation(pa0, pa1, pb0, pb1, cfg.orthogonality_tol)
            if rel is None:
                continue
            d_trans, ov_len = rel
            if ov_len <= cfg.max_collinear_overlap:
                continue
            if d_trans < min_parallel_sep:
                min_parallel_sep = d_trans
            if d_trans <= cfg.collinear_tol:
                violations.append(
                    FlowViolation(
                        kind="collinear_overlap",
                        severity="error",
                        message=(
                            f"Collinear trunk overlap ({ov_len:.1f} px within {d_trans:.2f} px) "
                            f"between #{idx_a} ({ua}->{va}) and #{idx_b} ({ub}->{vb})"
                        ),
                        value=ov_len,
                    )
                )
            elif d_trans < cfg.min_parallel_sep:
                violations.append(
                    FlowViolation(
                        kind="parallel_separation",
                        severity="warning",
                        message=(
                            f"Narrow parallel separation ({d_trans:.2f} px over {ov_len:.1f} px) "
                            f"between #{idx_a} ({ua}->{va}) and #{idx_b} ({ub}->{vb})"
                        ),
                        value=d_trans,
                    )
                )

    # 5. Pairwise edge crossings (elbow-elbow topological + elbow-static geometric)
    edge_crossings = 0
    elbows = snap.elbow_edges
    for i in range(len(elbows)):
        pts_i = elbows[i].points
        for j in range(i + 1, len(elbows)):
            edge_crossings += count_polyline_crossings(pts_i, elbows[j].points)
        for sa, sb in snap.static_edge_segments:
            for pa, pb in zip(pts_i[:-1], pts_i[1:]):
                if _segments_properly_cross(pa, pb, sa, sb):
                    edge_crossings += 1

    # 6. Label-node, label-label, and label-other-edge collisions
    all_labels: list[tuple[int, str, BBox]] = [
        (-1, f"static#{k}", stb) for k, stb in enumerate(snap.static_label_boxes)
    ] + elbow_label_boxes

    label_other_edge_overlaps = 0
    lbl_edge_sev: Severity = "error" if cfg.label_edge_as_error else "warning"

    for i, (owner_a, desc_a, tb_a) in enumerate(all_labels):
        for nid, node_obj in snap.nodes.items():
            ov_n = _rect_node_interior_overlap_area(tb_a, node_obj, cfg.label_node_inset)
            if ov_n > cfg.max_label_node_overlap_area:
                violations.append(
                    FlowViolation(
                        kind="label_node_collision",
                        severity="error",
                        message=f"Edge label {desc_a} overlaps node {nid!r} interior by {ov_n:.1f} px^2",
                        edge_idx=(None if owner_a < 0 else owner_a),
                        nodes=(nid,),
                        value=ov_n,
                    )
                )
        for owner_b, desc_b, tb_b in all_labels[i + 1 :]:
            ov_l = _rect_overlap_area(tb_a, tb_b)
            if ov_l > cfg.max_label_label_overlap_area:
                violations.append(
                    FlowViolation(
                        kind="label_label_collision",
                        severity="error",
                        message=f"Edge labels {desc_a} and {desc_b} overlap by {ov_l:.1f} px^2",
                        edge_idx=(None if owner_a < 0 else owner_a),
                        value=ov_l,
                    )
                )

        if owner_a >= 0:
            inset_tb = (
                tb_a[0] + cfg.label_edge_inset,
                tb_a[1] + cfg.label_edge_inset,
                tb_a[2] - cfg.label_edge_inset,
                tb_a[3] - cfg.label_edge_inset,
            )
            if inset_tb[2] > inset_tb[0] and inset_tb[3] > inset_tb[1]:
                pierced_by: set[int] = set()
                for idx_s, _, _, pa, pb in all_elbow_segs:
                    if idx_s != owner_a and idx_s not in pierced_by and _segment_intersects_rect(pa, pb, inset_tb):
                        pierced_by.add(idx_s)
                for k_st, (sa, sb) in enumerate(snap.static_edge_segments):
                    st_id = -(k_st + 2)
                    if st_id not in pierced_by and _segment_intersects_rect(sa, sb, inset_tb):
                        pierced_by.add(st_id)
                if pierced_by:
                    label_other_edge_overlaps += len(pierced_by)
                    violations.append(
                        FlowViolation(
                            kind="label_edge_collision",
                            severity=lbl_edge_sev,
                            message=f"Edge label {desc_a} intersected by {len(pierced_by)} non-owning edge(s)",
                            edge_idx=owner_a,
                            value=float(len(pierced_by)),
                        )
                    )

    metrics = FlowAestheticMetrics(
        num_nodes=len(snap.nodes),
        num_elbow_edges=len(snap.elbow_edges),
        num_labeled_edges=num_labeled + len(snap.static_label_boxes),
        edge_crossings=edge_crossings,
        total_bends=total_bends,
        max_bends_per_edge=max_bends,
        straight_edges=straight_edges,
        total_edge_length=total_length,
        canvas_width=W,
        canvas_height=H,
        canvas_area=W * H,
        total_port_displacement=total_port_disp,
        max_port_displacement=max_port_disp,
        total_label_displacement=total_label_disp,
        min_obstacle_clearance=min_obs_clearance,
        min_parallel_separation=min_parallel_sep,
        label_other_edge_overlaps=label_other_edge_overlaps,
    )
    return FlowValidationReport(name=name, violations=tuple(violations), metrics=metrics)


def summarize_scoreboard(reports: Sequence[FlowValidationReport]) -> dict[str, Any]:
    """Aggregate multiple :class:`FlowValidationReport` instances into a suite scoreboard."""
    n = len(reports)
    valid_count = sum(1 for r in reports if r.is_valid)
    finite_clear = [r.metrics.min_obstacle_clearance for r in reports if math.isfinite(r.metrics.min_obstacle_clearance)]
    finite_psep = [r.metrics.min_parallel_separation for r in reports if math.isfinite(r.metrics.min_parallel_separation)]
    return {
        "diagrams": n,
        "valid_diagrams": valid_count,
        "total_errors": sum(len(r.errors) for r in reports),
        "total_warnings": sum(len(r.warnings) for r in reports),
        "total_nodes": sum(r.metrics.num_nodes for r in reports),
        "total_elbow_edges": sum(r.metrics.num_elbow_edges for r in reports),
        "total_crossings": sum(r.metrics.edge_crossings for r in reports),
        "total_bends": sum(r.metrics.total_bends for r in reports),
        "total_straight_edges": sum(r.metrics.straight_edges for r in reports),
        "total_edge_length_px": round(sum(r.metrics.total_edge_length for r in reports), 2),
        "total_canvas_area_px2": round(sum(r.metrics.canvas_area for r in reports), 1),
        "total_port_displacement_px": round(sum(r.metrics.total_port_displacement for r in reports), 2),
        "total_label_displacement_px": round(sum(r.metrics.total_label_displacement for r in reports), 2),
        "total_label_edge_overlaps": sum(r.metrics.label_other_edge_overlaps for r in reports),
        "worst_obstacle_clearance_px": (None if not finite_clear else round(min(finite_clear), 2)),
        "worst_parallel_separation_px": (None if not finite_psep else round(min(finite_psep), 2)),
    }
