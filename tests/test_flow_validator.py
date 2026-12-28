"""Unit tests for the solver-agnostic Flow geometric validator and metrics scoreboard."""

from __future__ import annotations

import math
import unittest

from svgflow import Flow, FlowStyle
from svgflow.flow_validator import (
    FlowGeometrySnapshot,
    NodeGeometry,
    RoutedEdgeGeometry,
    ValidationThresholds,
    count_polyline_crossings,
    extract_flow_geometry,
    node_signed_distance,
    segment_to_node_distance,
    summarize_scoreboard,
    validate_flow,
)


class ConvexShapeDistanceTests(unittest.TestCase):
    """Verify exact signed Euclidean distances across all 6 Flow node shapes."""

    def test_all_six_shapes_perimeter_and_interior_sdf(self) -> None:
        flow = Flow(400, 900)
        flow.addNode("c", 100, 100, shape=("circle", 30))
        flow.addNode("r", 260, 100, shape=("rectangle", 60, 100, 12))
        flow.addNode("s", 430, 100, shape=("stadium", 50, 110))
        flow.addNode("e", 600, 100, shape=("ellipse", 50, 30))
        flow.addNode("d", 180, 260, shape=("diamond", 80, 120))
        flow.addNode("p", 450, 260, shape=("parallelogram", 110, 90, 65))

        snap = extract_flow_geometry(flow)
        for nid, node in snap.nodes.items():
            # Center is strictly inside (< 0)
            self.assertLess(node_signed_distance(node, node.x, node.y), -10.0, nid)
            # Every cardinal port point returned by Flow.getPort lies on the perimeter (sdf == 0)
            for port in ("N", "S", "E", "W"):
                px, py = flow.getPort(nid, port)  # type: ignore[arg-type]
                self.assertAlmostEqual(
                    node_signed_distance(node, float(px), float(py)),
                    0.0,
                    places=4,
                    msg=f"{nid}:{port}",
                )

    def test_diamond_and_circle_empty_bbox_corners_have_positive_clearance(self) -> None:
        diamond = NodeGeometry(
            id="d",
            shape_type="diamond",
            x=100.0,
            y=100.0,
            w=120.0,
            h=80.0,
            points=((100.0, 60.0), (160.0, 100.0), (100.0, 140.0), (40.0, 100.0)),
        )
        # Segment passing through (45, 65) -> (75, 65) is inside the AABB [40, 160] x [60, 140]
        # yet strictly outside the upper-left diagonal wall of the diamond!
        d_clear = segment_to_node_distance((45.0, 65.0), (75.0, 65.0), diamond)
        self.assertGreater(d_clear, 9.0)

        # Segment cutting right across the diamond center has negative signed distance
        d_cut = segment_to_node_distance((20.0, 100.0), (180.0, 100.0), diamond)
        self.assertLess(d_cut, -30.0)


class TopologicalCrossingTests(unittest.TestCase):
    """Verify transversal and un-nudged collinear Hanan corridor crossing counts."""

    def test_perpendicular_crossing(self) -> None:
        self.assertEqual(count_polyline_crossings([(0.0, 50.0), (100.0, 50.0)], [(50.0, 0.0), (50.0, 100.0)]), 1)
        self.assertEqual(count_polyline_crossings([(0.0, 50.0), (40.0, 50.0)], [(50.0, 0.0), (50.0, 100.0)]), 0)

    def test_collinear_shared_corridor_nested_vs_inverted_u_turns(self) -> None:
        # Nested U-turns on shared vertical corridor x=50: [10, 90] and [25, 75], both opening West -> 0 crossings
        p_outer = [(0.0, 10.0), (50.0, 10.0), (50.0, 90.0), (0.0, 90.0)]
        p_inner = [(0.0, 25.0), (50.0, 25.0), (50.0, 75.0), (0.0, 75.0)]
        self.assertEqual(count_polyline_crossings(p_outer, p_inner), 0)

        # Counterexample: p_a enters x=50 from top-left (y=10) & exits bottom-right (y=90),
        # while p_b enters from bottom-left (y=80) & exits top-right (y=20) -> 1 forced topological crossing!
        p_a = [(0.0, 10.0), (50.0, 10.0), (50.0, 90.0), (100.0, 90.0)]
        p_b = [(0.0, 80.0), (50.0, 80.0), (50.0, 20.0), (100.0, 20.0)]
        self.assertEqual(count_polyline_crossings(p_a, p_b), 1)

    def test_collinear_s_jogs_staggered_vs_enclosing(self) -> None:
        # Staggered S-jogs [10, 80] and [20, 90] nest cleanly with 0 crossings
        s1 = [(0.0, 10.0), (50.0, 10.0), (50.0, 80.0), (100.0, 80.0)]
        s2 = [(0.0, 20.0), (50.0, 20.0), (50.0, 90.0), (100.0, 90.0)]
        self.assertEqual(count_polyline_crossings(s1, s2), 0)

        # Enclosing S-jogs [20, 80] inside [10, 90] both turning West->East must cross once!
        s_in = [(0.0, 20.0), (50.0, 20.0), (50.0, 80.0), (100.0, 80.0)]
        s_out = [(0.0, 10.0), (50.0, 10.0), (50.0, 90.0), (100.0, 90.0)]
        self.assertEqual(count_polyline_crossings(s_in, s_out), 1)


class SyntheticViolationDetectionTests(unittest.TestCase):
    """Verify every hard error and soft warning category on standalone snapshots."""

    def _base_nodes(self) -> dict[str, NodeGeometry]:
        return {
            "a": NodeGeometry("a", "rectangle", x=80.0, y=100.0, w=80.0, h=40.0, rx=6.0),
            "b": NodeGeometry("b", "rectangle", x=220.0, y=100.0, w=80.0, h=40.0, rx=6.0),
            "c": NodeGeometry("c", "rectangle", x=360.0, y=100.0, w=80.0, h=40.0, rx=6.0),
        }

    def test_valid_snapshot_passes_cleanly(self) -> None:
        nodes = self._base_nodes()
        e0 = RoutedEdgeGeometry(
            idx=0,
            node1="a",
            node2="b",
            from_port="E",
            to_port="W",
            points=((120.0, 100.0), (180.0, 100.0)),
            orig_from_port="E",
            orig_to_port="W",
            label_text="ok",
            label_bbox=(135.0, 82.0, 165.0, 94.0),
        )
        snap = FlowGeometrySnapshot(
            width=440.0,
            height=200.0,
            shift_x=0.0,
            shift_y=0.0,
            nodes=nodes,
            elbow_edges=(e0,),
        )
        rep = validate_flow(snap, name="clean")
        self.assertTrue(rep.is_valid)
        self.assertEqual(len(rep.errors), 0)
        self.assertEqual(rep.metrics.straight_edges, 1)
        self.assertEqual(rep.metrics.total_bends, 0)
        self.assertAlmostEqual(rep.metrics.total_edge_length, 60.0)

    def test_detects_obstacle_collision_user_port_and_stub_reversal(self) -> None:
        nodes = self._base_nodes()
        # Edge a -> c cutting straight through intermediate obstacle b, violating orig_from_port='N',
        # and reversing at start!
        bad_edge = RoutedEdgeGeometry(
            idx=0,
            node1="a",
            node2="c",
            from_port="E",
            to_port="W",
            orig_from_port="N",
            points=((120.0, 100.0), (110.0, 100.0), (320.0, 100.0)),
        )
        snap = FlowGeometrySnapshot(440.0, 200.0, 0.0, 0.0, nodes, (bad_edge,))
        rep = validate_flow(snap, name="bad")
        self.assertFalse(rep.is_valid)
        kinds = {v.kind for v in rep.errors}
        self.assertIn("user_port_violation", kinds)
        self.assertIn("port_stub_reversal", kinds)
        self.assertIn("self_intersection", kinds)
        self.assertIn("node_edge_collision", kinds)

    def test_detects_collinear_overlap_port_crowding_and_label_collisions(self) -> None:
        nodes = self._base_nodes()
        # Two distinct edges stacked on the exact same port & collinear segment, with overlapping labels
        e0 = RoutedEdgeGeometry(
            idx=0,
            node1="a",
            node2="b",
            from_port="E",
            to_port="W",
            points=((120.0, 100.0), (180.0, 100.0)),
            label_text="L1",
            label_bbox=(190.0, 90.0, 230.0, 110.0),  # inside node b!
        )
        e1 = RoutedEdgeGeometry(
            idx=1,
            node1="a",
            node2="b",
            from_port="E",
            to_port="W",
            points=((120.0, 100.2), (180.0, 100.2)),
            label_text="L2",
            label_bbox=(195.0, 92.0, 235.0, 112.0),  # overlaps L1 and node b!
        )
        snap = FlowGeometrySnapshot(440.0, 200.0, 0.0, 0.0, nodes, (e0, e1))
        rep = validate_flow(snap, name="crowded")
        kinds = {v.kind for v in rep.errors}
        self.assertIn("port_crowding", kinds)
        self.assertIn("collinear_overlap", kinds)
        self.assertIn("label_node_collision", kinds)
        self.assertIn("label_label_collision", kinds)

    def test_detects_canvas_clipping_and_non_orthogonal_segment(self) -> None:
        nodes = {
            "a": NodeGeometry("a", "rectangle", x=10.0, y=100.0, w=60.0, h=40.0),  # extends to x=-20
            "b": NodeGeometry("b", "rectangle", x=200.0, y=100.0, w=60.0, h=40.0),
        }
        diag = RoutedEdgeGeometry(
            idx=0,
            node1="a",
            node2="b",
            from_port="E",
            to_port="W",
            points=((40.0, 95.0), (170.0, 105.0)),  # slanted without waypoints
        )
        snap = FlowGeometrySnapshot(260.0, 200.0, 0.0, 0.0, nodes, (diag,))
        rep = validate_flow(snap)
        kinds = {v.kind for v in rep.errors}
        self.assertIn("canvas_clipping", kinds)
        self.assertIn("non_orthogonal_segment", kinds)


class LiveFlowScoreboardTests(unittest.TestCase):
    """Verify end-to-end validation and scoreboard rollup on live Flow diagrams."""

    def test_live_grid_flow_and_scoreboard_summary(self) -> None:
        f1 = Flow(style=FlowStyle.theme("ocean"))
        f1.addGrid(
            [
                [("a", "Ingest"), ("b", "Transform"), ("c", "Validate?")],
                [("d", "Retry Queue"), ("e", "Commit Store"), ("f", "Publish")],
            ],
            connect=False,
        )
        f1.addElbowEdge("a", "b", label="events")
        f1.addElbowEdge("b", "c", label="check")
        f1.addElbowEdge("c", "f", label="ok")
        f1.addElbowEdge("c", "d", label="failed", dashed=True)
        f1.addElbowEdge("d", "b", label="replay", dashed=True)
        f1.addElbowEdge("b", "e", label="batch")
        f1.addElbowEdge("e", "f", label="done")

        r1 = validate_flow(f1, name="pipeline")
        self.assertTrue(r1.is_valid, r1.error_messages())
        self.assertEqual(r1.metrics.num_nodes, 6)
        self.assertEqual(r1.metrics.num_elbow_edges, 7)
        self.assertEqual(r1.metrics.num_labeled_edges, 7)
        self.assertTrue(math.isfinite(r1.metrics.min_obstacle_clearance))
        self.assertGreater(r1.metrics.min_obstacle_clearance, 0.0)

        board = summarize_scoreboard([r1])
        self.assertEqual(board["diagrams"], 1)
        self.assertEqual(board["valid_diagrams"], 1)
        self.assertEqual(board["total_errors"], 0)
        self.assertEqual(board["total_elbow_edges"], 7)


if __name__ == "__main__":
    unittest.main()
