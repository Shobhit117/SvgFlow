import json
import os
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch
import zlib

from svgflow import (
    Canvas,
    DataFramePlots,
    Figure,
    Flow,
    FlowStyle,
    HtmlReport,
    Plot,
    PlotStyle,
    Presentation,
    ReportStyle,
    Slide,
    SlideStyle,
)
import svgflow.presentation as presentation_mod


def deck_payload(deck: Presentation) -> tuple[str, dict]:
    html = deck.toHtml(compress=False)
    match = re.search(r'<script id="sf-data" type="application/json">(.*?)</script>', html, re.S)
    return html, json.loads(match.group(1))


class FigurePanelTests(unittest.TestCase):
    def test_subflow_and_subcanvas_in_figure(self):
        fig = Figure(400, 800, rows=1, cols=3, padding=10, wspace=10)
        ax = fig.subplot(0, 0, x_range=(0, 5), y_range=(0, 5))
        ax.addPlot([0, 5], [0, 5])
        flow = fig.subflow(0, 1)
        flow.addNode("a", 50, 80, label="A")
        flow.addNode("b", 180, 80, label="B")
        flow.addEdge("a", "b", directed=True)
        sub = fig.subcanvas(0, 2, background="aliceblue")
        sub.addCircle(40, 40, 15, color="gold")

        # Only Plot children appear in fig.plots.
        self.assertEqual(fig.plots, [ax])
        svg = fig.toSvg()
        self.assertIn("aliceblue", svg)
        # Arrow defs from subflow are prefixed without colliding.
        ids = re.findall(r'\bid="([^"]+)"', svg)
        self.assertEqual(len(ids), len(set(ids)))

        fx, fy, _, _ = fig.cellBox(0, 1)
        self.assertEqual(fig.mapToFigure(flow, 50, 80), (fx + 50, fy + 80))

    def test_place_canvas_scales_and_maps_coordinates(self):
        inner = Flow(200, 400)
        inner.addNode("n", 100, 100, label="Node")
        fig = Figure(200, 200, rows=1, cols=1, padding=0)
        returned = fig.placeCanvas(inner, 0, 0, fit=True)
        self.assertIs(returned, inner)
        # 400x200 fitted into 200x200 -> scale 0.5, centered vertically at y = 50.
        self.assertAlmostEqual(fig.mapToFigure(inner, 100, 100)[0], 50.0)
        self.assertAlmostEqual(fig.mapToFigure(inner, 100, 100)[1], 100.0)
        self.assertIn("scale(0.5000)", fig.toSvg())

        with self.assertRaises(ValueError):
            fig.placeCanvas(fig)
        with self.assertRaises(TypeError):
            Figure(100, 100).placeCanvas("not a canvas")  # type: ignore[arg-type]


class SlideAndPresentationTests(unittest.TestCase):
    def test_slide_style_themes_and_copy(self):
        self.assertGreaterEqual(len(SlideStyle.themes()), 14)
        self.assertGreaterEqual(len(PlotStyle.themes()), 15)
        self.assertGreaterEqual(len(FlowStyle.themes()), 14)
        for name in SlideStyle.themes():
            st = SlideStyle.theme(name)  # type: ignore[arg-type]
            self.assertIsInstance(st.plot_style, PlotStyle)
            self.assertIsInstance(st.flow_style, FlowStyle)

        ocean = SlideStyle.theme("ocean", body_size=22)
        self.assertEqual(ocean.body_size, 22)
        self.assertEqual(ocean.accent_color, "#0284c7")
        copied = ocean.copy(padding=60)
        self.assertEqual(copied.padding, 60)
        self.assertEqual(ocean.padding, 48)
        with self.assertRaises(ValueError):
            SlideStyle.theme("nonexistent")  # type: ignore[arg-type]

    def test_dark_theme_propagates_ink_grid_and_legend_colors(self):
        deck = Presentation("Dark Talk", theme="midnight")
        s = deck.addSlide("Dark Plot", rows=1, cols=2)
        ax = s.subplot(0, 0, x_range=(0, 4), y_range=(0, 10))
        ax.easyAxes(grid=True)
        ax.addPlot([0, 4], [2, 8], label="signal")
        ax.addHLine(5, label="threshold")
        ax.addAxisLabels("x", "y")
        ax.addTitle("Night curve")
        ax.addLegend()
        flow = s.subflow(0, 1)
        flow.addNode("a", 80, 100, label="Dark node")
        svg = s.toSvg()
        self.assertIn('fill="#0f172a"', svg)
        self.assertIn('stroke="#e2e8f0"', svg)
        self.assertIn('stroke="#475569"', svg)
        self.assertIn('stroke="#38bdf8"', svg)

        # DataFramePlots also accepts theme= (both palette names and dark slide themes).
        df = {"k": ["a", "a"], "x": [0, 1], "y": [2, 5]}
        dark_panel = DataFramePlots(df, keys="k", x="x", y="y", theme="dracula").panels()[0].canvas.toSvg()
        self.assertIn('fill="#1e1b2e"', dark_panel)
        nord_panel = DataFramePlots(df, keys="k", x="x", y="y", theme="nord").panels()[0].canvas.toSvg()
        self.assertIn("#5e81ac", nord_panel)

        with self.assertRaises(ValueError):
            Presentation("Conflict", theme="ocean", style="slate")
        with self.assertRaises(ValueError):
            DataFramePlots(df, keys="k", x="x", y="y", theme="nord", style=PlotStyle())

    def test_slide_bullets_textbox_and_cell_occupancy(self):
        s = Slide(rows=1, cols=2, title="Overview", subtitle="Sub", footer="Foot", style="slate")
        end_y = s.addBullets(
            ["First item", ("Second item", ["Nested A", "Nested B"])],
            row=0,
            col=0,
            title="Points",
            card=True,
        )
        self.assertGreater(end_y, s.cellBox(0, 0)[1])
        w, h = s.addTextBox("Metric\n\nDetails", row=0, col=1, title="Card", align="center", valign="center", card=True)
        self.assertGreater(w, 0)
        self.assertGreater(h, 0)
        # Re-using an occupied text cell raises ValueError just like subplot().
        with self.assertRaises(ValueError):
            s.subplot(0, 0)
        svg = s.toSvg()
        for expected in ("Overview", "Sub", "Foot", "Points", "Nested A", "Metric"):
            self.assertIn(expected, svg)

    def test_bullets_and_textbox_auto_fit_prevent_cell_overflow(self):
        many_bullets = [
            f"Point {i}: compound discrete lead-time demand convolution preserves bursty upper-tail quantiles."
            for i in range(1, 11)
        ]
        s_fit = Slide(rows=2, cols=2, title="Dense Slide")
        _, cy, _, ch = s_fit.cellBox(0, 0)
        end_fit = s_fit.addBullets(many_bullets, row=0, col=0, title="Auto-fitted", card=True)
        # Visual bottom sits cleanly within the card boundary.
        self.assertLessEqual(end_fit, cy + ch + 4.0)

        long_prose = "\n\n".join([f"Paragraph {i} with detailed methodology notes and assumptions." for i in range(7)])
        _, th_fit = s_fit.addTextBox(long_prose, row=0, col=1, title="Prose", card=True)
        self.assertLess(th_fit, ch)

        # Disabling auto_fit preserves the unshrunk font size and exceeds the cell height.
        end_no_fit = s_fit.addBullets(many_bullets, row=1, col=0, title="Unfitted", card=True, auto_fit=False)
        _, cy1, _, ch1 = s_fit.cellBox(1, 0)
        self.assertGreater(end_no_fit, cy1 + ch1)

    def test_add_latex_box_alignment_dark_theme_autofit_and_equation_ref(self):
        def fake_tex2svg(tex, eq_num, backend="inkscape", executables=None):
            w = 1800.0 if "WIDE" in tex else 120.0
            h = 36.0
            # Include both a filled glyph use and a fill="none" fraction bar stroke.
            frag = (
                f'<g id="eq{eq_num}_g" fill="rgb(0%, 0%, 0%)"><rect width="10" height="10"/></g>'
                f'<path id="eq{eq_num}_bar" fill="none" stroke="rgb(0%, 0%, 0%)" d="M 0 0 L 10 0"/>'
            )
            return frag, w, h

        deck = Presentation("Math Talk", theme="midnight")
        s = deck.addSlide("Optimization", rows=2, cols=3)
        with patch.object(presentation_mod, "tex2svg", side_effect=fake_tex2svg):
            x_c, _, w_c, _ = s.addLaTeXBox(r"f(x) = x^2", row=0, col=0)  # default align="center"
            x_l, _, w_l, _ = s.addLaTeXBox(r"f(x) = x^2", row=0, col=1, align="left")
            x_r, _, w_r, _ = s.addLaTeXBox(r"f(x) = x^2", row=0, col=2, align="right")
            # Stacked + wide auto-fitted equation with Equation N caption & {ref:...} label:
            _, _, w_wide, _ = s.addLaTeXBox(
                [r"g_k = \nabla f(x_k)", r"WIDE\_EQUATION"],
                row=1,
                col=0,
                colspan=2,
                title="Update Rule",
                caption="Projected gradient step.",
                label="eq:step",
                card=True,
            )
            s.addTextBox("Derived from {ref:eq:step}.", row=1, col=2, card=True)
            with self.assertRaises(ValueError):
                s.addLaTeXBox(r"x", align="justify")  # type: ignore[arg-type]

        cx0, _, cw0, _ = s.cellBox(0, 0)
        cx1, _, cw1, _ = s.cellBox(0, 1)
        cx2, _, cw2, _ = s.cellBox(0, 2)
        # Verify center vs left (pad=4) vs right (cx + cw - 4 - w) horizontal placement:
        self.assertAlmostEqual(x_c, cx0 + (cw0 - w_c) / 2.0, places=2)
        self.assertAlmostEqual(x_l, cx1 + 4.0, places=2)
        self.assertAlmostEqual(x_r + w_r, cx2 + cw2 - 4.0, places=2)

        # Wide 1800-unit equation auto-fits inside the 2-column card width:
        _, _, span_w, _ = s.cellBox(1, 0, colspan=2)
        self.assertLessEqual(w_wide, span_w - 48.0 + 1e-6)

        # Equation counter & cross-reference + dark-theme color preserving fill="none":
        self.assertEqual(deck.ref("eq:step"), "Equation 1")
        svg = s.toSvg()
        self.assertIn("Equation 1:", svg)
        self.assertIn("Derived from Equation 1.", svg)
        self.assertIn(f'fill="{s.slide_style.text_color}"', svg)
        self.assertIn('fill="none"', svg)

    def test_presentation_html_is_self_contained_and_ids_unique(self):
        deck = Presentation("My <Deck>", subtitle="Intro", aspect="4:3", style="warm")
        self.assertEqual((deck.height, deck.width), (720, 960))
        deck.addTitleSlide(meta="Author")

        s2 = deck.addSlide("Data & Flow", rows=1, cols=2)
        p = s2.subplot(0, 0)
        p.addScatterPlot([0.2, 0.8], [0.3, 0.7], marker_type="cross")
        f = s2.subflow(0, 1)
        f.addNode("u", 60, 100, label="U")
        f.addNode("v", 220, 100, label="V")
        f.addEdge("u", "v", directed=True)

        existing = Plot(300, 400)
        existing.addScatterPlot([0.5], [0.5], marker_type="square")
        deck.addSlide("Wrapped Plot", canvas=existing)

        custom_slide = Slide(720, 960, title="Prebuilt Slide")
        custom_slide.addTextBox("Ready")
        deck.addSlide(canvas=custom_slide)

        self.assertEqual(len(deck), 4)
        html, data = deck_payload(deck)
        self.assertIn("<title>My &lt;Deck&gt;</title>", html)
        self.assertNotRegex(html, r"<(script|link|img)[^>]+(src|href)=")
        self.assertEqual([item["t"] for item in data["slides"]], ["My <Deck>", "Data & Flow", "Wrapped Plot", "Prebuilt Slide"])

        # All SVG IDs across all slides must be distinct in the embedded payload.
        all_ids = []
        for item in data["slides"]:
            all_ids.extend(re.findall(r'\bid="([^"]+)"', item["s"]))
        self.assertGreater(len(all_ids), 0)
        self.assertEqual(len(all_ids), len(set(all_ids)))

    def test_script_breakout_and_validation(self):
        deck = Presentation("Safe")
        with self.assertRaises(ValueError):
            deck.toHtml()
        s = deck.addSlide("</script><script>alert(1)</script>")
        s.addBullets(["</script>"])
        html = deck.toHtml()
        self.assertEqual(html.count("</script>"), 2)

        with self.assertRaises(ValueError):
            Presentation(aspect="21:9")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            deck.addSlide(canvas=123)  # type: ignore[arg-type]

    def test_multipage_svg_and_inkscape_pdf_export(self):
        deck = Presentation("PDF Deck", theme="ocean")
        deck.addTitleSlide(meta="v1")
        s2 = deck.addSlide("Second", theme="midnight")
        ax = s2.subplot(x_range=(0, 2), y_range=(0, 4))
        ax.easyAxes(grid=True)
        ax.addPlot([0, 2], [1, 3], label="line")
        ax.addLegend()

        mp_svg = deck.toMultipageSvg()
        self.assertEqual(mp_svg.count("<inkscape:page "), 2)
        ids = re.findall(r'\bid="([^"]+)"', mp_svg)
        self.assertEqual(len(ids), len(set(ids)))

        with self.assertRaises(ValueError):
            deck.export("out.png", export_type="png")  # type: ignore[arg-type]

        if shutil.which("inkscape") is None:
            return
        with tempfile.TemporaryDirectory() as d:
            pdf_file = os.path.join(d, "deck.pdf")
            deck.export(pdf_file)
            with open(pdf_file, "rb") as f:
                raw = f.read()
        self.assertTrue(raw.startswith(b"%PDF-"))
        counts = [int(c) for c in re.findall(rb"/Count\s+(\d+)", raw)]
        for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
            try:
                counts.extend(int(c) for c in re.findall(rb"/Count\s+(\d+)", zlib.decompress(m.group(1))))
            except Exception:
                pass
        self.assertIn(2, counts)

    def test_expanded_slide_and_report_color_themes_and_aliases(self):
        # 1. Expanded presentation themes (yellow/amber/orange, green/emerald/sage/teal, and dark pairs)
        slide_themes = SlideStyle.themes()
        self.assertEqual(slide_themes, Presentation.themes())
        self.assertGreaterEqual(len(slide_themes), 26)
        for expected in (
            "sunlight",
            "amber",
            "sunset",
            "emerald",
            "sage",
            "teal",
            "sky",
            "ember",
            "evergreen",
            "abyss",
            "crimson",
            "solarized_dark",
        ):
            self.assertIn(expected, slide_themes)

        # Friendly aliases resolve cleanly across SlideStyle, FlowStyle, PlotStyle, and ReportStyle:
        self.assertEqual(SlideStyle.theme("yellow").background, "#fefce8")
        self.assertEqual(SlideStyle.theme("light-yellow").background, "#fefce8")
        self.assertEqual(SlideStyle.theme("orange").background, "#fff7ed")
        self.assertEqual(SlideStyle.theme("green").background, "#f0fdf4")
        self.assertEqual(SlideStyle.theme("dark_green").background, "#0c1f17")
        self.assertEqual(SlideStyle.theme("dark_orange").background, "#1c1410")
        self.assertEqual(FlowStyle.theme("yellow").node_color, "#fef9c3")
        self.assertEqual(PlotStyle.theme("amber").palette[0], "#d97706")

        # Presentation viewer stage & HUD CSS adapts to the deck theme:
        amber_deck = Presentation("Amber Talk", theme="amber")
        amber_deck.addTitleSlide(meta="Q4")
        s_am = amber_deck.addSlide("Metrics", rows=1, cols=2)
        ax_am = s_am.subplot(0, 0, x_range=(0, 3), y_range=(0, 10))
        ax_am.easyAxes(grid=True)
        ax_am.addPlot([0, 3], [2, 8], label="amber curve")
        fl_am = s_am.subflow(0, 1)
        fl_am.addRow(["A", "B"])
        amber_html, amber_data = deck_payload(amber_deck)
        self.assertIn("--lb-bg:#fffbeb;", amber_html)
        self.assertIn('fill="#fffbeb"', amber_data["slides"][1]["s"])
        self.assertIn("#d97706", amber_data["slides"][1]["s"])

        # Dark green ("evergreen") and dark amber/orange ("ember") propagate light ink & dark grids:
        for dark_name, bg_hex, acc_hex in (
            ("evergreen", "#0c1f17", "#34d399"),
            ("ember", "#1c1410", "#f59e0b"),
            ("abyss", "#082026", "#2dd4bf"),
            ("crimson", "#220d16", "#fb7185"),
            ("solarized_dark", "#002b36", "#2aa198"),
        ):
            dk = Presentation("Dark Pair", theme=dark_name)  # type: ignore[arg-type]
            sl = dk.addSlide("Panel")
            p = sl.subplot(0, 0, x_range=(0, 2), y_range=(0, 5))
            p.easyAxes(grid=True)
            p.addPlot([0, 2], [1, 4], label="s")
            p.addLegend()
            svg_dk = sl.toSvg()
            self.assertIn(f'fill="{bg_hex}"', svg_dk)
            self.assertIn(acc_hex, dk.toHtml(compress=False))

        # 2. HtmlReport & ReportStyle themes (including light yellow "sunlight" / "amber" & dark themes)
        rep_themes = HtmlReport.themes()
        self.assertEqual(rep_themes, ReportStyle.themes())
        self.assertEqual(set(rep_themes), set(slide_themes))
        for r_name in rep_themes:
            rs = ReportStyle.theme(r_name)  # type: ignore[arg-type]
            self.assertIsInstance(rs.plot_style, PlotStyle)
            self.assertIsInstance(rs.flow_style, FlowStyle)

        # Default HtmlReport leaves base :root untouched (--bg:#f8fafc):
        def_rep = HtmlReport("Default Report")
        def_rep.addSection("Intro")
        def_rep.addText("Hello")
        def_html = def_rep.toHtml(compress=False)
        self.assertIn("--bg:#f8fafc;", def_html)
        self.assertNotIn("--lb-bg:", def_html)

        # Light yellow HtmlReport (theme="sunlight" / alias "light_yellow") themes page, tables & plots:
        df = {"hub": ["North", "North"], "q": [1, 2], "rev": [10, 15]}
        yel_rep = HtmlReport("Light Yellow Report", theme="light_yellow")
        yel_rep.addSection("Summary")
        yel_rep.addTable({"Hub": ["North", "South"], "Score": [98.2, 95.4]})
        unthemed_plots = DataFramePlots(df, keys="hub", x="q", y="rev")
        yel_rep.addFigure(unthemed_plots, caption="Revenue curve")
        yel_html = yel_rep.toHtml(compress=False)
        self.assertIn("--bg:#fefce8;", yel_html)
        self.assertIn("--accent:#ca8a04;", yel_html)
        # Unthemed DataFramePlots inherits the sunlight palette (#ca8a04) without mutating plots.style permanently:
        self.assertIn("#ca8a04", yel_html)
        self.assertEqual(unthemed_plots.style.palette[0], "#2563eb")

        # Dark HtmlReport propagates dark card surface, light ink & table styling:
        eg_rep = HtmlReport("Evergreen Report", theme="evergreen")
        eg_rep.addSection("Dark Mode")
        eg_rep.addTable({"K": ["A", "B"], "V": [1, 2]})
        eg_rep.addFigure(DataFramePlots(df, keys="hub", x="q", y="rev"))
        eg_html = eg_rep.toHtml(compress=False)
        self.assertIn("--bg:#0c1f17;", eg_html)
        self.assertIn("--card:#132e22;", eg_html)
        self.assertIn("#34d399", eg_html)

        # DataFramePlots(..., theme="sunlight").toHtml() forwards report page theme automatically:
        dp_sun_html = DataFramePlots(df, keys="hub", x="q", y="rev", theme="sunlight").toHtml("Sun Explorer", compress=False)
        self.assertIn("--bg:#fefce8;", dp_sun_html)
        # Plot-only palettes (like "colorblind") still work on DataFramePlots.toHtml() with default report chrome:
        dp_cb_html = DataFramePlots(df, keys="hub", x="q", y="rev", theme="colorblind").toHtml("CB Explorer", compress=False)
        self.assertIn("#0072b2", dp_cb_html)

        # Custom ReportStyle overrides and validation errors:
        custom_rs = ReportStyle.theme("amber", background="#fef9c3").copy(accent_color="#b45309")
        c_rep = HtmlReport("Custom", style=custom_rs).addText("ok")
        self.assertIn("--bg:#fef9c3;", c_rep.toHtml(compress=False))
        self.assertIn("--accent:#b45309;", c_rep.toHtml(compress=False))
        with self.assertRaises(ValueError):
            ReportStyle.theme("nonexistent_theme")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            HtmlReport("Conflict", theme="sunlight", style=custom_rs)
        with self.assertRaises(TypeError):
            HtmlReport("BadStyle", style=123)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
