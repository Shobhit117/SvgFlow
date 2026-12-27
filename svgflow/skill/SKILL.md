---
name: svgflow
description: >-
  Build publication-quality SVG plots, multi-panel figures, routed flow
  diagrams, standalone interactive HTML reports (HtmlReport, DataFramePlots,
  sortable booktabs tables, sticky TOC, cross-references, IEEE citations), and
  single-file HTML/PDF slide presentations (Presentation, Slide) with SvgFlow.
  Use whenever writing or modifying Python code that imports svgflow, generates
  HTML analytical reports or dashboards from DataFrames/tables, or creates SVG
  charts, diagrams, and slide decks.
---

# SvgFlow Agent Guide

`svgflow` is a zero-CDN, NumPy-only Python library for SVG plots, routed flow diagrams, and self-contained single-file HTML reports and presentations.

> **Do NOT read `site-packages/svgflow/*.py` source files to learn the API.** Those files contain thousands of lines of low-level SVG/JS/CSS runtime code. Everything needed for **`HtmlReport`**, **`DataFramePlots`**, **tables**, and **`Presentation` / `Slide` decks** is in this file. Read additional references **only when needed**:
> - Custom `Plot` series (`xscale="log"`, `yscale="log"`, `addCandlestick`, `addContour`, `addHistogram`, `addEcdf`, `addViolinPlot`, `addBoxPlot`, `addGantt`, `addHeatmap`, `addBubblePlot`, `addFillBetween`, `addErrorBars`), `Figure` subplot grids, vector SVG `addTable`, fonts & PNG/PDF/LaTeX export → [references/plots-and-figures.md](./references/plots-and-figures.md)
> - `Flow` diagram layouts (`Flow()`, `addDag`, `addSwimlanes`, `addGroup`, `addRow`, `addColumn`, `addGrid`, `gap` / `col_gap` / `row_gap`, mixed-shape node dicts, `addElbowEdge`, `addSelfEdge(..., port=...)`) & advanced slide recipes → [references/flows-and-presentations.md](./references/flows-and-presentations.md)

---

## 1. The 7 Non-Negotiable Rules (Avoid Matplotlib Traps)

1. **`(height, width)` dimension order**: `Canvas(height, width)`, `Plot(height, width, ...)`, `Figure(height, width, rows=..., cols=...)`, `Flow(height, width, ...)`, and `Slide(height, width, ...)` **all take `height` first, `width` second** (e.g. `Plot(380, 680)` for a wide chart). *Exception*: `DataFramePlots(..., width=640, height=400)` takes keyword-only `width` and `height`.
2. **Naming**: methods use `camelCase` (`addPlot`, `addBarPlot`, `addSection`, `addSubsection`, `addTable`, `addFigure`, `easyAxes`, `toHtml`, `toSvg`); keyword options use `snake_case` (`x_range`, `y_range`, `bar_width`, `y_start`, `extra_margins`).
3. **Automatic `Plot` & `Figure` ranges, bar widths, and alignment**: `Plot` and `Figure.subplot()` default to `x_range="auto", y_range="auto"`, `bar_width="auto"`, `box_width="auto"`, Gantt `bar_height="auto"`, and `Figure(..., wspace="auto", hspace="auto", padding="auto", align_axes=True)`. Pass explicit `x_range=(lo, hi)` / `y_range=(lo, hi)` only when pinning specific bounds or sharing a manual scale across standalone charts.
4. **Strict drawing order on `Plot`**:
   1. `addHeatmap(..., colorbar=True)` / `addContour(..., filled=True)` / `addBubblePlot(..., colorbar=True)` first if using a colorbar (reserves right margin).
   2. Axes & ticks: `p.easyAxes(directed=False, grid=True, ticks_per_unit=0.018, xformat=..., yformat=...)` **or** `p.addAxes()` + `p.addTicksX([(x, lbl), ...])` + `p.addTicksY([(y, lbl), ...])` (`origin="auto"` automatically expands left/bottom/right margins to fit custom or rotated tick labels, and `xscale="log"` / `yscale="log"` formats power-of-base superscript ticks automatically!).
   3. Data layers (back-to-front): `addFillBetween` / `addContour` → `addHistogram` / `addEcdf` / `addViolinPlot` / `addCandlestick` / `addPlot(..., marker="circle")` / `addBarPlot` / `addScatterPlot` / `addBoxPlot` / `addGantt` → `addErrorBars` → `addHLine` / `addVLine` / `addAbLine`.
   4. `p.addAxisLabels(xlabel, ylabel)` — **must** be called *after* ticks so labels clear the measured tick widths (`""` or `None` omits an axis label cleanly).
   5. `p.addTitle(title)`.
   6. `p.addLegend(anchor="auto" | "right" | "bottom" | "top", columns=...)` — **must** be called *last* so `anchor="auto"` sees every plotted obstacle (or outside `"right"` / `"bottom"` / `"top"` recalculates canvas/figure dimensions).
5. **Canvas pixels vs data units**: `x`, `y`, `_y`, and tick positions on `Plot` are in **data coordinates**, whereas explicit numeric `bar_width`, `bar_height`, `box_width` (all default to `"auto"`!), `cap_size`, `corner_radius`, `size_range`, `thickness`, `extra_margins=(left, bottom, right, top)`, and `Flow` layout `pad` / `gap` / `col_gap` / `row_gap` are in **canvas pixels**. Never pass `bar_width=0.8`—omit `bar_width` to use `"auto"` or pass `20`–`48` pixels.
6. **Missing values & clipping**: `DataFramePlots` handles `None`/`NaN`, dates, and category strings automatically. Raw `Plot.addPlot` neither splits on `NaN`/`inf` nor clips out-of-range data—filter finite arrays before plotting on raw `Plot`.
7. **Opaque background for standalone exports**: `Canvas`/`Plot`/`Figure`/`Flow` default to transparent `background=None`. Pass `background="white"` (or a theme color) when saving `.svg`/`.png`/`.pdf` or embedding custom figures in light reports.

---

## 2. Designing High-Quality `HtmlReport` Deliverables

Avoid dumping bare uncaptioned charts. Structure analytical reports like publication documents:

- **Narrative layout (`toc="auto"`, `numbering="section"`)**: Open executive summary sections with a KPI banner (`report.addKpis([("9,147", "SKUs"), ("-4.8%", "Op. Cost", "p < 0.01", "positive")])`), then combine `addSection` / `addSubsection`, synthesis prose (`addText`), formatted summary tables (`addTable`), and static or interactive figures (`addFigure`). A collapsible sticky left-sidebar TOC appears automatically whenever sections exist.
- **Interactive legends & outside panels**: Every legend in `HtmlReport` and `Presentation` is interactive automatically (**hover** to highlight a series, **click** to hide/show, **double-click** or `Alt`-click to solo). When plotting 6+ series (e.g. multi-policy frontiers), pass `legend="right"` or `legend="bottom"` on `DataFramePlots` / `Plot.addLegend`, or `fig.addLegend(anchor="right" | "bottom")` for one shared cross-subplot legend on multi-panel `Figure`s!
- **Cross-link everything**: Assign `label="tbl:..."` / `label="fig:..."` / `label="eq:..."` / `label="sec:..."` and reference them in `addText` or captions via `{ref:tbl:...}`, `{ref:fig:...}`, and `{ref:eq:...}` (both backward and forward references become clickable scroll/tab-jumping links). Use `addReference(key, text, url=...)` + `{cite:key}` for numbered IEEE `[1]` citations (auto-placed on a dedicated `References` tab when the report has multiple tabs, or at the bottom of the single tab otherwise).
- **Zero-CDN inline & display KaTeX math (including inside `Flow`, `Plot`, TOCs, Tooltips & standalone `katex=True` SVGs)**: Write inline math (`$S^* = \mu + z\sigma$` or `\(...\)`) and display math (`$$...$$` or `\[...\]`) directly inside `addText`, `addTable` headers/cells, `addKpis`, captions, section headings & sticky TOCs, report headers/footers/tab names, `DataFramePlots` control labels, hover tooltips, dedicated numbered equation blocks (`report.addEquation(..., label="eq:...")`), **and inside `Flow` node/edge labels and `Plot`/`Figure` titles, axis labels, ticks, legends, and text annotations** when embedded in `HtmlReport` or `Presentation`! Python measures exact vendored KaTeX glyph & operator metrics for node sizing, wrapping, and variable-height legend rows, while standalone `.toSvg()` / `.save()` / `.export()` remain 100% pure vector `<text>` SVG by default—or pass `katex=True` on `.toSvg(katex=True)` / `.save("fig.svg", katex=True)` or `backend="playwright"` on `.export(...)` (with optional `pip install "svgflow[playwright]"`) to emit zero-JS standalone KaTeX SVGs, high-DPI PNGs, and vector PDFs! Currency values like `"$140K to $235K"` stay untouched literal `$` (use `\$` to escape a literal dollar before math-like text). KaTeX JS/CSS/WOFF2 fonts are bundled **only when math is present** (`0` overhead otherwise).
- **Format tables cleanly**: Use `lines="booktabs"` (or `style=TableStyle(lines="booktabs")`), pass explicit `formats={"Fill Rate": "{:.1%}", "Cost": "${:,.0f}"}`, highlight summary rows with `bold_rows=[-1]`, and cap very tall tables with `max_height=420`. Tables get click-to-sort headers, live search (15+ rows), and Copy TSV / Download CSV buttons automatically.
- **Make `DataFramePlots` comparable**:
  - Pass **`sharey=True`** when users compare magnitudes across dropdowns/sliders so the y-axis scale stays consistent.
  - Pass **`sliders=True`** when controlled key columns are numeric parameters (e.g. horizons, thresholds, quantiles).
  - Use **`dropdowns=m`** (`m < len(keys)`) with `columns=2` to control top-level hierarchy via menus while showing a side-by-side grid for the remaining keys (`dropdowns=0` shows all panels at once).
  - Embed `DataFramePlots` **inline inside a section** with `report.addFigure(plots, caption=..., label=...)`, or as **dedicated top-level tabs** with `report.addTab(plots, name="Explorer")`.

---

## 3. Core Report & Table API Cheat-Sheet

### Top-Level Imports
```python
from svgflow import (
    Canvas, DataFramePlots, ExecutablePaths, Figure, Flow, FlowStyle,
    FontSpec, HtmlReport, Plot, PlotStyle, Presentation, ReportStyle, Slide, SlideStyle,
    TableStyle, PALETTES, COLORMAPS, FLOW_THEMES, SLIDE_THEMES, REPORT_THEMES,
    register_font, text_width, wrap_text,
)
```

### `HtmlReport`
```python
report = HtmlReport(
    "Report Title",
    description=None,              # optional subtitle banner under report title
    footer="Generated with SvgFlow",
    theme=None,                    # "default", "sunlight" (light yellow), "amber", "sunset", "emerald", "forest", "sage", "teal", "ocean", "sky", "lavender", "rose", "warm", "paper", "nord", "solarized", "slate", "minimal", or dark: "midnight", "ember", "evergreen", "abyss", "crimson", "dracula", "carbon", "solarized_dark"
    style=None,                    # optional ReportStyle(...) or ReportStyle.theme("sunlight", ...)
    font=None,                     # registered name, "path/to/font.ttf", or {"regular": ..., "bold": ...}
    tooltips=True,
    numbering="flat",              # "flat" | "section" (1.1, Figure 1.1, Table 1.1) | False
    toc="auto",                    # "auto" (sticky left-sidebar TOC when sections exist) | True | False
    toc_title="Contents",
    references=None,               # {"key": "Citation text"} or {"key": ("Text", "https://...")}
    auto_references=True,
    references_tab="auto",         # "auto" (dedicated References tab if >1 tabs; inline if 1 tab) | True | False
    math=True,                     # bundle KaTeX on-demand when $...$ / $$...$$ / \(...\) / \[...\] or addEquation is used
    markdown=True,                 # render inline **bold**, *italic*, and `code` across prose, headings, TOC, KPIs, captions & tables
    max_width="auto",              # "auto" (centered content-aware shell) | "wide" (1680px) | "full" | int (px)
    figure_align="left",           # default horizontal placement for figures: "left" | "center" | "right"
    figure_width=None,             # default figure width: None/"auto" (intrinsic) | "full"/"100%" (span full content box) | int (px) | str
    table_align="left",            # default horizontal placement for tables: "left" | "center" | "right"
)
```
- `report.addSection(title, *, level=1, label=None, numbered=None)` / `report.addSubsection(title, *, label=None)`
- `report.addKpis(items, *, columns=None)` — executive summary KPI cards banner; each item is `(value, label)`, `(value, label, subtext)`, `(value, label, subtext, tone)` (`"positive"` | `"negative"` | `"warning"` | `"neutral"` | `"accent"` | `"#hex"`), or `{"value": ..., "label": ..., "sub": ..., "tone": ...}` (supports `{ref:...}`, `{cite:...}`, `$...$` math, and inline `**bold**` / `*italic*` / `` `code` ``).
- `report.addText(text_or_paragraph_list)` — supports `{ref:label}`, `{cite:key1, key2}`, inline Markdown (`**bold**`, `*italic*`, `` `code` ``), and inline/display KaTeX math (`\n\n` or list splits paragraphs).
- `report.addEquation(tex, *, caption=None, label=None, numbered=None)` — offline KaTeX display equation (single TeX string or sequence of stacked equations) with automatic `(1)` / `(1.1)` numbering and `{ref:eq:...}` cross-references.
- `report.addFigure(figure, *, caption=None, label=None, width=None, full_width=False, numbered=None, align=None)` — accepts `Plot`, `Figure`, `Flow`, `Canvas`, **`DataFramePlots`**, or raster image (path, bytes, NumPy array, PIL image); pass `full_width=True` (or `width="full"` / `width="100%"`) to stretch a wide multi-panel figure, flow diagram, or dashboard across 100% of the report content box; `align="left" | "center" | "right"` sets horizontal placement.
- `report.addTable(data, *, caption=None, caption_position="top", label=None, headers=None, columns=None, align=None, position=None, decimals=2, formats=None, missing="—", sortable=True, searchable="auto", export_csv=True, max_height=None, style=None, lines=None, bold_rows=None, row_fills=None)`
  - `data`: pandas/polars DataFrame, `{col: values}` dict, list of row dicts, or 2D list (with `headers=[...]`).
  - `lines`: `"horizontal"` (default), `"booktabs"`, `"grid"`, `"outer"`, `"none"`.
  - `formats`: dict by column name/index, e.g. `{"WMAPE": "{:.1%}", "Units": "{:,.0f}"}` or callables `{"Delta": lambda v: f"{v:+.2f}"}`.
  - `align`: per-column cell text alignment (`"left"` | `"center"` | `"right"`, sequence per column, or `{col_name: "right"}`; numbers auto-align right by default).
  - `position` (alias `table_align`): horizontal placement of the table block itself (`"left"` | `"center"` | `"right"`).
- `report.addTab(plots=None, name=None, *, description=None, caption=None, label=None, align=None)` — pass `plots=DataFramePlots(...)` for a dedicated explorer tab, or `plots=None, name="Overview"` to start a narrative tab populated by subsequent `addSection`/`addText`/`addTable`/`addFigure` calls.
- `report.addReference(key, text, *, url=None)` / `report.addReferences({...})`
- `report.save("report.html", compress=True)` (single gzip-compressed HTML file; pass `compress=False` only if grepping raw SVG in tests) · `report.export("report.pdf" | "report.png", dpi=192)` (optional `svgflow[playwright]` print-styled PDF / full-page PNG export).

### `DataFramePlots`
Works with pandas DataFrames, polars DataFrames, `{col: seq}` dicts, or `[{col: val}, ...]` row dicts (no pandas dependency required).
```python
plots = DataFramePlots(
    data,
    keys=("region", "sku"),        # str or sequence of grouping columns (menu hierarchy order; () for a single plot)
    x="week",                      # numbers, datetime.date/datetime/Timestamps, or category strings
    y=["actual", "forecast"],      # str or list[str] (wide multi-series), OR single str with hue=/series= (tidy long-form!)
    hue=None,                      # long-form grouping col (alias: series=), e.g. hue="policy" (each series may have its own x values!)
    style=None,                    # style family col str (e.g. style="policy_family" for dashed/marker encoding, alias style_col=), OR PlotStyle
    y_start=None,                  # kind="bar" floating/range bars: col name ("p10"), scalar (50.0), or list matching y (["lo1", "lo2"])
    stacked=False,                 # True for stacked bars (kind="bar") or stacked area charts (kind="line" | "line+markers" | "step")
    size=None,                     # required col name when kind="bubble"
    size_range=(4.5, 22.0),        # bubble marker radius range in canvas px
    open=None, high=None, low=None, close=None,  # OHLC col names when kind="candlestick"
    bins="auto", density=False, kde=False,       # histogram options when kind="histogram"
    complementary=False,           # True for survival P(X > x) when kind="ecdf"
    kind="line",                   # "line" | "scatter" | "line+markers" | "step" | "bar" | "bubble" | "candlestick" | "histogram" | "ecdf"
    xscale="linear", yscale="linear", xbase=10, ybase=10,  # "linear" | "log" axis scales
    dropdowns=None,                # int m <= len(keys): first m keys get menus/sliders; remaining keys tile as a grid
    sliders=False,                 # True (all numeric controlled keys become slider bars) or ["horizon", "alpha"]
    columns=None,                  # fixed grid column count when dropdowns < len(keys) (None = responsive auto-fit)
    width=640, height=400,
    theme=None,                    # PaletteName ("default", "ocean", "sunlight", "amber", "emerald", "teal", "nord", "vibrant", "colorblind", ...) or Slide/ReportThemeName ("sunset", "sage", "sky", "midnight", "ember", "evergreen", "abyss", "crimson", "carbon", "dracula", "solarized_dark")
    title=None,                    # None (auto from unshown keys), "", "{region} · {sku}", or callable(key_dict) -> str
    xlabel=None, ylabel=None,      # None = column name (mapped via labels=); "" = omit label
    xformat=None, yformat=None,    # tick & tooltip formatters, e.g. yformat="{:.1%}" or "${:,.0f}" or callable(v) -> str
    labels=None,                   # dict {"snake_col_or_val": "Display Name"} or callable (alias: label_map=) for axes, legends, ticks & menus
    colors=None,                   # explicit Sequence[Color] overriding theme palette
    thickness=2, marker_scale=0.8,
    legend="auto",                 # "auto" (inside), "NE"/"NW"/"SE"/"SW"/"N"/"S"/"E"/"W", outside "right"/"bottom"/"top", or None/False
    legend_columns=None,           # int column count override for legend layout (auto-wraps on "bottom"/"top")
    legend_title=None,             # optional bold header inside the legend box
    hline=None, vline=None,        # reference line(s): float/date/cat, (val, "Label"[, "#color"]), or list of specs
    abline=False, diagonal=False,  # True / diagonal=True draws y = x calibration diagonal; or (slope, intercept[, "Label"])
    grid=True,
    sharex=False, sharey=False,    # common axis ranges across all key groups
    x_range=None, y_range=None,    # explicit (lo, hi) override
    sort_keys=True, sort_x=True,
    background=None,               # defaults to "white" (or dark theme background)
    tooltips=True,                 # True | False | ["extra_col1", "note"] | "{x_label}: {y:.1f} ({note})" | callable(row_dict[, series_name])
    render=None,                   # escape hatch: render(key_dict, rows_col_dict) -> Canvas (Plot, Figure, Flow)
    name=None, description=None,
)
# Standalone single-tab shortcut: plots.save("dashboard.html", title="Dashboard")
```
- **Tooltip format variables** (when `tooltips="..."`): any column name in `data`, plus `{x}`, `{y}`, `{y_start}`, `{x_label}`, `{y_label}`, `{y_start_label}`, `{series}`.
- **Custom per-group charts (`render=`)**: `def render_panel(key: dict, rows: dict[str, list]) -> Canvas:` lets you return a multi-subplot `Figure(360, 860, rows=1, cols=2)` or mixed `Plot` (e.g. line + shaded CI band + floating bars) while keeping `DataFramePlots` dropdowns, sliders, and compression!

---

## 4. Canonical End-to-End Report Template

```python
from svgflow import DataFramePlots, Figure, Flow, FlowStyle, HtmlReport, PlotStyle, TableStyle

report = HtmlReport(
    "Q4 Inventory & Forecast Review",
    description="Service-level bands, error rollup, and SKU-level trajectories",
    numbering="section",
    toc="auto",
)
report.addReference(
    "silver2017",
    "Silver, Pyke & Thomas (2017). Inventory and Production Management in Supply Chains.",
)

report.addSection("Executive Summary", label="sec:exec")
report.addKpis([
    ("1,015", "Active SKUs"),
    ("97.4%", "Aggregate Fill Rate", "+1.2 pp vs target", "positive"),
    ("14.6%", "Portfolio WMAPE", "Across 3 regions"),
])
report.addText([
    "Regional performance in {ref:tbl:kpis} shows 97.4% aggregate fill rate under the base-stock policy {cite:silver2017}.",
    "Inspect weekly [p10, p90] service bands in {ref:fig:bands} and demand trajectories in {ref:fig:trajectories}.",
])

report.addTable(
    {
        "Region": ["North", "Coastal", "Central", "Total"],
        "SKUs": [420, 315, 280, 1015],
        "WMAPE": [0.142, 0.168, 0.129, 0.146],
        "Fill Rate": [0.981, 0.964, 0.976, 0.974],
    },
    caption="Regional accuracy and fill-rate rollup.",
    label="tbl:kpis",
    lines="booktabs",
    formats={"SKUs": "{:,d}", "WMAPE": "{:.1%}", "Fill Rate": "{:.1%}"},
    bold_rows=[-1],
)

# Inline interactive floating-bar range explorer ([p10, p90] instock bands)
report.addSection("Service-Level Range Bands")
band_plots = DataFramePlots(
    weekly_df,
    keys=["region", "horizon"],
    x="week",
    y="instock_p90",
    y_start="instock_p10",
    kind="bar",
    sliders=True,       # "horizon" (numeric) becomes a live slider; "region" stays a dropdown
    sharey=True,
    theme="ocean",
    ylabel="Instock P10 – P90 (%)",
    tooltips=["orders"],
)
report.addFigure(band_plots, caption="Weekly P10–P90 instock bands by region and horizon.", label="fig:bands")

# Multi-series trajectory explorer
report.addSection("SKU Demand & Forecast Trajectories")
traj_plots = DataFramePlots(
    sku_df,
    keys=["region", "sku"],
    x="date",
    y=["actual", "forecast"],
    kind="line+markers",
    sharey=True,
    theme="nord",
)
report.addFigure(traj_plots, caption="Actual vs. forecast trajectories.", label="fig:trajectories")

report.save("q4_inventory_review.html")
```

---

## 5. Single-File HTML Slide Presentations (`Presentation` & `Slide`)

`Presentation` builds a standalone, zero-dependency HTML slide deck (16:9 `720x1280` by default) where every `Slide` is a composite SVG `Figure` grid combining wrapped bullets, callout cards, vector tables, `Plot` subplots, `Flow` diagrams, equations, and base64 raster images.

### Slide Deck Design Principles
- **Beamer-style structure**: Open with `deck.addTitleSlide(meta=...)` and `deck.addTocSlide("Outline")` (auto-populated even when placed *before* `addSection` calls!). Group slides with `deck.addSection(title, divider=False)` (or `divider=True` for a section-break slide, or `deck.addTocSlide("Outline", current_section=True)` for highlighted section roadmaps).
- **Rich composite grid slides, not walls of text**: Split slides into 2-column or `2x2` grids (`rows=1, cols=2, width_ratios=[1, 1.35]`), pairing concise `card=True` bullets or KPI callout boxes (`addTextBox`) alongside visual `subplot` charts, `subflow` pipelines, or `booktabs` tables (`addTable`). `auto_fit=True` (default on bullets/text/tables) prevents cell overflow automatically.
- **Cross-links, citations & speaker notes**: `{ref:fig:...}`, `{ref:tbl:...}`, and `{cite:key}` work across slides (clicking jumps directly to the target slide or auto-appended `References` slide). Pass `notes=...` (shown privately in the detached Presenter Console via `P`, never on the audience stage or PDF export; `L` toggles remote Laser Pointer, `G` overview grid, `Z` zoom, `H` clean stage).

### `Presentation` & `Slide` Cheat-Sheet
```python
deck = Presentation(
    "Quarterly Review",
    subtitle="Architecture & Results",
    aspect="16:9",                 # "16:9" (720x1280) | "4:3" (720x960) | "16:10" (800x1280)
    theme="ocean",                 # "default", "slate", "ocean", "sky", "forest", "emerald", "sage", "teal", "sunlight", "amber", "sunset", "lavender", "rose", "warm", "paper", "nord", "solarized", "minimal", or dark: "midnight", "ember", "evergreen", "abyss", "crimson", "carbon", "dracula", "solarized_dark"
    font=None,                     # registered font name, ".ttf"/".otf"/".woff" path, or face dict
    footer="Supply Chain Science",
    slide_numbers=True,
    tooltips=True,
    numbering="flat",              # "flat" | "section" | False
    references=None,               # {"key": "Text"} or {"key": ("Text", "https://...")}
    auto_references=True,
    math=True,                     # on-demand KaTeX for inline $...$ in bullets/text/titles/notes/tables/flows/plots & s.addEquation(...)
)
```
- **Deck structure**:
  - `deck.addTitleSlide(title=None, subtitle=None, *, meta=None, notes=None, theme=None)`
  - `deck.addTocSlide(title="Outline", *, columns=None, show_subsections=True, current_section=False, card=False)` (`columns=None` uses 1 centered column for `<= 7` entries and 2 columns for `8+`)
  - `deck.addSection(title, subtitle=None, *, divider=False, label=None)` / `deck.addSubsection(title, *, label=None)`
  - `s = deck.addSlide(title=None, *, subtitle=None, rows=1, cols=1, width_ratios=None, height_ratios=None, canvas=None, notes=None, caption=None, label=None, theme=None)` — pass `canvas=existing_plot_or_flow` to wrap a prebuilt figure in one call, or `theme="midnight"` to override theme per slide.
  - `deck.addReference(key, text, *, url=None)` / `deck.addReferences({...})` / `deck.addReferencesSlide("References")`
  - `deck.save("deck.html", compress=True)` (standalone HTML viewer) · `deck.export("deck.pdf")` (multi-page vector PDF via Inkscape 1.2+, or pass `backend="playwright"` for KaTeX-rendered PDF / per-slide PNGs / standalone KaTeX SVGs via optional `svgflow[playwright]`).
- **`Slide` grid-cell helpers** (zero-based `row, col, rowspan=1, colspan=1`):
  - `s.addBullets(items, row=0, col=0, rowspan=1, colspan=1, *, title=None, auto_fit=True, card=False)` — use `("Parent bullet:", ["sub 1", "sub 2"])` 2-tuples for nested bullets.
  - `s.addTextBox(text, row=0, col=0, rowspan=1, colspan=1, *, title=None, align="left", valign="top", auto_fit=True, card=False)` — great for centered KPI callout cards (`align="center", valign="center", card=True`).
  - `s.addTable(data, row=0, col=0, rowspan=1, colspan=1, *, caption=None, label=None, lines="booktabs", formats=None, bold_rows=None, fit_width="auto", card=False)`
  - `s.subplot(row=0, col=0, rowspan=1, colspan=1, *, x_range="auto", y_range="auto", xscale="linear", yscale="linear", caption=None, label=None) -> Plot`
  - `s.subflow(row=0, col=0, rowspan=1, colspan=1, *, style=None, caption=None, label=None) -> Flow` (use `flow.addRow([...])` / `flow.addColumn([...])` / `flow.addGrid([...])` for zero-coordinate diagrams!)
  - `s.addImageBox(source, row=0, col=0, rowspan=1, colspan=1, *, title=None, caption=None, label=None, fit="contain", card=False)`
  - `s.addEquation(tex, row=0, col=0, rowspan=1, colspan=1, *, title=None, caption=None, label=None, numbered=None, card=False)` — zero-dependency offline KaTeX display equation(s) (no `pdflatex`/Inkscape needed!).
  - `s.addLaTeXBox(tex, row=0, col=0, rowspan=1, colspan=1, *, title=None, caption=None, label=None, card=False, backend="latex")` (`backend="latex"` compiles vector SVG via `pdflatex` + Inkscape for Inkscape PDF export; `backend="katex"` uses bundled KaTeX)
  - `s.placeCanvas(canvas, row=0, col=0, rowspan=1, colspan=1, *, fit=True, caption=None, label=None)` · `s.addNotes(notes)`

### Canonical End-to-End Presentation Template
```python
from svgflow import Presentation

deck = Presentation("Inventory Policy Review", subtitle="Q4 Modeling & Benchmarks", theme="ocean")
deck.addReference("croston1972", "Croston (1972). Forecasting and stock control for intermittent demands.")

deck.addTitleSlide(meta="Research Science · Dec 2026", notes="Welcome & executive framing.")
deck.addTocSlide("Outline")

deck.addSection("Pipeline & Frontier")
s1 = deck.addSlide(
    "Pipeline & Safety-Stock Frontier",
    subtitle="Exact lead-time convolution outperforms Gaussian baselines",
    rows=2, cols=2, width_ratios=[1.0, 1.35],
    notes=["Compare the curve gap above 95% fill rate.", "Press L to activate laser pointer."],
)
s1.addBullets(
    [
        "Replaces normal tail approximation {cite:croston1972}",
        ("Key results ({ref:fig:frontier}):", ["18% lower safety stock at 98% fill", "235K USD annual savings ({ref:tbl:roi})"]),
        "Runs nightly in one batch pipeline ({ref:fig:pipe})",
    ],
    row=0, col=0, rowspan=2, title="Highlights", card=True,
)
flow = s1.subflow(0, 1, caption="Nightly replenishment pipeline", label="fig:pipe")
flow.addRow(["Ingest ERP", "Convolve PMF", "Optimize (s, S)", "Publish"], pad=16)

ax = s1.subplot(1, 1, x_range=(90, 99.5), y_range=(0, 100), caption="Safety-stock frontier", label="fig:frontier")
ax.easyAxes(directed=False, grid=True, ticks_per_unit=0.02)
ax.addPlot([90, 95, 98, 99], [22, 38, 58, 79], thickness=2.5, label="Exact PMF")
ax.addPlot([90, 95, 98, 99], [24, 46, 74, 96], thickness=2.5, dashed=True, label="Gaussian")
ax.addAxisLabels("Target Fill Rate (%)", "Safety Stock (units)")
ax.addLegend(anchor="NW")

deck.addSection("Regional Impact")
s2 = deck.addSlide("Regional Savings Summary", rows=1, cols=2, width_ratios=[1.5, 1.0])
s2.addTable(
    {"Region": ["North", "Coastal", "Total"], "Fill Rate": [0.982, 0.971, 0.977], "Savings": [140000, 95000, 235000]},
    row=0, col=0, lines="booktabs", formats={"Fill Rate": "{:.1%}", "Savings": "${:,.0f}"},
    bold_rows=[-1], caption="Annualized holding-cost reduction.", label="tbl:roi",
)
s2.addTextBox(
    "$235K\nAnnualized holding-cost savings across 1,015 SKUs.",
    row=0, col=1, title="Net Impact", card=True, align="center", valign="center",
)

deck.save("policy_review_deck.html")
```

---

## 6. Verification Checklist

Always execute the generator script and verify:
1. **Zero `UserWarning`s**: `Plot` automatically sizes margins from font metrics, auto-rotates overlapping x-ticks (`rotation="auto"`), wraps over-wide titles/axis labels, and expands canvas bounds if post-data ticks/labels/colorbars exceed edges. Warnings only fire if manual `origin=(...)` / `margins=(...)` clip elements or if a canvas is tiny (e.g. `40x40`).
2. **No unresolved `{ref:...}` / `{cite:...}` tokens**: confirm every `{ref:label}` matches a registered `label="..."` on a section, figure, or table.
3. **Non-empty output**: confirm the `.html` or `.svg` file exists and is non-empty.
