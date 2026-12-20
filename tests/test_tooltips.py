import datetime as dt
import json
import re
import unittest
import xml.etree.ElementTree as ET

from svgflow import DataFramePlots, Figure, Flow, FlowStyle, HtmlReport, Plot, Presentation, Slide


def _tips(svg: str) -> list[tuple[str, str | None, str, str | None]]:
    """Parse ``(tag, header, tip_text, color)`` for every element carrying ``data-sf-tip``."""
    root = ET.fromstring(svg)
    out = []
    for el in root.iter():
        if "data-sf-tip" in el.attrib:
            tag = el.tag.rsplit("}", 1)[-1]
            out.append((
                tag,
                el.attrib.get("data-sf-h"),
                el.attrib["data-sf-tip"],
                el.attrib.get("data-sf-c"),
            ))
    return out


class PlotTooltipTests(unittest.TestCase):
    def test_line_step_and_spline_emit_invisible_vertex_hit_targets(self):
        p = Plot(300, 500, x_range=(0, 4), y_range=(0, 10))
        p.easyAxes()
        # Step plot expands 3 data points into 5 polyline vertices; only the 3 real points get tooltips.
        p.addPlot([1, 2, 3], [2.5, 5, 7.126], step="post", label="StepA", color="#2563eb")
        tips = _tips(p.toSvg())
        self.assertEqual(len(tips), 3)
        self.assertEqual(tips[0], ("circle", "StepA", "x: 1\ny: 2.5", "#2563eb"))
        self.assertEqual(tips[1], ("circle", "StepA", "x: 2\ny: 5", "#2563eb"))
        self.assertEqual(tips[2], ("circle", "StepA", "x: 3\ny: 7.13", "#2563eb"))
        self.assertIn('fill-opacity="0" stroke="none"', p.toSvg())

    def test_scatter_and_legend_swatch_excludes_tooltips(self):
        p = Plot(300, 400, x_range=(0, 5), y_range=(0, 5))
        p.addScatterPlot([1, 3], [2, 4], marker_type="cross", color="teal", label="pts")
        p.addLegend()
        tips = _tips(p.toSvg())
        # Legend draws a 3rd cross with on_canvas=False, which must NOT receive a tooltip.
        self.assertEqual(len(tips), 2)
        self.assertEqual(tips[0], ("use", "pts", "x: 1\ny: 2", "teal"))
        self.assertEqual(tips[1], ("use", "pts", "x: 3\ny: 4", "teal"))

    def test_bar_horizontal_bar_and_custom_tick_labels(self):
        p = Plot(300, 500, x_range=(-0.5, 2.5), y_range=(0, 20))
        p.addTicksX([(0, "Q1"), (1, "Q2"), (2, "Q3")])
        p.addBarPlot([0, 1, 2], [10, 15, 12], _y=[0, 5, 0], label="Sales", color="coral")
        tips = _tips(p.toSvg())
        self.assertEqual(len(tips), 3)
        self.assertEqual(tips[0], ("rect", "Sales", "x: Q1\ny: 10", "coral"))
        self.assertEqual(tips[1], ("rect", "Sales", "x: Q2\ny: 15\nbase: 5", "coral"))

        hp = Plot(240, 400, x_range=(0, 10), y_range=(0, 2))
        hp.addHorizontalBar(1, 8, 18, x_start=2, bar_color="seagreen")
        htips = _tips(hp.toSvg())
        self.assertEqual(htips, [("rect", None, "y: 1\nx: 2 \u2013 8", "seagreen")])

    def test_boxplot_and_gantt_tooltips(self):
        bp = Plot(320, 500, x_range=(0, 3), y_range=(0, 25))
        bp.addBoxPlot(
            [[2, 4, 5, 6, 7, 8, 22]],
            positions=[1],
            show_means=True,
            show_outliers=True,
            labels=["v1.0"],
            label="Latency",
        )
        btips = _tips(bp.toSvg())
        headers = [h for _, h, _, _ in btips]
        self.assertIn("Latency \u00b7 v1.0", headers)
        self.assertIn("v1.0 (mean)", headers)
        self.assertIn("v1.0 (outlier)", headers)
        outlier_tip = next(t for _, h, t, _ in btips if h == "v1.0 (outlier)")
        self.assertEqual(outlier_tip, "x: v1.0\ny: 22")

        gp = Plot(300, 600, x_range=(0, 12), y_range=(0, 2))
        gp.addGantt([
            {"task": "Build", "start": 2, "end": 7, "progress": 0.6, "text": "60%"},
            {"task": "Ship", "start": 10, "end": 10},
        ])
        gtips = _tips(gp.toSvg())
        build_tips = [t for _, h, t, _ in gtips if h == "Build"]
        self.assertTrue(build_tips)
        self.assertIn("range: 2 \u2013 7", build_tips[0])
        self.assertIn("duration: 5", build_tips[0])
        self.assertIn("progress: 60%", build_tips[0])
        ship_tip = next(t for _, h, t, _ in gtips if h == "Ship")
        self.assertEqual(ship_tip, "milestone: 10")

    def test_error_bars_reference_lines_and_fill_between(self):
        p = Plot(300, 400, x_range=(0, 5), y_range=(0, 10))
        p.addFillBetween([1, 4], [2, 3], [5, 7], label="CI Band")
        p.addFillBetween([1, 4], [0, 0], [1, 1])  # unlabeled band stays quiet by default
        p.addErrorBars([2], [5], yerr=0.5, xerr=([0.1], [0.2]))
        p.addHLine(4, label="Target")
        p.addVLine(3, label="Cutoff")
        tips = _tips(p.toSvg())
        polygons = [t for tag, h, t, _ in tips if tag == "polygon"]
        self.assertEqual(polygons, ["y: 2 \u2013 7"])
        self.assertTrue(any("y: 5 \u00b1 0.5" in t and "x: 2 (-0.1, +0.2)" in t for _, _, t, _ in tips))
        self.assertIn(("line", "Target", "y: 4", "black"), tips)
        self.assertIn(("line", "Cutoff", "x: 3", "black"), tips)

    def test_custom_format_sequence_callable_and_disable(self):
        p = Plot(300, 400, x_range=(0, 4), y_range=(0, 10))
        p.addPlot([1, 2], [3.456, 7.891], label="S", tooltip="{label} @ {x}: {y:.1f} ms")
        p.addScatterPlot([1, 2], [1, 2], tooltip=["first\npoint", None])
        p.addBarPlot([1, 2], [4, 6], tooltip=lambda x, y: f"({int(x)} -> {int(y)})")
        p.addPlot([1, 2], [8, 9], tooltip=False)
        tips = [t for _, _, t, _ in _tips(p.toSvg())]
        self.assertEqual(tips, [
            "S @ 1: 3.5 ms",
            "S @ 2: 7.9 ms",
            "first\npoint",
            "(1 -> 4)",
            "(2 -> 6)",
        ])

        off = Plot(200, 300, tooltips=False)
        off.addPlot([0, 1], [0, 1])
        off.addScatterPlot([0.5], [0.5])
        off.addBarPlot([0.5], [0.5])
        self.assertEqual(_tips(off.toSvg()), [])

        fig = Figure(300, 600, rows=1, cols=2, tooltips=False)
        ax_off = fig.subplot(0, 0)
        ax_on = fig.subplot(0, 1, tooltips=True)
        ax_off.addScatterPlot([0.5], [0.5])
        ax_on.addScatterPlot([0.5], [0.5])
        self.assertEqual(len(_tips(fig.toSvg())), 1)


class ReportAndPresentationTooltipTests(unittest.TestCase):
    def test_dataframe_plots_default_and_custom_tooltips(self):
        data = {
            "k": ["a", "a", "a"],
            "month": [dt.date(2026, 1, 1), dt.date(2026, 2, 1), dt.date(2026, 3, 1)],
            "rev": [1200.5, None, 1500.0],
            "cost": [800.0, 850.0, 900.0],
            "note": ["Launch", "Gap", "Peak & <tag>"],
        }
        # Multi-series grouped bars keep unshifted date labels
        bars = DataFramePlots(data, keys="k", x="month", y=["rev", "cost"], kind="bar")
        btips = _tips(bars.panels()[0].canvas.toSvg())
        self.assertEqual(len(btips), 5)  # 2 rev + 3 cost
        self.assertEqual(btips[0][:3], ("rect", "rev", "month: 2026-01-01\nrev: 1200.5"))

        # line+markers avoids duplicate hidden circles under visible scatter circles
        lm = DataFramePlots(data, keys="k", x="month", y="cost", kind="line+markers")
        lmtips = _tips(lm.panels()[0].canvas.toSvg())
        self.assertEqual(len(lmtips), 3)
        self.assertNotIn("sf-hit", lm.panels()[0].canvas.toSvg())

        # Extra hover columns
        extra = DataFramePlots(data, keys="k", x="month", y="cost", tooltips=["note"])
        etips = _tips(extra.panels()[0].canvas.toSvg())
        self.assertEqual(etips[2][2], "month: 2026-03-01\ncost: 900\nnote: Peak & <tag>")

        # Format template using both built-in variables and unplotted table columns
        fmt = DataFramePlots(data, keys="k", x="month", y="cost", tooltips="{x_label}: ${y:,.2f} [{note}]")
        ftips = _tips(fmt.panels()[0].canvas.toSvg())
        self.assertEqual(ftips[0][2], "2026-01-01: $800.00 [Launch]")

        # Callable (2-arg row, series)
        fn = DataFramePlots(data, keys="k", x="month", y=["rev", "cost"],
                            tooltips=lambda row, s: f"{s.upper()}={row[s]} ({row['note']})")
        ctips = _tips(fn.panels()[0].canvas.toSvg())
        self.assertIn("COST=800.0 (Launch)", [t for _, _, t, _ in ctips])

        # Disabled tooltips
        none_df = DataFramePlots(data, keys="k", x="month", y="cost", tooltips=False)
        self.assertEqual(_tips(none_df.panels()[0].canvas.toSvg()), [])

        with self.assertRaises(KeyError):
            DataFramePlots(data, keys="k", x="month", y="cost", tooltips=["missing_col"])
        with self.assertRaises(KeyError):
            DataFramePlots(data, keys="k", x="month", y="cost", tooltips="{missing_col}")

    def test_html_report_and_presentation_embed_tooltip_runtime_safely(self):
        evil = {
            "k": ["a", "a"],
            "x": [1, 2],
            "y": [10, 20],
            "note": ["</script><img src=x onerror=alert(1)>", "ok"],
        }
        report = HtmlReport("Tips").addTab(DataFramePlots(evil, keys="k", x="x", y="y", tooltips=["note"]))
        r_html = report.toHtml(compress=False)
        self.assertIn(".sf-tooltip", r_html)
        self.assertIn("data-sf-tip", r_html)
        self.assertEqual(r_html.count("</script>"), 2)

        deck = Presentation("Deck Tips", theme="ocean")
        s = deck.addSlide("Chart")
        ax = s.subplot(x_range=(0, 3), y_range=(0, 10))
        ax.addPlot([1, 2], [4, 8], label="trend", tooltip="</script>{y}")
        d_html = deck.toHtml(compress=False)
        self.assertIn(".sf-tooltip", d_html)
        self.assertEqual(d_html.count("</script>"), 2)
        match = re.search(r'<script id="sf-data" type="application/json">(.*?)</script>', d_html, re.S)
        payload = json.loads(match.group(1))
        self.assertTrue(payload["tooltips"])
        self.assertEqual(len(_tips(payload["slides"][0]["s"])), 2)

        deck_off = Presentation("No Tips", tooltips=False)
        s_off = deck_off.addSlide("Chart")
        s_off.subplot().addScatterPlot([0.5], [0.5])
        d_off_html = deck_off.toHtml(compress=False)
        payload_off = json.loads(re.search(r'<script id="sf-data" type="application/json">(.*?)</script>', d_off_html, re.S).group(1))
        self.assertFalse(payload_off["tooltips"])
        self.assertEqual(_tips(payload_off["slides"][0]["s"]), [])

    def test_plot_scopes_series_grouping_lightbox_and_png_controls(self):
        # Multi-series Plot tags distinct data-sf-s IDs, data-sf-xy coords, and plot scope bounds
        p = Plot(320, 480, x_range=(0, 4), y_range=(0, 10))
        p.addFillBetween([0, 4], [1, 3], [2, 6], label="band")
        p.addPlot([0, 2, 4], [1, 5, 9], label="s1")
        p.addPlot([0, 2, 4], [2, 4, 8], label="s2")
        root = ET.fromstring(p.toSvg())
        scopes = [el for el in root.iter() if el.attrib.get("class") == "sf-plot-scope"]
        self.assertEqual(len(scopes), 1)
        self.assertIn("data-sf-box", scopes[0].attrib)
        self.assertEqual(scopes[0].attrib.get("data-sf-panel"), "0,0,480.00,320.00")

        bands = [el for el in root.iter() if "sf-band" in el.attrib.get("class", "")]
        self.assertEqual(len(bands), 1)
        self.assertEqual(bands[0].attrib["data-sf-s"], "0")

        hits = [el for el in root.iter() if el.attrib.get("class") == "sf-hit"]
        self.assertEqual(len(hits), 6)
        self.assertEqual([h.attrib["data-sf-s"] for h in hits], ["1", "1", "1", "2", "2", "2"])
        self.assertTrue(all("," in h.attrib.get("data-sf-xy", "") for h in hits))

        # Segmented DataFramePlots line (with missing value gap) keeps one shared series ID across segments
        gapped = {"k": ["a"] * 5, "x": [0, 1, 2, 3, 4], "y1": [1, 2, None, 4, 5], "y2": [5, 4, 3, 2, 1]}
        panel_svg = DataFramePlots(gapped, keys="k", x="x", y=["y1", "y2"], kind="line").panels()[0].canvas.toSvg()
        g_root = ET.fromstring(panel_svg)
        g_hits = [el for el in g_root.iter() if el.attrib.get("class") == "sf-hit"]
        self.assertEqual([h.attrib["data-sf-s"] for h in g_hits], ["0", "0", "0", "0", "1", "1", "1", "1", "1"])

        # line+markers tags visible markers with sf-lpt so they participate in vertical crosshair snapping
        lm_svg = DataFramePlots(gapped, keys="k", x="x", y=["y1", "y2"], kind="line+markers").panels()[0].canvas.toSvg()
        lm_root = ET.fromstring(lm_svg)
        lpts = [el for el in lm_root.iter() if "sf-lpt" in el.attrib.get("class", "")]
        self.assertEqual(len(lpts), 9)

        # HTML pages include Lightbox pan/zoom, crosshair, and Copy/Download PNG controls
        rep_html = HtmlReport("Interactive").addTab(DataFramePlots(gapped, keys="k", x="x", y=["y1", "y2"])).toHtml()
        for token in (".sf-lightbox", "copyPng", "downloadPng", "openLightbox", "sf-xhair"):
            self.assertIn(token, rep_html)

        deck = Presentation("Interactive Deck")
        s = deck.addSlide("Two Subplots", rows=1, cols=2)
        s.subplot(0, 0).addPlot([0, 1], [0, 1])
        s.subplot(0, 1).addPlot([0, 1], [1, 0])
        deck_html = deck.toHtml()
        for token in ('id="sf-zoom-btn"', 'id="sf-cppng-btn"', 'id="sf-dlpng-btn"', ".sf-lightbox"):
            self.assertIn(token, deck_html)

    def test_interactive_legend_tags_match_series_elements(self):
        p = Plot(320, 500, x_range=(0, 4), y_range=(0, 10))
        p.addPlot([0, 2, 4], [1, 4, 8], label="LineA")       # sid 0
        p.addScatterPlot([1, 3], [3, 6], label="PtsB")       # sid 1
        p.addBarPlot([0.5, 2.5], [2, 5], label="BarC")       # sid 2
        p.addHLine(5, label="RefD")                          # sid 3
        p.addLegend(anchor="NW")
        root = ET.fromstring(p.toSvg())

        # addLegend sorts by type: bar ('BarC'=2), plot ('LineA'=0, 'RefD'=3), scatter ('PtsB'=1)
        leg_hits = [el for el in root.iter() if el.attrib.get("class") == "sf-leg-hit"]
        self.assertEqual([el.attrib["data-sf-leg"] for el in leg_hits], ["2", "0", "3", "1"])

        leg_txts = [el for el in root.iter() if "data-sf-leg-txt" in el.attrib]
        self.assertEqual([el.attrib["data-sf-leg-txt"] for el in leg_txts], ["2", "0", "3", "1"])

        leg_sws = [el for el in root.iter() if "data-sf-leg-sw" in el.attrib]
        self.assertEqual([el.attrib["data-sf-leg-sw"] for el in leg_sws], ["2", "0", "3", "1"])

        # Every series stroke/bar/marker carries data-sf-s so legend toggling hides both stroke and tooltips
        paths_s0 = [el for el in root.iter() if el.tag.endswith("path") and el.attrib.get("data-sf-s") == "0"]
        self.assertEqual(len(paths_s0), 1)
        rects_s2 = [el for el in root.iter() if el.tag.endswith("rect") and el.attrib.get("data-sf-s") == "2"]
        self.assertEqual(len(rects_s2), 2)
        lines_s3 = [el for el in root.iter() if el.tag.endswith("line") and el.attrib.get("data-sf-s") == "3"]
        self.assertEqual(len(lines_s3), 1)

        # Single-item legend tags the <text> element cleanly too
        p1 = Plot(200, 300)
        p1.addPlot([0, 1], [0, 1], label="Only")
        p1.addLegend()
        r1 = ET.fromstring(p1.toSvg())
        self.assertEqual([el.attrib["data-sf-leg"] for el in r1.iter() if el.attrib.get("class") == "sf-leg-hit"], ["0"])
        self.assertEqual([el.attrib["data-sf-leg-txt"] for el in r1.iter() if "data-sf-leg-txt" in el.attrib], ["0"])

    def test_flow_tooltips_are_off_by_default_and_opt_in(self):
        f = Flow(260, 520, style=FlowStyle.theme("ocean"))
        # Default nodes & edges have zero tooltip markup
        f.addNode("a", 80, 130, ("rectangle", 50, 110, 8), label="Ingest")
        f.addNode("b", 260, 130, ("diamond", "auto", "auto"), label=["Check", "Schema"],
                  tooltip="Validates required columns\nLatency: < 0.4 ms")
        f.addNode("c", 440, 130, ("stadium", "auto", "auto"), label="Publish",
                  tooltip=("Output Sink", "Writes Parquet + Delta log"))
        f.addEdge("a", "b", directed=True)  # off by default
        f.addEdge("b", "c", label="valid", curvature=30, directed=True, tooltip="99.8% of records")
        f.addSelfEdge("b", label="retry", directed=True, tooltip=(None, "Max 3 retries"))
        pts = f.addElbowEdge("a", "c", from_port="S", to_port="S", stub=35, tooltip="Fallback bypass")
        self.assertGreaterEqual(len(pts), 4)

        tips = _tips(f.toSvg())
        # Exactly 5 opt-in tooltips: nodes b & c, plus 3 tooltipped edges (node a and edge a->b have none)
        self.assertEqual(len(tips), 5)
        self.assertEqual(tips[0], ("g", "Check Schema", "Validates required columns\nLatency: < 0.4 ms", "#2563eb"))
        self.assertEqual(tips[1], ("g", "Output Sink", "Writes Parquet + Delta log", "#2563eb"))
        self.assertEqual(tips[2], ("g", "valid", "99.8% of records", "#0f766e"))
        self.assertEqual(tips[3], ("g", None, "Max 3 retries", "#0f766e"))
        self.assertEqual(tips[4], ("g", None, "Fallback bypass", "#0f766e"))

    def test_presenter_notes_clean_stage_and_laser_pointer(self):
        deck = Presentation("Live Talk", subtitle="Demo")
        s1 = deck.addTitleSlide(meta="Speaker", notes=["Welcome everyone.", "Mention single-file architecture."])
        self.assertEqual(s1.notes, "Welcome everyone.\n\nMention single-file architecture.")

        s2 = deck.addSlide("Results", notes="Initial note.")
        s2.addNotes("Follow-up talking point & </script> safety.")
        self.assertEqual(s2.notes, "Initial note.\n\nFollow-up talking point & </script> safety.")
        s2.addTextBox("Audience content only")

        # Replacing notes with append=False
        s3 = Slide(title="Prebuilt")
        s3.addNotes("Draft")
        s3.addNotes("Final note", append=False)
        self.assertEqual(s3.notes, "Final note")
        deck.addSlide(canvas=s3, notes="Extra point")
        self.assertEqual(s3.notes, "Final note\n\nExtra point")

        s4 = deck.addSlide("No Notes")
        s4.addBullets(["Clean slide"])

        # Speaker notes must NEVER appear in SVG or multipage SVG/PDF exports
        self.assertNotIn("Welcome everyone", s1.toSvg())
        self.assertNotIn("Initial note", s2.toSvg())
        self.assertNotIn("Initial note", deck.toMultipageSvg())

        html = deck.toHtml(compress=False)
        self.assertEqual(html.count("</script>"), 2)
        for token in ("openPresenter", "sf-laser", "sf-clean", "sf-help", "PRESENTER_CSS"):
            self.assertIn(token, html)

        payload = json.loads(re.search(r'<script id="sf-data" type="application/json">(.*?)</script>', html, re.S).group(1))
        self.assertEqual(payload["slides"][0]["n"], "Welcome everyone.\n\nMention single-file architecture.")
        self.assertIn("Follow-up talking point", payload["slides"][1]["n"])
        self.assertEqual(payload["slides"][2]["n"], "Final note\n\nExtra point")
        self.assertNotIn("n", payload["slides"][3])

    def test_tooltip_wrapping_and_compound_colon_parsing_rules(self):
        p = Plot(260, 440, x_range=(0, 10), y_range=(85, 100))
        p.addPlot(
            [2, 8],
            [92.1, 97.23],
            color="#1e293b",
            marker="circle",
            label="DDLT: XGB Quantile (Round)",
            tooltip=[
                "DDLT: XGB Quantile (Round) (q=0.90): Fill=92.10%, On-Hand=7.12u, Lost=24,110",
                "DDLT: XGB Quantile (Round) (q=0.95): Fill=97.23%, On-Hand=9.54u, Lost=14,014",
            ],
        )
        rep = HtmlReport("Tooltip Layout")
        rep.addFigure(p)
        html = rep.toHtml(compress=False)

        # Ensure word-break: normal + non-shrinking keys + wider max-width + compound ": " splitter are present:
        self.assertIn("word-break: normal; overflow-wrap: break-word;", html)
        self.assertIn("max-width: min(440px, calc(100vw - 24px))", html)
        self.assertIn(".sf-tip-k { color: #cbd5e1; flex-shrink: 0; white-space: nowrap; }", html)
        self.assertIn("function splitTipKeyVal(line)", html)
        self.assertIn("sf-tip-inline", html)


if __name__ == "__main__":
    unittest.main()
