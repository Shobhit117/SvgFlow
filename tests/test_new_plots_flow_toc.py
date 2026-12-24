"""Tests for Plot.addHeatmap, Plot.addBubblePlot, Flow auto-layout, and HtmlReport sidebar TOC."""

from __future__ import annotations

import json
import math
import re
import unittest
import xml.etree.ElementTree as ET

import numpy as np

from svgflow import COLORMAPS, DataFramePlots, Figure, Flow, FlowStyle, HtmlReport, Plot


def report_payload(html_doc: str) -> dict:
    """Extract the embedded JSON payload from an HtmlReport HTML document."""
    match = re.search(r'<script id="sf-data" type="application/json">(.*?)</script>', html_doc, re.S)
    assert match is not None
    return json.loads(match.group(1))


class HeatmapTests(unittest.TestCase):
    """Test Plot.addHeatmap colormaps, colorbar margin reservation, annotations and tooltips."""

    def test_heatmap_colorbar_annotations_and_tooltips(self) -> None:
        """Heatmap reserves colorbar space, draws contrasting annotations and tags cell tooltips."""
        self.assertGreaterEqual(len(COLORMAPS), 15)
        mat = np.array([[0.05, 0.50, 0.95], [0.20, np.nan, 0.80]])
        p = Plot(360, 540)
        p.addHeatmap(
            mat,
            x_labels=["Jan", "Feb", "Mar"],
            y_labels=["SKU-A", "SKU-B"],
            cmap="viridis",
            colorbar=True,
            colorbar_label="Fill rate",
            annotate="{:.2f}",
            nan_color="#e5e7eb",
        )
        p.addTitle("Monthly Heatmap")
        svg = p.toSvg()

        # Valid XML with unique gradient IDs and colorbar tick/label inside canvas width.
        root = ET.fromstring(svg)
        ids = [el.attrib["id"] for el in root.iter() if "id" in el.attrib]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("grad_sf_cbar_0", ids)
        self.assertIn("Fill rate", svg)
        for tx in [float(m) for m in re.findall(r'<text x="([0-9.]+)"', svg)]:
            self.assertLess(tx, 540.0)

        # 5 finite cells get hover tooltips; NaN cell gets nan_color without a tooltip.
        self.assertEqual(svg.count('data-sf-tip="value: '), 5)
        self.assertIn('data-sf-h="SKU-A · Jan"', svg)
        self.assertIn('fill="#e5e7eb"', svg)
        # Dark viridis low cell gets white text; bright yellow high cell gets dark ink.
        self.assertIn('fill="#ffffff"', svg)
        self.assertIn('fill="#0f172a"', svg)
        self.assertIn('pointer-events="none">0.95</text>', svg)

    def test_heatmap_custom_cmap_and_validation(self) -> None:
        """Custom color-stop tuples and Figure ID uniquification work cleanly."""
        fig = Figure(300, 720, rows=1, cols=2)
        for col, cmap in enumerate([("#f0f9ff", "#0284c7", "#0c4a6e"), "coolwarm"]):
            ax = fig.subplot(0, col)
            ax.addHeatmap([[1.0, -1.0], [0.2, 0.8]], cmap=cmap, tooltip="{row},{col}={value:.1f}")
        svg = fig.toSvg()
        root = ET.fromstring(svg)
        ids = [el.attrib["id"] for el in root.iter() if "id" in el.attrib]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn('data-sf-tip="0,0=1.0"', svg)

        with self.assertRaises(ValueError):
            Plot(200, 200).addHeatmap([1, 2, 3])  # not 2D
        with self.assertRaises(ValueError):
            Plot(200, 200).addHeatmap([[1, 2]], cmap="unknown_map")  # type: ignore[arg-type]


class BubblePlotTests(unittest.TestCase):
    """Test Plot.addBubblePlot and DataFramePlots(kind='bubble')."""

    def test_bubble_area_scaling_z_order_and_4d_colormap(self) -> None:
        """Bubbles scale by area, draw largest-first so small bubbles stay on top, and support 4D color."""
        p = Plot(360, 560, x_range=(0, 10), y_range=(0, 100))
        # Deliberately pass smallest point first and largest point last.
        p.addBubblePlot(
            [2, 5, 8],
            [30, 50, 75],
            sizes=[10, 50, 90],
            color=[0.2, 0.6, 0.95],
            cmap="plasma",
            colorbar=True,
            colorbar_label="Score",
            size_range=(5.0, 20.0),
            size_label="volume",
            label="clusters",
        )
        p.easyAxes(directed=False, grid=True)
        p.addLegend(anchor="NW")
        svg = p.toSvg()
        ET.fromstring(svg)

        radii = [float(r) for r in re.findall(r'<circle cx="[0-9.]+" cy="[0-9.]+" r="([0-9.]+)"[^>]*class="sf-mark"', svg)]
        self.assertEqual(len(radii), 3)
        # Drawn in descending radius order (20.0 first, 5.0 last -> small bubble on top in SVG!).
        self.assertEqual(radii, sorted(radii, reverse=True))
        self.assertAlmostEqual(radii[0], 20.0, places=2)
        self.assertAlmostEqual(radii[-1], 5.0, places=2)
        # Midpoint u=0.5 under area scaling has radius sqrt((25 + 400)/2) = sqrt(212.5) != 12.5.
        self.assertAlmostEqual(radii[1], float(np.sqrt(212.5)), places=1)
        self.assertIn("volume: 90", svg)
        self.assertIn("Score: 0.95", svg)

    def test_dataframe_plots_bubble_kind(self) -> None:
        """DataFramePlots(kind='bubble', size=...) shares global size normalization across panels."""
        table = {
            "year": [2025, 2025, 2026, 2026],
            "cost": [10, 25, 12, 28],
            "gain": [40, 82, 48, 91],
            "users": [100, 400, 200, 900],
        }
        dp = DataFramePlots(table, keys="year", x="cost", y="gain", size="users", kind="bubble", sliders=True)
        panels = dp.panels()
        self.assertEqual(len(panels), 2)
        svg0 = panels[0].canvas.toSvg()
        self.assertIn("users: 400", svg0)

        with self.assertRaises(ValueError):
            DataFramePlots(table, keys="year", x="cost", y="gain", kind="bubble")


class FlowAutoLayoutTests(unittest.TestCase):
    """Test Flow.addRow, Flow.addColumn and Flow.addGrid zero-coordinate layout helpers."""

    def test_add_row_equal_gaps_and_duplicate_label_disambiguation(self) -> None:
        """addRow auto-sizes boxes uniformly, spaces edge-to-edge gaps equally, and disambiguates duplicate labels."""
        f = Flow(160, 720, style=FlowStyle.theme("ocean"))
        ids = f.addRow(["Conv", "ReLU", "Conv", ("out", "Softmax", "Final probabilities")], edge_labels=["a", "b", "c"])
        self.assertEqual(ids, ["Conv", "ReLU", "Conv_2", "out"])

        # Verify equal widths and equal edge-to-edge horizontal gaps between consecutive boxes.
        boxes = [f.nodes[nid] for nid in ids]
        widths = [b["w"] for b in boxes]
        self.assertEqual(len({round(w, 4) for w in widths}), 1)
        gaps = [
            (boxes[i + 1]["x"] - boxes[i + 1]["w"] / 2.0) - (boxes[i]["x"] + boxes[i]["w"] / 2.0)
            for i in range(len(boxes) - 1)
        ]
        self.assertAlmostEqual(gaps[0], gaps[1], places=3)
        self.assertAlmostEqual(gaps[1], gaps[2], places=3)
        svg = f.toSvg()
        ET.fromstring(svg)
        self.assertIn("Final probabilities", svg)

    def test_add_column_and_branching_grid_dag(self) -> None:
        """addColumn stacks top-to-bottom and addGrid places branching DAGs with None placeholders."""
        col_flow = Flow(380, 260, style=FlowStyle.theme("forest"))
        c_ids = col_flow.addColumn(["Load", "Validate", "Export"], elbow=True)
        self.assertEqual(c_ids, ["Load", "Validate", "Export"])
        ys = [col_flow.nodes[n]["y"] for n in c_ids]
        self.assertTrue(ys[0] < ys[1] < ys[2])
        ET.fromstring(col_flow.toSvg())

        dag = Flow(320, 760, style=FlowStyle.theme("slate"))
        grid_ids = dag.addGrid(
            [
                [None, ("fit_d", "Fit Demand"), None],
                [("ing", "Ingest ERP"), None, ("pub", "Publish Policy")],
                [None, ("fit_lt", "Fit Lead Time"), None],
            ],
            connect=[
                ("ing", "fit_d"),
                ("ing", "fit_lt"),
                ("fit_d", "pub", "PMF"),
                ("fit_lt", "pub", "LT"),
            ],
        )
        self.assertEqual(grid_ids[1][0], "ing")
        self.assertIsNone(grid_ids[0][0])
        self.assertLess(dag.nodes["ing"]["x"], dag.nodes["fit_d"]["x"])
        self.assertLess(dag.nodes["fit_d"]["x"], dag.nodes["pub"]["x"])
        self.assertLess(dag.nodes["fit_d"]["y"], dag.nodes["ing"]["y"])
        self.assertGreater(dag.nodes["fit_lt"]["y"], dag.nodes["ing"]["y"])
        ET.fromstring(dag.toSvg())


class HtmlReportStickyTocTests(unittest.TestCase):
    """Test sticky left-sidebar TOC configuration and markup in HtmlReport."""

    def test_sticky_sidebar_toc_modes_and_payload(self) -> None:
        """HtmlReport emits the collapsible sticky sidebar TOC container and section metadata."""
        rep = HtmlReport("Long Report", toc="auto", toc_title="Document Outline", numbering="section")
        rep.addSection("Introduction")
        rep.addText("Overview paragraph.")
        rep.addSubsection("Problem Statement")
        rep.addSection("Experiments")
        rep.addTable({"Model": ["A", "B"], "RMSE": [0.42, 0.37]}, caption="Results.")

        html_doc = rep.toHtml(compress=False)
        self.assertIn('id="sf-toc"', html_doc)
        self.assertIn('id="sf-toc-list"', html_doc)
        self.assertIn("Document Outline", html_doc)
        self.assertNotRegex(html_doc, r"<(script|link|img)[^>]+(src|href)=")

        data = report_payload(html_doc)
        self.assertEqual(data["toc"], "auto")
        self.assertEqual(data["tocTitle"], "Document Outline")
        sec_blocks = [b for b in data["tabs"][0]["blocks"] if b["type"] == "section"]
        self.assertEqual([(b["num"], b["title"], b["level"]) for b in sec_blocks], [
            ("1", "Introduction", 1),
            ("1.1", "Problem Statement", 2),
            ("2", "Experiments", 1),
        ])

        rep_off = HtmlReport("No TOC", toc=False).addSection("Only Section").addText("Text")
        self.assertFalse(report_payload(rep_off.toHtml())["toc"])

        with self.assertRaises(ValueError):
            HtmlReport("Bad", toc="left")  # type: ignore[arg-type]


class FlowRoutingAndHtmlKatexTests(unittest.TestCase):
    """Test Flow port spreading, wide-label clearance, HTML-only KaTeX in Flow/Plot, and full-width HtmlReport figures."""

    def test_full_width_figures_in_html_report(self) -> None:
        """HtmlReport supports width='full'/'100%', full_width=True, CSS widths, and figure_width defaults."""
        p = Plot(260, 440)
        p.addPlot([0, 1, 2], [1, 3, 2], label="Signal")
        p.easyAxes()

        dfp = DataFramePlots(
            {"group": ["A", "A", "B", "B"], "x": [0, 1, 0, 1], "y": [2, 4, 3, 5]},
            keys=["group"],
            x="x",
            y="y",
        )

        rep = HtmlReport("Full Width Demo")
        rep.addFigure(p, width="full", caption="Full width plot")
        rep.addFigure(p, width="100%", caption="100% width plot")
        rep.addFigure(p, full_width=True, caption="Boolean full_width plot")
        rep.addFigure(p, width="80%", caption="80% CSS width plot")
        rep.addFigure(dfp, width="full", caption="Full width DataFramePlots")

        html_doc = rep.toHtml(compress=False)
        self.assertIn(".sf-doc-fig.sf-fig-full { width: 100%; }", html_doc)
        blocks = report_payload(html_doc)["tabs"][0]["blocks"]
        self.assertTrue(blocks[0].get("full_width"))
        self.assertTrue(blocks[1].get("full_width"))
        self.assertTrue(blocks[2].get("full_width"))
        self.assertEqual(blocks[3].get("css_width"), "80%")
        self.assertTrue(blocks[4].get("full_width"))

        rep_def = HtmlReport("Report Default Full", figure_width="full")
        rep_def.addFigure(p, caption="Inherits report-wide full width")
        rep_def.addFigure(p, width="auto", caption="Overrides back to native width")
        b_def = report_payload(rep_def.toHtml(compress=False))["tabs"][0]["blocks"]
        self.assertTrue(b_def[0].get("full_width"))
        self.assertFalse(b_def[1].get("full_width", False))

        with self.assertRaises(ValueError):
            rep.addFigure(p, width=500, full_width=True)
        with self.assertRaises(ValueError):
            rep.addFigure(p, width=-100)

    def test_katex_in_flow_and_plot_scoped_strictly_to_html_and_slides(self) -> None:
        """Standalone SVGs stay pure <text>, while HtmlReport and Presentation upgrade math in Flow & Plot to KaTeX."""
        from svgflow import Canvas, Presentation

        flow = Flow(style=FlowStyle.theme("ocean", text_size=12))
        flow.addRow(
            [
                {"id": "n0", "label": "Input $x \\in \\mathbb{R}^d$\nBudget $140K cap", "shape": "stadium"},
                {"id": "n1", "label": "Plant $G(s) = \\frac{\\omega_n^2}{s^2 + 2\\zeta\\omega_n s + \\omega_n^2}$", "shape": "rectangle"},
            ],
            connect=False,
        )
        flow.addElbowEdge("n0", "n1", label="$U(s) = K_p E(s)$")

        plot = Plot(300, 480)
        plot.addAxes(directed=False)
        plot.addTicksX([(0.0, "$0$"), (1.0, "$\\frac{\\pi}{2}$"), (2.0, "$\\pi$")])
        plot.addTicksY([(0.0, "$0$"), (1.0, "$A_0$")])
        plot.addPlot([0.0, 1.0, 2.0], [0.2, 0.8, 0.5], label="Estimator $\\hat{\\theta}_n$")
        plot.addPlot([0.0, 1.0, 2.0], [0.1, 0.6, 0.9], label="Baseline ($50K)")
        plot.addAxisLabels("Phase $\\phi$", "Risk $\\mathcal{R}(\\hat{\\theta})$")
        plot.addTitle("Savings ($140K to $235K) at $p < 10^{-4}$")
        plot.addLegend(title="Series $\\mathcal{S}$")

        tbl_canvas = Canvas(160, 320)
        tbl_canvas.addTable({"Metric": ["$\\mu_L$"], "Cost": ["$140K"]}, x=160, y=80)

        # 1. Standalone SVG outputs MUST stay 100% pure vector SVG (zero <foreignObject>)
        flow_svg = flow.toSvg()
        plot_svg = plot.toSvg()
        tbl_svg = tbl_canvas.toSvg()
        self.assertNotIn("<foreignObject", flow_svg)
        self.assertNotIn("<foreignObject", plot_svg)
        self.assertNotIn("<foreignObject", tbl_svg)
        ET.fromstring(flow_svg)
        ET.fromstring(plot_svg)
        ET.fromstring(tbl_svg)

        # 2. HtmlReport upgrades math <text> in Flow, Plot, and Canvas.addTable to KaTeX <foreignObject>
        rep = HtmlReport("KaTeX in SVG Test")
        rep.addFigure(flow, width="full", caption="Flow with math")
        rep.addFigure(plot, caption="Plot with math")
        rep.addFigure(tbl_canvas, caption="Canvas table with math")
        rep_html = rep.toHtml(compress=False)
        self.assertIn('id="sf-katex-css"', rep_html)
        self.assertIn("ParseError", rep_html)  # vendored KaTeX JS bundle injected inline
        blocks = report_payload(rep_html)["tabs"][0]["blocks"]
        flow_html_svg = blocks[0]["s"]
        plot_html_svg = blocks[1]["s"]
        tbl_html_svg = blocks[2]["s"]

        self.assertIn("<foreignObject", flow_html_svg)
        self.assertIn('data-sf-tex="\\frac{\\omega_n^2}{s^2 + 2\\zeta\\omega_n s + \\omega_n^2}"', flow_html_svg.replace("G(s) = ", ""))
        self.assertIn("data-sf-tex=", flow_html_svg)
        # Edge label halo translates into CSS text-shadow knockout on <foreignObject>
        self.assertIn("text-shadow:", flow_html_svg)

        self.assertIn("<foreignObject", plot_html_svg)
        # Rotated Y-axis label keeps rotate(-90.00) on wrapper <g>
        self.assertIn("rotate(-90.00)", plot_html_svg)
        # Interactive legend click-to-toggle attribute data-sf-leg-txt is preserved on legend rows!
        self.assertIn('data-sf-leg-txt="0"', plot_html_svg)
        self.assertIn('data-sf-leg-txt="1"', plot_html_svg)
        # Plain numeric/currency-only text without math stays untouched or unsplit by currency
        self.assertNotIn('data-sf-tex="140K to "', plot_html_svg)
        self.assertIn("<foreignObject", tbl_html_svg)

        # 3. HtmlReport(math=False) keeps pure SVG <text> without bundling KaTeX
        rep_nomath = HtmlReport("No Math", math=False)
        rep_nomath.addFigure(flow).addFigure(plot)
        nomath_html = rep_nomath.toHtml(compress=False)
        self.assertNotIn('id="sf-katex-css"', nomath_html)
        self.assertNotIn("<foreignObject", report_payload(nomath_html)["tabs"][0]["blocks"][0]["s"])

        # 4. Presentation upgrades math in Slide.placeCanvas, Slide.subflow, and Slide.subplot in HTML,
        #    while Presentation.toMultipageSvg() (used for Inkscape PDF export) keeps Flow/Plot pure SVG!
        deck = Presentation(title="Math Deck")
        sl = deck.addSlide("Flow & Plot Math", rows=1, cols=2)
        sl.placeCanvas(flow, 0, 0)
        sp = sl.subplot(0, 1)
        sp.easyAxes(directed=False)
        sp.addPlot([1, 2, 3], [2, 5, 3], label="Rate $\\lambda_t$")
        sp.addAxisLabels("Time $t$", "Rate $\\frac{dN}{dt}$")
        sp.addLegend()

        deck_html = deck.toHtml(compress=False)
        self.assertIn('id="sf-katex-css"', deck_html)
        self.assertIn("sf-fo-math", deck_html)
        multipage_svg = deck.toMultipageSvg(embed_fonts=False)
        self.assertNotIn("sf-fo-math-g", multipage_svg)

    def test_stadium_and_small_circle_shared_port_spreading_and_wide_label_lift(self) -> None:
        """Shared stadium E/W caps and small circles separate slots cleanly, and wide horizontal labels clear nodes."""
        f = Flow(style=FlowStyle.theme("ocean", text_size=12))
        f.addGrid(
            [
                [None, ("e1", "Branch 1"), ("k1", "Sink 1")],
                [{"id": "hub", "label": "Stadium Hub\nTwo Lines", "shape": "stadium"}, {"id": "j", "label": "", "shape": ("circle", 14)}, ("k2", "Sink 2")],
                [None, ("e2", "Branch 2"), ("k3", "Sink 3")],
            ],
            uniform_size=False,
            connect=False,
        )
        f.addElbowEdge("hub", "e1", from_port="E")
        f.addElbowEdge("hub", "j", from_port="E", label="$U(s) \\in [-u_{\\max}, u_{\\max}]$")
        f.addElbowEdge("hub", "e2", from_port="E")
        # All 3 edges exit (hub, 'E'): re-read finalized points from _elbow_records
        ys_hub_e = sorted(rec["points"][0][1] for rec in f._elbow_records[:3])
        self.assertGreaterEqual(ys_hub_e[1] - ys_hub_e[0], 9.0)
        self.assertGreaterEqual(ys_hub_e[2] - ys_hub_e[1], 9.0)
        # Every attachment point on stadium E cap lies strictly on the semicircular boundary
        r_cap = 0.5 * float(f.nodes["hub"]["h"])
        cx_cap = float(f.nodes["hub"]["x"]) + 0.5 * float(f.nodes["hub"]["w"]) - r_cap
        cy_cap = float(f.nodes["hub"]["y"])
        for rec in f._elbow_records[:3]:
            px, py = rec["points"][0]
            self.assertAlmostEqual(math.hypot(px - cx_cap, py - cy_cap), r_cap, places=2)

        # Two edges sharing small circle j's East port separate by >= 10px
        f.addElbowEdge("j", "k1")
        f.addElbowEdge("j", "k3")
        j_e_pts = [rec["points"][0] for rec in f._elbow_records[3:5]]
        dist_j = math.hypot(j_e_pts[0][0] - j_e_pts[1][0], j_e_pts[0][1] - j_e_pts[1][1])
        self.assertGreaterEqual(dist_j, 10.0)
        ET.fromstring(f.toSvg())

    def test_katex_exact_font_metrics_and_variable_height_legend_rows(self) -> None:
        """Legends with KaTeX operators/superscripts and tall radicals/fractions size width and per-row height accurately."""
        from svgflow import Presentation

        # 1. Wide inline formula with named operator \cos, binary =/-, and nested superscripts
        p_wide = Plot(300, 560)
        p_wide.easyAxes(directed=False)
        p_wide.addPlot([0, 1, 2], [0, 0.8, 1.0], label="Response $y(t) = 1 - e^{-\\zeta\\omega_n t}\\cos(\\omega_d t)$")
        p_wide.addPlot([0, 1, 2], [2, 1.4, 1.1], label="Upper Envelope $1 + e^{-\\zeta\\omega_n t}$")
        p_wide.addLegend()

        # Plain-text control without math operators/1.21em KaTeX scaling would be much narrower;
        # verify the legend <rect> width comfortably accommodates swatch + 212px KaTeX text + padding (> 255px).
        svg_wide = p_wide.toSvg()
        leg_rects = re.findall(r'<rect [^>]*rx="10(?:\.0+)?"[^>]*>', svg_wide)
        self.assertTrue(leg_rects)
        w_m = re.search(r'width="([0-9.]+)"', leg_rects[-1])
        assert w_m is not None
        self.assertGreater(float(w_m.group(1)), 255.0)

        # 2. Tall nested \sqrt{\frac{\log(2/\delta)}{2n}} row above \mathcal{R}_n(\rho^*) row
        deck = Presentation(title="Legend Metrics")
        sl = deck.addSlide("PAC-Bayes Legend")
        sp = sl.subplot(0, 0)
        sp.easyAxes(directed=False)
        sp.addPlot([10, 100], [1.0, 0.3], dashed=True, label="Bound $\\sqrt{\\frac{\\log(2/\\delta)}{2n}}$")
        sp.addPlot([10, 100], [0.8, 0.15], label="PAC-Bayes $\\mathcal{R}_n(\\rho^*)$")
        sp.addLegend()

        raw_sp_svg = sp.toSvg()
        rhs = [float(v) for v in re.findall(r'data-sf-rh="([0-9.]+)"', raw_sp_svg)]
        self.assertEqual(len(rhs), 2)
        # Row 0 (\sqrt{\frac{...}{...}}) must allocate significantly more vertical height than Row 1
        self.assertGreater(rhs[0], 33.0)
        self.assertGreater(rhs[0] - rhs[1], 10.0)

        deck_html = deck.toHtml(compress=False)
        self.assertIn(f"height:{rhs[0]:.2f}px", deck_html)
        self.assertIn(f"height:{rhs[1]:.2f}px", deck_html)

    def test_bidirectional_curved_edges_and_tex_relation_glue(self) -> None:
        """Bidirectional Flow.addEdge pairs auto-bend to opposite sides, and TeX relations include thickmuskip."""
        f = Flow(280, 480)
        f.addNode("s0", 120, 140, shape=("circle", 34), label="$S_0$")
        f.addNode("s1", 360, 140, shape=("circle", 34), label="$S_1$")
        # Passing the same positive curvature on s0->s1 and s1->s0 auto-flips the second arc to -34
        f.addEdge("s0", "s1", curvature=34, directed=True, label="$\\lambda_{01}$")
        f.addEdge("s1", "s0", curvature=34, directed=True, label="$\\mu_{10}$")
        pair_rec = f._pair_edge_curvatures[("s0", "s1")]
        self.assertEqual(pair_rec[0][2], 34.0)
        self.assertEqual(pair_rec[1][2], -34.0)
        self.assertEqual(len(f._static_label_boxes), 2)
        self.assertEqual(f._boxOverlapArea(f._static_label_boxes[0], f._static_label_boxes[1]), 0.0)

        # Multi-relation formula p(\theta \mid D_{1:t}) \propto L(D_t \mid \theta)\pi(\theta) includes 6x thickmuskip
        f2 = Flow(style=FlowStyle.theme("ocean", text_size=16))
        f2.addNode("post", 200, 100, shape="rectangle", label="Posterior Update\n$p(\\theta \\mid D_{1:t}) \\propto L(D_t \\mid \\theta)\\pi(\\theta)$")
        self.assertGreater(float(f2.nodes["post"]["w"]), 244.0)

    def test_elbow_edge_straightens_opposing_slotted_ports(self) -> None:
        """Opposing elbow edges straighten into 2-point lines when faces overlap despite asymmetric slotting."""
        f = Flow(260, 480, style=FlowStyle.theme("nord", text_size=12))
        f.addGrid(
            [
                [("n00", "Ingest Payloads"), ("n01", "Normalize Spans"), ("n02", "Evaluate Policy")],
                [("n10", "Write Parquet"), ("n11", "Update Indexes"), ("n12", "Trigger Alert")],
            ],
            connect=False,
        )
        f.addElbowEdge("n00", "n01")
        f.addElbowEdge("n01", "n02")
        f.addElbowEdge("n02", "n12", label="p99 > 450 ms")
        f.addElbowEdge("n02", "n10", label="sampled batch")
        f.addElbowEdge("n10", "n11", label="segment manifest")

        # n02(S slot 1/2) -> n12(N slot 0/1) must be a straight 2-point vertical arrow (no U-turn squiggle)
        pts_vert = next(r["points"] for r in f._elbow_records if r["node1"] == "n02" and r["node2"] == "n12")
        self.assertEqual(len(pts_vert), 2)
        self.assertAlmostEqual(pts_vert[0][0], pts_vert[1][0], places=4)

        # n10(E slot 1/2) -> n11(W slot 0/1) must be a straight 2-point horizontal arrow (no S-bend)
        pts_horiz = next(r["points"] for r in f._elbow_records if r["node1"] == "n10" and r["node2"] == "n11")
        self.assertEqual(len(pts_horiz), 2)
        self.assertAlmostEqual(pts_horiz[0][1], pts_horiz[1][1], places=4)

    def test_custom_ticks_pin_exact_auto_range_without_trailing_dead_space(self) -> None:
        """Custom addTicksX/addTicksY pin exact auto ranges (e.g. [0, 2*pi]) instead of rounding up to 8.0."""
        phi = np.linspace(0.0, 2.0 * np.pi, 60)
        ticks_x = [(0.0, "$0$"), (np.pi, "$\\pi$"), (2.0 * np.pi, "$2\\pi$")]
        ticks_y = [(-1.0, "$-A_0$"), (0.0, "$0$"), (1.0, "$+A_0$")]

        # Order 1: addTicksX/Y before addPlot
        p1 = Plot(280, 460)
        p1.addAxes(directed=False)
        p1.addTicksX(ticks_x)
        p1.addTicksY(ticks_y)
        p1.addPlot(phi, np.exp(-0.2 * phi) * np.cos(phi))
        self.assertAlmostEqual(float(p1._x), 0.0, places=6)
        self.assertAlmostEqual(float(p1.x_), float(2.0 * np.pi), places=6)
        self.assertAlmostEqual(float(p1._y), -1.0, places=6)
        self.assertAlmostEqual(float(p1.y_), 1.0, places=6)

        # Order 2: addPlot before addTicksX/Y
        p2 = Plot(280, 460)
        p2.addPlot(phi, np.exp(-0.2 * phi) * np.cos(phi))
        p2.addAxes(directed=False)
        p2.addTicksX(ticks_x)
        p2.addTicksY(ticks_y)
        self.assertAlmostEqual(float(p2._x), 0.0, places=6)
        self.assertAlmostEqual(float(p2.x_), float(2.0 * np.pi), places=6)
        self.assertAlmostEqual(float(p2._y), -1.0, places=6)
        self.assertAlmostEqual(float(p2.y_), 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
