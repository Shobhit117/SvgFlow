# Interactive HTML reports and dashboards

[Documentation home](README.md) · [API reference](api/report.md)

SvgFlow builds interactive analytical reports and plot explorers that save as
**one self-contained `.html` file**: vector SVGs, data, CSS, JavaScript, custom
fonts, and optional KaTeX math assets are all embedded inline with **no web
server, no CDN requests, and no extra files**. You can e-mail the file, attach
it to a ticket, archive it, or open it completely offline.

Two classes work together depending on what you are building:

| Class | When to use it |
| --- | --- |
| `DataFramePlots` | Turn a table (plain Python dicts/lists, pandas `DataFrame`, or polars `DataFrame`—no pandas install required) into an interactive chart explorer with one plot per unique combination of grouping `keys`, navigated by cascading drop-downs, numeric sliders, or side-by-side comparison grids. |
| `HtmlReport` | Build a complete analytical document or multi-tab dashboard combining numbered sections (with a sticky left-sidebar Table of Contents), executive KPI cards, prose, KaTeX equations, sortable/searchable HTML tables, static `Plot` / `Figure` / `Flow` diagrams, and inline or tabbed `DataFramePlots` explorers. |

---

## Part 1: Interactive plot explorers (`DataFramePlots`)

### Your first interactive dashboard

Save the script below as `first_report.py` and run it with Python. It needs only
Python and NumPy (if you use pandas or polars, pass your `DataFrame` directly in
place of `sales`):

```python
from svgflow import DataFramePlots

# Any table format works: pandas/polars DataFrame, {col: list} dict, or list of row dicts
sales = {
    "region":  ["Asia", "Asia", "Asia", "Asia", "Europe", "Europe", "Europe", "Europe"],
    "product": ["Widget", "Widget", "Gadget", "Gadget", "Widget", "Widget", "Gizmo", "Gizmo"],
    "quarter": ["Q1", "Q2", "Q1", "Q2", "Q1", "Q2", "Q1", "Q2"],
    "revenue": [120, 148, 85, 96, 160, 175, 110, 134],
    "target":  [115, 140, 90, 95, 150, 170, 105, 125],
}

plots = DataFramePlots(
    sales,
    keys=["region", "product"],     # grouping hierarchy -> cascading drop-down menus
    x="quarter",                    # numbers, datetime/date objects, or category strings
    y=["revenue", "target"],        # one series per column
    ylabel="Revenue ($k)",
    sharey=True,                    # keep the same y-axis range across every selection
    theme="ocean",
)
plots.save("sales.html", title="Regional Sales Explorer")   # single-tab shortcut
```

Open `sales.html` in a browser to explore what `DataFramePlots` builds
automatically:

- **Cascading menus**: `keys=["region", "product"]` creates one drop-down per
  key column, in order. Picking `region = "Asia"` filters the `product` menu to
  only `"Widget"` and `"Gadget"`, whereas `"Europe"` offers `"Widget"` and
  `"Gizmo"`. Click the `‹` and `›` buttons beside any menu to step through its
  values.
- **Deep-linkable URL state**: the active selection is synced to the URL hash
  (`sales.html#region=Europe&product=Gizmo`), so sharing a link opens the report
  at that exact chart.
- **Hover tooltips, comparison crosshairs & interactive legends**: moving the
  cursor over a line or step plot snaps a vertical crosshair to the nearest `x`
  and compares **all visible series at that `x`** in one card. Hovering a legend
  item highlights that series, clicking hides/shows it, and double-clicking
  (`Alt`-clicking) solos it.
- **Zoom lightbox & one-click export**: hovering any plot card reveals quick
  actions to **expand & pan/zoom** (`⤢`, or double-click the chart), **copy as
  high-DPI PNG** (`⧉ PNG`), **download PNG** (`⤓ PNG`), or **download standalone
  vector SVG** (`⤓ SVG`).

### Wide tables vs. long-form ("tidy") tables

Tabular data usually arrives in one of two shapes, and `DataFramePlots` supports
both directly:

1. **Wide tables (one column per series)** — pass a list of column names to `y`:

```python
DataFramePlots(df, keys=["region"], x="month", y=["actual", "forecast", "target"])
```

2. **Long-form / tidy tables (a column names each series)** — pass a single
   value column to `y` and the series-grouping column to `hue=` (or alias
   `series=`). Different series do **not** need to share identical `x` points,
   and you can optionally add `style=` (or `style_col=`) to encode a second
   grouping dimension via line dashes and markers:

```python
DataFramePlots(
    tidy_df,
    keys=["region", "sku"],
    x="lead_time_days",
    y="fill_rate",
    hue="policy",               # one colored curve per policy
    style="policy_family",      # solid vs. dashed / distinct markers by family
)
```

### Controlling menus vs. side-by-side grids (`dropdowns`, `columns`, `sharey`)

By default, every column in `keys` gets a menu (`dropdowns=len(keys)`), showing
**one plot at a time**. Lowering `dropdowns=m` assigns menus to only the **first
`m` keys** and displays **all combinations of the remaining keys side by side**
in a responsive grid:

```python
DataFramePlots(
    sales_df,
    keys=["region", "product", "channel"],
    x="month",
    y=["revenue", "target"],
    dropdowns=2,        # menus for "region" and "product"; all "channel" values shown side by side
    columns=2,          # fixed 2-column grid (omit to auto-fit as many columns as the window allows)
    sharey=True,        # lock y-axis scale across panels so visual height comparisons are honest
    width=520,          # keyword-only SVG width & height (in px) of each individual panel
    height=340,
)
```

- Notice that each panel's title automatically defaults to the key values **not**
  shown in the menus (here, the `channel` name). Override with `title=""`, a
  format string like `title="{product} — {channel}"`, or `title=lambda k: ...`.
- Plot margins and panel dimensions are harmonized automatically across every
  group in a `DataFramePlots` explorer so multi-panel grids align cleanly and
  axis frames stay steady while scrubbing sliders or switching drop-downs.
- Pass `dropdowns=0` to hide menus completely and tile every group on the page
  at once, or pass `keys=()` when your table represents a single chart with no
  grouping columns.

### Slider bars for numeric parameter sweeps (`sliders`)

When one or more controlled key columns represent numerical parameters—such as
`horizon` in `[7, 14, 21, 28]` or `alpha` in `[0.1, 0.2, ..., 0.9]`—pass
`sliders=True` (converts all numeric controlled keys into draggable slider bars
while keeping string keys as drop-downs) or `sliders=["horizon", "alpha"]` to
choose specific columns:

```python
import numpy as np
from svgflow import DataFramePlots

t = np.linspace(0, 8, 80)
sweep = {"waveform": [], "damping": [], "freq": [], "t": [], "signal": []}
for wave in ["Cosine", "Modulated"]:
    for d in [0.0, 0.15, 0.3, 0.5]:
        for f in [1, 2, 3]:
            y = np.exp(-d * t) * np.cos(f * t) * (0.7 + 0.3 * np.cos(2.5 * f * t) if wave == "Modulated" else 1.0)
            n = len(t)
            sweep["waveform"].extend([wave] * n)
            sweep["damping"].extend([d] * n)
            sweep["freq"].extend([f] * n)
            sweep["t"].extend(t)
            sweep["signal"].extend(np.round(y, 4))

DataFramePlots(
    sweep,
    keys=["waveform", "damping", "freq"],   # "waveform" -> drop-down; "damping" & "freq" -> sliders
    x="t",
    y="signal",
    sliders=True,
    y_range=(-1.1, 1.1),                    # fixed y-range makes curve morphing clear while dragging
    theme="ocean",
).save("parameter_sweep.html", title="Damped Oscillation Explorer")
```

Each slider steps through the values available under the active parent selection,
displays a live numeric readout badge, and updates the chart continuously as you
drag (or click `‹` / `›`).

### Chart kinds, range bars, reference lines, and tooltip formatting

`DataFramePlots` covers common analytical chart patterns declaratively without
writing per-panel plotting loops:

```python
# 1. Floating / range bars (e.g. weekly [p10, p90] quantile bands) + horizontal target line
DataFramePlots(
    bands_df,
    keys=["region", "sku"],
    x="week",
    y="instock_p90",
    y_start="instock_p10",                      # column name, scalar baseline, or per-series list
    kind="bar",                                 # "line" | "line+markers" | "scatter" | "step" | "bar" | "bubble"
    hline=(0.95, "95% SLA", "#c2410c"),         # also vline=..., abline=True (y = x diagonal)
    yformat="{:.0%}",                           # formats both y-axis ticks and hover tooltips
    labels={"instock_p90": "Instock P10–P90", "week": "ISO Week"},
    tooltips=["orders", "stockout_days"],       # append extra table columns to the hover card
)

# 2. Custom tooltip format string (uses any column + {x}, {y}, {y_start}, {x_label}, {y_label}, {series})
DataFramePlots(
    sales,
    keys=["region", "product"],
    x="quarter",
    y=["revenue", "target"],
    tooltips="{series} ({x_label}): ${y:,.1f}k",
)
```

Missing `y` values (`None`, `NaN`, `NaT`) leave clean gaps in lines rather than
dropping to zero; missing key values appear in menus as `(missing)`. Pass
`tooltips=False` on `DataFramePlots` (for one explorer) or on `HtmlReport` (for
the entire report) to disable hover cards.

### Custom multi-panel charts per key group (`render=`)

When you need a chart layout beyond a single `Plot`—for instance, pairing a
trajectory plot on the left with a histogram or `Flow` diagram on the right for
every `(model, dataset)` selection—pass `render=callable(key_dict, rows_dict)`:

- `key_dict` maps each key column to the active group's value (e.g.
  `{"model": "large", "dataset": "cifar"}`).
- `rows_dict` maps **every** column in your table to the list of values belonging
  to that group.
- Return any `Plot`, `Figure`, `Flow`, or `Canvas` (remembering SvgFlow's
  `Figure(height, width, rows=..., cols=...)` convention; see
  [Figures and subplots](figures.md) for how `fig.subplot()` and `fig.subflow()`
  size child panels automatically to grid cells):

```python
from svgflow import DataFramePlots, Figure, PlotStyle

def custom_panel(key, rows):
    fig = Figure(320, 760, rows=1, cols=2, style=PlotStyle.scaled(12),
                 title=f"{key['model']} on {key['dataset']}", background="white")

    # Left cell (row=0, col=0): loss curve
    left = fig.subplot(0, 0, x_range=(0, 50), y_range=(0, 2.5))
    left.easyAxes(directed=False, grid=True)
    left.addPlot(rows["epoch"], rows["loss"], thickness=2.2)
    left.addAxisLabels("Epoch", "Loss")

    # Right cell (row=0, col=1): accuracy curve
    right = fig.subplot(0, 1, x_range=(0, 50), y_range=(0, 1.0))
    right.easyAxes(directed=False, grid=True)
    right.addPlot(rows["epoch"], rows["accuracy"], color="teal", thickness=2.2)
    right.addAxisLabels("Epoch", "Accuracy")
    return fig

DataFramePlots(runs_df, keys=["model", "dataset"], render=custom_panel).save("runs.html")
```

### `DataFramePlots` options at a glance

| Option | Meaning |
| --- | --- |
| `keys`, `x`, `y` | Grouping column(s) (`str`, list of `str`, or `()` for a single plot), x column, and y column(s) |
| `hue` / `series`, `style` | Long-form series grouping column (`hue="policy"`), plus optional `style="family"` (`style_col=`) for automatic dash/marker encoding (or a `PlotStyle` instance) |
| `kind`, `stacked`, `y_start` | `"line"` (default), `"line+markers"`, `"scatter"`, `"step"`, `"bar"` (grouped, `stacked=True`, or `y_start=` floating bars), `"bubble"` (`size="col"`), `"candlestick"` (`open=`, `high=`, `low=`, `close=`), `"histogram"` (`bins=`, `density=`, `kde=`), or `"ecdf"` (`complementary=`) |
| `xscale`, `yscale`, `xbase`, `ybase` | `"linear"` (default) or `"log"` logarithmic axis scaling (default base `10`, or e.g. `xbase=2`) |
| `dropdowns`, `sliders`, `columns` | `dropdowns=m` puts menus on the first `m` keys and tiles the rest (`columns=` fixes grid column count); `sliders=True` or `["col", ...]` uses slider bars for numeric keys |
| `sharex`, `sharey`, `x_range`, `y_range` | Share common axis limits across all groups, or set explicit `(lo, hi)` bounds |
| `hline`, `vline`, `abline` / `diagonal` | Reference lines: scalar, `(val, "Label"[, "#color"])`, or list of specs; `abline=True` draws `y = x` (or pass `(slope, intercept)`) |
| `xformat`, `yformat`, `labels` | Format strings/callables (e.g. `yformat="{:.1%}"`, `"${:,.0f}"`) and `{"raw_name": "Display Name"}` mapping (`label_map=`) for axes, legends, ticks, and menus |
| `width`, `height`, `theme`, `font`, `background` | Keyword-only panel pixel dimensions (default `640 × 400`), palette/report/slide theme name (e.g. `"sunlight"`, `"amber"`, `"sunset"`, `"emerald"`, `"ocean"`, or dark `"midnight"`, `"ember"`, `"evergreen"`, `"dracula"`), custom `.ttf`/`.otf`/`.woff` font, and background fill |
| `colors`, `thickness`, `marker_scale`, `grid` | Series color list override, stroke width, marker size multiplier, and gridline toggle |
| `legend`, `legend_columns`, `legend_title` | `"auto"` (collision-avoiding inside plot), compass `"NE"`..`"SW"`, outside `"right"` / `"bottom"` / `"top"`, or `None` |
| `title`, `xlabel`, `ylabel` | Panel title (`None` = unshown keys, `""`, `"{region}"`, or callable) and axis labels (`""` omits) |
| `sort_keys`, `sort_x`, `tooltips` | Sort menu items / x values; `tooltips=True \| False \| ["col", ...] \| "{series}: {y:.2f}" \| callable` |
| `name`, `description`, `render` | Default tab label, short banner text above controls, and `render(key_dict, rows) -> Canvas` custom builder |

---

## Part 2: Structured analytical documents & multi-tab reports (`HtmlReport`)

While `plots.save("...")` is convenient for a quick single-table explorer,
`HtmlReport` lets you compose publication-style narrative reports—combining
executive KPI cards, sections with an automatic sticky Table of Contents, prose,
equations, sortable HTML tables, static diagrams, and interactive
`DataFramePlots` blocks in one page or across multiple tabs.

### Building a narrative single-page report

Run the complete example below to generate a self-contained report mixing every
core document block:

```python
from svgflow import DataFramePlots, Flow, FlowStyle, HtmlReport

report = HtmlReport(
    "Q4 Forecasting & Inventory Report",
    description="Executive rollup, pipeline architecture, and regional trajectories",
    numbering="section",          # numbers sections (1, 1.1), Figure 1.1, Table 1.1, Eq. (1.1)
    toc="auto",                   # sticky left-sidebar Table of Contents appears automatically
)

# 1. Section + executive KPI summary cards
report.addSection("Executive Summary", label="sec:exec")
report.addKpis([
    ("735", "Active SKUs"),
    ("97.4%", "Aggregate Fill Rate", "+1.2 pp vs. baseline", "positive"),
    ("-18.4%", "Safety Stock Buffer", "$235K annual savings", "positive"),
])
report.addText(
    "The nightly pipeline in {ref:fig:pipe} drives the hub metrics summarized in "
    "{ref:tbl:hubs} and the interactive trajectory explorer in {ref:fig:explorer}."
)

# 2. Static SVG figure (Flow, Plot, Figure, Canvas, or raster image path/array)
flow = Flow(130, 660, style=FlowStyle.theme("ocean", text_size=14), background="white")
flow.addRow([
    ("ord", "Order Log", "365-day trailing history"),
    ("pmf", "Demand PMF", "Zero-inflated discrete fit"),
    ("rop", "Reorder Policy", "Exact p95 target quantile"),
])
report.addFigure(flow, caption="Nightly replenishment pipeline.", label="fig:pipe")

# 3. Sortable native HTML table with one-click Copy TSV & Download CSV
report.addSection("Regional Breakdown", label="sec:results")
report.addSubsection("Hub Service Table")
report.addTable(
    {
        "Hub": ["Central", "Coastal", "Total"],
        "SKUs": [420, 315, 735],
        "Fill Rate": [0.981, 0.964, 0.974],
        "Annual Savings": [140000, 95000, 235000],
    },
    caption="Service level by hub (produced by {ref:fig:pipe}).",
    label="tbl:hubs",
    lines="booktabs",
    formats={"Fill Rate": "{:.1%}", "Annual Savings": "${:,.0f}"},
    bold_rows=[-1],
)

# 4. Embed an interactive DataFramePlots explorer directly inline inside a section!
report.addSubsection("Interactive Trajectory Explorer")
weekly = {
    "hub": ["Central"] * 4 + ["Coastal"] * 4,
    "week": [1, 2, 3, 4, 1, 2, 3, 4],
    "actual": [118, 132, 125, 141, 88, 95, 104, 92],
    "forecast": [120, 128, 129, 138, 90, 93, 99, 94],
}
explorer = DataFramePlots(weekly, keys="hub", x="week", y=["actual", "forecast"],
                          kind="line+markers", sharey=True, theme="ocean", height=320, width=620)
report.addFigure(explorer, caption="Weekly demand vs. forecast by hub.", label="fig:explorer")

report.save("q4_report.html")
```

Key layout behaviors to know when composing a report:

- **Figure sizing and alignment**: when you pass a `Plot`, `Figure`, `Flow`, or
  `Canvas` to `report.addFigure(fig, ...)`, it displays at its canvas `width`
  (scaling down responsively on narrow screens) unless you pass an explicit
  `width=720` pixel override. Raster images (file paths, bytes, NumPy arrays,
  PIL images) are base64-inlined into an SVG frame so they get the same zoom
  lightbox and PNG/SVG toolbar. Set horizontal alignment report-wide with
  `HtmlReport(..., figure_align="center", table_align="center")` or per item
  with `addFigure(..., align="center")` and `addTable(..., position="center")`
  (`align=` on `addTable` controls per-column cell text alignment).
- **Page width and sticky sidebar TOC**: `HtmlReport(..., toc="auto")` shows a
  collapsible sticky left-sidebar Table of Contents (with live ScrollSpy
  highlighting as you scroll) whenever the active view has sections, and stays
  hidden on pure `DataFramePlots` dashboards (`toc=True` lists sections across
  all tabs; `toc=False` disables it). `max_width="auto"` centers the page shell
  with a content-aware width adapted to sidebars and multi-column plot grids
  (pass `max_width="wide"`, `"full"`, an integer pixel width like `1280`, or
  `"92vw"` to customize).
- **Interactive HTML tables (`report.addTable`)**: shares `TableStyle` and
  `lines="booktabs" | "horizontal" | "grid" | "outer" | "none"` with
  `Canvas.addTable` and `Slide.addTable`, while rendering a native `<table>`
  with click-to-sort column headers (`sortable=True`), automatic live row search
  on tables with 15+ rows (`searchable="auto" | True | False`), optional sticky
  scrolling (`max_height=420`), and one-click `⧉ Copy` (Excel/Sheets TSV) and
  `⤓ CSV` export buttons.

### Organizing multi-tab reports (`report.addTab`)

When a report spans multiple datasets or separates an executive narrative from
deep-dive explorers, call `report.addTab(...)`. There are **two ways** to add a
tab:

1. **Dedicated `DataFramePlots` explorer tab** — pass a `DataFramePlots` object
   as the first argument: `report.addTab(plots, name="Sales Explorer")`.
2. **Narrative document tab** — call `report.addTab(name="Executive Summary")`
   with *no* `plots` argument. That tab becomes the active tab, and every
   subsequent `addSection`, `addKpis`, `addText`, `addTable`, `addFigure`, or
   `addEquation` call appends into it until the next `addTab(...)` call:

```python
from svgflow import DataFramePlots, HtmlReport

sales = {
    "region":  ["Asia", "Asia", "Europe", "Europe"],
    "product": ["Widget", "Widget", "Widget", "Widget"],
    "quarter": ["Q1", "Q2", "Q1", "Q2"],
    "revenue": [120, 148, 160, 175],
    "target":  [115, 140, 150, 170],
}

report = HtmlReport("Quarterly Review", numbering="flat")

# Tab 1: Narrative executive summary
report.addTab(name="Executive Summary", description="High-level KPIs and regional table")
report.addSection("Overview")
report.addText("Compare {ref:tbl:summary} with the full curves on the {ref:fig:sales} tab.")
report.addTable(
    {"Region": ["Asia", "Europe"], "Revenue ($k)": [449, 579]},
    caption="Total H1 revenue by region.",
    label="tbl:summary",
    lines="booktabs",
)

# Tab 2: Dedicated DataFramePlots explorer
sales_plots = DataFramePlots(sales, keys=["region", "product"], x="quarter",
                             y=["revenue", "target"], sharey=True, theme="nord")
report.addTab(
    sales_plots,
    name="Sales Explorer",
    caption="Quarterly revenue vs. target explorer.",
    label="fig:sales",
)

report.save("multi_tab_review.html")
```

- The tab bar stays hidden when a report has only one tab. On multi-tab reports,
  tabs stay on a single clean row at any tab count—automatically adding `‹` / `›`
  scroll buttons, horizontal mouse-wheel scrolling, and a **Jump to tab**
  drop-down when tabs overflow or exceed six tabs.
- Cross-references (`{ref:fig:sales}`, `{ref:tbl:summary}`) work **across
  tabs**: clicking a reference in Tab 1 automatically switches to Tab 2 and
  scrolls to the target figure or table.

---

## Numbering, citations, KaTeX math, and custom fonts

### Cross-references (`{ref:label}`) and IEEE citations (`{cite:key}`)

- **Unified numbering**: `numbering="flat"` (default) numbers `Figure 1, 2, ...`
  (shared across plots, composite figures, flow diagrams, raster images, and
  `DataFramePlots`), `Table 1, 2, ...`, and equations `(1), (2), ...`;
  `numbering="section"` uses section-prefixed `Figure 1.1`, `Table 2.1`,
  `(1.1)`; `numbering=False` disables automatic number prefixes while keeping
  captions (`numbered=False` overrides individual items). Both backward and
  forward `{ref:label}` tokens resolve automatically.
- **BibTeX-free IEEE `[1]` citations**: register plain-text references (with an
  optional `url=`) via `report.addReference(key, text, url=...)` or
  `report.addReferences({...})` and cite them anywhere with `{cite:key}` or
  `{cite:key1, key2}`:

```python
from svgflow import HtmlReport

report = HtmlReport("Intermittent Demand Study")
report.addReference(
    "croston1972",
    "Croston, J. D. (1972). Forecasting and stock control for intermittent demands. ORQ, 23(3), 289–303.",
    url="https://doi.org/10.2307/3007885",
)
report.addReferences({
    "silver2017": "Silver, Pyke & Thomas (2017). Inventory and Production Management in Supply Chains. CRC Press.",
    "syntetos2005": (
        "Syntetos & Boylan (2005). The accuracy of intermittent demand estimates. IJF.",
        "https://doi.org/10.1016/j.ijforecast.2004.10.001",
    ),
})

report.addSection("Background")
report.addText(
    "Classical intermittent estimators {cite:croston1972, syntetos2005} "
    "complement base-stock policies {cite:silver2017}."
)
report.save("study.html")
```

  Citations are numbered `[1], [2], ...` in order of first appearance, preview
  the full reference on hover, and scroll to the highlighted bibliography entry
  when clicked. With `references_tab="auto"` (default), multi-tab reports
  automatically gain a dedicated **`References` tab** at the end, whereas
  single-tab reports append a **`References` section** at the bottom of the page
  (override with `references_tab=True | False`, place manually with
  `report.addReferencesSection("References")`, or disable via
  `auto_references=False`).

### Inline & display math with self-contained KaTeX

`HtmlReport` renders inline math (`$...$` or `\(...\)`), display math
(`$$...$$` or `\[...\]`), and numbered equation blocks (`report.addEquation(...)`)
directly in the browser with **no external CDN** and **no local `pdflatex` /
Inkscape requirement**:

```python
from svgflow import HtmlReport

report = HtmlReport("Newsvendor Optimization", numbering="section")
report.addSection("Critical Fractile Policy")
report.addText(
    r"For unit shortage cost $c_u$ and holding cost $c_o$, optimal base stock "
    r"satisfies {ref:eq:fractile} while saving $140K to $235K annually:"
)
report.addEquation(
    r"q^* = F_D(S^*) = \frac{c_u}{c_u + c_o}",
    caption="Critical-fractile optimality condition.",
    label="eq:fractile",
)
report.addTable(
    {
        "Policy": [r"Gaussian ($\mu + z\sigma$)", r"Exact PMF ($F_D^{-1}(q^*)$)"],
        r"Target $q^*$": ["95.0%", "95.0%"],
        "Annual Cost": ["$410K", "$372K"],
    },
    caption=r"Policy comparison at $q^* = 0.95$.",
    lines="booktabs",
)
report.save("newsvendor.html")
```

- **Zero overhead when unused**: bundled MIT-licensed KaTeX (`katex.min.js`,
  `katex.min.css`, and only the referenced `.woff2` font families) is embedded
  **only when math tokens are present** (`0` extra bytes otherwise; pass
  `math=False` to disable math parsing).
- **Currency-safe `$` handling & inline Markdown (`markdown=True`)**: amounts like
  `"$140K to $235K"`, `"($100/$200)"`, or `"$1.42M"` stay literal currency text
  automatically (use `\$` only when escaping a literal dollar sign immediately
  before math-like expressions). Inline Markdown (`**bold**`, `*italic*`,
  `***bold italic***`, and `` `inline code` ``) and KaTeX math work everywhere:
  `addText`, `addEquation` captions, `addTable` headers/cells/captions, `addKpis`,
  section headings & sticky TOC entries, figure captions, `title` / `description` /
  `footer`, tooltips, and `addReference` entries. Backtick code spans protect
  literal `` `$...$` `` or `` `{cite:key}` `` examples from math/citation parsing
  (pass `markdown=False` on `HtmlReport` to keep literal `*` and `` ` ``).
- **Exporting reports to PDF or high-DPI PNG (`report.export`)**: with the
  optional Playwright extra (`pip install "svgflow[playwright]"` and
  `playwright install chromium`), call `report.export("review.pdf")` (or
  `report.export("review.png", dpi=192)`) to unroll tabs and scrolling tables
  under print styling into a selectable vector PDF or full-page snapshot.
- **Updating bundled KaTeX**: run `python -m svgflow --sync-katex` (or
  `python -m svgflow --katex-version` to inspect the bundled release).

### Bundled custom `.ttf` / `.otf` / `.woff` fonts

Pass `font="fonts/MyFont.ttf"` (or a registered name from `register_font`, or a
`{"regular": ..., "bold": ...}` dict) to `HtmlReport(..., font=...)` (or
`DataFramePlots(..., font=...)` / `addTable(..., font=...)`) to bundle the font
inline once as a compressed WOFF `@font-face` data URI across headings, prose,
tables, controls, tooltips, and plots. See
[Text and fonts](text-and-fonts.md#register-or-pass-custom-ttfotfwoff-fonts).

### Report color themes and `ReportStyle`

By default (`theme="default"`), `HtmlReport` uses a clean light slate-grey page
background (`#f8fafc`) with white cards and royal-blue accents. Pass
`theme="..."` to `HtmlReport(...)` (or `plots.save("...", theme="...")`) to
switch the entire report—page background, cards, headings, sticky TOC, slider
badges, native HTML tables, and unthemed `DataFramePlots` panels—to any of 26
coordinated light or dark themes (`HtmlReport.themes()` /
`ReportStyle.themes()`):

| Group | Preset names (`ReportStyle.themes()`) |
| --- | --- |
| Yellow, amber & orange | `"sunlight"` (light yellow `#fefce8`), `"amber"` (`#fffbeb`), `"sunset"` (light orange `#fff7ed`), `"warm"` · dark: `"ember"` |
| Green, botanical & teal | `"forest"` (`#f0fdf4`), `"emerald"` (`#ecfdf5`), `"sage"` (`#f4f7f2`), `"teal"` (`#f0fdfa`) · dark: `"evergreen"`, `"abyss"` |
| Blue & sky | `"default"` (`#f8fafc`), `"ocean"` (`#f0f9ff`), `"sky"` (`#e6f4fe`), `"nord"` · dark: `"midnight"` |
| Violet & rose | `"lavender"` (`#faf5ff`), `"rose"` (`#fff1f2`) · dark: `"dracula"`, `"crimson"` |
| Editorial & neutral | `"paper"` (`#fbf9f5`), `"solarized"` (`#fdf6e3`), `"slate"`, `"minimal"` (`#ffffff`) · dark: `"solarized_dark"`, `"carbon"` |

Friendly color aliases (`"yellow"`, `"light_yellow"`, `"cream"`, `"gold"`,
`"orange"`, `"green"`, `"blue"`, `"white"`, `"dark_green"`, `"dark_orange"`,
etc.) are also accepted. For custom page palettes, pass a `ReportStyle`:

```python
from svgflow import HtmlReport, ReportStyle

# Built-in light yellow report theme:
report = HtmlReport("Quarterly Review", theme="sunlight")

# Or customize any preset / hex palette with ReportStyle:
custom = ReportStyle.theme("amber", background="#fef9c3", accent_color="#b45309")
report_custom = HtmlReport("Custom Palette Report", style=custom)
```

---

## Size, performance, and compression

Every plot in a `DataFramePlots` explorer is pre-rendered in Python and stored
inside the HTML file, while only the plots currently visible on screen are
mounted in the DOM—so switching menus across thousands of panels stays instant.
See [`docs/examples/dataframe_report.py`](examples/dataframe_report.py) for a
complete multi-tab report exercising menus, sliders, custom `render=` panels,
heatmaps, bubble charts, and sortable tables.

### Compression

By default, every SVG payload is gzip-compressed and base64-encoded inside the
`.html` file. Because plot SVG markup is highly repetitive, files are typically
**5 to 7 times smaller** (for example, a 1,200-panel report drops from 132 MB
plain to 20 MB compressed) while remaining a single self-contained file. Each
plot is decompressed on demand by the browser's built-in `DecompressionStream`
the first time it is viewed (1 to 3 ms per plot) and cached in memory, so
initial page load does not grow with panel count. Compressed reports work in
Chrome/Edge 80+, Firefox 113+, and Safari 16.4+.

Pass `compress=False` when you want raw uncompressed SVG markup (for instance,
to inspect or `grep` the HTML source or support older browsers):

```python
report.save("review.html", compress=False)
plots.save("sales.html", title="Sales dashboard", compress=False)
html = report.toHtml(compress=False)
```

The same `compress=` keyword is supported on `Presentation.save` and
`Presentation.toHtml`.
