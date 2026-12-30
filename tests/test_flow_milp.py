"""Unit tests for the optional Hybrid Path-MILP + VPSC Flow router (``Flow(solver='milp')``)."""

from __future__ import annotations

from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

from svgflow import Figure, Flow, FlowStyle, Presentation
from svgflow.flow_validator import validate_flow


def _has_scipy_milp() -> bool:
    """Return True when ``scipy.optimize.milp`` is available in the test environment."""
    try:
        from scipy.optimize import milp  # noqa: F401
        return True
    except ImportError:
        return False


@unittest.skipUnless(_has_scipy_milp(), "scipy>=1.9 required for MILP flow tests")
class FlowMilpBackendTests(unittest.TestCase):
    """Verify correctness, order-independence, diagnostics, and layout integration of solver='milp'."""

    def test_parameter_validation_and_missing_scipy_error(self) -> None:
        with self.assertRaises(ValueError):
            Flow(solver="invalid")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            Flow(solver="milp", time_limit=0)
        with self.assertRaises(ValueError):
            Flow(solver="milp", mip_rel_gap=-0.05)

        with patch.dict(sys.modules, {"scipy": None, "scipy.optimize": None, "scipy.sparse": None}):
            # Default fast solver must NOT import scipy
            fast_flow = Flow()
            fast_flow.addRow(["A", "B"])
            self.assertIn("<svg", fast_flow.toSvg())
            # MILP solver must raise a clear ImportError pointing to svgflow[optimize]
            with self.assertRaises(ImportError) as ctx:
                Flow(solver="milp")
            self.assertIn("svgflow[optimize]", str(ctx.exception))

    def test_order_independent_routing_and_zero_violations(self) -> None:
        edges = [
            ("a", "b", "ingest"),
            ("b", "c", "validate"),
            ("c", "d", "commit"),
            ("a", "c", "fast-skip"),
            ("b", "d", "bypass"),
            ("d", "a", "recalibrate"),
            ("c", "b", "retry"),
        ]

        def _build(edge_order: list[tuple[str, str, str]]) -> Flow:
            f = Flow(style=FlowStyle.theme("ocean"), solver="milp", background="white")
            f.addRow([("a", "Source"), ("b", "Transform"), ("c", "Gate?"), ("d", "Sink")], connect=False)
            for u, v, lbl in edge_order:
                f.addElbowEdge(u, v, label=lbl)
            f.solve()
            return f

        f_fwd = _build(edges)
        f_rev = _build(list(reversed(edges)))

        rep_fwd = validate_flow(f_fwd, name="fwd")
        rep_rev = validate_flow(f_rev, name="rev")
        self.assertTrue(rep_fwd.is_valid, rep_fwd.error_messages())
        self.assertTrue(rep_rev.is_valid, rep_rev.error_messages())

        assert f_fwd.solver_diagnostics is not None
        assert f_rev.solver_diagnostics is not None
        self.assertEqual(f_fwd.solver_diagnostics.status, "optimal")
        self.assertEqual(f_rev.solver_diagnostics.status, "optimal")
        self.assertEqual(rep_fwd.metrics.edge_crossings, 0)
        self.assertEqual(rep_rev.metrics.edge_crossings, 0)
        self.assertEqual(rep_fwd.metrics.total_bends, rep_rev.metrics.total_bends)

    def test_respects_pinned_ports_and_manual_waypoints(self) -> None:
        f = Flow(380, 760, solver="milp", style=FlowStyle.theme("slate"))
        f.addNode("n1", 120, 180, label="Ingress")
        f.addNode("n2", 380, 180, shape=("diamond", "auto", "auto"), label="Valid?")
        f.addNode("n3", 640, 180, label="Commit")

        f.addElbowEdge("n1", "n2", from_port="N", to_port="N", label="pinned N->N")
        f.addElbowEdge(
            "n2",
            "n3",
            from_port="S",
            to_port="S",
            waypoints=[(380, 300), (640, 300)],
            label="manual S->S",
        )
        f.addElbowEdge("n1", "n3", label="auto detour")

        rep = validate_flow(f, name="pinned")
        self.assertTrue(rep.is_valid, rep.error_messages())
        self.assertEqual(f._elbow_records[0]["from_port"], "N")
        self.assertEqual(f._elbow_records[0]["to_port"], "N")
        self.assertEqual(
            f._elbow_records[1]["points"],
            [f.getPort("n2", "S"), (380.0, 300.0), (640.0, 300.0), f.getPort("n3", "S")],
        )

    def test_declarative_dag_swimlanes_and_figure_subflow_milp(self) -> None:
        dag = Flow(solver="milp", style=FlowStyle.theme("forest"))
        dag.addDag(
            nodes=[
                {"id": "s", "label": "Start", "shape": "stadium"},
                {"id": "g", "label": "Check?", "shape": "diamond"},
                {"id": "w1", "label": "Fast Path"},
                {"id": "w2", "label": "Slow Path"},
                {"id": "t", "label": "Done", "shape": "stadium"},
            ],
            edges=[
                ("s", "g", "req"),
                ("g", "w1", "hit"),
                ("g", "w2", "miss"),
                ("w1", "t", "ok"),
                ("w2", "t", "ok"),
                ("w2", "g", {"label": "re-check", "dashed": True}),
            ],
        )
        rep_dag = validate_flow(dag, name="dag_milp")
        self.assertTrue(rep_dag.is_valid, rep_dag.error_messages())
        self.assertIsNotNone(dag.solver_diagnostics)
        assert dag.solver_diagnostics is not None
        self.assertFalse(dag.solver_diagnostics.used_fallback)

        fig = Figure(420, 780, rows=1, cols=1)
        sf = fig.subflow(0, 0, solver="milp", style=FlowStyle.theme("ocean"), caption="MILP subflow")
        sf.addGrid([[("a", "Step 1"), ("b", "Step 2")], [("c", "Step 3"), ("d", "Step 4")]], connect=False)
        sf.addElbowEdge("a", "b", label="1->2")
        sf.addElbowEdge("b", "d", label="2->4")
        sf.addElbowEdge("d", "c", label="4->3")
        sf.addElbowEdge("c", "a", label="3->1")
        svg = fig.toSvg()
        self.assertIn("<svg", svg)
        self.assertTrue(validate_flow(sf, name="subflow_milp").is_valid)

        deck = Presentation("MILP Slide Test")
        sl = deck.addSlide("MILP Subflow on Slide")
        ssf = sl.subflow(0, 0, solver="milp")
        ssf.addRow(["Ingest", "Solve", "Publish"])
        ssf.addElbowEdge("Publish", "Ingest", label="feedback")
        self.assertIn("<svg", sl.toSvg())
        self.assertTrue(validate_flow(ssf, name="slide_milp").is_valid)

    def test_solver_failure_fallback_true_vs_false(self) -> None:
        fake_fail = SimpleNamespace(x=None, status=1, message="Time limit reached with no incumbent")

        f_fb = Flow(solver="milp", fallback=True)
        f_fb.addRow(["A", "B", "C"])
        f_fb.addElbowEdge("C", "A", label="loop")
        with patch("scipy.optimize.milp", return_value=fake_fail):
            svg = f_fb.toSvg()
        self.assertIn("<svg", svg)
        assert f_fb.solver_diagnostics is not None
        self.assertTrue(f_fb.solver_diagnostics.used_fallback)
        self.assertEqual(f_fb.solver_diagnostics.status, "time_limit_no_incumbent")

        f_strict = Flow(solver="milp", fallback=False)
        f_strict.addRow(["A", "B"])
        f_strict.addElbowEdge("B", "A", label="loop")
        with patch("scipy.optimize.milp", return_value=fake_fail):
            with self.assertRaises(RuntimeError):
                f_strict.toSvg()

    def test_three_straight_chords_pairwise_compatible_jointly_infeasible_window(self) -> None:
        """Reviewer Problem 1: 3 straight chords each pairwise compatible in an 18 px window (< 2 * 10.5 px)."""
        # hub flat wall = [130.5, 179.5] (5 slots); t1 flat wall = [111.5, 148.5].
        # Overlap interval is [130.5, 148.5] of width 18.0 px: every pair satisfies 18.0 >= 10.5,
        # yet 3 straight chords require 21.0 px, so at most 2 can jointly remain straight.
        f = Flow(340, 680, solver="milp", style=FlowStyle.theme("ocean"), background="white")
        f.addNode("hub", 110, 155.0, shape=("rectangle", 60.0, 90, 2), label="Hub")
        f.addNode("t1", 380, 130.0, shape=("rectangle", 48.0, 80, 2), label="T1")

        f.addElbowEdge("hub", "t1", label="alpha")
        f.addElbowEdge("hub", "t1", label="beta")
        f.addElbowEdge("hub", "t1", label="gamma")

        rep = validate_flow(f, name="window_3_straight")
        self.assertTrue(rep.is_valid, rep.error_messages())
        self.assertEqual(rep.metrics.straight_edges, 2)
        self.assertEqual(rep.metrics.label_other_edge_overlaps, 0)

        # Also verify a 30 px overlap where 3 unlabeled chords fit (30 >= 21), yet 3 labeled chords
        # would skewer the middle label inside a 10.5 px sandwich unless capped to 2 straight + 1 clean detour:
        f_sand = Flow(340, 680, solver="milp", style=FlowStyle.theme("ocean"), background="white")
        f_sand.addNode("hub", 110, 155.0, shape=("rectangle", 60.0, 90, 2), label="Hub")
        f_sand.addNode("t1", 380, 136.5, shape=("rectangle", 59.0, 80, 2), label="T1")
        f_sand.addElbowEdge("hub", "t1", label="a")
        f_sand.addElbowEdge("hub", "t1", label="b")
        f_sand.addElbowEdge("hub", "t1", label="c")
        rep_sand = validate_flow(f_sand, name="labeled_sandwich")
        self.assertTrue(rep_sand.is_valid, rep_sand.error_messages())
        self.assertEqual(rep_sand.metrics.label_other_edge_overlaps, 0)

    def test_lifted_ordered_span_straight_chain_cut(self) -> None:
        """Ordered chain where intermediate target has wider interval than [lo_first, hi_last]."""
        f = Flow(340, 780, solver="milp", style=FlowStyle.theme("slate"), background="white")
        f.addNode("hub", 110, 170, shape=("rectangle", 220, 90, 4), label="Hub")
        # t1 (top in slot order, center y=166): wall [150, 210] -> l_1 = 150
        # t2 (middle in slot order, center y=168): wide wall [110, 226] (NOT contained in [150, 166]!)
        # t3 (bottom in slot order, center y=170): wall [114, 166] -> u_3 = 166 (u_3 - l_1 = 16 < 21!)
        f.addNode("t1", 310, 180, shape=("rectangle", 72, 84, 2), label="Upper")
        f.addNode("t2", 470, 181, shape=("rectangle", 128, 84, 2), label="WideMid")
        f.addNode("t3", 630, 182, shape=("rectangle", 36, 84, 2), label="LowerCap")
        # Shift t1/t3 centers slightly while keeping c1 < c2 < c3 and tight u_3 - l_1:
        f.nodes["t1"]["y"] = 179.0
        f.nodes["t2"]["y"] = 180.0
        f.nodes["t3"]["y"] = 181.0

        f.addElbowEdge("hub", "t1", label="s1")
        f.addElbowEdge("hub", "t2", label="s2")
        f.addElbowEdge("hub", "t3", label="s3")

        rep = validate_flow(f, name="ordered_chain")
        self.assertTrue(rep.is_valid, rep.error_messages())
        self.assertEqual(rep.metrics.label_other_edge_overlaps, 0)

    def test_shared_corridor_labels_survive_vpsc_nudging_without_piercing(self) -> None:
        """Reviewer Problem 2: parallel routes nudged in a shared corridor must not pierce each other's labels."""
        def _build_corridor(rev: bool) -> Flow:
            f = Flow(380, 760, solver="milp", style=FlowStyle.theme("ocean"), background="white")
            f.addGrid(
                [
                    [("a1", "Producer A"), ("blk1", "Blocker Top"), ("b1", "Consumer A")],
                    [("a2", "Producer B"), ("blk2", "Blocker Bot"), ("b2", "Consumer B")],
                ],
                connect=False,
                col_gap=78,
                row_gap=68,
            )
            specs = [
                ("a1", "b1", "stream-payload-alpha"),
                ("a2", "b2", "stream-payload-beta"),
                ("a1", "b2", "cross-audit-gamma"),
                ("b1", "a2", "feedback-delta"),
            ]
            if rev:
                specs = list(reversed(specs))
            for u, v, lbl in specs:
                f.addElbowEdge(u, v, label=lbl)
            return f

        f1 = _build_corridor(False)
        f2 = _build_corridor(True)
        r1 = validate_flow(f1, name="corridor_fwd")
        r2 = validate_flow(f2, name="corridor_rev")

        self.assertTrue(r1.is_valid, r1.error_messages())
        self.assertTrue(r2.is_valid, r2.error_messages())
        self.assertEqual(r1.metrics.label_other_edge_overlaps, 0)
        self.assertEqual(r2.metrics.label_other_edge_overlaps, 0)
        # Every labeled record must have a directly bound post-VPSC label placement
        for rec in f1._elbow_records:
            self.assertIn("_milp_placed_label", rec)
            self.assertEqual(rec["_milp_placed_pts"], rec["points"])

    def test_corridor_track_capacity_formula_zero_below_two_wall_clearances(self) -> None:
        """Reviewer Section 4.1: corridor capacity must be 0 whenever W < 2 * d_wall."""
        from svgflow._flow_milp import corridor_track_capacity

        # Reviewer's interactive example: W=89, d=12, delta=13 -> floor((89-24)/13) + 1 = 6
        self.assertEqual(corridor_track_capacity(89.0, 12.0, 13.0), 6)
        self.assertEqual(corridor_track_capacity(24.0, 12.0, 13.0), 1)
        self.assertEqual(corridor_track_capacity(37.0, 12.0, 13.0), 2)
        # Strictly narrower than 2 * wall_clear -> 0 valid tracks (not 1!)
        self.assertEqual(corridor_track_capacity(23.9, 12.0, 13.0), 0)
        self.assertEqual(corridor_track_capacity(10.0, 8.0, 12.6), 0)
        self.assertEqual(corridor_track_capacity(0.0, 8.0, 12.6), 0)

    def test_bounded_corridor_capacity_reroutes_excess_tracks_and_labels(self) -> None:
        """Three edges competing for a 24 px 1-track gap and a 46 px labeled gap must detour excess tracks."""
        # 1. Central horizontal gap between obs_top (bottom=168) and obs_bot (top=192) is 24 px wide -> C_c = 1 track.
        #    Three edges from left column to right column want the central shortcut; MILP must allow at most 1
        #    interior trunk in y in [168, 192] and detour the others around the outer North/South flanks.
        f1 = Flow(380, 760, solver="milp", style=FlowStyle.theme("ocean"), background="white")
        f1.addNode("s1", 110, 120, shape=("rectangle", 36, 84, 4), label="S1")
        f1.addNode("s2", 110, 180, shape=("rectangle", 36, 84, 4), label="S2")
        f1.addNode("s3", 110, 240, shape=("rectangle", 36, 84, 4), label="S3")
        f1.addNode("obs_top", 380, 114, shape=("rectangle", 108, 120, 4), label="Top Wall")
        f1.addNode("obs_bot", 380, 246, shape=("rectangle", 108, 120, 4), label="Bot Wall")
        f1.addNode("d1", 650, 120, shape=("rectangle", 36, 84, 4), label="D1")
        f1.addNode("d2", 650, 180, shape=("rectangle", 36, 84, 4), label="D2")
        f1.addNode("d3", 650, 240, shape=("rectangle", 36, 84, 4), label="D3")

        f1.addElbowEdge("s1", "d1", label="flow-1")
        f1.addElbowEdge("s2", "d2", label="flow-2")
        f1.addElbowEdge("s3", "d3", label="flow-3")

        rep1 = validate_flow(f1, name="corridor_1track")
        self.assertTrue(rep1.is_valid, rep1.error_messages())
        self.assertEqual(len(rep1.warnings), 0, [w.message for w in rep1.warnings])
        self.assertEqual(rep1.metrics.label_other_edge_overlaps, 0)

        # Count horizontal segments passing through the central 24 px corridor (x in [320, 440], y in [168, 192])
        in_gap_edges = 0
        for rec in f1._elbow_records:
            pts = rec["points"]
            if any(
                abs(pa[1] - pb[1]) <= 1e-3
                and 168.0 < pa[1] < 192.0
                and min(max(pa[0], pb[0]), 440.0) - max(min(pa[0], pb[0]), 320.0) > 20.0
                for pa, pb in zip(pts[:-1], pts[1:])
            ):
                in_gap_edges += 1
        self.assertLessEqual(in_gap_edges, 1)

        # 2. 46 px corridor (obs_top bottom=157, obs_bot top=203): fits 3 unlabeled tracks, but NOT 3 tracks
        #    plus overlapping side labels at the same cross-section without collapsing clearance.
        f2 = Flow(380, 760, solver="milp", style=FlowStyle.theme("slate"), background="white")
        f2.addNode("s1", 110, 115, shape=("rectangle", 36, 84, 4), label="S1")
        f2.addNode("s2", 110, 180, shape=("rectangle", 36, 84, 4), label="S2")
        f2.addNode("s3", 110, 245, shape=("rectangle", 36, 84, 4), label="S3")
        f2.addNode("obs_top", 380, 105, shape=("rectangle", 104, 150, 4), label="Top Block")
        f2.addNode("obs_bot", 380, 255, shape=("rectangle", 104, 150, 4), label="Bot Block")
        f2.addNode("d1", 650, 115, shape=("rectangle", 36, 84, 4), label="D1")
        f2.addNode("d2", 650, 180, shape=("rectangle", 36, 84, 4), label="D2")
        f2.addNode("d3", 650, 245, shape=("rectangle", 36, 84, 4), label="D3")

        f2.addElbowEdge("s1", "d1", label="wide-corridor-label-alpha")
        f2.addElbowEdge("s2", "d2", label="wide-corridor-label-beta")
        f2.addElbowEdge("s3", "d3", label="wide-corridor-label-gamma")

        rep2 = validate_flow(f2, name="corridor_labeled_46px")
        self.assertTrue(rep2.is_valid, rep2.error_messages())
        self.assertEqual(len(rep2.warnings), 0, [w.message for w in rep2.warnings])
        self.assertEqual(rep2.metrics.label_other_edge_overlaps, 0)

        # 3. Zero-capacity pinch corridor (W = 14 px < 2 * 8.0 = 16 px -> C_c = 0):
        #    Tier 1 must route around the outer flank rather than squeezing through y in [173, 187].
        f3 = Flow(360, 700, solver="milp", style=FlowStyle.theme("ocean"), background="white")
        f3.addNode("src", 110, 180, shape=("rectangle", 36, 84, 4), label="Src")
        f3.addNode("pinch_top", 350, 119, shape=("rectangle", 108, 120, 4), label="Pinch Top")
        f3.addNode("pinch_bot", 350, 241, shape=("rectangle", 108, 120, 4), label="Pinch Bot")
        f3.addNode("dst", 590, 180, shape=("rectangle", 36, 84, 4), label="Dst")
        f3.addElbowEdge("src", "dst", stub=12, label="avoid-pinch")

        rep3 = validate_flow(f3, name="corridor_0track_pinch")
        self.assertTrue(rep3.is_valid, rep3.error_messages())
        self.assertEqual(len(rep3.warnings), 0, [w.message for w in rep3.warnings])
        pts3 = f3._elbow_records[0]["points"]
        squeezed = any(
            abs(pa[1] - pb[1]) <= 1e-3
            and 173.0 < pa[1] < 187.0
            and min(max(pa[0], pb[0]), 410.0) - max(min(pa[0], pb[0]), 290.0) > 20.0
            for pa, pb in zip(pts3[:-1], pts3[1:])
        )
        self.assertFalse(squeezed)

    def test_disjoint_biclique_crossing_partition_exactness_and_compression(self) -> None:
        """Update (4): decompose_crossing_bicliques must compress twin/rectangular blocks with zero double-counting."""
        from svgflow._flow_milp import decompose_crossing_bicliques

        # 4x5 matrix with two levels: a 3x4 block of 1s plus a 2x2 block elevated to 2 crossings.
        # Star rows would emit 3 + 2 = 5 rows; two-sided bicliques compress this into just 2 rectangles!
        mat = [
            [2, 2, 1, 1, 0],
            [2, 2, 1, 1, 0],
            [1, 1, 1, 1, 0],
            [0, 0, 0, 0, 0],
        ]
        bicliques = decompose_crossing_bicliques(mat)
        self.assertEqual(len(bicliques), 2)

        # Verify exact reconstruction sum_t 1[(i, j) in A_t x C_t] == mat[i][j] for every (i, j)
        recon = [[0] * 5 for _ in range(4)]
        for rows_a, cols_b in bicliques:
            self.assertGreaterEqual(len(rows_a), 1)
            self.assertGreaterEqual(len(cols_b), 1)
            for r_i in rows_a:
                for c_j in cols_b:
                    recon[r_i][c_j] += 1
        self.assertEqual(recon, mat)

    def test_multi_hop_coupled_straight_chain_triggers_local_benders_iis_cut(self) -> None:
        """Updates (5)-(6): 3-node straight chain A -> B -> C where single faces pass but coupled VPSC triggers IIS cut."""
        # Node A (top-shifted) -> Node B (tall bridge) -> Node C (bottom-shifted), plus a second chord A -> B:
        # On B alone, B's West and East walls are tall (cap = 6); on A alone, 2 straight chords fit [130, 146];
        # on C alone, 1 straight chord fits [152, 166]; plus a cross-edge B -> D occupying B's East top slot
        # couples B's East & West slots across the chain. Verify valid, warning-free routing & local IIS extraction.
        from svgflow import _flow_vpsc

        f = Flow(360, 820, solver="milp", style=FlowStyle.theme("ocean"), background="white")
        f.addNode("a", 100, 138, shape=("rectangle", 46, 80, 2), label="A")
        f.addNode("b", 320, 160, shape=("rectangle", 90, 84, 2), label="B")
        f.addNode("d", 540, 118, shape=("rectangle", 34, 80, 2), label="D")
        f.addNode("c", 540, 146, shape=("rectangle", 24, 80, 2), label="C")

        f.addElbowEdge("a", "b", label="ab1")
        f.addElbowEdge("b", "d", label="bd_top")
        f.addElbowEdge("b", "c", label="bc_low")
        f.addElbowEdge("a", "d", label="ad_skip")

        rep = validate_flow(f, name="multihop_benders")
        self.assertTrue(rep.is_valid, rep.error_messages())
        self.assertEqual(len(rep.warnings), 0, [w.message for w in rep.warnings])
        self.assertEqual(rep.metrics.label_other_edge_overlaps, 0)

        # Directly verify extract_port_slot_iis on a 3-edge multi-face zig-zag chain (x_pin -> x_hi <- x2 -> x3)
        # alongside two feasible edges (edge 0 sharing x2's West face and edge 2 on an unrelated component):
        #   * t_4 >= 137.5 (on x_pin -> x_hi) => t_3 >= 148.0 (on (x_hi, W)) => t_1 >= 158.5 > hi(x3)=158.0 (on (x2, E))!
        f_chain = Flow(340, 760)
        f_chain.addNode("x1", 60, 175, shape=("rectangle", 30, 64, 2), label="X1")
        f_chain.addNode("x2", 200, 155, shape=("rectangle", 80, 64, 2), label="X2")
        f_chain.addNode("x_pin", 380, 141, shape=("rectangle", 18, 64, 2), label="XPin")
        f_chain.addNode("x3", 380, 160, shape=("rectangle", 14, 64, 2), label="X3")
        f_chain.addNode("x_hi", 560, 136, shape=("rectangle", 80, 64, 2), label="XHi")
        f_chain.addNode("u_far", 60, 270, shape=("rectangle", 30, 64, 2), label="U")
        f_chain.addNode("v_far", 200, 270, shape=("rectangle", 30, 64, 2), label="V")
        f_chain.addElbowEdge("x1", "x2", from_port="E", to_port="W")       # edge 0: feasible neighbor on (x2, W)
        f_chain.addElbowEdge("x2", "x3", from_port="E", to_port="W")       # edge 1: upper bound 158.0 overflowed!
        f_chain.addElbowEdge("u_far", "v_far", from_port="E", to_port="W") # edge 2: completely unrelated component!
        f_chain.addElbowEdge("x2", "x_hi", from_port="E", to_port="W")     # edge 3: bridges (x_hi, W) and (x2, E)!
        f_chain.addElbowEdge("x_pin", "x_hi", from_port="E", to_port="W")  # edge 4: anchors lower bound 137.5!
        smap_c = f_chain._computePortSlots()
        self.assertIsNone(_flow_vpsc.extract_port_slot_iis(f_chain, smap_c, {0, 1, 2}))
        iis_set = _flow_vpsc.extract_port_slot_iis(f_chain, smap_c, {0, 1, 2, 3, 4})
        # Bellman-Ford IIS must pinpoint {1, 3, 4} and exclude both neighbor edge 0 and unrelated edge 2!
        self.assertEqual(iis_set, {1, 3, 4})


if __name__ == "__main__":
    unittest.main()
