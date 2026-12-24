"""Tests for outside legends, hue/style DataFramePlots, stacked series, reference lines, formatters, auto-margins, and HtmlReport KPI cards."""

from __future__ import annotations

import datetime as dt
import json
import re
import unittest
import warnings
import xml.etree.ElementTree as ET

from svgflow import DataFramePlots, Figure, HtmlReport, Plot, PlotStyle, Presentation, Slide, SlideStyle


def _extract_payload(html_doc: str) -> dict:
    match = re.search(r'<script id="sf-data" type="application/json">(.*?)</script>', html_doc, re.S)
    assert match is not None
    return json.loads(match.group(1))


class OutsideLegendAndRecalculationTests(unittest.TestCase):
    """Test outside 'right', 'bottom', and 'top' legends and automatic dimension recalculation."""

    def test_plot_outside_right_bottom_top_recalculate_dimensions_and_keep_mapping_invariant(self) -> None:
        # Inside legend leaves dimensions unchanged.
        p_in = Plot(360, 560, x_range=(0, 10), y_range=(0, 100), background="white")
        p_in.easyAxes(directed=False, grid=True)
        for i in range(8):
            p_in.addPlot([0, 5, 10], [10 + i * 5, 45 + i * 4, 80 + i * 2], marker="circle", label=f"Policy Variant {i + 1}")
        p_in.addAxisLabels("Avg. On-Hand", "Fill Rate (%)")
        p_in.addTitle("Frontier")
        pt_before = p_in.mapToCanvas(5.0, 50.0)
        p_in.addLegend(anchor="auto")
        self.assertEqual((p_in.height, p_in.width), (360, 560))
        self.assertEqual(p_in.mapToCanvas(5.0, 50.0), pt_before)

        # Right-hand side panel widens canvas while keeping plot-area coordinates and data-sf-box invariant.
        p_right = Plot(360, 560, x_range=(0, 10), y_range=(0, 100), background="white")
        p_right.easyAxes(directed=False, grid=True)
        for i in range(19):
            p_right.addPlot(
                [0, 5, 10],
                [5 + i * 2, 35 + i * 2, 60 + i * 2],
                dashed=(i < 10),
                marker=("square" if i < 10 else "circle"),
                label=f"DDLT: Model Family {i + 1} (Round)",
            )
        p_right.addAxisLabels("Avg. On-Hand", "Fill Rate (%)")
        p_right.addTitle("19-Series Frontier")
        mapped_pre = p_right.mapToCanvas(5.0, 50.0)
        box_right_pre = p_right.width - p_right.m_x
        p_right.addLegend(anchor="right")
        self.assertGreater(p_right.width, 560 + 120)
        self.assertAlmostEqual(p_right.width - p_right.m_x, box_right_pre, places=4)
        self.assertAlmostEqual(p_right.mapToCanvas(5.0, 50.0)[0], mapped_pre[0], places=4)
        self.assertAlmostEqual(p_right.mapToCanvas(5.0, 50.0)[1], mapped_pre[1], places=4)
        svg_r = p_right.toSvg()
        root_r = ET.fromstring(svg_r)
        self.assertEqual(float(root_r.attrib["width"]), p_right.width)
        self.assertEqual(len([el for el in root_r.iter() if el.attrib.get("class") == "sf-leg-hit"]), 19)

        # Bottom panel auto-wraps into multiple columns and deepens height.
        p_bot = Plot(360, 620, x_range=(0, 10), y_range=(0, 100), background="white")
        p_bot.easyAxes(directed=False, grid=True)
        for i in range(9):
            p_bot.addPlot([0, 10], [i * 8, 20 + i * 8], label=f"Series {i + 1}")
        p_bot.addAxisLabels("X Axis", "Y Axis")
        p_bot.addLegend(anchor="bottom")
        self.assertGreater(p_bot.height, 360 + 40)
        self.assertEqual(p_bot.width, 620)
        root_b = ET.fromstring(p_bot.toSvg())
        self.assertEqual(float(root_b.attrib["height"]), p_bot.height)
        self.assertEqual(len([el for el in root_b.iter() if el.attrib.get("class") == "sf-leg-hit"]), 9)

        # Top panel expands height and shifts plot scope cleanly below title + legend.
        p_top = Plot(340, 600, x_range=(0, 10), y_range=(0, 100), background="white")
        p_top.easyAxes(directed=False, grid=True)
        for i in range(4):
            p_top.addPlot([0, 10], [10 * i, 50 + 10 * i], label=f"Model {i + 1}")
        p_top.addTitle("Header Title")
        p_top.addLegend(anchor="top")
        self.assertGreater(p_top.height, 340 + 20)
        root_t = ET.fromstring(p_top.toSvg())
        self.assertEqual(float(root_t.attrib["height"]), p_top.height)

    def test_figure_shared_outside_legend_deduplicates_and_wires_cross_subplot_toggling(self) -> None:
        fig = Figure(380, 860, rows=1, cols=2, title="Category Frontier · Bimodal Disrupted · FOODS", background="white")
        ax0 = fig.subplot(0, 0, x_range=(5, 22.5), y_range=(0.86, 1.0), caption="Fill Rate vs. Stock")
        ax1 = fig.subplot(0, 1, x_range=(5, 22.5), y_range=(0.94, 1.0), caption="Cycle Service Level vs. Stock")
        for ax in (ax0, ax1):
            ax.easyAxes(directed=False, grid=True, yformat="{:.0%}")
            for i in range(12):
                ax.addPlot(
                    [7 + i * 0.2, 12 + i * 0.2, 19 + i * 0.1],
                    [0.90 + i * 0.004, 0.96 + i * 0.002, 0.985 + i * 0.001],
                    dashed=(i < 6),
                    marker=("square" if i < 6 else "circle"),
                    label=f"Policy {i + 1}",
                )
            ax.addAxisLabels("Avg. On-Hand Inventory", "Service Level")

        fig.addLegend(anchor="right", title="Policies")
        self.assertGreater(fig.width, 860 + 80)
        svg = fig.toSvg()
        root = ET.fromstring(svg)
        self.assertEqual(float(root.attrib["width"]), fig.width)
        # 24 subplot series deduplicated into 12 shared figure legend hit targets.
        fleg_hits = [el for el in root.iter() if "data-sf-fleg" in el.attrib]
        self.assertEqual(len(fleg_hits), 12)
        # Both subplots' series elements carry data-sf-fs="0" .. "11".
        fs0_paths = [el for el in root.iter() if el.tag.endswith("path") and el.attrib.get("data-sf-fs") == "0"]
        self.assertEqual(len(fs0_paths), 2)

        # Bottom shared legend on Figure also recalculates height cleanly.
        fig_b = Figure(360, 820, rows=1, cols=2, background="white")
        for c in range(2):
            ax = fig_b.subplot(0, c, x_range=(0, 5), y_range=(0, 10))
            ax.easyAxes(directed=False)
            for i in range(6):
                ax.addPlot([0, 5], [i, i + 3], label=f"Method {i + 1}")
        fig_b.addLegend(anchor="bottom")
        self.assertGreater(fig_b.height, 360 + 25)
        ET.fromstring(fig_b.toSvg())

    def test_subplot_outside_legend_recalculates_parent_figure_and_fits_slides(self) -> None:
        fig = Figure(360, 800, rows=1, cols=2, background="white")
        ax0 = fig.subplot(0, 0, caption="Left panel")
        ax1 = fig.subplot(0, 1, caption="Right panel")
        orig_col1_x = fig._slots[1].x
        ax0.addPlot([0, 1], [0.2, 0.8], label="Long Left Legend Entry")
        ax0.addLegend(anchor="right")
        ax1.addPlot([0, 1], [0.3, 0.9], label="Long Right Legend Entry")
        ax1.addLegend(anchor="right")
        # Immediate recalculation shifts col 1 right and expands Figure.width before toSvg()!
        self.assertGreater(fig._slots[1].x, orig_col1_x + 80)
        self.assertGreater(fig.width, 800 + 160)
        ET.fromstring(fig.toSvg())

        # Presentation slides keep fixed 1280x720 dimensions while scaling expanded subplots to fit.
        deck = Presentation("Fixed Aspect")
        s = deck.addSlide("Chart")
        sax = s.subplot(0, 0)
        sax.addPlot([0, 1], [0, 1], label="External Legend On Slide")
        sax.addLegend(anchor="right")
        self.assertEqual((s.height, s.width), (720, 1280))
        ET.fromstring(s.toSvg())


class DataFramePlotsHueStackRefFormatTests(unittest.TestCase):
    """Test hue/series/style grouping, stacked bars/areas, reference lines, xformat/yformat, and labels."""

    def test_long_form_hue_and_style_without_shared_x(self) -> None:
        # Pareto frontier: every policy has distinct x values; hierarchical style family + crossed style.
        rows = [
            {"cat": "FOODS", "policy": "kings_round", "family": "baseline", "stock": 9.8, "fill": 0.881},
            {"cat": "FOODS", "policy": "kings_round", "family": "baseline", "stock": 14.2, "fill": 0.934},
            {"cat": "FOODS", "policy": "ddlt_catboost", "family": "ddlt", "stock": 7.1, "fill": 0.912},
            {"cat": "FOODS", "policy": "ddlt_catboost", "family": "ddlt", "stock": 11.4, "fill": 0.968},
            {"cat": "FOODS", "policy": "ddlt_catboost", "family": "ddlt", "stock": 18.6, "fill": 0.991},
            # Second panel only has ddlt_catboost -> must keep the exact same color as in FOODS!
            {"cat": "HOBBIES", "policy": "ddlt_catboost", "family": "ddlt", "stock": 6.5, "fill": 0.905},
            {"cat": "HOBBIES", "policy": "ddlt_catboost", "family": "ddlt", "stock": 13.0, "fill": 0.972},
        ]
        name_map = {
            "cat": "Category",
            "FOODS": "Foods Division",
            "HOBBIES": "Hobbies Division",
            "stock": "Avg. On-Hand Inventory",
            "fill": "Fill Rate",
            "kings_round": "King's Formula (Round)",
            "ddlt_catboost": "DDLT: CatBoost",
        }
        dp = DataFramePlots(
            rows,
            keys="cat",
            x="stock",
            y="fill",
            hue="policy",
            style="family",
            kind="line+markers",
            theme="ocean",
            yformat="{:.1%}",
            labels=name_map,
            legend="right",
        )
        panels = dp.panels()
        self.assertEqual(len(panels), 2)
        self.assertEqual(panels[0].labels, ("Foods Division",))
        p_foods, p_hobbies = panels[0].canvas, panels[1].canvas
        self.assertGreater(p_foods.width, 640)
        # Global palette consistency across panels even when kings_round is absent in HOBBIES.
        foods_colors = dict((lbl, info["color"]) for lbl, info in p_foods.legend_items)
        hobbies_colors = dict((lbl, info["color"]) for lbl, info in p_hobbies.legend_items)
        self.assertEqual(foods_colors["DDLT: CatBoost"], hobbies_colors["DDLT: CatBoost"])
        self.assertNotEqual(foods_colors["King's Formula (Round)"], foods_colors["DDLT: CatBoost"])

        svg_f = p_foods.toSvg()
        self.assertIn("Avg. On-Hand Inventory", svg_f)
        self.assertIn("Fill Rate", svg_f)
        self.assertIn("King's Formula (Round)", svg_f)
        self.assertIn("88.1%", svg_f)

        # HtmlReport reflects expanded plotWidth and mapped keyLabels.
        rep_html = HtmlReport("Frontier").addTab(dp, name="Pareto").toHtml(compress=False)
        payload = _extract_payload(rep_html)
        self.assertGreater(payload["tabs"][0]["plotWidth"], 640)
        self.assertEqual(payload["tabs"][0]["keyLabels"], ["Category"])

        # Crossed hue + style factors combine labels automatically ("Model (Rounding)").
        crossed = [
            {"m": "xgb", "r": "ceil", "x": 1.0, "y": 0.9},
            {"m": "xgb", "r": " ceil", "x": 2.0, "y": 0.95},
            {"m": "xgb", "r": "round", "x": 1.2, "y": 0.89},
            {"m": "xgb", "r": "round", "x": 2.2, "y": 0.94},
        ]
        crossed[1]["r"] = "ceil"
        dp_c = DataFramePlots(crossed, x="x", y="y", series="m", style_col="r", label_map={"xgb": "XGBoost", "ceil": "Ceil", "round": "Round"})
        c_plot = dp_c.panels()[0].canvas
        leg_names = [lbl for lbl, _ in c_plot.legend_items]
        self.assertEqual(leg_names, ["XGBoost (Ceil)", "XGBoost (Round)"])

    def test_stacked_bars_stacked_area_and_reference_lines(self) -> None:
        cost_df = {
            "regime": ["Steady"] * 3,
            "policy": ["King's", "Fcst+King's", "DDLT"],
            "holding": [120000, 105000, 92000],
            "shortage": [95000, 82000, 68000],
            "rebate": [-15000, -12000, -18000],
        }
        dp_bar = DataFramePlots(
            cost_df,
            keys="regime",
            x="policy",
            y=["holding", "shortage", "rebate"],
            kind="bar",
            stacked=True,
            yformat="${:,.0f}",
            hline=(180000, "Budget Cap", "#dc2626"),
        )
        bar_plot = dp_bar.panels()[0].canvas
        # Cumulative positive sum on King's is 120k + 95k = 215k, negative is -15k.
        self.assertGreaterEqual(bar_plot.y_, 215000)
        self.assertLessEqual(bar_plot._y, -15000)
        svg_bar = bar_plot.toSvg()
        self.assertIn("$200,000", svg_bar)
        self.assertIn("Budget Cap", svg_bar)
        ET.fromstring(svg_bar)

        # Stacked area (kind="line" and kind="step") + vline.
        area_df = {
            "x": [1, 2, 3, 4],
            "a": [10.0, 15.0, 12.0, 18.0],
            "b": [5.0, 8.0, 11.0, 9.0],
        }
        for knd in ("line", "line+markers", "step"):
            dp_area = DataFramePlots(area_df, x="x", y=["a", "b"], kind=knd, stacked=True, vline=(2.5, "Split"))
            ap = dp_area.panels()[0].canvas
            self.assertGreaterEqual(ap.y_, 27.0)
            svg_a = ap.toSvg()
            self.assertIn("<polygon ", svg_a)
            self.assertIn("Split", svg_a)
            ET.fromstring(svg_a)

        # Calibration plot with diagonal=True (y = x) and PIT histogram with hline=1.0.
        cal_df = {"nominal": [0.1, 0.5, 0.9], "empirical": [0.12, 0.48, 0.89]}
        cal_plot = DataFramePlots(
            cal_df,
            x="nominal",
            y="empirical",
            kind="line+markers",
            x_range=(0, 1),
            y_range=(0, 1),
            diagonal=True,
            xformat="{:.0%}",
            yformat="{:.0%}",
        ).panels()[0].canvas
        cal_svg = cal_plot.toSvg()
        self.assertIn('data-sf-tip="y = x"', cal_svg)
        self.assertIn("100%", cal_svg)

        with self.assertRaises(ValueError):
            DataFramePlots(area_df, x="x", y=["a", "b"], kind="scatter", stacked=True)
        with self.assertRaises(ValueError):
            DataFramePlots(area_df, x="x", y="a", y_start=0.0, kind="bar", stacked=True)


class AutoMarginFormatAndKpiTests(unittest.TestCase):
    """Test auto-margin expansion on manual/rotated ticks, empty axis labels, easyAxes formatters, and addKpis."""

    def test_manual_rotated_ticks_and_wide_yticks_auto_expand_margins_without_warnings(self) -> None:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            p = Plot(380, 680, x_range=(0, 3), y_range=(0, 500), background="white")
            orig_Ox, orig_Oy = p.O_x, p.O_y
            p.addAxes(thickness=1.5, directed=False)
            p.addTicksX(
                [
                    (0, "Bimodal Disrupted Supply Regime"),
                    (1, "Seasonal Peak Demand"),
                    (2, "Intermittent Tail SKUs"),
                    (3, "Steady Replenishment"),
                ],
                rotation=-35,
                grid=False,
            )
            p.addTicksY([(0, "$0K"), (250, "$250K (+8.4 pp)"), (500, "$500K (+15.2 pp)")])
            p.addBarPlot([0, 1, 2, 3], [180, 340, 290, 460], bar_width=40)
            p.addAxisLabels("", "Annual Operating Cost Delta")
            p.addTitle("Regime Cost Comparison")
            svg = p.toSvg()

        self.assertEqual(caught, [], [str(w.message) for w in caught])
        self.assertGreater(p.O_x, orig_Ox + 25)
        self.assertLess(p.O_y, orig_Oy - 25)
        # Empty xlabel="" must not emit an empty <text></text> element.
        root = ET.fromstring(svg)
        empty_texts = [el for el in root.iter() if el.tag.endswith("text") and not (el.text or "").strip() and len(el) == 0]
        self.assertEqual(empty_texts, [])

    def test_plot_easy_axes_formatters_and_abline_clipping(self) -> None:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            p = Plot(360, 620, x_range=(0, 1), y_range=(0, 250000), background="white")
            p.easyAxes(directed=False, grid=True, xformat="{:.0%}", yformat="${:,.0f}")
            p.addPlot([0.25, 0.75], [60000, 195000], label="Cost")
            p.addAxisLabels("Service Tightness", "Operating Cost")
            svg = p.toSvg()

        self.assertEqual(caught, [], [str(w.message) for w in caught])
        self.assertIn("$200,000", svg)
        self.assertIn("100%", svg)
        # Intermediate point tooltip uses xformat and yformat automatically!
        self.assertIn("x: 25%&#10;y: $60,000", svg)

        # addAbLine clips cleanly to non-square ranges.
        p2 = Plot(300, 400, x_range=(0.5, 1.0), y_range=(0.4, 0.9))
        p2.addAbLine(1.0, 0.0, label="Identity")
        (x0_c, y0_c) = p2.mapToCanvas(0.5, 0.5)
        (x1_c, y1_c) = p2.mapToCanvas(0.9, 0.9)
        svg2 = p2.toSvg()
        self.assertIn(f'x1="{x0_c:.2f}" y1="{y0_c:.2f}" x2="{x1_c:.2f}" y2="{y1_c:.2f}"', svg2)

    def test_html_report_add_kpis_tuples_dicts_tones_and_refs(self) -> None:
        report = HtmlReport("OptiStock Benchmark", numbering="section")
        report.addReference("kings", "King (2011). Safety Stock Formulae.")
        report.addSection("Executive Summary")
        report.addKpis(
            [
                ("9,147", "M5 SKUs"),
                ("-4.8%", "Op. Cost vs King's {cite:kings}", "p < 0.001", "positive"),
                ("50 / 140", "Regime Cells Won", "See {ref:tbl:summary}"),
                {"value": "$1.42M", "label": "Annualized Savings", "delta": "Across 10 stores", "tone": "#0f766e"},
            ],
            columns=4,
        )
        report.addTable({"Metric": ["Fill Rate"], "Value": [0.974]}, caption="Summary.", label="tbl:summary")
        html_doc = report.toHtml(compress=False)
        payload = _extract_payload(html_doc)
        kpi_blk = next(b for b in payload["tabs"][0]["blocks"] if b["type"] == "kpis")
        self.assertIn("sf-kpis", kpi_blk["html"])
        self.assertIn("grid-template-columns:repeat(4,minmax(0,1fr))", kpi_blk["html"])
        self.assertIn("9,147", kpi_blk["html"])
        self.assertIn("#16a34a", kpi_blk["html"])
        self.assertIn("#0f766e", kpi_blk["html"])
        self.assertIn("Table 1.1", kpi_blk["html"])
        self.assertIn(">1</a>]", kpi_blk["html"])

        with self.assertRaises(ValueError):
            HtmlReport("Empty KPIs").addKpis([])


def _parse_translate(tf: str) -> tuple[float, float, float]:
    """Return ``(tx, ty, rot_deg)`` from an SVG ``transform`` attribute."""
    tx = ty = rot = 0.0
    m_tr = re.search(r"translate\(\s*([-0-9.]+)[,\s]+([-0-9.]+)\s*\)", tf)
    if m_tr:
        tx, ty = float(m_tr.group(1)), float(m_tr.group(2))
    m_rot = re.search(r"rotate\(\s*([-0-9.]+)\s*\)", tf)
    if m_rot:
        rot = float(m_rot.group(1))
    return tx, ty, rot


def _assert_all_svg_texts_inside_canvas(test_case: unittest.TestCase, svg: str, *, font: str = "default") -> tuple[float, float]:
    """Parse ``svg`` and assert every ``<text>`` block sits inside ``[0, svg_w] x [0, svg_h]``."""
    from svgflow.text_metrics import text_width

    root = ET.fromstring(svg)
    svg_w = float(root.attrib["width"])
    svg_h = float(root.attrib["height"])

    def walk(node: ET.Element, off_x: float, off_y: float) -> None:
        tag = node.tag.rsplit("}", 1)[-1]
        tf = node.attrib.get("transform", "")
        tx, ty, rot = _parse_translate(tf)
        if tag == "g":
            for child in node:
                walk(child, off_x + tx, off_y + ty)
            return
        if tag != "text":
            return
        size = float(node.attrib.get("font-size", "16"))
        anchor = node.attrib.get("text-anchor", "start")
        dom_base = node.attrib.get("dominant-baseline", "auto")
        if "x" in node.attrib and "y" in node.attrib and not tf:
            px = off_x + float(node.attrib["x"])
            py = off_y + float(node.attrib["y"])
        else:
            px = off_x + tx
            py = off_y + ty
        tspans = [c for c in node if c.tag.rsplit("}", 1)[-1] == "tspan"]
        if tspans:
            lines = [(c.text or "") for c in tspans]
        else:
            lines = [node.text or ""]
        if not any(ln.strip() for ln in lines):
            return
        w = max(text_width(ln, size, font) for ln in lines)
        h = size * (1.0 + 1.2 * (len(lines) - 1))
        lx0, lx1 = (0.0, w) if anchor == "start" else ((-w, 0.0) if anchor == "end" else (-0.5 * w, 0.5 * w))
        if dom_base == "hanging":
            ly0, ly1 = 0.0, h
        elif dom_base == "middle":
            ly0, ly1 = -0.5 * h, 0.5 * h
        else:
            ly0, ly1 = -h, 0.0
        rad = re.sub  # unused alias guard
        import math
        th = math.radians(rot)
        ct, st = math.cos(th), math.sin(th)
        xs = [px + lx * ct - ly * st for lx in (lx0, lx1) for ly in (ly0, ly1)]
        ys = [py + lx * st + ly * ct for lx in (lx0, lx1) for ly in (ly0, ly1)]
        label_preview = " / ".join(lines)
        test_case.assertGreaterEqual(min(xs), -0.5, f"Text clipped on left ({min(xs):.2f} < 0): {label_preview!r}")
        test_case.assertLessEqual(max(xs), svg_w + 0.5, f"Text clipped on right ({max(xs):.2f} > {svg_w:.2f}): {label_preview!r}")
        test_case.assertGreaterEqual(min(ys), -0.5, f"Text clipped on top ({min(ys):.2f} < 0): {label_preview!r}")
        test_case.assertLessEqual(max(ys), svg_h + 0.5, f"Text clipped on bottom ({max(ys):.2f} > {svg_h:.2f}): {label_preview!r}")

    for child in root:
        walk(child, 0.0, 0.0)
    return svg_w, svg_h


class AutomaticSpacingAndRotationTests(unittest.TestCase):
    """Test automatic x-tick overlap rotation, order-independent auto-margins, and multi-line label/title fitting."""

    HEATMAP_ROWS = [
        "Short (L=2d)",
        "Concentrated",
        "Right-Skewed",
        "Deterministic Long",
        "Symmetric",
        "Uniform Wide",
        "Bimodal Disrupted",
    ]
    HEATMAP_COLS = [
        "Fcst+King's: Hurdle GLM\n(Round)",
        "Fcst+King's: CatBoost\n(Round)",
        "Fcst+King's: XGB Quantile\n(Round)",
        "DDLT: CatBoost\n(Ceil)",
        "DDLT: CatBoost\n(Round)",
        "Fcst+King's: XGB Router\n(Round)",
        "DDLT: XGB Quantile\n(Round)",
        "DDLT: XGB Quantile\n(Ceil)",
    ]

    def test_heatmap_builtin_and_post_data_ticks_auto_rotate_and_never_clip(self) -> None:
        import numpy as np

        mat = np.linspace(3.8, 13.3, 7 * 8).reshape(7, 8)
        title = "Pareto Iso-Service On-Hand Stock Saving (%) vs. King's Formula (Ceil) at q = 0.95"

        # Case 1: Built-in x_labels / y_labels passed directly to addHeatmap (Tier 1 in-place margin sizing).
        with warnings.catch_warnings(record=True) as caught1:
            warnings.simplefilter("always")
            p1 = Plot(380, 960, x_range=(0, 8), y_range=(0, 7), style=PlotStyle.scaled(13), background="white")
            p1.addHeatmap(
                mat,
                x_labels=self.HEATMAP_COLS,
                y_labels=self.HEATMAP_ROWS,
                cmap="ylgnbu",
                colorbar=True,
                colorbar_label="On-Hand Saving (%)",
                annotate="{:+.1f}%",
                cell_border="white",
                cell_thickness=1.8,
            )
            p1.addTitle(title)
            svg1 = p1.toSvg()

        self.assertEqual(caught1, [], [str(w.message) for w in caught1])
        self.assertLess(p1._last_xtick_rotation, 0.0)  # auto-rotated away from 0 deg overlap!
        _assert_all_svg_texts_inside_canvas(self, svg1)

        # Case 2: Post-data order! addHeatmap called FIRST, then manual addTicksX / addTicksY / addAxisLabels / addTitle AFTER.
        with warnings.catch_warnings(record=True) as caught2:
            warnings.simplefilter("always")
            p2 = Plot(360, 900, x_range=(0, 8), y_range=(0, 7), style=PlotStyle.scaled(13), background="white")
            p2.addHeatmap(
                mat,
                cmap="ylgnbu",
                colorbar=True,
                colorbar_label="On-Hand Saving (%)",
                annotate="{:+.1f}%",
                cell_border="white",
                cell_thickness=1.8,
            )
            p2.addTicksX([(j + 0.5, lbl) for j, lbl in enumerate(self.HEATMAP_COLS)], grid=False)
            p2.addTicksY([(6.5 - i, lbl) for i, lbl in enumerate(self.HEATMAP_ROWS)], grid=False)
            p2.addAxisLabels("Replenishment Policy Variant", "Lead-Time & Demand Regime")
            p2.addTitle(title)
            svg2 = p2.toSvg()

        self.assertEqual(caught2, [], [str(w.message) for w in caught2])
        self.assertLess(p2._last_xtick_rotation, 0.0)
        self.assertGreater(p2._left_shift_x, 20.0)
        _assert_all_svg_texts_inside_canvas(self, svg2)

    def test_xtick_auto_rotation_degrees_scale_with_label_density_and_respect_explicit_override(self) -> None:
        # Non-overlapping short ticks stay at 0 degrees.
        p_flat = Plot(320, 560, x_range=(0, 3), y_range=(0, 10))
        p_flat.addTicksX([(0, "Q1"), (1, "Q2"), (2, "Q3"), (3, "Q4")], grid=False)
        self.assertEqual(p_flat._last_xtick_rotation, 0.0)

        # Moderately wide labels tilt to a shallow angle (-30 deg).
        p_mid = Plot(340, 620, x_range=(0, 5), y_range=(0, 10))
        p_mid.addTicksX([(i, f"Policy Variant Group {i + 1}") for i in range(6)], grid=False)
        self.assertIn(p_mid._last_xtick_rotation, (-30.0, -40.0))
        _assert_all_svg_texts_inside_canvas(self, p_mid.toSvg())

        # Denser 2-line labels on a narrow canvas step steeper (-45 deg for 8 cols, <= -60 deg for 11 cols).
        p_dense8 = Plot(340, 460, x_range=(0, 8), y_range=(0, 10), style=PlotStyle.scaled(13))
        p_dense8.addTicksX([(i + 0.5, f"Long Policy Family {i + 1}\n(Rounded Order)") for i in range(8)], grid=False)
        self.assertLessEqual(p_dense8._last_xtick_rotation, -45.0)
        _assert_all_svg_texts_inside_canvas(self, p_dense8.toSvg())

        p_dense11 = Plot(340, 460, x_range=(0, 11), y_range=(0, 10), style=PlotStyle.scaled(13))
        p_dense11.addTicksX([(i + 0.5, f"Long Policy Family {i + 1}\n(Rounded Order)") for i in range(11)], grid=False)
        self.assertLessEqual(p_dense11._last_xtick_rotation, -60.0)
        _assert_all_svg_texts_inside_canvas(self, p_dense11.toSvg())

        # Explicit rotation=0 is respected verbatim.
        p_zero = Plot(340, 460, x_range=(0, 3), y_range=(0, 10))
        p_zero.addTicksX([(i, f"Very Long Category Label {i}") for i in range(4)], rotation=0, grid=False)
        self.assertEqual(p_zero._last_xtick_rotation, 0.0)

    def test_multiline_axis_labels_overwide_titles_reverse_draw_order_boxplot_and_gantt(self) -> None:
        # Data drawn FIRST, followed by easyAxes + multi-line x/y axis labels + over-wide wrapping title!
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            p = Plot(320, 480, x_range=(0, 10), y_range=(0, 100000), background="white")
            p.addPlot([0, 5, 10], [15000, 62000, 94000], label="Trajectory")
            p.easyAxes(directed=False, grid=True, xformat="Day {:.0f} Window", yformat="${:,.0f}")
            p.addAxisLabels(
                "Cumulative Replenishment Horizon\n(Business Days Since Snapshot)",
                "Total Holding + Shortage Cost\n(Annualized USD Across Stores)",
            )
            p.addTitle(
                "Comprehensive Multi-Store Inventory Cost Trajectory Under Stochastic Lead-Time Convolution And Tail Buffering"
            )
            svg = p.toSvg()

        self.assertEqual(caught, [], [str(w.message) for w in caught])
        _assert_all_svg_texts_inside_canvas(self, svg)

        # Title + multi-line axis labels called BEFORE ticks/data (setup replay order independence).
        with warnings.catch_warnings(record=True) as caught_pre:
            warnings.simplefilter("always")
            p_pre = Plot(340, 520, x_range=(0, 4), y_range=(0, 100), background="white")
            p_pre.addTitle("Two-Line Explicit Title\nSecond Subtitle Row")
            p_pre.addAxisLabels("X Label Line 1\nX Label Line 2", "Y Label Line 1\nY Label Line 2")
            p_pre.addAxes(directed=False)
            p_pre.addTicksY([(0, "Baseline 0%"), (50, "Midpoint 50%"), (100, "Target Ceiling 100%")])
            p_pre.addTicksX([(i, f"Long Benchmark Bucket {i + 1}") for i in range(5)], grid=False)
            p_pre.addPlot([0, 2, 4], [15, 55, 90])
            svg_pre = p_pre.toSvg()

        self.assertEqual(caught_pre, [], [str(w.message) for w in caught_pre])
        _assert_all_svg_texts_inside_canvas(self, svg_pre)

        # BoxPlot with overlapping category labels auto-rotates and fits inside canvas.
        bp = Plot(320, 480, x_range=(0, 4), y_range=(0, 30), background="white")
        bp.addBoxPlot(
            [[4, 7, 9, 12, 18], [5, 8, 11, 15, 22], [3, 6, 8, 10, 14], [6, 9, 13, 17, 25]],
            labels=[
                "King's Seasonal (Round)",
                "Fcst+King's: CatBoost",
                "DDLT: Hurdle GLM",
                "DDLT: XGB Quantile",
            ],
            color="cycle",
        )
        bp.addTicksY([(0, "0 units"), (15, "15 units"), (30, "30 units")])
        bp.addAxisLabels("Replenishment Policy", "Safety Stock")
        self.assertLess(bp._last_xtick_rotation, 0.0)
        _assert_all_svg_texts_inside_canvas(self, bp.toSvg())

        # Gantt chart with long task names and external right-edge duration annotation never clips.
        gp = Plot(260, 500, x_range=(0, 10), y_range=(0, 2), background="white")
        gp.addGantt(
            [
                {"task": "Cross-Store Hierarchical Demand Reconciliation", "start": 0, "end": 4, "text": "Phase 1"},
                {"task": "Final Production Deployment", "start": 9.2, "end": 9.9, "text": "Canary Rollout Window (48h)"},
            ]
        )
        _assert_all_svg_texts_inside_canvas(self, gp.toSvg())

        # DataFramePlots with wide formatted numeric x-ticks and multi-line category x-ticks never overlaps or clips.
        df_wide = {
            "x": [100000, 250000, 400000, 550000, 700000, 850000],
            "y": [0.91, 0.94, 0.96, 0.975, 0.985, 0.992],
        }
        dp_num = DataFramePlots(
            df_wide,
            x="x",
            y="y",
            width=460,
            height=340,
            xformat="${:,.2f} Annual Inventory",
            yformat="{:.1%}",
        )
        num_plot = dp_num.panels()[0].canvas
        self.assertLess(num_plot._last_xtick_rotation, 0.0)
        _assert_all_svg_texts_inside_canvas(self, num_plot.toSvg())


class ReportAndPresentationMarginsTests(unittest.TestCase):
    """Test automatic & custom margins for HtmlReport and Presentation / Slide."""

    @staticmethod
    def _shell_max_w(html_doc: str) -> str:
        m = re.search(r'<div class="sf-shell" style="--sf-max-w:([^"]+)">', html_doc)
        assert m is not None
        return m.group(1)

    def test_html_report_auto_and_explicit_max_width_and_unified_column(self) -> None:
        # 1. Single-column report without TOC gets a compact centered shell (1136px):
        r_plain = HtmlReport("Plain Report")
        r_plain.addText("Narrative paragraph aligned to the full content column.")
        h_plain = r_plain.toHtml(compress=False)
        self.assertEqual(self._shell_max_w(h_plain), "1136px")
        self.assertIn(".sf-prose { width: 100%; max-width: 100%;", h_plain)
        self.assertIn(".sf-prose p { margin: 0 0 10px; max-width: 100%;", h_plain)
        self.assertIn(".sf-eq-block { width: 100%; max-width: 100%;", h_plain)
        self.assertNotIn("90ch", h_plain)

        # 2. Report with sticky TOC automatically adds TOC + gap room (1400px):
        r_toc = HtmlReport("TOC Report", toc="auto")
        r_toc.addSection("Executive Summary")
        r_toc.addText("Benchmark narrative.")
        self.assertEqual(self._shell_max_w(r_toc.toHtml(compress=False)), "1400px")

        # 3. Wide 1240px figure with TOC expands the shell automatically so the figure isn't cramped:
        r_wide_fig = HtmlReport("Wide Figure Report", toc="auto")
        r_wide_fig.addSection("Frontier")
        r_wide_fig.addFigure(Plot(320, 1240))
        self.assertEqual(self._shell_max_w(r_wide_fig.toHtml(compress=False)), "1600px")

        # 4. Multi-column DataFramePlots grid (columns=2, width=640) expands shell automatically:
        df = {"cat": ["A", "A", "B", "B"], "x": [1, 2, 1, 2], "y": [3, 5, 4, 6]}
        r_grid = HtmlReport("Grid Explorer")
        r_grid.addTab(DataFramePlots(df, keys="cat", x="x", y="y", dropdowns=0, columns=2, width=640))
        self.assertEqual(self._shell_max_w(r_grid.toHtml(compress=False)), "1408px")

        # 5. Explicit max_width presets, numbers, CSS strings, and validation:
        self.assertEqual(self._shell_max_w(HtmlReport("W", max_width="wide").addText("x").toHtml()), "1680px")
        self.assertEqual(self._shell_max_w(HtmlReport("F", max_width="full").addText("x").toHtml()), "none")
        self.assertEqual(self._shell_max_w(HtmlReport("N", max_width=None).addText("x").toHtml()), "none")
        self.assertEqual(self._shell_max_w(HtmlReport("P", max_width=1280).addText("x").toHtml()), "1280px")
        self.assertEqual(self._shell_max_w(HtmlReport("C", max_width="90vw").addText("x").toHtml()), "90vw")

        with self.assertRaises(ValueError):
            HtmlReport("TooSmall", max_width=200)
        with self.assertRaises(ValueError):
            HtmlReport("Inject", max_width="1200px;color:red")
        with self.assertRaises(TypeError):
            HtmlReport("BoolInvalid", max_width=True)  # type: ignore[arg-type]

    def test_presentation_slide_number_bottom_clearance_proportional_padding_and_aspect_lock(self) -> None:
        # 1. Slide numbers reserve bottom footer clearance even when footer=None:
        deck_num = Presentation("Numbered Deck", slide_numbers=True, footer=None)
        s_num = deck_num.addSlide("Content Slide")
        _, cy_num, _, ch_num = s_num.cellBox(0, 0)

        deck_nonum = Presentation("Unnumbered Deck", slide_numbers=False, footer=None)
        s_nonum = deck_nonum.addSlide("Content Slide")
        _, cy_no, _, ch_no = s_nonum.cellBox(0, 0)

        # Numbered slide reserves extra bottom space above the k / N badge compared to unnumbered:
        self.assertLess(cy_num + ch_num, cy_no + ch_no)
        badge_y = 720.0 - 0.52 * 48.0
        self.assertLess(cy_num + ch_num, badge_y - 12.0)

        # 2. Custom slide resolutions scale padding/gaps proportionally while standard 720p stays 48px:
        s_hd = Slide(1080, 1920, rows=1, cols=2, title="Full HD")
        self.assertAlmostEqual(s_hd.padding, 72.0)
        self.assertAlmostEqual(s_hd.wspace, 42.0)

        s_half = Slide(360, 640, rows=1, cols=2, title="Half HD")
        self.assertAlmostEqual(s_half.padding, 24.0)
        self.assertAlmostEqual(s_half.wspace, 14.0)

        # Explicit SlideStyle instance preserves its exact user-specified padding:
        s_custom_st = Slide(1080, 1920, style=SlideStyle(padding=50))
        self.assertAlmostEqual(s_custom_st.padding, 50.0)

        # 3. Both subplot-level and slide-level outside legends keep Slide locked to 16:9 (720x1280):
        deck = Presentation("Frontier Talk", theme="ocean")
        s_shared = deck.addSlide("Shared Bottom Legend", rows=1, cols=2)
        for col_i in range(2):
            ax = s_shared.subplot(0, col_i, x_range=(0, 10), y_range=(85, 100), caption=f"Panel {col_i + 1}")
            ax.easyAxes(directed=False, grid=True)
            for p_i in range(6):
                ax.addPlot(
                    [1, 5, 9],
                    [88 + p_i, 93 + 0.8 * p_i, 96 + 0.5 * p_i],
                    dashed=(p_i % 2 == 1),
                    marker="circle",
                    label=f"Policy Variant {p_i + 1}",
                )
        s_shared.addLegend("bottom", title="Replenishment Policy")
        self.assertEqual((s_shared.height, s_shared.width), (720, 1280))
        svg_shared = s_shared.toSvg()
        ET.fromstring(svg_shared)

        s_right = deck.addSlide("Shared Right Legend", rows=1, cols=2)
        for col_i in range(2):
            ax_r = s_right.subplot(0, col_i, x_range=(0, 10), y_range=(0, 100))
            ax_r.easyAxes(directed=False)
            ax_r.addPlot([0, 10], [20, 80], label="Model A")
            ax_r.addPlot([0, 10], [15, 75], dashed=True, label="Model B")
        s_right.addLegend("right", title="Models")
        self.assertEqual((s_right.height, s_right.width), (720, 1280))
        ET.fromstring(s_right.toSvg())

        html = deck.toHtml(compress=False)
        self.assertIn("clamp(10px, 2vmin, 28px)", html)

    def test_html_report_figure_and_table_horizontal_alignment(self) -> None:
        df = {"k": ["A", "A"], "x": [1, 2], "y": [10, 20]}
        # Report-level defaults + per-block overrides ("left", "center", "right", plus "centre" spelling):
        rep = HtmlReport("Aligned Report", figure_align="center", table_align="center")
        rep.addTab(DataFramePlots(df, keys="k", x="x", y="y"), name="CenteredTab")
        rep.addTab(name="Narrative")
        rep.addFigure(Plot(200, 360), caption="Default centered figure")
        rep.addFigure(Plot(200, 360), caption="Right figure", align="right")
        rep.addFigure(Plot(200, 360), caption="Explicit left figure", align="left")
        rep.addFigure(DataFramePlots(df, keys="k", x="x", y="y"), caption="Right explorer", position="right")
        rep.addTable({"Col": ["A"], "Val": [1]}, caption="Default centered table")
        rep.addTable({"Col": ["B"], "Val": [2]}, caption="Right table", position="right", align={"Val": "right"})
        rep.addTable({"Col": ["C"], "Val": [3]}, caption="Left table", table_align="left")

        html = rep.toHtml(compress=False)
        data = _extract_payload(html)

        self.assertEqual(data["tabs"][0].get("align"), "center")
        blocks = data["tabs"][1]["blocks"]
        # Figures: [0]=center, [1]=right, [2]=left (omitted from JSON when "left"), [3]=df_plots right
        self.assertEqual(blocks[0].get("align"), "center")
        self.assertEqual(blocks[1].get("align"), "right")
        self.assertIsNone(blocks[2].get("align"))
        self.assertEqual(blocks[3].get("align"), "right")

        # Tables: [4]=sf-align-center, [5]=sf-align-right (with right-aligned Val cell), [6]=default left
        self.assertIn('class="sf-table-block sf-align-center"', blocks[4]["s"])
        self.assertIn('class="sf-table-block sf-align-right"', blocks[5]["s"])
        self.assertIn("text-align:right;", blocks[5]["s"])
        self.assertIn('class="sf-table-block"', blocks[6]["s"])

        # Validation of invalid or conflicting alignment options:
        with self.assertRaises(ValueError):
            rep.addFigure(Plot(100, 100), align="diagonal")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            rep.addFigure(Plot(100, 100), align="left", position="right")
        with self.assertRaises(ValueError):
            rep.addTable({"A": [1]}, position="left", table_align="right")
        with self.assertRaises(ValueError):
            HtmlReport("Bad", figure_align="top")  # type: ignore[arg-type]


class SlideAndHtmlReportSpacingAlignmentTests(unittest.TestCase):
    """Test Slide and HtmlReport spacing, scaling, card harmonization, table width, and grid alignment."""

    def test_slide_subplot_uniform_row_scale_and_baseline_alignment(self) -> None:
        # Case A: Post-data multi-line title on ax0 heals via margin harmonization back to native 1.0 scale
        s = Slide(720, 1280, rows=1, cols=2, title="Aligned Slide Subplots")
        ax0 = s.subplot(0, 0)
        ax0.addPlot([0, 10], [0, 1])
        ax0.easyAxes(directed=False)
        ax0.addTitle(
            "Multi-Line Post-Data Subplot Title That Expands Left Panel Top Margin Cleanly"
        )
        ax1 = s.subplot(0, 1)
        ax1.easyAxes(directed=False)
        ax1.addPlot([0, 10], [0, 250000])
        ax1.addTitle("Compact Right Title")

        ET.fromstring(s.toSvg())
        self.assertAlmostEqual(s._slotOf(ax0).scale, 1.0, places=4)
        self.assertAlmostEqual(s._slotOf(ax1).scale, 1.0, places=4)
        _, top0 = s.mapToFigure(ax0, ax0._x, ax0.y_)
        _, top1 = s.mapToFigure(ax1, ax1._x, ax1.y_)
        _, bot0 = s.mapToFigure(ax0, ax0._x, ax0._y)
        _, bot1 = s.mapToFigure(ax1, ax1._x, ax1._y)
        self.assertAlmostEqual(top0, top1, places=1)
        self.assertAlmostEqual(bot0, bot1, places=1)

        # Case B: Compact slide cell where rotated x-ticks genuinely grow subplot height > cell_h -> uniform row scale < 1.0
        s_tight = Slide(340, 960, rows=1, cols=2, title="Compact Slide Row")
        t0 = s_tight.subplot(0, 0)
        t0.addAxes(directed=False)
        t0.addTicksX([(i, f"VeryLongRotatedCategoryLabel_{i}") for i in range(6)], grid=False)
        t0.addTicksY([(0, "0"), (10, "10")])
        t0.addBarPlot(list(range(6)), [3, 6, 4, 8, 5, 7])

        t1 = s_tight.subplot(0, 1)
        t1.easyAxes(directed=False)
        t1.addPlot([0, 10], [0, 100])

        ET.fromstring(s_tight.toSvg())
        sl_t0 = s_tight._slotOf(t0)
        sl_t1 = s_tight._slotOf(t1)
        self.assertLess(sl_t0.scale, 1.0)
        self.assertAlmostEqual(sl_t0.scale, sl_t1.scale, places=4)
        _, tt0 = s_tight.mapToFigure(t0, t0._x, t0.y_)
        _, tt1 = s_tight.mapToFigure(t1, t1._x, t1.y_)
        _, tb0 = s_tight.mapToFigure(t0, t0._x, t0._y)
        _, tb1 = s_tight.mapToFigure(t1, t1._x, t1._y)
        self.assertAlmostEqual(tt0, tt1, places=1)
        self.assertAlmostEqual(tb0, tb1, places=1)

    def test_slide_sibling_card_heading_and_font_harmonization(self) -> None:
        s = Slide(720, 1280, rows=1, cols=2, title="Comparison Cards")
        # Col 0: short 1-line card title and 2 short bullets (naturally fits at 20px)
        s.addBullets(
            ["Fast FFT evaluation.", "Exact discrete quantiles."],
            row=0,
            col=0,
            title="Exact Convolution",
            card=True,
        )
        # Col 1: long 2-line card title and dense bullets (auto-fits below 20px, >= 13px)
        s.addBullets(
            [
                f"Observation {i}: compound lead-time variability introduces skewness and heavy upper tails across intermittent SKUs."
                for i in range(1, 7)
            ],
            row=0,
            col=1,
            title="Parametric Gaussian Approximation Under Stochastic Lead Time",
            card=True,
        )
        svg = s.toSvg()
        root = ET.fromstring(svg)

        # First bullet circle in both cards sits at the exact same y coordinate (aligned below 2-line heading):
        circles = [el for el in root.iter() if el.tag.endswith("circle")]
        self.assertGreaterEqual(len(circles), 8)
        first_c_col0 = circles[0]
        first_c_col1 = circles[2]
        self.assertAlmostEqual(float(first_c_col0.attrib["cy"]), float(first_c_col1.attrib["cy"]), places=1)

        # Both cards harmonized to the same body font-size (< 20.0):
        rec0, rec1 = s._text_cards[0], s._text_cards[1]
        self.assertLess(rec1["fitted_size"], 20.0)
        self.assertAlmostEqual(rec0["fitted_size"], rec1["fitted_size"], places=2)

        # Compact 4-column card row tightens inner card padding below 24px automatically:
        s4 = Slide(720, 1280, rows=1, cols=4, title="Four Compact Cards")
        ix0, _, _, _ = s4._prepareTextCell(0, 0, 1, 1, "C1", True, None, None, None)
        cx0 = s4.cellBox(0, 0)[0]
        self.assertLess(ix0 - cx0, 24.0)
        self.assertGreaterEqual(ix0 - cx0, 12.0)

    def test_slide_table_auto_fit_width_and_math_column_sizing(self) -> None:
        from svgflow.tables import TableStyle, _compute_column_widths, normalize_table

        compact_data = {"Hub": ["North", "South"], "SKUs": [420, 315], "Fill": ["98.1%", "97.4%"]}
        s_auto = Slide(720, 1280, title="Compact Summary Table")
        _, _, dw_auto, _ = s_auto.addTable(compact_data)
        _, _, cell_w, _ = s_auto.cellBox(0, 0)
        # fit_width="auto" keeps a narrow 3-col table compact instead of stretching to ~1184px:
        self.assertLess(dw_auto, 0.55 * cell_w)
        self.assertGreater(dw_auto, 180.0)

        s_full = Slide(720, 1280, title="Full Width Table")
        _, _, dw_full, _ = s_full.addTable(compact_data, fit_width=True)
        self.assertAlmostEqual(dw_full, cell_w - 8.0, places=1)

        # Math-aware column sizing: LaTeX commands do not inflate column natural width vs plain text
        norm_math = normalize_table({"Formula": [r"$\mathcal{O}(N \log N)$"], "Val": [1]})
        norm_plain = normalize_table({"Formula": ["O(N log N)  "], "Val": [1]})
        w_math = _compute_column_widths(norm_math, TableStyle(), "sans", None, None)[0]
        w_plain = _compute_column_widths(norm_plain, TableStyle(), "sans", None, None)[0]
        self.assertLess(w_math, w_plain * 1.35)

    def test_slide_multiline_header_long_footer_prebuilt_reflow_and_image_caption_clamp(self) -> None:
        import numpy as np

        # 1. Multi-line slide title tightens header to preserve more content height:
        long_t = "Comprehensive Multi-Echelon Inventory & Stochastic Lead-Time Demand Convolution Review Across Regional Hubs"
        s_multi = Slide(720, 1280, title=long_t, subtitle="Quarterly Benchmark")
        self.assertGreater(s_multi.cellBox(0, 0)[3], 450.0)

        # 2. Long footer is ellipsized clear of the right-aligned slide number badge:
        deck = Presentation("Footer Deck", slide_numbers=True)
        s_foot = deck.addSlide("Footer Test", footer=" Very Long Confidential Footer " * 8)
        s_foot.addBullets(["Item"])
        foot_svg = _extract_payload(deck.toHtml(compress=False))["slides"][0]["s"]
        ET.fromstring(foot_svg)
        self.assertIn("\u2026", foot_svg)

        # 3. Pre-built standalone Slide with subplot reflows above deck slide number badge:
        pre = Slide(720, 1280, title="Standalone First")
        ax = pre.subplot(0, 0)
        ax.easyAxes()
        ax.addPlot([0, 5], [0, 10])
        old_cell_bottom = pre.cellBox(0, 0)[1] + pre.cellBox(0, 0)[3]
        deck2 = Presentation("Wrap Prebuilt", slide_numbers=True)
        deck2.addSlide(canvas=pre)
        slot = pre._slotOf(ax)
        self.assertLess(slot.y + ax.height * slot.scale, old_cell_bottom)

        # 4. Narrow portrait image aligned left/right clamps wide caption inside [ix, ix + iw]:
        s_img = Slide(720, 1280, rows=1, cols=2, title="Image Captions")
        portrait = np.zeros((120, 30, 3), dtype=float)
        s_img.addImageBox(
            portrait,
            0,
            0,
            align="left",
            card=True,
            caption="Detailed portrait figure caption that is wider than the narrow image thumbnail.",
        )
        s_img.addImageBox(
            portrait,
            0,
            1,
            align="right",
            card=True,
            caption="Detailed right-aligned portrait caption wider than the narrow image thumbnail.",
        )
        img_svg = s_img.toSvg()
        _assert_all_svg_texts_inside_canvas(self, img_svg)

    def test_html_report_native_figure_sizing_kpi_alignment_and_dataframe_plots_stabilization(self) -> None:
        rep = HtmlReport("Polished Report")
        rep.addSection("Summary")
        # 6 KPIs -> balanced 3x2 (--sf-kpi-cols:3) instead of 4+2 or 5+1 orphans!
        rep.addKpis([(f"{i * 10}%", f"Metric {i}", "delta" if i % 2 == 0 else None) for i in range(1, 7)])
        rep.addText("Narrative paragraph.")
        rep.addTable({"Region": ["North", "South"], "Cost": [120, 95]}, caption="Compact table caption.")
        rep.addFigure(Plot(280, 520), caption="Crisp native-width plot.")
        html = rep.toHtml(compress=False)
        data = _extract_payload(html)

        # Crisp 1:1 native figure container width (+18px card padding/border) instead of 1.4x upscale:
        self.assertIn("calc(var(--sf-w, 640px) + 18px)", html)
        self.assertNotIn("var(--sf-w) * 1.4", html)
        # KPI top-baseline alignment & balanced 3-col grid for 6 items:
        self.assertIn("justify-content: flex-start;", html)
        kpi_blk = next(b for b in data["tabs"][0]["blocks"] if b["type"] == "kpis")
        self.assertIn("--sf-kpi-cols:3", kpi_blk["html"])
        # Floating hover toolbar (no 30px dead gap) & table-matched caption width:
        self.assertIn(".sf-table-block > .sf-tbl-cap { width: 0; min-width: 100%; }", html)
        self.assertIn(".sf-tbl-tools:not(.sf-tbl-tools-open) { position: absolute;", html)

        # DataFramePlots stabilizes (O_x, O_y, m_x, m_y, width, height) across disparate facet scales:
        df = {
            "group": ["Small", "Small", "Huge", "Huge"],
            "cat": ["Short", "Mid", "VeryLongCategoryLabel_Alpha", "VeryLongCategoryLabel_Beta"],
            "val": [0.2, 0.8, 125000.0, 250000.0],
        }
        dp = DataFramePlots(df, keys="group", x="cat", y="val", sharey=False, dropdowns=0, columns=2)
        panels = [p.canvas for p in dp.panels()]
        self.assertEqual(len(panels), 2)
        p0, p1 = panels[0], panels[1]
        self.assertIsInstance(p0, Plot)
        self.assertIsInstance(p1, Plot)
        self.assertAlmostEqual(p0.O_x, p1.O_x, places=1)
        self.assertAlmostEqual(p0.O_y, p1.O_y, places=1)
        self.assertAlmostEqual(p0.m_x, p1.m_x, places=1)
        self.assertAlmostEqual(p0.m_y, p1.m_y, places=1)
        self.assertAlmostEqual(p0.width, p1.width, places=1)
        self.assertAlmostEqual(p0.height, p1.height, places=1)


if __name__ == "__main__":
    unittest.main()
