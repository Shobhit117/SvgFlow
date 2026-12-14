import re
import unittest

from svgflow import DataFramePlots, Plot
from svgflow.text_metrics import text_width


class LegendTests(unittest.TestCase):
    def _legend_width(self, label: str) -> float:
        plot = Plot(100, 100)
        plot.addPlot([0, 1], [0, 1], label=label)
        plot.addLegend(position=(10, 10))
        rectangle = plot.contents[-3]
        match = re.search(r'width="([0-9.]+)"', rectangle)
        self.assertIsNotNone(match)
        return float(match.group(1))

    def test_legend_width_depends_on_glyphs_not_character_count(self):
        self.assertGreater(self._legend_width("WWWW"), self._legend_width("iiii"))

    def test_legend_uses_measured_width_and_matching_font(self):
        label = "A wide legend"
        width = self._legend_width(label)
        self.assertAlmostEqual(width, text_width(label, 16) + 0.56 * 16 + 20, places=4)

        plot = Plot(100, 100)
        plot.addPlot([0, 1], [0, 1], label=label)
        plot.addLegend(position=(10, 10))
        legend_text = plot.contents[-2]
        self.assertIn('font-family="Helvetica, Arial, sans-serif"', legend_text)
        self.assertIn('lengthAdjust="spacingAndGlyphs"', legend_text)

    def test_auto_prefers_ne_when_top_right_is_clear(self):
        plot = Plot(400, 600, x_range=(0, 10), y_range=(0, 10))
        plot.addPlot([0, 5, 10], [9.2, 3.0, 0.8], label="decay")
        plot.addLegend()
        self.assertEqual(plot._last_legend_anchor, "NE")

    def test_auto_avoids_two_point_rising_diagonal_segment(self):
        plot = Plot(400, 600, x_range=(0, 10), y_range=(0, 10))
        # Only 2 vertices: segment-vs-box intersection must catch NE & SW
        plot.addPlot([0, 10], [0, 10], label="y = x")
        plot.addLegend(anchor="auto")
        self.assertEqual(plot._last_legend_anchor, "NW")

    def test_auto_finds_open_sw_corner_around_bubbles_and_scatter(self):
        plot = Plot(400, 600, x_range=(0, 10), y_range=(0, 10))
        # Occupy NE, NW, and SE corners with bubbles/markers; leave SW clear
        plot.addBubblePlot([9.0, 1.0, 9.0], [9.0, 9.0, 1.0], [30, 30, 30], label="clusters")
        plot.addLegend()
        self.assertEqual(plot._last_legend_anchor, "SW")

    def test_auto_selects_mid_top_valley_between_tall_bars(self):
        plot = Plot(400, 600, x_range=(0, 10), y_range=(0, 10))
        # Tall bars on left (occupies NW, W, SW) and right (occupies NE, E, SE),
        # short bar in center (occupies S, leaves N completely clear).
        plot.addBarPlot([1.0, 5.0, 9.0], [9.6, 1.2, 9.6], bar_width=85, label="load")
        plot.addLegend()
        self.assertEqual(plot._last_legend_anchor, "N")

    def test_auto_avoids_fill_between_band(self):
        plot = Plot(400, 600, x_range=(0, 10), y_range=(0, 10))
        xs = [0, 2.5, 5.0, 7.5, 10.0]
        lo = [0.0, 2.0, 4.5, 7.0, 8.5]
        hi = [1.5, 3.5, 6.0, 8.8, 10.0]
        plot.addFillBetween(xs, lo, hi, opacity=0.25)
        plot.addPlot(xs, [0.5 * (a + b) for a, b in zip(lo, hi)], label="mean")
        plot.addLegend()
        self.assertIn(plot._last_legend_anchor, ("NW", "SE"))

    def test_auto_minimizes_overlap_when_all_positions_collide(self):
        plot = Plot(400, 600, x_range=(0, 10), y_range=(0, 10))
        # Heavy blocks everywhere except a tiny grazing marker in SE
        for cx, cy in ((1, 9), (5, 9), (9, 9), (1, 5), (9, 5), (1, 1), (5, 1)):
            plot.addBubblePlot([cx], [cy], [100], size_range=(28, 30))
        plot.addScatterPlot([9.4], [0.6], marker_scale=0.5, label="tiny")
        plot.addLegend()
        self.assertEqual(plot._last_legend_anchor, "SE")

    def test_dataframe_plots_defaults_to_auto_per_panel(self):
        rows = [
            {"run": "rising", "x": 0.0, "y1": 0.0, "y2": 0.1},
            {"run": "rising", "x": 10.0, "y1": 9.8, "y2": 9.9},
            {"run": "falling", "x": 0.0, "y1": 9.8, "y2": 9.9},
            {"run": "falling", "x": 10.0, "y1": 0.0, "y2": 0.1},
        ]
        dp = DataFramePlots(rows, keys="run", x="x", y=["y1", "y2"])
        self.assertEqual(dp.legend, "auto")
        panels = {p.key[0]: p.canvas for p in dp.panels()}
        self.assertEqual(panels["falling"]._last_legend_anchor, "NE")
        self.assertEqual(panels["rising"]._last_legend_anchor, "NW")


if __name__ == "__main__":
    unittest.main()
