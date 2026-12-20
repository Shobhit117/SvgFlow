# Interactive HTML reports from tables

[Documentation home](README.md)

`DataFramePlots` turns a table into one plot per unique combination of its
*key* columns. `HtmlReport` writes those plots into **one self-contained HTML
file**: SVGs, data, CSS and JavaScript are all inline, with no CDN, external
fonts, or extra files. You can e-mail the page, archive it, or open it offline.

```python
from svgflow import DataFramePlots, HtmlReport

plots = DataFramePlots(
    df,                                   # pandas/polars DataFrame, dict of columns or list of row dicts
    keys=["region", "product", "channel"],  # menu hierarchy, in order
    x="month",                            # numbers, dates/datetimes or categories
    y=["revenue", "target"],              # one series per column
)
plots.save("sales.html", title="Sales dashboard")   # single-tab shortcut
```

## How the menus work

The page has one drop-down per key column. The menus are hierarchical: after
you pick `region = "Asia"`, the `product` menu lists only products that exist
for Asia, and so on. The plot changes as soon as you pick a value. The â€¹ â€º
buttons step through the values of a menu.

`dropdowns=m` gives menus to the first `m` keys only. The page then shows every
plot that matches the current selection, one for each combination of the
remaining keys:

```python
DataFramePlots(df, keys=["region", "product", "channel"], x="month", y="revenue",
               dropdowns=2,        # menus for region and product
               sharey=True,        # same y range everywhere, which makes comparing easier
               columns=2)          # fixed grid; omit to fit as many as the window allows
```

`dropdowns=0` shows every plot at once.

### Slider bars for numeric parameters

When some (or all) key columns represent numerical parameters—for example
`a ∈ {0, 0.1, ..., 1.0}`, `b ∈ {1, 2, 3}`, `c ∈ {5, 10, 15, 20}`—pass
`sliders=True` (converts every numeric controlled key into a slider bar while
leaving string keys as drop-downs) or `sliders=["a", "b"]` to pick specific
columns:

```python
DataFramePlots(
    sweep_df,
    keys=["waveform", "a", "b", "c"],   # "waveform" -> drop-down; a, b, c -> sliders
    x="t",
    y="signal",
    sliders=True,
    sharey=True,                         # fixed y-axis makes shape changes clear while dragging
)
```

Each slider steps through that parameter's available values under the current
parent selection, shows a live numeric readout badge, and updates the plot
continuously as you drag (or click `‹` / `›`).

The selection is stored in the URL fragment
(`sales.html#region=Asia&product=Widget`), so a link can open the page at a
specific plot. Hovering each plot card reveals quick actions to **expand &
pan/zoom** (`⤢`, or double-click the plot), **copy as high-DPI PNG** (`⧉ PNG`),
**download PNG** (`⤓ PNG`), or **download standalone SVG** (`⤓ SVG`).

## Several tables: tabs

```python
report = HtmlReport("Quarterly review", description="Generated nightly")
report.addTab(DataFramePlots(sales, keys=["region", "product"], x="month", y="revenue"), name="Sales")
report.addTab(DataFramePlots(runs, keys=["model", "seed"], x="epoch", y=["loss", "accuracy"],
                             dropdowns=1), name="Training")
report.save("review.html")
```

The tab bar appears only when the report has more than one tab. It stays on a
single row at any tab count: when tabs overflow horizontally (or when there are
more than six tabs), `‹` / `›` scroll buttons, mouse-wheel horizontal
scrolling, and a direct **Jump to tab** drop-down appear automatically.

## Options

| Option | Meaning |
| --- | --- |
| `kind` | `"line"` (default), `"scatter"`, `"line+markers"`, `"step"`, `"bar"` (grouped by default, `stacked=True` for stacked bars, or `y_start` for floating bars), or `"bubble"` (requires `size="col"`) |
| `hue` / `series`, `style` | Long-form tidy DataFrame series grouping column (`hue="policy"` or `series="policy"`, without requiring shared `x` values), plus optional `style="policy_family"` (or `style_col=`) for automatic dashed/marker encoding |
| `stacked` | `True` for stacked bars (`kind="bar"`) or stacked area plots (`kind` in `"line"`, `"line+markers"`, `"step"`) |
| `y_start` | Lower/starting bar endpoint when `kind="bar"`: a column name (e.g. `"p10"`), a finite scalar baseline (e.g. `50.0`), or a per-series sequence `["lo_a", "lo_b"]` (allowing `None` for standard baseline series) |
| `hline`, `vline`, `abline` / `diagonal` | Declarative reference lines: scalar coordinate (or `(val, "Label"[, "#color"])` tuple / list of specs) for `hline=` / `vline=`, and `abline=True` (`diagonal=True`) for a `y = x` calibration diagonal or `(slope, intercept)` |
| `xformat`, `yformat`, `labels` / `label_map` | Tick and tooltip format strings/callables (e.g. `yformat="{:.1%}"`, `"${:,.0f}"`) and `{"snake_col_or_val": "Display Name"}` dictionary/callable |
| `size`, `size_range` | Column controlling circle area when `kind="bubble"`, and `(r_min, r_max)` marker radius range (default `(4.5, 22.0)`) |
| `sliders` | `False` (default), `True` (all numeric controlled keys get slider bars), or column name(s) `["a", "b"]` |
| `width`, `height`, `theme`, `style`, `font` | SVG size, preset name (any `PlotStyle.themes()` or `SlideStyle.themes()`, including dark `"midnight"`, `"carbon"`, `"dracula"`), custom `PlotStyle`, or custom font (registered name, `.ttf`/`.otf`/`.woff` file path, or face dict) |
| `title` | `None` = automatic (the keys the menus do not show), `""`, a format string such as `"{region}: {product}"`, or `callable(key_dict)` |
| `xlabel`, `ylabel` | Axis labels; default to the (mapped) column names (pass `""` for none) |
| `sharex`, `sharey`, `x_range`, `y_range` | Common or explicit axis ranges |
| `colors`, `thickness`, `marker_scale`, `legend`, `legend_columns`, `legend_title`, `grid`, `background` | Appearance; `legend` defaults to `"auto"` (collision-avoiding inside the plot), or pass a compass anchor (`"NE"`, ...), outside panel `"right"` / `"bottom"` / `"top"`, or `None` |
| `sort_keys`, `sort_x` | Sort menu values or keep table order; sort points by x |
| `tooltips` | `True` (default: exact `x` and `y` values on hover), `False`, extra column name(s) `["orders", "note"]`, a format string `"{month}: ${revenue:,.2f}"`, or `callable(row_dict)` |
| `name`, `description` | Tab label and a short text shown above the menus |
| `render` | `render(key_dict, rows) -> Canvas` for fully custom panels |

### Hover tooltips, crosshairs & interactive legends

Data points, lines, steps, bars, box plots and Gantt charts display interactive
hover tooltips automatically in `HtmlReport` (with zero external scripts). On
line and step plots, moving the cursor anywhere inside the plot area snaps a
vertical crosshair to the nearest `x` position and compares **all visible
series at that `x`** in a single unified card. On multi-series plots, the
legend is interactive as well: **hover** a legend item to highlight that
series, **click** to hide/show it, or **double-click** (`Alt`-click) to solo
it. Pass `tooltips=` to `DataFramePlots` to customize or disable tooltips:

```python
# Include extra table columns in the hover card:
DataFramePlots(df, keys="region", x="month", y="revenue", tooltips=["orders", "note"])

# Floating / range bars (e.g. [p10, p90] bands) without touching the x-axis:
DataFramePlots(df, keys="sku", x="week", y="p90", y_start="p10", kind="bar")

# Or format hover text explicitly (any table column + {x}, {y}, {y_start}, {x_label}, {y_label}, {y_start_label}, {series}):
DataFramePlots(df, keys="region", x="month", y=["revenue", "target"],
               tooltips="{series} ({x_label}): ${y:,.2f}")
```

Pass `tooltips=False` on `DataFramePlots` (for one tab) or `HtmlReport(..., tooltips=False)`
(for the entire report) to turn hover tooltips off.

Missing y values (`None`, `NaN`, `NaT`) leave gaps in lines. Missing key values
show up in the menus as `(missing)`.

### Custom panels

`render` receives the key values and a dict of **all** columns, filtered to the
rows of that group. It can return any `Canvas`, `Plot`, `Figure`, or `Flow`:

```python
def panel(key, rows):
    fig = Figure(300, 640, rows=1, cols=2, title=f"{key['model']}", background="white")
    ...
    return fig

DataFramePlots(df, keys=["model", "dataset"], render=panel)
```

## Tables, figures, captions, numbering & cross-references

Beyond interactive `DataFramePlots` tabs, `HtmlReport` can combine numbered
sections, prose paragraphs, static or interactive figures (including `Plot`,
`Figure`, `Flow`, raster images, and `DataFramePlots`), and native HTML tables
with automatic captions and clickable `{ref:label}` links:

```python
from svgflow import Flow, HtmlReport, TableStyle

report = HtmlReport("Q4 Forecasting Report", numbering="flat")  # or numbering="section" / False

report.addSection("Methodology", label="sec:method")
report.addKpis([
    ("735", "Active SKUs"),
    ("97.4%", "Aggregate Fill Rate", "+1.2 pp vs baseline", "positive"),
])
report.addText("Pipeline {ref:fig:pipe} drives the regional metrics in {ref:tbl:hubs}.")

flow = Flow(180, 520)
flow.addNode("in", 120, 90, label="Orders")
flow.addNode("out", 400, 90, label="Policy")
flow.addEdge("in", "out", directed=True)
report.addFigure(flow, caption="Order-to-policy pipeline.", label="fig:pipe")

report.addSection("Results")
report.addSubsection("Regional Breakdown")
report.addTable(
    {"Hub": ["Central", "Coastal", "Total"], "Fill Rate": [0.981, 0.964, 0.974], "SKUs": [420, 315, 735]},
    caption="Service level by hub (compare {ref:fig:pipe}).",
    label="tbl:hubs",
    style=TableStyle(lines="booktabs"),
    formats={"Fill Rate": "{:.1%}"},
    bold_rows=[-1],
)
report.save("q4_report.html")
```

- **Native HTML tables**: `report.addTable(...)` shares the same `TableStyle`
  and inline rule/color/padding customization as `Canvas.addTable()` and
  `Slide.addTable()`, while rendering a real `<table>` with one-click
  `⧉ Copy` (Excel/Sheets TSV) and `⤓ CSV` download buttons, live row filtering
  on tables with 15+ rows (`searchable="auto" | True | False`), optional
  `max_height=` scrolling with sticky headers, and click-to-sort column headers
  (`sortable=True`).
- **Unified counters & cross-references**: plots, flow diagrams, composite
  figures, raster images, and interactive `DataFramePlots` added with
  `report.addFigure(..., caption=..., label=...)` share the `Figure N` counter
  (or `Figure S.N` when `numbering="section"`), while tables use `Table N`.
  Both backward and forward `{ref:label}` references become clickable links
  that scroll (and switch tabs if needed) to the referenced item.
- **Sticky left-sidebar Table of Contents**: `HtmlReport(..., toc="auto")`
  automatically displays a collapsible sticky left-sidebar TOC (with live
  ScrollSpy highlighting as you scroll, and responsive stacking on narrow
  screens) whenever the active view contains sections (`addSection` /
  `addSubsection`), while staying hidden on pure `DataFramePlots` dashboards.
  Pass `toc=True` to list sections across all tabs at once, `toc=False` to
  disable the sidebar, or `toc_title="..."` to rename its heading.
- **Automatic centered page margins (`max_width="auto"`)**: `HtmlReport`
  automatically centers its page shell with responsive horizontal padding and a
  content-aware `max-width` computed from whether a sticky TOC sidebar, wide
  figures, or multi-column `DataFramePlots` grids are present—aligning headings,
  prose, equations, KPI cards, tables, and charts across the full content column.
  Pass `max_width="wide"` (`1680px`), `max_width="full"` (full viewport width),
  an integer pixel width (e.g. `max_width=1280`), or a CSS length string (e.g.
  `"92vw"`).
- **Horizontal figure & table alignment (`"left"`, `"center"`, `"right"`)**:
  set report-wide defaults via `HtmlReport(..., figure_align="center", table_align="center")`,
  or override individual blocks via `report.addFigure(fig, align="center")`
  (also works on `DataFramePlots` figures and `report.addTab(plots, align="center")`)
  and `report.addTable(df, position="center")` (or `table_align="center"`,
  keeping `align=...` for per-column cell text alignment).
- **Bundled custom `.ttf` fonts**: pass `font="fonts/MyFont.ttf"` (or a
  registered font name from `register_font`, or a `{"regular": ..., "bold": ...}`
  dict) to `HtmlReport(..., font=...)` to bundle the font inline as a compressed
  WOFF `@font-face` data URI inside the single `.html` file. Report headings,
  prose, captions, TOC, controls, tooltips, native HTML tables, and any
  `DataFramePlots` tabs without their own `font=` override automatically use it;
  individual tables can also set `addTable(..., font=...)`. See
  [Text and fonts](text-and-fonts.md#register-or-pass-custom-ttfotfwoff-fonts).

## Numbered IEEE references & citations (`{cite:key}`)

You can cite papers, books, datasets, or internal URLs without BibTeX files by
registering plain strings (with an optional `url=`) via `addReference` /
`addReferences` (or `HtmlReport(..., references={...})`) and citing them inline
with `{cite:key}` (or `{cite:key1, key2}`):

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
    "syntetos2005": ("Syntetos & Boylan (2005). The accuracy of intermittent demand estimates. IJF.", "https://doi.org/10.1016/j.ijforecast.2004.10.001"),
})

report.addSection("Background")
report.addText("Classical intermittent estimators {cite:croston1972, syntetos2005} complement base-stock policies {cite:silver2017}.")
report.save("study.html")
```

- **IEEE first-appearance numbering**: citations are numbered `[1], [2], ...` in
  the order they first appear in the report (any uncited registered entries are
  listed afterward). Multi-citations sort numerically inside one bracket
  (`[1, 2]`).
- **Hover preview & click-to-scroll**: hovering `[1]` previews the full
  reference text (and URL) in a tooltip card; clicking `[1]` scrolls to and
  highlights entry `[1]` in the References list, where `url=` renders a
  clickable `↗` external link.
- **Auto-appended References tab or section**: whenever references are
  registered, `HtmlReport(..., references_tab="auto")` (the default) appends a
  dedicated **`References` tab** at the end of multi-tab reports (and wires
  every `[1]` citation link across all tabs and inline SVGs to switch straight
  to that tab and scroll to the entry), while keeping references inline at the
  bottom of the single tab when the report only has one tab. Pass
  `references_tab=True` to always create a separate tab, `references_tab=False`
  to always append inline at the bottom of the last tab,
  `report.addReferencesSection("References")` to place the bibliography
  explicitly, or `auto_references=False` to suppress automatic appending.

## Inline & display math with self-contained KaTeX

`HtmlReport` supports browser-rendered inline math (`$...$` or `\(...\)`),
display math (`$$...$$` or `\[...\]`), and numbered equation blocks via
`report.addEquation(...)` — with **no external CDN requests** and **no local
`pdflatex` / Inkscape installation required**:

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

- **Bundled only on demand**: MIT-licensed KaTeX (`katex.min.js`,
  `katex.min.css`, and base64-inlined `.woff2` math fonts) is embedded into the
  `.html` file **only when math is actually used** (`0` extra bytes when a
  report has no equations, and specialty font families like Fraktur or
  Typewriter are omitted unless referenced). Pass `math=False` on `HtmlReport`
  to disable math parsing altogether.
- **Currency-safe `$` parsing**: everyday dollar amounts such as
  `"$140K to $235K"`, `"($100/$200)"`, or `"$1.42M"` are recognized as currency
  automatically and never misparsed as math. Use `\$` to escape a literal dollar
  sign immediately preceding math-like tokens.
- **Works everywhere in a report**: inline and display math work inside
  `addText`, `addEquation`, `addTable` headers/cells/captions (and Copy TSV /
  CSV export cleanly extracts text without duplicate MathML), `addKpis`,
  `addSection` / `addSubsection` titles, `addFigure` / `addTab` captions,
  `description`, and `addReference` entries.
- **Syncing the bundled KaTeX release**: run
  `python -m svgflow --sync-katex` (or `python scripts/sync_katex.py`, optionally
  passing `--version v0.16.11`) to pull the latest official release from
  `KaTeX/KaTeX` into `svgflow/vendor/katex/` alongside its MIT `LICENSE` and
  `VERSION.json` (`python -m svgflow --katex-version` prints the bundled
  version).

## Size and limits

Every plot is rendered ahead of time and stored in the file. Only the plots
currently on screen are added to the page, so even thousands of panels switch
quickly, but the file size grows with the number of plots (about 50 to 100 KB
for a two-series, 200-point line plot with tooltips). Fonts registered with
`register_font` are embedded only once per page. The full example is in
[`docs/examples/dataframe_report.py`](examples/dataframe_report.py).

### Compression

By default every plot's SVG is gzip-compressed and base64-encoded inside the
page. Plot SVG is very repetitive, so files are typically 5 to 7 times smaller
(a 1,200-panel report: 132 MB plain, 20 MB compressed), and the page is still a
single self-contained file. Each plot is decompressed by the browser's
built-in `DecompressionStream` the first time it is shown, and the result is
cached. Start-up time therefore does not grow with the number of plots
(compressed reports actually show their first plot sooner, because the browser
has far less HTML to parse), and decoding one plot takes 1 to 3 ms, about the
same as drawing it. Compressed files need Chrome/Edge 80+, Firefox 113+ or
Safari 16.4+.

Pass `compress=False` to embed plain SVG markup instead, for example to grep
or diff the HTML or to support older browsers:

```python
report.save("review.html", compress=False)
plots.save("sales.html", title="Sales dashboard", compress=False)
html = report.toHtml(compress=False)
```

The same option exists on `Presentation.save` / `Presentation.toHtml`.
