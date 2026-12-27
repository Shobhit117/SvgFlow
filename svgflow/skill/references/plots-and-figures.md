# Custom `Plot`, `Figure` Subplots, Fonts & Export Reference

Load this reference when building custom `Plot` charts, multi-panel `Figure` grids, custom `DataFramePlots(render=...)` callbacks, custom `.ttf`/`.otf` fonts, or PNG/PDF/LaTeX exports.

---

## 1. `Plot` & `PlotStyle`

```python
from svgflow import Plot, PlotStyle

style = PlotStyle.theme("ocean", base_size=13)  # or PlotStyle.scaled(13)
# Palettes: "default", "vibrant", "pastel", "colorblind", "ocean", "warm",
#           "monochrome", "forest", "lavender", "rose", "sunset", "nord",
#           "earth", "solarized", "neon", "sunlight", "amber", "emerald",
#           "teal", "ember", "evergreen"

p = Plot(
    height=380,
    width=680,                 # HEIGHT FIRST, WIDTH SECOND!
    x_range="auto",            # "auto" (default: inferred from series/ticks) or explicit (lo, hi)
    y_range="auto",            # "auto" (default: zero-anchored for bars, exact for Gantt/box) or (lo, hi)
    xscale="linear",           # "linear" | "log" (also accepted on Figure.subplot / subplots!)
    yscale="linear",           # "linear" | "log"
    xbase=10, ybase=10,        # log base when xscale/yscale == "log" (e.g. 10 or 2)
    style=style,
    extra_margins=(0, 0, 0, 0),  # (left, bottom, right, top) extra px added to auto margins
    background="white",
    tooltips=True,
)
```

### Axes & Ticks (Draw BEFORE `addAxisLabels`)
- **Automatic nice ticks (with optional `xformat=` / `yformat=`)**:
  ```python
  p.easyAxes(directed=False, grid=True, ticks_per_unit=0.018, yformat="{:.0%}")
  # Supports format strings ("{:.1%}", "${:,.0f}", ".0%") or callables on xformat= / yformat=!
  # Note: easyAxes defaults to directed=True, grid=False, ticks_per_unit=0.01.
  ```
- **Manual / categorical ticks (`rotation="auto"` by default!)**:
  ```python
  p.addAxes(thickness=1.5, directed=False)
  p.addTicksX([(0, "Q1"), (1, "Q2"), (2, "Q3"), (3, "Q4")], grid=False)
  p.addTicksY([(0, "$0K"), (250, "$250K"), (500, "$500K")], grid=True)
  # Automatic spacing by default (origin="auto", margins="auto", rotation="auto"):
  # - addTicksX (and easyAxes/addHeatmap/addBoxPlot) automatically detects horizontal
  #   overlap via font metrics and rotates x-ticks (-30..-90 deg) only when needed!
  # - Plot automatically expands margins (or shifts/expands canvas bounds even when ticks,
  #   multi-line axis labels, titles, or colorbars are drawn AFTER data) so nothing clips!
  ```
- **Helper for auto-ranging inside custom `render=`**:
  ```python
  from svgflow.dataframe_plots import nice_axis
  ylo, yhi, yticks = nice_axis(data_min, data_max, target=6, include_zero=False)
  ```

### Series & Annotation Methods (Data Coordinates)
When `color=None` (default), series advance automatically through `style.palette` (`p.nextColor()`). Passing `label="..."` registers a legend item for `p.addLegend()`.

- **Line / Spline / Step (with optional vertex markers)**:
  `p.addPlot(x, y, color=None, thickness=2.2, interp=False, opacity=1, dashed=False, label=None, *, step=None, marker=None, marker_scale=0.85, tooltip=None)`
  - `step`: `None` | `"post"` | `"pre"` | `"mid"` (cannot combine `step` with `interp=True`).
  - `marker`: `None` | `"circle"` | `"square"` | `"cross"` | `True` (draws line + markers under one shared series ID and combined legend swatch!).
  - `dashed`: `False` | `True` | SVG dasharray string (e.g. `"6,3"`, `"2,2.5"`).
- **Scatter**:
  `p.addScatterPlot(x, y, color=None, marker_type="circle", marker_scale=0.85, label=None, *, tooltip=None)`
  - `marker_type`: `"circle"` | `"cross"` | `"square"`.
- **Vertical & Floating Bars** (`bar_width="auto"` by default; explicit numbers are in **canvas pixels**!):
  `p.addBarPlot(x, y, _y=None, color=None, bar_width="auto", label=None, *, opacity=1, border="none", thickness=1, corner_radius=3, tooltip=None)`
  - `"auto"` computes non-overlapping bar widths from single-series or pooled grouped-series x-pitch automatically.
  - `_y`: `None` (starts at `y_range[0]`, auto-anchoring `0` when `y_range="auto"`), scalar (e.g. `_y=0` for +/- diverging bars), or sequence of per-bar start values for floating/stacked/candlestick bars.
  - Multi-color bars (e.g. Up/Down candlesticks): partition indices by condition and call `p.addBarPlot` once per subset with its own `color=` and `label=` so each color gets a clean legend entry.
- **Horizontal Bars**:
  `p.addHorizontalBar(y, x_end, bar_height="auto", x_start=0, bar_color="orange", opacity=1, corner_radius=3, *, tooltip=None)`
- **Shaded Confidence / Range Band**:
  `p.addFillBetween(x, y1, y2=0, color=None, opacity=0.2, border="none", label=None, *, tooltip=None)` (requires `>= 2` points).
- **Error Bars**:
  `p.addErrorBars(x, y, yerr=None, xerr=None, color=None, thickness=1.5, cap_size=6, *, tooltip=None)`
  - `yerr` / `xerr`: scalar, 1D sequence, or `(low_magnitudes, high_magnitudes)` 2-tuple.
- **Reference Lines & Calibration Diagonals**:
  `p.addHLine(y, x_min=None, x_max=None, color=None, thickness=1.5, dashed=True, label=None)`
  `p.addVLine(x, y_min=None, y_max=None, color=None, thickness=1.5, dashed=True, label=None)`
  `p.addAbLine(slope=1.0, intercept=0.0, *, color=None, thickness=1.5, dashed=True, opacity=0.75, label=None)` (clipped cleanly to `x_range` and `y_range`; defaults to `y = x` diagonal)
- **Box-and-Whisker Distributions**:
  `p.addBoxPlot(data, positions=None, *, box_width="auto", color=None, show_outliers=True, show_means=False, labels=None, grid=False, label=None)`
  - `data`: list of 1D sample arrays OR precomputed dicts `{"q1": ..., "median": ..., "q3": ..., "whislo": ..., "whishi": ..., "fliers": [...], "mean": ...}`.
  - `color`: `None` (single palette color), `"cycle"` (distinct palette color per box), color string, or list of colors.
  - Passing `labels=["A", "B", ...]` draws categorical x-ticks automatically.
- **Gantt Charts**:
  `p.addGantt(tasks, *, bar_height="auto", color="cycle", corner_radius=4, show_labels=True, show_durations=False, grid=True)`
  - With default `x_range="auto", y_range="auto", bar_height="auto"`, `Plot` automatically sets `y_range=(0, len(unique_task_names))`, infers timeline bounds, expands left margin for task names, and sizes bars to row height.
  - Each item in `tasks`: `(name, start, end[, color[, progress]])` or `{"task": ..., "start": ..., "end": ..., "progress": 0.6, "text": "60%"}` (`start == end` draws a milestone diamond).
- **2D Heatmaps**:
  `p.addHeatmap(matrix_2d, *, x_labels=None, y_labels=None, x_rotation="auto", cmap="viridis", vmin=None, vmax=None, colorbar=True, colorbar_label=None, annotate=False, origin="upper")`
  - Automatically reserves space for wide `y_labels` and `colorbar`, and auto-rotates `x_labels` when they would overlap horizontally.
  - `cmap`: `"viridis"`, `"plasma"`, `"inferno"`, `"magma"`, `"cividis"`, `"blues"`, `"greens"`, `"oranges"`, `"reds"`, `"purples"`, `"ylgnbu"`, `"ylorrd"`, `"coolwarm"`, `"rdbu"`, `"bwr"`, `"grayscale"`, or sequence of `>= 2` hex colors.
  - `annotate`: `True` or format string `"{:.2f}"` / `"{:+.2f}"` (auto-picks white/dark text for contrast).
- **Bubble Plots**:
  `p.addBubblePlot(x, y, sizes, *, color=None, cmap="viridis", colorbar=False, colorbar_label=None, size_range=(4.5, 22.0), size_norm=None, scale_by="area", size_label="size", label=None)`
  - `color` may be a numeric sequence to encode a 4th variable through `cmap`!
- **Candlestick / OHLC Plots**:
  `p.addCandlestick(x, open, high, low, close, *, bar_width="auto", up_color="#16a34a", down_color="#dc2626", hollow_up=False, labels=None, x_rotation="auto", grid=False, label=None, tooltip=None)`
  - `y_range="auto"` brackets `(min(low), max(high))` tightly without pulling down to `0`; pass `labels=[...]` for date/session x-ticks.
- **2D Contour Plots (Filled Iso-Bands & Labeled Iso-Lines)**:
  `p.addContour(z, x=None, y=None, *, levels=10, filled=False, cmap="viridis", color=None, colors=None, vmin=None, vmax=None, colorbar=None, colorbar_label=None, thickness=1.6, dashed=False, inline_labels=False, label_fmt=None)`
  - Also accepts Matplotlib order `p.addContour(x, y, z, ...)` where `z` is a 2D `(ny, nx)` array or callable `z(X, Y)`.
  - Pass `filled=True` for watertight vector iso-bands + colorbar (call before `easyAxes` to reserve colorbar right margin), and optionally overlay `filled=False, inline_labels=True, dashed="negative"` iso-lines on top.
- **Histograms & Empirical CDFs**:
  `p.addHistogram(data, *, bins="auto", range=None, density=False, cumulative=False, histtype="bar", kde=False, kde_bandwidth="scott", color=None, opacity=0.76, label=None, kde_label=None)` (`histtype`: `"bar"` | `"stepfilled"` | `"step"`; auto-uses geometric bins when `xscale="log"`)
  `p.addEcdf(data, *, complementary=False, color=None, thickness=2.2, dashed=False, label=None)` (`complementary=True` plots survival `P(X > x)`, great with `yscale="log"`).
- **Violin & Half-Violin Raincloud Plots**:
  `p.addViolinPlot(data, positions=None, *, violin_width="auto", side="both", bandwidth="scott", color=None, show_box=True, show_means=False, show_points=False, labels=None, grid=False, label=None)`
  - `side`: `"both"` (classic symmetric violin) | `"right"` | `"left"` (pair `side="right"` with `show_points=True` for raincloud plots!).

### Labels, Title, Legend (Inside or Outside Panels) & Data Annotations
```python
p.addAxisLabels("Lead Time (days)", "Fill Rate (%)")   # AFTER ticks ("" or None omits either label)
p.addTitle("Policy Frontier")
p.addLegend(anchor="auto")                             # LAST: inside ("auto", "NE", "NW", "SE", "SW", "N", "S", "E", "W")
# Or place large multi-series legends OUTSIDE the plot (recalculates canvas/figure dimensions automatically!):
# p.addLegend(anchor="right")                          # dedicated right-hand side panel
# p.addLegend(anchor="bottom", columns=4)              # horizontal multi-column bottom panel (columns=None auto-wraps)
# p.addLegend(anchor="top")                            # horizontal top strip below title

# Custom annotation in data space -> convert via mapToCanvas:
cx, cy = p.mapToCanvas(5.0, 95.0)
p.addCircle(cx, cy, 6, color="none", border="#dc2626", thickness=2)
p.addText("knee point", cx + 10, cy - 8, anchor="start", size=12, color="#dc2626")
```

---

## 2. Multi-Panel Grids (`Figure`)

`Figure` partitions `(height, width)` into `rows x cols` cells hosting `Plot`, `Flow`, or `Canvas` panels with collision-free SVG IDs:

```python
from svgflow import Figure, PlotStyle

fig = Figure(
    400, 920, rows=1, cols=2,
    title="Demand vs. Service Level",
    style=PlotStyle.theme("nord", base_size=12),
    # wspace="auto", hspace="auto", padding="auto", align_axes=True are defaults!
    width_ratios=[1.2, 1.0],
    background="white",
    numbering="flat",
)

ax0 = fig.subplot(0, 0, caption="Demand profile", label="fig:left")
ax0.easyAxes(directed=False, grid=True, ticks_per_unit=0.018)
ax0.addPlot([0, 6, 12], [20, 75, 55], thickness=2.2, label="SKU-A")
ax0.addAxisLabels("Week", "Units")
ax0.addLegend()

ax1 = fig.subplot(0, 1, y_range=(80, 100), caption="Fill rate")
ax1.easyAxes(directed=False, grid=True, ticks_per_unit=0.02)
ax1.addBarPlot([1, 2, 3], [92, 96, 98], _y=[84, 89, 93], label="SKU-A")
ax1.addAxisLabels("Tier", "Instock (%)")

# Shared figure-level outside legend (deduplicates labels across subplots, expands fig dimensions,
# and toggles series across ALL subplots simultaneously in HtmlReport / Presentation!):
# fig.addLegend(anchor="right")   # or fig.addLegend(anchor="bottom")

# Other panel types:
# flow = fig.subflow(row, col, rowspan=1, colspan=1, style=FlowStyle.theme("ocean"))
# sub  = fig.subcanvas(row, col)
# fig.placeCanvas(existing_canvas, row, col, fit=True)
# Cross-panel arrow in figure coords: p1 = fig.mapToFigure(ax0, 6, 75); p2 = fig.mapToFigure(ax1, 1, 92)
```

---

## 3. Vector SVG Tables, Custom Fonts & Export

- **SVG Table on any `Canvas` / `Figure` (note: `(x, y)` is centered by default!)**:
  ```python
  # Default anchor="middle", baseline="middle" centers the table at (x, y):
  canvas.addTable(data, x=canvas.width / 2, y=canvas.height / 2, width=560,
                  lines="booktabs", formats={...}, caption="...", bold_rows=[-1])
  # Or pass anchor="start", baseline="hanging" when (x, y) is the top-left corner:
  canvas.addTable(data, x=20, y=20, width=560, anchor="start", baseline="hanging", lines="booktabs")
  ```
- **Embed a `.ttf` / `.otf` / `.woff` font** (measured accurately in Python and bundled inline as base64 WOFF):
  Pass `font="path/to/Inter-Regular.ttf"` or `font={"regular": "Inter-Regular.ttf", "bold": "Inter-Bold.ttf"}` directly to `HtmlReport`, `Presentation`, `DataFramePlots`, `Plot`, or `Figure` (or register globally via `register_font("Inter", regular=..., bold=...)`).
- **Save & Export (and Offline KaTeX vs `pdflatex` vs Optional Playwright)**:
  - **In `HtmlReport` and `Presentation` (`math=True`)**: write inline `$...$` (or `\(...\)`) math directly in `Plot` titles, axis labels, ticks, `addLegend()` labels, and `addText()` annotations—zero TeX toolchain required! Python measures exact vendored KaTeX glyph metrics for margins and variable-height legend rows, while standalone `.toSvg()` / `.save()` / `.export()` stay pure vector `<text>` by default.
  - `canvas.save("figure.svg")` — zero external tools needed (`canvas.save("figure.svg", katex=True)` or `canvas.toSvg(katex=True)` pre-hydrates `$...$` into a zero-JS standalone KaTeX `.svg` via optional `svgflow[playwright]`).
  - `canvas.export("figure.png", "png", dpi=300)` or `canvas.export("figure.pdf", "pdf")` — uses Inkscape by default; pass `backend="playwright"` (or `backend="auto"`) with optional `pip install "svgflow[playwright]"` to export high-DPI PNGs, tight vector PDFs, or `"svg"` with full offline KaTeX math and `@font-face` fonts without Inkscape or `pdflatex`.
  - Vector TeX compilation (`xlatex=True`, `ylatex=True`, `addLaTeX(...)`) requires `pdflatex` + Inkscape/`dvisvgm`/`pdf2svg`; avoid setting `latex=True` unless compiling standalone vector SVG/PDF with TeX tools confirmed installed.
