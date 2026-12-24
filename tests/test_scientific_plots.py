"""Unit tests for log scales, candlestick, contour, histogram/ECDF, and violin plots."""

from __future__ import annotations

import math
import unittest
import xml.etree.ElementTree as ET

import numpy as np

from svgflow import DataFramePlots, Figure, HtmlReport, Plot, PlotStyle
from svgflow._scientific_plots import (
    auto_contour_levels,
    gaussian_kde_1d,
    marching_squares_bands,
    marching_squares_lines,
)


def _parse_svg(svg_text: str) -> ET.Element:
    return ET.fromstring(svg_text)


class LogScaleTests(unittest.TestCase):
    def test_log_log_mapping_and_auto_decade_ticks(self) -> None:
        xs = [1.0, 10.0, 100.0, 1000.0, 10000.0]
        ys = [x ** 1.5 for x in xs]
        p = Plot(380, 640, xscale="log", yscale="log", style=PlotStyle.scaled(13), background="white")
        p.easyAxes(directed=False, grid=True)
        p.addPlot(xs, ys, thickness=2.5, marker="circle", label="Power law")
        p.addAxisLabels("Frequency (Hz)", "Spectral Power")
        p.addTitle("Log-Log Power Law")
        p.addLegend()

        # Exact equal spacing per decade in canvas coordinates:
        cx1, cy1 = p.mapToCanvas(1.0, 1.0)
        cx10, cy10 = p.mapToCanvas(10.0, 100.0)
        cx100, cy100 = p.mapToCanvas(100.0, 10000.0)
        self.assertAlmostEqual(cx10 - cx1, cx100 - cx10, places=5)
        self.assertAlmostEqual(cy1 - cy10, cy10 - cy100, places=5)
        # x-ticks on well-spaced decades should stay horizontal (0 deg), not auto-rotate:
        self.assertEqual(p._last_xtick_rotation, 0.0)

        svg = p.toSvg()
        root = _parse_svg(svg)
        self.assertEqual(root.tag.split("}")[-1], "svg")
        # Superscript power labels (10⁴) or compact decimal labels present:
        self.assertTrue("10\u2074" in svg or "10\u2076" in svg)

        # Verify axis labels and title are centered visually on log axes (not shifted to (lo + hi)/2):
        expected_x_mid = 0.5 * (p.O_x + (p.width - p.m_x))
        expected_y_mid = 0.5 * (p.O_y + p.m_y)
        for el in root.iter():
            if el.tag.endswith("text") and (el.text or "") == "Frequency (Hz)":
                tx = float(el.attrib["transform"].split("translate(")[1].split()[0])
                self.assertAlmostEqual(tx, expected_x_mid, delta=1.0)
            elif el.tag.endswith("text") and (el.text or "") == "Spectral Power":
                ty = float(el.attrib["transform"].split("translate(")[1].split()[1].rstrip(")"))
                self.assertAlmostEqual(ty, expected_y_mid, delta=1.0)
            elif el.tag.endswith("text") and (el.text or "") == "Log-Log Power Law":
                tx = float(el.attrib["transform"].split("translate(")[1].split()[0])
                self.assertAlmostEqual(tx, expected_x_mid, delta=1.0)

    def test_log_base_2_and_validation_errors(self) -> None:
        p = Plot(320, 540, xscale="log", xbase=2, y_range=(0, 13))
        p.easyAxes(directed=False, grid=True)
        p.addPlot([1, 2, 4, 8, 16, 32, 64, 256, 1024, 4096], [1, 2.2, 3.8, 5.1, 6.9, 8.0, 9.4, 10.3, 11.2, 12.1])
        svg = p.toSvg()
        _parse_svg(svg)
        self.assertIn("64", svg)
        self.assertIn("2\u00b9\u00b2", svg)  # 2¹² for 4096

        with self.assertRaises(ValueError):
            Plot(300, 500, xscale="log", x_range=(0, 100))
        with self.assertRaises(ValueError):
            Plot(300, 500, yscale="log", y_range=(-5, 50))
        with self.assertRaises(ValueError):
            Plot(300, 500, xscale="log", xbase=1.0)

    def test_log_bar_fill_between_error_bars_and_subplot(self) -> None:
        fig = Figure(360, 820, rows=1, cols=2, background="white")
        ax0 = fig.subplot(0, 0, yscale="log")
        ax0.easyAxes(directed=False, grid=True)
        ax0.addBarPlot([1, 2, 3, 4], [12, 140, 1800, 9500], label="Requests")
        ax0.addAxisLabels("Tier", "Count (log)")

        ax1 = fig.subplot(0, 1, xscale="log", yscale="log")
        xs = np.geomspace(1.0, 100.0, 10)
        ys = 5.0 * (xs ** 0.8)
        ax1.easyAxes(directed=False, grid=True)
        ax1.addFillBetween(xs, ys * 0.6, ys * 1.5, opacity=0.2, label="Band")
        # Include an error bar whose symmetric lower bound dips <= 0:
        ax1.addErrorBars([2.0, 20.0], [8.0, 55.0], yerr=[12.0, 15.0])
        ax1.addPlot(xs, ys, label="Fit")
        ax1.addLegend()

        svg = fig.toSvg()
        _parse_svg(svg)
        self.assertGreater(ax0._y, 0.0)
        self.assertGreater(ax1._y, 0.0)

    def test_log_legend_compass_positions_and_dark_figure_title_color(self) -> None:
        # 1) On a multi-decade log-y plot, SW must actually sit in the lower-left (not upper-left!)
        # and auto must choose NE when curves occupy top-left to bottom-right:
        p = Plot(340, 580, yscale="log", y_range=(1e-3, 1.0), x_range=(0, 80))
        p.easyAxes(directed=False, grid=True)
        p.addPlot([0, 20, 40], [0.95, 0.1, 0.004], label="Curve A")
        p.addPlot([0, 30, 60], [0.98, 0.2, 0.005], label="Curve B")
        _, sw_y = p._computeCompassLegendPosition(120, 48, "SW")
        _, nw_y = p._computeCompassLegendPosition(120, 48, "NW")
        self.assertGreater(sw_y, nw_y + 80.0)
        p.addLegend(anchor="auto")
        self.assertEqual(p._last_legend_anchor, "NE")

        # 2) Dark-theme Figure title must inherit style.ink_color rather than defaulting to black:
        dark_st = PlotStyle.theme("neon", ink_color="#e2e8f0", grid_color="#334155")
        fig = Figure(300, 500, rows=1, cols=1, title="Dark Mode Title", style=dark_st, background="#0f172a")
        ax = fig.subplot(0, 0)
        ax.easyAxes(directed=False)
        ax.addPlot([1, 2, 3], [2, 4, 3])
        svg = fig.toSvg()
        root = _parse_svg(svg)
        title_els = [el for el in root.iter() if el.tag.endswith("text") and "Dark Mode Title" in "".join(el.itertext())]
        self.assertEqual(len(title_els), 1)
        self.assertEqual(title_els[0].attrib.get("fill"), "#e2e8f0")

    def test_dataframe_plots_log_axes(self) -> None:
        df = {
            "group": ["A"] * 5 + ["B"] * 5,
            "n": [10, 100, 1000, 10000, 100000] * 2,
            "latency_ms": [0.4, 1.3, 4.5, 16.0, 62.0, 0.8, 2.1, 6.8, 22.0, 85.0],
        }
        dp = DataFramePlots(
            df,
            keys="group",
            x="n",
            y="latency_ms",
            kind="line+markers",
            xscale="log",
            yscale="log",
            sharey=True,
        )
        html = dp.toHtml(compress=False)
        self.assertIn("10\u2075", html)


class CandlestickPlotTests(unittest.TestCase):
    def test_candlestick_auto_range_doji_and_hollow_up(self) -> None:
        xs = [1, 2, 3, 4, 5]
        opens = [102.0, 106.5, 105.0, 105.0, 108.0]
        highs = [108.0, 107.5, 109.0, 107.0, 112.5]
        lows = [100.5, 103.0, 104.0, 103.5, 107.0]
        closes = [106.5, 104.0, 108.2, 105.0, 111.0]  # index 3 is a doji (open == close)
        dates = ["Mon", "Tue", "Wed", "Thu", "Fri"]

        p = Plot(360, 660, style=PlotStyle.theme("ocean", base_size=13), background="white")
        p.easyAxes(directed=False, grid=True)
        p.addCandlestick(
            xs,
            opens,
            highs,
            lows,
            closes,
            hollow_up=True,
            labels=dates,
            label="ACME",
        )
        # Overlaying moving-average lines or bands on the same x indices must NOT blow out x_range to 10:
        p.addPlot(xs, [103.0, 104.5, 106.0, 105.5, 108.5], label="SMA")
        p.addAxisLabels("Session", "Price ($)")
        p.addTitle("ACME Daily OHLC")
        p.addLegend()

        # Auto x-range stays tightly padded around [1, 5] -> [0.4, 5.6], and y-range stays above 90:
        self.assertAlmostEqual(p._x, 0.4, places=4)
        self.assertAlmostEqual(p.x_, 5.6, places=4)
        self.assertGreater(p._y, 90.0)
        self.assertLessEqual(p._y, 100.5)
        self.assertGreaterEqual(p.y_, 112.5)

        svg = p.toSvg()
        root = _parse_svg(svg)
        text_nodes = [(el.text or "").strip() for el in root.iter() if el.tag.endswith("text")]
        # Categorical labels replace easyAxes's automatic numeric x-ticks ("1".."5"):
        self.assertIn("Mon", text_nodes)
        self.assertNotIn("1", text_nodes)
        self.assertNotIn("2", text_nodes)
        self.assertIn("ACME", svg)
        self.assertIn('fill="white" stroke="#16a34a"', svg)  # hollow_up candle body
        self.assertIn("ACME \u00b7 Mon", svg)
        self.assertIn("open:", svg)
        self.assertIn("close:", svg)

    def test_dataframe_plots_candlestick_kind(self) -> None:
        df = {
            "ticker": ["NVDA"] * 4 + ["AAPL"] * 4,
            "day": ["2026-03-01", "2026-03-02", "2026-03-03", "2026-03-04"] * 2,
            "open": [120.0, 123.5, 121.0, 125.0, 210.0, 212.0, 211.5, 209.0],
            "high": [124.5, 125.0, 126.0, 129.0, 213.5, 214.0, 212.5, 213.0],
            "low": [119.0, 120.5, 120.0, 124.0, 208.5, 210.0, 208.0, 208.5],
            "close": [123.5, 121.0, 125.0, 128.2, 212.0, 211.5, 209.0, 212.4],
        }
        dp = DataFramePlots(
            df,
            keys="ticker",
            x="day",
            kind="candlestick",
            open="open",
            high="high",
            low="low",
            close="close",
            ylabel="Price (USD)",
        )
        html = dp.toHtml(compress=False)
        self.assertIn("NVDA", html)
        self.assertIn("open:", html)


class ContourPlotTests(unittest.TestCase):
    def test_marching_squares_watertight_saddle_and_bands(self) -> None:
        xs = np.linspace(-2.0, 2.0, 31)
        ys = np.linspace(-2.0, 2.0, 29)
        X, Y = np.meshgrid(xs, ys)
        # Saddle surface z = x^2 - y^2 exercises opposing-corner saddle disambiguation:
        Z = X ** 2 - Y ** 2
        z_min, z_max = float(Z.min()), float(Z.max())
        levels = auto_contour_levels(z_min, z_max, 9)
        bounds = [z_min, *levels, z_max]
        bands = list(zip(bounds[:-1], bounds[1:]))
        band_polys = marching_squares_bands(xs, ys, Z, bands)
        self.assertEqual(len(band_polys), len(bands))
        # Total covered area across all bands must equal the full domain rectangle (4 * 4 = 16):
        total_area = 0.0
        for polys in band_polys:
            for poly in polys:
                arr = np.asarray(poly, dtype=float)
                x_p, y_p = arr[:, 0], arr[:, 1]
                area = 0.5 * abs(float(np.dot(x_p, np.roll(y_p, -1)) - np.dot(y_p, np.roll(x_p, -1))))
                total_area += area
        self.assertAlmostEqual(total_area, 16.0, places=3)

        line_map = marching_squares_lines(xs, ys, Z, [0.0, 0.5, -0.5])
        self.assertEqual(len(line_map), 3)
        self.assertTrue(all(len(polylines) >= 2 for polylines in line_map))

    def test_contour_filled_and_labeled_isolines_svg(self) -> None:
        xs = np.linspace(-3.0, 3.0, 45)
        ys = np.linspace(-2.5, 2.5, 40)

        p = Plot(400, 620, style=PlotStyle.scaled(13), background="white")
        # Callable z(X, Y) with filled=True + colorbar, overlaid with inline-labeled contour lines:
        fn = lambda X, Y: np.exp(-(X ** 2 + Y ** 2) / 2.2) - 0.55 * np.exp(-((X - 1.2) ** 2 + (Y + 0.8) ** 2) / 0.9)
        p.addContour(
            xs,
            ys,
            fn,
            levels=14,
            filled=True,
            cmap="coolwarm",
            colorbar=True,
            colorbar_label="Potential \u03a6",
        )
        p.addContour(
            xs,
            ys,
            fn,
            levels=[-0.3, -0.1, 0.2, 0.5, 0.8],
            filled=False,
            colors="#0f172a",
            thickness=1.2,
            dashed="negative",
            inline_labels=True,
        )
        p.easyAxes(directed=False, grid=False)
        p.addAxisLabels("x", "y")
        p.addTitle("Filled Iso-Band & Labeled Iso-Line Contours")

        svg = p.toSvg()
        _parse_svg(svg)
        self.assertIn("linearGradient", svg)  # colorbar gradient
        self.assertIn("sf-contour-band", svg)
        self.assertIn("Potential \u03a6", svg)
        self.assertIn("stroke-dasharray", svg)  # negative contour lines dashed

        # White inline contour labels must receive a contrasting dark halo (never white-on-white):
        p_white = Plot(320, 480, background="white")
        p_white.addContour(xs, ys, fn, levels=12, filled=True, cmap="viridis")
        p_white.addContour(xs, ys, fn, levels=[0.2, 0.5], filled=False, color="white", inline_labels=True)
        svg_w = p_white.toSvg()
        _parse_svg(svg_w)
        self.assertIn('fill="white" stroke="#0f172a"', svg_w)


class HistogramAndEcdfTests(unittest.TestCase):
    def test_histogram_modes_kde_and_log_bins(self) -> None:
        rng = np.random.default_rng(123)
        a = rng.normal(0.0, 1.0, 300)
        b = rng.normal(1.8, 0.8, 300)

        p = Plot(360, 640, style=PlotStyle.theme("vibrant", base_size=13), background="white")
        p.easyAxes(directed=False, grid=True)
        p.addHistogram(a, bins="auto", histtype="stepfilled", opacity=0.35, kde=True, kde_label="Control KDE", label="Control")
        p.addHistogram(b, bins=20, histtype="step", thickness=2.2, kde=True, label="Treatment")
        p.addAxisLabels("Response", "Count")
        p.addLegend()
        svg = p.toSvg()
        _parse_svg(svg)
        self.assertIn("Control", svg)
        self.assertIn("Control KDE", svg)

        # Log-scaled x-axis histogram automatically uses geometric bins:
        log_samples = rng.lognormal(mean=2.0, sigma=1.1, size=400)
        p_log = Plot(340, 600, xscale="log", background="white")
        p_log.easyAxes(directed=False, grid=True)
        p_log.addHistogram(log_samples, bins=16, kde=True, label="File sizes")
        svg_log = p_log.toSvg()
        _parse_svg(svg_log)
        self.assertGreater(p_log._x, 0.0)

        # Large-N fast binned KDE path (> 4000 samples):
        gx, gy, bw = gaussian_kde_1d(rng.normal(0.0, 1.0, 6000), cut=3.5)
        self.assertGreater(bw, 0.0)
        self.assertEqual(gx.shape, gy.shape)
        self.assertAlmostEqual(float(np.trapezoid(gy, gx)), 1.0, places=2)

    def test_ecdf_and_ccdf_survival_curve(self) -> None:
        rng = np.random.default_rng(7)
        s1 = rng.exponential(scale=12.0, size=180)
        s2 = rng.exponential(scale=20.0, size=180)

        p = Plot(350, 620, yscale="log", background="white")
        p.easyAxes(directed=False, grid=True)
        p.addEcdf(s1, complementary=True, label="Baseline tail")
        p.addEcdf(s2, complementary=True, label="Heavy tail")
        p.addAxisLabels("Latency (ms)", "P(X > x)")
        p.addLegend()
        svg = p.toSvg()
        _parse_svg(svg)
        self.assertIn("P(X &gt; x)", svg)
        self.assertIn("Baseline tail", svg)
        self.assertIn("10\u207b\u00b2", svg)  # 10⁻² log tick

    def test_dataframe_plots_histogram_and_ecdf(self) -> None:
        rng = np.random.default_rng(99)
        rows_region: list[str] = []
        rows_policy: list[str] = []
        rows_val: list[float] = []
        for reg in ("North", "South"):
            for pol, mu in (("Base", 25.0), ("Opt", 19.0)):
                vals = rng.normal(mu, 4.0, 80)
                rows_region.extend([reg] * 80)
                rows_policy.extend([pol] * 80)
                rows_val.extend(vals.tolist())
        df = {"region": rows_region, "policy": rows_policy, "lead_time": rows_val}

        dp_hist = DataFramePlots(df, keys="region", y="lead_time", hue="policy", kind="histogram", kde=True, sharey=True)
        dp_ecdf = DataFramePlots(df, keys="region", x="lead_time", hue="policy", kind="ecdf")
        rep = HtmlReport("Distribution Explorer")
        rep.addFigure(dp_hist, caption="Lead-time histogram with KDE")
        rep.addFigure(dp_ecdf, caption="Empirical CDF")
        html = rep.toHtml(compress=False)
        self.assertIn("Lead-time histogram with KDE", html)
        self.assertIn("Empirical CDF", html)


class ViolinPlotTests(unittest.TestCase):
    def test_violin_symmetric_half_raincloud_and_log_y(self) -> None:
        rng = np.random.default_rng(2026)
        groups = [
            rng.normal(24.0, 3.5, 90),
            np.concatenate([rng.normal(20.0, 2.0, 55), rng.normal(31.0, 2.2, 45)]),  # bimodal!
            rng.lognormal(3.2, 0.25, 90),
        ]

        p = Plot(380, 680, style=PlotStyle.theme("nord", base_size=13), background="white")
        p.easyAxes(directed=False, grid=True)
        p.addViolinPlot(
            groups,
            color="cycle",
            side="right",
            show_box=True,
            show_means=True,
            show_points=True,
            labels=["Gaussian", "Bimodal", "Skewed"],
            label="Cohort",
        )
        p.addAxisLabels("Distribution Type", "Response (ms)")
        p.addTitle("Half-Violin Raincloud Summary")
        svg = p.toSvg()
        root = _parse_svg(svg)
        text_nodes = [(el.text or "").strip() for el in root.iter() if el.tag.endswith("text")]
        self.assertIn("Bimodal", text_nodes)
        # Numeric x-ticks ("1", "2", "3") from easyAxes must NOT overlap categorical labels!
        self.assertNotIn("1", text_nodes)
        self.assertNotIn("2", text_nodes)
        self.assertNotIn("3", text_nodes)
        self.assertIn("median:", svg)

        # Log-y symmetric violins:
        p_log = Plot(340, 580, yscale="log", background="white")
        p_log.easyAxes(directed=False, grid=True)
        p_log.addViolinPlot(
            [rng.lognormal(2.0, 0.6, 80), rng.lognormal(3.5, 0.7, 80)],
            side="both",
            labels=["Tier 1", "Tier 2"],
        )
        svg_log = p_log.toSvg()
        _parse_svg(svg_log)
        self.assertGreater(p_log._y, 0.0)


if __name__ == "__main__":
    unittest.main()
