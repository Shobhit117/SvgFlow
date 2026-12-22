import re
import unittest
import warnings

from svgflow import Figure, Plot, PlotStyle
from svgflow.text_metrics import text_width


def _translate(svg_element: str) -> tuple[float, float]:
    match = re.search(r'translate\(([-0-9.]+) ([-0-9.]+)\)', svg_element)
    return float(match.group(1)), float(match.group(2))


class TickSpacingTests(unittest.TestCase):
    def test_x_tick_gap_scales_with_font_size(self):
        for size in (10, 20):
            p = Plot(300, 300, origin=(50, 250), margins=(20, 20))
            p.addTicksX([(0.5, "a")], text_size=size, notch_length=10)
            _, y = _translate(p.contents[0])
            self.assertAlmostEqual(y, 250 + 5 + 0.35 * size, places=3)

    def test_y_tick_label_ends_left_of_notch(self):
        p = Plot(300, 300, origin=(80, 250), margins=(20, 20))
        p.addTicksY([(0.5, "123")], text_size=16, notch_length=10)
        x, _ = _translate(p.contents[0])
        self.assertAlmostEqual(x, 80 - 5 - 0.35 * 16, places=3)
        self.assertIn('text-anchor="end"', p.contents[0])

    def test_rotated_x_ticks_are_anchored_at_the_tick(self):
        p = Plot(300, 300, origin=(50, 250), margins=(20, 20))
        p.addTicksX([(0.5, "label")], rotation=-45, grid=False)
        self.assertIn('text-anchor="end"', p.contents[0])
        n = len(p.contents)
        p.addTicksX([(0.5, "label")], rotation=45, grid=False)
        self.assertIn('text-anchor="start"', p.contents[n])

    def test_y_axis_label_clears_the_widest_tick_label(self):
        style = PlotStyle()
        p = Plot(400, 400, origin=(150, 350), margins=(20, 20), style=style)
        p.addTicksY([(0.0, "0"), (1.0, "1,000,000")], notch_length=10)
        p.addAxisLabels(ylabel="Y")
        x, _ = _translate(p.contents[-1])
        widest = text_width("1,000,000", style.tick_size)
        # centre line = axis - (notch/2 + tick pad + widest + label pad + half label height)
        expected = 150 - (5 + 0.35 * 16 + widest + 0.5 * 16 + 0.5 * 16)
        self.assertAlmostEqual(x, expected, places=2)

    def test_x_axis_label_sits_below_tick_labels(self):
        p = Plot(400, 400, origin=(60, 300), margins=(20, 20))
        p.addTicksX([(0.5, "a")], notch_length=10)
        p.addAxisLabels(xlabel="X")
        _, y = _translate(p.contents[-1])
        self.assertAlmostEqual(y, 300 + 5 + 0.35 * 16 + 16 + 0.5 * 16, places=3)

    def test_label_outside_canvas_warns(self):
        p = Plot(200, 200, origin=(60, 190), margins=(20, 20))
        p.addTicksX([(0.5, "a")])
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            p.addAxisLabels(xlabel="X")
        self.assertTrue(any("below the canvas" in str(w.message) for w in caught))


class AutoMarginTests(unittest.TestCase):
    def test_auto_margins_grow_with_fonts_and_tick_width(self):
        small = Plot(400, 600, origin="auto", margins="auto", style=PlotStyle.scaled(10))
        large = Plot(400, 600, origin="auto", margins="auto", style=PlotStyle.scaled(20))
        self.assertLess(small.O_x, large.O_x)
        self.assertGreater(small.O_y, large.O_y)
        self.assertLess(small.m_y, large.m_y)
        wide = Plot(400, 600, origin="auto", margins="auto", y_range=(0, 100000))
        narrow = Plot(400, 600, origin="auto", margins="auto", y_range=(0, 1))
        self.assertGreater(wide.O_x, narrow.O_x)

    def test_extra_margins_are_added(self):
        base = Plot(400, 600, origin="auto", margins="auto")
        more = Plot(400, 600, origin="auto", margins="auto", extra_margins=(1, 2, 3, 4))
        self.assertAlmostEqual(more.O_x - base.O_x, 1)
        self.assertAlmostEqual(base.O_y - more.O_y, 2)
        self.assertAlmostEqual(more.m_x - base.m_x, 3)
        self.assertAlmostEqual(more.m_y - base.m_y, 4)

    def test_auto_is_default_and_none_restores_legacy(self):
        self.assertEqual(Plot(400, 600).O_x, Plot(400, 600, origin="auto", margins="auto").O_x)
        p = Plot(100, 200, origin=None, margins=None)
        self.assertEqual((p.O_x, p.O_y, p.m_x, p.m_y), (30, 85, 20, 10))

    def test_too_small_canvas_falls_back_with_warning(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            p = Plot(40, 40)
        self.assertTrue(any("too small" in str(w.message) for w in caught))
        self.assertEqual((p.O_x, p.O_y, p.m_x, p.m_y), (6, 34, 4, 4))


class FigureTests(unittest.TestCase):
    def test_grid_geometry(self):
        fig = Figure(220, 330, rows=2, cols=3, padding=10, wspace=5, hspace=0)
        # cell width = (330 - 20 - 10) / 3 = 100, cell height = (220 - 20) / 2 = 100
        self.assertEqual(fig.cellBox(0, 0), (10, 10, 100, 100))
        self.assertEqual(fig.cellBox(1, 2), (220, 110, 100, 100))
        self.assertEqual(fig.cellBox(0, 1, rowspan=2, colspan=2), (115, 10, 205, 200))

    def test_ratios(self):
        fig = Figure(100, 400, rows=1, cols=2, padding=0, wspace=0, width_ratios=(1, 3))
        self.assertEqual(fig.cellBox(0, 0)[2], 100)
        self.assertEqual(fig.cellBox(0, 1)[2], 300)

    def test_subplot_sizes_and_overlap(self):
        fig = Figure(600, 900, rows=2, cols=2)
        ax = fig.subplot(0, 0, colspan=2)
        x, y, w, h = fig.cellBox(0, 0, colspan=2)
        self.assertEqual((ax.width, ax.height), (w, h))
        with self.assertRaises(ValueError):
            fig.subplot(0, 1)
        with self.assertRaises(IndexError):
            fig.subplot(2, 0)

    def test_subplots_share_aligned_plot_areas(self):
        fig = Figure(600, 900, rows=2, cols=2)
        axes = fig.subplots()
        origins = {(a.O_x, a.O_y, a.m_x, a.m_y) for row in axes for a in row}
        self.assertEqual(len(origins), 1)

    def test_render_translates_and_uniquifies_ids(self):
        fig = Figure(400, 800, rows=1, cols=2, title="T")
        for c in range(2):
            ax = fig.subplot(0, c)
            ax.addLine(0, 0, 10, 10, directed=True)
            ax.addScatterPlot([0.5], [0.5], marker_type="cross")
        fig.addText("annotation", 10, 10)
        svg = fig.toSvg()
        for i in range(2):
            self.assertIn(f'id="sp{i}_arrow"', svg)
            self.assertIn(f'xlink:href="#sp{i}_cross"', svg)
        self.assertNotIn('id="arrow"', svg)
        x1, _, _, _ = fig.cellBox(0, 1)
        self.assertIn(f'<g transform="translate({x1:.2f}', svg)
        # Figure-level content added after the subplots is drawn on top of them.
        self.assertGreater(svg.index("annotation"), svg.rindex("sp1_cross"))

    def test_map_to_figure(self):
        fig = Figure(400, 800, rows=1, cols=2)
        fig.subplot(0, 0)
        ax = fig.subplot(0, 1, x_range=(0, 10), y_range=(0, 10))
        x, y, _, _ = fig.cellBox(0, 1)
        lx, ly = ax.mapToCanvas(5, 5)
        self.assertEqual(fig.mapToFigure(ax, 5, 5), (x + lx, y + ly))
        with self.assertRaises(KeyError):
            fig.mapToFigure(Plot(10, 10, origin=None, margins=None), 0, 0)

    def test_axis_arrowheads_clear_max_ticks_and_grid(self):
        for arrow_style in ("curved", "open", "triangle", "stealth"):
            for thickness in (1, 2, 4):
                p = Plot(400, 600, style=PlotStyle.scaled(14), extra_margins=(0, 0, 12, 12))
                p.easyAxes(thickness=thickness, grid=True, arrow_style=arrow_style)
                head_len = p._arrowLength(thickness, 1, arrow_style)
                x_tip = p.width - p.m_x + p._axisOverhang(True, thickness, 1, arrow_style)
                y_tip = p.m_y - p._axisOverhang(True, thickness, 1, arrow_style)
                # Rear of the arrowhead is at tip - head_len == plot boundary + axis_gap.
                self.assertAlmostEqual((x_tip - head_len) - (p.width - p.m_x), p.style.axis_gap)
                self.assertAlmostEqual(p.m_y - (y_tip + head_len), p.style.axis_gap)
                self.assertGreater(p.style.axis_gap, 0)

    def test_auto_margins_keep_directed_axes_on_canvas(self):
        p = Plot(300, 500, style=PlotStyle(outer_pad=2))
        x_end = p.width - p.m_x + p._axisOverhang(True, 2)
        y_end = p.m_y - p._axisOverhang(True, 2)
        self.assertLessEqual(x_end, p.width)
        self.assertGreaterEqual(y_end, 0)

    def test_axes_warn_when_explicit_margins_clip_arrowheads(self):
        p = Plot(300, 500, origin=(60, 250), margins=(5, 5))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            p.addAxes(thickness=2, directed=True)
        self.assertTrue(any("arrowheads extend past the canvas" in str(w.message) for w in caught))


class ColorCycleAndThemeTests(unittest.TestCase):
    def test_series_cycle_through_palette_when_color_omitted(self):
        style = PlotStyle.theme("vibrant", base_size=14)
        p = Plot(300, 400, style=style)
        p.addPlot([0, 1], [0, 1], label="line")
        p.addScatterPlot([0.5], [0.5], label="pts")
        p.addBarPlot([0.5], [0.8], label="bar")
        self.assertEqual([item[1]["color"] for item in p.legend_items], list(style.palette[:3]))

    def test_explicit_color_does_not_advance_automatic_cycle(self):
        p = Plot(300, 400, style=PlotStyle(palette=("red", "green", "blue")))
        p.addPlot([0, 1], [0, 1], label="auto1")
        p.addPlot([0, 1], [1, 0], color="black", label="manual")
        p.addPlot([0, 1], [0.5, 0.5], label="auto2")
        self.assertEqual([item[1]["color"] for item in p.legend_items], ["red", "black", "green"])

    def test_next_color_and_reset_colors(self):
        p = Plot(200, 200, style=PlotStyle(palette=("#111111", "#222222")))
        self.assertEqual(p.nextColor(), "#111111")
        self.assertEqual(p.nextColor(), "#222222")
        self.assertEqual(p.nextColor(), "#111111")  # wraps around
        p.resetColors()
        self.assertEqual(p.nextColor(), "#111111")

    def test_invalid_palette_raises(self):
        with self.assertRaises(ValueError):
            PlotStyle(palette="unknown_palette")
        with self.assertRaises(ValueError):
            PlotStyle(palette=())
        with self.assertRaises(ValueError):
            PlotStyle.theme("unknown_theme")


class PlotAndFigureAutomationTests(unittest.TestCase):
    def test_auto_ranges_irrespective_of_axes_order(self):
        import xml.etree.ElementTree as ET

        # 1) easyAxes BEFORE series, followed by multiple series, error bars and HLine
        p1 = Plot(340, 560)
        p1.easyAxes(grid=True)
        p1.addPlot([10, 25, 35], [120, 480, 310], label="s1")
        p1.addPlot([15, 45], [80, 910], label="s2")
        p1.addErrorBars([45], [910], yerr=50)
        p1.addHLine(980, label="cap")
        p1.addAxisLabels("Lead time", "Demand")
        p1.addTitle("Auto-ranged regardless of call order")
        p1.addLegend()
        svg1 = p1.toSvg()
        ET.fromstring(svg1)
        self.assertLessEqual(p1._x, 10.0)
        self.assertGreaterEqual(p1.x_, 45.0)
        self.assertLessEqual(p1._y, 80.0)
        self.assertGreaterEqual(p1.y_, 980.0)
        self.assertIn(">1000<", svg1)

        # 2) Series BEFORE easyAxes produces identical resolved ranges and left margin
        p2 = Plot(340, 560)
        p2.addPlot([10, 25, 35], [120, 480, 310], label="s1")
        p2.addPlot([15, 45], [80, 910], label="s2")
        p2.addErrorBars([45], [910], yerr=50)
        p2.addHLine(980, label="cap")
        p2.easyAxes(grid=True)
        p2.addAxisLabels("Lead time", "Demand")
        p2.addTitle("Auto-ranged regardless of call order")
        p2.addLegend()
        self.assertEqual((p1._x, p1.x_, p1._y, p1.y_), (p2._x, p2.x_, p2._y, p2.y_))
        self.assertAlmostEqual(p1.O_x, p2.O_x, places=2)

    def test_auto_bar_width_dense_sparse_and_grouped(self):
        import re
        import xml.etree.ElementTree as ET

        # Dense 40-bin PMF -> narrow non-overlapping bars
        p_dense = Plot(320, 560)
        xs_dense = list(range(40))
        ys_dense = [float((i % 7) + 1) for i in xs_dense]
        p_dense.easyAxes(directed=False)
        p_dense.addBarPlot(xs_dense, ys_dense)
        svg_dense = p_dense.toSvg()
        ET.fromstring(svg_dense)
        dense_widths = [float(w) for w in re.findall(r'<rect[^>]*\swidth="([0-9.]+)"[^>]*class="sf-mark"', svg_dense)]
        self.assertEqual(len(dense_widths), 40)
        pitch_dense = abs(p_dense.mapToCanvas(1, 0)[0] - p_dense.mapToCanvas(0, 0)[0])
        self.assertLess(dense_widths[0], pitch_dense)

        # Sparse 3-bar chart -> zero-anchored y_range, padded x_range, capped reasonable width
        p_sparse = Plot(320, 560)
        p_sparse.addBarPlot([1, 2, 3], [12, 26, 19])
        p_sparse.easyAxes(directed=False)
        svg_sparse = p_sparse.toSvg()
        sparse_widths = [float(w) for w in re.findall(r'<rect[^>]*\swidth="([0-9.]+)"[^>]*class="sf-mark"', svg_sparse)]
        self.assertEqual(p_sparse._y, 0.0)
        self.assertLessEqual(p_sparse._x, 0.5)
        self.assertGreaterEqual(p_sparse.x_, 3.5)
        self.assertGreater(sparse_widths[0], dense_widths[0] * 2.0)
        self.assertLessEqual(sparse_widths[0], 68.0)

        # Grouped 2-series bar chart -> second series replays pooled spacing so bars do not collide
        p_grp = Plot(320, 560)
        p_grp.easyAxes(directed=False)
        p_grp.addBarPlot([0.82, 1.82, 2.82], [10, 20, 15], label="A")
        p_grp.addBarPlot([1.18, 2.18, 3.18], [14, 18, 22], label="B")
        svg_grp = p_grp.toSvg()
        grp_root = ET.fromstring(svg_grp)
        grp_rects = []
        for el in grp_root.iter():
            if el.tag.endswith("rect") and "sf-mark" in el.attrib.get("class", ""):
                m_tr = re.search(r"translate\(([0-9.+-]+)", el.attrib.get("transform", ""))
                rx = float(m_tr.group(1)) if m_tr else float(el.attrib.get("x", 0.0))
                grp_rects.append((rx, float(el.attrib["width"])))
        self.assertEqual(len(grp_rects), 6)
        x_a, w_a = grp_rects[0]
        x_b, w_b = grp_rects[3]
        self.assertAlmostEqual(w_a, w_b, places=2)
        self.assertLess(x_a + w_a, x_b)

    def test_auto_boxplot_and_gantt_sizing_and_ranges(self):
        import xml.etree.ElementTree as ET

        p_box = Plot(340, 560)
        p_box.addBoxPlot([[10, 12, 15, 19], [22, 25, 29, 34]], labels=["Control", "Treatment"])
        p_box.addAxes(directed=False)
        self.assertAlmostEqual(p_box._x, 0.4, places=4)
        self.assertAlmostEqual(p_box.x_, 2.6, places=4)
        self.assertLessEqual(p_box._y, 10.0)
        self.assertGreaterEqual(p_box.y_, 34.0)
        ET.fromstring(p_box.toSvg())

        p_gantt = Plot(320, 620)
        p_gantt.addGantt([("Design & Architecture", 0, 4), ("Implementation", 3, 9), ("Launch", 9, 12)])
        p_gantt.addAxes(directed=False)
        self.assertEqual((p_gantt._y, p_gantt.y_), (0.0, 3.0))
        self.assertLessEqual(p_gantt._x, 0.0)
        self.assertGreaterEqual(p_gantt.x_, 12.0)
        self.assertGreater(p_gantt.O_x, 120.0)
        ET.fromstring(p_gantt.toSvg())

    def test_latex_title_and_axis_labels_auto_margins(self):
        from unittest.mock import patch
        import xml.etree.ElementTree as ET

        base = Plot(320, 520)
        base_my = base.m_y
        base_ox = base.O_x
        base_oy = base.O_y

        with patch("svgflow.canvas.tex2svg", return_value=('<rect width="200" height="72"/>', 200.0, 72.0)):
            # Pre-data setup expands top, left and bottom margins for tall LaTeX equations
            p = Plot(320, 520)
            p.easyAxes(directed=False)
            p.addAxisLabels(r"\sum_{k=1}^n x_k", r"\frac{\partial \mathcal{L}}{\partial \theta}", xlatex=True, ylatex=True)
            p.addTitle(r"\int_0^\infty e^{-x^2}\,dx", latex=True)
            p.addPlot([0, 10], [0, 50])
            self.assertGreater(p.m_y, base_my + 15.0)
            self.assertGreater(p.O_x, base_ox + 15.0)
            self.assertGreater(p.height - p.O_y, (320 - base_oy) + 15.0)
            ET.fromstring(p.toSvg())

            # Post-data LaTeX title/labels expand canvas bounds so nothing clips
            p_post = Plot(320, 520, x_range=(0, 10), y_range=(0, 10))
            p_post.addPlot([0, 10], [0, 10])
            p_post.addTitle(r"\frac{A}{B}", size=28, latex=True)
            self.assertGreater(p_post._top_shift_y, 0.0)
            ET.fromstring(p_post.toSvg())

    def test_figure_auto_spacing_and_plot_box_alignment(self):
        import xml.etree.ElementTree as ET

        # Font-scaled auto spacing
        fig_small = Figure(500, 900, rows=2, cols=2, style=PlotStyle.scaled(10))
        fig_large = Figure(500, 900, rows=2, cols=2, style=PlotStyle.scaled(22))
        self.assertGreater(fig_large.padding, fig_small.padding)
        self.assertGreater(fig_large.wspace, fig_small.wspace)
        self.assertGreater(fig_large.hspace, fig_small.hspace)

        # 2x2 grid with disparate y-tick widths and rotated vs unrotated x-ticks
        fig = Figure(560, 960, rows=2, cols=2)
        ax00 = fig.subplot(0, 0)
        ax00.easyAxes(directed=False)
        ax00.addPlot([0, 10], [0, 1])

        ax01 = fig.subplot(0, 1)
        ax01.easyAxes(directed=False)
        ax01.addPlot([0, 10], [0, 250000])

        ax10 = fig.subplot(1, 0)
        ax10.addAxes(directed=False)
        ax10.addTicksX([(i, f"LongCategoryName_{i}") for i in range(6)])
        ax10.addTicksY([(0, "0"), (5, "5"), (10, "10")])
        ax10.addBarPlot(list(range(6)), [2, 5, 7, 4, 8, 6])

        ax11 = fig.subplot(1, 1)
        ax11.easyAxes(directed=False)
        ax11.addPlot([0, 5], [0, 10])

        svg = fig.toSvg()
        ET.fromstring(svg)

        # Same-row subplots share top & bottom plot-box edges in figure coordinates
        _, top00 = fig.mapToFigure(ax00, ax00._x, ax00.y_)
        _, top01 = fig.mapToFigure(ax01, ax01._x, ax01.y_)
        _, bot00 = fig.mapToFigure(ax00, ax00._x, ax00._y)
        _, bot01 = fig.mapToFigure(ax01, ax01._x, ax01._y)
        self.assertAlmostEqual(top00, top01, places=1)
        self.assertAlmostEqual(bot00, bot01, places=1)

        _, bot10 = fig.mapToFigure(ax10, ax10._x, ax10._y)
        _, bot11 = fig.mapToFigure(ax11, ax11._x, ax11._y)
        self.assertAlmostEqual(bot10, bot11, places=1)

        # Same-column subplots share left & right plot-box edges in figure coordinates
        left00, _ = fig.mapToFigure(ax00, ax00._x, ax00._y)
        left10, _ = fig.mapToFigure(ax10, ax10._x, ax10._y)
        right01, _ = fig.mapToFigure(ax01, ax01.x_, ax01._y)
        right11, _ = fig.mapToFigure(ax11, ax11.x_, ax11._y)
        self.assertAlmostEqual(left00, left10, places=1)
        self.assertAlmostEqual(right01, right11, places=1)

        # Uniform-width columns also receive equal plot-box widths across the row
        w00 = (ax00.width - ax00.m_x) - ax00.O_x
        w01 = (ax01.width - ax01.m_x) - ax01.O_x
        self.assertAlmostEqual(w00, w01, places=1)

        # align_axes=False disables cross-panel margin harmonization
        fig_raw = Figure(320, 800, rows=1, cols=2, align_axes=False)
        r0 = fig_raw.subplot(0, 0)
        r0.easyAxes(directed=False)
        r0.addPlot([0, 10], [0, 1])
        r1 = fig_raw.subplot(0, 1)
        r1.easyAxes(directed=False)
        r1.addPlot([0, 10], [0, 250000])
        fig_raw.toSvg()
        self.assertLess(r0.O_x, r1.O_x - 10.0)


if __name__ == "__main__":
    unittest.main()
