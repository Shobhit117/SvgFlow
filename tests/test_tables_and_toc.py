"""Tests for SVG/HTML tables, automatic presentation TOC, numbering, captions and cross-references."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET

import numpy as np

from svgflow import (
    Canvas,
    DataFramePlots,
    Figure,
    Flow,
    HtmlReport,
    Plot,
    Presentation,
    Slide,
    TableStyle,
)
from svgflow.tables import normalize_table


def sample_metrics() -> dict[str, list[object]]:
    """Return a mixed text/numeric table for tests."""
    return {
        "Hub": ["Central", "Coastal", "Northern"],
        "Fill Rate": [0.9812, 0.964, 0.9905],
        "SKUs": [420, 315, 190],
    }


def extract_payload(html_doc: str) -> dict:
    """Parse the embedded ``#sf-data`` JSON payload from a report or deck HTML string."""
    match = re.search(r'<script id="sf-data" type="application/json">(.*?)</script>', html_doc, re.S)
    assert match is not None
    return json.loads(match.group(1))


class TableNormalizationAndCanvasTests(unittest.TestCase):
    """Test input normalization, TableStyle rules, and LaTeX-style SVG table anchoring."""

    def test_normalize_formats_and_alignments(self) -> None:
        """Numeric columns right-align and format to 2 decimals by default; custom formats override."""
        norm = normalize_table(
            sample_metrics(),
            formats={"Fill Rate": "{:.1%}"},
        )
        self.assertEqual(norm.headers, ["Hub", "Fill Rate", "SKUs"])
        self.assertEqual(norm.aligns, ["left", "right", "right"])
        self.assertEqual(norm.rows[0], ["Central", "98.1%", "420"])

        # 2D matrix without headers vs promoted first-row headers.
        mat = [["Metric", "Score"], ["RMSE", 1.234], ["MAE", None]]
        promoted = normalize_table(mat, headers=True, missing="N/A")
        self.assertEqual(promoted.headers, ["Metric", "Score"])
        self.assertEqual(promoted.rows, [["RMSE", "1.23"], ["MAE", "N/A"]])
        plain_arr = normalize_table(np.array([[1.5, 2.0], [3.25, 4.0]]))
        self.assertIsNone(plain_arr.headers)
        self.assertEqual(plain_arr.aligns, ["right", "right"])

    def test_canvas_table_anchoring_styles_and_valid_xml(self) -> None:
        """Canvas.addTable uses addLaTeX-style anchor/baseline/scale/rot positioning and valid XML."""
        c = Canvas(400, 640)
        # Centered at (320, 200) by default (anchor='middle', baseline='middle').
        w_mid, h_mid = c.addTable(sample_metrics(), 320, 200)
        self.assertGreater(w_mid, 120)
        self.assertGreater(h_mid, 60)
        svg_mid = c.toSvg()
        expected_tx = 320.0 - w_mid / 2.0
        expected_ty = 200.0 - h_mid / 2.0
        self.assertIn(f"translate({expected_tx:.2f} {expected_ty:.2f})", svg_mid)

        # Top-left anchoring (anchor='start', baseline='hanging') + booktabs + rotation.
        c2 = Canvas(420, 640)
        c2.addTable(
            sample_metrics(),
            25,
            30,
            anchor="start",
            baseline="hanging",
            lines="booktabs",
            bold_rows=[-1],
            caption="Summary table",
            caption_position="bottom",
        )
        c2.addTable(
            sample_metrics(),
            480,
            220,
            scale=0.85,
            rot=-12,
            style=TableStyle(lines="grid", header_fill="#dbeafe", line_color="#93c5fd", thickness=1.4),
        )
        svg2 = c2.toSvg()
        self.assertIn("translate(25.00 30.00)", svg2)
        self.assertIn("Summary table", svg2)
        root = ET.fromstring(svg2)
        ids = [el.attrib["id"] for el in root.iter() if "id" in el.attrib]
        self.assertEqual(len(ids), len(set(ids)))


class PresentationTocNumberingAndRefTests(unittest.TestCase):
    """Test Beamer-style TOC, flat & section numbering, captions, tables and cross-references."""

    def test_toc_populated_lazily_and_flat_numbering_with_forward_refs(self) -> None:
        """TOC placed on Slide 2 populates sections added later; forward/backward {ref:...} resolve."""
        deck = Presentation("Forecasting Talk", theme="ocean")  # default numbering="flat"
        deck.addTitleSlide(meta="Q4")
        toc = deck.addTocSlide("Outline")

        deck.addSection("Problem & Architecture", label="sec:arch")
        s_intro = deck.addSlide("Overview", rows=1, cols=2)
        # Forward references to Figure 2 (image on later slide) and Table 1 (on later slide)!
        s_intro.addBullets(
            [
                "Pipeline shown in {ref:fig:flow} on this slide.",
                "Compare heatmap ({ref:fig:heat}) and numbers ({ref:tbl:hubs}) in {ref:sec:results}.",
            ],
            row=0,
            col=0,
            card=True,
        )
        flow = s_intro.subflow(0, 1, caption="Pipeline stages", label="fig:flow")
        flow.addNode("a", 80, 100, label="Demand")
        flow.addNode("b", 240, 100, label="Policy")
        flow.addEdge("a", "b", directed=True)

        deck.addSubsection("Simulation Setup")
        s_sim = deck.addSlide("Demand Simulation", rows=1, cols=2)
        ax = s_sim.subplot(0, 0, x_range=(0, 4), y_range=(0, 10), caption="Service curve", label="fig:curve")
        ax.easyAxes()
        ax.addPlot([0, 4], [1, 9])
        img = np.ones((12, 18, 3), dtype=float) * 0.5
        s_sim.addImageBox(img, 0, 1, caption="SKU demand grid", label="fig:heat", card=True)

        deck.addSection("Regional Results", divider=True, label="sec:results")
        deck.addTocSlide("Road Map", current_section=True)
        s_res = deck.addSlide("Hub Metrics", rows=1, cols=1)
        s_res.addTable(
            sample_metrics(),
            0,
            0,
            caption="Regional fill-rate comparison (see {ref:fig:flow}).",
            label="tbl:hubs",
            lines="booktabs",
            bold_rows=[-1],
            card=True,
        )

        self.assertEqual(deck.ref("fig:flow"), "Figure 1")
        self.assertEqual(deck.ref("fig:curve"), "Figure 2")
        self.assertEqual(deck.ref("fig:heat"), "Figure 3")
        self.assertEqual(deck.ref("tbl:hubs"), "Table 1")
        self.assertEqual(deck.ref("sec:results"), "Section 2")

        html_doc = deck.toHtml(compress=False)
        data = extract_payload(html_doc)
        toc_svg = data["slides"][1]["s"]
        self.assertIn("Problem &amp; Architecture", toc_svg)
        self.assertIn("1.1", toc_svg)
        self.assertIn("Simulation Setup", toc_svg)
        self.assertIn("Regional Results", toc_svg)
        self.assertIn('class="sf-toc-item" data-sf-goto="2"', toc_svg)
        self.assertIn('class="sf-toc-item" data-sf-goto="4"', toc_svg)

        intro_svg = data["slides"][2]["s"]
        # Same-slide reference renders plain text; cross-slide references become clickable tspans.
        self.assertIn("Pipeline shown in Figure 1 on this slide.", intro_svg)
        self.assertIn('<tspan class="sf-ref" data-sf-goto="3">Figure 3</tspan>', intro_svg)
        self.assertIn('<tspan class="sf-ref" data-sf-goto="6">Table 1</tspan>', intro_svg)
        self.assertIn('<tspan class="sf-ref" data-sf-goto="4">Section 2</tspan>', intro_svg)
        self.assertIn('<tspan font-weight="bold">Figure 1:</tspan> Pipeline stages', intro_svg)

        res_svg = data["slides"][6]["s"]
        self.assertIn('<tspan font-weight="bold">Table 1:</tspan>', res_svg)
        self.assertIn('<tspan class="sf-ref" data-sf-goto="2">Figure 1</tspan>', res_svg)

        # Title slide omits page badge by default; content slides show "k / N".
        self.assertNotIn('class="sf-slide-num"', data["slides"][0]["s"])
        self.assertIn('>2 / 7</text>', toc_svg)
        self.assertIn('>7 / 7</text>', res_svg)
        self.assertIn(r"1\u20139 + Enter", html_doc)

        # Every slide SVG in the deck must parse as valid XML.
        for item in data["slides"]:
            ET.fromstring(item["s"])

        # Re-rendering (e.g. toMultipageSvg after toHtml) is idempotent on TOC slides.
        toc_xml_1 = toc.toSvg()
        toc_xml_2 = toc.toSvg()
        self.assertEqual(toc_xml_1, toc_xml_2)

    def test_section_scoped_numbering_and_unknown_ref_error(self) -> None:
        """numbering='section' formats Figure 1.1 / Table 2.1 and resets per section."""
        deck = Presentation("Sectioned", numbering="section", theme="midnight")
        deck.addSection("Methods")
        s1 = deck.addSlide("M1", rows=1, cols=2)
        s1.subplot(0, 0, caption="First plot", label="f1")
        s1.addTable(sample_metrics(), 0, 1, caption="First table", label="t1")

        deck.addSection("Experiments")
        s2 = deck.addSlide("E1", rows=1, cols=2)
        s2.subplot(0, 0, caption="Second plot", label="f2")
        s2.addTable(sample_metrics(), 0, 1, caption="Second table", label="t2")

        self.assertEqual(deck.ref("f1"), "Figure 1.1")
        self.assertEqual(deck.ref("t1"), "Table 1.1")
        self.assertEqual(deck.ref("f2"), "Figure 2.1")
        self.assertEqual(deck.ref("t2"), "Table 2.1")

        bad = Presentation("Bad Ref")
        s = bad.addSlide("Oops")
        s.addTextBox("Missing {ref:nope}")
        with self.assertRaises(KeyError):
            bad.toHtml()

    @unittest.skipUnless(shutil.which("inkscape"), "inkscape not installed")
    def test_inkscape_pdf_export_with_tables_and_toc(self) -> None:
        """Inkscape exports TOC, vector SVG tables and captions cleanly to multi-page PDF."""
        deck = Presentation("PDF Tables", theme="slate")
        deck.addTitleSlide()
        deck.addTocSlide("Outline")
        deck.addSection("Benchmarks")
        s = deck.addSlide("Results", rows=1, cols=2)
        s.addTable(sample_metrics(), 0, 0, caption="Horizontal table", label="tbl:a")
        s.addTable(sample_metrics(), 0, 1, caption="Booktabs table", lines="booktabs", label="tbl:b")
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "tables.pdf")
            deck.export(out, "pdf")
            with open(out, "rb") as f:
                pdf = f.read()
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertGreater(len(pdf), 2000)


class HtmlReportTablesNumberingAndRefTests(unittest.TestCase):
    """Test native HTML tables, figures, sections, flat/section numbering and cross-references in HtmlReport."""

    def test_report_sections_tables_figures_and_refs_without_toc(self) -> None:
        """HtmlReport numbers sections, figures (plot, flow, raster image, DataFramePlots) and tables."""
        rep = HtmlReport("Q4 Report", description="Overview of {ref:tbl:metrics} and {ref:fig:img}.", numbering="section")
        rep.addSection("Methodology", label="sec:meth")
        rep.addText("See {ref:fig:plot}, {ref:fig:img}, {ref:fig:explorer} and {ref:tbl:metrics} in {ref:sec:res}.")

        p = Plot(260, 420, x_range=(0, 4), y_range=(0, 10))
        p.easyAxes()
        p.addPlot([0, 4], [2, 8])
        rep.addFigure(p, caption="Baseline curve.", label="fig:plot")

        rep.addSection("Results", label="sec:res")
        rep.addSubsection("Regional Table")
        rep.addTable(
            sample_metrics(),
            caption="Hub comparison</script> (cf. {ref:fig:plot}).",
            label="tbl:metrics",
            lines="booktabs",
            bold_rows=[-1],
        )
        rep.addFigure(np.zeros((10, 16, 3)), caption="Raster snapshot.", label="fig:img", width=320)
        df_plots = DataFramePlots({"k": ["a", "b"], "x": [0, 1], "y": [3, 5]}, keys="k", x="x", y="y")
        rep.addFigure(df_plots, caption="Interactive sweep.", label="fig:explorer")

        self.assertEqual(rep.ref("fig:plot"), "Figure 1.1")
        self.assertEqual(rep.ref("tbl:metrics"), "Table 2.1")
        self.assertEqual(rep.ref("fig:img"), "Figure 2.1")
        self.assertEqual(rep.ref("fig:explorer"), "Figure 2.2")

        html_doc = rep.toHtml(compress=False)
        self.assertEqual(html_doc.count("</script>"), 2)
        self.assertNotRegex(html_doc, r"<(script|link|img)[^>]+(src|href)=")
        data = extract_payload(html_doc)
        self.assertEqual(len(data["tabs"]), 1)
        blocks = data["tabs"][0]["blocks"]
        kinds = [b["type"] for b in blocks]
        self.assertEqual(kinds, ["section", "text", "svg", "section", "section", "html_table", "svg", "df_plots"])

        # Verify clickable cross-references and sortable native HTML table markup.
        prose_html = blocks[1]["html"]
        self.assertIn('class="sf-ref"', prose_html)
        self.assertIn(">Figure 1.1</a>", prose_html)
        self.assertIn(">Table 2.1</a>", prose_html)
        self.assertIn(">Figure 2.2</a>", prose_html)
        tbl_html = blocks[5]["s"]
        self.assertIn('<table class="sf-table" data-sf-sortable="1">', tbl_html)
        self.assertIn("sf-tbl-copy", tbl_html)
        self.assertIn("sf-tbl-csv", tbl_html)
        self.assertNotIn("sf-tbl-search", tbl_html)  # 3 rows < 15 auto threshold
        self.assertIn("Table 2.1:", tbl_html)
        self.assertIn('data-sf-num="420.0"', tbl_html)

        # Tables with >= 15 rows auto-enable the live filter input.
        big_rep = HtmlReport("Big Table").addTable({"idx": list(range(18)), "val": [i * 2.5 for i in range(18)]})
        big_tbl_html = extract_payload(big_rep.toHtml(compress=False))["tabs"][0]["blocks"][0]["s"]
        self.assertIn('class="sf-tbl-search"', big_tbl_html)

        # Verify compress=True packs HTML tables and SVG/image blocks with gzip ("z").
        packed_data = extract_payload(rep.toHtml(compress=True))
        packed_blocks = packed_data["tabs"][0]["blocks"]
        self.assertIn("z", packed_blocks[2])  # Plot SVG
        self.assertIn("z", packed_blocks[5])  # Native HTML table

        # Scrollable booktabs tables must keep an opaque sticky header background (never transparent).
        scroll_rep = HtmlReport("Scrollable Booktabs").addTable(
            {"ID": [f"R-{i}" for i in range(20)], "Value": list(range(20))},
            lines="booktabs",
            max_height=240,
        )
        scroll_html = scroll_rep.toHtml(compress=False)
        scroll_tbl = extract_payload(scroll_html)["tabs"][0]["blocks"][0]["s"]
        self.assertNotIn("--sf-th-bg:transparent", scroll_tbl)
        self.assertIn("--sf-th-bg:#ffffff", scroll_tbl)
        self.assertIn("border-collapse: separate; border-spacing: 0;", scroll_html)


if __name__ == "__main__":
    unittest.main()
