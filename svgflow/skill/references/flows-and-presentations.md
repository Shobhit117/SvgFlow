# `Flow` Diagrams & `Presentation` Slide Decks Reference

Load this reference when building architecture/pipeline `Flow` diagrams or single-file HTML/PDF `Presentation` slide decks.

---

## 1. `Flow` & `FlowStyle` (Routed Diagrams)

Prefer the **zero-coordinate auto-layout helpers** (`addRow`, `addColumn`, `addGrid`) over hand-calculating pixel coordinates whenever nodes follow a pipeline, stack, or branching DAG.

```python
from svgflow import Flow, FlowStyle

# Themes: "default", "ocean", "forest", "sunset", "slate", "lavender", "minimal",
#         "rose", "nord", "earth", "solarized", "midnight", "carbon", "dracula"
# Omit height/width (Flow()) for automatic tight sizing, or pass explicit (height, width)
# — auto_bounds=True automatically expands/shifts bounds if loops or labels overflow!
f = Flow(style=FlowStyle.theme("ocean"), background="white")

# 1D horizontal pipeline (auto-sizes boxes uniformly & reserves arrow/edge-label gaps):
ids = f.addRow(
    [
        "Ingest ERP",
        ("fit", "Fit Demand\nPMF", "Negative Binomial MLE"),  # (id, label[, hover_tooltip])
        ("opt", "Optimize Policy", "Target fill rate >= 98%"),
        "Publish",
    ],
    edge_labels=["raw", "PMF", "s, S"],
    pad=24,
)
# Obstacle-aware feedback loop (auto-detours below intermediate boxes with zero waypoints!):
f.addElbowEdge("Publish", "Ingest ERP", label="nightly recalibration")
```

### Branching DAGs with `addGrid` (Zero Pixel Math)
Use `None` for empty grid cells and connect nodes via `(u, v[, label])` tuples:
```python
dag = Flow(300, 780, style=FlowStyle.theme("slate"), background="white")
dag.addGrid(
    [
        [None,                 ("dem", "Fit Demand"),    None],
        [("ing", "Ingest"),    None,                     ("pol", "Compute Policy")],
        [None,                 ("lt", "Fit Lead Time"),  None],
    ],
    connect=[
        ("ing", "dem"),
        ("ing", "lt"),
        ("dem", "pol", "PMF"),
        ("lt", "pol", "LT dist"),
    ],
    elbow=False,  # True routes orthogonal right-angle edges
)
```

### Manual Node Placement & Orthogonal / Loop Edges
When custom geometry is needed (remember: `Flow(height, width)`, node `(x, y)` is the **center**):
- `f.addNode(id, x, y, shape=None, label=None, color=None, border=None, *, tooltip=None)`
  - Shapes (note `'rectangle'` takes **`height` before `width`**, or `'auto'`!):
    - `("rectangle", "auto", "auto", 10)` or `("rectangle", height, width, corner_radius)`
    - `("stadium", "auto", "auto")` (pill)
    - `("diamond", "auto", "auto")` (decision rhombus)
    - `("circle", "auto")` or `("circle", radius)`
    - `("ellipse", "auto", "auto")` or `("ellipse", rx, ry)`
    - `("parallelogram", "auto", "auto", 60)` or `("parallelogram", diag1, diag2, angle_deg)`
- **Inline KaTeX math in `Flow`**: Write `$...$` (or `\(...\)`) directly inside node labels and edge labels (e.g. `"Posterior Update\n$p(\\theta \\mid D) \\propto L(D \\mid \\theta)\\pi(\\theta)$"`). Python uses exact vendored KaTeX glyph & relation/operator metrics to size boxes and wrap lines tightly; `HtmlReport` and `Presentation` (`math=True`) upgrade them to crisp offline KaTeX automatically while standalone `.toSvg()` / `.save()` / `.export()` remain pure vector `<text>`.
- `f.addEdge(u, v, label=None, curvature=0, dashed=False, directed=True, *, tooltip=None)`
  - `curvature > 0` bends horizontal edges upward / vertical edges right (`0` = straight). Bidirectional/parallel edges between `{u, v}` automatically flip/offset colliding curvatures into symmetric lenses and slide labels collision-free.
- `f.addElbowEdge(u, v, from_port=None, to_port=None, waypoints=None, label=None, stub=None, directed=True, *, tooltip=None)`
  - `from_port` / `to_port`: `None` (automatic obstacle-aware selection) or `"N"` | `"S"` | `"E"` | `"W"` (note: `directed` defaults to `True` on `addElbowEdge`, `False` on `addEdge`!).
  - Automatically aligns attachment coordinates across overlapping opposing faces for straight 2-point arrows, spreads multiple edges sharing semicircular/circular/flat faces without trunk overlap, detours around intervening obstacles on a Hanan grid, and places/wraps edge labels collision-free.
- `f.addSelfEdge(node, theta1=60, theta2=120, curvature=None, label="retry", directed=True, *, port=None)` (`port="N" | "S" | "E" | "W"` centers the self-loop automatically on that cardinal face, including skewed parallelograms and wide boxes)

---

## 2. Single-File HTML Slide Decks (`Presentation` & `Slide`)

Every `Slide` is a `1280x720` (16:9 default) composite SVG `Figure` with a `rows x cols` layout grid. `deck.save("talk.html")` outputs a single offline HTML viewer with Presenter Console (`P`), Laser Pointer (`L`), Overview Grid (`G`), Zoom (`Z`), Clean Stage (`H`), and Beamer-style clickable TOC & `{ref:label}` / `{cite:key}` navigation.

```python
from svgflow import Presentation

# Themes: "default", "slate", "ocean", "forest", "lavender", "rose", "warm",
#         "paper", "nord", "solarized", "minimal", "midnight", "carbon", "dracula"
deck = Presentation(
    "Inventory Optimization Review",
    subtitle="Q4 Architecture & Benchmarks",
    theme="ocean",
    numbering="flat",
)
deck.addReference("croston1972", "Croston (1972). Forecasting and stock control for intermittent demands.")

deck.addTitleSlide(meta="Supply Chain Science · Dec 2026", notes="Welcome & framing.")
deck.addTocSlide("Outline")  # auto-populated even when placed BEFORE addSection calls!

deck.addSection("Architecture & Results")
s = deck.addSlide(
    "End-to-End Pipeline & Service Frontier",
    subtitle="Exact lead-time convolution outperforms normal approximations",
    rows=2, cols=2,
    width_ratios=[1.0, 1.35],
    notes=["Highlight the tail divergence above 95% fill rate.", "Press L for laser pointer."],
)

# Left column (spanning both rows): auto-fitting bullet card with nested sub-bullets
s.addBullets(
    [
        "Replaces Gaussian approximation {cite:croston1972}",
        ("Benchmark gains ({ref:fig:frontier}):", [
            "18% lower safety stock at 98% fill rate",
            "Zero stockout spikes on intermittent SKUs",
        ]),
        "Deploys as a single daily batch job ({ref:fig:dag})",
    ],
    row=0, col=0, rowspan=2,
    title="Key Takeaways",
    card=True,
)

# Top-right cell: Flow diagram
flow = s.subflow(0, 1, caption="Daily replenishment pipeline", label="fig:dag")
flow.addRow(["Ingest", "Convolve PMF", "Target Fill", "Order"], pad=16)

# Bottom-right cell: Plot
ax = s.subplot(1, 1, x_range=(90, 99.5), y_range=(0, 100), caption="Safety-stock frontier", label="fig:frontier")
ax.easyAxes(directed=False, grid=True, ticks_per_unit=0.02)
ax.addPlot([90, 95, 98, 99], [22, 38, 58, 79], thickness=2.5, label="Exact PMF")
ax.addPlot([90, 95, 98, 99], [24, 46, 74, 96], thickness=2.5, dashed=True, label="Gaussian")
ax.addAxisLabels("Target Fill Rate (%)", "Safety Stock (units)")
ax.addLegend(anchor="NW")

# Table & callout slide
s2 = deck.addSlide("Regional KPI Summary", rows=1, cols=2, width_ratios=[1.5, 1.0])
s2.addTable(
    {"Region": ["North", "Coastal", "Total"], "Fill Rate": [0.982, 0.971, 0.977], "Savings": [140000, 95000, 235000]},
    row=0, col=0,
    lines="booktabs",
    formats={"Fill Rate": "{:.1%}", "Savings": "${:,.0f}"},
    bold_rows=[-1],
    caption="Annualized holding-cost reduction.",
    label="tbl:savings",
)
s2.addTextBox(
    "$235K\nAnnualized holding-cost reduction across 1,015 SKUs ({ref:tbl:savings}).",
    row=0, col=1,
    title="Impact",
    card=True,
    align="center",
    valign="center",
)

deck.save("review_deck.html")
# Optional vector PDF export (requires Inkscape 1.2+): deck.export("review_deck.pdf")
```

### `Slide` Cell Helpers Quick List
- `s.addBullets(items, row=0, col=0, rowspan=1, colspan=1, *, title=None, auto_fit=True, card=False)` (supports inline `$...$` KaTeX math, `{ref:...}`, `{cite:...}`; harmonizes body font size & wrapped heading baselines across sibling cards in a row)
- `s.addTextBox(text, row=0, col=0, rowspan=1, colspan=1, *, title=None, align="left", valign="top", auto_fit=True, card=False)` (supports inline/display KaTeX math and row-level sibling card harmonization)
- `s.addEquation(tex, row=0, col=0, rowspan=1, colspan=1, *, title=None, caption=None, label=None, numbered=None, card=False)` (zero-toolchain offline KaTeX display equation)
- `s.addTable(data, row=0, col=0, rowspan=1, colspan=1, *, caption=None, label=None, lines="booktabs", formats=None, bold_rows=None, fit_width="auto", card=False)` (`fit_width="auto"` proportions compact tables comfortably and fits wide tables cleanly)
- `s.addImageBox(source, row=0, col=0, rowspan=1, colspan=1, *, title=None, caption=None, label=None, fit="contain", card=False)`
- `s.addLaTeXBox(tex, row=0, col=0, rowspan=1, colspan=1, *, title=None, caption=None, label=None, card=False, backend="latex")` (`backend="latex"` requires `pdflatex` + Inkscape; `backend="katex"` uses bundled KaTeX)
- `s.subplot(row=0, col=0, rowspan=1, colspan=1, *, x_range="auto", y_range="auto", xscale="linear", yscale="linear", caption=None, label=None) -> Plot` (auto-aligns plot boxes and coordinates scaling across sibling subplots; supports `$...$` KaTeX math in titles, axis labels, ticks & legends)
- `s.subflow(row=0, col=0, rowspan=1, colspan=1, *, style=None, caption=None, label=None) -> Flow` (supports `$...$` KaTeX math in node & edge labels)
- `s.addNotes(notes, *, append=True)` (supports `$...$` KaTeX math in Presenter Console)
