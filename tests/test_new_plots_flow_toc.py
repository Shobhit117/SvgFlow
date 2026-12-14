"""Tests for Plot.addHeatmap, Plot.addBubblePlot, Flow auto-layout, and HtmlReport sidebar TOC."""

from __future__ import annotations

import json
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


if __name__ == "__main__":
    unittest.main()
