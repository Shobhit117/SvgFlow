# Custom `Plot`, `Figure` Subplots, Fonts & Export Reference

Load this reference when building custom `Plot` charts, multi-panel `Figure` grids, custom `DataFramePlots(render=...)` callbacks, custom `.ttf`/`.otf` fonts, or PNG/PDF/LaTeX exports.

---

## 1. `Plot` & `PlotStyle`

```python
from svgflow import Plot, PlotStyle

style = PlotStyle.theme("ocean", base_size=13)  # or PlotStyle.scaled(13)
# Palettes: "default", "vibrant", "pastel", "colorblind", "ocean", "warm",
#           "monochrome", "forest", "lavender", "rose", "sunset", "nord",
#           "earth", "solarized", "neon"

p = Plot(
    height=380,
    width=680,                 # HEIGHT FIRST, WIDTH SECOND!
    x_range=(0, 10),           # required explicit data bounds (no autoscaling)
    y_range=(0, 100),
    style=style,
    extra_margins=(0, 0, 0, 0),  # (left, bottom, right, top) extra px added to auto margins
    background="white",
    tooltips=True,
)
```

### Axes & Ticks (Draw BEFORE `addAxisLabels`)
- **Automatic nice ticks**:
  ```python
  p.easyAxes(directed=False, grid=True, ticks_per_unit=0.018)
  # Note: easyAxes defaults to directed=True, grid=False, ticks_per_unit=0.01.
  # For analytical charts, prefer directed=False, grid=True, ticks_per_unit=0.015..0.02.
  ```
- **Manual / categorical ticks**:
  ```python
  p.addAxes(thickness=1.5, directed=False)
  p.addTicksX([(0, "Q1"), (1, "Q2"), (2, "Q3"), (3, "Q4")], rotation=0, grid=False)
  p.addTicksY([(0, "0%"), (25, "25%"), (50, "50%"), (75, "75%"), (100, "100%")], grid=True)
  # If x labels are rotated (e.g. rotation=-35), add bottom room via extra_margins=(0, 35, 0, 0).
  ```
- **Helper for auto-ranging inside custom `render=`**:
  ```python
  from svgflow.dataframe_plots import nice_axis
  ylo, yhi, yticks = nice_axis(data_min, data_max, target=6, include_zero=False)
  ```

### Series & Annotation Methods (Data Coordinates)
When `color=None` (default), series advance automatically through `style.palette` (`p.nextColor()`). Passing `label="..."` registers a legend item for `p.addLegend()`.

- **Line / Spline / Step**:
  `p.addPlot(x, y, color=None, thickness=2.2, interp=False, opacity=1, dashed=False, label=None, *, step=None, tooltip=None)`
  - `step`: `None` | `"post"` | `"pre"` | `"mid"` (cannot combine `step` with `interp=True`).
- **Scatter**:
  `p.addScatterPlot(x, y, color=None, marker_type="circle", marker_scale=0.85, label=None, *, tooltip=None)`
  - `marker_type`: `"circle"` | `"cross"` | `"square"`.
- **Vertical & Floating Bars** (`bar_width` is in **canvas pixels**!):
  `p.addBarPlot(x, y, _y=None, color=None, bar_width=28, label=None, *, opacity=1, border="none", thickness=1, corner_radius=3, tooltip=None)`
  - `_y`: `None` (starts at `y_range[0]`), scalar (e.g. `_y=0` for +/- diverging bars), or sequence of per-bar start values for floating/stacked/candlestick bars.
  - Multi-color bars (e.g. Up/Down candlesticks): partition indices by condition and call `p.addBarPlot` once per subset with its own `color=` and `label=` so each color gets a clean legend entry.
- **Horizontal Bars**:
  `p.addHorizontalBar(y, x_end, bar_height, x_start=0, bar_color="orange", opacity=1, corner_radius=3, *, tooltip=None)`
- **Shaded Confidence / Range Band**:
  `p.addFillBetween(x, y1, y2=0, color=None, opacity=0.2, border="none", label=None, *, tooltip=None)` (requires `>= 2` points).
- **Error Bars**:
  `p.addErrorBars(x, y, yerr=None, xerr=None, color=None, thickness=1.5, cap_size=6, *, tooltip=None)`
  - `yerr` / `xerr`: scalar, 1D sequence, or `(low_magnitudes, high_magnitudes)` 2-tuple.
- **Reference Lines**:
  `p.addHLine(y, x_min=None, x_max=None, color=None, thickness=1.5, dashed=True, label=None)`
  `p.addVLine(x, y_min=None, y_max=None, color=None, thickness=1.5, dashed=True, label=None)`
- **Box-and-Whisker Distributions**:
  `p.addBoxPlot(data, positions=None, *, box_width=28, color=None, show_outliers=True, show_means=False, labels=None, grid=False, label=None)`
  - `data`: list of 1D sample arrays OR precomputed dicts `{"q1": ..., "median": ..., "q3": ..., "whislo": ..., "whishi": ..., "fliers": [...], "mean": ...}`.
  - `color`: `None` (single palette color), `"cycle"` (distinct palette color per box), color string, or list of colors.
  - Passing `labels=["A", "B", ...]` draws categorical x-ticks automatically.
- **Gantt Charts**:
  `p.addGantt(tasks, *, bar_height=22, color="cycle", corner_radius=4, show_labels=True, show_durations=False, grid=True)`
  - Set `y_range=(0, len(unique_task_names))` on `Plot` before `addGantt`.
  - Each item in `tasks`: `(name, start, end[, color[, progress]])` or `{"task": ..., "start": ..., "end": ..., "progress": 0.6, "text": "60%"}` (`start == end` draws a milestone diamond).
- **2D Heatmaps** (Call **before** `addAxes` when `colorbar=True`!):
  `p.addHeatmap(matrix_2d, *, x_labels=None, y_labels=None, cmap="viridis", vmin=None, vmax=None, colorbar=True, colorbar_label=None, annotate=False, origin="upper")`
  - `cmap`: `"viridis"`, `"plasma"`, `"inferno"`, `"magma"`, `"cividis"`, `"blues"`, `"greens"`, `"oranges"`, `"reds"`, `"purples"`, `"ylgnbu"`, `"ylorrd"`, `"coolwarm"`, `"rdbu"`, `"bwr"`, `"grayscale"`, or sequence of `>= 2` hex colors.
  - `annotate`: `True` or format string `"{:.2f}"` / `"{:+.2f}"` (auto-picks white/dark text for contrast).
- **Bubble Plots**:
  `p.addBubblePlot(x, y, sizes, *, color=None, cmap="viridis", colorbar=False, colorbar_label=None, size_range=(4.5, 22.0), size_norm=None, scale_by="area", size_label="size", label=None)`
  - `color` may be a numeric sequence to encode a 4th variable through `cmap`!

### Labels, Title, Legend & Data Annotations
```python
p.addAxisLabels("Lead Time (days)", "Fill Rate (%)")   # AFTER ticks
p.addTitle("Policy Frontier")
p.addLegend(anchor="auto")                             # LAST ("auto", "NE", "NW", "SE", "SW", "N", "S", "E", "W")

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
    wspace=22, hspace=20, padding=12,
    width_ratios=[1.2, 1.0],
    background="white",
    numbering="flat",
)

ax0 = fig.subplot(0, 0, x_range=(0, 12), y_range=(0, 100), caption="Demand profile", label="fig:left")
ax0.easyAxes(directed=False, grid=True, ticks_per_unit=0.018)
ax0.addPlot([0, 6, 12], [20, 75, 55], thickness=2.2, label="SKU-A")
ax0.addAxisLabels("Week", "Units")
ax0.addLegend()

ax1 = fig.subplot(0, 1, x_range=(0.5, 3.5), y_range=(80, 100), caption="Fill rate")
ax1.easyAxes(directed=False, grid=True, ticks_per_unit=0.02)
ax1.addBarPlot([1, 2, 3], [92, 96, 98], _y=[84, 89, 93], bar_width=32)
ax1.addAxisLabels("Tier", "Instock (%)")

# Other panel types:
# flow = fig.subflow(row, col, rowspan=1, colspan=1, style=FlowStyle.theme("ocean"))
# sub  = fig.subcanvas(row, col)
# fig.placeCanvas(existing_canvas, row, col, fit=True)
# Cross-panel arrow in figure coords: p1 = fig.mapToFigure(ax0, 6, 75); p2 = fig.mapToFigure(ax1, 1, 92)
```

---

## 3. Vector SVG Tables, Custom Fonts & Export

- **SVG Table on any `Canvas` / `Figure`**:
  `canvas.addTable(data, x=20, y=20, width=560, *, lines="booktabs", formats={...}, caption="...", bold_rows=[-1])`
- **Embed a `.ttf` / `.otf` / `.woff` font** (measured accurately in Python and bundled inline as base64 WOFF):
  Pass `font="path/to/Inter-Regular.ttf"` or `font={"regular": "Inter-Regular.ttf", "bold": "Inter-Bold.ttf"}` directly to `HtmlReport`, `Presentation`, `DataFramePlots`, `Plot`, or `Figure` (or register globally via `register_font("Inter", regular=..., bold=...)`).
- **Save & Export**:
  - `canvas.save("figure.svg")` — zero external tools needed.
  - `canvas.export("figure.png", "png", dpi=300)` or `canvas.export("figure.pdf", "pdf")` — requires Inkscape installed.
  - LaTeX labels (`xlatex=True`, `ylatex=True`, `addLaTeX(...)`) require `pdflatex` + Inkscape/`dvisvgm`/`pdf2svg`; avoid setting `latex=True` unless the user asks for TeX rendering or TeX tools are confirmed installed.
