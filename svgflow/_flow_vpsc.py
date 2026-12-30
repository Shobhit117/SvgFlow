"""VPSC (quadratic-programming) elbow router for :class:`~svgflow.flow.Flow`.

Discrete decisions (which faces an edge uses, which way it detours around an obstacle) stay with
the port chooser and Hanan-grid Dijkstra search. VPSC (:mod:`svgflow.vpsc`) chooses all continuous
coordinates with exact constrained optimization (the previous heuristic router is preserved, commented
out, in ``_flow_legacy_router.py``):

1. **Port attachment** - every elbow endpoint's transverse coordinate on its node face is a
   variable bounded to the corner-safe wall, kept at least ``PORT_MIN_SEP`` px from its
   neighbours on the same face, and pulled toward its natural slot by a spring whose stiffness
   is ``1 / half_wall**2`` (small faces are stiff, tall faces yield; spread slots on shared
   faces are 1000x softer than a lone endpoint's face center). Edges between opposing
   faces whose walls overlap share a single variable, so they become exactly straight 2-point
   arrows whenever the geometry allows; if the shared system is infeasible or the straight
   chord is blocked, the narrowest candidate is released and the problem is re-solved.
2. **Corridor nudging** - interior (non-port) segments of every routed polyline are separated
   from all parallel overlapping segments by a hard minimum spacing, bounded by node clearance
   and by their neighbouring bends (so legs never flip), in one X and one Y quadratic program.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .vpsc import VpscInfeasibleError, solve_vpsc

if TYPE_CHECKING:
    from ._palettes import Point
    from .flow import Flow

PORT_MIN_SEP = 10.5
MIN_LEG = 6.0
_OPPOSITE = {"E": "W", "W": "E", "N": "S", "S": "N"}
_DIRS = {"E": (1, 0), "S": (0, 1), "W": (-1, 0), "N": (0, -1)}


def route_all_elbows(flow: Flow) -> None:
    """Route every elbow record of ``flow`` using VPSC port placement and corridor nudging."""
    slot_map = flow._computePortSlots()
    attach, straight = _solve_port_attachments(flow, slot_map)
    running: list[tuple[Point, Point]] = list(flow._static_edge_segs)
    for rec in flow._elbow_records:
        idx = int(rec["idx"])
        fs = slot_map.get((idx, "from"), (0, 1))
        ts = slot_map.get((idx, "to"), (0, 1))
        rec["from_slot"], rec["to_slot"] = fs, ts
        params = rec["params"]
        if (idx, "from") not in attach:
            raw = list(rec.get("_vpsc_raw") or []) if rec["points"] else []
            if not raw:
                raw = flow._computeElbowPoints(rec, fs, ts, running)
        else:
            p1, p2 = attach[(idx, "from")], attach[(idx, "to")]
            key = (
                round(p1[0], 4), round(p1[1], 4), round(p2[0], 4), round(p2[1], 4),
                rec["from_port"], rec["to_port"], idx in straight,
            )
            if rec["points"] and rec.get("_vpsc_key") == key and rec.get("_vpsc_raw"):
                raw = list(rec["_vpsc_raw"])
            elif idx in straight:
                raw = [p1, p2]
            else:
                raw = flow._routeWithObstacles(
                    rec["node1"], p1, rec["from_port"], rec["node2"], p2, rec["to_port"], params["stub"], running
                )
            rec["_vpsc_key"] = key
        rec["_vpsc_raw"] = [(float(x), float(y)) for x, y in raw]
        running.extend(zip(raw[:-1], raw[1:]))

    final = _nudge_corridors(flow)
    for rec in flow._elbow_records:
        pts = final[int(rec["idx"])]
        rec["points"][:] = pts
        rec["segments"] = list(zip(pts[:-1], pts[1:])) if len(pts) >= 2 else []


# --------------------------------------------------------------------------- #
# 1. Port attachment
# --------------------------------------------------------------------------- #


def _endpoint_spec(flow: Flow, nid: str, port: str, s_idx: int, s_cnt: int) -> tuple[float, float, float, float]:
    """Return ``(desired_t, wall_lo, wall_hi, weight)`` for one endpoint slot on face ``(nid, port)``.

    A lone endpoint wants its face center (firm preference); evenly spread slots on a shared face are
    placeholders, so they get a 1000x softer spring. Stiffness scales with ``1 / half_wall**2``.
    """
    ax = 1 if port in ("E", "W") else 0
    t_slot = float(flow._portPointWithSlot(nid, port, s_idx, s_cnt)[ax])
    lo, hi = flow._portWallRange(nid, port, s_cnt, t_slot)
    half = max(4.0, 0.5 * (hi - lo))
    stiff = 1.0 if s_cnt <= 1 else 1e-3
    return t_slot, lo, hi, stiff / (half * half)


def _slot_voronoi_bounds(
    flow: Flow, nid: str, port: str, s_idx: int, s_cnt: int
) -> tuple[float, float, float, float]:
    """Return ``(desired_t, lo, hi, weight)`` clamped against adjacent slots on shared faces."""
    t_slot, lo, hi, w = _endpoint_spec(flow, nid, port, s_idx, s_cnt)
    if s_cnt > 1 and hi > lo:
        ax = 1 if port in ("E", "W") else 0
        sep = min(PORT_MIN_SEP, (hi - lo) / (s_cnt - 1))
        if s_idx > 0:
            t_prev = float(flow._portPointWithSlot(nid, port, s_idx - 1, s_cnt)[ax])
            lo = max(lo, min(t_slot, 0.5 * (t_prev + t_slot) + 0.5 * sep))
        if s_idx < s_cnt - 1:
            t_next = float(flow._portPointWithSlot(nid, port, s_idx + 1, s_cnt)[ax])
            hi = min(hi, max(t_slot, 0.5 * (t_slot + t_next) - 0.5 * sep))
    return t_slot, lo, hi, w


def straight_chord(
    flow: Flow,
    node1: str, fp: str, from_slot: tuple[int, int],
    node2: str, tp: str, to_slot: tuple[int, int],
    stub: float,
    prior_segs: Any = (),
) -> list[Point] | None:
    """Return a straight 2-point arrow between opposing faces, or ``None`` if their slot ranges do not overlap.

    This is the single-edge probe used during port selection: each endpoint is bounded to its
    corner-safe wall and kept in topological order with adjacent slots on shared faces.
    """
    if node1 == node2 or _OPPOSITE[fp] != tp:
        return None
    t1, lo1, hi1, w1 = _slot_voronoi_bounds(flow, node1, fp, *from_slot)
    t2, lo2, hi2, w2 = _slot_voronoi_bounds(flow, node2, tp, *to_slot)
    lo, hi = max(lo1, lo2), min(hi1, hi2)
    if lo > hi + 1e-6:
        return None
    t = min(max((w1 * t1 + w2 * t2) / (w1 + w2), lo), hi)
    q1 = flow._portPointAtTransverse(node1, fp, t)
    q2 = flow._portPointAtTransverse(node2, tp, t)
    ax = 1 if fp in ("E", "W") else 0
    if abs(float(q1[ax]) - float(q2[ax])) > 1e-4:
        return None
    main = 0 if fp in ("E", "W") else 1
    if (float(q2[main]) - float(q1[main])) * _DIRS[fp][main] <= 4.0:
        return None
    clearance = max(8.0, 0.45 * max(8.0, float(stub)))
    if flow._routeHitsObstacles([q1, q2], node1, node2, clearance, prior_segs):
        return None
    return [q1, q2]


def _solve_port_attachments(
    flow: Flow, slot_map: dict[tuple[int, str], tuple[int, int]]
) -> tuple[dict[tuple[int, str], Point], set[int]]:
    """Return ``(attachment point per (edge, side), set of edges routed as straight 2-point arrows)``."""
    info: dict[tuple[int, str], dict[str, Any]] = {}
    faces: dict[tuple[str, str], list[tuple[int, int, str]]] = {}
    cands: dict[int, float] = {}
    for rec in flow._elbow_records:
        if rec["params"]["waypoints"] or not rec.get("auto_ports", False):
            continue
        idx = int(rec["idx"])
        for side, nid, port in (("from", rec["node1"], rec["from_port"]), ("to", rec["node2"], rec["to_port"])):
            s_idx, s_cnt = slot_map.get((idx, side), (0, 1))
            ax = 1 if port in ("E", "W") else 0
            t_slot, lo, hi, w = _endpoint_spec(flow, nid, port, s_idx, s_cnt)
            info[(idx, side)] = {
                "node": nid, "port": port, "ax": ax, "t": t_slot, "lo": lo, "hi": hi,
                "w": w, "stub": float(rec["params"]["stub"]),
            }
            faces.setdefault((nid, port), []).append((s_idx, idx, side))
        a, b = info[(idx, "from")], info[(idx, "to")]
        if _OPPOSITE[a["port"]] == b["port"] and rec["node1"] != rec["node2"]:
            main = 1 - a["ax"]
            d = _DIRS[a["port"]][main]
            fwd = (float(flow.getPort(b["node"], b["port"])[main]) - float(flow.getPort(a["node"], a["port"])[main])) * d
            ov = min(a["hi"], b["hi"]) - max(a["lo"], b["lo"])
            if fwd > 4.0 and ov >= 0.0:
                cands[idx] = ov

    shared = set(cands)
    t_vals: dict[tuple[int, str], float] | None = None
    while True:
        try:
            t_vals = _solve_slot_problem(info, faces, shared)
        except VpscInfeasibleError:
            if not shared:
                t_vals = None
                break
            shared.discard(min(shared, key=lambda i: (cands[i], i)))
            continue
        blocked = {i for i in shared if not _straight_clear(flow, info, i, t_vals)}
        if not blocked:
            break
        shared -= blocked

    attach: dict[tuple[int, str], Point] = {}
    for key, inf in info.items():
        if t_vals is None:
            idx, side = key
            attach[key] = flow._portPointWithSlot(inf["node"], inf["port"], *slot_map.get((idx, side), (0, 1)))
        else:
            attach[key] = flow._portPointAtTransverse(inf["node"], inf["port"], t_vals[key])
    return attach, (shared if t_vals is not None else set())


def _solve_slot_problem(
    info: dict[tuple[int, str], dict[str, Any]],
    faces: dict[tuple[str, str], list[tuple[int, int, str]]],
    shared: set[int],
) -> dict[tuple[int, str], float]:
    """Solve the joint slot-placement QP (both axes at once; they share no constraints)."""
    var_of: dict[tuple[int, str], int] = {}
    desired: list[float] = []
    weights: list[float] = []
    lower: list[float] = []
    upper: list[float] = []
    for key, inf in info.items():
        idx, side = key
        if key in var_of:
            continue
        if idx in shared:
            a, b = info[(idx, "from")], info[(idx, "to")]
            w = a["w"] + b["w"]
            var_of[(idx, "from")] = var_of[(idx, "to")] = len(desired)
            desired.append((a["w"] * a["t"] + b["w"] * b["t"]) / w)
            weights.append(w)
            lower.append(max(a["lo"], b["lo"]))
            upper.append(min(a["hi"], b["hi"]))
        else:
            var_of[key] = len(desired)
            desired.append(inf["t"])
            weights.append(inf["w"])
            lower.append(inf["lo"])
            upper.append(inf["hi"])
    constraints: list[tuple[int, int, float]] = []
    for entries in faces.values():
        if len(entries) < 2:
            continue
        entries = sorted(entries)
        first = info[(entries[0][1], entries[0][2])]
        width = first["hi"] - first["lo"]
        sep = min(PORT_MIN_SEP, width / (len(entries) - 1))
        for (_, ia, sa), (_, ib, sb) in zip(entries[:-1], entries[1:]):
            constraints.append((var_of[(ia, sa)], var_of[(ib, sb)], sep))
    res = solve_vpsc(desired, weights, constraints, lower=lower, upper=upper)
    return {key: float(res.positions[v]) for key, v in var_of.items()}


def _straight_clear(flow: Flow, info: dict[tuple[int, str], dict[str, Any]], idx: int, t_vals: dict[tuple[int, str], float]) -> bool:
    """Return whether the straight chord of shared edge ``idx`` points forward and avoids all obstacles."""
    a, b = info[(idx, "from")], info[(idx, "to")]
    q1 = flow._portPointAtTransverse(a["node"], a["port"], t_vals[(idx, "from")])
    q2 = flow._portPointAtTransverse(b["node"], b["port"], t_vals[(idx, "to")])
    if abs(float(q1[a["ax"]]) - float(q2[a["ax"]])) > 1e-4:
        return False
    main = 1 - a["ax"]
    if (float(q2[main]) - float(q1[main])) * _DIRS[a["port"]][main] <= 4.0:
        return False
    clearance = max(8.0, 0.45 * max(8.0, a["stub"]))
    return not flow._routeHitsObstacles([q1, q2], a["node"], b["node"], clearance, ())


def extract_port_slot_iis(
    flow: Flow,
    slot_map: dict[tuple[int, str], tuple[int, int]],
    desired_straight: set[int],
) -> set[int] | None:
    """Check whether ``desired_straight`` chords are jointly slot-feasible; return conflicting IIS edges if not."""
    if not desired_straight:
        return None
    info: dict[tuple[int, str], dict[str, Any]] = {}
    faces: dict[tuple[str, str], list[tuple[int, int, str]]] = {}
    for rec in flow._elbow_records:
        if rec["params"]["waypoints"] or not rec.get("auto_ports", False):
            continue
        idx = int(rec["idx"])
        for side, nid, port in (("from", rec["node1"], rec["from_port"]), ("to", rec["node2"], rec["to_port"])):
            s_idx, s_cnt = slot_map.get((idx, side), (0, 1))
            ax = 1 if port in ("E", "W") else 0
            t_slot, lo, hi, w = _endpoint_spec(flow, nid, port, s_idx, s_cnt)
            info[(idx, side)] = {
                "node": nid, "port": port, "ax": ax, "t": t_slot, "lo": lo, "hi": hi,
                "w": w, "stub": float(rec["params"]["stub"]),
            }
            faces.setdefault((nid, port), []).append((s_idx, idx, side))

    eff_shared = {i for i in desired_straight if (i, "from") in info and (i, "to") in info}
    if not eff_shared:
        return None

    var_of: dict[tuple[int, str], int] = {}
    var_edge: list[int] = []
    desired: list[float] = []
    weights: list[float] = []
    lower: list[float] = []
    upper: list[float] = []
    for key, inf in info.items():
        idx, _ = key
        if key in var_of:
            continue
        if idx in eff_shared:
            a, b = info[(idx, "from")], info[(idx, "to")]
            w = a["w"] + b["w"]
            var_of[(idx, "from")] = var_of[(idx, "to")] = len(desired)
            var_edge.append(idx)
            desired.append((a["w"] * a["t"] + b["w"] * b["t"]) / w)
            weights.append(w)
            lower.append(max(a["lo"], b["lo"]))
            upper.append(min(a["hi"], b["hi"]))
        else:
            var_of[key] = len(desired)
            var_edge.append(idx)
            desired.append(inf["t"])
            weights.append(inf["w"])
            lower.append(inf["lo"])
            upper.append(inf["hi"])

    constraints: list[tuple[int, int, float]] = []
    con_edges: list[tuple[int, int]] = []
    for entries in faces.values():
        if len(entries) < 2:
            continue
        entries = sorted(entries)
        first = info[(entries[0][1], entries[0][2])]
        width = first["hi"] - first["lo"]
        sep = min(PORT_MIN_SEP, width / (len(entries) - 1))
        for (_, ia, sa), (_, ib, sb) in zip(entries[:-1], entries[1:]):
            constraints.append((var_of[(ia, sa)], var_of[(ib, sb)], sep))
            con_edges.append((ia, ib))

    try:
        res = solve_vpsc(desired, weights, constraints, lower=lower, upper=upper)
    except VpscInfeasibleError as err:
        iis_e: set[int] = set()
        for c_id in err.iis_constraints:
            if 0 <= c_id < len(con_edges):
                ea, eb = con_edges[c_id]
                iis_e.add(ea)
                iis_e.add(eb)
        if err.iis_lower is not None and 0 <= err.iis_lower < len(var_edge):
            iis_e.add(var_edge[err.iis_lower])
        if err.iis_upper is not None and 0 <= err.iis_upper < len(var_edge):
            iis_e.add(var_edge[err.iis_upper])
        return iis_e if iis_e else set(eff_shared)

    t_vals = {key: float(res.positions[v]) for key, v in var_of.items()}
    for i in sorted(eff_shared):
        if not _straight_clear(flow, info, i, t_vals):
            a, b = info[(i, "from")], info[(i, "to")]
            rel_e = {i}
            for _, e_f, _ in faces.get((a["node"], a["port"]), ()):
                rel_e.add(e_f)
            for _, e_t, _ in faces.get((b["node"], b["port"]), ()):
                rel_e.add(e_t)
            return rel_e
    return None


# --------------------------------------------------------------------------- #
# 2. Corridor nudging
# --------------------------------------------------------------------------- #


def _nudge_corridors(
    flow: Flow,
    *,
    iis_out: list[tuple[set[int], set[int], bool]] | None = None,
) -> dict[int, list[Point]]:
    """Separate parallel interior segments with one X and one Y VPSC solve; return final points per edge."""
    paths: dict[int, list[list[float]]] = {}
    movable: set[int] = set()
    for rec in flow._elbow_records:
        idx = int(rec["idx"])
        pts = [[float(x), float(y)] for x, y in rec["_vpsc_raw"]]
        paths[idx] = pts
        orthogonal = all(abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6 for a, b in zip(pts[:-1], pts[1:]))
        if orthogonal and len(pts) >= 4 and not rec["params"]["waypoints"] and rec.get("auto_ports", False):
            movable.add(idx)
    if movable:
        chan = max(18.0, 1.35 * flow._defaultEdgeTextSize())
        sep = max(10.0, 0.7 * chan)
        boxes = {nid: flow._nodeBBox(nid, pad=0.0) for nid in flow.nodes}
        for axis in (0, 1):
            _nudge_axis(flow, paths, movable, axis, sep, boxes, iis_out=iis_out)
    return {idx: flow._simplifyPath([(p[0], p[1]) for p in pts]) for idx, pts in paths.items()}


def _nudge_axis(
    flow: Flow,
    paths: dict[int, list[list[float]]],
    movable: set[int],
    axis: int,
    sep: float,
    boxes: dict[str, tuple[float, float, float, float]],
    *,
    iis_out: list[tuple[set[int], set[int], bool]] | None = None,
) -> None:
    """Nudge segments of constant coordinate ``axis`` (0: vertical segments' x, 1: horizontal segments' y)."""
    c, e = axis, 1 - axis
    segs: list[tuple[float, float, float, int, int]] = []
    fixed: list[tuple[float, float, float, int, int]] = []
    for idx, pts in paths.items():
        n = len(pts)
        for i in range(n - 1):
            a, b = pts[i], pts[i + 1]
            if abs(a[c] - b[c]) > 1e-6 or abs(a[e] - b[e]) < 1e-6:
                continue
            item = (a[c], min(a[e], b[e]), max(a[e], b[e]), idx, i)
            (segs if (idx in movable and 1 <= i <= n - 3) else fixed).append(item)
    for qa, qb in flow._static_edge_segs:
        if abs(float(qa[c]) - float(qb[c])) < 1e-6 and abs(float(qa[e]) - float(qb[e])) > 1e-6:
            fixed.append((float(qa[c]), min(float(qa[e]), float(qb[e])), max(float(qa[e]), float(qb[e])), -1, -1))
    if not segs:
        return

    var_of = {(s[3], s[4]): v for v, s in enumerate(segs)}
    k = len(segs)
    lower = [float("-inf")] * k
    upper = [float("inf")] * k
    lbl_lower = [float("-inf")] * k
    lbl_upper = [float("inf")] * k
    order_cons: list[tuple[int, int, float]] = []
    fixed_seps: list[tuple[int, float, int, float, int]] = []
    recs = flow._elbow_records
    extra_boxes: dict[int, list[tuple[float, float, float, float]]] = {}
    static_lbl_boxes = [
        (float(b[0]) - 2.0, float(b[1]) - 2.0, float(b[2]) + 2.0, float(b[3]) + 2.0)
        for b in getattr(flow, "_static_label_boxes", ())
    ]

    # Optional per-segment side-attached label geometry supplied by the MILP backend:
    # maps variable index v -> (side_sgn in {-1, +1}, transverse_extent, span_lo, span_hi)
    seg_lbl: dict[int, tuple[int, float, float, float]] = {}
    for v_i, (_, _, _, idx_s, seg_i) in enumerate(segs):
        spec = recs[idx_s].get("_vpsc_label_spec")
        if spec is not None and int(spec[0]) == seg_i and int(spec[1]) == axis and int(spec[2]) in (-1, 1):
            seg_lbl[v_i] = (int(spec[2]), float(spec[3]), float(spec[4]), float(spec[5]))

    def bound_away(v: int, x: float, other: float, want: float, lo_arr: list[float], hi_arr: list[float]) -> None:
        """Keep variable ``v`` (currently at ``x``) on its side of ``other``, at least ``min(want, now)`` away."""
        if other <= x:
            lo_arr[v] = max(lo_arr[v], other + min(want, x - other))
        else:
            hi_arr[v] = min(hi_arr[v], other - min(want, other - x))

    for v, (x, e0, e1, idx, i) in enumerate(segs):
        rec = recs[idx]
        clr = max(8.0, 0.45 * max(8.0, float(rec["params"]["stub"])))
        obstacles = list(boxes.values())
        if flow._groups:
            if idx not in extra_boxes:
                pts = paths[idx]
                extra_boxes[idx] = flow._extraRouteObstacleBoxes(
                    rec["node1"], rec["node2"], pad=0.0, include_group_bodies=True,
                    probe_pts=((pts[0][0], pts[0][1]), (pts[-1][0], pts[-1][1])),
                )
            obstacles.extend(extra_boxes[idx])
        lbl_info = seg_lbl.get(v)
        for box in obstacles:
            b_c0, b_c1 = (box[0], box[2]) if c == 0 else (box[1], box[3])
            b_e0, b_e1 = (box[1], box[3]) if c == 0 else (box[0], box[2])
            if b_e1 < e0 or b_e0 > e1:
                continue
            if b_c1 <= x + 1e-6:
                bound_away(v, x, b_c1, clr, lower, upper)
                if lbl_info is not None and lbl_info[0] == -1 and b_e1 >= lbl_info[2] and b_e0 <= lbl_info[3]:
                    bound_away(v, x, b_c1, max(clr, lbl_info[1] + 2.5), lbl_lower, lbl_upper)
            elif b_c0 >= x - 1e-6:
                bound_away(v, x, b_c0, clr, lower, upper)
                if lbl_info is not None and lbl_info[0] == 1 and b_e1 >= lbl_info[2] and b_e0 <= lbl_info[3]:
                    bound_away(v, x, b_c0, max(clr, lbl_info[1] + 2.5), lbl_lower, lbl_upper)
            else:  # already inside a (padded) obstacle footprint: do not move
                lower[v] = max(lower[v], x)
                upper[v] = min(upper[v], x)
        for sbox in static_lbl_boxes:
            sb_c0, sb_c1 = (sbox[0], sbox[2]) if c == 0 else (sbox[1], sbox[3])
            sb_e0, sb_e1 = (sbox[1], sbox[3]) if c == 0 else (sbox[0], sbox[2])
            if sb_e1 < e0 or sb_e0 > e1:
                continue
            if sb_c1 <= x + 1e-6:
                bound_away(v, x, sb_c1, 2.5, lbl_lower, lbl_upper)
            elif sb_c0 >= x - 1e-6:
                bound_away(v, x, sb_c0, 2.5, lbl_lower, lbl_upper)
        # Neighbouring bends: the perpendicular legs on both sides must never flip direction.
        pts = paths[idx]
        for j, other_pt in ((i - 2, pts[i - 1]), (i + 2, pts[i + 2])):
            other = other_pt[c]
            ml = min(MIN_LEG, abs(x - other))
            ov = var_of.get((idx, j))
            if ov is None:
                bound_away(v, x, other, MIN_LEG, lower, upper)
            elif j > i:
                order_cons.append((v, ov, ml) if x < other else (ov, v, ml))
        # Fixed parallel segments that overlap this one's extent: push away to full sep when room permits.
        for fx, f0, f1, fidx, fi in fixed:
            if min(e1, f1) - max(e0, f0) <= 0.5 or (fidx == idx and abs(fi - i) == 2):
                continue
            sgn_f = 1 if fx <= x else -1
            lbl_extra = 0.0
            if lbl_info is not None:
                # sgn_f == 1 means fixed seg is below/left of v (side -1 of v); sgn_f == -1 means above/right (side +1)
                if (sgn_f == 1 and lbl_info[0] == -1) or (sgn_f == -1 and lbl_info[0] == 1):
                    if min(f1, lbl_info[3]) - max(f0, lbl_info[2]) > 0.0:
                        lbl_extra = max(0.0, lbl_info[1] + 2.5 - sep)
            fixed_seps.append((v, fx, sgn_f, lbl_extra, fidx))
        lower[v], upper[v] = min(lower[v], x), max(upper[v], x)
        lbl_lower[v] = max(lower[v], min(lbl_lower[v], x))
        lbl_upper[v] = min(upper[v], max(lbl_upper[v], x))

    def _collinear_side_pref(ia: int, sa: int, a0: float, a1: float, ib: int, sb: int, b0: float, b1: float) -> int:
        """Return < 0 if segment ``(ia, sa)`` should sit below/left of ``(ib, sb)`` to avoid crossings, > 0 if above/right."""
        ov_lo, ov_hi = max(a0, b0), min(a1, b1)
        pa_pts, pb_pts = paths[ia], paths[ib]
        xc = 0.5 * (pa_pts[sa][c] + pb_pts[sb][c])

        def _turn_dir(pts_p: list[list[float]], s_idx: int, end_e: float) -> int:
            """Return transverse turn sign (-1 or +1) where segment ``s_idx`` meets ``end_e``."""
            p_start, p_end = pts_p[s_idx], pts_p[s_idx + 1]
            if abs(p_start[e] - end_e) <= 1e-3 and s_idx > 0:
                d_val = pts_p[s_idx - 1][c] - xc
                return 1 if d_val > 1e-3 else (-1 if d_val < -1e-3 else 0)
            if abs(p_end[e] - end_e) <= 1e-3 and s_idx + 2 < len(pts_p):
                d_val = pts_p[s_idx + 2][c] - xc
                return 1 if d_val > 1e-3 else (-1 if d_val < -1e-3 else 0)
            return 0

        net = 0
        for end_val, is_lo in ((ov_lo, True), (ov_hi, False)):
            a_cont = (a0 < end_val - 1e-3) if is_lo else (a1 > end_val + 1e-3)
            b_cont = (b0 < end_val - 1e-3) if is_lo else (b1 > end_val + 1e-3)
            ta = _turn_dir(pa_pts, sa, end_val)
            tb = _turn_dir(pb_pts, sb, end_val)
            if a_cont and not b_cont and tb != 0:
                net += -tb
            elif b_cont and not a_cont and ta != 0:
                net += ta
            elif not a_cont and not b_cont and ta != 0 and tb == -ta:
                net += ta
        return net

    collinear_pairs: list[tuple[int, int, int]] = []
    for va in range(k):
        xa, a0, a1, ia, sa = segs[va]
        for vb in range(va + 1, k):
            xb, b0, b1, ib, sb = segs[vb]
            if min(a1, b1) - max(a0, b0) <= 0.5 or (ia == ib and abs(sa - sb) == 2):
                continue
            if xa < xb - 1e-6:
                order_cons.append((va, vb, sep))
            elif xb < xa - 1e-6:
                order_cons.append((vb, va, sep))
            else:
                pref = _collinear_side_pref(ia, sa, a0, a1, ib, sb, b0, b1)
                if pref < 0:
                    collinear_pairs.append((abs(pref), va, vb))
                elif pref > 0:
                    collinear_pairs.append((abs(pref), vb, va))
                elif (ia, sa) < (ib, sb):
                    collinear_pairs.append((0, va, vb))
                else:
                    collinear_pairs.append((0, vb, va))

    if collinear_pairs:
        collinear_pairs.sort(key=lambda t: (-t[0], t[1], t[2]))
        adj: dict[int, set[int]] = {}

        def _reaches(src: int, dst: int) -> bool:
            """Return True if ``dst`` is reachable from ``src`` in ``adj``."""
            stack = [src]
            seen: set[int] = set()
            while stack:
                cur = stack.pop()
                if cur == dst:
                    return True
                for nxt in adj.get(cur, ()):
                    if nxt not in seen:
                        seen.add(nxt)
                        stack.append(nxt)
            return False

        for _, left_v, right_v in collinear_pairs:
            if _reaches(right_v, left_v):
                left_v, right_v = right_v, left_v
            adj.setdefault(left_v, set()).add(right_v)
            order_cons.append((left_v, right_v, sep))

    def _pair_label_gap(left_v: int, right_v: int) -> float:
        """Return desired label-clearing transverse gap when ``left_v`` sits before ``right_v``."""
        want_g = sep
        _, a0, a1, _, _ = segs[left_v]
        _, b0, b1, _, _ = segs[right_v]
        la = seg_lbl.get(left_v)
        lb = seg_lbl.get(right_v)
        if la is not None and la[0] == 1 and min(la[3], b1) - max(la[2], b0) > 0.0:
            want_g = max(want_g, la[1] + 3.0)
        if lb is not None and lb[0] == -1 and min(lb[3], a1) - max(lb[2], a0) > 0.0:
            want_g = max(want_g, lb[1] + 3.0)
        if (
            la is not None
            and lb is not None
            and la[0] == 1
            and lb[0] == -1
            and min(la[3], lb[3]) - max(la[2], lb[2]) > -2.0
        ):
            want_g = max(want_g, la[1] + lb[1] + 3.5)
        return want_g

    has_lbl_guidance = bool(seg_lbl or static_lbl_boxes)
    trial_modes: list[tuple[bool, float]] = [(True, 1.0)] if has_lbl_guidance else []
    trial_modes.extend([(False, 1.0), (False, 0.6), (False, 0.0)])

    desired = [s[0] for s in segs]
    for use_lbl, scale in trial_modes:
        lo_try = list(lbl_lower if use_lbl else lower)
        hi_try = list(lbl_upper if use_lbl else upper)
        fx_src_below: dict[int, int] = {}
        fx_src_above: dict[int, int] = {}
        if scale > 0.0 and fixed_seps:
            by_v_below: dict[int, float] = {}
            by_v_above: dict[int, float] = {}
            req_below: dict[int, float] = {}
            req_above: dict[int, float] = {}
            for v_f, fx, sgn, l_ext, fidx_src in fixed_seps:
                eff_gap = sep * scale + (l_ext if use_lbl else 0.0)
                if sgn > 0:
                    want_lo = fx + eff_gap
                    if v_f not in req_below or want_lo > req_below[v_f]:
                        req_below[v_f] = want_lo
                        by_v_below[v_f] = fx
                        if fidx_src >= 0:
                            fx_src_below[v_f] = fidx_src
                else:
                    want_hi = fx - eff_gap
                    if v_f not in req_above or want_hi < req_above[v_f]:
                        req_above[v_f] = want_hi
                        by_v_above[v_f] = fx
                        if fidx_src >= 0:
                            fx_src_above[v_f] = fidx_src
            for v_f in set(req_below) | set(req_above):
                has_lo = v_f in req_below
                has_hi = v_f in req_above
                if has_lo and has_hi:
                    w_lo, w_hi = req_below[v_f], req_above[v_f]
                    if w_lo <= w_hi:
                        lo_try[v_f] = max(lo_try[v_f], min(hi_try[v_f], w_lo))
                        hi_try[v_f] = min(hi_try[v_f], max(lo_try[v_f], w_hi))
                    else:
                        # Tightly sandwiched between two fixed segments: center symmetrically
                        # rather than letting sequential bound clamping shove v_f into the second wall!
                        mid_fx = 0.5 * (by_v_below[v_f] + by_v_above[v_f])
                        clamped_mid = min(hi_try[v_f], max(lo_try[v_f], mid_fx))
                        lo_try[v_f] = clamped_mid
                        hi_try[v_f] = clamped_mid
                elif has_lo:
                    lo_try[v_f] = max(lo_try[v_f], min(hi_try[v_f], req_below[v_f]))
                else:
                    hi_try[v_f] = min(hi_try[v_f], max(lo_try[v_f], req_above[v_f]))

        if use_lbl:
            cons = [(a, b, (_pair_label_gap(a, b) if g == sep else g)) for a, b, g in order_cons]
        else:
            cons = [(a, b, (g if g != sep else sep * scale)) for a, b, g in order_cons]
        try:
            res = solve_vpsc(desired, None, cons, lower=lo_try, upper=hi_try)
        except VpscInfeasibleError as err:
            if iis_out is not None and abs(scale - 1.0) <= 1e-9:
                rt_edges: set[int] = set()
                lbl_edges: set[int] = set()
                for c_id in err.iis_constraints:
                    if 0 <= c_id < len(cons):
                        va_i, vb_i, gap_i = cons[c_id]
                        ea_i, eb_i = segs[va_i][3], segs[vb_i][3]
                        rt_edges.add(ea_i)
                        rt_edges.add(eb_i)
                        if use_lbl and gap_i > sep + 1e-6:
                            if va_i in seg_lbl and seg_lbl[va_i][0] == 1:
                                lbl_edges.add(ea_i)
                            if vb_i in seg_lbl and seg_lbl[vb_i][0] == -1:
                                lbl_edges.add(eb_i)
                if err.iis_lower is not None and 0 <= err.iis_lower < k:
                    v_lo = err.iis_lower
                    e_lo = segs[v_lo][3]
                    rt_edges.add(e_lo)
                    if v_lo in fx_src_below:
                        rt_edges.add(fx_src_below[v_lo])
                    if use_lbl and v_lo in seg_lbl and seg_lbl[v_lo][0] == -1 and lbl_lower[v_lo] > lower[v_lo] + 1e-6:
                        lbl_edges.add(e_lo)
                if err.iis_upper is not None and 0 <= err.iis_upper < k:
                    v_hi = err.iis_upper
                    e_hi = segs[v_hi][3]
                    rt_edges.add(e_hi)
                    if v_hi in fx_src_above:
                        rt_edges.add(fx_src_above[v_hi])
                    if use_lbl and v_hi in seg_lbl and seg_lbl[v_hi][0] == 1 and lbl_upper[v_hi] < upper[v_hi] - 1e-6:
                        lbl_edges.add(e_hi)
                rt_edges -= lbl_edges
                if len(rt_edges) + len(lbl_edges) >= 1:
                    iis_out.append((rt_edges, lbl_edges, use_lbl))
            continue
        for v, (_, _, _, idx, i) in enumerate(segs):
            pts = paths[idx]
            pts[i][c] = pts[i + 1][c] = float(res.positions[v])
        return
