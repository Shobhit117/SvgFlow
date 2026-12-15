import json
import re
import unittest
import xml.etree.ElementTree as ET

from svgflow import DataFramePlots, Flow, HtmlReport, Plot, Presentation


def _extract_payload(html: str) -> dict:
    match = re.search(r'<script id="sf-data" type="application/json">(.*?)</script>', html, re.S)
    assert match is not None
    return json.loads(match.group(1))


class HtmlReportReferencesTests(unittest.TestCase):
    def test_ieee_order_multi_cite_urls_and_auto_append(self):
        report = HtmlReport("Citation Study")
        # Register in A, B, C, D order, but cite C first, then A+B together, leaving D uncited:
        report.addReference("ref_a", "Author A (2020). Paper Alpha: Fast Convolutions.", url="https://example.org/alpha")
        report.addReferences({
            "ref_b": ("Author B (2021). Paper Beta.", "https://doi.org/10.1000/beta"),
            "ref_c": "Author C (2019). Foundational Work.",
            "ref_d": {"text": "Author D (2024). Uncited Reading.", "url": "https://example.org/delta"},
        })

        report.addSection("Introduction")
        report.addText("We build upon {cite:ref_c} and combine {cite:ref_b, ref_a}.")

        p = Plot(220, 400, x_range=(0, 4), y_range=(0, 10))
        p.easyAxes()
        p.addPlot([0, 4], [1, 9])
        p.addTitle("Curve from {cite:ref_a}")
        report.addFigure(p, caption="Results compared against {cite:ref_c}.")

        # Calling toHtml() twice must be idempotent (never duplicating auto-appended References):
        html1 = report.toHtml(compress=False)
        html2 = report.toHtml(compress=False)
        self.assertEqual(html1, html2)

        data = _extract_payload(html1)
        blocks = data["tabs"][0]["blocks"]
        # Auto-appended References section + references list at the end:
        self.assertEqual(blocks[-2]["type"], "section")
        self.assertEqual(blocks[-2]["title"], "References")
        self.assertIsNone(blocks[-2]["num"])
        self.assertEqual(blocks[-1]["type"], "references")

        bib_html = blocks[-1]["html"]
        # IEEE order: ref_c -> [1], ref_b -> [2], ref_a -> [3], uncited ref_d -> [4]
        pos_c = bib_html.index("Foundational Work")
        pos_b = bib_html.index("Paper Beta")
        pos_a = bib_html.index("Paper Alpha")
        pos_d = bib_html.index("Uncited Reading")
        self.assertLess(pos_c, pos_b)
        self.assertLess(pos_b, pos_a)
        self.assertLess(pos_a, pos_d)
        self.assertIn('id="sf-bib-1"', bib_html)
        self.assertIn('href="https://doi.org/10.1000/beta"', bib_html)
        self.assertIn('target="_blank"', bib_html)
        self.assertIn("\u2197 doi.org/10.1000/beta", bib_html)

        # Prose multi-citation {cite:ref_b, ref_a} renders sorted [2, 3] with hover tooltips & anchor links:
        prose_html = blocks[1]["html"]
        self.assertIn('href="#sf-bib-1"', prose_html)
        self.assertRegex(prose_html, r'href="#sf-bib-2"[^>]*>2</a>, <a [^>]*href="#sf-bib-3"[^>]*>3</a>')
        self.assertIn('data-sf-h="Reference [1]"', prose_html)

        # SVG plot title citation {cite:ref_a} resolved to [3]:
        fig_svg = blocks[2]["s"]
        self.assertNotIn("{cite:", fig_svg)
        self.assertIn(">3</tspan>", fig_svg)
        ET.fromstring(fig_svg)

    def test_explicit_references_placement_before_appendix_and_validation(self):
        report = HtmlReport("Explicit Placement", references=[("k1", "First Paper", "https://example.com/1")])
        report.addSection("Main")
        report.addText(f"See {report.cite('k1')}.")
        report.addReferencesSection("Bibliography")
        report.addSection("Appendix")
        report.addText("Extra details.")

        data = _extract_payload(report.toHtml(compress=False))
        sec_titles = [b["title"] for b in data["tabs"][0]["blocks"] if b["type"] == "section"]
        self.assertEqual(sec_titles, ["Main", "Bibliography", "Appendix"])
        bib_blocks = [b for b in data["tabs"][0]["blocks"] if b["type"] == "references"]
        self.assertEqual(len(bib_blocks), 1)

        # Unsafe javascript: URLs and unknown citation keys are rejected:
        with self.assertRaises(ValueError):
            report.addReference("xss", "Bad link", url="javascript:alert(1)")
        bad = HtmlReport("Unknown Cite").addText("Missing {cite:does_not_exist}")
        with self.assertRaises(KeyError):
            bad.toHtml()

    def test_pure_dashboard_auto_references_does_not_force_single_item_toc(self):
        df = {"x": [1, 2, 3], "y": [4, 5, 6]}
        report = HtmlReport("Dashboard", references={"r1": "Dataset Source (2026)"})
        report.addTab(DataFramePlots(df, keys=[], x="x", y="y"), caption="Data from {cite:r1}.")
        data = _extract_payload(report.toHtml(compress=False))
        sec_blk = data["tabs"][0]["blocks"][-2]
        self.assertTrue(sec_blk.get("no_toc"))


class PresentationReferencesTests(unittest.TestCase):
    def test_presentation_ieee_citations_auto_slide_and_urls(self):
        deck = Presentation("Forecasting Talk", theme="ocean")
        deck.addReferences({
            "silver": "Silver, Pyke & Thomas (2017). Inventory Management. CRC Press.",
            "croston": ("Croston, J. D. (1972). Intermittent Demand Forecasting. ORQ.", "https://doi.org/10.2307/3007885"),
        })
        deck.addTitleSlide(subtitle="Overview")
        deck.addTocSlide("Outline")
        deck.addSection("Methods")
        s = deck.addSlide("Core Estimator", rows=1, cols=2)
        # Cite croston first -> [1], then silver -> [2], wrapped cleanly across narrow cell:
        s.addBullets(
            [
                "Intermittent demand baseline {cite:croston} handles zero-heavy SKU histories.",
                " continuous review safety stock follows {cite:croston, silver}.",
            ],
            row=0,
            col=0,
            card=True,
        )
        fl = s.subflow(0, 1, caption="Pipeline {cite:silver}")
        fl.addRow(["Demand", "Policy"])

        # Idempotent across repeated toHtml() and toMultipageSvg() calls:
        html1 = deck.toHtml(compress=False)
        html2 = deck.toHtml(compress=False)
        self.assertEqual(html1, html2)
        self.assertEqual(len(deck), 3)  # user slide list is not mutated

        data = _extract_payload(html1)
        # 3 user slides + 1 auto-appended References slide = 4 slides total:
        self.assertEqual(len(data["slides"]), 4)
        self.assertEqual(data["slides"][-1]["t"], "References")

        content_svg = data["slides"][2]["s"]
        ref_svg = data["slides"][3]["s"]
        self.assertNotIn("{cite:", content_svg)
        # Clicking [1] or [2] on slide index 2 jumps to References slide index 3:
        self.assertIn('data-sf-goto="3"', content_svg)
        self.assertIn('data-sf-h="Reference [1]"', content_svg)
        # Page number badge reflects total=4 slides (3 / 4 on content slide, 4 / 4 on References):
        self.assertIn(">3 / 4</text>", content_svg)
        self.assertIn(">4 / 4</text>", ref_svg)
        # References slide lists [1] Croston before [2] Silver and includes clickable URL:
        self.assertLess(ref_svg.index("Croston"), ref_svg.index("Silver"))
        self.assertIn('href="https://doi.org/10.2307/3007885"', ref_svg)
        ET.fromstring(content_svg)
        ET.fromstring(ref_svg)

        multi_svg = deck.toMultipageSvg()
        self.assertIn('inkscape:label="References"', multi_svg)
        ET.fromstring(multi_svg)

    def test_presentation_long_bibliography_paginates_across_slides(self):
        deck = Presentation("Survey Talk")
        for i in range(1, 19):
            deck.addReference(
                f"p{i}",
                f"Author {i}, Coauthor {i} (202{i % 6}). A comprehensive study of multi-echelon stochastic inventory optimization problem variant number {i}. Journal of Operations Research, {i}(2), 100-145.",
                url=f"https://doi.org/10.1000/paper.{i}",
            )
        s = deck.addSlide("Overview")
        s.addBullets([f"Survey spanning {deck.cite(['p1', 'p18'])}."])

        data = _extract_payload(deck.toHtml(compress=False))
        # 18 two-line references with URLs must paginate across >= 2 References slides:
        self.assertGreaterEqual(len(data["slides"]), 3)
        self.assertIn("References (1/", data["slides"][1]["t"])
        # Citation [1] (p1) jumps to first References page (slide index 1),
        # while [2] (p18, cited second!) is ALSO on page 1 because IEEE order puts p18 at [2]!
        # Uncited p17 becomes [18] on the last References page:
        last_ref_svg = data["slides"][-1]["s"]
        self.assertIn(">[18]</text>", last_ref_svg)
        for sl_entry in data["slides"]:
            ET.fromstring(sl_entry["s"])


if __name__ == "__main__":
    unittest.main()
