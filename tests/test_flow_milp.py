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


if __name__ == "__main__":
    unittest.main()
