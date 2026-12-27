# HTML presentations and slide decks

[Documentation home](README.md) · [API reference](api/presentation.md)

`Presentation` and `Slide` build single-file HTML slide decks using the same
self-contained inline-SVG engine as [`HtmlReport`](html-reports.md). Every
slide is one composite SVG (`Slide` subclasses [`Figure`](figures.md), which
subclasses [`Canvas`](drawing.md)), and the output `.html` file bundles every
slide, theme, custom font, optional KaTeX math asset, and presenter viewer into
a single offline file with zero external dependencies.

## Your first slide deck

Save the following script as `first_deck.py` and run it with Python. It creates
a two-slide 16:9 presentation with a centered title slide and a two-column
content slide pairing wrapped bullets on the left with a plot on the right:

```python
import numpy as np
from svgflow import Presentation

deck = Presentation(
    "Quarterly Modeling Review",
    subtitle="Single-file SVG presentation",
    theme="ocean",          # 26 built-in themes; call SlideStyle.themes()
    aspect="16:9",          # 720 x 1280 (also "4:3" -> 720 x 960, "16:10" -> 800 x 1280)
    footer="Research Team · Q4 Review",
)

# Slide 1: centered title slide (uses the deck title and subtitle by default)
deck.addTitleSlide(meta="December 2026")

# Slide 2: split the content area into 1 row x 2 columns
s = deck.addSlide("Lead-Time Safety Stock", rows=1, cols=2, width_ratios=[1, 1.25])

# Left cell (row=0, col=0): wrapped bullet card
s.addBullets(
    [
        "Exact discrete convolution captures compound demand tails.",
        ("Key metrics:", ["41% lower p95 error", "Sub-2 ms runtime per SKU"]),
    ],
    row=0,
    col=0,
    title="Summary",
    card=True,
)

# Right cell (row=0, col=1): data plot sized automatically to that cell
ax = s.subplot(0, 1, x_range=(0, 10), y_range=(0, 100))
ax.easyAxes(directed=False, grid=True)
x = np.linspace(0, 10, 30)
ax.addPlot(x, 15 + 7.5 * x, thickness=2.5, label="Reorder point")
ax.addAxisLabels("Lead time (days)", "Safety stock (units)")
ax.addLegend(anchor="NW")

deck.save("talk.html")
```

Open `talk.html` in any modern browser. Each slide's SVG is gzip-compressed by
default and decompressed in the browser as slides are viewed; pass
`deck.save("talk.html", compress=False)` when you want plain uncompressed SVG
markup (see [Compression](html-reports.md#compression)).

---

## How positioning works on a slide

Understanding how `Slide` divides its canvas makes every layout method
predictable.

### 1. Slide canvas dimensions (`height` before `width`)

Like `Canvas(height, width)`, every `Slide` has fixed outer SVG dimensions in
user units (CSS pixels at `1:1` zoom), with `(0, 0)` at the **top-left** corner
and `(s.width, s.height)` at the **bottom-right** corner:

| `aspect=` | `s.height` | `s.width` | Coordinate range |
| --- | --- | --- | --- |
| `"16:9"` (default) | `720` | `1280` | `x` in `0 .. 1280`, `y` in `0 .. 720` |
| `"16:10"` | `800` | `1280` | `x` in `0 .. 1280`, `y` in `0 .. 800` |
| `"4:3"` | `720` | `960` | `x` in `0 .. 960`, `y` in `0 .. 720` |
| Custom `height=..., width=...` | `height` | `width` | `x` in `0 .. width`, `y` in `0 .. height` |

When viewing `talk.html`, the browser scales the entire vector slide uniformly
to fit the window or projector without distorting text, lines, or aspect ratio.

### 2. Header band, footer band, and the `rows × cols` content grid

When you call `deck.addSlide(...)` (or construct a standalone `Slide(...)`),
SvgFlow reserves outer margins and optional header/footer bands first, then
partitions the remaining rectangle into a **grid of `rows` horizontal rows by
`cols` vertical columns**:

1. **Outer margin (`padding`)**: defaults to `48` units on all four sides (from
   `SlideStyle.padding`; override per slide with `padding=...`).
2. **Top header band**: if you pass `title=...` and/or `subtitle=...`, SvgFlow
   measures and wraps the heading text, draws the horizontal divider rule
   (`show_rule=True`), and starts the content grid below it. Omit `title` and
   `subtitle` if you want the grid to start right at `y = padding`.
3. **Bottom footer band**: whenever `footer=...` is set or `slide_numbers=True`
   (the default on `Presentation`), space is reserved at the bottom so content
   cells never collide with the footer or the `k / N` slide badge.
4. **Content grid (`rows × cols`)**: the remaining interior box is split into
   `rows` rows and `cols` columns, separated by `wspace` horizontal units
   between columns (default `28`) and `hspace` vertical units between rows
   (default `24`).

### 3. Zero-based `(row, col)` indexing, spans, and size ratios

Grid cells use **zero-based `(row, col)` indices**, counting top-to-bottom and
left-to-right:

- `row=0` is the **top** row; `row=rows - 1` is the **bottom** row.
- `col=0` is the **left** column; `col=cols - 1` is the **right** column.
- **Default (`rows=1, cols=1`)**: the entire content area is one large cell at
  `(row=0, col=0)`. That is why `s.addTable(df)` or `s.addBullets(items)` with
  no `row`/`col` arguments fills the whole slide below the header.
- **Side-by-side columns (`rows=1, cols=2`)**: creates a left cell `(0, 0)` and
  a right cell `(0, 1)`.
- **Spanning multiple cells (`rowspan`, `colspan`)**: merges adjacent cells
  (including the `hspace` or `wspace` gap between them) into one larger region.
  For example, on a `rows=2, cols=2` grid, passing `row=0, col=0, rowspan=2`
  claims the entire left column across both rows, leaving `(0, 1)` in the
  top-right and `(1, 1)` in the bottom-right.
- **Proportional sizing (`width_ratios`, `height_ratios`)**: divides the
  available grid width or height (after subtracting padding and inter-cell
  gaps) proportionally. `width_ratios=[1, 1.3]` makes column `1` `30%` wider
  than column `0`.

You can query any cell's exact rectangle in slide coordinates at any time via
`s.cellBox(row, col, rowspan=1, colspan=1)`, which returns
`(x, y, width, height)` without claiming the cell. The snippet below draws
those exact regions on a `1280 × 720` slide:

<!-- render: core -->
```python
from svgflow import Slide

s = Slide(
    720, 1280,
    rows=2, cols=2,
    width_ratios=[1, 1.3],
    title="Anatomy of a 2 × 2 Slide Grid",
    subtitle="rows=2, cols=2, width_ratios=[1, 1.3]  ·  padding=48, wspace=28, hspace=24",
    theme="slate",
    footer="Footer & slide-number band reserved automatically at the bottom",
    show_slide_number=True,
)
# Thin outer border so the 1280 x 720 slide boundary is visible on a white page
s.addRectangle(s.height, s.width, 0, 0, color="none", border="#cbd5e1", thickness=2)

regions = [
    (0, 0, 2, 1, "Left column: row=0, col=0, rowspan=2", "#e0f2fe", "#0284c7"),
    (0, 1, 1, 1, "Top-right cell: row=0, col=1",         "#dcfce7", "#15803d"),
    (1, 1, 1, 1, "Bottom-right cell: row=1, col=1",      "#fef3c7", "#b45309"),
]
for r, c, rspan, cspan, label, fill, stroke in regions:
    x, y, w, h = s.cellBox(r, c, rowspan=rspan, colspan=cspan)
    s.addRectangle(h, w, x, y, color=fill, border=stroke, thickness=2, corner_radius=12)
    s.addText(label, x + w / 2, y + h / 2 - 14, size=20, weight="bold", color=stroke)
    s.addText(
        f"cellBox -> x={x:.0f}, y={y:.0f}, width={w:.0f}, height={h:.0f}",
        x + w / 2, y + h / 2 + 16, size=15, font="mono", color="#334155",
    )

# Annotate outer padding and inter-cell gaps
x0, y0, w0, _ = s.cellBox(0, 0, rowspan=2)
x1, y1, w1, h1 = s.cellBox(0, 1)
s.addText("padding = 48", 24, y0 + 80, size=13, color="#64748b", rotation=-90)
s.addText("wspace = 28", (x0 + w0 + x1) / 2, y1 + h1 / 2, size=13, color="#64748b", rotation=-90)
s.addText("hspace = 24", x1 + w1 / 2, y1 + h1 + 12, size=13, color="#64748b")
s.save("grid-anatomy.svg")
```

![Slide grid anatomy showing header band, padding, gaps, and cellBox dimensions](figures/presentations-grid-anatomy.svg)

Every cell-placing method (`addBullets`, `addTextBox`, `addTable`, `subplot`,
`subflow`, `subcanvas`, `placeCanvas`, `addEquation`, `addImageBox`) **claims**
the cell(s) it occupies. Attempting to place a second item in an already-claimed
cell raises `ValueError` instead of silently drawing one panel on top of
another.

---

## How diagrams and plots get their `width` and `height` inside a cell

When you create a standalone figure, you pass explicit pixel dimensions—for
example `Flow(height=240, width=640)` or `Plot(height=360, width=600, ...)`.
On a slide, however, you only pass grid indices:

```python
flow = s.subflow(0, 1)
ax = s.subplot(1, 1, x_range=(0, 10), y_range=(0, 100))
```

Where do `flow.width`, `flow.height`, `ax.width`, and `ax.height` come from,
and what coordinates do you use when drawing on them?

1. **The grid cell determines the panel's pixel `width` and `height`**:
   `s.subflow(row, col, rowspan=..., colspan=...)`, `s.subplot(...)`, and
   `s.subcanvas(...)` look up the cell's `(x, y, cell_w, cell_h)` via
   `cellBox(...)`. If you also pass `caption="..."`, SvgFlow reserves a bottom
   caption strip inside the cell and subtracts its height from `cell_h`. It
   then constructs and returns a child `Flow(cell_h, cell_w)`,
   `Plot(cell_h, cell_w)`, or `Canvas(cell_h, cell_w)` of that exact size.
2. **Each returned panel uses its own local coordinates**:
   Inside `flow` (or `sub = s.subcanvas(...)`), `(0, 0)` is the **top-left
   corner of that cell** (not the top-left of the slide), and
   **`(flow.width, flow.height)`** is the **bottom-right corner of that cell**.
   In the `2 × 2` anatomy slide above, for instance, `s.subflow(0, 1)` receives
   `flow.width ≈ 653` and `flow.height ≈ 245` (or slightly shorter in `height`
   when a `caption=` strip is reserved). When the slide is saved, SvgFlow
   translates the panel to `(x, y)` on the slide automatically.

### Three ways to position a `Flow` diagram on a slide

You rarely need to know or guess raw pixel numbers inside a `subflow`. Pick the
approach that matches your diagram:

#### Approach 1 (Recommended): Zero-coordinate auto-layout (`addRow`, `addColumn`, `addGrid`)

For pipelines, vertical stacks, and branching DAGs, call `flow.addRow(...)`,
`flow.addColumn(...)`, or `flow.addGrid(...)` (documented in
[Flow diagrams](flow-diagrams.md#automatic-row-column-and-grid-layout)). They
inspect `flow.width` and `flow.height` automatically, size node boxes from font
metrics, and space nodes and arrows evenly across the cell:

```python
flow = s.subflow(0, 1, caption="Three-stage policy pipeline", label="fig:pipe")
flow.addRow([
    ("hist", "Order History", "Trailing 365-day SKU log"),
    ("pmf", "Demand PMF", "Empirical discrete distribution"),
    ("pol", "Reorder Policy", "Exact p95 quantile"),
])
```

#### Approach 2: Relative coordinates using `flow.width` and `flow.height`

When you want custom node geometry (such as feedback loops, diagonal triangles,
or custom ports) via `flow.addNode(id, x, y, ...)`, express node centers as
fractions of **`flow.width`** and **`flow.height`** instead of hardcoded pixel
constants. That way your diagram stays centered even if you later tweak
`width_ratios`, add a `caption`, or switch `aspect` from `"16:9"` to `"4:3"`:

```python
flow = s.subflow(0, 1)
w, h = flow.width, flow.height          # local cell dimensions computed by the slide

flow.addNode("in",  0.22 * w, 0.42 * h, label="History")
flow.addNode("pmf", 0.50 * w, 0.42 * h, label="PMF")
flow.addNode("out", 0.78 * w, 0.42 * h, label="Policy")
flow.addEdge("in", "pmf", directed=True)
flow.addEdge("pmf", "out", directed=True)
flow.addElbowEdge(
    "out", "in", from_port="S", to_port="S",
    waypoints=[(0.78 * w, 0.82 * h), (0.22 * w, 0.82 * h)],
    label="nightly feedback",
)
```

#### Approach 3: Reuse an existing fixed-size `Flow`, `Plot`, or `Figure` (`placeCanvas` or `canvas=`)

If you already built a standalone `Flow(320, 820)` or `Figure(500, 900)` using
fixed coordinates in its own coordinate space, embed it with `s.placeCanvas(...)`
(into one grid cell) or `deck.addSlide(..., canvas=...)` (filling a whole
slide). With `fit=True` (the default), SvgFlow keeps your original canvas
coordinates intact and uniformly scales and centers the drawing to fit the
target cell:

```python
# Embed into one cell of a multi-panel slide:
s.placeCanvas(my_existing_flow, row=0, col=1, caption="System topology", label="fig:arch")

# Or turn an existing Flow / Plot / Figure into a full slide in one call:
deck.addSlide("System Architecture", canvas=my_existing_flow, caption="System topology")
```

### How `subplot` coordinates work inside a cell

When you call `ax = s.subplot(row, col, x_range=(0, 10), y_range=(0, 100))`,
`ax` is an ordinary [`Plot`](plotting.md) initialized with `height=cell_h` and
`width=cell_w`:

- Its axes and tick margins (`origin="auto"`, `margins="auto"`) automatically
  adapt to `ax.width × ax.height` and the slide's theme font size.
- Series methods (`ax.addPlot`, `ax.addBarPlot`, `ax.addFillBetween`,
  `ax.addHeatmap`, `ax.addHLine`, ...) take **data coordinates** (`0 .. 10`,
  `0 .. 100`), so you never need cell pixel dimensions to plot data.
- If you add custom canvas annotations on `ax` (e.g. `ax.addText`), convert a
  data point to `ax`'s local pixels with `cx, cy = ax.mapToCanvas(x_val, y_val)`.
- Unlike a standalone `Figure` (which can grow its outer width/height when an
  outside legend is attached to a subplot), a `Slide` always locks its outer
  frame (`1280 × 720` for `16:9`) and scales any expanded child subplot to fit
  cleanly inside its cell.

Putting all three panels together produces a complete composite SVG slide:

<!-- render: core -->
```python
import numpy as np
from svgflow import Slide

s = Slide(
    720, 1280,
    rows=2, cols=2,
    width_ratios=[1, 1.35],
    height_ratios=[0.85, 1.35],
    title="Pipeline & Safety-Stock Frontier",
    subtitle="Bullets, an auto-laid-out subflow, and a subplot in one 1280 × 720 Slide SVG",
    theme="ocean",
    footer="Supply Chain Modeling · Q4 Review",
    show_slide_number=True,
)
s.addRectangle(s.height, s.width, 0, 0, color="none", border="#bae6fd", thickness=2)

# 1. Left column spanning both rows (row=0, col=0, rowspan=2)
s.addBullets(
    [
        "Daily demand and lead time are estimated from trailing order logs.",
        (
            "FFT discrete convolution:",
            [
                "41% lower p95 quantile error",
                "18.4% safety-stock reduction at 98% fill",
                "Under 2 ms runtime per SKU",
            ],
        ),
        "Every element on this slide remains crisp vector SVG.",
    ],
    row=0, col=0, rowspan=2,
    title="Key Takeaways",
    card=True,
)

# 2. Top-right cell (row=0, col=1): zero-coordinate horizontal pipeline
flow = s.subflow(0, 1, caption="Nightly replenishment pipeline")
flow.addRow(["Order History", "Demand PMF", "FFT Convolve", "Reorder Point"], pad=12)

# 3. Bottom-right cell (row=1, col=1): Plot in data coordinates
ax = s.subplot(1, 1, x_range=(80, 99.5), y_range=(40, 220))
ax.easyAxes(directed=False, grid=True, ticks_per_unit=0.018)
sl = np.linspace(80, 99, 30)
exact = 55 + 1.8 * (sl - 80) + 0.34 * (sl - 80) ** 2
gauss = 55 + 2.4 * (sl - 80) + 0.11 * (sl - 80) ** 2
ax.addFillBetween(sl, gauss, exact, opacity=0.18, label="tail gap")
ax.addPlot(sl, exact, thickness=2.6, label="exact PMF")
ax.addPlot(sl, gauss, thickness=2.2, dashed=True, label="Gaussian")
ax.addAxisLabels("Target service level (%)", "Reorder point (units)")
ax.addLegend(anchor="NW")

s.save("composite-slide.svg")
```

![Rendered composite slide combining bullets, subflow, and subplot](figures/presentations-composite-slide.svg)

Because every `Slide` is a `Canvas`, you can save or export any individual slide
directly (`s.save("slide2.svg")`, `s.export("slide2.pdf", export_type="pdf")`)
in addition to saving the full HTML deck with `deck.save("talk.html")`.

---

## Slide building blocks

Every grid helper takes `row=0, col=0, rowspan=1, colspan=1` right after its
primary content argument:

| Method | What it places in `(row, col, rowspan, colspan)` |
| --- | --- |
| `s.addBullets(items, row=0, col=0, ...)` | Word-wrapped bullet list (auto-shrinks font toward `min_size` only if needed so long lists never overflow, and harmonizes body font size & wrapped card-heading baselines across sibling cards in the same row; `auto_fit=False` to disable). Supports `(parent, [sub_items])` nested tuples, inline `$...$` KaTeX math, `title=`, and `card=True`. |
| `s.addTextBox(text, row=0, col=0, ...)` | Wrapped paragraphs, callout boxes, or centered KPI metric cards (`align="left" \| "center" \| "right"`, `valign="top" \| "center" \| "bottom"`, `auto_fit=True`, `card=True`, row-harmonized font size & heading baselines, inline/display KaTeX math). |
| `s.addTable(data, row=0, col=0, ...)` | Theme-coordinated vector SVG table (`fit_width="auto"` keeps compact tables comfortably proportioned instead of over-stretching across wide cells while fitting wide tables cleanly; pass `fit_width=True` to force full cell width). Supports `lines="booktabs" \| "horizontal" \| "grid" \| "outer" \| "none"`, `formats=`, `bold_rows=`, `caption=`, `label=`, `card=`. |
| `s.subplot(row=0, col=0, ...)` | Returns a `Plot` sized to the cell (`x_range="auto"`, `y_range="auto"` by default, with row/column plot-box alignment and uniform row scaling across sibling subplots; optional `caption=`, `label=`). |
| `s.subflow(row=0, col=0, ...)` | Returns a `Flow` sized to the cell (`0 .. flow.width`, `0 .. flow.height`) using the slide theme's `FlowStyle` (optional `caption=`, `label=`). |
| `s.subcanvas(row=0, col=0, ...)` | Returns a blank `Canvas` sized to the cell (`0 .. c.width`, `0 .. c.height`) for custom vector drawings (optional `caption=`, `label=`). |
| `s.placeCanvas(canvas, row=0, col=0, ...)` | Uniformly scales and centers an already-drawn `Plot`, `Flow`, `Figure`, or `Canvas` inside the cell (`fit=True` by default; optional `caption=`, `label=`). |
| `s.addEquation(tex, row=0, col=0, ...)` | Zero-dependency offline KaTeX display equation(s) rendered in the browser with no local TeX install (`align=`, `auto_fit=True`, `title=`, `caption=`, `label=`, `numbered=`, `card=`). |
| `s.addLaTeXBox(tex, row=0, col=0, ...)` | Display one or more stacked LaTeX equations (`backend="latex"` compiles pure vector SVG glyphs via `pdflatex` + Inkscape for Inkscape PDF export; `backend="katex"` uses bundled KaTeX). |
| `s.addImageBox(source, row=0, col=0, ...)` | Embeds a raster image (file path, bytes, NumPy array, PIL image) inline as base64 (`fit="contain" \| "cover" \| "stretch"`, `smooth=False` for pixel-sharp arrays, `title=`, `caption=`, `label=`, `card=`). |
| `s.addLegend(anchor="bottom" \| "right" \| "top", ...)` | Deduplicates series across all subplots on the slide into one shared interactive outside legend while reflowing the grid inside the fixed slide frame. |
| `s.addNotes(notes, append=True)` | Attaches private speaker notes (or pass `notes=...` to `addSlide` / `addTitleSlide`) shown only in the detached Presenter Console (`P`). |

### Tables and KPI metric cards

Combine a multi-row grid with `addTable` and centered `addTextBox(..., card=True)`
blocks to build executive summary slides without manual coordinate arithmetic:

<!-- render: core -->
```python
from svgflow import Slide

s = Slide(
    720, 1280,
    rows=3, cols=2,
    width_ratios=[1.55, 1.0],
    title="Regional Service & Buffer Rollup",
    subtitle="Vector booktabs table paired with stacked KPI callout cards",
    theme="nord",
)
s.addRectangle(s.height, s.width, 0, 0, color="none", border="#d8dee9", thickness=2)

# Left column (spanning all 3 rows): formatted vector SVG table
s.addTable(
    {
        "Hub": ["Central", "Coastal", "Northern", "Western", "Southern", "Portfolio Total"],
        "SKUs": [420, 315, 190, 260, 145, 1330],
        "p95 Fill Rate": [0.982, 0.976, 0.989, 0.979, 0.984, 0.981],
        "Buffer Delta": [-0.194, -0.171, -0.205, -0.182, -0.176, -0.185],
    },
    row=0, col=0, rowspan=3,
    lines="booktabs",
    formats={"p95 Fill Rate": "{:.1%}", "Buffer Delta": "{:+.1%}"},
    bold_rows=[-1],
    title="Hub Benchmark",
    caption="Exact discrete convolution vs. Gaussian baseline across 1,330 SKUs.",
    card=True,
)

# Right column (rows 0, 1, 2): three stacked KPI metric cards
kpis = [
    ("Annualized Savings", "$235K / yr", "Holding + shortage cost reduction"),
    ("p95 Quantile Error", "-41%", "Zero-inflated intermittent SKUs"),
    ("Batch Throughput", "540 SKUs/s", "Single Python thread via FFT"),
]
for r, (heading, metric, detail) in enumerate(kpis):
    s.addTextBox(
        f"{metric}\n{detail}",
        row=r, col=1,
        title=heading,
        size=20,
        align="center",
        valign="center",
        card=True,
    )

s.save("table-cards.svg")
```

![Slide pairing a booktabs vector table with three stacked KPI cards](figures/presentations-table-cards.svg)

### Equations, inline math, and embedded images

- **Zero-dependency KaTeX math**: write inline math (`$q^* = c_u / (c_u + c_o)$`
  or `\(...\)`) directly inside slide titles, subtitles, `addBullets`,
  `addTextBox`, or speaker notes, and place numbered display equations in any
  cell with `s.addEquation(...)`. KaTeX CSS, JS, and `.woff2` math fonts are
  bundled into the `.html` file **only when math is used** (`0` extra bytes
  otherwise), and everyday currency strings like `"$235K"` are never misparsed
  as math:

```python
s = deck.addSlide(r"Critical-Fractile Policy ($q^*$)", rows=1, cols=2)
s.addBullets(
    [
        r"Balances unit shortage cost $c_u$ against holding cost $c_o$.",
        r"Optimal base stock $S^*$ satisfies {ref:eq:fractile} while saving $235K/yr.",
    ],
    row=0, col=0, card=True,
)
s.addEquation(
    r"F_D(S^*) = q^* = \frac{c_u}{c_u + c_o}",
    row=0, col=1,
    title="Optimality Condition",
    caption="Newsvendor critical fractile.",
    label="eq:fractile",
    card=True,
)
```

  If you plan to export the deck to a vector PDF via Inkscape
  (`deck.export("talk.pdf")`) and have `pdflatex` + Inkscape installed, use
  `s.addLaTeXBox(r"...", row=0, col=1, backend="latex")` so equations compile to
  pure SVG vector paths rather than HTML `<foreignObject>` blocks.

- **Self-contained raster images (`addImageBox`)**: pass a file path
  (`"photo.png"`), raw bytes, a PIL image, or a `(H, W, 3)` / `(H, W, 4)` NumPy
  array. The image is base64-encoded inside the slide SVG so both the `.html`
  file and Inkscape PDF exports stay completely self-contained:

```python
s.addImageBox("warehouse_map.png", row=0, col=1, fit="contain",
              title="Regional Hubs", caption="Active fulfillment network", card=True)
```

### Drawing cross-panel arrows or custom slide annotations

Because `Slide` inherits from `Figure` and `Canvas`, you can also draw directly
in slide coordinates `(0 .. s.width, 0 .. s.height)`. Use
`s.mapToFigure(panel, x, y)` to convert a subplot's data coordinates (or a
`subflow` / `subcanvas`'s local pixel coordinates with `data=False`) into outer
slide coordinates—for example to draw a callout arrow from one panel to a peak
on an adjacent plot (see [Three coordinate systems](figures.md#three-coordinate-systems)).

---

## Structuring a talk: sections, TOC, numbering & citations

For multi-section talks, `Presentation` provides LaTeX Beamer-style sectioning,
automatic Table of Contents slides, unified `Figure N` / `Table N` / `(1)`
counters, clickable `{ref:label}` cross-references, and IEEE `[1]` citations:

```python
from svgflow import Presentation

deck = Presentation(
    "Q4 Supply Chain Review",
    theme="ocean",
    numbering="flat",     # "flat" (Figure 1, 2, ...) | "section" (Figure 1.1) | False
)
deck.addReference(
    "croston1972",
    "Croston, J. D. (1972). Forecasting and stock control for intermittent demands. ORQ.",
    url="https://doi.org/10.2307/3007885",
)

deck.addTitleSlide(meta="December 2026")
deck.addTocSlide("Outline")   # auto-populated from all addSection() calls below!

# Section 1
deck.addSection("Forecasting Pipeline", label="sec:pipe")
s1 = deck.addSlide("Pipeline Overview", rows=1, cols=2)
s1.addBullets(
    [
        "Intermittent demand estimator {cite:croston1972} feeds {ref:fig:flow}.",
        "Regional results follow in {ref:tbl:hubs} ({ref:sec:res}).",   # forward refs work!
    ],
    row=0, col=0, card=True,
)
flow = s1.subflow(0, 1, caption="Compound demand pipeline", label="fig:flow")
flow.addRow(["Demand Log", "PMF Fit", "Policy"])

# Section 2: optional section-break divider slide + highlighted roadmap TOC
deck.addSection("Regional Results", divider=True, label="sec:res")
deck.addTocSlide("Outline", current_section=True)   # highlights Section 2, dims Section 1

s2 = deck.addSlide("Hub Summary")                   # default rows=1, cols=1 fills the slide
s2.addTable(
    {"Hub": ["Central", "Coastal"], "Fill Rate": [0.981, 0.964]},
    formats={"Fill Rate": "{:.1%}"},
    caption="Service levels produced by {ref:fig:flow}.",
    label="tbl:hubs",
    lines="booktabs",
)

deck.save("q4_talk.html")
```

- **Outline slides (`addTocSlide`)**: can be placed at the very start of the
  deck *before* `addSection` calls—section titles and target slide numbers are
  filled in automatically when the deck renders. Pass `current_section=True`
  between sections to highlight the active section and dim the others. Clicking
  any row in the HTML viewer jumps straight to that section's slide.
- **Numbering & `{ref:label}` cross-references**: `numbering="flat"` (default)
  numbers captioned or labeled figures (`Figure 1, 2, ...` across plots, flow
  diagrams, canvases, and images), tables (`Table 1, 2, ...`), and equations
  (`(1), (2), ...`); `numbering="section"` prefixes them with the section number
  (`Figure 1.1`, `Table 2.1`); `numbering=False` keeps captions without
  automatic prefixes (`numbered=False` overrides individual items). Clicking any
  `{ref:...}` token pointing to another slide jumps directly to that slide.
- **IEEE `[1]` citations & auto-paginated `References` slides**: register
  references with `deck.addReference(key, text, url=...)` or
  `deck.addReferences({...})` and cite them anywhere with `{cite:key}` or
  `{cite:key1, key2}`. Citations are numbered `[1], [2], ...` in order of first
  appearance, show a hover preview card on the slide, jump to the `References`
  slide when clicked, and automatically append one or more paginated
  `References` slides at the end of the deck (call
  `deck.addReferencesSlide("References")` to place the bibliography explicitly
  before backup slides, or pass `auto_references=False` to suppress it).

---

## Themes, custom styles, and bundled fonts

Pass `theme="..."` to `Presentation(...)` for the whole deck, or override
`theme="..."` on individual `addTitleSlide(...)`, `addSection(..., divider=True)`,
or `addSlide(...)` calls (for instance, switching a single benchmark slide to
dark mode with `theme="midnight"`). Every preset coordinates slide background,
headers, cards, `PlotStyle`, `FlowStyle`, and `TableStyle` together:

| Group | Preset names (`SlideStyle.themes()`) |
| --- | --- |
| Blue & sky (light / dark) | `"default"`, `"ocean"`, `"sky"`, `"nord"` · dark: `"midnight"` |
| Yellow, amber & orange (light / dark) | `"sunlight"`, `"amber"`, `"sunset"`, `"warm"` · dark: `"ember"` |
| Green, botanical & teal (light / dark) | `"forest"`, `"emerald"`, `"sage"`, `"teal"` · dark: `"evergreen"`, `"abyss"` |
| Violet & rose (light / dark) | `"lavender"`, `"rose"` · dark: `"dracula"`, `"crimson"` |
| Editorial & neutral (light / dark) | `"paper"`, `"solarized"`, `"slate"`, `"minimal"` · dark: `"solarized_dark"`, `"carbon"` |

Friendly color aliases such as `"yellow"`, `"light_yellow"`, `"gold"`, `"orange"`,
`"green"`, `"mint"`, `"blue"`, `"purple"`, `"pink"`, `"white"`, `"dark_green"`,
and `"dark_orange"` are also accepted, and the HTML presentation stage and
bottom HUD bar automatically adapt their accent and theater frame colors to the
active deck theme.

To customize typography, colors, or grid spacing (`padding`, `wspace`, `hspace`),
tweak any preset with `SlideStyle.theme(...)` or pass `SlideStyle(...)`:

```python
from svgflow import Presentation, SlideStyle

style = SlideStyle.theme("nord", body_size=22, accent_color="#0f766e", padding=40)
deck = Presentation("Custom Deck", style=style)
```

To bundle a custom `.ttf` / `.otf` / `.woff` font directly inside the `.html`
file (with zero external font URLs), pass `font=` to `Presentation` (or
`SlideStyle`, `addSlide`, `addBullets`, `addTextBox`, `addTable`):

```python
deck = Presentation("Quarterly Review", theme="ocean", font="fonts/Inter-Variable.ttf")
```

SvgFlow measures glyph widths directly from the font file for bullet/textbox
auto-fit, plot margins, flow node boxes, and SVG table columns, embeds the font
once in the HTML `<head>` as a compressed WOFF `@font-face` data URI, and
exposes it to Inkscape automatically during `deck.export("talk.pdf")`. See
[Text and fonts](text-and-fonts.md#register-or-pass-custom-ttfotfwoff-fonts).

---

## Presenting live and exporting

Opening the saved `.html` file launches a distraction-free presentation stage
with keyboard, mouse, touch, and screen-sharing tools (press `?` anytime for the
built-in shortcut sheet):

- **Slide navigation**: `‹` / `›` buttons, `←` / `→` / `Space` / `PageUp` /
  `PageDown`, `Home` / `End`, `<number> + Enter` (e.g. `6` then `Enter` jumps
  to Slide 6), touch swipe, or the slide dropdown menu (`talk.html#slide=3`).
- **Overview grid & zoom lightbox**: press `G` (or click `⊞ Slides`) for a
  thumbnail grid of all slides; press `Z` (or click `⤢ Zoom`, or **double-click**
  any subplot) to open a `20×` pan/zoom vector lightbox (`0` to reset, `Esc` to
  close).
- **Interactive plots & diagrams**: hovering any plot snaps to the nearest data
  point (with a multi-series comparison crosshair on line/step charts); legend
  items highlight on hover, toggle on click, and solo on double-click
  (`Alt`-click). `Flow` nodes and edges show hover cards when given
  `tooltip="..."`.
- **Screen-share-safe Presenter Console (`P`), Clean Stage (`H`), and Laser Pointer (`L`)**:
  - Attach private speaker notes via `notes="..."` (or a list of strings) on
    `addTitleSlide` / `addSlide`, or via `s.addNotes("...")`. Notes never appear
    on the audience stage or in exported SVGs/PDFs.
  - Press `P` to pop open a synchronized **Presenter Console** window showing
    the **Current Slide**, **Up Next** preview, **Speaker Notes** (`A−` / `A+`
    sizing), and an **Elapsed Timer + Wall Clock** (`T` pause/resume, `R` reset).
    Share only the main browser window/tab in Zoom, Meet, or Teams so the
    Presenter Console stays private on your screen.
  - Press `H` for **Clean-Stage mode** (hides the bottom control bar even in
    windowed tab shares) or `F` for fullscreen.
  - Press `L` to toggle a glowing red **Laser Pointer** on the slide—or
    hold-drag directly over the Current Slide preview inside the **Presenter
    Console** to beam the laser dot onto the shared audience window without your
    mouse cursor ever entering it.
- **Copy, download, and vector PDF export**:
  - Click `⧉ PNG` (clipboard), `⤓ PNG`, or `⤓ SVG` in the viewer bar to grab any
    slide on the spot, or print from the browser (`Ctrl+P` → *Save as PDF*).
  - From Python, export the entire deck to a multi-page vector PDF via Inkscape
    (1.2+) with `deck.export("talk.pdf")` (or get the multi-page Inkscape SVG
    string with `deck.toMultipageSvg()`). With the optional Playwright extra
    (`pip install "svgflow[playwright]"` and `playwright install chromium`), pass
    `backend="playwright"` (or `backend="auto"`) to export a KaTeX-rendered
    multi-page vector PDF (`deck.export("talk.pdf", backend="playwright")`),
    per-slide high-DPI PNGs (`deck.export("slides/", "png", dpi=192, backend="playwright")`),
    or standalone KaTeX-hydrated `.svg` slides (`deck.export("slides/", "svg", backend="playwright")`).

See [`docs/examples/presentation_deck.py`](examples/presentation_deck.py) for a
complete multi-section seven-slide deck demonstrating every feature above.
