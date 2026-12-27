# Plotting data

[Documentation home](README.md) · [Plot / PlotStyle reference](api/plot.md)

## A complete line and scatter plot

<!-- render: core -->
```python
import numpy as np
from svgflow import Plot, PlotStyle

x = np.linspace(0, 2 * np.pi, 81)
p = Plot(height=410, width=700, x_range=(0, 2 * np.pi),
         y_range=(-1.2, 1.2), style=PlotStyle.scaled(14))
p.easyAxes(grid=True)
p.addPlot(x, np.sin(x), color="royalblue", thickness=3, label="sin(x)")
p.addScatterPlot(x[::8], np.sin(x[::8]), color="darkorange",
                 marker_type="circle", marker_scale=0.7, label="samples")
p.addAxisLabels("Angle (radians)", "Amplitude")
p.addTitle("A line plot with sample markers")
p.addLegend(anchor="NE", box_color="white", box_border_color="silver", box_opacity=0.95)
p.save("sine.svg")
```

![Rendered sine example](figures/plotting-sine.svg)

`x_range` and `y_range` default to `"auto"`, automatically inferring clean,
rounded `1 / 2 / 2.5 / 5 × 10^k` endpoints from your plotted series, error bars,
reference lines, box plots, or Gantt tasks (regardless of whether `easyAxes()` is
called before or after adding data). Pass explicit `(min, max)` tuples whenever
you want fixed axis bounds. Each call adds elements; calling `easyAxes()` twice
creates two sets of axes and ticks.

## Data coordinates and canvas coordinates

The data rectangle runs from `(xmin, ymin)` to `(xmax, ymax)`. For increasing
ranges, its lower-left maps to `(O_x, O_y)` and upper-right to
`(width - m_x, m_y)`, where `O_x/O_y` locate the plot origin and `m_x/m_y`
are right/top margins. Mapping is linear in each direction.

| Method | Input coordinates or dimensions |
| --- | --- |
| `addPlot`, `addScatterPlot`, `addBarPlot`, `addBar`, `addHorizontalBar` | Positions/heights/lengths in data coordinates |
| `addCandlestick`, `addContour`, `addHistogram`, `addEcdf`, `addViolinPlot` | Data coordinates (candle/violin widths in canvas units or `"auto"`) |
| `addFillBetween`, `addHLine`, `addVLine`, `addErrorBars` | Data coordinates |
| `addBoxPlot`, `addGantt` | Data coordinates for positions/intervals; box width / bar height in canvas units |
| `addTicksX`, `addTicksY` | Tick values in data coordinates |
| `mapToCanvas` | Data in, canvas coordinates out |
| `putMarker(..., on_canvas=True)` | Data positions (despite the argument name) |
| `putMarker(..., on_canvas=False)` | Raw canvas positions |
| Inherited `addText`, `addCircle`, `addLine`, paths, polygons | Raw canvas coordinates |
| Bar widths/heights, box widths, error-bar caps, marker sizes, strokes, fonts, padding overrides | Canvas units (marker sizes are multipliers) |

<!-- render: core -->
```python
from svgflow import Plot

p = Plot(320, 560, x_range=(0, 10), y_range=(0, 100))
p.easyAxes()
p.addPlot([0, 5, 10], [10, 80, 30], color="teal", thickness=3)
cx, cy = p.mapToCanvas(5, 80)
p.addCircle(cx, cy, 8, color="none", border="darkorange", thickness=2)
p.addText("local peak", cx + 15, cy - 20, anchor="start", size=14)
p.save("annotated.svg")
```

![Rendered annotated example](figures/plotting-annotated.svg)

Values outside the declared ranges extrapolate beyond the plot area. There
is no plot-area clip path, NaN segmentation, or automatic filtering. Filter
data or split lines yourself before plotting. Equal range endpoints cause
division by zero; use distinct finite endpoints. SVG still has its outer
viewport, but that does not protect tick/label margins from out-of-range data.

## Lines and interpolation

`addPlot(x, y)` joins paired values in input order. It does not sort x:

<!-- render: core -->
```python
from svgflow import Plot

p = Plot(330, 600, x_range=(0, 4), y_range=(0, 6))
p.easyAxes(grid=True)
p.addPlot([0, 1, 2, 3, 4], [1, 4, 2, 5, 3],
           color="royalblue", thickness=2, dashed=True, opacity=0.8,
           label="linear segments")
p.addPlot([0, 1, 2, 3, 4], [0.5, 3.5, 1.5, 4.5, 2.5],
           color="teal", thickness=2, interp=True, label="smooth spline")
p.addLegend(box_color="white", box_border_color="gray")
p.save("interpolation.svg")
```

![Rendered interpolation example](figures/plotting-interpolation.svg)

`interp=True` uses the cubic spline described in [drawing](drawing.md).
It interpolates points, rather than fitting a statistical model, and can
overshoot between samples. At least two paired values are required.
Pass `step="post"`, `"pre"`, or `"mid"` to draw a step function instead of
diagonal segments (incompatible with `interp=True`).

Inputs are consumed with Python `zip`. If lengths differ, unmatched trailing
values are ignored. Check lengths in your data pipeline if that would hide
a mistake. Generators work but are consumed once; create fresh iterators for
each series or convert them to arrays/lists first.

## Step plots, shaded bands, error bars, and reference lines

Combine `addPlot(..., step=..., marker=...)`, `addFillBetween()`, `addErrorBars()`,
`addHLine()`, `addVLine()`, and `addAbLine()` for empirical curves, confidence
bands, calibration diagonals, and thresholds directly in data space:

<!-- render: core -->
```python
import numpy as np
from svgflow import Plot, PlotStyle

x = np.array([1, 2, 3, 4, 5, 6])
y = np.array([2.2, 3.1, 2.8, 4.4, 4.9, 5.6])
yerr = np.array([0.35, 0.4, 0.3, 0.45, 0.35, 0.4])

p = Plot(360, 680, x_range=(0.5, 6.5), y_range=(0, 7),
         style=PlotStyle.theme("ocean", base_size=13), background="white")
p.easyAxes(grid=True)
p.addFillBetween(x, y - yerr, y + yerr, color="#0077b6", opacity=0.18, label="±1 SD band")
p.addPlot(x, y, color="#03045e", thickness=2.5, step="mid", label="Step response")
p.addErrorBars(x, y, yerr=yerr, color="#03045e", thickness=1.5, cap_size=7)
p.addScatterPlot(x, y, color="#00b4d8", marker_scale=0.8)
p.addHLine(4.0, color="#c2410c", dashed=True, thickness=1.8, label="SLA target")
p.addVLine(3.5, color="#64748b", dashed=True, thickness=1.5, label="Rollout")
p.addAxisLabels("Stage", "Throughput (req/s)")
p.addTitle("Step response with error bars and reference lines")
p.addLegend(anchor="NW")
p.save("steps-errors.svg")
```

![Step plot with error bars, shaded band, and reference lines](figures/plotting-steps-errors.svg)

## Discontinuous functions

`addPlot()` connects every adjacent pair in a call; it does not detect poles
or split at NaN/infinity. Clamping `tan(x)` to the y range produces false flat
segments and lines across its asymptotes. Split the continuous branches and
sample only the portion of each branch inside the visible range:

<!-- render: core -->
```python
import numpy as np
from svgflow import Plot, PlotStyle

p = Plot(300, 600, x_range=(0, 2 * np.pi), y_range=(-2, 2),
         style=PlotStyle.scaled(13))
p.addAxes()
p.addTicksX([(0, "0"), (np.pi / 2, "pi/2"), (np.pi, "pi"),
             (3 * np.pi / 2, "3pi/2"), (2 * np.pi, "2pi")])
p.addTicksY([(-2, "-2"), (-1, "-1"), (0, "0"), (1, "1"), (2, "2")])
# tan(x) is in [-2, 2] on these three intervals within [0, 2*pi].
# The poles at pi/2 and 3*pi/2 lie in the gaps between them.
limit = np.arctan(2)
intervals = [(0, limit), (np.pi - limit, np.pi + limit),
             (2 * np.pi - limit, 2 * np.pi)]
for left, right in intervals:
    x = np.linspace(left, right, 80)
    p.addPlot(x, np.tan(x), color="royalblue", thickness=2)
p.addAxisLabels("Angle (radians)", "tan(x)")
p.addTitle("Tangent: separate visible branches")
p.save("discontinuous.svg")
```

![Tangent drawn as three separate branches](figures/plotting-discontinuous.svg)

The gaps contain values outside the displayed y range and the poles. No stroke
connects one branch to another. For missing observations in general datasets,
see the [finite-segment recipe](recipes.md#split-a-series-around-missing-values).

## Scatter markers

<!-- render: core -->
```python
from svgflow import Plot

p = Plot(300, 600, x_range=(0, 5), y_range=(0, 5))
p.easyAxes()
for marker, y, color in [("circle", 1, "royalblue"), ("cross", 2.5, "teal"),
                         ("square", 4, "darkorange")]:
    p.addScatterPlot([1, 2, 3], [y] * 3, marker_type=marker,
                     marker_scale=0.9, color=color, label=marker)
p.addLegend(anchor="E", box_color="white", box_border_color="gray")
p.save("markers.svg")
```

![Rendered markers example](figures/plotting-markers.svg)

Circle radius is `5 * marker_scale`; square side is `9 * marker_scale`;
cross span is `10 * marker_scale` user units. Sizes remain fixed as data ranges
change. These are the only supported marker shapes. Unknown shapes raise
`ValueError`. Scatter does not expose a per-call opacity or per-point sizes;
use separate calls or primitives when you need those variations.

## Bars and baselines

<!-- render: core -->
```python
from svgflow import Plot

p = Plot(330, 600, x_range=(-0.5, 3.5), y_range=(0, 12))
p.addAxes()
p.addTicksX([(0, "A"), (1, "B"), (2, "C"), (3, "D")], grid=False)
p.addTicksY([(0, "0"), (4, "4"), (8, "8"), (12, "12")])
p.addBarPlot([0, 1, 2, 3], [4, 7, 6, 10], bar_width=50, color="teal", label="count")
p.addAxisLabels("Category", "Count")
p.addTitle("Vertical bars")
p.save("bars.svg")
```

![Rendered bars example](figures/plotting-bars.svg)

`bar_width` defaults to `"auto"` (automatically sizing bars from adjacent x
spacing across single or grouped series while capping sparse bars cleanly), or
accepts an explicit width in **canvas units** (not x data units). To convert a
desired data width manually, subtract mapped x positions:

```python
# Continues with p from the previous example.
width_in_data = 0.6
width_in_canvas = abs(p.mapToCanvas(width_in_data, 0)[0] - p.mapToCanvas(0, 0)[0])
```

`addBar(x, y, bar_width, _y=0)` draws one bar between baseline `_y` and `y`.
`addBarPlot(..., _y=None)` uses the lower y-range endpoint by default, or
accepts a scalar baseline (such as `_y=0` for diverging positive/negative
bars) or a sequence of per-bar baselines (where `y` is the absolute top
coordinate; see the [stacked/grouped recipes](recipes.md)). Both `y >= _y`
and `y < _y` are normalized automatically so negative/downward bars emit valid
positive-height SVG rectangles. Use `addHorizontalBar()` when drawing
horizontal intervals directly.

## Box-and-whisker plots

`addBoxPlot(data, positions=..., ...)` summarizes distributions from either raw
1D sample arrays (computing Q1, median, Q3, Tukey `1.5 * IQR` whiskers, mean,
and outliers automatically) or precomputed dictionaries (`q1`, `median`, `q3`,
`whislo`, `whishi`, `fliers`):

<!-- render: core -->
```python
import numpy as np
from svgflow import Plot, PlotStyle

rng = np.random.default_rng(42)
samples = [
    rng.normal(24, 3.2, 60),
    np.append(rng.normal(31, 4.0, 58), [44.5, 18.2]),
    rng.normal(27, 2.5, 60),
    np.append(rng.normal(35, 3.8, 58), [47.0]),
]

p = Plot(360, 680, x_range=(0.3, 4.7), y_range=(12, 52),
         style=PlotStyle.theme("vibrant", base_size=13), background="white")
p.addAxes()
p.addTicksY([(y, str(y)) for y in range(15, 55, 10)], grid=True)
p.addBoxPlot(
    samples,
    positions=[1, 2, 3, 4],
    box_width=36,
    color="cycle",
    show_means=True,
    show_outliers=True,
    labels=["v1.0", "v1.1", "v1.2", "v2.0"],
)
p.addAxisLabels("Release", "Latency p50 / IQR (ms)")
p.addTitle("Service latency distribution by release")
p.save("boxplot.svg")
```

![Box-and-whisker plot example](figures/plotting-boxplot.svg)

Pass `box_width="auto"` (the default) to size boxes automatically from their
horizontal spacing, or pass an explicit pixel width. Pass `color="cycle"` to
assign a distinct palette color to each box, a sequence of colors, or a single
color string (leaving `color=None` uses one palette color for the whole series).
`show_means=True` draws a white circle at each sample mean, and
`show_outliers=True` marks points outside the whiskers.

## Logarithmic scales (`xscale="log"`, `yscale="log"`)

Pass `xscale="log"` and/or `yscale="log"` (with optional `xbase=10`, `ybase=10`,
or `xbase=2` for binary scaling) on `Plot(...)`, `Figure.subplot(...)`,
`Figure.subplots(...)`, or `DataFramePlots(...)`:

```python
import numpy as np
from svgflow import Plot, PlotStyle

f = np.geomspace(1.0, 1e4, 60)
psd = 120.0 * (f ** -1.65)

p = Plot(360, 660, xscale="log", yscale="log",
         style=PlotStyle.theme("ocean", base_size=13), background="white")
p.easyAxes(directed=False, grid=True)
p.addFillBetween(f, psd * 0.65, psd * 1.5, color="#0284c7", opacity=0.18, label="95% CI")
p.addPlot(f, psd, color="#03045e", thickness=2.5, label=r"f^(-5/3) scaling")
p.addAxisLabels("Frequency (Hz)", "Power spectral density")
p.addTitle("Log-log power spectrum")
p.addLegend()
p.save("loglog.svg")
```

With `x_range="auto"` / `y_range="auto"`, logarithmic axes snap automatically to
clean integer powers of the base, format major ticks cleanly (`0.01`..`1000` in
compact decimal form and larger/smaller powers with Unicode superscripts such as
`10⁴` or `10⁻³`), and draw base-10 sub-decade minor tick notches (`2..9 × 10^k`)
automatically. Non-positive values are skipped safely during auto-ranging, and
`addBarPlot` / `addFillBetween` clamp zero baselines to the positive lower axis
bound automatically.

## Candlestick (OHLC) plots

`addCandlestick(x, open, high, low, close, ...)` renders financial and interval
open-high-low-close charts with automatic body sizing (`bar_width="auto"`),
tight non-zero price auto-ranging, hollow or filled bullish bodies
(`hollow_up=True`), crisp horizontal strokes for doji candles (`open == close`),
and rich OHLC + signed `%` change hover tooltips:

```python
from svgflow import Plot, PlotStyle

days = [1, 2, 3, 4, 5]
opens  = [182.0, 185.4, 183.8, 186.5, 185.9]
highs  = [186.2, 186.8, 187.5, 188.0, 190.4]
lows   = [181.1, 182.9, 183.0, 184.2, 185.2]
closes = [185.4, 183.8, 186.5, 185.9, 189.7]

p = Plot(360, 680, style=PlotStyle.scaled(13), background="white")
p.easyAxes(directed=False, grid=True)
p.addCandlestick(days, opens, highs, lows, closes,
                 labels=["Mon", "Tue", "Wed", "Thu", "Fri"], label="OHLC")
p.addPlot(days, [183.5, 184.2, 185.0, 185.8, 187.2],
          color="#2563eb", thickness=2, label="5-day EMA")
p.addAxisLabels("Session", "Price ($)")
p.addTitle("Daily OHLC candlestick chart")
p.addLegend(anchor="NW")
p.save("candlestick.svg")
```

For interactive multi-ticker candlestick dashboards directly from a table or
DataFrame, use `DataFramePlots(df, keys="ticker", x="date", kind="candlestick", open="open", high="high", low="low", close="close")`.

## Contour plots (filled iso-bands and labeled iso-lines)

`addContour(z, x=..., y=..., ...)` (or Matplotlib-style `addContour(x, y, z, ...)`)
computes exact vector contours in pure NumPy via Marching Squares with a
4-triangle bilinear center saddle resolver—accepting either a 2D array `Z` of
shape `(ny, nx)` or a callable `z(X, Y)` evaluated on `np.meshgrid(x, y)`:

```python
import numpy as np
from svgflow import Plot, PlotStyle

xs = np.linspace(-3.0, 3.0, 80)
ys = np.linspace(-2.5, 2.5, 70)
field = lambda X, Y: np.exp(-(X**2 + Y**2) / 2.4) - 0.6 * np.exp(-((X - 1.2)**2 + (Y + 0.7)**2) / 0.8)

p = Plot(400, 640, style=PlotStyle.scaled(13), background="white")
p.addContour(xs, ys, field, levels=20, filled=True, cmap="coolwarm",
             colorbar=True, colorbar_label="Potential")
p.addContour(xs, ys, field, levels=[-0.4, -0.2, 0.2, 0.5, 0.8],
             filled=False, color="#0f172a", thickness=1.1,
             dashed="negative", inline_labels=True)
p.easyAxes(directed=False, grid=False)
p.addAxisLabels("x", "y")
p.addTitle("Filled iso-band contours with labeled iso-lines")
p.save("contour.svg")
```

- **Why vector iso-bands instead of 2D SVG gradients?** Browser SVG engines
  only support 1D `<linearGradient>` and `<radialGradient>` (SVG 2 mesh
  gradients are not supported in browsers). `addContour(..., filled=True)`
  generates watertight vector iso-band `<path>` polygons (merging interior cell
  runs for compact SVG size) while rendering the continuous **colorbar** with an
  SVG `<linearGradient>`. Use `levels=10..14` for stepped bands or
  `levels=24..36` for smooth continuous-looking vector shading.
- **Inline labels & negative dashing**: on line contours (`filled=False`),
  `inline_labels=True` places rotated level values with a crisp background halo
  along curves, and `dashed="negative"` automatically dashes negative contour
  levels per scientific convention.

## Histograms, KDE overlays, and empirical CDFs

`addHistogram(data, ...)` draws `"bar"`, `"stepfilled"`, or `"step"` histograms
(using Freedman–Diaconis / Sturges `"auto"` binning by default, or geometric
bins automatically when `xscale="log"`) with an optional pure-NumPy Gaussian
kernel density overlay (`kde=True`), while `addEcdf(data, ...)` plots exact
step-function empirical CDFs or complementary survival curves
(`complementary=True`, ideal with `yscale="log"`):

```python
import numpy as np
from svgflow import Plot, PlotStyle

rng = np.random.default_rng(42)
ctrl = rng.normal(24.0, 3.4, 300)
treat = rng.normal(19.5, 2.8, 300)

p = Plot(360, 660, style=PlotStyle.theme("ocean", base_size=13), background="white")
p.easyAxes(directed=False, grid=True)
p.addHistogram(ctrl, histtype="stepfilled", opacity=0.45, kde=True, label="Control")
p.addHistogram(treat, histtype="stepfilled", opacity=0.45, kde=True, label="Treatment")
p.addAxisLabels("Latency (ms)", "Count")
p.addTitle("Latency distributions with Gaussian KDE")
p.addLegend()
p.save("histogram.svg")
```

Both are also available declaratively in `DataFramePlots` via `kind="histogram"`
(with `bins=`, `density=`, `kde=`) and `kind="ecdf"` (with `complementary=`).

## Violin and half-violin raincloud plots

`addViolinPlot(data, positions=..., ...)` renders smooth kernel-density
envelopes (`side="both"` for classic symmetric violins, or `side="right"` /
`"left"` for half-violins) paired with an inner Tukey IQR box + median dot
(`show_box=True`), optional mean diamond (`show_means=True`), and deterministic
jittered sample points (`show_points=True` for raincloud plots):

```python
import numpy as np
from svgflow import Plot, PlotStyle

rng = np.random.default_rng(7)
cohorts = [
    rng.normal(25, 3.0, 80),
    np.concatenate([rng.normal(19, 1.8, 45), rng.normal(30, 2.0, 35)]),
    rng.lognormal(3.2, 0.22, 80),
]

p = Plot(380, 680, style=PlotStyle.theme("nord", base_size=13), background="white")
p.easyAxes(directed=False, grid=True)
p.addViolinPlot(cohorts, side="right", color="cycle",
                show_box=True, show_means=True, show_points=True,
                labels=["Gaussian", "Bimodal", "Log-normal"])
p.addAxisLabels("Cohort", "Response time (ms)")
p.addTitle("Half-violin raincloud comparison")
p.save("violin.svg")
```

## Gantt charts

`addGantt(tasks, ...)` plots project schedules, timelines, and horizontal
execution intervals. Each task can be a tuple `(name, start, end[, color[, progress]])`
or a dictionary (`task`, `start`, `end` or `duration`, optional `color`,
`progress` in `[0, 1]`, `text`, or explicit `row`). Tasks with `start == end`
render as diamond milestones:

<!-- render: core -->
```python
from svgflow import Plot, PlotStyle

tasks = [
    {"task": "Specification", "start": 0, "end": 3, "progress": 1.0, "text": "100%"},
    {"task": "Core Engine", "start": 2, "end": 7, "progress": 0.8, "text": "80%"},
    {"task": "Vector Export", "start": 5, "end": 10, "progress": 0.5, "text": "50%"},
    {"task": "Docs & Tests", "start": 7, "end": 12, "progress": 0.25, "text": "25%"},
    {"task": "v2.0 Release", "start": 12, "end": 12},  # milestone diamond
]

p = Plot(360, 720, x_range=(0, 14), y_range=(0, 5),
         style=PlotStyle.theme("default", base_size=13),
         extra_margins=(60, 0, 0, 0), background="white")
p.addAxes()
p.addTicksX([(w, f"W{w}") for w in range(0, 15, 2)], grid=True)
p.addGantt(tasks, bar_height=24, color="cycle", corner_radius=5)
p.addVLine(6.0, color="#dc2626", dashed=True, thickness=1.8, label="Today (W6)")
p.addAxisLabels("Timeline (weeks)", "Workstream")
p.addTitle("Release roadmap Gantt chart")
p.addLegend(anchor="NE")
p.save("gantt.svg")
```

![Gantt chart example](figures/plotting-gantt.svg)

Unique task names are ordered top-to-bottom automatically so the first task in
the list sits on the top row. With `x_range="auto"`, `y_range="auto"`, and
`bar_height="auto"` (all defaults), `addGantt` automatically sets
`y_range=(0, len(unique_tasks))`, infers the horizontal timeline range, expands
the left margin for task names, and proportions bar heights to row pitch.

## Heatmaps

`addHeatmap(data, ...)` draws a 2D color-mapped grid with an optional vertical
colorbar, centered category ticks (`x_labels` / `y_labels`), optional inline
value annotations (`annotate=True` or a format string like `"{:.2f}"` with
automatic contrast text color), and per-cell hover tooltips in HTML reports and
presentations:

```python
import numpy as np
from svgflow import Plot, PlotStyle

corr = np.array([
    [1.00, 0.72, -0.35, 0.18],
    [0.72, 1.00, -0.48, 0.31],
    [-0.35, -0.48, 1.00, -0.62],
    [0.18, 0.31, -0.62, 1.00],
])
names = ["Demand", "Price", "Lead Time", "Buffer"]

p = Plot(400, 540, style=PlotStyle.scaled(13), background="white")
p.addHeatmap(
    corr,
    x_labels=names,
    y_labels=names,
    cmap="coolwarm",
    vmin=-1,
    vmax=1,
    colorbar=True,
    colorbar_label="Correlation (r)",
    annotate="{:+.2f}",
)
p.addTitle("Feature correlation matrix")
p.save("heatmap.svg")
```

Built-in colormaps in `COLORMAPS` include `"viridis"` (default), `"plasma"`,
`"inferno"`, `"magma"`, `"cividis"`, `"blues"`, `"greens"`, `"oranges"`,
`"reds"`, `"purples"`, `"ylgnbu"`, `"ylorrd"`, diverging `"coolwarm"`, `"rdbu"`,
`"bwr"`, and `"grayscale"` (or pass any sequence of `>= 2` hex/named colors such
as `cmap=("#f0f9ff", "#0284c7", "#0c4a6e")`). Calling `addHeatmap` before
`addAxes()` reserves right-margin space for the colorbar automatically.

## Bubble plots

`addBubblePlot(x, y, sizes, ...)` draws a Plotly-style variable-size circle
scatter plot where marker size encodes a third variable (and optional numeric
`color=` + `cmap=` encodes a fourth variable):

```python
import numpy as np
from svgflow import Plot, PlotStyle

p = Plot(380, 620, x_range=(0, 30), y_range=(85, 100),
         style=PlotStyle.theme("ocean", base_size=13), background="white")
p.addBubblePlot(
    x=[4, 9, 15, 22, 26],
    y=[98.6, 97.4, 95.8, 92.5, 89.2],
    sizes=[120, 340, 620, 480, 910],
    color=[1.1, 1.4, 1.9, 2.5, 3.2],
    cmap="plasma",
    colorbar=True,
    colorbar_label="Cost ($/unit)",
    size_range=(6, 24),
    size_label="Annual volume",
    label="SKUs",
)
p.easyAxes(directed=False, grid=True)
p.addAxisLabels("Mean lead time (days)", "Fill rate (%)")
p.addTitle("SKU volume & unit cost by lead time")
p.save("bubbles.svg")
```

- **Area-proportional sizing**: `scale_by="area"` (default) scales circle *area*
  linearly between `size_range=(r_min, r_max)` user-unit radii (`scale_by="radius"`
  scales radius linearly). Pass `size_norm=(s_min, s_max)` so multiple
  `addBubblePlot` series share one consistent size scale.
- **Hoverable overlapping bubbles**: larger circles are drawn before smaller
  ones in SVG z-order so inner bubbles remain visible and hoverable.
- **`DataFramePlots` shortcut**: pass `kind="bubble", size="column_name"` to
  `DataFramePlots` to build interactive dropdown/slider bubble reports directly
  from a table.

## Automatic and manual ticks

`easyAxes()` draws axes plus `easyTicks()`. Its defaults include directed
axes, thickness 2, and no grid. Pass `xformat=` and/or `yformat=` (e.g.
`yformat="{:.0%}"`, `"${:,.0f}"`, or a callable) to format ticks and hover
tooltips directly without manual tick building. `easyTicks()` uses about 0.01 ticks per canvas
unit (clamped between 0.005 and 0.05) and by default (`nice=True`) rounds tick
intervals to clean `1`, `2`, `2.5`, or `5 x 10^k` steps with compact labels
(no trailing `.00` clutter on integer ticks). Pass `nice=False` to restore
legacy `linspace` ticks formatted with two decimal places (`f"{x:.2f}"`).
`PlotStyle.scaled()` does not change tick density.

Manual ticks take `(data_position, displayed_label)` pairs:

<!-- render: core -->
```python
from svgflow import Plot, PlotStyle

p = Plot(380, 700, x_range=(-0.5, 3.5), y_range=(0, 100),
         style=PlotStyle.scaled(13), extra_margins=(0, 50, 0, 0))
p.addAxes()
p.addTicksX(list(enumerate(["North region", "South region", "East region", "West region"])),
             rotation=-30, grid=False)
p.addTicksY([(0, "0%"), (25, "25%"), (50, "50%"), (75, "75%"), (100, "100%")])
p.addBarPlot([0, 1, 2, 3], [65, 85, 52, 74], color="teal", bar_width=60)
p.addAxisLabels("Region", "Completion")
p.addTitle("Custom tick labels")
p.save("custom-ticks.svg")
```

![Rendered custom ticks example](figures/plotting-custom-ticks.svg)

Manual tick methods default to `grid=True`, unlike `easyAxes`/`easyTicks`.
The minimum-range endpoint gets a label but no notch/grid line. Labels can
be multiline. In `addTicksX`, `easyTicks`, `easyAxes`, `addHeatmap`, and
`addBoxPlot`, x-tick `rotation` defaults to `"auto"`, which measures label
bounding boxes with font metrics—keeping ticks horizontal (`0` degrees) when
clear and automatically rotating (`-30`..`-90` degrees) when adjacent labels
would collide. Pass an explicit angle (e.g. `rotation=0` or `rotation=-45`) to
override. Rotated x labels anchor at their end for negative rotation or their
start for positive rotation; use `text_anchor` to override.
`notch_length` is the total tick length centered on the axis. `pad` overrides
the notch-end-to-label gap in canvas units.

## Axis labels, titles, and spacing

Call `addAxisLabels()` **after ticks**: it uses the measured tick extents.
The y label rotates -90 degrees by default; `yrot` is added to that rotation.
`xrot` is the x-label rotation. Optional `xlatex`, `ylatex` and `latex` on
titles invoke external math rendering, automatically measuring rendered TeX
dimensions to expand plot margins and canvas bounds so equations never clip.
The `color` argument is applied to both plain and LaTeX labels/titles.

`PlotStyle` defines consistent size and spacing defaults:

| Field | Default | Unit / meaning |
| --- | --- | --- |
| `tick_size` | 16 | Tick label font size |
| `label_size` | 16 | Axis label font size |
| `title_size` | 18 | Title font size |
| `tick_length` | 10 | Total notch length in canvas units |
| `tick_pad` | 0.35 | Notch-end gap as a multiple of tick size |
| `label_pad` | 0.5 | Tick-label-to-axis-label gap as a multiple of label size |
| `title_pad` | 0.6 | Plot-top-to-title gap as a multiple of title size |
| `outer_pad` | 8 | Automatic layout outer border in canvas units |
| `line_height` | 1.2 | Text extent and margin estimate multiplier |
| `axis_gap` | 6 | Clearance between the plot boundary and the back of an axis arrowhead (or undirected axis end) in canvas units |
| `palette` | `"default"` | Series color cycle (preset name in `PALETTES` or sequence of color strings) |

<!-- render: core -->
```python
from svgflow import Plot, PlotStyle

style = PlotStyle.theme("vibrant", base_size=12, label_pad=0.65, outer_pad=12)
larger = style.copy(tick_size=14, label_size=14)
p = Plot(340, 600, style=larger, x_range=(0, 10), y_range=(0, 1000))
p.easyAxes()
p.addPlot([0, 5, 10], [100, 600, 900], label="series 1")  # auto-assigned from palette
p.addPlot([0, 5, 10], [800, 400, 200], label="series 2")  # shifts to next palette color
p.addAxisLabels("Distance", "Value", xpad=35, ypad=70)
p.addTitle("Explicit label gaps", pad=14)
p.save("spacing.svg")
```

![Rendered spacing example](figures/plotting-spacing.svg)

When `color` is omitted (`None`) on `addPlot()`, `addScatterPlot()`, or
`addBarPlot()`, the plot automatically assigns the next color from
`style.palette` via `p.nextColor()` (and `p.resetColors()` resets the cycle).
Explicitly passing `color=...` uses that color without advancing the automatic
cycle. Built-in palette presets in `PALETTES` (`PlotStyle.theme(name, ...)` or
`PlotStyle(palette=name)`, listed via `PlotStyle.themes()`) are `"default"`,
`"vibrant"`, `"pastel"`, `"colorblind"`, `"ocean"`, `"warm"`, `"monochrome"`,
`"forest"`, `"lavender"`, `"rose"`, `"sunset"`, `"nord"`, `"earth"`,
`"solarized"`, `"neon"`, `"sunlight"`, `"amber"`, `"emerald"`, `"teal"`,
`"ember"`, and `"evergreen"`. `PlotStyle` also accepts `ink_color`,
`grid_color`, `legend_bg`, and `legend_border` for dark or tinted backgrounds.

`scaled(base)` sets ticks/labels to base, title to `1.15*base`, notch
length to `0.625*base`, and `axis_gap` to `0.375*base` (rounded to two decimals). Gap fractions stay unchanged.
`copy()` derives a new style; using the same style instance in several plots
shares a mutable object. Later mutations affect future drawing calls, not
already emitted text or the layout estimated at construction.

Explicit `pad`/`xpad`/`ypad` values are canvas units. `xpad` measures from
the x-axis to the top of its label; `ypad` from the y-axis to the center line
of its rotated label. They are not identical geometric conventions.

## Anatomy of a plot

The orange annotations name the layout values used by `PlotStyle` and the
margin parameters of `Plot`:

![Anatomy of a plot](figures/showcase-anatomy.svg)

## Palettes and themes

`PlotStyle.theme(name)` selects a series palette and `FlowStyle.theme(name)`
a flow color scheme:

![Built-in palettes and flow themes](figures/showcase-themes.svg)

## Automatic and explicit margins

Defaults are `origin="auto", margins="auto"`. Using built-in font metrics, `Plot`
automates spacing across all four sides:
- **Setup margins**: `addTicksX` (including auto-rotated labels), `addTicksY`
  (such as wide custom strings or row names), `addAxisLabels` (single- or
  multi-line), `addTitle` (auto-wrapping over-wide titles), and `addHeatmap` /
  `addBubblePlot` colorbars automatically adjust `(O_x, O_y, m_x, m_y)` so the
  plot area and labels fit cleanly inside `(height, width)` (or grow the canvas
  if `(height, width)` is too small to preserve a readable plot area).
- **Order-independent bounds protection**: Even when ticks, multi-line axis
  labels, titles, Gantt duration annotations, or colorbars are drawn *after*
  data layers, `Plot` shifts and expands the SVG bounds automatically so no
  text or colorbar clips off any edge.

If you want extra outer breathing room on top of automatic margins, pass `extra_margins`:

```python
from svgflow import Plot

p = Plot(420, 700, x_range=(0, 10), y_range=(0, 100),
         extra_margins=(30, 50, 10, 15))  # left, bottom, right, top
```

Extra margins apply to the automatic part of the layout. Alternatively set
the bottom-left origin and right/top margins explicitly:

```python
from svgflow import Plot

p = Plot(400, 700, origin=(100, 310), margins=(30, 50),
         x_range=(0, 10), y_range=(0, 100))
legacy = Plot(400, 700, origin=None, margins=None)
# legacy: origin=(0.15*width, 0.85*height), margins=(0.10*width, 0.10*height)
```

Too-small auto layouts warn and fall back to percentages. Axis label calls
warn for some detected left/bottom overflow, but not every possible overlap
or rotation. Inspect the generated drawing. `tickExtent("x")`/`tickExtent("y")`
report the recorded outward tick-label extent in canvas units, falling back
to half a default notch before ticks are drawn.

## Legends

Add `label=` to series, then call `addLegend()`. At least one labeled series
is required. Entries are grouped by type: bar, line (`plot`), then scatter;
insertion order is preserved within each type. Repeated labels are not deduplicated.

`anchor` defaults to `"auto"`, which scores all eight compass candidates (`"NE"`,
`"NW"`, `"SE"`, `"SW"`, `"N"`, `"S"`, `"E"`, `"W"`, located inside the plot with
approximately 5% inset) against plotted lines, splines, bars, scatter markers,
bubbles, bands, box plots, and heatmap cells—picking an unobstructed corner
(preferring `"NE"` when clear) or minimizing overlap when every corner is busy.
Pass any explicit compass string (`p.addLegend(anchor="NW")`) to pin the
location inside the plot, pass outside panel anchors `"right"`, `"bottom"`, or
`"top"` (`p.addLegend(anchor="right")` or `p.addLegend(anchor="bottom", columns=4)`)
to place the legend in a dedicated outside panel and recalculate the canvas/figure
dimensions automatically, or pass `position=(x, y)` for a custom canvas-space location:

<!-- render: core -->
```python
from svgflow import Plot

p = Plot(350, 650, x_range=(0, 10), y_range=(0, 10))
p.easyAxes()
p.addPlot([0, 10], [1, 8], label="trend", color="royalblue", thickness=2)
p.addLegend(position=(110, 60), text_size=13, marker_scale=1.1,
             box_color="white", box_border_color="gray", box_opacity=0.9)
p.save("legend-position.svg")
```

![Rendered legend position example](figures/plotting-legend-position.svg)

Position is a canvas-space reference near the top-left; the box starts
`5*marker_scale` units left of its x value. It overrides an anchor. If using
`anchor=None`, provide a position. `box_opacity` affects the box only, so text
and symbols remain readable. The default box is white with a silver outline at
0.92 opacity; override `box_color`/`box_border_color` to restyle it. Legend marker sizes use the
legend's `marker_scale`, independently of the original scatter sizes. When embedded in
[`HtmlReport`](html-reports.md) or [`Presentation`](presentations.md), legend rows become
interactive automatically: hover a row to highlight that series, click to toggle its
visibility, or double-click (`Alt`-click) to solo it.

## Interactive hover tooltips (HTML reports and presentations)

When a `Plot` is embedded in an [`HtmlReport`](html-reports.md) or
[`Presentation`](presentations.md), every plotted mark (line/spline/step
vertices, scatter markers, vertical/horizontal bars, box-and-whisker summaries
and outliers, Gantt tasks/milestones, error bars, labeled bands, and reference
lines) carries hover metadata (`data-sf-tip`) enabled by default. Moving the
cursor anywhere inside a line/step plot area snaps a vertical crosshair to the
nearest `x` value and compares all curves at that position in one card, while
scatter plots snap within cursor proximity. These attributes and invisible
vertex hit targets leave zero visual trace in standalone `.svg`, `.png`, and
`.pdf` exports.

Customize or disable tooltips per series with `tooltip=`, or per plot with
`Plot(..., tooltips=False)`:

```python
from svgflow import Plot

p = Plot(320, 560, x_range=(0, 4), y_range=(0, 100))
p.addTicksX([(1, "Q1"), (2, "Q2"), (3, "Q3")])
p.addPlot([1, 2, 3], [42.5, 68.125, 81.0], label="Margin",
          tooltip="{label} ({x_label}): {y:.1f}%")
p.addScatterPlot([1, 2, 3], [40, 65, 80], tooltip=["Baseline Q1", "Baseline Q2", "Baseline Q3"])
p.addHLine(50, label="Target", tooltip="Target: {y:.0f}%")
```

`tooltip` accepts:
- `None` / `True` (default): automatic exact values (respecting custom non-numeric tick labels from `addTicksX` / `addTicksY`).
- `False`: disables tooltips on that series or mark.
- `str`: a Python `.format(...)` template (`{x}`, `{y}`, `{x_label}`, `{y_label}`, `{label}`, `{i}`; plus `{median}`, `{q1}`, `{q3}`, `{iqr}`, `{whislo}`, `{whishi}`, `{mean}` on `addBoxPlot`, and `{name}`, `{start}`, `{end}`, `{duration}`, `{progress}` on `addGantt`).
- `Sequence[str]`: one string (or `(header, body)` tuple, or `None` to skip) per point.
- `callable`: `fn(x, y) -> str` on 2D series, or `fn(info_dict) -> str` on `addBoxPlot` / `addGantt`.

Next: [Subplots](figures.md) and [practical recipes](recipes.md).
