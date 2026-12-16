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

> **Do NOT read `site-packages/svgflow/*.py` source files to learn the API.** Those files contain thousands of lines of low-level SVG/JS/CSS runtime code. Everything needed for `HtmlReport`, `DataFramePlots`, and tables is below. Read additional references **only when needed**:
> - Custom `Plot` series (`addBoxPlot`, `addGantt`, `addHeatmap`, `addBubblePlot`, `addFillBetween`, `addErrorBars`), `Figure` subplot grids, fonts & PNG/PDF/LaTeX export → [references/plots-and-figures.md](./references/plots-and-figures.md)
> - `Flow` diagrams (`addRow`, `addColumn`, `addGrid`, `addElbowEdge`, node shapes) & `Presentation` / `Slide` decks → [references/flows-and-presentations.md](./references/flows-and-presentations.md)

---

## 1. The 7 Non-Negotiable Rules (Avoid Matplotlib Traps)

1. **`(height, width)` dimension order**: `Canvas(height, width)`, `Plot(height, width, ...)`, `Figure(height, width, rows=..., cols=...)`, `Flow(height, width, ...)`, and `Slide(height, width, ...)` **all take `height` first, `width` second** (e.g. `Plot(380, 680)` for a wide chart). *Exception*: `DataFramePlots(..., width=640, height=400)` takes keyword-only `width` and `height`.
2. **Naming**: methods use `camelCase` (`addPlot`, `addBarPlot`, `addSection`, `addSubsection`, `addTable`, `addFigure`, `easyAxes`, `toHtml`, `toSvg`); keyword options use `snake_case` (`x_range`, `y_range`, `bar_width`, `y_start`, `extra_margins`).
3. **Raw `Plot` does NOT autoscale**: `Plot` defaults to `x_range=(0, 1), y_range=(0, 1)`. Always compute explicit ranges with ~5% headroom—or call `from svgflow.dataframe_plots import nice_axis` (`ylo, yhi, yticks = nice_axis(lo, hi, target=6)`). By contrast, `DataFramePlots` **does** autoscale automatically.
4. **Strict drawing order on `Plot`**:
   1. `addHeatmap(..., colorbar=True)` / `addBubblePlot(..., colorbar=True)` first if using a colorbar (reserves right margin).
   2. Axes & ticks: `p.easyAxes(directed=False, grid=True, ticks_per_unit=0.018)` **or** `p.addAxes()` + `p.addTicksX([(x, lbl), ...])` + `p.addTicksY([(y, lbl), ...])`.
   3. Data layers (back-to-front): `addFillBetween` → `addPlot` / `addBarPlot` / `addScatterPlot` / `addBoxPlot` / `addGantt` → `addErrorBars` → `addHLine` / `addVLine`.
   4. `p.addAxisLabels(xlabel, ylabel)` — **must** be called *after* ticks so labels clear the measured tick widths.
   5. `p.addTitle(title)`.
   6. `p.addLegend()` — **must** be called *last* so collision-avoiding `anchor="auto"` sees every plotted obstacle and renders on top.
5. **Canvas pixels vs data units**: `x`, `y`, `_y`, and tick positions are in **data coordinates**, whereas `bar_width`, `bar_height`, `box_width`, `cap_size`, `corner_radius`, `size_range`, `thickness`, and `extra_margins=(left, bottom, right, top)` are in **canvas pixels**. Never pass `bar_width=0.8`—pass `20`–`48` pixels (or convert data width `dx` via `abs(p.mapToCanvas(dx, 0)[0] - p.mapToCanvas(0, 0)[0])`).
6. **Missing values & clipping**: `DataFramePlots` handles `None`/`NaN`, dates, and category strings automatically. Raw `Plot.addPlot` neither splits on `NaN`/`inf` nor clips out-of-range data—filter finite arrays before plotting on raw `Plot`.
7. **Opaque background for standalone exports**: `Canvas`/`Plot`/`Figure`/`Flow` default to transparent `background=None`. Pass `background="white"` (or a theme color) when saving `.svg`/`.png`/`.pdf` or embedding custom figures in light reports.

---

## 2. Designing High-Quality `HtmlReport` Deliverables

Avoid dumping bare uncaptioned charts. Structure analytical reports like publication documents:

- **Narrative layout (`toc="auto"`, `numbering="section"`)**: Combine `addSection` / `addSubsection`, concise synthesis prose (`addText`), formatted summary tables (`addTable`), and static or interactive figures (`addFigure`). A collapsible sticky left-sidebar TOC appears automatically whenever sections exist.
- **Cross-link everything**: Assign `label="tbl:..."` / `label="fig:..."` / `label="sec:..."` and reference them in `addText` or captions via `{ref:tbl:...}` and `{ref:fig:...}` (both backward and forward references become clickable scroll/tab-jumping links). Use `addReference(key, text, url=...)` + `{cite:key}` for numbered IEEE `[1]` citations.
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
    FontSpec, HtmlReport, Plot, PlotStyle, Presentation, Slide, SlideStyle,
    TableStyle, PALETTES, COLORMAPS, FLOW_THEMES, SLIDE_THEMES,
    register_font, text_width, wrap_text,
)
```

### `HtmlReport`
```python
report = HtmlReport(
    "Report Title",
    description=None,              # optional subtitle banner under report title
    footer="Generated with SvgFlow",
    font=None,                     # registered name, "path/to/font.ttf", or {"regular": ..., "bold": ...}
    tooltips=True,
    numbering="flat",              # "flat" | "section" (1.1, Figure 1.1, Table 1.1) | False
    toc="auto",                    # "auto" (sticky left-sidebar TOC when sections exist) | True | False
    toc_title="Contents",
    references=None,               # {"key": "Citation text"} or {"key": ("Text", "https://...")}
    auto_references=True,
)
```
- `report.addSection(title, *, level=1, label=None, numbered=None)` / `report.addSubsection(title, *, label=None)`
- `report.addText(text_or_paragraph_list)` — supports `{ref:label}` and `{cite:key1, key2}` (`\n\n` or list splits paragraphs).
- `report.addFigure(figure, *, caption=None, label=None, width=None, numbered=None)` — accepts `Plot`, `Figure`, `Flow`, `Canvas`, **`DataFramePlots`**, or raster image (path, bytes, NumPy array, PIL image).
- `report.addTable(data, *, caption=None, caption_position="top", label=None, headers=None, columns=None, align=None, decimals=2, formats=None, missing="—", sortable=True, searchable="auto", export_csv=True, max_height=None, style=None, lines=None, bold_rows=None, row_fills=None)`
  - `data`: pandas/polars DataFrame, `{col: values}` dict, list of row dicts, or 2D list (with `headers=[...]`).
  - `lines`: `"horizontal"` (default), `"booktabs"`, `"grid"`, `"outer"`, `"none"`.
  - `formats`: dict by column name/index, e.g. `{"WMAPE": "{:.1%}", "Units": "{:,.0f}"}` or callables `{"Delta": lambda v: f"{v:+.2f}"}`.
  - `align`: `"left"` | `"center"` | `"right"`, sequence per column, or `{col_name: "right"}` (numbers auto-align right by default).
- `report.addTab(plots=None, name=None, *, description=None, caption=None, label=None)` — pass `plots=DataFramePlots(...)` for a dedicated explorer tab, or `plots=None, name="Overview"` to start a narrative tab populated by subsequent `addSection`/`addText`/`addTable`/`addFigure` calls.
- `report.addReference(key, text, *, url=None)` / `report.addReferences({...})`
- `report.save("report.html", compress=True)` (single gzip-compressed HTML file; pass `compress=False` only if grepping raw SVG in tests).

### `DataFramePlots`
Works with pandas DataFrames, polars DataFrames, `{col: seq}` dicts, or `[{col: val}, ...]` row dicts (no pandas dependency required).
```python
plots = DataFramePlots(
    data,
    keys=("region", "sku"),        # str or sequence of grouping columns (menu hierarchy order; () for a single plot)
    x="week",                      # numbers, datetime.date/datetime/Timestamps, or category strings
    y=["actual", "forecast"],      # str or list[str] (one series per column)
    y_start=None,                  # kind="bar" floating/range bars: col name ("p10"), scalar (50.0), or list matching y (["lo1", "lo2"])
    size=None,                     # required col name when kind="bubble"
    size_range=(4.5, 22.0),        # bubble marker radius range in canvas px
    kind="line",                   # "line" | "scatter" | "line+markers" | "step" | "bar" | "bubble"
    dropdowns=None,                # int m <= len(keys): first m keys get menus/sliders; remaining keys tile as a grid
    sliders=False,                 # True (all numeric controlled keys become slider bars) or ["horizon", "alpha"]
    columns=None,                  # fixed grid column count when dropdowns < len(keys) (None = responsive auto-fit)
    width=640, height=400,
    theme=None,                    # PaletteName ("default", "ocean", "nord", "vibrant", "colorblind", ...) or SlideThemeName ("slate", "midnight", "carbon", "dracula")
    title=None,                    # None (auto from unshown keys), "", "{region} · {sku}", or callable(key_dict) -> str
    xlabel=None, ylabel=None,      # None = column name; "" = omit label
    colors=None,                   # explicit Sequence[Color] overriding theme palette
    thickness=2, marker_scale=0.8,
    legend="auto",                 # "auto" (collision-avoiding), "NE"/"NW"/"SE"/"SW"/"N"/"S"/"E"/"W", or None/False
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

## 5. Verification Checklist

Always execute the generator script and verify:
1. **Zero `UserWarning`s**: `svgflow` emits warnings when axis labels or arrowheads overflow margins or when a canvas is too small for automatic margins—fix immediately by enlarging `(height, width)`, passing `extra_margins=(left, bottom, right, top)`, or using `PlotStyle.scaled(12)`.
2. **No unresolved `{ref:...}` / `{cite:...}` tokens**: confirm every `{ref:label}` matches a registered `label="..."` on a section, figure, or table.
3. **Non-empty output**: confirm the `.html` or `.svg` file exists and is non-empty.
