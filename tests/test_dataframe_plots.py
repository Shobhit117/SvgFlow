import datetime as dt
import json
import re
import unittest
import xml.etree.ElementTree as ET

import numpy as np

from svgflow import DataFramePlots, HtmlReport, Plot
from svgflow.dataframe_plots import _nice_step, datetime_ticks, nice_axis, value_label


def table():
    rows = {"a": [], "b": [], "c": [], "x": [], "y": [], "z": []}
    for a in ["p", "q"]:
        for b in [2, 1]:
            for c in ["u", "v", "w"]:
                if a == "q" and b == 2 and c == "w":
                    continue
                for x in range(5):
                    rows["a"].append(a)
                    rows["b"].append(b)
                    rows["c"].append(c)
                    rows["x"].append(x)
                    rows["y"].append(x * 2.0)
                    rows["z"].append(None if x == 2 else -x)
    return rows


def payload(report):
    html = report.toHtml(compress=False)
    match = re.search(r'<script id="sf-data" type="application/json">(.*?)</script>', html, re.S)
    return html, json.loads(match.group(1))


class GroupingTests(unittest.TestCase):
    def test_one_plot_per_key_combination_sorted(self):
        plots = DataFramePlots(table(), keys=["a", "b", "c"], x="x", y="y")
        self.assertEqual(len(plots), 11)
        self.assertEqual(plots.groupKeys[0], ("p", 1, "u"))
        self.assertEqual(plots.groupKeys[-1], ("q", 2, "v"))

    def test_table_order_when_not_sorted(self):
        plots = DataFramePlots(table(), keys=["a", "b"], x="x", y="y", sort_keys=False)
        self.assertEqual(plots.groupKeys, [("p", 2), ("p", 1), ("q", 2), ("q", 1)])

    def test_accepts_records_and_numpy_columns(self):
        records = [{"k": "a", "x": i, "y": i * i} for i in range(4)]
        self.assertEqual(len(DataFramePlots(records, keys="k", x="x", y="y")), 1)
        arrays = {"k": np.array([1, 1, 2]), "x": np.arange(3), "y": np.array([1.0, np.nan, 3.0])}
        plots = DataFramePlots(arrays, keys="k", x="x", y="y")
        self.assertEqual(plots.groupKeys, [(1,), (2,)])

    def test_validation(self):
        with self.assertRaises(KeyError):
            DataFramePlots(table(), keys=["missing"], x="x", y="y")
        with self.assertRaises(ValueError):
            DataFramePlots(table(), keys=["a"], x="x", y="y", dropdowns=2)
        with self.assertRaises(ValueError):
            DataFramePlots(table(), keys=["a"], x="a", y="y")
        with self.assertRaises(ValueError):
            DataFramePlots(table(), keys=["a"], x="x", y="y", kind="pie")

    def test_missing_y_values_split_lines(self):
        plots = DataFramePlots(table(), keys=["a", "b", "c"], x="x", y="z")
        svg = plots.panels()[0].canvas.toSvg()
        # x = 0..4 with a gap at 2 -> two line segments, no NaN in the markup
        self.assertNotRegex(svg, r"(?i)\bnan\b")
        self.assertEqual(svg.count('stroke="#2563eb"'), 2)

    def test_titles(self):
        plots = DataFramePlots(table(), keys=["a", "b", "c"], x="x", y="y", dropdowns=1)
        self.assertEqual(plots._titleFor(("p", 1, "u")), "b = 1 \u00b7 c = u")
        plots = DataFramePlots(table(), keys=["a", "b"], x="x", y="y", title="{a}/{b}")
        self.assertEqual(plots._titleFor(("p", 1)), "p/1")
        plots = DataFramePlots(table(), keys=["a"], x="x", y="y", title=lambda k: k["a"].upper())
        self.assertEqual(plots._titleFor(("p",)), "P")

    def test_kinds_and_x_types_render(self):
        dates = [dt.date(2024, m, 1) for m in range(1, 7)]
        data = {"k": ["a"] * 6, "d": dates, "cat": list("uvwxyz"), "n": list(range(6)), "y": [1, 3, 2, 5, 4, 6], "y2": [2, 1, 2, 1, 2, 1]}
        for kind in ("line", "scatter", "line+markers", "step", "bar"):
            for x in ("d", "cat", "n"):
                canvas = DataFramePlots(data, keys="k", x=x, y=["y", "y2"], kind=kind).panels()[0].canvas
                self.assertIsInstance(canvas, Plot)
                self.assertIn("<svg", canvas.toSvg())

    def test_custom_render_receives_group_rows(self):
        seen = []

        def render(key, rows):
            seen.append((key, rows["x"]))
            return Plot(100, 100)

        DataFramePlots(table(), keys=["a", "b"], render=render).panels()
        self.assertEqual(seen[0][0], {"a": "p", "b": 1})
        self.assertEqual(len(seen[0][1]), 15)


class AxisTests(unittest.TestCase):
    def test_nice_axis(self):
        lo, hi, ticks = nice_axis(0.3, 9.6, 5)
        self.assertEqual((lo, hi), (0.0, 10.0))
        self.assertEqual([t[1] for t in ticks], ["0", "2", "4", "6", "8", "10"])
        lo, hi, _ = nice_axis(5, 5, 5)
        self.assertLess(lo, 5)
        self.assertGreater(hi, 5)
        self.assertEqual(nice_axis(1, 4, 3, include_zero=True)[0], 0.0)

    def test_tick_density_and_origin_label_with_explicit_y_range(self):
        # 13-point instock span with target=5..6 must not jump to step=5 (only 3 ticks).
        self.assertIn(_nice_step(13.0, 5), (2.0, 2.5))
        _, _, ticks_87 = nice_axis(87, 100, 6, snap=False)
        self.assertGreaterEqual(len(ticks_87), 6)

        # Endpoint-aligned steps are preferred when snap=False so lo gets a clean tick.
        _, _, ticks_88 = nice_axis(88, 100, 5, snap=False)
        self.assertEqual([lbl for _, lbl in ticks_88], ["88", "90", "92", "94", "96", "98", "100"])
        _, _, ticks_86_99 = nice_axis(86, 99, 5, snap=False)
        self.assertEqual(ticks_86_99[0][1], "86")
        self.assertGreaterEqual(len(ticks_86_99), 6)
        _, _, ticks_75 = nice_axis(75, 100, 4, snap=False)
        self.assertEqual([lbl for _, lbl in ticks_75], ["75", "80", "85", "90", "95", "100"])

        # Explicit y_range=(87, 100) on DataFramePlots labels the origin y-tick "87"
        # when vertical clearance allows, while keeping dense interior ticks.
        df = {"k": ["a"] * 4, "w": [1, 2, 3, 4], "lo": [88.0, 90.0, 89.0, 91.0], "hi": [96.0, 98.5, 95.0, 99.0]}
        panel = DataFramePlots(df, keys="k", x="w", y="hi", y_start="lo", kind="bar",
                               height=420, y_range=(87, 100)).panels()[0].canvas
        self.assertIsInstance(panel, Plot)
        svg = panel.toSvg()
        root = ET.fromstring(svg)
        y_tick_texts = [el.text for el in root.iter() if el.tag.endswith("text") and el.attrib.get("text-anchor") == "end"]
        self.assertIn("87", y_tick_texts)
        self.assertIn("88", y_tick_texts)
        self.assertIn("100", y_tick_texts)
        self.assertGreaterEqual(len(y_tick_texts), 7)

        # When ylo is nearly touching the first interior tick (e.g. 87.9 vs 88), avoid colliding labels.
        tight = DataFramePlots(df, keys="k", x="w", y="hi", y_start="lo", kind="bar",
                               height=420, y_range=(87.9, 100)).panels()[0].canvas
        tight_texts = [el.text for el in ET.fromstring(tight.toSvg()).iter()
                       if el.tag.endswith("text") and el.attrib.get("text-anchor") == "end"]
        self.assertIn("88", tight_texts)
        self.assertNotIn("87.9", tight_texts)

        # Plot._niceTicks also steps down instead of collapsing to 2 ticks on unaligned bounds.
        self.assertGreaterEqual(len(Plot._niceTicks(86, 99, 4)), 4)

    def test_floating_bars_single_grouped_scalar_and_tooltips(self):
        data = {
            "sku": ["S1"] * 4,
            "week": ["W1", "W2", "W3", "W4"],
            "p10": [88.0, 91.5, None, 95.0],
            "p90": [96.0, 98.0, 97.0, 89.0],  # W3 missing start; W4 inverted (p90 < p10)
            "b10": [85.0, 87.0, 86.0, 88.0],
            "b90": [92.0, 94.0, 93.0, 95.0],
            "note": ["ok", "peak", "gap", "dip"],
        }
        # Single-series floating bars autoscale tightly without forcing y=0.
        dp = DataFramePlots(data, keys="sku", x="week", y="p90", y_start="p10", kind="bar", tooltips=["note"])
        plot = dp.panels()[0].canvas
        self.assertIsInstance(plot, Plot)
        self.assertGreater(plot._y, 80.0)
        svg = plot.toSvg()
        self.assertNotRegex(svg, r"(?i)\bnan\b")
        self.assertIn("p10 \u2013 p90", svg)

        root = ET.fromstring(svg)
        bars = [el for el in root.iter() if el.tag.endswith("rect") and "data-sf-tip" in el.attrib]
        # W3 is skipped because p10 is None; W1=[88,96], W2=[91.5,98], W4=[89,95] match exact data-space y intervals.
        self.assertEqual(len(bars), 3)
        expected_spans = [(88.0, 96.0), (91.5, 98.0), (89.0, 95.0)]
        for bar, (ylo_b, yhi_b) in zip(bars, expected_spans):
            h = float(bar.attrib["height"])
            m = re.search(r"translate\([-0-9.]+\s+([-0-9.]+)\)", bar.attrib["transform"])
            self.assertIsNotNone(m)
            y_top = float(m.group(1))
            self.assertGreater(h, 0.0)
            self.assertAlmostEqual(y_top, plot.mapToCanvas(0, yhi_b)[1], places=1)
            self.assertAlmostEqual(y_top + h, plot.mapToCanvas(0, ylo_b)[1], places=1)
        # W2 and W4 float strictly above the x-axis (O_y) instead of touching y_min.
        for bar in bars[1:]:
            h = float(bar.attrib["height"])
            y_top = float(re.search(r"translate\([-0-9.]+\s+([-0-9.]+)\)", bar.attrib["transform"]).group(1))
            self.assertLess(y_top + h, plot.O_y - 5.0)
        self.assertEqual(bars[0].attrib["data-sf-tip"], "week: W1\np10: 88\np90: 96\nnote: ok")

        # Format-string and callable tooltips expose y_start / y_start_label.
        fmt_dp = DataFramePlots(data, keys="sku", x="week", y="p90", y_start="p10", kind="bar",
                                tooltips="{x_label}: [{y_start_label}, {y_label}]")
        fmt_bars = [el for el in ET.fromstring(fmt_dp.panels()[0].canvas.toSvg()).iter()
                    if el.tag.endswith("rect") and "data-sf-tip" in el.attrib]
        self.assertEqual(fmt_bars[0].attrib["data-sf-tip"], "W1: [88, 96]")

        fn_dp = DataFramePlots(data, keys="sku", x="week", y="p90", y_start=90.0, kind="bar",
                               tooltips=lambda r: f"span={r['y'] - r['y_start']:.1f}")
        fn_plot = fn_dp.panels()[0].canvas
        self.assertGreater(fn_plot._y, 80.0)
        fn_bars = [el for el in ET.fromstring(fn_plot.toSvg()).iter()
                   if el.tag.endswith("rect") and "data-sf-tip" in el.attrib]
        self.assertEqual(fn_bars[0].attrib["data-sf-tip"], "span=6.0")

        # Multi-series grouped floating bars and mixed [None, col] baseline.
        grouped = DataFramePlots(data, keys="sku", x="week", y=["p90", "b90"], y_start=["p10", "b10"], kind="bar")
        g_bars = [el for el in ET.fromstring(grouped.panels()[0].canvas.toSvg()).iter()
                  if el.tag.endswith("rect") and "data-sf-tip" in el.attrib]
        self.assertEqual(len(g_bars), 7)  # 3 valid in p90 + 4 valid in b90

        mixed = DataFramePlots(data, keys="sku", x="week", y=["p90", "b90"], y_start=[None, "b10"], kind="bar")
        self.assertEqual(mixed.panels()[0].canvas._y, 0.0)

        # Validation checks.
        with self.assertRaises(ValueError):
            DataFramePlots(data, keys="sku", x="week", y="p90", y_start="p10", kind="line")
        with self.assertRaises(ValueError):
            DataFramePlots(data, keys="sku", x="week", y=["p90", "b90"], y_start=["p10"], kind="bar")
        with self.assertRaises(ValueError):
            DataFramePlots(data, keys="sku", x="week", y="p90", y_start="sku", kind="bar")
        with self.assertRaises(KeyError):
            DataFramePlots(data, keys="sku", x="week", y="p90", y_start="missing", kind="bar")
        with self.assertRaises(TypeError):
            DataFramePlots(data, keys="sku", x="week", y="p90", y_start=True, kind="bar")

    def test_datetime_ticks_align_to_months(self):
        lo = (dt.datetime(2023, 1, 15) - dt.datetime(1970, 1, 1)).total_seconds()
        hi = (dt.datetime(2024, 12, 1) - dt.datetime(1970, 1, 1)).total_seconds()
        labels = [t[1] for t in datetime_ticks(lo, hi, 5)]
        self.assertTrue(all(re.fullmatch(r"\d{4}(-\d{2})?", s) for s in labels), labels)

    def test_value_label(self):
        self.assertEqual(value_label(2.0), "2")
        self.assertEqual(value_label(0.1 * 3), "0.3")
        self.assertEqual(value_label(-0.0), "0")
        self.assertEqual(value_label(None), "(missing)")
        self.assertEqual(value_label(dt.datetime(2024, 1, 2)), "2024-01-02")


class ReportTests(unittest.TestCase):
    def test_single_file_payload(self):
        report = HtmlReport("My <title>")
        report.addTab(DataFramePlots(table(), keys=["a", "b", "c"], x="x", y="y", dropdowns=2, name="T1"))
        report.addTab(DataFramePlots(table(), keys=["a"], x="x", y=["y", "z"], name="T2"))
        html, data = payload(report)
        self.assertIn("<title>My &lt;title&gt;</title>", html)
        self.assertNotRegex(html, r'<(script|link|img)[^>]+(src|href)=')  # no external resources
        self.assertEqual([t["name"] for t in data["tabs"]], ["T1", "T2"])
        self.assertEqual(data["tabs"][0]["dropdowns"], 2)
        self.assertEqual(data["tabs"][0]["panels"][0]["k"], ["p", "1", "u"])

    def test_svg_ids_are_unique_across_plots(self):
        report = HtmlReport("ids").addTab(DataFramePlots(table(), keys=["a", "b"], x="x", y="y", kind="scatter", render=None))
        report.addTab(DataFramePlots(table(), keys=["a"], x="x", y="y", kind="line+markers", name="second"))
        html, _ = payload(report)
        ids = re.findall(r'\bid=\\?"([^"\\]+)', html.split('<script id="sf-data"')[1])
        self.assertEqual(len(ids), len(set(ids)))

    def test_script_breakout_is_escaped(self):
        data = {"k": ["</script><b>"] * 2, "x": [0, 1], "y": [0, 1]}
        html = HtmlReport("x").addTab(DataFramePlots(data, keys="k", x="x", y="y")).toHtml()
        self.assertEqual(html.count("</script>"), 2)

    def test_duplicate_tab_names_rejected(self):
        report = HtmlReport("x").addTab(DataFramePlots(table(), keys="a", x="x", y="y", name="same"))
        with self.assertRaises(ValueError):
            report.addTab(DataFramePlots(table(), keys="a", x="x", y="y"), name="same")

    def test_many_tabs_include_single_row_scroll_and_jump_controls(self):
        report = HtmlReport("Many Tabs")
        small = {"k": ["a", "a"], "x": [0, 1], "y": [1, 2]}
        for i in range(15):
            report.addTab(DataFramePlots(small, keys="k", x="x", y="y"), name=f"Tab {i}")
        html, data = payload(report)
        self.assertEqual(len(data["tabs"]), 15)
        self.assertIn('id="sf-tab-jump"', html)
        self.assertIn('id="sf-tab-left"', html)
        self.assertIn('id="sf-tab-right"', html)

    def test_sliders_auto_and_explicit(self):
        # In table(), keys are a (str), b (int), c (str).
        auto = DataFramePlots(table(), keys=["a", "b", "c"], x="x", y="y", sliders=True)
        self.assertEqual(auto.sliders, ["b"])
        # Only the first `dropdowns` keys are interactive controls.
        limited = DataFramePlots(table(), keys=["a", "b", "c"], x="x", y="y", dropdowns=1, sliders=True)
        self.assertEqual(limited.sliders, [])

        explicit = DataFramePlots(table(), keys=["a", "b", "c"], x="x", y="y", sliders=["b", "c"])
        self.assertEqual(explicit.sliders, ["b", "c"])
        _, data = payload(HtmlReport("Sliders").addTab(explicit, name="Sweep"))
        self.assertEqual(data["tabs"][0]["sliders"], ["b", "c"])

        with self.assertRaises(ValueError):
            DataFramePlots(table(), keys=["a", "b"], x="x", y="y", sliders="unknown")
        with self.assertRaises(ValueError):
            DataFramePlots(table(), keys=["a", "b"], x="x", y="y", dropdowns=1, sliders="b")


if __name__ == "__main__":
    unittest.main()
