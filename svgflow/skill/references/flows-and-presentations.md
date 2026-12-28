# `Flow` Diagrams & `Presentation` Slide Decks Reference

Load this reference when building architecture/pipeline `Flow` diagrams or single-file HTML/PDF `Presentation` slide decks.

---

## 1. `Flow` & `FlowStyle` (Routed Diagrams)

Prefer the **zero-coordinate auto-layout helpers** (`addDag`, `addSwimlanes`, `addRow`, `addColumn`, `addGrid`, plus `addGroup` subgraph containers) over hand-calculating pixel coordinates whenever nodes follow a pipeline, stack, swimlane workflow, or branching/cyclic graph.

```python
from svgflow import Flow, FlowStyle

# Themes: "default", "ocean", "sky", "forest", "emerald", "sage", "teal", "sunlight",
#         "amber", "sunset", "slate", "lavender", "minimal", "rose", "nord", "earth",
#         "solarized", "midnight", "carbon", "dracula", "ember", "evergreen", "abyss",
#         "crimson", "solarized_dark"
# FlowStyle overrides: text_size=13, edge_text_size=11.5, edge_thickness=2, stub=20,
#                      corner_radius=6, label_gap=0.4, arrow_style="stealth"|"triangle"|"open"|"curved",
#                      arrow_size=1, self_loop_size=100, outer_pad=12, max_node_width="auto", edge_halo=True
# Omit height/width (Flow()) for automatic tight sizing, or pass explicit (height, width)
# — auto_bounds=True automatically expands/shifts bounds if loops or labels overflow!
# Pass solver="milp" (with optional `pip install "svgflow[optimize]"`) on Flow(...) or subflow(...)
# for global order-independent HiGHS MILP port + detour + 2D label optimization + VPSC refinement!
f = Flow(style=FlowStyle.theme("ocean"), background="white")

# 1D horizontal pipeline (auto-sizes boxes uniformly & reserves arrow/edge-label gaps;
# pass gap=60 or gap=[40, 80, 40] in px to override inter-node spacing manually; same on addColumn):
ids = f.addRow(
    [
        "Ingest ERP",
        ("fit", "Fit Demand\nPMF", "Negative Binomial MLE"),  # (id, label[, hover_tooltip])
        ("opt", "Optimize Policy", "Target fill rate >= 98%"),
        "Publish",
    ],
    edge_labels=["raw", "PMF", "s, S"],
    pad=24,
    gap=None,  # None = auto spacing; float (px) or list[float] (len - 1) overrides corridor gaps
)
# Obstacle-aware feedback loop (auto-detours below intermediate boxes with zero waypoints!):
f.addElbowEdge("Publish", "Ingest ERP", label="nightly recalibration")
```

### Automatic Sugiyama DAG Layering & Subgraph Containers (`addDag` & `addGroup`)
Pass arbitrary `nodes` and `edges` (even with skip-layer arcs, feedback retry cycles, or self-loops!) to `addDag` (`direction="LR" | "TB" | "RL" | "BT"`). Group nodes into labeled background containers either declaratively via `"group": "..."` / `groups=[...]` on `addDag`, or on any layout via `flow.addGroup(nodes, label=..., header_band=True, dashed=True)` (supports nesting by passing inner group IDs; external non-member arrows detour around groups automatically!):
```python
g = Flow(style=FlowStyle.theme("ocean"), background="white")
layers = g.addDag(
    nodes=[
        {"id": "ing", "label": "Ingest Events", "shape": "stadium", "group": "Ingress Tier"},
        {"id": "ok",  "label": "Schema Valid?", "shape": "diamond", "group": "Ingress Tier"},
        {"id": "fe",  "label": "Feature Join",  "group": "Online Scoring"},
        {"id": "mdl", "label": "Policy Solve",  "group": "Online Scoring"},
        {"id": "dlq", "label": "Kafka DLQ",     "shape": "parallelogram"},
        {"id": "out", "label": "Emit Action",   "shape": "stadium"},
    ],
    edges=[
        ("ing", "ok", "avro"),
        ("ok",  "fe", "Yes"),
        ("ok",  "dlq", {"label": "No", "color": "#dc2626", "dashed": True}),
        ("fe",  "mdl", "state"),
        ("mdl", "out", "commit"),
        ("mdl", "fe",  {"label": "cache miss", "dashed": True}),  # feedback cycle handled automatically!
    ],
    direction="LR",       # "LR" | "TB" | "RL" | "BT"
    layer_gap=None,       # None = auto label/fan-out spacing, or float / list[float] (px)
    node_gap=None,        # None = auto within-layer spacing, or float (px)
)
# Standalone / nested subgraph container around any existing node IDs or group IDs:
# g.addGroup(["dlq"], label="Quarantine", header_band=True, dashed=True, pad=16)
```

### Cross-Functional Swimlanes (`addSwimlanes`)
Use `addSwimlanes` for horizontal (row-band) or vertical (column-band) multi-tier workflows. Use `None` placeholders to align explicit stage columns, or pass `auto_rank=True` to assign topological stages automatically from `edges`:
```python
sw = Flow(style=FlowStyle.theme("slate"), background="white")
sw.addSwimlanes(
    [
        ("Client",  [("req", "POST /orders"), None, ("ack", "202 Accepted")]),
        ("Gateway", [("gw", "Envoy mTLS"), ("jwt", "JWT Valid?"), None]),
        ("Storage", [None, ("db", "Append Ledger"), ("cdc", "Outbox Event")]),
    ],
    edges=[
        ("req", "gw", "HTTPS"),
        ("gw", "jwt", "bearer"),
        ("jwt", "db", "Valid"),
        ("db", "cdc", "tx"),
        ("cdc", "ack", {"label": "poll URI", "dashed": True}),
    ],
    orientation="horizontal",  # "horizontal" (left header cells) or "vertical" (top header cells)
    auto_rank=False,           # True computes topological stages automatically from edges
    lane_gap=0,                # >0 separates lanes into rounded cards
)
```

### Branching & Mixed-Shape Matrices with `addGrid` (Explicit Row/Col Control)
Use `None` for empty grid cells, dict node specs (`{"id": ..., "label": ..., "shape": ..., "color": ..., "border": ...}`) to mix shapes/colors per cell, `uniform_size=False` when mixing compact circles/diamonds with large boxes, and `connect=False` + `addElbowEdge(...)` when styling individual branches (`dashed`, `color`, loops). Pass `gap=70` or `col_gap=80, row_gap=55` (or per-corridor lists like `col_gap=[50, 110]`) to tune grid spacing manually:
```python
dag = Flow(style=FlowStyle.theme("slate"), background="white")
dag.addGrid(
    [
        [None,                                                   ("dem", "Fit Demand"),                               None],
        [{"id": "ing", "label": "Ingest", "shape": "stadium"},   {"id": "ok", "label": "Drift OK?", "shape": "diamond"}, ("pol", "Compute Policy")],
        [None,                                                   {"id": "lt", "label": "Lead Time", "shape": "parallelogram"}, None],
    ],
    uniform_size=False,
    col_gap=None,  # None = auto; float (px) or [g0, g1, ...] overrides horizontal column gaps
    row_gap=None,  # None = auto; float (px) or [g0, g1, ...] overrides vertical row gaps
    connect=False,
)
dag.addElbowEdge("ing", "dem", label="orders")
dag.addElbowEdge("ing", "lt", label="ASN")
dag.addElbowEdge("dem", "ok", label="PMF")
dag.addElbowEdge("ok", "pol", label="Yes")
dag.addElbowEdge("ok", "dem", label="No: refit", color="#dc2626", dashed=True)
dag.addElbowEdge("lt", "pol", label="LT dist")
```
*(Sub-region composition note: `addRow(..., y=..., x_range=(x0, x1))`, `addColumn(..., x=..., y_range=(y0, y1))`, and `addGrid(..., x_range=..., y_range=...)` also accept pixel sub-region bounds when placing multiple separate sub-layouts onto one shared `Flow` canvas; for normal single-layout spacing control, use `gap` / `col_gap` / `row_gap` instead.)*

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
- **Inline KaTeX math in `Flow`**: Write `$...$` (or `\(...\)`) directly inside node labels and edge labels (e.g. `"Posterior Update\n$p(\\theta \\mid D) \\propto L(D \\mid \\theta)\\pi(\\theta)$"`). Python uses exact vendored KaTeX glyph & relation/operator metrics to size boxes and wrap lines tightly; `HtmlReport` and `Presentation` (`math=True`) upgrade them to crisp offline KaTeX automatically while standalone `.toSvg()` / `.save()` remain pure vector `<text>` by default (or pass `katex=True` on `.save("flow.svg", katex=True)` / `backend="playwright"` on `.export(...)` for standalone KaTeX SVGs, PNGs, and PDFs).
- `f.addEdge(u, v, label=None, curvature=0, dashed=False, directed=True, *, arrow_style=None, tooltip=None)`
  - `curvature > 0` bends horizontal edges upward / vertical edges right (`0` = straight). `directed`: `False` | `True` (`"end"`) | `"start"` | `"both"`. Bidirectional/parallel edges between `{u, v}` automatically flip/offset colliding curvatures into symmetric lenses and slide labels collision-free.
- `f.addElbowEdge(u, v, from_port=None, to_port=None, waypoints=None, label=None, label_segment="longest", stub=None, corner_radius=None, directed=True, *, arrow_style=None, tooltip=None)`
  - `from_port` / `to_port`: `None` (automatic obstacle-aware selection) or `"N"` | `"S"` | `"E"` | `"W"` (note: `directed` defaults to `True` on `addElbowEdge`, `False` on `addEdge`!).
  - Automatically aligns attachment coordinates across overlapping opposing faces for straight 2-point arrows, spreads multiple edges sharing semicircular/circular/slanted/flat faces without trunk overlap, detours around intervening obstacles on a Hanan grid, and places/wraps edge labels collision-free. Pass `label_segment=0` (or segment index) or `waypoints=[(x1, y1), ...]` to override manually.
- `f.addSelfEdge(node, theta1=60, theta2=120, curvature=None, label="retry", directed=True, *, port=None)` (`port="N" | "S" | "E" | "W"` centers the self-loop automatically on that cardinal face, including skewed parallelograms and wide boxes)
- `with f.batch():` — optional single-pass routing context for large custom graphs or arbitrary declaration order (inside `batch()`, `addElbowEdge` may even be called before `addNode`; outside `batch()`, adding a late `addNode` also automatically re-routes earlier elbow edges around it).

---

## 2. Single-File HTML Slide Decks (`Presentation` & `Slide`)

Every `Slide` is a `1280x720` (16:9 default) composite SVG `Figure` with a `rows x cols` layout grid. `deck.save("talk.html")` outputs a single offline HTML viewer with Presenter Console (`P`), Laser Pointer (`L`), Overview Grid (`G`), Zoom (`Z`), Clean Stage (`H`), and Beamer-style clickable TOC & `{ref:label}` / `{cite:key}` navigation.

```python
from svgflow import Presentation

# Themes: "default", "slate", "ocean", "sky", "forest", "emerald", "sage", "teal",
#         "sunlight", "amber", "sunset", "lavender", "rose", "warm", "paper", "nord",
#         "solarized", "minimal", "midnight", "carbon", "dracula", "ember",
#         "evergreen", "abyss", "crimson", "solarized_dark"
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
# Optional vector PDF export via Inkscape 1.2+: deck.export("review_deck.pdf")
# Or via optional svgflow[playwright] (includes KaTeX math, or per-slide "png"/"svg"):
# deck.export("review_deck.pdf", backend="playwright")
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
