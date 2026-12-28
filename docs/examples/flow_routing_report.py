"""Comprehensive interactive HTML report explaining svgflow.Flow & automatic edge routing.

Run from the repository root:

    python docs/examples/flow_routing_report.py

Generates ``flow_routing_report.html``, a self-contained single-file technical
monograph documenting Flow's internal replay architecture, analytical shape
geometry, balanced binary-search wrapping, curved/self-loop lenses, the
two-pass Hanan-grid Dijkstra orthogonal router, global collision-minimizing
label placement, and the 5-phase Sugiyama DAG & swimlane layout engines.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
import heapq
import math
import time
from typing import Any

import numpy as np

from svgflow import (
    Canvas,
    DataFramePlots,
    Figure,
    Flow,
    FlowStyle,
    HtmlReport,
    Plot,
    PlotStyle,
)


# ---------------------------------------------------------------------------
# Section 1 Figure: High-level Flow Architecture & Two-Pass Pipeline
# ---------------------------------------------------------------------------
def build_architecture_flow() -> Flow:
    """Build a clean architectural overview diagram of Flow's internal engine."""
    f = Flow(style=FlowStyle.theme("ocean", text_size=12, edge_text_size=10.5), background="white")
    f.addDag(
        nodes=[
            {
                "id": "api",
                "label": "Declarative Builders\naddNode · addRow · addGrid\naddDag · addSwimlanes",
                "shape": "stadium",
                "tooltip": ("Entry Points", "Zero-coordinate layouts and manual addNode calls normalize specs into self.nodes."),
            },
            {
                "id": "geom",
                "label": "Shape & Wrap Engine\n_wrapNodeLabel (bsearch)\n_computeNodeGeometry",
                "tooltip": ("Pure-Python Sizing", "Measures TTF/Base14 & KaTeX glyph boxes without a browser DOM."),
            },
            {
                "id": "ports",
                "label": "Port & Slot Optimizer\n_chooseElbowPorts\n_computePortSlots (1/Δ)",
                "tooltip": ("Topological Face Slotting", "Selects lowest-cost port pair and orders shared-face slots without crossings."),
            },
            {
                "id": "vor",
                "label": "VPSC Port\nStraight?",
                "shape": "diamond",
                "tooltip": ("Exact QP Port Placement", "Joint 1D VPSC solves corner-safe slot coordinates and shared-variable 2-pt arrows."),
            },
            {
                "id": "hanan",
                "label": "Hanan-Grid Dijkstra\n+ VPSC Corridor Nudge\n2|X||Y| states + fillets",
                "tooltip": ("Obstacle Detour + Nudging", "Runs bend-penalized Hanan Dijkstra, then separates parallel corridor tracks via X/Y VPSC."),
            },
            {
                "id": "lbl",
                "label": "Pass 2 Label Solver\n_selectBestElbowLabel\npockets · halos · cache",
                "tooltip": ("Pass 2 Global Scoring", "Places all edge labels after every polyline is finalized across the diagram."),
            },
            {
                "id": "sync",
                "label": "ViewBox Shift & Export\n_syncFlowBounds(dx, dy)\nSVG <text> / KaTeX HTML",
                "shape": "stadium",
                "tooltip": ("Non-Destructive Shifting", "Wraps body in translate(dx dy) when loops overflow negative coordinates."),
            },
        ],
        edges=[
            ("api", "geom", "specs"),
            ("geom", "ports", "AABBs"),
            ("ports", "vor", "slots"),
            ("vor", "lbl", {"label": "Yes: 2-pt", "color": "#059669"}),
            ("vor", "hanan", {"label": "No: detour", "color": "#d97706"}),
            ("hanan", "lbl", "polylines"),
            ("lbl", "sync", "markup"),
            ("geom", "lbl", {"label": "_static_bounds", "dashed": True, "color": "#64748b"}),
        ],
        groups=[
            {"label": "Geometry & Metrics", "nodes": ["api", "geom"], "header_band": True},
            {"label": "Pass 1: Orthogonal Routing", "nodes": ["ports", "vor", "hanan"], "header_band": True},
            {"label": "Pass 2: Labels & Bounds", "nodes": ["lbl", "sync"], "header_band": True},
        ],
        direction="LR",
    )
    return f


# ---------------------------------------------------------------------------
# Section 2 Figure: Shape Ray-Casting Anatomy & Balanced Binary-Search Wrap
# ---------------------------------------------------------------------------
def build_geometry_anatomy_figure() -> Figure:
    """Compare analytical boundary ray-casting across all 6 shapes and balanced wrapping."""
    fig = Figure(
        465,
        980,
        rows=1,
        cols=2,
        width_ratios=[1.35, 1.0],
        style=PlotStyle.theme("ocean", base_size=12),
        background="white",
        title="Analytical Shape Perimeter Ray-Casting vs. Binary-Search Balanced Wrapping",
    )

    # Left panel: Custom Canvas drawing all 6 shapes + center rays + port slots
    left = fig.subcanvas(0, 0, caption="Exact perimeter intersections $P(\\theta)$ and transverse port slots across all 6 shapes")
    w_l, h_l = float(left.width), float(left.height)
    left.addRectangle(h_l - 8, w_l - 8, 4, 4, color="#f8fafc", border="#cbd5e1", thickness=1, corner_radius=8)

    # Use an offscreen Flow helper just to query exact analytical intersections!
    probe = Flow(int(h_l), int(w_l), style=FlowStyle.theme("ocean", text_size=11.5))
    specs = [
        ("rect", w_l * 0.20, h_l * 0.22, ("rectangle", 52, 114, 14), "rectangle\n($r_x = 14$)"),
        ("stad", w_l * 0.52, h_l * 0.22, ("stadium", 50, 118), "stadium\n(pill cap)"),
        ("diam", w_l * 0.83, h_l * 0.22, ("diamond", 72, 120), "diamond\n($L_1$ ball)"),
        ("circ", w_l * 0.20, h_l * 0.64, ("circle", 38), "circle\n($r$)"),
        ("elli", w_l * 0.52, h_l * 0.64, ("ellipse", 60, 35), "ellipse\n($a, b$)"),
        ("para", w_l * 0.83, h_l * 0.64, ("parallelogram", 128, 88, 62), "parallelogram\n($d_1, d_2, \\alpha$)"),
    ]
    for nid, cx, cy, sh, _ in specs:
        probe.addNode(nid, cx, cy, shape=sh, label=None)

    # Draw shapes, ray angles, intersection dots, and transverse E-face slots
    ray_angles = (-145, -55, -22, 0, 25, 90, 155)
    for nid, cx, cy, sh, title_lbl in specs:
        nd = probe.nodes[nid]
        if nd["type"] == "circle":
            left.addCircle(cx, cy, nd["r"], color="#e0f2fe", border="#0284c7", thickness=1.8)
        elif nd["type"] in ("rectangle", "stadium"):
            left.addRectangle(
                nd["h"], nd["w"], cx - nd["w"] / 2, cy - nd["h"] / 2,
                color="#e0f2fe", border="#0284c7", thickness=1.8, corner_radius=nd["rx"],
            )
            if nd["type"] == "rectangle":
                # Highlight top-right corner arc center
                ix, iy = cx + nd["w"] / 2 - nd["rx"], cy - nd["h"] / 2 + nd["rx"]
                left.addCircle(ix, iy, nd["rx"], color="none", border="#94a3b8", thickness=1, opacity=0.65)
                left.addCircle(ix, iy, 2.2, color="#64748b", border="none")
        elif nd["type"] == "ellipse":
            left.addEllipse(cx, cy, nd["a"], nd["b"], color="#e0f2fe", border="#0284c7", thickness=1.8)
        else:
            left.addPolygon(nd["points"], color="#e0f2fe", border="#0284c7", thickness=1.8)

        for ang in ray_angles:
            px, py = probe._getIntersectionWithContainer(nid, ang)
            left.addLine(cx, cy, px, py, color="#94a3b8", thickness=1.0, dashed=True)
            left.addCircle(px, py, 3.3, color="#dc2626", border="white", thickness=1.0)
        # Draw center dot above ray origins so it stays crisp
        left.addCircle(cx, cy, 2.8, color="#0f172a", border="white", thickness=0.7)

        # Show 3 slotted East-port attachment points in emerald
        for s_i in range(3):
            sx, sy = probe._portPointWithSlot(nid, "E", s_i, 3)
            left.addCircle(sx, sy, 3.8, color="#059669", border="white", thickness=1.1)
            left.addLine(sx, sy, sx + 11, sy, color="#059669", thickness=1.6)

        half_h = float(nd["h"]) / 2.0
        left.addText(
            title_lbl, cx, cy + half_h + 10.0,
            size=11, color="#1e293b", anchor="middle", baseline="hanging",
        )

    # Mini legend strip inside left canvas
    leg_y = h_l - 20.0
    left.addCircle(22, leg_y, 3.5, color="#dc2626", border="white", thickness=1)
    left.addText("Ray hit $P(\\theta)$", 31, leg_y, size=10.5, color="#334155", anchor="start", baseline="middle")
    left.addCircle(142, leg_y, 3.8, color="#059669", border="white", thickness=1)
    left.addText("3-slot East port (_portPointWithSlot)", 152, leg_y, size=10.5, color="#334155", anchor="start", baseline="middle")

    # Right panel: Greedy vs 9-step binary-search balanced wrapping
    right = fig.subcanvas(0, 1, caption="Greedy wrap at $W_{\\max}$ vs. 9-step binary-search contraction to $W^*$")
    w_r, h_r = float(right.width), float(right.height)
    right.addRectangle(h_r - 8, w_r - 8, 4, 4, color="#f8fafc", border="#cbd5e1", thickness=1, corner_radius=8)

    # Top example: Naive greedy wrap at W_max = 195 px -> orphan 2nd line & bloated box
    cx_r = w_r * 0.50
    right.addText("1. Naive Greedy Wrap at $W_{\\max} = 195\\text{ px}$", cx_r, 24, size=11.5, weight="bold", color="#b91c1c")
    greedy_w, greedy_h = 212.0, 52.0
    right.addRectangle(
        greedy_h, greedy_w, cx_r - greedy_w / 2, 42,
        color="#fef2f2", border="#dc2626", thickness=1.8, corner_radius=10,
    )
    right.addText("Stochastic Lead-Time Convolution\nModel", cx_r, 42 + greedy_h / 2, size=12, color="#7f1d1d")
    # Annotate orphan whitespace inside the right half of line 2
    rx0, ry0 = cx_r + 20, 70
    right.addLinePath(
        [(rx0, ry0), (rx0 + 70, ry0), (rx0 + 70, ry0 + 16), (rx0, ry0 + 16)],
        color="#ef4444", thickness=1, closed=True, fill="#fecaca", opacity=0.65, dashed=True,
    )
    right.addText("wasted width + orphan", cx_r, 108, size=10.5, color="#b91c1c")

    # Bottom example: SvgFlow 9-step binary search over [W_raw / k, W_max]
    right.addText("2. SvgFlow Binary-Search Contraction ($k = 2$ kept)", cx_r, 142, size=11.5, weight="bold", color="#047857")
    bal_flow = Flow(90, int(w_r - 20), style=FlowStyle.theme("emerald", text_size=12))
    bal_flow.addNode("b", (w_r - 20) / 2, 45, shape=("rectangle", "auto", "auto", 10), label="Stochastic Lead-Time Convolution Model")
    bd = bal_flow.nodes["b"]
    bw, bh = float(bd["w"]), float(bd["h"])
    right.addRectangle(
        bh, bw, cx_r - bw / 2, 160,
        color="#ecfdf5", border="#059669", thickness=1.8, corner_radius=10,
    )
    right.addText(bd["label"], cx_r, 160 + bh / 2, size=12, color="#064e3b")
    pct_saved = (1.0 - bw / greedy_w) * 100.0
    right.addText(
        f"Box width contracted {greedy_w:.0f} px → {bw:.0f} px (-{pct_saved:.0f}%), lines balanced!",
        cx_r, 160 + bh + 15, size=10.5, color="#047857",
    )

    # Mini convergence curve at bottom of right panel showing binary-search interval halving
    y_bar0 = 264.0
    right.addText("9-Step Binary Search Interval [lo, hi] (px):", cx_r, y_bar0 - 16, size=10.5, weight="bold", color="#334155")
    lo_b, hi_b = 114.0, 195.0
    w_star = bw - 14.4  # inner text width
    x_scale_lo, x_scale_hi = 104.0, w_r - 24.0
    for step_i in range(6):
        yy = y_bar0 + step_i * 16.0
        x0 = x_scale_lo + (lo_b - 110.0) / 90.0 * (x_scale_hi - x_scale_lo)
        x1 = x_scale_lo + (hi_b - 110.0) / 90.0 * (x_scale_hi - x_scale_lo)
        mid_b = 0.5 * (lo_b + hi_b)
        xm = x_scale_lo + (mid_b - 110.0) / 90.0 * (x_scale_hi - x_scale_lo)
        right.addLine(x0, yy, x1, yy, color="#0284c7", thickness=2.6)
        right.addCircle(xm, yy, 3.2, color="#d97706", border="white", thickness=0.9)
        right.addText(
            f"s{step_i + 1}: [{lo_b:.0f}, {hi_b:.0f}]",
            x_scale_lo - 8, yy, size=9.5, anchor="end", baseline="middle", color="#475569",
        )
        if mid_b >= w_star - 1.0:
            hi_b = mid_b
        else:
            lo_b = mid_b

    return fig


# ---------------------------------------------------------------------------
# Section 3 Figure: Curved Bidirectional Lenses, Self-Loops & de Casteljau Trim
# ---------------------------------------------------------------------------
def build_curved_and_loops_figure() -> Figure:
    """Illustrate bidirectional lens separation, multi-shape self-loops, and de Casteljau arrow trimming."""
    fig = Figure(
        370,
        980,
        rows=1,
        cols=3,
        width_ratios=[1.25, 1.15, 0.95],
        style=PlotStyle.theme("ocean", base_size=11.5),
        background="white",
        title="Curved Parallel Lenses, Cardinal Face Self-Loops & de Casteljau Arrowhead Trimming",
    )

    # Panel 1: Bidirectional & parallel edges with KaTeX transition probabilities
    f1 = fig.subflow(0, 0, style=FlowStyle.theme("ocean", text_size=12, edge_text_size=11), caption="Auto-flipped bidirectional lenses & parallel escalation")
    f1.addNode("s0", 85, 155, shape=("circle", 34), label="Idle\n$S_0$")
    f1.addNode("s1", 285, 95, shape=("circle", 34), label="Active\n$S_1$")
    f1.addNode("s2", 285, 225, shape=("stadium", "auto", "auto"), label="Backoff $S_2$")
    # Notice both pass curvature=34 — Flow automatically flips the second one into a symmetric lens!
    f1.addEdge("s0", "s1", curvature=34, directed=True, label="$\\lambda_1$")
    f1.addEdge("s1", "s0", curvature=34, directed=True, label="$\\mu_1$", dashed=True, color="#0284c7")
    # Parallel curvature=0 pair between s1 and s2 auto-escalates second edge to +36 px
    f1.addEdge("s1", "s2", curvature=0, directed=True, label="timeout")
    f1.addEdge("s2", "s1", curvature=0, directed=True, label="retry", dashed=True, color="#d97706")
    f1.addEdge("s2", "s0", curvature=26, directed=True, label="reset", color="#64748b")
    f1.addSelfEdge("s0", port="W", curvature=68, directed=True, label="$1-\\lambda_1$")

    # Panel 2: Cardinal self-loops on skewed parallelogram & rounded rectangle
    f2 = fig.subflow(0, 1, style=FlowStyle.theme("teal", text_size=11.5, edge_text_size=10.5), caption="Transverse-centered self-loops on flat & skewed faces")
    f2.addNode("skew", 170, 165, shape=("parallelogram", "auto", "auto", 62), label="Skewed Queue\n$(d_1, d_2, 62^\\circ)$")
    f2.addSelfEdge("skew", port="N", curvature=74, directed=True, label="port='N'")
    f2.addSelfEdge("skew", port="S", curvature=74, directed=True, label="port='S'", dashed=True)
    f2.addSelfEdge("skew", port="E", curvature=68, directed=True, label="port='E'", color="#0d9488")
    f2.addSelfEdge("skew", port="W", curvature=68, directed=True, label="port='W'", color="#64748b")

    # Panel 3: Zoomed anatomy of de Casteljau Bezier stroke trimming at an arrowhead
    c3 = fig.subcanvas(0, 2, caption="de Casteljau stroke backoff prevents miter poke-through")
    cw, ch = float(c3.width), float(c3.height)
    c3.addRectangle(ch - 8, cw - 8, 4, 4, color="#f8fafc", border="#cbd5e1", thickness=1, corner_radius=8)

    # Top: Untrimmed thick stroke poking past sharp triangle tip
    c3.addText("Without _trimBezier (poke-through):", cw * 0.5, 28, size=10.8, weight="bold", color="#b91c1c")
    tip1_x, tip1_y = cw * 0.78, 86.0
    c3.addLine(cw * 0.16, 106, tip1_x, tip1_y, color="#94a3b8", thickness=10)
    # Translucent arrowhead showing the blunt stroke cap poking past the sharp tip
    ang = math.atan2(tip1_y - 106.0, tip1_x - cw * 0.16)
    ux, uy = math.cos(ang), math.sin(ang)
    nx, ny = -uy, ux
    head_len, head_hw = 34.0, 15.0
    bx, by = tip1_x - head_len * ux, tip1_y - head_len * uy
    poly1 = [
        (tip1_x, tip1_y),
        (bx + head_hw * nx, by + head_hw * ny),
        (tip1_x - 0.78 * head_len * ux, tip1_y - 0.78 * head_len * uy),
        (bx - head_hw * nx, by - head_hw * ny),
    ]
    c3.addPolygon(poly1, color="#ef4444", border="#991b1b", thickness=1.4, opacity=0.55)
    c3.addCircle(tip1_x, tip1_y, 3.0, color="#1e293b", border="white", thickness=1)
    c3.addText("blunt cap pokes past tip!", cw * 0.5, 130, size=10, color="#b91c1c")

    # Bottom: de Casteljau trimmed at t* = 1 - line_back / L
    c3.addText("With de Casteljau backoff (line_back):", cw * 0.5, 174, size=10.8, weight="bold", color="#047857")
    tip2_x, tip2_y = cw * 0.78, 232.0
    ang2 = math.atan2(tip2_y - 252.0, tip2_x - cw * 0.16)
    ux2, uy2 = math.cos(ang2), math.sin(ang2)
    nx2, ny2 = -uy2, ux2
    line_back = 24.0
    trim_x, trim_y = tip2_x - line_back * ux2, tip2_y - line_back * uy2
    c3.addLine(cw * 0.16, 252, trim_x, trim_y, color="#0284c7", thickness=10)
    bx2, by2 = tip2_x - head_len * ux2, tip2_y - head_len * uy2
    poly2 = [
        (tip2_x, tip2_y),
        (bx2 + head_hw * nx2, by2 + head_hw * ny2),
        (tip2_x - 0.78 * head_len * ux2, tip2_y - 0.78 * head_len * uy2),
        (bx2 - head_hw * nx2, by2 - head_hw * ny2),
    ]
    c3.addPolygon(poly2, color="#059669", border="#065f46", thickness=1.4, opacity=0.72)
    c3.addCircle(trim_x, trim_y, 3.3, color="#f59e0b", border="#0f172a", thickness=1)
    c3.addCircle(tip2_x, tip2_y, 3.0, color="#0f172a", border="white", thickness=1)
    c3.addText("trimmed stroke end · crisp apex", cw * 0.5, 282, size=10, color="#047857")

    return fig


# ---------------------------------------------------------------------------
# Section 4 Figure: Port Slotting, Concentric 1/Delta U-Turns & VPSC Alignment
# ---------------------------------------------------------------------------
def build_slotting_and_voronoi_figure() -> Figure:
    """Demonstrate 1/Delta concentric U-turn nesting and VPSC opposing-port straightening."""
    fig = Figure(
        470,
        980,
        rows=2,
        cols=2,
        height_ratios=[1.05, 1.15],
        width_ratios=[1.15, 1.0],
        style=PlotStyle.theme("ocean", base_size=11.5),
        background="white",
        title="Topological Port Slotting, Concentric 1/Δ U-Turn Nesting & VPSC Alignment",
    )

    # Top row (spanning both cols): 5-stage pipeline with 3 concentric S->S feedback loops
    f_top = fig.subflow(
        0, 0, colspan=2,
        style=FlowStyle.theme("ocean", text_size=12, edge_text_size=10.5),
        caption="Sort key k = 1/Δ nests shorter S→S feedback loops inside outer loops with zero crossings",
    )
    f_top.addRow(
        [
            ("n1", "1. Tokenize"),
            ("n2", "2. Parse AST"),
            ("n3", "3. Type-Check"),
            ("n4", "4. Lower IR"),
            ("n5", "5. Emit Code"),
        ],
        edge_labels=["tokens", "AST", "typed", "SSA"],
        pad=20,
    )
    # Add 3 concentric backward loops sharing node 'n4'/'n5' South ports!
    f_top.addElbowEdge("n4", "n3", label="re-infer types", color="#0284c7", dashed=True)
    f_top.addElbowEdge("n4", "n2", label="macro expand", color="#d97706", dashed=True)
    f_top.addElbowEdge("n5", "n1", label="full rebuild on ABI drift", color="#dc2626", dashed=True)

    # Bottom-left: VPSC opposing-port straightening across multi-slot fan-out
    f_bl = fig.subflow(
        1, 0,
        style=FlowStyle.theme("teal", text_size=11.5, edge_text_size=10.5),
        caption="Shared-variable VPSC QP snaps opposing faces into centered straight 2-point arrows",
    )
    f_bl.addNode("hub", 110, 115, shape=("rectangle", 152, 128, 12), label="Tall Router\n(3 East slots)\n[lo, hi] VPSC QP")
    f_bl.addNode("t1", 345, 58, shape=("rectangle", 38, 126, 8), label="Fast Tier (y=58)")
    f_bl.addNode("t2", 345, 115, shape=("rectangle", 38, 126, 8), label="Batch Tier (y=115)")
    f_bl.addNode("t3", 345, 172, shape=("rectangle", 38, 126, 8), label="Cold Tier (y=172)")
    f_bl.addElbowEdge("hub", "t1", label="2-pt straight")
    f_bl.addElbowEdge("hub", "t2", label="2-pt straight")
    f_bl.addElbowEdge("hub", "t3", label="2-pt straight")

    # Bottom-right: Automatic port switching when an obstacle blocks the direct E->W corridor
    f_br = fig.subflow(
        1, 1,
        style=FlowStyle.theme("amber", text_size=11.5, edge_text_size=10.5),
        caption="_chooseElbowPorts switches (E, W) → (N, N) / (S, S) around a direct blocker",
    )
    f_br.addNode("src", 78, 115, shape=("stadium", "auto", "auto"), label="Producer")
    f_br.addNode("blk", 215, 115, shape=("rectangle", 64, 108, 10), label="Intervening\nObstacle", color="#fee2e2", border="#dc2626")
    f_br.addNode("dst", 355, 115, shape=("stadium", "auto", "auto"), label="Consumer")
    f_br.addElbowEdge("src", "dst", label="primary stream (auto N→N)", color="#0284c7")
    f_br.addElbowEdge("src", "dst", label="fallback stream (auto S→S)", color="#d97706", dashed=True)

    return fig


# ---------------------------------------------------------------------------
# Section 5 Interactive Explorer: Hanan-Grid + Flat-State Dijkstra Visualizer
# ---------------------------------------------------------------------------
def _compute_debug_hanan_grid(
    flow: Flow,
    node1: str,
    p1: tuple[float, float],
    fp: str,
    node2: str,
    p2: tuple[float, float],
    tp: str,
    stub: float,
    prior_segs: list[tuple[tuple[float, float], tuple[float, float]]],
) -> dict[str, Any]:
    """Reconstruct the exact Hanan grid lines, padded AABBs, stubs, and cost stats for visualization."""
    d1, d2 = flow._PORT_DIRS[fp], flow._PORT_DIRS[tp]
    st = max(8.0, float(stub))
    clearance = max(8.0, 0.45 * st)
    pad_try = max(clearance, st)

    def clear_stub(nid_s: str, pt_s: tuple[float, float], port_s: str, d_s: tuple[int, int]) -> tuple[float, float]:
        nb0, nb1, nb2, nb3 = flow._nodeBBox(nid_s, pad=0.0)
        out_margin = max(6.0, 0.45 * st)
        sx, sy = float(pt_s[0]) + st * d_s[0], float(pt_s[1]) + st * d_s[1]
        if port_s == "W":
            sx = min(sx, nb0 - out_margin)
        elif port_s == "E":
            sx = max(sx, nb2 + out_margin)
        elif port_s == "N":
            sy = min(sy, nb1 - out_margin)
        elif port_s == "S":
            sy = max(sy, nb3 + out_margin)
        return (sx, sy)

    s1 = clear_stub(node1, p1, fp, d1)
    s2 = clear_stub(node2, p2, tp, d2)
    chan_step = max(18.0, 1.35 * flow._defaultEdgeTextSize())

    xs_raw: list[float] = [s1[0], s2[0], 0.5 * (s1[0] + s2[0])]
    ys_raw: list[float] = [s1[1], s2[1], 0.5 * (s1[1] + s2[1])]
    padded_boxes: list[tuple[float, float, float, float]] = []

    for nid in flow.nodes:
        if nid not in (node1, node2):
            padded_boxes.append(flow._nodeBBox(nid, pad=pad_try * 0.78))
        gx0, gy0, gx1, gy1 = flow._nodeBBox(nid, pad=max(pad_try, st))
        xs_raw.extend((gx0, gx1))
        ys_raw.extend((gy0, gy1))

    if flow._groups:
        extra_g = flow._extraRouteObstacleBoxes(
            node1, node2, pad=pad_try * 0.65, include_group_bodies=True, probe_pts=(p1, p2, s1, s2)
        )
        g_margin = max(10.0, 0.75 * st)
        for gbx in extra_g:
            padded_boxes.append(gbx)
            xs_raw.extend((gbx[0] - g_margin, gbx[2] + g_margin))
            ys_raw.extend((gbx[1] - g_margin, gbx[3] + g_margin))

    for qa, qb in prior_segs:
        if abs(qa[1] - qb[1]) < 1e-5:
            ys_raw.extend((float(qa[1]) - chan_step, float(qa[1]) + chan_step))
        if abs(qa[0] - qb[0]) < 1e-5:
            xs_raw.extend((float(qa[0]) - chan_step, float(qa[0]) + chan_step))

    def dedup(vals: list[float]) -> list[float]:
        sv = sorted(vals)
        mids = [0.5 * (a + b) for a, b in zip(sv[:-1], sv[1:]) if b - a > 12.0]
        merged = sorted(sv + mids)
        out_c: list[float] = []
        for v in merged:
            if not out_c or abs(v - out_c[-1]) > 0.5:
                out_c.append(v)
        return out_c

    xs = dedup(xs_raw)
    ys = dedup(ys_raw)

    # Count blocked elementary edges via binary search (mirroring canvas.py)
    nx, ny = len(xs), len(ys)
    h_blocked = [[False] * max(nx - 1, 0) for _ in range(ny)]
    v_blocked = [[False] * max(ny - 1, 0) for _ in range(nx)]
    for rx0, ry0, rx1, ry1 in padded_boxes:
        bx0, by0, bx1, by1 = rx0 + 1e-5, ry0 + 1e-5, rx1 - 1e-5, ry1 - 1e-5
        if bx0 >= bx1 or by0 >= by1:
            continue
        if nx > 1:
            for j_idx in range(bisect_right(ys, by0), bisect_left(ys, by1)):
                for i_idx in range(max(0, bisect_right(xs, bx0) - 1), min(nx - 1, bisect_left(xs, bx1))):
                    h_blocked[j_idx][i_idx] = True
        if ny > 1:
            for i_idx in range(bisect_right(xs, bx0), bisect_left(xs, bx1)):
                for j_idx in range(max(0, bisect_right(ys, by0) - 1), min(ny - 1, bisect_left(ys, by1))):
                    v_blocked[i_idx][j_idx] = True

    return {
        "xs": xs,
        "ys": ys,
        "s1": s1,
        "s2": s2,
        "padded_boxes": padded_boxes,
        "h_blocked": h_blocked,
        "v_blocked": v_blocked,
        "n_states": 2 * nx * ny,
    }


def render_hanan_panel(key: dict[str, Any], _rows: dict[str, list[Any]]) -> Canvas:
    """Interactive renderer overlaying Hanan grid lines, padded AABBs, stubs, and Dijkstra path."""
    scenario = str(key["scenario"])
    overlay = str(key["view_mode"])
    stub_px = float(key["stub_px"])

    W, H = 860, 355
    f = Flow(
        H,
        W,
        style=FlowStyle.theme("ocean", text_size=12, edge_text_size=11, stub=stub_px, corner_radius=7),
        background="white",
        auto_bounds=False,
    )

    highlight_idx = 0
    if scenario == "1. Chicane Maze (2 Blockers)":
        f.addNode("A", 115, 105, shape=("stadium", 44, 118), label="Ingress A")
        f.addNode("B1", 315, 105, shape=("rectangle", 96, 116, 10), label="Blocker 1", color="#fee2e2", border="#dc2626")
        f.addNode("B2", 535, 225, shape=("rectangle", 104, 118, 10), label="Blocker 2", color="#fee2e2", border="#dc2626")
        f.addNode("Z", 745, 225, shape=("stadium", 44, 118), label="Target Z")
        f.addElbowEdge("A", "Z", from_port="E", to_port="W", stub=stub_px, label="Dijkstra detour", color="#0284c7", thickness=2.5)
        highlight_idx = 0
    elif scenario == "2. Parallel Channel Separation (3 Trunks)":
        f.addNode("S1", 115, 92, shape=("rectangle", 40, 116, 8), label="Worker 1")
        f.addNode("S2", 115, 175, shape=("rectangle", 40, 116, 8), label="Worker 2")
        f.addNode("S3", 115, 258, shape=("rectangle", 40, 116, 8), label="Worker 3")
        f.addNode("OBS", 430, 175, shape=("diamond", 122, 168), label="Central\nFirewall", color="#fef3c7", border="#d97706")
        f.addNode("D1", 745, 92, shape=("rectangle", 40, 116, 8), label="Sink 1")
        f.addNode("D2", 745, 175, shape=("rectangle", 40, 116, 8), label="Sink 2")
        f.addNode("D3", 745, 258, shape=("rectangle", 40, 116, 8), label="Sink 3")
        f.addElbowEdge("S1", "D3", from_port="E", to_port="W", stub=stub_px, label="stream α", color="#0284c7", thickness=2.3)
        f.addElbowEdge("S2", "D2", from_port="E", to_port="W", stub=stub_px, label="stream β (±chan_step)", color="#059669", thickness=2.3)
        f.addElbowEdge("S3", "D1", from_port="E", to_port="W", stub=stub_px, label="stream γ", color="#7c3aed", thickness=2.3)
        highlight_idx = 2
    else:  # "3. Non-Member Subgraph Group Detour"
        f.addNode("ext_in", 108, 178, shape=("stadium", 44, 118), label="External\nCaller")
        f.addNode("g1", 365, 145, shape=("rectangle", 42, 118, 8), label="Vault Key")
        f.addNode("g2", 505, 212, shape=("rectangle", 42, 118, 8), label="HSM Sign")
        f.addGroup(["g1", "g2"], label="Isolated Enclave (avoid_non_members=True)", header_band=True, dashed=True, pad=18)
        f.addNode("ext_out", 752, 178, shape=("stadium", 44, 118), label="Audit Sink")
        f.addElbowEdge("g1", "g2", stub=stub_px, color="#64748b")
        f.addElbowEdge("ext_in", "ext_out", from_port="E", to_port="W", stub=stub_px, label="bypasses enclave", color="#0284c7", thickness=2.5)
        highlight_idx = 1

    rec = f._elbow_records[highlight_idx]
    pts = list(rec["points"])
    p1, p2 = pts[0], pts[-1]
    prior_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for idx_r, r_other in enumerate(f._elbow_records):
        if idx_r < highlight_idx:
            prior_segs.extend(r_other["segments"])

    dbg = _compute_debug_hanan_grid(
        f, rec["node1"], p1, rec["from_port"], rec["node2"], p2, rec["to_port"], stub_px, prior_segs
    )
    plen = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts[:-1], pts[1:]))
    bends = max(0, len(pts) - 2)

    if overlay.startswith("Diagnostic"):
        # Compose an overlay Canvas placing the Hanan grid & padded boxes behind/over the Flow!
        out = Canvas(H, W, background="white")
        xs, ys = dbg["xs"], dbg["ys"]
        x_min_g, x_max_g = max(12.0, min(xs) - 10), min(W - 12.0, max(xs) + 10)
        y_min_g, y_max_g = max(12.0, min(ys) - 10), min(H - 36.0, max(ys) + 10)

        # 1) Draw Hanan grid lines (faint slate)
        for x_val in xs:
            if 8 <= x_val <= W - 8:
                out.addLine(x_val, y_min_g, x_val, y_max_g, color="#e2e8f0", thickness=0.9)
        for y_val in ys:
            if 8 <= y_val <= H - 34:
                out.addLine(x_min_g, y_val, x_max_g, y_val, color="#e2e8f0", thickness=0.9)

        # 2) Draw padded obstacle AABBs (coral dashed inflation envelopes)
        for bx0, by0, bx1, by1 in dbg["padded_boxes"]:
            cx0, cy0 = max(6.0, bx0), max(6.0, by0)
            cx1, cy1 = min(W - 6.0, bx1), min(H - 34.0, by1)
            if cx1 > cx0 and cy1 > cy0:
                out.addLinePath(
                    [(cx0, cy0), (cx1, cy0), (cx1, cy1), (cx0, cy1)],
                    color="#f87171", thickness=1.2, closed=True, fill="#fef2f2", opacity=0.48, dashed=True,
                )

        # 3) Mount the live Flow SVG contents right on top
        f_defs, f_body, _ = f._renderParts()
        out.defs.extend(f_defs)
        out.contents.extend(f_body)

        # 4) Highlight extended stubs s1, s2 (amber diamonds) and simplified Dijkstra vertices (emerald dots)
        for sx, sy in (dbg["s1"], dbg["s2"]):
            out.addCircle(sx, sy, 4.6, color="#f59e0b", border="#0f172a", thickness=1.2)
        for vx, vy in pts[1:-1]:
            out.addCircle(vx, vy, 4.0, color="#10b981", border="#064e3b", thickness=1.2)

        out.addRectangle(26, W - 24, 12, H - 31, color="#f1f5f9", border="#cbd5e1", thickness=1, corner_radius=6)
        out.addText(
            f"Hanan Grid: |X|={len(xs)} × |Y|={len(ys)} ({dbg['n_states']} directional states)  ·  "
            f"stub={stub_px:.0f} px  ·  Highlighted edge: {bends} bends, length={plen:.1f} px  ·  "
            f"Amber = AABB-cleared stubs (s1, s2), Green = simplified vertices",
            W / 2, H - 18, size=10.8, color="#1e293b", anchor="middle", baseline="middle",
        )
        return out

    # Clean production view with compact telemetry bar
    f.addRectangle(26, W - 24, 12, H - 31, color="#f8fafc", border="#e2e8f0", thickness=1, corner_radius=6)
    f.addText(
        f"Clean Production SVG  ·  Hanan grid underneath: |X|={len(dbg['xs'])} × |Y|={len(dbg['ys'])} "
        f"({dbg['n_states']} states)  ·  stub={stub_px:.0f} px  ·  Highlighted route: {bends} bends, {plen:.1f} px",
        W / 2, H - 18, size=10.8, color="#334155", anchor="middle", baseline="middle",
    )
    return f


def build_hanan_explorer() -> DataFramePlots:
    """Create a DataFramePlots interactive Hanan-grid explorer with dropdowns and a live stub slider."""
    rows: list[dict[str, Any]] = []
    for scenario in (
        "1. Chicane Maze (2 Blockers)",
        "2. Parallel Channel Separation (3 Trunks)",
        "3. Non-Member Subgraph Group Detour",
    ):
        for view_mode in (
            "Diagnostic: Hanan Grid + Padded AABBs + Dijkstra Vertices",
            "Clean: Production Rendered Flow",
        ):
            for stub_px in (12, 20, 28, 36):
                rows.append({
                    "scenario": scenario,
                    "view_mode": view_mode,
                    "stub_px": stub_px,
                    "dummy_x": 0,
                    "dummy_y": 0,
                })
    return DataFramePlots(
        rows,
        keys=("scenario", "view_mode", "stub_px"),
        x="dummy_x",
        y="dummy_y",
        sliders=["stub_px"],
        labels={"scenario": "Routing Scenario", "view_mode": "Overlay Mode", "stub_px": "Stub Length (px)"},
        render=render_hanan_panel,
        width=860,
        height=355,
    )


# ---------------------------------------------------------------------------
# Section 6 Figure: Pass 2 Global Label Placement & Corridor Pocket Discovery
# ---------------------------------------------------------------------------
def build_label_placement_figure() -> Flow:
    """Showcase Pass 2 label features: pocket discovery, outward loop sides, wide KaTeX lift, and halos."""
    f = Flow(style=FlowStyle.theme("ocean", text_size=12, edge_text_size=11), background="white")
    f.addGrid(
        [
            [
                {"id": "ing", "label": "Ingest Stream", "shape": "stadium"},
                ("val", "Schema Gate"),
                ("fe", "Feature Join"),
                {"id": "post", "label": "Posterior Solve", "shape": "rectangle"},
            ],
            [
                None,
                {"id": "dlq", "label": "Quarantine", "shape": "parallelogram", "color": "#fef2f2", "border": "#dc2626"},
                ("cache", "State Cache"),
                {"id": "emit", "label": "Commit Plan", "shape": "stadium"},
            ],
        ],
        uniform_size=False,
        col_gap=[62, 74, 86],
        row_gap=64,
        connect=False,
    )
    f.addElbowEdge("ing", "val", label="events")
    # Unbreakable KaTeX math wider than gap -> lifted cleanly or spaced collision-free
    f.addElbowEdge("fe", "post", label="$p(\\theta \\mid \\mathcal{D}) \\propto \\mathcal{L}(\\mathcal{D}\\mid\\theta)\\pi(\\theta)$")
    f.addElbowEdge("val", "fe", label="valid batch")
    f.addElbowEdge("val", "dlq", label="malformed payload", color="#dc2626", dashed=True)
    f.addElbowEdge("fe", "cache", label="lookup")
    f.addElbowEdge("post", "emit", label="optimal $(s, S)$")
    # Long horizontal trunk running across inter-row corridor -> discovers open inter-column pocket!
    f.addElbowEdge("emit", "ing", label="nightly calibration feedback", color="#0284c7", dashed=True)
    return f


# ---------------------------------------------------------------------------
# Section 7 Interactive Sugiyama DAG Explorer + Swimlanes + Scaling Benchmark
# ---------------------------------------------------------------------------
def render_dag_explorer_panel(key: dict[str, Any], _rows: dict[str, list[Any]]) -> Canvas:
    """Render an automatic 5-phase Sugiyama addDag layout across topologies and flow directions."""
    topo = str(key["topology"])
    direction = str(key["direction"]).split()[0]  # "LR" or "TB"
    f = Flow(style=FlowStyle.theme("ocean", text_size=11.5, edge_text_size=10.5), background="white")

    if topo.startswith("1."):
        # Cyclic ML feature/training architecture with skip-rank arcs & declarative groups
        f.addDag(
            nodes=[
                {"id": "raw", "label": "Raw Events", "shape": "stadium", "group": "Ingress"},
                {"id": "qc", "label": "Drift OK?", "shape": "diamond", "group": "Ingress"},
                {"id": "fe", "label": "Feature Store", "group": "Core Modeling"},
                {"id": "fit", "label": "Fit $\\theta^*$", "group": "Core Modeling"},
                {"id": "cal", "label": "Conformal\nCalibrate", "group": "Core Modeling"},
                {"id": "dlq", "label": "Alert Oncall", "shape": "parallelogram", "color": "#fef2f2", "border": "#dc2626"},
                {"id": "srv", "label": "Serve Policy", "shape": "stadium"},
            ],
            edges=[
                ("raw", "qc", "batch"),
                ("qc", "fe", "Yes"),
                ("qc", "dlq", {"label": "No", "color": "#dc2626", "dashed": True}),
                ("fe", "fit", "$X, y$"),
                ("fit", "cal", "residuals"),
                ("fe", "cal", {"label": "skip-rank covariates", "color": "#0284c7"}),
                ("cal", "srv", "$[q_{10}, q_{90}]$"),
                ("cal", "fit", {"label": "re-weight (FAS cycle)", "color": "#d97706", "dashed": True}),
            ],
            groups=[
                {"label": "Ingress Tier", "nodes": ["raw", "qc"], "header_band": True},
                {"label": "Core Modeling", "nodes": ["fe", "fit", "cal"], "header_band": True},
            ],
            direction=direction,  # type: ignore[arg-type]
        )
    else:
        # Compiler SSA diamond cascade with floating late-joining source (slack tightening!)
        f.addDag(
            nodes=[
                {"id": "entry", "label": "Entry Block", "shape": "stadium"},
                {"id": "br", "label": "Loop Guard\n$i < N$?", "shape": "diamond"},
                {"id": "fast", "label": "SIMD Vector\nBody"},
                {"id": "slow", "label": "Scalar Tail\nFallback"},
                {"id": "const", "label": "Target SIMD\nMask Table", "shape": "parallelogram"},
                {"id": "phi", "label": "SSA $\\phi$-Merge"},
                {"id": "ret", "label": "Exit / Return", "shape": "stadium"},
            ],
            edges=[
                ("entry", "br", "init"),
                ("br", "fast", "aligned"),
                ("br", "slow", "unaligned"),
                ("const", "fast", "late source"),
                ("fast", "phi", "v_acc"),
                ("slow", "phi", "s_acc"),
                ("phi", "br", {"label": "back-edge $i+1$", "dashed": True, "color": "#d97706"}),
                ("br", "ret", {"label": "exit", "color": "#059669"}),
            ],
            direction=direction,  # type: ignore[arg-type]
        )
    return f


def build_dag_explorer() -> DataFramePlots:
    """Interactive DataFramePlots explorer for Sugiyama addDag topologies & orientations."""
    rows = []
    for topo in (
        "1. Cyclic ML Pipeline + Subgroups + Skip-Rank Dummy Corridor",
        "2. Compiler SSA Loop + Slack-Tightened Floating Source",
    ):
        for direction in ("LR (Left-to-Right)", "TB (Top-to-Bottom)"):
            rows.append({"topology": topo, "direction": direction, "x": 0, "y": 0})
    return DataFramePlots(
        rows,
        keys=("topology", "direction"),
        x="x",
        y="y",
        labels={"topology": "Graph Topology", "direction": "Sugiyama Direction"},
        render=render_dag_explorer_panel,
        width=840,
        height=380,
    )


def build_swimlane_diagram() -> Flow:
    """Build a cross-functional 3-tier swimlane diagram with auto-ranked stages and cross-lane routing."""
    sw = Flow(style=FlowStyle.theme("slate", text_size=12, edge_text_size=10.5), background="white")
    sw.addSwimlanes(
        [
            ("API Gateway", [("req", "POST /replenish"), ("auth", "Verify mTLS"), None, ("resp", "202 Accepted")]),
            ("Policy Engine", [None, ("pmf", "Convolve PMF"), ("opt", "Solve $(s, S)$"), None]),
            ("ERP Ledger", [None, None, ("tx", "Write Order"), ("cdc", "Emit Outbox")]),
        ],
        edges=[
            ("req", "auth", "HTTPS"),
            ("auth", "pmf", "SKU state"),
            ("pmf", "opt", "$P(D_L \\le y)$"),
            ("opt", "tx", "commit"),
            ("tx", "cdc", "WAL"),
            ("cdc", "resp", {"label": "async receipt", "color": "#0284c7", "dashed": True}),
        ],
        orientation="horizontal",
        lane_gap=6,
    )
    return sw


def build_routing_benchmark_plot() -> tuple[Plot, list[dict[str, Any]]]:
    """Measure live routing execution time in Python across increasing graph complexity."""
    edge_counts = [6, 12, 20, 30, 42, 56]
    incremental_ms: list[float] = []
    batch_ms: list[float] = []
    dag_ms: list[float] = []
    rows_out: list[dict[str, Any]] = []

    for m_edges in edge_counts:
        n_cols = max(3, int(math.ceil(math.sqrt(m_edges))))
        n_rows = max(2, int(math.ceil(m_edges / n_cols)) + 1)
        n_nodes = n_rows * n_cols
        pairs: list[tuple[str, str]] = []
        for idx in range(n_nodes):
            r, c = divmod(idx, n_cols)
            if c + 1 < n_cols and len(pairs) < m_edges:
                pairs.append((f"v{idx}", f"v{idx + 1}"))
            if r + 1 < n_rows and len(pairs) < m_edges:
                pairs.append((f"v{idx}", f"v{idx + n_cols}"))
            if c + 2 < n_cols and len(pairs) < m_edges:
                pairs.append((f"v{idx}", f"v{idx + 2}"))  # obstacle-detour skip edge!
        pairs = pairs[:m_edges]

        # 1) Incremental addElbowEdge (re-slotting on every call)
        t0 = time.perf_counter()
        f_inc = Flow(420, 760, style=FlowStyle.theme("ocean"), background="white")
        for idx in range(n_nodes):
            r, c = divmod(idx, n_cols)
            f_inc.addNode(f"v{idx}", 70 + c * 110, 60 + r * 85, label=f"N{idx}")
        for u, v in pairs:
            f_inc.addElbowEdge(u, v, label="e")
        t_inc = (time.perf_counter() - t0) * 1000.0

        # 2) Deferred single-pass with flow.batch():
        t0 = time.perf_counter()
        f_bat = Flow(420, 760, style=FlowStyle.theme("ocean"), background="white")
        with f_bat.batch():
            for idx in range(n_nodes):
                r, c = divmod(idx, n_cols)
                f_bat.addNode(f"v{idx}", 70 + c * 110, 60 + r * 85, label=f"N{idx}")
            for u, v in pairs:
                f_bat.addElbowEdge(u, v, label="e")
        t_bat = (time.perf_counter() - t0) * 1000.0

        # 3) Full 5-phase Sugiyama addDag (cycle check + ranking + barycenter + PAV + batch routing)
        t0 = time.perf_counter()
        f_dag = Flow(style=FlowStyle.theme("ocean"), background="white")
        f_dag.addDag(
            nodes=[f"v{idx}" for idx in range(n_nodes)],
            edges=[(u, v, "e") for u, v in pairs],
            direction="LR",
        )
        t_dag = (time.perf_counter() - t0) * 1000.0

        incremental_ms.append(round(t_inc, 2))
        batch_ms.append(round(t_bat, 2))
        dag_ms.append(round(t_dag, 2))
        rows_out.append({
            "Edges": m_edges,
            "Nodes": n_nodes,
            "Batch (ms)": t_bat,
            "Sugiyama addDag (ms)": t_dag,
            "Incremental (ms)": t_inc,
            "Batch Speedup": t_inc / max(t_bat, 0.05),
        })

    p = Plot(360, 740, style=PlotStyle.theme("ocean", base_size=12.5), background="white")
    p.easyAxes(directed=False, grid=True, ticks_per_unit=0.016)
    p.addPlot(edge_counts, batch_ms, thickness=2.5, marker="circle", label="with flow.batch() (single-pass)")
    p.addPlot(edge_counts, dag_ms, thickness=2.5, marker="square", label="flow.addDag() (5-phase Sugiyama + batch)")
    p.addPlot(edge_counts, incremental_ms, thickness=2.3, dashed=True, marker="cross", label="Incremental addElbowEdge (per-edge replay)")
    p.addAxisLabels("Routed Elbow Edges (with skip-node obstacle detours)", "Wall-Clock Time (ms)")
    p.addTitle("Empirical Routing Latency: Single-Pass Batch vs. Incremental Replay")
    p.addLegend(anchor="NW")
    return p, rows_out


# ---------------------------------------------------------------------------
# Assemble the Complete HtmlReport Monograph
# ---------------------------------------------------------------------------
def build_report() -> HtmlReport:
    """Compile the full technical report explaining svgflow.Flow & edge routing."""
    report = HtmlReport(
        "Inside `svgflow.Flow`: Geometry, Auto-Layout & Automatic Edge Routing",
        description=(
            "A complete algorithmic walkthrough of `Flow`'s analytical node geometry, "
            "two-pass Hanan-grid Dijkstra orthogonal router, collision-free label solver, "
            "and 5-phase Sugiyama DAG engine"
        ),
        footer="SvgFlow Architecture Monograph · Pure-Python + NumPy Vector Layout Engine",
        theme="ocean",
        numbering="section",
        toc="auto",
        toc_title="Flow Internals",
        math=True,
        max_width="auto",
    )

    report.addReferences({
        "hanan1966": (
            "Hanan, M. (1966). On Steiner's Problem with Rectilinear Distance. "
            "SIAM Journal on Applied Mathematics, 14(2), 255–265.",
            "https://doi.org/10.1137/0114025",
        ),
        "dijkstra1959": (
            "Dijkstra, E. W. (1959). A Note on Two Problems in Connexion with Graphs. "
            "Numerische Mathematik, 1, 269–271.",
            "https://doi.org/10.1007/BF01386390",
        ),
        "sugiyama1981": (
            "Sugiyama, K., Tagawa, S., & Toda, M. (1981). Methods for Visual Understanding "
            "of Hierarchical System Structures. IEEE Transactions on Systems, Man, and Cybernetics, 11(2), 109–125.",
            "https://doi.org/10.1109/TSMC.1981.4308636",
        ),
        "eades1993": (
            "Eades, P., Lin, X., & Smyth, W. F. (1993). A Fast and Effective Heuristic "
            "for the Feedback Arc Set Problem. Information Processing Letters, 47(6), 319–323.",
            "https://doi.org/10.1016/0020-0190(93)90079-O",
        ),
        "ayer1955": (
            "Ayer, M., Brunk, H. D., Ewing, G. M., Reid, W. T., & Silverman, E. (1955). "
            "An Empirical Distribution Function for Sampling with Incomplete Information "
            "(Pool-Adjacent-Violators Isotonic Regression). Annals of Mathematical Statistics, 26(4), 641–647.",
            "https://doi.org/10.1214/aoms/1177728423",
        ),
        "liang1984": (
            "Liang, Y.-D., & Barsky, B. A. (1984). A New Concept and Method for Line Clipping. "
            "ACM Transactions on Graphics, 3(1), 1–22.",
            "https://doi.org/10.1145/357332.357333",
        ),
        "dwyer2006": (
            "Dwyer, T., Marriott, K., & Stuckey, P. J. (2006). Fast Node Overlap Removal (VPSC). "
            "Proc. 13th Int. Symp. Graph Drawing (GD 2005), LNCS 3843, 153–164.",
            "https://doi.org/10.1007/11618058_15",
        ),
        "wybrow2010": (
            "Wybrow, M., Marriott, K., & Stuckey, P. J. (2010). Orthogonal Connector Routing. "
            "Proc. 17th Int. Symp. Graph Drawing (GD 2009), LNCS 5849, 219–231.",
            "https://doi.org/10.1007/978-3-642-11805-0_22",
        ),
    })

    # =========================================================================
    # SECTION 1: ARCHITECTURAL OVERVIEW & REPLAY STATE MACHINE
    # =========================================================================
    report.addSection("Architectural Overview & Replay State Machine", label="sec:arch")
    report.addKpis([
        ("6 Shapes", "Closed-Form Perimeters", "Exact ray & transverse port formulas", "accent"),
        ("2-Pass", "Global Elbow Engine", "Pass 1: polylines · Pass 2: all labels", "positive"),
        ("2·|X|·|Y|", "Flat Dijkstra States", "Bisect-sliced Hanan grid + bend costs", "neutral"),
        ("5-Phase", "Sugiyama DAG Engine", "FAS + slack ranks + barycenter + PAV", "positive"),
    ])
    report.addText([
        "Unlike browser-dependent diagramming libraries (such as Mermaid or Cytoscape.js) that wait for a live "
        "DOM to measure text boxes and route arrows at page load, `svgflow.Flow` (`svgflow/flow.py` and `svgflow/_flow_layouts.py`) "
        "computes **every glyph width, KaTeX formula box, port slot, obstacle detour, and label coordinate "
        "deterministically in pure Python** using only the standard library and NumPy. The exact same geometric "
        "layout powers standalone `.svg` files, Inkscape `.pdf`/`.png` exports, `Figure` panels, `HtmlReport` "
        "documents, and `Presentation` slide decks.",
        "Because users build diagrams incrementally—often adding a backward feedback loop after placing a row of "
        "boxes, or calling `addNode` / `addGroup` *after* earlier `addElbowEdge` calls—`Flow` cannot treat orthogonal "
        "edges as fire-and-forget SVG strings. Instead, it combines an append-only `Canvas` SVG buffer (`self.contents`) "
        "with a **recorded elbow-operation replay machine** summarized in {ref:fig:arch-flow} and {ref:tbl:state-buffers}.",
    ])

    report.addFigure(
        build_architecture_flow(),
        caption="End-to-end execution pipeline of `svgflow.Flow` (rendered automatically via `Flow.addDag` + `addGroup`).",
        label="fig:arch-flow",
        full_width=True,
    )

    report.addSubsection("Incremental In-Place Splicing vs. Single-Pass Batching", label="sec:replay")
    report.addText([
        "Every call to `addElbowEdge(u, v, ...)` appends a mutable record dictionary to `self._elbow_records` "
        "storing its original port constraints (`orig_from_port`, `orig_to_port`), resolved ports, assigned face "
        "slot `(slot_idx, slot_count)`, polyline `points`, axis-aligned `segments`, and slice indices "
        "`[content_start : content_end]` inside `self.contents`:",
        "1. **Incremental mode (`_batch_depth == 0`)**: Adding a new elbow edge immediately recomputes `_computePortSlots()` "
        "across all records. In **Pass 1**, only edges whose `(slot_idx, slot_count)` changed (e.g., a second edge "
        "just joined an East face that previously held one edge) re-run `_computeElbowPoints`; unchanged polylines "
        "are kept verbatim. In **Pass 2** (`_syncElbowMarkupAndLabels`), label placement re-runs only for edges whose "
        "polyline changed or whose cached label bounding box `cached_lbl_tb` is intersected by a newly added arrow "
        "segment, splicing updated `<path>` and `<text>` markup directly into `self.contents[c0:c1]`.",
        "2. **Late obstacles (`addNode` / `addGroup` after edges)**: If a node or subgraph container is added *after* "
        "elbow edges already exist, `_rebuildAllElbows()` invalidates cached routes and re-runs port selection, "
        "slotting, Hanan-grid routing, and label placement so earlier arrows automatically detour around the new obstacle.",
        "3. **Deferred single-pass mode (`with flow.batch():`)**: Increments `_batch_depth` (used internally by "
        "`addRow`, `addColumn`, `addGrid`, `addDag`, and `addSwimlanes`). Inside a batch block, `addElbowEdge` may "
        "even be called *before* `addNode`; routing executes once in a single global pass when the outermost `with` block exits.",
        "4. **Non-destructive viewBox shifting (`_syncFlowBounds`)**: When an upward self-loop or wide outward label "
        "extends into negative canvas coordinates ($x < 0$ or $y < 0$), `Flow` never rewrites already-emitted SVG "
        "strings. Instead, it computes $(d_x, d_y) = (\\text{outer\\_pad} - x_{\\min},\\; \\text{outer\\_pad} - y_{\\min})$, "
        "expands `(self.width, self.height)`, and wraps the body in `<g transform=\"translate(dx dy)\">` at `_renderParts()` time.",
    ])

    report.addTable(
        {
            "Internal Buffer": [
                "`self.nodes`",
                "`self.groups` / `self._groups`",
                "`self._elbow_records`",
                "`self._static_edge_segs`",
                "`self._static_label_boxes`",
                "`self._pair_edge_curvatures`",
                "`self._left_shift_x` / `_top_shift_y`",
            ],
            "Type & Granularity": [
                "`dict[str, dict]`",
                "`dict` / `list[dict]`",
                "`list[dict[str, Any]]`",
                "`list[(Point, Point)]`",
                "`list[(x0, y0, x1, y1)]`",
                "`dict[(u, v), list[float]]`",
                "`float, float` (px)",
            ],
            "Role in Layout & Routing": [
                "Stores center $(x_c, y_c)$, shape type, dimensions $(w, h, r, r_x, a, b)$, and polygon vertices.",
                "Subgraph & swimlane containers; area-sorted into background behind nodes/edges.",
                "Mutable state records for all `addElbowEdge` calls (ports, slots, points, `contents` slice, cache).",
                "Discretized line/Bezier chords from `addEdge` & `addSelfEdge` so elbow edges/labels avoid them.",
                "Placed bounding boxes of straight/curved/self-loop labels & group headers for collision checks.",
                "Tracks signed curvatures per unordered pair $\\{u, v\\}$ to separate parallel/bidirectional lenses.",
                "Global `<g transform='translate(dx dy)'>` shift when loops or labels overflow negative coords.",
            ],
            "Invalidation Trigger": [
                "`addNode` (triggers `_rebuildAllElbows` if edges exist)",
                "`addGroup` / `addSwimlanes`",
                "`addElbowEdge` or `batch()` exit",
                "`addEdge` / `addSelfEdge`",
                "`addEdge` / `addSelfEdge` / `addGroup`",
                "`addEdge`",
                "`_syncFlowBounds` on every geometry change",
            ],
        },
        caption="Core internal state buffers maintained by `svgflow.Flow`.",
        label="tbl:state-buffers",
        lines="booktabs",
    )

    # =========================================================================
    # SECTION 2: ANALYTICAL NODE GEOMETRY & BALANCED WRAPPING
    # =========================================================================
    report.addSection("Analytical Node Geometry & Binary-Search Wrapping", label="sec:geometry")
    report.addText([
        "Every node in `Flow` is anchored by its **center coordinate** $(x_c, y_c)$ (`Flow(height, width)` takes "
        "`height` first and `width` second, while `addNode(id, x, y)` takes standard horizontal `x` and vertical `y`). "
        "Before any edge can attach to a node, `_computeNodeGeometry` resolves two problems in pure Python: "
        "compact multi-line text wrapping (`_wrapNodeLabel`) and closed-form perimeter parameterization (`_getIntersectionWithContainer`).",
    ])

    report.addSubsection("9-Step Binary-Search Label Contraction (`_wrapNodeLabel`)", label="sec:wrapping")
    report.addText([
        "When a node has `shape='auto'` and a long single-line label, wrapping greedily at `max_node_width` "
        "($\\max(185,\\; 13 \\cdot \\text{text\\_size})\\text{ px}$) produces top-heavy boxes where line 1 stretches to "
        "the full limit and line 2 holds a single short orphan word, wasting horizontal space across the entire row or column.",
        "Instead, `_wrapNodeLabel` first runs `_wrap_text_math_aware` (which treats inline `$...$` KaTeX spans and "
        "`{cite:key}` tokens as indivisible atoms) at $W_{\\max}$ to determine the minimum line count $k$. Whenever "
        "$k > 1$, it executes **9 iterations of binary search** over $[W_{\\text{raw}}/k,\\; W_{\\max}]$ ({ref:eq:wrap-bsearch}) "
        "to find the narrowest wrap width $W^*$ that does not increase the line count above $k$, equalizing line lengths "
        "to sub-pixel precision ($< 0.2\\text{ px}$):",
    ])
    report.addEquation(
        r"W^* = \min \Bigl\{\, W \in \bigl[\,\max(24,\, W_{\text{raw}} / k),\; W_{\max}\,\bigr] \;:\; \bigl|\operatorname{wrap}(\text{label},\, W)\bigr| \le k \,\Bigr\}",
        caption="Binary-search balanced width contraction in `Flow._wrapNodeLabel`.",
        label="eq:wrap-bsearch",
    )

    report.addSubsection("Closed-Form Boundary Ray-Casting & Transverse Projections", label="sec:raycast")
    report.addText([
        "Given a ray leaving node center $(x_c, y_c)$ at angle $\\theta$ (`E=0°`, `S=90°`, `W=180°`, `N=270°` in "
        "SVG's $y$-down coordinate frame) with unit vector $\\vec{u} = (u_x, u_y) = (\\cos\\theta, \\sin\\theta)$, "
        "`_getIntersectionWithContainer` computes the exact outline intersection $P(\\theta) = (x_c, y_c) + t(\\theta)\\vec{u}$ "
        "analytically ({ref:eq:ray-shapes}, {ref:tbl:shapes}, and {ref:fig:shapes-anatomy}). On rounded rectangles and "
        "stadium pills ($r_x > 0$), whenever the flat AABB hit falls inside one of the four corner quadrants "
        "($|\\Delta x| > w/2 - r_x$ and $|\\Delta y| > h/2 - r_x$), `Flow` solves the exact quadratic ray-circle "
        "intersection against that quadrant's arc center $(c_x, c_y) = (x_c \\pm (w/2 - r_x),\\, y_c \\pm (h/2 - r_x))$ "
        "so diagonal arrows never float in empty space outside rounded corners!",
    ])
    report.addEquation(
        [
            r"t_{\text{diamond}}(\theta) = \frac{1}{\dfrac{2|u_x|}{w} + \dfrac{2|u_y|}{h}}, \qquad "
            r"t_{\text{ellipse}}(\theta) = \frac{a b}{\sqrt{(b u_x)^2 + (a u_y)^2}}",
            r"t_{\text{corner}}(\theta) = -(\vec{f}\cdot\vec{u}) + \sqrt{(\vec{f}\cdot\vec{u})^2 - \bigl(\|\vec{f}\|^2 - r_x^2\bigr)}, "
            r"\quad \vec{f} = (x_c - c_x,\; y_c - c_y)",
        ],
        caption="Closed-form polar ray distances for diamonds ($L_1$ ball), ellipses, and rounded-rectangle / stadium corner arcs.",
        label="eq:ray-shapes",
    )

    report.addFigure(
        build_geometry_anatomy_figure(),
        caption="Left: analytical ray intersections $P(\\theta)$ (red) and 3-slot East ports (green) across all 6 node shapes. Right: greedy vs. binary-search balanced wrapping.",
        label="fig:shapes-anatomy",
        full_width=True,
    )

    report.addTable(
        {
            "Shape": ["`rectangle`", "`stadium`", "`diamond`", "`circle`", "`ellipse`", "`parallelogram`"],
            "Auto-Sizing Law (from padded box $w_b \\times h_b$)": [
                "$w = w_b,\\; h = h_b$ (corner radius $r_x$, default `10` in auto-layouts)",
                "$h = h_b,\\; w = \\max\\bigl(h,\\, w_b + 2(r_c - \\sqrt{r_c^2 - (h_t/2)^2})\\bigr)$",
                "$w = 1.86\\,w_b,\\; h = 1.86\\,h_b$ (wraps at $0.72\\,W_{\\max}$)",
                "$r = \\tfrac{1}{2}\\sqrt{w_b^2 + h_b^2}$ (circumscribes text box)",
                "$a = w_b / \\sqrt{2},\\; b = h_b / \\sqrt{2}$ (inscribed rectangle)",
                "$h = h_b,\\; v = w_b/2,\\; u = v + 0.28\\,h_b$ (diagonals $d_1, d_2, \\alpha$)",
            ],
            "Ray Intersection (`_getIntersectionWithContainer`)": [
                "Slab $\\min(t_x, t_y)$ + exact quadratic corner-circle arc hit when $r_x > 0$",
                "Rounded rectangle with semicircular cap $r_x = \\min(w, h)/2$",
                "Closed-form $L_1$ norm ball: $t = 1 / (2|u_x|/w + 2|u_y|/h)$",
                "Polar constant radius: $(x_c + r\\,u_x,\\; y_c + r\\,u_y)$",
                "Polar ellipse radius: $r(\\theta) = ab / \\sqrt{(b u_x)^2 + (a u_y)^2}$",
                "Convex polygon ray-segment intersection across 4 skewed edges",
            ],
            "Shared-Port Spreading (`_portPointWithSlot`)": [
                "Linearly spaced along flat span $\\pm(h/2 - 0.80\\,r_x)$",
                "Follows exact circular cap arc $\\Delta x = (w/2 - r_c) + \\sqrt{r_c^2 - \\Delta y^2}$",
                "Radius-adaptive angular fan around cardinal pole ($\\ge 11\\text{ px}$ gap)",
                "Radius-adaptive $\\arcsin$ angular fan clamped to $\\pm 40^\\circ$",
                "Radius-adaptive angular fan projected onto ellipse perimeter",
                "Linearly interpolated along slanted `E`/`W` or horizontal `N`/`S` edge",
            ],
        },
        caption="Geometric sizing, ray-casting, and multi-edge port slotting laws across all 6 `Flow` node shapes.",
        label="tbl:shapes",
        lines="booktabs",
    )

    # =========================================================================
    # SECTION 3: CURVED, PARALLEL & SELF-LOOP EDGES
    # =========================================================================
    report.addSection("Curved Lenses, Self-Loops & Arrowhead Trimming", label="sec:curved")
    report.addText([
        "For non-orthogonal graphs (such as state machines, Markov chains, and factor graphs), `Flow` provides "
        "`addEdge` (straight or quadratic Bezier arcs) and `addSelfEdge` (cubic Bezier self-loops), illustrated "
        "in {ref:fig:curved-loops}.",
        "1. **Automatic Bidirectional & Parallel Lens Separation (`_pair_edge_curvatures`)**: `Canvas._perpUnit(x1, y1, x2, y2)` "
        "canonicalizes the chord normal so that `curvature > 0` bends horizontal edges upward regardless of whether "
        "the edge runs $u \\to v$ or $v \\to u$. Without coordination, calling `addEdge('A', 'B', curvature=34)` "
        "and `addEdge('B', 'A', curvature=34)` would bend both arcs onto the exact same curve! `Flow` tracks active "
        "curvatures per unordered pair $\\{\\min(u, v), \\max(u, v)\\}$: whenever a new edge comes within $12\\text{ px}$ "
        "of an existing curvature on that pair, nonzero curvature automatically flips sign ($c \\leftarrow -c$), "
        "while parallel `curvature=0` edges escalate through $(\\pm 36, \\pm 64, \\pm 92)\\text{ px}$ into symmetric lenses.",
        "2. **Outline Re-Projection & Static Chord Registration**: For $c \\neq 0$, `addEdge` offsets control point "
        "$C = M + c\\,\\hat{n}$ from the center-to-center midpoint $M$, casts rays $(x_1, y_1) \\to C$ and $(x_2, y_2) \\to C$ "
        "to locate true boundary endpoints $A_1, A_2$, and discretizes the quadratic Bezier $Q(A_1, C, A_2)$ into "
        "6 chords inside `self._static_edge_segs` so subsequent `addElbowEdge` routes and labels treat curved arcs as obstacles.",
        "3. **Cardinal Face Self-Loops (`addSelfEdge`)**: Passing `port='N'|'S'|'E'|'W'` maps to $60^\\circ$ angular "
        "spreads around that pole. On non-circular shapes (especially wide rectangles or skewed parallelograms), "
        "raw center-angle rays near `N` or `S` would spread too wide or drift asymmetrically; `addSelfEdge` projects "
        "attachment points via `_portPointAtTransverse` centered on the actual flat/skewed face, scales cubic Bezier "
        "handles $C_1 = P_1 + L\\vec{u}_1,\\; C_2 = P_2 + L\\vec{u}_2$ with $L = \\text{size} / (0.75\\max(\\|\\vec{u}_1 + \\vec{u}_2\\|, 0.5))$, "
        "and anchors the label just outside the exact $t=0.5$ cubic apex $\\tfrac{1}{8}P_1 + \\tfrac{3}{8}C_1 + \\tfrac{3}{8}C_2 + \\tfrac{1}{8}P_2$.",
        "4. **de Casteljau Arrowhead Stroke Backoff (`_trimBezier`)**: If a thick stroke terminates right at the "
        "arrowhead tip $(x_2, y_2)$, its rectangular stroke cap protrudes through the sharp triangle point. "
        "`Canvas._trimBezier` subdivides line, quadratic, or cubic Bezier segments via **de Casteljau's algorithm** "
        "to back the stroke endpoint off by `line_back` while orienting the `<use>` marker along the exact terminal tangent.",
    ])

    report.addFigure(
        build_curved_and_loops_figure(),
        caption="Left: auto-separated bidirectional & parallel Bezier lenses. Center: transverse-centered self-loops on a 62° parallelogram. Right: de Casteljau stroke trimming.",
        label="fig:curved-loops",
        full_width=True,
    )

    # =========================================================================
    # SECTION 4: THE TWO-PASS ORTHOGONAL ELBOW ROUTER
    # =========================================================================
    report.addSection("Pass 1: Port Optimization, $1/\\Delta$ Nesting & VPSC Port QP", label="sec:elbow")
    report.addText([
        "Orthogonal (`addElbowEdge`) routing is decomposed into **six geometric stages** across Pass 1 (polyline synthesis "
        "in `flow.py` + `_flow_vpsc.py`) and Pass 2 (global label optimization). Before running any grid search, Stages 1–3 "
        "choose optimal exit/entry faces, order shared-face slots without crossings, and solve a global **VPSC quadratic program** "
        "{cite:dwyer2006} for exact corner-safe port coordinates and 2-point straight alignments.",
    ])

    report.addSubsection("Stage 1: Multi-Objective Port-Pair Selection (`_chooseElbowPorts`)", label="sec:ports")
    report.addText([
        "When `from_port` or `to_port` is omitted (`None`), `_autoPorts(u, v)` picks the natural dominant-axis facing "
        "pair: `('E', 'W')` / `('W', 'E')` when $|\\Delta x| \\ge |\\Delta y|$, or `('S', 'N')` / `('N', 'S')` vertically "
        "(with an asymmetric backward-diagonal rule: when $\\Delta x < 0$ and $|\\Delta y| \\ge 0.5|\\Delta x|$, vertical "
        "`S→N` / `N→S` ports are preferred immediately so backward diagonal feedback arrows do not cram into horizontal corridors).",
        "**Fast $O(1)$ exit with prospective slotting & capacity check**: `_chooseElbowPorts` predicts the topological slot "
        "`_prospectiveSlot` each endpoint would occupy on `(f0, t0)`, checks face capacity (`_faceOverflow` at $10.5\\text{ px}$ "
        "slot spacing), and tests single-edge closed-form QP straightening (`_flow_vpsc.straight_chord`) or `_routeOrthogonal`. "
        "If it hits zero nodes, overlaps zero prior trunks, has zero crossings, causes zero face overflow, and is not a "
        "`same_row_backward_tight` feedback edge (a same-row $\\Delta x < 0$ edge whose inter-node gap is narrower than "
        "$2.2 \\cdot \\text{stub}$ or narrower than its own label width), `(f0, t0)` is accepted immediately!",
        "**Branch-and-bound candidate search**: Otherwise, `Flow` builds an ordered candidate list of up to 10 `(from_port, to_port)` "
        "pairs (including `('S', 'S')` and `('N', 'N')` U-turn bypasses for horizontal skips/loops, or `('E', 'E')` / `('W', 'W')` "
        "for vertical loops). Candidates whose optimistic Manhattan lower bound already exceeds `best_cost` are pruned "
        "without running Dijkstra; surviving pairs run `_routeWithObstacles` and minimize {ref:eq:port-cost}:",
    ])
    report.addEquation(
        r"J(f, t) = 10^6\,\mathbb{I}_{\text{node}} + 800\,\mathbb{I}_{\text{trunk}} + 180\,N_{\text{cross}} "
        r"+ 55\,N_{\text{shared}} + 45\,N_{\text{bends}} + 0.35\,L_{\text{path}} + 22\,\operatorname{rank}(f,t) "
        r"+ 650\,\mathbb{I}_{\text{tight}} + 420\,N_{\text{overflow}}",
        caption="Multi-objective port-pair cost function minimized by `Flow._chooseElbowPorts`.",
        label="eq:port-cost",
    )

    report.addSubsection("Stage 2: Topological Face Slotting & The $1/\\Delta$ U-Turn Trick (`_computePortSlots`)", label="sec:slotting")
    report.addText([
        "When $m > 1$ auto-routed edges share the same `(node_id, port)` face, attaching all $m$ arrows to the center "
        "pole causes overlapping trunks. `_computePortSlots` groups all endpoints sharing `(node_id, port)` and sorts "
        "them along the face's transverse axis ($\\Delta = y_{\\text{other}} - y_{\\text{here}}$ for `E`/`W`; "
        "$\\Delta = x_{\\text{other}} - x_{\\text{here}}$ for `N`/`S`).",
        "**Why naive $\\Delta$-sorting fails on U-turns**: Consider node `4` in {ref:fig:slotting-voronoi} sending two "
        "backward `S → S` feedback loops left to node `3` ($\\Delta = -180\\text{ px}$) and node `2` ($\\Delta = -360\\text{ px}$). "
        "Sorting directly by $\\Delta$ puts node `2` ($-360$) at the *left* slot of node `4` and node `3` ($-180$) at "
        "the *right* slot—forcing the short inner loop to cross right over the long outer loop! Whenever `from_port == to_port`, "
        "`_computePortSlots` **inverts the sort key to $1 / \\Delta$** ({ref:eq:slot-key}): because $1/(-180) = -0.0056 < 1/(-360) = -0.0028$, "
        "the shorter inner loop claims the inner slot facing its neighbor while outer loops wrap concentrically around it with **zero crossings**.",
    ])
    report.addEquation(
        r"k_{\text{slot}}(u, p \leftrightarrow v, q) = \begin{cases} "
        r"1 / \Delta & \text{if } p = q \text{ and } |\Delta| > 10^{-3} \quad \text{(concentric same-side U-turn nesting)} \\[4pt] "
        r"\Delta & \text{otherwise} \quad (\Delta = y_v - y_u \text{ on E/W},\;\; \Delta = x_v - x_u \text{ on N/S}) "
        r"\end{cases}",
        caption="Topological transverse slot sort key with reciprocal inversion for nested same-side U-turns.",
        label="eq:slot-key",
    )

    report.addSubsection("Stage 3: Joint VPSC Port Placement & 2-Point Straightening (`_flow_vpsc`)", label="sec:voronoi")
    report.addText([
        "Port slotting introduces a subtle coupling problem: if a tall hub node has 3 outgoing `E` slots "
        "connecting to three separate downstream boxes whose single `W` faces sit at $y \\in \\{58, 115, 172\\}$, "
        "independent per-face slot spacing draws unnecessary 4-point Z-jogs even though each downstream box's "
        "flat West wall overlaps the hub's East wall!",
        "Rather than clamping endpoints one edge at a time with ad-hoc heuristics, `_flow_vpsc._solve_port_attachments` "
        "solves a **joint 1D VPSC (Variable Placement with Separation Constraints) quadratic program** {cite:dwyer2006} "
        "via `svgflow.vpsc.solve_vpsc`: every endpoint's transverse coordinate $t_i$ is bounded by its corner-safe flat wall "
        "`_portWallRange` (inset by $\\max(r_x + 3.5,\\, 5.5)\\text{ px}$ on rectangles so arrowhead barbs never intrude onto "
        "rounded corners), separated from neighbors on the same face by hard constraints $t_{i+1} - t_i \\ge 10.5\\text{ px}$, "
        "and pulled toward its natural slot $t_i^0$ with stiffness $w_i \\propto 1 / h_{\\text{wall}}^2$ (with lone endpoints "
        "$1000\\times$ stiffer than placeholder multi-slot guesses). Opposing-face pairs (`E↔W` or `S↔N`) whose walls overlap "
        "share a **single coupled variable**, snapping directly into centered **2-point straight arrows** ({ref:fig:slotting-voronoi}, "
        "bottom-left); if a chord hits an obstacle or over-constrains a face, the tightest shared link is released and VPSC re-solves.",
    ])

    report.addFigure(
        build_slotting_and_voronoi_figure(),
        caption="Top: $1/\\Delta$ reciprocal slot ordering nests 3 concentric feedback loops cleanly. Bottom-left: joint VPSC QP straightens 1-to-3 fan-out arrows onto target centers. Bottom-right: automatic port switching around a direct obstacle.",
        label="fig:slotting-voronoi",
        full_width=True,
    )

    # =========================================================================
    # SECTION 5: HANAN-GRID CONSTRUCTION & FLAT-STATE DIJKSTRA
    # =========================================================================
    report.addSection("Hanan-Grid Construction & Flat-State Dijkstra Search", label="sec:hanan")
    report.addText([
        "When two opposing ports cannot align into a 2-point straight line, `_routeWithObstacles` first evaluates the "
        "closed-form orthogonal template `_routeOrthogonal(p1, d1, p2, d2, stub)` (which transposes vertical starts "
        "`d1[0] == 0` so all 16 port-direction pairs collapse into clean 3-point L-bends, 4-point midpoint Z-bends, "
        "4-point U-turns, or 6-point S-detours). `_routeHitsObstacles` checks every template segment against all other "
        "node AABBs (using $O(1)$ axis-aligned slab tests and general **Liang-Barsky clipping** {cite:liang1984}) and "
        "checks `_collinearOverlapLen > 4 px` within $10\\text{ px}$ of prior routed trunks. If clear, the closed-form "
        "polyline returns immediately.",
        "Whenever an intervening node, non-member `addGroup` container, or occupied prior trunk blocks the template, "
        "`Flow` constructs a dynamic non-uniform **Hanan grid** {cite:hanan1966} and solves an exact bend- and "
        "overlap-penalized shortest-path problem via **Dijkstra's algorithm** {cite:dijkstra1959}.",
    ])

    report.addSubsection("Dynamic Hanan Grid & Bisect-Sliced Cost Tables", label="sec:hanan-grid")
    report.addText([
        "By Hanan's theorem {cite:hanan1966}, optimal rectilinear obstacle-avoiding paths lie on the orthogonal grid "
        "generated by terminal coordinates and obstacle boundary lines—augmented in SvgFlow with corridor midpoints "
        "and parallel channel offsets so multi-edge bundles travel down clean centered lanes:",
        "1. **AABB-Clearing Stubs (`_clear_stub_pt`)**: On a `diamond` or `ellipse`, an off-pole slotted port can lie "
        "recessed *inside* the node's outer axis-aligned bounding box (AABB). `Flow` extends $s_1$ and $s_2$ past the "
        "outer AABB edge by $\\max(6,\\; 0.45 \\cdot \\text{stub})\\text{ px}$ so the search is never trapped inside its own endpoint box, "
        "and places thin $6\\text{ px}$ **stub guard boxes** (`_stub_guard_box`) along $p_1 \\to s_1$ and $s_2 \\to p_2$ so paths "
        "cannot hairpin across their own exit/entry stubs.",
        "2. **Coordinate Generators & Midpoint Enrichment (`_dedup_coords`)**: Collects $s_1, s_2$, their midpoint, "
        "padded bounding lines $(g_{x0}, g_{x1})$ and $(g_{y0}, g_{y1})$ of every node and active group obstacle, plus "
        "$\\pm\\Delta_{\\text{chan}}$ ($\\Delta_{\\text{chan}} = \\max(18,\\; 1.35 \\cdot \\text{edge\\_text\\_size})$) parallel "
        "lanes around every prior horizontal/vertical trunk. Sorting and inserting gap midpoints $\\tfrac{1}{2}(a + b)$ "
        "for every interval $b - a > 12\\text{ px}$ centers routes down open corridors instead of grazing obstacle walls.",
        "3. **$O(|\\text{obs}| + |\\text{segs}|)$ Binary-Search Precomputation**: Rather than testing every obstacle "
        "inside the Dijkstra inner loop, `_routeWithObstacles` precomputes elementary edge-cost arrays `h_cost[ny][nx-1]` "
        "and `v_cost[nx][ny-1]` using `bisect_left` / `bisect_right` index range slicing: obstacle interiors are marked "
        "`-1.0` (impassable), parallel overlap $< 4.8\\text{ px}$ adds hard penalty $+4500 + 4\\ell_{\\text{ov}}$, and "
        "close parallel proximity ($< 0.7\\Delta_{\\text{chan}}$) adds soft lane-repulsion $+75 + 1.5\\ell_{\\text{ov}}$.",
        "4. **Flat-State Directional Encoding**: Each grid vertex $(i_x, i_y)$ has two directional states "
        "$d \\in \\{0\\text{ (horiz)},\\, 1\\text{ (vert)}\\}$ packed into a single integer ({ref:eq:dijkstra-cost}), "
        "eliminating tuple allocations on the binary heap. After reaching `goal_base` or `goal_base + 1`, "
        "`_simplifyPath` merges collinear steps and `_erasePolylineLoops` splices out any accidental self-intersecting "
        "sub-loops.",
        "5. **Global $X$/$Y$ VPSC Corridor Nudging (`_flow_vpsc._nudge_corridors`)**: Once all polylines are routed, "
        "`libavoid`-style corridor nudging {cite:wybrow2010} collects all movable interior vertical segments into one "
        "$X$-axis VPSC QP and all movable interior horizontal segments into one $Y$-axis VPSC QP, enforcing hard "
        "parallel track spacing $\\ge \\max(10,\\; 0.7\\Delta_{\\text{chan}})$, obstacle wall clearance, and minimum "
        "$6\\text{ px}$ adjacent bend legs before `_roundedPathData` emits length-clamped quadratic Bezier corner fillets "
        "$r = \\min(r_c, \\ell_1/2, \\ell_2/2)$.",
    ])
    report.addEquation(
        [
            r"\text{state}(i_x, i_y, d) = (i_x \cdot n_y + i_y)\cdot 2 + d \;\in\; \{0, \dots, 2\,n_x n_y - 1\}",
            r"c(s \to s') = \Delta\ell_e + P_{\text{overlap}}(e) + 60\,\mathbb{I}[d' \neq d] + 60\,\mathbb{I}[s' = s_{\text{goal}} \land d' \neq d_{\text{goal}}]",
        ],
        caption="Flat integer state indexing and directional bend-penalized step cost in `Flow._routeWithObstacles`.",
        label="eq:dijkstra-cost",
    )

    report.addText([
        "Use the interactive explorer in {ref:fig:hanan-explorer} to inspect the live Hanan grid lines (`xs`, `ys`), "
        "inflated coral obstacle AABBs, amber AABB-cleared stubs $(s_1, s_2)$, and emerald simplified Dijkstra vertices "
        "across three routing scenarios—and drag the **Stub Length (`stub_px`)** slider to watch the Hanan grid and "
        "shortest path adapt!",
    ])
    report.addFigure(
        build_hanan_explorer(),
        caption="Interactive Hanan-Grid & Flat-State Dijkstra explorer (switch scenarios, toggle diagnostic overlay vs. clean output, and drag the `stub_px` slider).",
        label="fig:hanan-explorer",
    )

    # =========================================================================
    # SECTION 6: PASS 2 — GLOBAL COLLISION-MINIMIZING LABEL PLACEMENT
    # =========================================================================
    report.addSection("Pass 2: Global Label Placement & Corridor Pocket Discovery", label="sec:labels")
    report.addText([
        "Placing an edge's label immediately when the edge is routed is a classic diagramming bug: a later arrow can "
        "easily route straight across an earlier label's midpoint. In `Flow`, `_syncElbowMarkupAndLabels` runs **Pass 2** "
        "only *after* every elbow polyline in the diagram is finalized, collecting all segments across all edges into "
        "`all_edge_segs` and tracking `running_label_boxes` so labels avoid nodes, group headers, arrows, and each other.",
        "For each labeled elbow edge, `_selectBestElbowLabel` evaluates candidate segments ($\\ell \\ge \\max(16,\\; 0.28\\ell_{\\max})$), "
        "parametric positions $t \\in \\{0.50, 0.30, 0.70, 0.18, 0.82\\}$, and normal sides via four specialized rules ({ref:fig:label-pockets}):",
        "1. **Inter-Column Corridor Pocket Discovery**: When a long horizontal trunk ($\\ell \\ge 72\\text{ px}$, such as "
        "the blue `nightly calibration feedback` loop in {ref:fig:label-pockets}) runs through a tight corridor adjacent "
        "to node boxes, $t = 0.5$ may collide with a middle node. `Flow` projects nearby node AABBs onto $[x_0, x_1]$, "
        "merges occupied intervals, discovers **open horizontal gap pockets** $\\ge 24\\text{ px}$, adds each pocket's "
        "midpoint $t_p$ to the candidate list, and synthesizes a 2-line balanced wrap (`_compactEdgeLabelForSpan`) "
        "sized to fit inside the widest pocket!",
        "2. **Outward Bend/Loop Preference**: Inspecting `prev_pt` and `next_pt` around segment `s_idx`, if both "
        "adjacent legs turn *upward* (`both_above`, a bottom U-loop), the outward bottom side (`hanging`) gets "
        "$P_{\\text{side}} = 0$ while the cramped interior gets $+150$ (and symmetrically for top/left/right U-turns).",
        "3. **Lifted/Dropped Wide-Formula Slots**: When an unbreakable label (such as the inline Bayes posterior "
        "KaTeX formula in {ref:fig:label-pockets}) is wider than a short inter-node segment ($w_{\\text{lbl}} > \\ell_{\\text{seg}} - 4$), "
        "`_selectBestElbowLabel` synthesizes lifted/dropped candidate coordinates `min(flank_tops) - 2.5` and "
        "`max(flank_bots) + 2.5` clearing the flanking node boxes entirely.",
        "4. **Lexicographic Penalty Hierarchy & Halo Knockouts**: Every candidate `(label_variant, t, side)` is scored "
        "by {ref:eq:label-score} (whose weights in {ref:tbl:cost-weights} enforce a strict hierarchy: "
        "`label–label overlap >> label–node overlap >> label–arrow crossing >> inward side >> off-center drift`), "
        "and `_applyEdgeLabelHalo` injects a `3.6 px` background-matched `paint-order: stroke fill` halo (translated "
        "to an 8-direction CSS `text-shadow` on upgraded KaTeX `<foreignObject>` blocks in HTML).",
    ])
    report.addEquation(
        r"S_{\text{lbl}} = P_{\text{side}} + 26\,|t - 0.5| - 0.16\min(\ell_{\text{seg}}, 240) + 18\,\mathbb{I}_{\text{wrap}} "
        r"+ \sum_{L} (9000 + 25 A_L) + \sum_{N} (2600 + 12 A_N) + 650\,N_{\text{seg\_hits}}",
        caption="Pass 2 collision-minimizing label objective in `Flow._selectBestElbowLabel`.",
        label="eq:label-score",
    )

    report.addFigure(
        build_label_placement_figure(),
        caption="Pass 2 label placement in action: lifted wide inline KaTeX formula, outward U-loop side placement, and open inter-column corridor pocket selection.",
        label="fig:label-pockets",
        full_width=True,
    )

    report.addTable(
        {
            "Engine Stage": [
                "Pass 1: `_chooseElbowPorts`",
                "Pass 1: `_chooseElbowPorts`",
                "Pass 1: `_chooseElbowPorts`",
                "Pass 1: `_chooseElbowPorts`",
                "Pass 1: `_routeWithObstacles`",
                "Pass 1: `_routeWithObstacles`",
                "Pass 1: `_routeWithObstacles`",
                "Pass 2: `_selectBestElbowLabel`",
                "Pass 2: `_selectBestElbowLabel`",
                "Pass 2: `_selectBestElbowLabel`",
                "Pass 2: `_selectBestElbowLabel`",
            ],
            "Penalty Term / Condition": [
                "Intervening node collision (`hits_node`)",
                "Collinear prior-trunk hit (`hits_prior`)",
                "Same-row tight gap / face overflow",
                "Perpendicular crossing / shared face / bend",
                "Hard collinear trunk overlap ($\\text{sep} < 4.8\\text{ px}$)",
                "Soft parallel lane proximity ($\\text{sep} < \\text{soft\\_tol}$)",
                "$90^\\circ$ grid direction change (`c_dir != next_dir`)",
                "Prior label bbox overlap ($A_L > 0$)",
                "Node / group-header bbox overlap ($A_N > 0$)",
                "Foreign arrow segment crossing label bbox",
                "Inward side of U-turn / 2-line pocket wrap",
            ],
            "Exact Cost Formula": [
                "$+10^6$",
                "$+800$",
                "$+650\\,\\mathbb{I}_{\\text{tight}} + 420\\,N_{\\text{overflow}}$",
                "$+180\\,N_{\\text{cross}} + 55\\,N_{\\text{shared}} + 45\\,N_{\\text{bends}} + 0.35\\,L$",
                "$+4500 + 4.0\\,\\ell_{\\text{ov}}$",
                "$+75 + 1.5\\,\\ell_{\\text{ov}}$",
                "$+60$ per $90^\\circ$ bend (equiv. to $60\\text{ px}$ detour)",
                "$+9000 + 25.0\\,A_L$",
                "$+2600 + 12.0\\,A_N$",
                "$+650$ per intersecting segment",
                "$+150$ (inward U-turn) / $+18$ (2-line wrapped)",
            ],
            "Design Intent": [
                "Never pierce a node if any detour exists",
                "Switch faces before sharing collinear trunks",
                "Detour backward loops above/below row instead of jamming gap",
                "Prefer low-crossing, low-bend, uncrowded port pairs",
                "Force parallel edges onto distinct $\\pm\\Delta_{\\text{chan}}$ Hanan tracks",
                "Nudge parallel trunks apart when open space permits",
                "Prefer 1-bend L / 2-bend Z routes over staircase zigzags",
                "**Top priority**: two text labels must never overlap",
                "**Second priority**: keep text off node borders & headers",
                "Slide along $t$ or switch segment to dodge crossing lines",
                "Keep loop labels outside bends and single-line when spacious",
            ],
        },
        caption="Complete reference of penalty weights across Pass 1 routing and Pass 2 label optimization.",
        label="tbl:cost-weights",
        lines="booktabs",
    )

    # =========================================================================
    # SECTION 7: ZERO-COORDINATE AUTO-LAYOUTS & 5-PHASE SUGIYAMA DAG ENGINE
    # =========================================================================
    report.addSection("Zero-Coordinate Layouts, Water-Filling & Sugiyama DAGs", label="sec:autolayout")
    report.addText([
        "On top of manual `addNode(id, x, y)` placement, `Flow` provides five declarative zero-coordinate layout "
        "engines—`addRow`, `addColumn`, `addGrid`, `addSwimlanes`, and `addDag` (plus `addGroup` subgraph containers)—all "
        "of which execute inside `with self.batch():` so multi-edge routing runs in a single global pass.",
    ])

    report.addSubsection("Water-Filling Gap Allocation (`_distributeExtents`) & Swimlanes", label="sec:waterfill")
    report.addText([
        "In `addRow`, `addColumn`, `addGrid`, and `addSwimlanes`, different inter-node corridors can carry vastly "
        "different label widths (e.g., `'ok'` vs. a wide formula), and adjacent `diamond` nodes require extra "
        "tip-to-tip clearance ($5.4\\times$–$6.0\\times\\text{text\\_size}$). `_distributeExtents` solves corridor "
        "spacing via an **iterative water-filling algorithm**: given total free space $R = \\text{span} - \\sum_i w_i$ "
        "and minimum required gaps $g_i^{\\min}$, it proposes uniform gap $\\bar{g} = R / |\\mathcal{F}|$; if any "
        "unpinned corridor needs $g_i^{\\min} > \\bar{g}$, those corridors are pinned to $g_i^{\\min}$, subtracted "
        "from $R$, and the loop repeats until all remaining corridors share **strictly equal spacing**.",
        "`addSwimlanes` ({ref:fig:swimlanes}) extends this 2D stage/lane matrix with horizontal or vertical header "
        "bands, optional `auto_rank=True` topological stage assignment (automatically splitting a lane into parallel "
        "sub-tracks when two nodes in the same lane share one stage), and cross-lane orthogonal routing.",
    ])

    report.addFigure(
        build_swimlane_diagram(),
        caption="Cross-functional 3-tier swimlane workflow (`Flow.addSwimlanes`) with water-filled stage gaps and cross-lane routing.",
        label="fig:swimlanes",
        full_width=True,
    )

    report.addSubsection("The 5-Phase Pure-Python Sugiyama Engine (`addDag`)", label="sec:sugiyama")
    report.addText([
        "For general directed graphs—including branching pipelines, skip-layer arcs, and cyclic retry loops—`Flow.addDag` "
        "implements a complete **5-phase Sugiyama hierarchical layout** {cite:sugiyama1981} in ~600 lines of pure Python:",
        "1. **Phase 1 — Greedy Feedback-Arc Cycle Breaking (`_assignDagRanks`)**: Implements the **Eades–Lin–Smyth** "
        "heuristic {cite:eades1993}: repeatedly strips sinks (`out_deg == 0`, appended right) and sources (`in_deg == 0`, "
        "appended left), and breaks remaining cycles by selecting $\\arg\\max_v (\\text{out\\_deg}(v) - \\text{in\\_deg}(v))$ "
        "(preserving declaration order on ties). Only backward cycle edges are temporarily reversed for ranking; "
        "already-acyclic graphs reverse zero edges.",
        "2. **Phase 2 — Longest-Path Ranking + 6-Pass Median Slack Tightening**: Assigns topological ranks "
        "$r(v) = \\max_{(u,v)}(r(u) + 1)$, then runs 6 reverse-topological tightening sweeps pulling floating sources "
        "right next to their earliest consumer ($r(u) \\leftarrow \\min_s r(s) - 1$, such as `Target SIMD Mask Table` in "
        "Topology 2 of {ref:fig:dag-explorer}) and centering slack internal vertices at the median rank of their neighbors.",
        "3. **Phase 3 — Virtual Dummy Corridors & 12-Sweep Barycenter + Transpose Crossing Minimization**: Any edge "
        "spanning $|r(v) - r(u)| > 1$ is split into virtual dummy corridor vertices `__dag_dummy_k` reserving "
        "label-aware transverse clearance so real nodes never sit in the path of skip-layer arrows! Within-layer "
        "orderings are refined over 12 alternating forward/backward **barycenter sweeps** (respecting `group` affinity), "
        "each polished by local **adjacent-swap transposition** that accepts swaps strictly reducing exact bipartite "
        "edge-inversion counts.",
        "4. **Phase 4 — $O(n)$ Exact Isotonic Coordinate Alignment via Pool-Adjacent-Violators (`_projectOrderedCenters`)**: "
        "To align connected nodes vertically/horizontally without overlap (pulling dummy skip-corridor chains strongly "
        "collinear with weight $w_i = 2.5$), each layer solves the weighted quadratic program {ref:eq:pav-qp}. "
        "Applying the cumulative separation shift $y_i = c_i - \\sum_{j < i} s_j$ transforms {ref:eq:pav-qp} into "
        "**weighted $L_2$ isotonic regression** ($y_0 \\le y_1 \\le \\dots \\le y_{n-1}$), which `_projectOrderedCenters` "
        "solves **exactly in $O(n)$ linear time** via the **Pool-Adjacent-Violators (PAV)** block stack {cite:ayer1955}!",
        "5. **Phase 5 — Single-Batch Emission**: Emits real nodes, area-ordered `addGroup` containers, and routed "
        "edges (`addSelfEdge`, `addElbowEdge`, `addEdge`) inside one `with self.batch():` context.",
    ])
    report.addEquation(
        r"\min_{c_0, \dots, c_{n-1}} \sum_{i=0}^{n-1} w_i\,\bigl(c_i - d_i\bigr)^2 "
        r"\qquad \text{subject to} \quad c_{i+1} - c_i \;\ge\; \tfrac{1}{2}h_i + g_i + \tfrac{1}{2}h_{i+1}",
        caption="Weighted L2 barycentric coordinate alignment QP solved in O(n) via Pool-Adjacent-Violators isotonic regression.",
        label="eq:pav-qp",
    )

    report.addFigure(
        build_dag_explorer(),
        caption="Interactive 5-phase Sugiyama `addDag` explorer: switch topologies and `LR` / `TB` orientations to inspect cycle reversal, dummy skip corridors, slack tightening, and group avoidance.",
        label="fig:dag-explorer",
    )

    # =========================================================================
    # SECTION 8: EMPIRICAL SCALING & COMPLEXITY BENCHMARK
    # =========================================================================
    report.addSection("Algorithmic Complexity & Empirical Latency", label="sec:perf")
    bench_plot, bench_rows = build_routing_benchmark_plot()
    report.addText([
        "Because `_routeWithObstacles` slices obstacle intervals into Hanan edge-cost tables with binary search "
        "($O(|\\text{obs}| + |\\text{segs}|)$ setup) and runs flat-array integer Dijkstra over $2|X||Y|$ states, "
        "individual obstacle detours take fractions of a millisecond. However, calling `addElbowEdge` outside `batch()` "
        "re-checks port slotting after each edge ($O(E^2)$ worst-case when shared-face slot counts keep growing), "
        "whereas `with flow.batch():` and `flow.addDag()` execute routing and Pass 2 label scoring in **one global pass**.",
        "{ref:fig:bench-plot} and {ref:tbl:bench-table} report live wall-clock timings measured during this report's "
        "generation across dense lattice graphs containing obstacle-detouring skip edges.",
    ])
    report.addFigure(
        bench_plot,
        caption="Measured Python wall-clock routing latency across dense obstacle-detouring graphs.",
        label="fig:bench-plot",
    )
    report.addTable(
        bench_rows,
        caption="Empirical wall-clock execution time (ms) comparing single-pass `batch()`, 5-phase Sugiyama `addDag()`, and incremental replay.",
        label="tbl:bench-table",
        lines="booktabs",
        formats={
            "Edges": "{:d}",
            "Nodes": "{:d}",
            "Batch (ms)": "{:.2f}",
            "Sugiyama addDag (ms)": "{:.2f}",
            "Incremental (ms)": "{:.2f}",
            "Batch Speedup": "{:.1f}x",
        },
        bold_rows=[-1],
    )

    return report


def main() -> None:
    """Generate and save flow_routing_report.html at the repository root."""
    report = build_report()
    out_path = "flow_routing_report.html"
    report.save(out_path, compress=True)
    print(f"Saved {out_path}")


if __name__ == "__main__":
    main()
