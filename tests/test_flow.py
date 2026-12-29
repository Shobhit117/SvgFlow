import math
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

from svgflow import Canvas, Figure, Flow, FlowStyle, Plot, Presentation
from svgflow import external_figures
from svgflow.text_metrics import text_width


def _orthogonal(points):
    return all(a[0] == b[0] or a[1] == b[1] for a, b in zip(points, points[1:]))


class ElbowEdgeTests(unittest.TestCase):
    def setUp(self):
        self.f = Flow(400, 600)
        self.f.addNode("a", 100, 100, ("rectangle", 40, 80))
        self.f.addNode("b", 400, 250, ("rectangle", 40, 80))

    def test_auto_ports_give_z_shape(self):
        pts = self.f.addElbowEdge("a", "b")
        self.assertEqual(pts[0], (140.0, 100.0))   # E port of a
        self.assertEqual(pts[-1], (360.0, 250.0))  # W port of b
        self.assertEqual(len(pts), 4)
        self.assertTrue(_orthogonal(pts))

    def test_same_side_ports_give_u_shape(self):
        # The user's example: leave and re-enter from the same side.
        pts = self.f.addElbowEdge("a", "b", from_port="W", to_port="W", stub=20)
        self.assertEqual(len(pts), 4)
        self.assertAlmostEqual(pts[1][0], 40.0)  # min(60, 360) - 20
        self.assertTrue(_orthogonal(pts))

    def test_perpendicular_ports_give_l_shape(self):
        pts = self.f.addElbowEdge("a", "b", from_port="E", to_port="N")
        self.assertEqual(pts, [(140.0, 100.0), (400.0, 100.0), (400.0, 230.0)])

    def test_target_behind_routes_around(self):
        pts = self.f.addElbowEdge("b", "a", from_port="E", to_port="W")
        self.assertTrue(_orthogonal(pts))
        self.assertGreater(pts[1][0], pts[0][0])    # leaves eastward first
        self.assertLess(pts[-2][0], pts[-1][0])     # enters a moving east

    def test_vertical_ports(self):
        self.f.addNode("c", 100, 300, ("circle", 20))
        pts = self.f.addElbowEdge("a", "c", from_port="S", to_port="N")
        self.assertEqual(pts, [(100.0, 120.0), (100.0, 280.0)])

    def test_waypoints_and_label_and_arrow(self):
        self.f.addElbowEdge("a", "b", waypoints=[(250, 100), (250, 250)], label="go & see")
        joined = "\n".join(self.f.contents)
        self.assertIn('xlink:href="#arrow"', joined)
        self.assertIn("go &amp; see", joined)

    def test_rounded_corners_use_quadratic_segments(self):
        self.f.addElbowEdge("a", "b", corner_radius=8)
        self.assertIn(" Q", self.f.contents[-2])
        self.f.addElbowEdge("a", "b", corner_radius=0, directed=False)
        self.assertNotIn(" Q", self.f.contents[-1])


class BugFixTests(unittest.TestCase):
    def test_polygon_y_has_two_decimals(self):
        c = Canvas(10, 10)
        c.addPolygon([(1, 2), (3, 4), (5, 6)])
        self.assertIn("1.00,2.00", c.contents[-1])

    def test_curved_line_zero_curvature_forwards_arrow_size(self):
        c = Canvas(10, 10)
        c.addCurvedLine(0, 0, 10, 0, 0, directed=True, arrow_size=3)
        self.assertIn("scale(3.0000 3.0000)", c.contents[-1])

    def test_legend_is_sorted(self):
        p = Plot(100, 100)
        p.addScatter([0.5], [0.5], label="scat") if hasattr(p, "addScatter") else p.legend_items.append(("scat", {"type": "scatter", "marker_type": "circle", "color": "red"}))
        p.addPlot([0, 1], [0, 1], label="line")
        p.addLegend(position=(10, 10))
        self.assertEqual([x[1]["type"] for x in p.legend_items], ["plot", "scatter"])

    def test_gradient_int_id(self):
        c = Canvas(10, 10)
        c.defineLinearGradient(1)
        self.assertEqual(c.getGradient(1), "url(#grad_1)")

    def test_gradient_spread_method_and_opacity_validation(self):
        c = Canvas(10, 10)
        c.defineLinearGradient("lin", spread_method="reflect")
        c.defineRadialGradient("rad", spread_method="repeat")
        self.assertIn('spreadMethod="reflect"', c.defs[0])
        self.assertIn('spreadMethod="repeat"', c.defs[1])
        with self.assertRaises(ValueError):
            c.defineLinearGradient("bad_op", stop_points=(0, 1), stop_colors=("red", "blue"), stop_opacities=(-0.1, 1.0))

    def test_canvas_and_figure_background(self):
        c = Canvas(100, 200, background="white")
        c.addText("Hi", 50, 50)
        self.assertEqual(len(c.contents), 1)
        svg = c.toSvg()
        self.assertLess(svg.index('fill="white"'), svg.index("Hi"))

        fig = Figure(200, 300, rows=1, cols=1, title="Header", background="#f8fafc")
        fig.subplot(0, 0)
        fig_svg = fig.toSvg()
        self.assertLess(fig_svg.index('fill="#f8fafc"'), fig_svg.index("Header"))

    def test_latex_labels_and_title_forward_color(self):
        p = Plot(200, 300)
        calls = []
        with patch.object(p, "addLaTeX", side_effect=lambda *args, **kwargs: calls.append(kwargs.get("color"))):
            p.addAxisLabels("x", "y", color="navy", xlatex=True, ylatex=True)
            p.addTitle("T", color="teal", latex=True)
        self.assertEqual(calls, ["navy", "navy", "teal"])

    def test_tex2svg_in_memory_cache_uniquifies_per_eq_num(self):
        external_figures._compile_tex_svg.cache_clear()
        fake_svg = '<svg viewBox="0 0 20 10"><g id="g0"><use xlink:href="#g0"/></g></svg>'
        with patch.object(external_figures, "run") as mock_run, \
             patch.object(external_figures.Path, "read_text", return_value=fake_svg):
            svg1, w1, h1 = external_figures.tex2svg("x^2", eq_num=1)
            svg2, w2, h2 = external_figures.tex2svg("x^2", eq_num=2)
            # Only 2 subprocess calls (pdflatex + inkscape) for the first invocation; second hits cache
            self.assertEqual(mock_run.call_count, 2)
        self.assertIn('id="eq1_g0"', svg1)
        self.assertIn('id="eq2_g0"', svg2)
        self.assertEqual((w1, h1), (20.0, 10.0))
        external_figures._compile_tex_svg.cache_clear()

    def test_parallelogram_both_spellings(self):
        f = Flow(200, 200)
        f.addNode("p", 100, 100, ("parallelogram", 80, 60, 60))
        f.addNode("q", 300, 100, ("paralellogram", 80, 60, 60))
        self.assertEqual(f.nodes["p"]["type"], "parallelogram")
        self.assertEqual(f.nodes["q"]["type"], "parallelogram")
        f.addEdge("p", "q")  # boundary intersection must still work


class HighValueFeatureTests(unittest.TestCase):
    def test_nice_ticks_and_legacy_easy_ticks(self):
        ticks = Plot._niceTicks(0, 10, 6)
        self.assertEqual(ticks, [(0.0, "0"), (2.0, "2"), (4.0, "4"), (6.0, "6"), (8.0, "8"), (10.0, "10")])
        frac_ticks = Plot._niceTicks(0, 1, 5)
        self.assertEqual(frac_ticks, [(0.0, "0"), (0.25, "0.25"), (0.5, "0.5"), (0.75, "0.75"), (1.0, "1")])

        p_nice = Plot(300, 500, x_range=(0, 7), y_range=(0, 10))
        p_nice.easyAxes()
        svg_nice = p_nice.toSvg()
        self.assertNotIn(".00<", svg_nice)
        self.assertIn(">5<", svg_nice)

        p_legacy = Plot(300, 500, x_range=(0, 7), y_range=(0, 10))
        p_legacy.easyAxes(nice=False)
        svg_legacy = p_legacy.toSvg()
        self.assertIn(".00<", svg_legacy)

    def test_negative_bars_and_bar_options(self):
        p = Plot(300, 400, x_range=(0, 4), y_range=(-5, 5))
        p.addBarPlot([1, 2, 3], [3, -4, 2], _y=0, bar_width=24, border="black", corner_radius=3, label="delta")
        rects = [line for line in p.contents if line.startswith("<rect")]
        self.assertEqual(len(rects), 3)
        for r in rects:
            m = re.search(r'height="([-0-9.]+)"', r)
            self.assertIsNotNone(m)
            self.assertGreater(float(m.group(1)), 0.0)
            self.assertIn('rx="3"', r)

    def test_horizontal_bar_and_gantt_chart(self):
        p = Plot(320, 600, x_range=(0, 12), y_range=(0, 4))
        tasks = [
            ("Spec", 0, 3, "#2563eb", 1.0),
            {"task": "Build", "start": 2, "duration": 5, "color": "#0f766e", "progress": 0.6, "text": "60%"},
            ("Verify", 6, 10, "#d97706"),
            ("Launch", 10, 10, "#dc2626"),  # milestone (start == end)
        ]
        p.addGantt(tasks, show_durations=True, label="Schedule")
        svg = p.toSvg()
        self.assertIn("Spec", svg)
        self.assertIn("Build", svg)
        self.assertIn("60%", svg)
        self.assertIn("<polygon", svg)  # milestone diamond
        self.assertEqual(len(p.legend_items), 1)

    def test_box_plot_from_samples_and_dicts(self):
        p = Plot(320, 500, x_range=(0, 4), y_range=(0, 20))
        samples = [
            [2, 4, 5, 5, 6, 6, 7, 8, 19],  # 19 is an outlier
            {"q1": 6, "median": 9, "q3": 12, "whislo": 3, "whishi": 15, "fliers": [1, 18], "mean": 9.2},
            [8, 9, 10, 10, 11, 12, 13],
        ]
        p.addBoxPlot(
            samples,
            positions=[1, 2, 3],
            color="cycle",
            show_outliers=True,
            show_means=True,
            labels=["A", "B", "C"],
            label="Distributions",
        )
        svg = p.toSvg()
        self.assertIn(">A<", svg)
        self.assertIn(">B<", svg)
        self.assertIn(">C<", svg)
        self.assertTrue(any(line.startswith("<circle") for line in p.contents))
        self.assertEqual(len(p.legend_items), 1)

    def test_fill_between_and_reference_lines(self):
        p = Plot(300, 400, x_range=(0, 10), y_range=(-2, 10))
        p.addFillBetween([0, 5, 10], [2, 6, 4], [1, 3, 2], label="Band")
        p.addHLine(0, color="gray", dashed=True, label="Zero")
        p.addVLine(5, color="crimson", dashed=True, label="Split")
        p.addLegend()
        svg = p.toSvg()
        self.assertIn("<polygon", svg)
        self.assertIn("Band", svg)
        self.assertIn("Zero", svg)
        self.assertIn("Split", svg)

    def test_step_plots_and_error_bars(self):
        p = Plot(300, 400, x_range=(0, 4), y_range=(0, 10))
        for mode in ("post", "pre", "mid"):
            p.addPlot([1, 2, 3], [2, 5, 3], step=mode)
        with self.assertRaises(ValueError):
            p.addPlot([1, 2], [2, 4], interp=True, step="post")
        with self.assertRaises(ValueError):
            p.addPlot([1, 2], [2, 4], step="invalid")

        p.addErrorBars([1, 2, 3], [2, 5, 3], yerr=[0.5, 1.0, 0.8], xerr=([0.1, 0.2, 0.1], [0.2, 0.3, 0.2]))
        svg = p.toSvg()
        self.assertIn("<path", svg)

    def test_diamond_and_stadium_flow_nodes(self):
        f = Flow(300, 500)
        f.addNode("start", 100, 150, ("stadium", 50, 120), label="Start")
        f.addNode("check", 300, 150, ("diamond", 80, 120), label="Valid?")
        self.assertEqual(f.getPort("start", "E"), (160.0, 150.0))
        self.assertEqual(f.getPort("start", "W"), (40.0, 150.0))
        self.assertEqual(f.getPort("check", "W"), (240.0, 150.0))
        self.assertEqual(f.getPort("check", "N"), (300.0, 110.0))
        self.assertEqual(f.getPort("check", "S"), (300.0, 190.0))
        # Diagonal intersection on diamond must satisfy |dx|/(w/2) + |dy|/(h/2) == 1
        px, py = f._getIntersectionWithContainer("check", 35)
        val = abs(px - 300.0) / 60.0 + abs(py - 150.0) / 40.0
        self.assertAlmostEqual(val, 1.0, places=6)
        f.addEdge("start", "check", directed=True)

    def test_auto_node_dimensions_from_text_metrics(self):
        f = Flow(400, 600)
        f.addNode("wide", 100, 100, ("rectangle", "auto", "auto", 8), label="WWWW")
        f.addNode("narrow", 300, 100, ("rectangle", "auto", "auto", 8), label="iiii")
        self.assertGreater(f.nodes["wide"]["w"], f.nodes["narrow"]["w"])
        self.assertEqual(f.nodes["wide"]["rx"], 8)

        label = "Process step"
        f.addNode("step", 200, 200, ("rectangle", "auto", "auto"), label=label, text_size=16)
        expected_w = text_width(label, 16) + 2 * 0.6 * 16
        expected_h = 1.2 * 16 + 2 * 0.4 * 16
        self.assertAlmostEqual(f.nodes["step"]["w"], expected_w, places=4)
        self.assertAlmostEqual(f.nodes["step"]["h"], expected_h, places=4)

        # Multi-line label and partial auto dimension
        f.addNode("multi", 400, 200, ("rectangle", "auto", 140), label=["First", "Second line"], text_size=14)
        self.assertEqual(f.nodes["multi"]["w"], 140)
        self.assertAlmostEqual(f.nodes["multi"]["h"], 2 * 1.2 * 14 + 2 * 0.4 * 14, places=4)

    def test_auto_node_dimensions_all_shapes_and_edges(self):
        style = FlowStyle(node_shape=("rectangle", "auto", "auto", 6), text_size=15)
        f = Flow(400, 800, style=style)
        f.addNode("rect", 100, 100, label="Default Auto")
        f.addNode("circ", 250, 100, ("circle", "auto"), label="Node")
        f.addNode("stad", 400, 100, ("stadium", "auto", "auto"), label="Deploy")
        f.addNode("diam", 550, 100, ("diamond", "auto", "auto"), label="Valid?")
        f.addNode("ell", 700, 100, ("ellipse", "auto", "auto"), label="Input")
        f.addNode("para", 400, 250, ("parallelogram", "auto", "auto", 60), label="Data")

        for nid in ("rect", "stad", "diam", "para"):
            box_h, box_w, _, _ = f._nodeTextBox(f.nodes[nid]["label"], 15)
            self.assertGreaterEqual(f.nodes[nid]["h"], box_h - 1e-6)
            self.assertGreaterEqual(f.nodes[nid]["w"], box_w - 1e-6)

        c_h, c_w, _, _ = f._nodeTextBox("Node", 15)
        self.assertGreaterEqual(2 * f.nodes["circ"]["r"], max(c_h, c_w))

        e_h, e_w, _, _ = f._nodeTextBox("Input", 15)
        # Padded box corners (e_w/2, e_h/2) lie on or inside the ellipse
        a, b = f.nodes["ell"]["a"], f.nodes["ell"]["b"]
        self.assertLessEqual((e_w / 2 / a) ** 2 + (e_h / 2 / b) ** 2, 1.0 + 1e-6)

        f.addEdge("rect", "circ", directed=True)
        f.addEdge("circ", "stad", directed=True)
        f.addEdge("stad", "diam", directed=True)
        f.addEdge("diam", "ell", directed=True)
        f.addElbowEdge("diam", "para")


class FlowAutomationTests(unittest.TestCase):
    """Tests for Flow bounds protection, auto-sizing, obstacle routing, port spreading, and smart labels."""

    @staticmethod
    def _assert_texts_inside_svg(tc: unittest.TestCase, svg: str) -> tuple[float, float]:
        root = ET.fromstring(svg)
        svg_w = float(root.attrib["width"])
        svg_h = float(root.attrib["height"])

        def parse_tf(tf: str) -> tuple[float, float, float]:
            tx = ty = rot = 0.0
            m_tr = re.search(r"translate\(\s*([-0-9.]+)[,\s]+([-0-9.]+)\s*\)", tf)
            if m_tr:
                tx, ty = float(m_tr.group(1)), float(m_tr.group(2))
            m_rot = re.search(r"rotate\(\s*([-0-9.]+)\s*\)", tf)
            if m_rot:
                rot = float(m_rot.group(1))
            return tx, ty, rot

        def walk(el: ET.Element, ox: float, oy: float) -> None:
            tag = el.tag.rsplit("}", 1)[-1]
            tx, ty, rot = parse_tf(el.attrib.get("transform", ""))
            if tag == "g":
                for ch in el:
                    walk(ch, ox + tx, oy + ty)
                return
            if tag != "text":
                return
            sz = float(el.attrib.get("font-size", "16"))
            anc = el.attrib.get("text-anchor", "start")
            base = el.attrib.get("dominant-baseline", "auto")
            px, py = ox + tx, oy + ty
            tspans = [c for c in el if c.tag.rsplit("}", 1)[-1] == "tspan"]
            lines = [(c.text or "") for c in tspans] if tspans else [el.text or ""]
            if not any(s.strip() for s in lines):
                return
            w = max(text_width(s, sz) for s in lines)
            h = sz * (1.0 + 1.2 * (len(lines) - 1))
            lx0, lx1 = (0.0, w) if anc == "start" else ((-w, 0.0) if anc == "end" else (-0.5 * w, 0.5 * w))
            ly0, ly1 = (0.0, h) if base == "hanging" else ((-0.5 * h, 0.5 * h) if base == "middle" else (-h, 0.0))
            th = math.radians(rot)
            ct, st = math.cos(th), math.sin(th)
            xs = [px + lx * ct - ly * st for lx in (lx0, lx1) for ly in (ly0, ly1)]
            ys = [py + lx * st + ly * ct for lx in (lx0, lx1) for ly in (ly0, ly1)]
            tc.assertGreaterEqual(min(xs), -0.5, f"left clip on {lines!r}")
            tc.assertLessEqual(max(xs), svg_w + 0.5, f"right clip on {lines!r}")
            tc.assertGreaterEqual(min(ys), -0.5, f"top clip on {lines!r}")
            tc.assertLessEqual(max(ys), svg_h + 0.5, f"bottom clip on {lines!r}")

        for child in root:
            walk(child, 0.0, 0.0)
        return svg_w, svg_h

    def test_default_flow_style_auto_shapes_and_balanced_wrapping(self):
        f = Flow(300, 600)
        # Labeled default node becomes an auto-sized rounded rectangle; unlabeled becomes a compact circle.
        f.addNode("labeled", 140, 100, label="Validate Schema")
        f.addNode("vertex", 360, 100)
        self.assertEqual(f.nodes["labeled"]["type"], "rectangle")
        self.assertGreater(f.nodes["labeled"]["w"], text_width("Validate Schema", 16))
        self.assertEqual(f.nodes["vertex"]["type"], "circle")

        # Long single-line label wraps automatically with balanced line widths.
        f.addNode(
            "long_auto",
            260,
            210,
            label="Validate the incoming customer record against master ERP schema",
        )
        wrapped = f.nodes["long_auto"]["label"]
        self.assertIsInstance(wrapped, list)
        self.assertGreaterEqual(len(wrapped), 2)
        self.assertLess(f.nodes["long_auto"]["w"], 260.0)

        # Fixed-width rectangle wraps an over-wide string instead of spilling outside the box.
        f.addNode("fixed_w", 480, 210, ("rectangle", "auto", 130, 8), label="Reconcile multi-echelon inventory buffers")
        self.assertEqual(f.nodes["fixed_w"]["w"], 130)
        self.assertIsInstance(f.nodes["fixed_w"]["label"], list)
        self.assertGreater(len(f.nodes["fixed_w"]["label"]), 1)
        self._assert_texts_inside_svg(self, f.toSvg())

    def test_zero_dimension_flow_and_overflow_bounds_protection(self):
        # Flow() with omitted dimensions sizes itself tightly around rows, upper self-loops, and bottom feedback loops.
        f = Flow(style=FlowStyle.theme("ocean"), background="white")
        ids = f.addRow(
            ["Order History", "Demand PMF", "FFT Convolution", "Reorder Point"],
            edge_labels=["365d log", "FFT", "exact p95"],
        )
        f.addSelfEdge(ids[2], theta1=240, theta2=300, curvature=95, directed=True, label="cache warm")
        f.addElbowEdge(ids[-1], ids[0], label="nightly recalibration")
        svg = f.toSvg()
        w, h = self._assert_texts_inside_svg(self, svg)
        self.assertGreater(w, 450.0)
        self.assertGreater(h, 170.0)
        self.assertGreater(f._top_shift_y, 10.0)  # upper self-loop shifted down into view

        # Inside a Figure, an expanding subflow grows the figure cleanly; inside a Slide, slide stays 720x1280.
        fig = Figure(180, 620, rows=1, cols=1, background="white")
        sf = fig.subflow(0, 0, style=FlowStyle.theme("slate"))
        sf.addRow(["Step A", "Step B", "Step C"])
        sf.addSelfEdge("Step B", theta1=240, theta2=300, curvature=110, label="top loop")
        fig_svg = fig.toSvg()
        ET.fromstring(fig_svg)
        self.assertGreater(fig.height, 180.0)

        deck = Presentation("Flow Deck")
        slide = deck.addSlide("Pipeline")
        s_flow = slide.subflow(0, 0)
        s_flow.addRow(["Ingest Historical Demand", "Fit Discrete PMF", "Convolve Lead Time", "Optimize Base Stock", "Export"])
        s_flow.addElbowEdge("Export", "Ingest Historical Demand", label="feedback")
        self.assertEqual((slide.height, slide.width), (720, 1280))
        ET.fromstring(slide.toSvg())

    def test_edge_label_aware_gaps_prevent_node_and_label_collisions(self):
        f = Flow(160, 520, style=FlowStyle.theme("ocean"))
        long_edge = "convolve with one-period demand"
        ids = f.addRow(["Stage 1", "Stage 2", "Stage 3"], edge_labels=[long_edge, "ok"])
        n0, n1, n2 = (f.nodes[i] for i in ids)
        gap01 = (n1["x"] - n1["w"] / 2.0) - (n0["x"] + n0["w"] / 2.0)
        gap12 = (n2["x"] - n2["w"] / 2.0) - (n1["x"] + n1["w"] / 2.0)
        lbl_w = text_width(long_edge, f._defaultEdgeTextSize())
        self.assertGreater(gap01, lbl_w + 10.0)
        self.assertGreater(gap12, 20.0)
        self._assert_texts_inside_svg(self, f.toSvg())

    def test_obstacle_aware_elbow_routing_and_shared_port_spreading(self):
        f = Flow(260, 760, style=FlowStyle.theme("slate"))
        ids = f.addRow(["Load", "Validate", "Transform", "Publish"])
        # Place an extra obstacle node below Validate to verify deeper obstacle clearance too.
        val_x, val_y = f.nodes["Validate"]["x"], f.nodes["Validate"]["y"]
        f.addNode("Quarantine", val_x, val_y + 75, label="Quarantine")

        # 1. Omitted from_port/to_port/waypoints between non-adjacent row nodes must detour around all middle nodes!
        pts_back = f.addElbowEdge("Publish", "Load", label="full retry")
        self.assertTrue(_orthogonal(pts_back))
        for mid_id in ("Validate", "Transform", "Quarantine"):
            box = f._nodeBBox(mid_id, pad=2.0)
            for pa, pb in zip(pts_back[:-1], pts_back[1:]):
                self.assertFalse(Flow._segHitsBox(pa, pb, box), f"elbow route hit obstacle {mid_id}: {pts_back}")

        # 2. Second feedback loop sharing Load'sarrival face spreads ports and separates parallel horizontal trunks!
        pts_inner = f.addElbowEdge("Transform", "Load", from_port="S", to_port="S", label="partial retry")
        # Re-fetch updated first edge route from record after live port spreading:
        pts_outer_updated = f._elbow_records[0]["points"]
        self.assertNotAlmostEqual(pts_inner[-1][0], pts_outer_updated[-1][0], places=2)
        horiz_y_inner = max(p[1] for p in pts_inner)
        horiz_y_outer = max(p[1] for p in pts_outer_updated)
        self.assertGreater(abs(horiz_y_outer - horiz_y_inner), 12.0)
        self._assert_texts_inside_svg(self, f.toSvg())

    def test_outward_elbow_labels_halo_and_latex_label_gap(self):
        f = Flow(240, 500, style=FlowStyle.theme("midnight"), background="#0f172a")
        f.addNode("a", 120, 80, label="Start")
        f.addNode("b", 380, 80, label="End")
        pts_u = f.addElbowEdge("b", "a", from_port="S", to_port="S", stub=30, label="bottom loop")
        u_y = max(p[1] for p in pts_u)
        # Bottom U-turn label must sit BELOW u_y with hanging baseline and dark-theme halo.
        lbl_el = next(el for el in reversed(f.contents) if el.startswith("<text"))
        m_tr = re.search(r"translate\(([-0-9.]+) ([-0-9.]+)\)", lbl_el)
        self.assertIsNotNone(m_tr)
        self.assertGreater(float(m_tr.group(2)), u_y)
        self.assertIn('dominant-baseline="hanging"', lbl_el)
        self.assertIn('paint-order="stroke"', lbl_el)
        self.assertIn('stroke="#0f172a"', lbl_el)

        # Left U-turn label must sit to the LEFT of the vertical trunk with text-anchor="end".
        f.addNode("c", 120, 180, label="Below")
        pts_left = f.addElbowEdge("a", "c", from_port="W", to_port="W", stub=25, label="left loop")
        left_x = min(p[0] for p in pts_left)
        lbl_left = next(el for el in reversed(f.contents) if el.startswith("<text"))
        m_tr2 = re.search(r"translate\(([-0-9.]+) ([-0-9.]+)\)", lbl_left)
        self.assertLess(float(m_tr2.group(1)), left_x)
        self.assertIn('text-anchor="end"', lbl_left)

        # Canvas.addLine and addCurvedLine apply nonzero label_gap for latex=True as well.
        c = Canvas(200, 300)
        recorded = []
        with patch.object(c, "addLaTeX", side_effect=lambda tex, x, y, **kw: recorded.append((x, y))):
            c.addLine(50, 100, 250, 100, label="x^2", text_size=16, latex=True, label_gap=0.5)
            c.addCurvedLine(50, 100, 250, 100, 40, label="y^2", text_size=16, latex=True, label_gap=0.5)
        self.assertLess(recorded[0][1], 100.0 - 7.0)
        self.assertLess(recorded[1][1], 80.0 - 7.0)

    def test_compact_mixed_shapes_backward_feedback_and_collision_free_labels(self):
        # 1) Mixed shapes in addGrid must NOT bloat circles or parallelograms to rectangle width:
        f = Flow(style=FlowStyle.theme("ocean"), background="white")
        f.addGrid(
            [
                [
                    ("s", "Start Pipeline\n02:00 UTC"),
                    {"id": "io", "label": "Kafka Stream\n14M events", "shape": "parallelogram"},
                    {"id": "chk", "label": "Schema Valid?"},
                ],
                [
                    {"id": "api", "label": "Quotes\nAPI", "shape": "circle"},
                    ("opt", "CVaR Optimizer\nMulti-echelon MIP"),
                    ("gate", "Budget OK?"),
                ],
            ],
            connect=False,
        )
        self.assertLess(f.nodes["api"]["w"], 115.0)
        self.assertLess(f.nodes["io"]["h"], 60.0)

        # 2) Forward + backward feedback edges between adjacent row nodes route backward edge via U-turn:
        f.addElbowEdge("opt", "gate", label="candidate POs")
        pts_back = f.addElbowEdge("gate", "opt", label="Exceeds cap: tighten lambda & re-solve", dashed=True)
        rec_back = f._elbow_records[-1]
        self.assertIn((rec_back["from_port"], rec_back["to_port"]), (("S", "S"), ("N", "N")))
        self.assertTrue(_orthogonal(pts_back))
        self._assert_texts_inside_svg(self, f.toSvg())

    def test_slide_subflow_compact_spacing_and_diagonal_forward_ports(self):
        deck = Presentation("Flow Optimization Deck")
        slide = deck.addSlide("Architecture")
        sf = slide.subflow(0, 0, caption="Routed slide subflow")
        sf.addGrid(
            [
                [
                    ("a", "Start Ingest"),
                    {"id": "b", "label": "Event Stream", "shape": "parallelogram"},
                    {"id": "c", "label": "Feature Store", "shape": "ellipse"},
                    ("d", "Drift OK?"),
                ],
                [
                    {"id": "e", "label": "Spot Quotes", "shape": "circle"},
                    ("f", "PMF Convolution"),
                    ("g", "CVaR Optimizer"),
                    ("h", "Done"),
                ],
            ],
            connect=False,
        )
        sf.addElbowEdge("a", "b", label="events")
        sf.addElbowEdge("b", "c", label="append")
        sf.addElbowEdge("c", "d", label="check")
        sf.addElbowEdge("d", "f", label="Yes")
        sf.addElbowEdge("d", "b", label="No", dashed=True)
        sf.addElbowEdge("e", "g", label="quotes")
        sf.addElbowEdge("f", "g", label="quantiles")
        sf.addElbowEdge("g", "h", label="commit")
        pts_skip = sf.addElbowEdge("a", "f", label="manual override skip", dashed=True)

        # 1) No giant vertical chasm between the two rows inside a full-slide subflow:
        row_dy = sf.nodes["f"]["y"] - sf.nodes["a"]["y"]
        self.assertLess(row_dy, 220.0)

        # 2) Diagonal top-left -> bottom-second-col edge exits forward (S or E), never backward (W):
        rec_skip = sf._elbow_records[-1]
        self.assertIn(rec_skip["from_port"], ("S", "E"))
        self.assertIn(rec_skip["to_port"], ("N", "W"))
        self.assertTrue(_orthogonal(pts_skip))
        ET.fromstring(slide.toSvg())

    def test_wide_parallelogram_shared_ports_loop_free_elbows_and_gantt_legend(self):
        from svgflow import Plot, PlotStyle

        # 1) Shared East/West slots on a wide parallelogram must stay strictly on the slanted E/W edges,
        # never spilling onto the top or bottom horizontal borders.
        f = Flow(400, 960, style=FlowStyle.theme("forest"))
        f.addNode("sink_top", 820, 90, label="Hot Cache Sink")
        f.addNode(
            "join",
            480,
            220,
            shape=("parallelogram", "auto", "auto", 65),
            label="Flink Stateful Join\nrocksdb://ckpt_dir/epoch_4092",
        )
        f.addNode("watchdog", 820, 220, shape=("ellipse", "auto", "auto"), label="SLA Watchdog")
        f.addElbowEdge("join", "sink_top", label="upsert hot")
        f.addElbowEdge("watchdog", "join", label="rescale", dashed=True)

        p1, p2, _, _ = f.nodes["join"]["points"]
        y_top, y_bot = float(p1[1]), float(p2[1])
        for rec in f._elbow_records:
            pts = rec["points"]
            attach = pts[0] if rec["node1"] == "join" else pts[-1]
            self.assertGreater(float(attach[1]), y_top + 4.0)
            self.assertLess(float(attach[1]), y_bot - 4.0)

        # 2) _erasePolylineLoops removes any orthogonal self-intersection loop while keeping port tangents.
        looped = [(420.0, 144.0), (441.0, 144.0), (441.0, 175.0), (433.0, 175.0), (433.0, 168.0), (454.0, 168.0)]
        cleaned = Flow._erasePolylineLoops(looped)
        self.assertEqual(cleaned, [(420.0, 144.0), (441.0, 144.0), (441.0, 168.0), (454.0, 168.0)])

        # 3) Gantt auto-legend places legend in empty top-right (NE) and records external right-side notes.
        p = Plot(260, 820, style=PlotStyle.theme("ocean"))
        p.easyAxes(directed=False, grid=True)
        p.addGantt(
            [
                {"task": "1. Trigger", "start": 0.0, "end": 1.5, "text": "1.5 ms"},
                {"task": "2. Ramp", "start": 1.5, "end": 9.0, "text": "7.5 ms"},
                {"task": "3. Seal", "start": 21.0, "end": 24.0, "text": "Queued"},
            ],
            color="cycle",
        )
        p.addVLine(14.0, color="#dc2626", dashed=True, label="T+14 ms")
        p.addLegend()
        p.toSvg()
        self.assertEqual(p._last_legend_anchor, "NE")

    def test_centered_cardinal_self_loops_and_stacked_diamond_grid_spacing(self):
        # 1) North self-loop on a parallelogram centers on the top horizontal edge (not node center x),
        #    and East self-loop on a wide rectangle stays strictly on the vertical East face.
        f = Flow(320, 620, style=FlowStyle.theme("ocean"))
        f.addNode("para", 180, 140, shape=("parallelogram", "auto", "auto", 65), label="Cold Archive\nS3 Glacier")
        f.addNode("wide", 440, 140, shape=("rectangle", "auto", "auto", 10), label="Shard Router\nHash ring 2^16")
        f.addSelfEdge("para", port="N", curvature=54, directed=True, label="compact")
        f.addSelfEdge("wide", port="E", curvature=56, directed=True, label="rebalance")

        p1_p, _, _, p4_p = f.nodes["para"]["points"]
        top_mid_x = 0.5 * (float(p4_p[0]) + float(p1_p[0]))
        para_path = next(el for el in f.contents if el.startswith('<path d="M') and "C" in el)
        nums_p = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", para_path)]
        # top_mid_x is shifted ~+7.3px right of node center (180); endpoints center on top_mid_x (within ~1.1px arrowhead trim)
        self.assertGreater(top_mid_x, 185.0)
        self.assertAlmostEqual(0.5 * (nums_p[0] + nums_p[6]), top_mid_x, delta=1.5)

        wide_paths = [el for el in f.contents if el.startswith('<path d="M') and "C" in el]
        nums_w = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", wide_paths[-1])]
        wy_top = float(f.nodes["wide"]["y"]) - 0.5 * float(f.nodes["wide"]["h"])
        wy_bot = float(f.nodes["wide"]["y"]) + 0.5 * float(f.nodes["wide"]["h"])
        self.assertGreater(nums_w[1], wy_top + 4.0)
        self.assertLess(nums_w[7], wy_bot - 4.0)

        # 2) Stacked diamonds in addGrid keep exact measured wrapping (no post-layout height inflation)
        #    and maintain comfortable tip-to-tip clearance (>= 4.5 * text_size).
        g = Flow(style=FlowStyle.theme("sunset", text_size=12.0), background="white")
        g.addGrid(
            [
                [{"id": "d1", "label": "Cholesky $L L^\\top = H$\nSPD OK?", "shape": "diamond"}],
                [{"id": "d2", "label": "Outer Iter $k < k_{\\max}$?\nCompute KKT $r_k$", "shape": "diamond"}],
            ],
            connect=False,
        )
        g.addElbowEdge("d1", "d2", label="SPD OK")
        n1, n2 = g.nodes["d1"], g.nodes["d2"]
        tip_gap = (float(n2["y"]) - 0.5 * float(n2["h"])) - (float(n1["y"]) + 0.5 * float(n1["h"]))
        self.assertGreaterEqual(tip_gap, 52.0)

    def test_explicit_gap_col_gap_and_row_gap_on_flow_layouts(self):
        # 1) addRow: tight scalar gap on auto-sized Flow AND per-corridor wide gap list on explicit Flow
        f_tight = Flow(background="white")
        f_tight.addRow(["Step A", "Step B", "Step C"], gap=18)
        na, nb, nc = f_tight.nodes["Step A"], f_tight.nodes["Step B"], f_tight.nodes["Step C"]
        self.assertAlmostEqual((nb["x"] - nb["w"] / 2) - (na["x"] + na["w"] / 2), 18.0, places=2)
        self.assertAlmostEqual((nc["x"] - nc["w"] / 2) - (nb["x"] + nb["w"] / 2), 18.0, places=2)

        f_wide = Flow(220, 460, background="white")
        f_wide.addRow(["N1", "N2", "N3"], gap=[26, 150])
        w1, w2, w3 = f_wide.nodes["N1"], f_wide.nodes["N2"], f_wide.nodes["N3"]
        self.assertAlmostEqual((w2["x"] - w2["w"] / 2) - (w1["x"] + w1["w"] / 2), 26.0, places=2)
        self.assertAlmostEqual((w3["x"] - w3["w"] / 2) - (w2["x"] + w2["w"] / 2), 150.0, places=2)

        # 2) addColumn: per-corridor vertical gap sequence
        f_col = Flow(background="white")
        f_col.addColumn(["Top", "Mid", "Bot"], gap=[20, 96])
        ct, cm, cb = f_col.nodes["Top"], f_col.nodes["Mid"], f_col.nodes["Bot"]
        self.assertAlmostEqual((cm["y"] - cm["h"] / 2) - (ct["y"] + ct["h"] / 2), 20.0, places=2)
        self.assertAlmostEqual((cb["y"] - cb["h"] / 2) - (cm["y"] + cm["h"] / 2), 96.0, places=2)

        # 3) addGrid: separate col_gap sequence + row_gap scalar, and uniform gap= shorthand
        f_grid = Flow(background="white")
        f_grid.addGrid([["A", "B", "C"], ["D", "E", "F"]], col_gap=[32, 118], row_gap=84)
        ga, gb, gc, gd = f_grid.nodes["A"], f_grid.nodes["B"], f_grid.nodes["C"], f_grid.nodes["D"]
        self.assertAlmostEqual((gb["x"] - gb["w"] / 2) - (ga["x"] + ga["w"] / 2), 32.0, places=2)
        self.assertAlmostEqual((gc["x"] - gc["w"] / 2) - (gb["x"] + gb["w"] / 2), 118.0, places=2)
        self.assertAlmostEqual((gd["y"] - gd["h"] / 2) - (ga["y"] + ga["h"] / 2), 84.0, places=2)

        f_uni = Flow(background="white")
        f_uni.addGrid([["U1", "U2"], ["U3", "U4"]], gap=74)
        u1, u2, u3 = f_uni.nodes["U1"], f_uni.nodes["U2"], f_uni.nodes["U3"]
        self.assertAlmostEqual((u2["x"] - u2["w"] / 2) - (u1["x"] + u1["w"] / 2), 74.0, places=2)
        self.assertAlmostEqual((u3["y"] - u3["h"] / 2) - (u1["y"] + u1["h"] / 2), 74.0, places=2)

        # 4) Validation errors for negative or mismatched gap sequences
        with self.assertRaises(ValueError):
            Flow().addRow(["X", "Y"], gap=-5)
        with self.assertRaises(ValueError):
            Flow().addGrid([["A", "B", "C"]], col_gap=[40])

    def test_late_addNode_reroutes_earlier_elbows_and_batch_order_independence(self):
        # 1) Adding an obstacle node AFTER addElbowEdge automatically re-routes the earlier edge around it
        f = Flow(300, 620, style=FlowStyle.theme("ocean"), background="white")
        f.addNode("a", 100, 150, label="Source A")
        f.addNode("c", 520, 150, label="Target C")
        pts = f.addElbowEdge("a", "c", label="skip route")
        self.assertEqual(len(pts), 2)  # initially unobstructed straight horizontal segment

        # Late obstacle placed directly on the straight path between "a" and "c"
        f.addNode("b", 310, 150, label="Late Obstacle B")
        self.assertGreaterEqual(len(pts), 4)  # returned list updated in-place to detour polyline
        self.assertTrue(_orthogonal(pts))
        b_box = f._nodeBBox("b", pad=2.0)
        for p0, p1 in zip(pts[:-1], pts[1:]):
            self.assertFalse(Flow._segHitsBox(p0, p1, b_box))
        svg_late = f.toSvg()
        ET.fromstring(svg_late)
        self.assertEqual(svg_late.count(">skip route<"), 1)

        # 2) with flow.batch(): supports arbitrary declaration order (edges before nodes)
        #    and produces the exact same routes & SVG as standard nodes-first construction.
        node_specs = [
            ("n1", 110, 90, ("stadium", "auto", "auto"), "Ingest"),
            ("n2", 320, 90, ("diamond", "auto", "auto"), "Valid?"),
            ("n3", 530, 90, ("rectangle", "auto", "auto", 10), "Commit"),
            ("n4", 320, 230, ("parallelogram", "auto", "auto", 65), "Dead Letter"),
        ]
        edge_specs = [
            ("n1", "n2", {"label": "events"}),
            ("n2", "n3", {"label": "Yes"}),
            ("n2", "n4", {"label": "No", "dashed": True, "color": "#dc2626"}),
            ("n3", "n1", {"label": "recalibrate", "dashed": True}),
            ("n4", "n1", {"label": "replay"}),
        ]

        f_std = Flow(320, 660, style=FlowStyle.theme("slate"), background="white")
        for nid, nx, ny, shp, lbl in node_specs:
            f_std.addNode(nid, nx, ny, shape=shp, label=lbl)
        std_pts = [f_std.addElbowEdge(u, v, **kw) for u, v, kw in edge_specs]

        f_bat = Flow(320, 660, style=FlowStyle.theme("slate"), background="white")
        with f_bat.batch():
            # Declare all elbow edges BEFORE any nodes exist!
            bat_pts = [f_bat.addElbowEdge(u, v, **kw) for u, v, kw in edge_specs]
            for nid, nx, ny, shp, lbl in node_specs:
                f_bat.addNode(nid, nx, ny, shape=shp, label=lbl)

        self.assertEqual(bat_pts, std_pts)
        self.assertEqual(f_bat.toSvg(), f_std.toSvg())

        # 3) Missing node ID still raises KeyError when exiting with flow.batch():
        f_bad = Flow(200, 400)
        with self.assertRaises(KeyError):
            with f_bad.batch():
                f_bad.addElbowEdge("exists", "missing_target")
                f_bad.addNode("exists", 100, 100, label="Exists")

    def test_unified_node_geometry_matches_layout_premeasurement_across_all_shapes(self):
        shapes_to_check = [
            ("c_auto", ("circle", "auto"), "Rate Limiter\nToken bucket"),
            ("c_fix", ("circle", 34), "Long circle label that wraps inside fixed radius"),
            ("r_auto", ("rectangle", "auto", "auto", 10), "Order Saga\nState Machine"),
            ("r_fix", ("rectangle", 36, 95, 8), "Long fixed width rectangle label wrapping to three lines"),
            ("s_auto", ("stadium", "auto", "auto"), "202 Accepted\nPoll URI"),
            ("d_auto", ("diamond", "auto", "auto"), "Cholesky $L L^\\top = H$\nSPD OK?"),
            ("e_auto", ("ellipse", "auto", "auto"), "Anti-Entropy\nMerkle Gossip"),
            ("p_auto", ("parallelogram", "auto", "auto", 65), "Wide Parallelogram\nrocksdb://ckpt_dir/epoch_4092"),
            ("p_semi", ("parallelogram", "auto", 90, 62), "Semi-auto diag"),
            ("p_fix", ("parallelogram", 150, 110, 60), "Fixed parallelogram diagonals"),
        ]
        f = Flow(800, 800, style=FlowStyle.theme("ocean", text_size=12.0))
        used: set[str] = set()
        for idx, (nid, shp, lbl) in enumerate(shapes_to_check):
            cfg = f._normalizeLayoutNode({"id": nid, "label": lbl, "shape": shp}, used, "auto", {})
            resolved_sh, pre_w, pre_h, _ = f._resolveLayoutShapeAndBox(cfg)
            cfg["shape"] = resolved_sh
            f._emitNodeFromDict(cfg, 200.0, 60.0 + idx * 70.0)
            nd = f.nodes[nid]
            self.assertAlmostEqual(float(nd["w"]), pre_w, places=6, msg=f"width drift on {nid}")
            self.assertAlmostEqual(float(nd["h"]), pre_h, places=6, msg=f"height drift on {nid}")

    def test_subgraph_groups_nested_z_order_and_non_member_detour(self):
        # 1) Nested groups paint behind all nodes/edges, with outer group behind inner group,
        #    and external non-member elbow edges detour cleanly around the group container.
        f = Flow(340, 760, style=FlowStyle.theme("ocean"), background="white")
        f.addNode("ext_l", 90, 180, label="Edge Client")
        f.addNode("g_top", 370, 155, label="Private DB")
        f.addNode("g_bot", 370, 235, label="Replica WAL")
        f.addNode("ext_r", 660, 180, label="Audit Sink")

        inner_box = f.addGroup(
            ["g_top", "g_bot"],
            label="Encrypted Storage",
            id="inner_grp",
            pad=14,
            header_band=True,
        )
        outer_box = f.addGroup(
            ["inner_grp"],
            label="VPC Isolated Subnet",
            id="outer_grp",
            pad=18,
            dashed=True,
        )
        self.assertLess(outer_box[0], inner_box[0])
        self.assertLess(outer_box[1], inner_box[1])
        self.assertGreater(outer_box[2], inner_box[2])
        self.assertGreater(outer_box[3], inner_box[3])

        # External arrow between ext_l and ext_r must detour around outer_grp!
        pts_ext = f.addElbowEdge("ext_l", "ext_r", label="bypass audit")
        for p0, p1 in zip(pts_ext[:-1], pts_ext[1:]):
            self.assertFalse(Flow._segHitsBox(p0, p1, outer_box))

        # Member arrow from ext_l into g_top is allowed to enter the group cleanly
        pts_in = f.addElbowEdge("ext_l", "g_top", label="write")
        self.assertGreaterEqual(len(pts_in), 2)

        svg = f.toSvg()
        ET.fromstring(svg)
        # Outer group appears before inner group, and both appear before any node label in SVG paint order
        self.assertLess(svg.index("VPC Isolated Subnet"), svg.index("Encrypted Storage"))
        self.assertLess(svg.index("Encrypted Storage"), svg.index("Edge Client"))

    def test_swimlanes_horizontal_vertical_and_auto_rank(self):
        # 1) Horizontal slot-aligned swimlanes
        f_h = Flow(style=FlowStyle.theme("slate", text_size=12.0), background="white")
        lane_ids = f_h.addSwimlanes(
            [
                ("Client Tier", [("req", "Submit Order"), None, ("ok", "202 Accepted")]),
                ("Gateway & Auth", [("gw", "Envoy Proxy"), ("auth", "JWT Valid?"), None]),
                ("Ledger & Events", [None, ("db", "Append Journal"), ("cdc", "Publish Outbox")]),
            ],
            edges=[
                ("req", "gw", "HTTPS"),
                ("gw", "auth", "bearer"),
                ("auth", "db", "Valid"),
                ("db", "cdc", "commit"),
                ("cdc", "ok", {"label": "poll URI", "dashed": True}),
            ],
            orientation="horizontal",
        )
        self.assertEqual(len(lane_ids), 3)
        self.assertLess(f_h.nodes["req"]["y"], f_h.nodes["gw"]["y"])
        self.assertLess(f_h.nodes["gw"]["y"], f_h.nodes["db"]["y"])
        self.assertAlmostEqual(f_h.nodes["req"]["x"], f_h.nodes["gw"]["x"], places=2)
        self.assertAlmostEqual(f_h.nodes["auth"]["x"], f_h.nodes["db"]["x"], places=2)
        ET.fromstring(f_h.toSvg())

        # 2) Vertical swimlanes with auto_rank=True and dark theme
        f_v = Flow(style=FlowStyle.theme("midnight", text_size=12.0), background="#0f172a")
        f_v.addSwimlanes(
            {
                "Ingest": [("s1", "Webhook"), ("s4", "Ack")],
                "Compute": [("s2a", "Score A"), ("s2b", "Score B"), ("s3", "Merge")],
            },
            edges=[
                ("s1", "s2a", "fan 1"),
                ("s1", "s2b", "fan 2"),
                ("s2a", "s3"),
                ("s2b", "s3"),
                ("s3", "s4", "done"),
            ],
            orientation="vertical",
            auto_rank=True,
            lane_gap=8,
        )
        # In vertical auto_rank mode, y increases with topological stage and x stays inside each column lane
        self.assertLess(f_v.nodes["s1"]["y"], f_v.nodes["s2a"]["y"])
        self.assertLess(f_v.nodes["s2a"]["y"], f_v.nodes["s3"]["y"])
        self.assertLess(f_v.nodes["s3"]["y"], f_v.nodes["s4"]["y"])
        self.assertLess(f_v.nodes["s1"]["x"], f_v.nodes["s2a"]["x"])
        self.assertNotEqual(f_v.nodes["s2a"]["x"], f_v.nodes["s2b"]["x"])
        ET.fromstring(f_v.toSvg())

    def test_automatic_sugiyama_dag_layering_directions_cycles_and_groups(self):
        # 1) Branching DAG with skip-layer edge, feedback retry cycle, self-loop, and declarative groups
        f = Flow(style=FlowStyle.theme("forest", text_size=12.0), background="white")
        layers = f.addDag(
            nodes=[
                {"id": "ing", "label": "Ingest Stream", "shape": "stadium", "group": "Ingress"},
                {"id": "val", "label": "Schema OK?", "shape": "diamond", "group": "Ingress"},
                {"id": "fe", "label": "Feature Join", "group": "Inference"},
                {"id": "mdl", "label": "XGBoost Score", "group": "Inference"},
                {"id": "dlq", "label": "Dead-Letter Sink", "shape": "parallelogram"},
                {"id": "out", "label": "Emit Decision", "shape": "stadium"},
            ],
            edges=[
                ("ing", "val", "avro"),
                ("val", "fe", "Valid"),
                ("val", "dlq", {"label": "Invalid", "dashed": True, "color": "#dc2626"}),
                ("fe", "mdl", "features"),
                ("mdl", "out", "p < 0.8"),
                ("ing", "out", {"label": "fast-path cache", "dashed": True}),  # skip-rank edge!
                ("mdl", "fe", {"label": "stale cache", "dashed": True}),       # feedback cycle!
                ("dlq", "dlq", {"label": "backoff", "port": "S"}),             # self-loop!
            ],
            direction="LR",
        )
        self.assertGreaterEqual(len(layers), 4)
        self.assertEqual(layers[0], ["ing"])
        self.assertLess(f.nodes["ing"]["x"], f.nodes["val"]["x"])
        self.assertLess(f.nodes["val"]["x"], f.nodes["fe"]["x"])
        self.assertLess(f.nodes["fe"]["x"], f.nodes["mdl"]["x"])
        self.assertLess(f.nodes["mdl"]["x"], f.nodes["out"]["x"])

        # Declarative groups must not overlap each other
        g_boxes = [g["box"] for g in f.groups.values()]
        self.assertEqual(len(g_boxes), 2)
        self.assertEqual(Flow._boxOverlapArea(g_boxes[0], g_boxes[1]), 0.0)
        ET.fromstring(f.toSvg())

        # 2) Top-to-Bottom ("TB") crossing minimization & collinear chain alignment
        f_tb = Flow(style=FlowStyle.theme("sunset", text_size=12.0), background="white")
        # Deliberately pass crossed order in layer 1 (b2 declared before b1 while a1->b1 and a2->b2)
        f_tb.addDag(
            nodes=["a1", "a2", "b2", "b1", "c1", "c2"],
            edges=[("a1", "b1"), ("a2", "b2"), ("b1", "c1"), ("b2", "c2")],
            direction="TB",
        )
        # Crossing minimization uncrosses b1/b2 so a1, b1, c1 share left x and a2, b2, c2 share right x!
        self.assertLess(f_tb.nodes["a1"]["x"], f_tb.nodes["a2"]["x"])
        self.assertLess(f_tb.nodes["b1"]["x"], f_tb.nodes["b2"]["x"])
        self.assertAlmostEqual(f_tb.nodes["a1"]["x"], f_tb.nodes["b1"]["x"], places=2)
        self.assertAlmostEqual(f_tb.nodes["b1"]["x"], f_tb.nodes["c1"]["x"], places=2)
        ET.fromstring(f_tb.toSvg())

    def test_tall_hub_fanout_voronoi_center_alignment_and_corner_clearance(self):
        # 1) When a tall hub spans all 3 stacked targets, all 3 auto-port edges exit East and
        #    Voronoi-straighten into 2-point horizontal arrows centered on each target box.
        f_full = Flow(240, 460, style=FlowStyle.theme("teal", text_size=11.5, edge_text_size=10.5))
        f_full.addNode("hub", 110, 115, shape=("rectangle", 152, 128, 12), label="Tall Router")
        f_full.addNode("t1", 345, 58, shape=("rectangle", 38, 126, 8), label="Fast Tier")
        f_full.addNode("t2", 345, 115, shape=("rectangle", 38, 126, 8), label="Batch Tier")
        f_full.addNode("t3", 345, 172, shape=("rectangle", 38, 126, 8), label="Cold Tier")
        p1 = f_full.addElbowEdge("hub", "t1", label="fast")
        p2 = f_full.addElbowEdge("hub", "t2", label="batch")
        p3 = f_full.addElbowEdge("hub", "t3", label="cold")

        for rec, expected_y in zip(f_full._elbow_records, (58.0, 115.0, 172.0)):
            self.assertEqual((rec["from_port"], rec["to_port"]), ("E", "W"))
            pts = rec["points"]
            self.assertEqual(len(pts), 2)
            self.assertAlmostEqual(pts[0][1], expected_y, places=2)
            self.assertAlmostEqual(pts[1][1], expected_y, places=2)
        self.assertEqual((len(p1), len(p2), len(p3)), (2, 2, 2))

        # 2) When outer targets extend past the hub's flat East wall (hub h=128, flat East [63, 167]),
        #    all 3 edges still share the hub's East face (never detouring via South), the middle tier
        #    attaches dead-center at y=115, and outer tiers enter target centers via clean elbows
        #    rather than stabbing the rounded corners (rx=8 -> flat West [47, 69] / [161, 183]).
        f_part = Flow(240, 460, style=FlowStyle.theme("teal", text_size=11.5, edge_text_size=10.5))
        f_part.addNode("hub", 110, 115, shape=("rectangle", 128, 128, 12), label="Router")
        f_part.addNode("t1", 345, 58, shape=("rectangle", 38, 126, 8), label="Fast Tier")
        f_part.addNode("t2", 345, 115, shape=("rectangle", 38, 126, 8), label="Batch Tier")
        f_part.addNode("t3", 345, 172, shape=("rectangle", 38, 126, 8), label="Cold Tier")
        f_part.addElbowEdge("hub", "t1")
        f_part.addElbowEdge("hub", "t2")
        f_part.addElbowEdge("hub", "t3")

        for rec, expected_y in zip(f_part._elbow_records, (58.0, 115.0, 172.0)):
            self.assertEqual((rec["from_port"], rec["to_port"]), ("E", "W"))
            self.assertAlmostEqual(rec["points"][-1][1], expected_y, places=2)
        self.assertEqual(len(f_part._elbow_records[1]["points"]), 2)
        self.assertEqual(len(f_part._elbow_records[0]["points"]), 4)
        self.assertEqual(len(f_part._elbow_records[2]["points"]), 4)

        # 3) Sharp rectangles (rx=0) also maintain >= 5.5 px clearance from corner vertices.
        f_sharp = Flow(200, 400)
        f_sharp.addNode("s1", 100, 100, shape=("rectangle", 40, 90, 0), label="Sharp")
        lo_s, hi_s = f_sharp._portWallRange("s1", "W", 1, 100.0)
        self.assertGreaterEqual(lo_s, 80.0 + 5.5 - 1e-6)
        self.assertLessEqual(hi_s, 120.0 - 5.5 + 1e-6)


class VpscRouterTests(unittest.TestCase):
    """VPSC router: exact port placement, opposing-face straightening and corridor nudging."""

    @staticmethod
    def _parallel_violations(flow, min_gap):
        """Return pairs of parallel, extent-overlapping interior segments from different edges closer than ``min_gap``."""
        segs = []
        for rec in flow._elbow_records:
            pts = rec["points"]
            for i in range(1, len(pts) - 2):
                (ax_, ay_), (bx_, by_) = pts[i], pts[i + 1]
                if abs(ax_ - bx_) < 1e-6:
                    segs.append((0, ax_, min(ay_, by_), max(ay_, by_), rec["idx"]))
                else:
                    segs.append((1, ay_, min(ax_, bx_), max(ax_, bx_), rec["idx"]))
        bad = []
        for i, a in enumerate(segs):
            for b in segs[i + 1:]:
                if a[0] == b[0] and a[4] != b[4] and min(a[3], b[3]) - max(a[2], b[2]) > 0.5 and abs(a[1] - b[1]) < min_gap:
                    bad.append((a, b))
        return bad

    def test_vpsc_fanout_snaps_straight_arrows_to_target_centers(self):
        f = Flow(240, 460, style=FlowStyle.theme("teal", text_size=11.5))
        f.addNode("hub", 110, 115, shape=("rectangle", 152, 128, 12), label="Tall Router")
        for nid, y in (("t1", 58), ("t2", 115), ("t3", 172)):
            f.addNode(nid, 345, y, shape=("rectangle", 38, 126, 8), label=nid)
        for nid in ("t1", "t2", "t3"):
            f.addElbowEdge("hub", nid, label="fan")
        for rec, y in zip(f._elbow_records, (58.0, 115.0, 172.0)):
            self.assertEqual(len(rec["points"]), 2)
            self.assertAlmostEqual(rec["points"][0][1], y, delta=0.05)
            self.assertAlmostEqual(rec["points"][1][1], y, delta=0.05)
        ET.fromstring(f.toSvg())

    def test_vpsc_ports_never_touch_rounded_corners_or_crowd(self):
        # Five edges converge on one short West face: slots must stay on the flat wall and >= sep apart
        # (or evenly share the wall when it is too short for 10.5 px spacing).
        f = Flow(400, 600, style=FlowStyle())
        f.addNode("sink", 480, 200, shape=("rectangle", 80, 120, 10), label="Sink")
        for k in range(5):
            f.addNode(f"s{k}", 100, 40 + 80 * k, shape=("rectangle", 36, 90, 8), label=f"S{k}")
            f.addElbowEdge(f"s{k}", "sink")
        ys = sorted(rec["points"][-1][1] for rec in f._elbow_records if rec["to_port"] == "W")
        self.assertGreaterEqual(len(ys), 3)
        wall_lo, wall_hi = 200 - 40 + 13.5, 200 + 40 - 13.5
        self.assertGreaterEqual(ys[0], wall_lo - 1e-6)
        self.assertLessEqual(ys[-1], wall_hi + 1e-6)
        gaps = [b - a for a, b in zip(ys[:-1], ys[1:])]
        self.assertGreaterEqual(min(gaps), min(10.5, (wall_hi - wall_lo) / (len(ys) - 1)) - 1e-6)
        for rec in f._elbow_records:
            if rec["to_port"] in ("N", "S"):
                self.assertTrue(480 - 60 + 13.5 - 1e-6 <= rec["points"][-1][0] <= 480 + 60 - 13.5 + 1e-6)

    def test_vpsc_corridor_nudging_separates_parallel_segments(self):
        # Z-jogs between two columns all want the same mid-corridor x: nudging must separate them.
        f = Flow(420, 620, style=FlowStyle())
        for k in range(4):
            f.addNode(f"a{k}", 100, 60 + 90 * k, shape=("rectangle", 40, 100, 8), label=f"A{k}")
            f.addNode(f"b{k}", 500, 60 + 90 * k, shape=("rectangle", 40, 100, 8), label=f"B{k}")
        for k in range(4):
            f.addElbowEdge(f"a{k}", f"b{3 - k}")
        sep = max(10.0, 0.7 * max(18.0, 1.35 * f._defaultEdgeTextSize()))
        self.assertEqual(self._parallel_violations(f, sep - 1e-6), [])
        for rec in f._elbow_records:
            self.assertTrue(_orthogonal(rec["points"]))
            for nid in f.nodes:
                if nid not in (rec["node1"], rec["node2"]):
                    box = f._nodeBBox(nid, pad=1.0)
                    for p0, p1 in zip(rec["points"][:-1], rec["points"][1:]):
                        self.assertFalse(Flow._segHitsBox(p0, p1, box))
        ET.fromstring(f.toSvg())

    def test_vpsc_feedback_loops_and_late_obstacles(self):
        f = Flow(style=FlowStyle.theme("slate"), background="white")
        f.addRow(["Load", "Validate", "Transform", "Publish"])
        f.addElbowEdge("Publish", "Load", label="full retry")
        f.addElbowEdge("Transform", "Load", from_port="S", to_port="S", label="partial retry")
        f.addElbowEdge("Publish", "Validate", from_port="S", to_port="S", label="revalidate")
        sep = max(10.0, 0.7 * max(18.0, 1.35 * f._defaultEdgeTextSize()))
        self.assertEqual(self._parallel_violations(f, sep - 1e-6), [])
        # A late obstacle re-routes everything through the VPSC path too.
        vx, vy = f.nodes["Validate"]["x"], f.nodes["Validate"]["y"]
        f.addNode("Quarantine", vx, vy + 80, label="Quarantine")
        box = f._nodeBBox("Quarantine", pad=1.0)
        for rec in f._elbow_records:
            for p0, p1 in zip(rec["points"][:-1], rec["points"][1:]):
                self.assertFalse(Flow._segHitsBox(p0, p1, box))
        ET.fromstring(f.toSvg())

    def test_dag_disjoint_groups_deoverlap_wall_gaps_and_straight_chains(self):
        nodes_spec = [
            {"id": "panel", "label": "Panel & Calendar\nFeatures", "shape": "stadium"},
            {"id": "sbc", "label": "SBC Router\n$ADI, CV^2$", "shape": "diamond", "group": "Forecasting & Regime Routing"},
            {"id": "prob", "label": "Probabilistic Models\n$f_{i,t+h}(k)$", "group": "Forecasting & Regime Routing"},
            {"id": "lt", "label": "Lead-Time PMF\n$P(L_i = \\ell)$", "shape": "parallelogram", "group": "Stochastic DDLT Engine"},
            {"id": "ddlt", "label": "Numba / FFT DDLT\n$D_{i,t}^{L+R}$", "group": "Stochastic DDLT Engine"},
            {"id": "pol", "label": "Newsvendor & Policy\n$S_{i,t}^*(\\lambda_t^*)$", "shape": "stadium", "group": "Replenishment Control"},
        ]
        edges_spec = [
            ("panel", "sbc", "history"),
            ("panel", "lt", "ASN / LT"),
            ("sbc", "prob", "route"),
            ("prob", "ddlt", "$f_{i,t+h}$"),
            ("lt", "ddlt", "$P(L_i)$"),
            ("ddlt", "pol", "$F_{D^{L+R}}$"),
        ]

        for direction in ("LR", "RL", "TB", "BT"):
            f = Flow(style=FlowStyle.theme("ocean"), background="white")
            f.addDag(nodes=nodes_spec, edges=edges_spec, direction=direction)
            svg = f.toSvg()
            ET.fromstring(svg)

            # 1) All 3 disjoint groups must be strictly non-overlapping with >= 18 px clearance
            g_boxes = [g["box"] for g in f.groups.values()]
            self.assertEqual(len(g_boxes), 3)
            for i in range(len(g_boxes)):
                for j in range(i + 1, len(g_boxes)):
                    ba, bb = g_boxes[i], g_boxes[j]
                    self.assertEqual(
                        Flow._boxOverlapArea(ba, bb),
                        0.0,
                        msg=f"Disjoint groups {i} and {j} overlap in direction={direction}: {ba} vs {bb}",
                    )
                    sep_x = max(0.0, max(ba[0], bb[0]) - min(ba[2], bb[2]))
                    sep_y = max(0.0, max(ba[1], bb[1]) - min(ba[3], bb[3]))
                    self.assertGreaterEqual(
                        max(sep_x, sep_y),
                        18.0,
                        msg=f"Insufficient group gap in direction={direction}: sep_x={sep_x:.1f}, sep_y={sep_y:.1f}",
                    )

            # 2) 1-to-1 / intra-group chains snap to collinear centerlines & straight 2-pt arrows
            #    (in TB/BT, ddlt->pol crosses a group's top edge where the group title sits, so it
            #    cleanly detours around header_box instead of striking through the group title text)
            coord_key = "y" if direction in ("LR", "RL") else "x"
            self.assertAlmostEqual(f.nodes["sbc"][coord_key], f.nodes["prob"][coord_key], places=2)
            self.assertAlmostEqual(f.nodes["ddlt"][coord_key], f.nodes["pol"][coord_key], places=2)
            by_pair = {(r["node1"], r["node2"]): r for r in f._elbow_records}
            self.assertEqual(len(by_pair[("sbc", "prob")]["points"]), 2)
            self.assertEqual(len(by_pair[("lt", "ddlt")]["points"]), 2)
            if direction in ("LR", "RL"):
                self.assertEqual(len(by_pair[("ddlt", "pol")]["points"]), 2)
            else:
                pts_dp = by_pair[("ddlt", "pol")]["points"]
                for g in f.groups.values():
                    hb = g.get("header_box")
                    if hb is not None:
                        for p0, p1 in zip(pts_dp[:-1], pts_dp[1:]):
                            self.assertFalse(Flow._segHitsBox(p0, p1, hb))

            # 3) No edge label box crosses any group border line or node box
            borders = f._groupBorderSegments()
            for rec in f._elbow_records:
                tb = rec.get("cached_lbl_tb")
                self.assertIsNotNone(tb)
                for ga, gb in borders:
                    self.assertFalse(
                        Flow._segHitsBox(ga, gb, tb),
                        msg=f"Label {rec['params']['label']!r} hit group border {(ga, gb)} in {direction}: {tb}",
                    )

        # 4) Symmetric 1-to-2 forks preserve midpoint balance rather than snapping off-center
        f_sym = Flow(style=FlowStyle.theme("slate"), background="white")
        f_sym.addDag(
            nodes=["src", "top_b", "bot_b", "snk"],
            edges=[("src", "top_b"), ("src", "bot_b"), ("top_b", "snk"), ("bot_b", "snk")],
            direction="LR",
        )
        mid_y = 0.5 * (f_sym.nodes["top_b"]["y"] + f_sym.nodes["bot_b"]["y"])
        self.assertAlmostEqual(f_sym.nodes["src"]["y"], mid_y, delta=1.5)
        self.assertAlmostEqual(f_sym.nodes["snk"]["y"], mid_y, delta=1.5)

    def test_group_headers_paint_above_all_group_backgrounds_with_translucent_fill(self):
        # Even if two manual groups overlap geometrically, every group background paints
        # before every group header so a group fill can never hide another group's title.
        f = Flow(300, 520, style=FlowStyle.theme("ocean"), background="white")
        f.addNode("a", 180, 125, label="Upper Node")
        f.addNode("b", 260, 165, label="Lower Node")
        f.addGroup(["b"], label="Larger Lower Group", pad=(36, 18, 36, 28))
        f.addGroup(["a"], label="Smaller Upper Group", pad=16)

        svg = f.toSvg()
        root = ET.fromstring(svg)
        self.assertIn('fill-opacity="0.440"', svg)
        last_bg_pos = max(m.start() for m in __import__("re").finditer(r'class="sf-flow-group"', svg))
        first_hdr_pos = min(m.start() for m in __import__("re").finditer(r'class="sf-flow-group-header"', svg))
        first_node_pos = svg.index("Upper Node")
        self.assertLess(last_bg_pos, first_hdr_pos)
        self.assertLess(first_hdr_pos, first_node_pos)
        self.assertIsNotNone(root)


if __name__ == "__main__":
    unittest.main()
