# SvgFlow

![SvgFlow](docs/logo/svgflow-wordmark.svg)

**SvgFlow** is a lightweight Python library (**only `numpy` required**) for creating publication-quality SVG plots, routed flow diagrams, LaTeX math figures, and **zero-dependency single-file HTML** reports and slide decks.

**[Documentation](docs/README.md)** · **[Plotting](docs/plotting.md)** · **[Subplots](docs/figures.md)** · **[Flow Diagrams](docs/flow-diagrams.md)** · **[LaTeX & Export](docs/composition-and-export.md)** · **[HTML Reports](docs/html-reports.md)** · **[HTML Presentations](docs/presentations.md)** · **[API Reference](docs/README.md#api-reference)**

---

## Highlights

### Publication Plots & Multi-Panel Dashboards

Build rich scientific figures with shaded bands, step curves, reference lines, grouped/stacked bars, box plots, Gantt charts, font-aware automatic margins, and 15 built-in color palettes.

![Same mean, different tails](docs/figures/showcase-demand-tails.svg)

![Multi-panel dashboard built with Figure](docs/figures/showcase-dashboard.svg)

### Flow Diagrams & First-Class LaTeX Math

Route straight, curved, self-loop, and orthogonal elbow edges automatically clipped to node boundaries—and render LaTeX equations directly inside nodes, edge labels, titles, or axes.

![Optimization flow with LaTeX equations](docs/figures/readme-optimization-flow.svg)

![Themed routed pipeline diagram](docs/figures/showcase-pipeline.svg)

### Standalone Interactive HTML Reports & Slide Decks

Package interactive dataframe explorers (`DataFramePlots` + `HtmlReport`) or full 16:9 slide presentations (`Presentation` + `Slide`) into **one self-contained `.html` file**—inline SVGs, inline CSS/JS, 14 light/editorial/dark themes, and zero external dependencies.

![Composite presentation slide combining a Flow diagram, bullets, and a Plot](docs/figures/showcase-slide.svg)

---

## Installation

```bash
python -m pip install svgflow
```

- **Requirements**: Python 3.10+ and NumPy 1.23+ (pure-Python font metrics built in; no other Python packages required).
- **Optional external tools**: [Inkscape](https://inkscape.org/) for PNG/PDF raster/vector export; `pdflatex` + Inkscape/`dvisvgm`/`pdf2svg` for LaTeX math labels.

---

## Quick Examples

### 1. Plots & Subplot Grids (`Plot`, `Figure`)

```python
import numpy as np
from svgflow import Figure, PlotStyle

fig = Figure(420, 860, rows=1, cols=2, title="Forecast & Error Band",
             style=PlotStyle.theme("ocean", base_size=13), background="white")

x = np.linspace(0, 10, 60)
y = 40 + 18 * np.sin(x * 0.7) + 3 * x

ax = fig.subplot(0, 0, x_range=(0, 10), y_range=(0, 100))
ax.easyAxes(directed=False, grid=True, ticks_per_unit=0.018)
ax.addFillBetween(x, y - 10, y + 10, opacity=0.2, label="90% band")
ax.addPlot(x, y, thickness=2.5, label="mean")
ax.addHLine(75, dashed=True, label="capacity")
ax.addAxisLabels("Horizon (weeks)", "Demand")
ax.addLegend(anchor="NW")

bars = fig.subplot(0, 1, x_range=(0.5, 4.5), y_range=(0, 100))
bars.easyAxes(directed=False, grid=True, ticks_per_unit=0.018)
bars.addBarPlot([1, 2, 3, 4], [62, 78, 54, 88], bar_width=32, corner_radius=4)
bars.addAxisLabels("Quarter", "Fill rate (%)")

fig.save("forecast.svg")
```

### 2. Flow Diagrams with LaTeX (`Flow`)

<!-- render: latex -->
```python
from svgflow import Flow, FlowStyle

style = FlowStyle(node_shape=("rectangle", 64, 180, 10),
                  node_color="aliceblue", node_border="steelblue",
                  text_size=32, edge_text_size=26)
f = Flow(230, 840, style=style)
f.addNode("loss", 150, 90, shape=("rectangle", 120, 260, 12), label=(
    r"\begin{aligned}\mathcal{L}(\theta)&=\frac{1}{n}\sum_{i=1}^{n}"
    r"(y_i-\theta^\top x_i)^2\\&\quad+\lambda\lVert\theta\rVert_2^2\end{aligned}"
), latex=True)
f.addNode("gradient", 450, 90, label=r"g_k=\nabla_\theta\mathcal{L}(\theta_k)", latex=True)
f.addNode("update", 720, 90, shape=("rectangle", 64, 200, 10),
          label=r"\theta_{k+1}=\theta_k-\eta_k g_k", latex=True, color="honeydew")
f.addEdge("loss", "gradient", directed=True)
f.addEdge("gradient", "update", directed=True)
f.addElbowEdge("update", "loss", from_port="S", to_port="S",
               waypoints=[(720, 205), (150, 205)],
               label=r"k\leftarrow k+1", latex=True)
f.save("optimization-flow.svg")
```

### 3. Interactive Dataframe HTML Reports (`DataFramePlots`, `HtmlReport`)

Generate one plot per unique key combination with cascading hierarchical drop-downs, **parameter slider bars** (`sliders=True` or `sliders=["a", "b"]`), multi-plot grids (`dropdowns=m`), and multi-table tabs—all in one shareable HTML file (works with pandas/polars DataFrames, column dicts, or row dicts):

```python
from svgflow import DataFramePlots, HtmlReport

report = HtmlReport("Quarterly Review", description="Offline interactive report")
report.addTab(
    DataFramePlots(sales_df, keys=["region", "product", "channel"],
                   x="month", y=["revenue", "target"], dropdowns=2,
                   sharey=True, theme="nord"),
    name="Sales",
)
report.addTab(
    DataFramePlots(sweep_df, keys=["a", "b", "c"], x="t", y="signal",
                   sliders=True, sharey=True, theme="ocean"),
    name="Parameter Sweep",
)
report.save("review.html")
```

### 4. Single-File HTML Presentations (`Presentation`, `Slide`)

Every `Slide` is a composite SVG `Figure` combining wrapped bullets, cards, `Plot` subplots, and `Flow` diagrams, bundled into a clean presentation viewer (keyboard/touch navigation, slide-jump menu, `G` thumbnail overview grid, `F` fullscreen, and `Ctrl+P` vector PDF printing):

```python
from svgflow import Presentation

deck = Presentation("Research Review", subtitle="Q4 Modeling", theme="ocean")
deck.addTitleSlide(meta="December 2026")

s = deck.addSlide("Pipeline & Results", rows=2, cols=2, width_ratios=[1, 1.3])
s.addBullets(
    ["Exact convolution captures bursty tails",
     ("Highlights:", ["41% lower p95 error", "14 light & dark themes"])],
    row=0, col=0, rowspan=2, title="Summary", card=True,
)
flow = s.subflow(0, 1)
flow.addNode("a", 120, flow.height / 2, label="Demand")
flow.addNode("b", 380, flow.height / 2, label="Policy")
flow.addEdge("a", "b", directed=True)

ax = s.subplot(1, 1, x_range=(0, 10), y_range=(0, 100))
ax.easyAxes(directed=False, grid=True)
ax.addPlot([0, 5, 10], [15, 52, 90], thickness=2.5)

# Per-slide dark mode ("midnight", "carbon", "dracula") or existing Canvas reuse:
deck.addSlide("Night Benchmark", canvas=ax, theme="midnight")
deck.save("slides.html")
```

---

## Documentation

| Topic | Guide |
| --- | --- |
| Getting started & coordinates | [docs/getting-started.md](docs/getting-started.md) |
| Shapes, curves, arrows & gradients | [docs/drawing.md](docs/drawing.md) |
| Text layout & custom font embedding | [docs/text-and-fonts.md](docs/text-and-fonts.md) |
| Plotting, palettes & subplot grids | [docs/plotting.md](docs/plotting.md) · [docs/figures.md](docs/figures.md) |
| Flow diagrams & orthogonal routing | [docs/flow-diagrams.md](docs/flow-diagrams.md) |
| SVG composition, LaTeX & PNG/PDF export | [docs/composition-and-export.md](docs/composition-and-export.md) |
| Interactive HTML reports from tables | [docs/html-reports.md](docs/html-reports.md) |
| Single-file HTML slide presentations | [docs/presentations.md](docs/presentations.md) |
| Practical recipes & troubleshooting | [docs/recipes.md](docs/recipes.md) · [docs/troubleshooting.md](docs/troubleshooting.md) |

## License

Released under the [MIT License](LICENSE).
