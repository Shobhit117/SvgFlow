# SvgFlow Architecture & Developer Guide

[Documentation home](README.md)

This guide is a technical map of the `svgflow` codebase for developers and maintainers. Rather than listing every parameter of the public API (which is generated automatically under [`docs/api/`](api/canvas.md)), it explains **how the library is organized**, **what each internal component does**, and **the algorithms used under the hood**.

---

## 1. High-Level Architecture & Module Map

`svgflow` has **zero runtime dependencies beyond Python's standard library and `numpy>=1.23`**. Every layout calculation—font glyph widths, KaTeX formula boxes, contour polygons, KDE violins, Hanan-grid arrow routing, and legend placement—runs deterministically in Python *before* any browser or SVG viewer opens the output.

```
                         ┌───────────────────────────┐
                         │   _base14_metrics.py      │
                         │   text_metrics.py         │◄── Pure-Python TTF/OTF/WOFF parser & WOFF packer
                         │   katex_bundle.py         │◄── Vendored KaTeX + 18-font TeX/Markdown parser
                         └─────────────┬─────────────┘
                                       │
            ┌──────────────────────────┼──────────────────────────┐
            ▼                          ▼                          ▼
  ┌───────────────────┐     ┌────────────────────┐     ┌────────────────────┐
  │ _scientific_plots │     │ images.py          │     │ numbering.py       │
  │ _palettes.py      │     │ external_figures.py│     │ tables.py          │
  │ (marching squares,│     │ inkscape_fonts.py  │     │ (RefBook, booktabs │
  │  KDE, colormaps)  │     └─────────┬──────────┘     │  SVG & HTML tables)│
  └─────────┬─────────┘               │                └──────────┬─────────┘
            └──────────────►┌─────────▼──────────┐◄───────────────┘
                            │     canvas.py      │
                            │  Canvas (base SVG) │
                            ├────────────────────┤
                            │ plot.py / _plot_*  │
                            │ figure.py          │
                            │ flow.py / _flow_*  │
                            └─────────┬──────────┘
                     ┌────────────────┼────────────────┐
                     ▼                ▼                ▼
          ┌──────────────────┐ ┌──────────────┐ ┌─────────────────────┐
          │ _html_runtime.py │ │ slide.py     │ │ playwright_export.py│
          │ report_style.py  │ │ presentation │ │ (optional Chromium  │
          │ dataframe_plots  │ │ .py          │ │  KaTeX SVG/PNG/PDF) │
          │ html_report.py   │ └──────────────┘ └─────────────────────┘
          └──────────────────┘
```

### Repository Modules at a Glance

| Module | Role | Key Classes / Entry Points |
| --- | --- | --- |
| `svgflow/__init__.py` | Public package surface (`__all__`) | Re-exports core classes, themes, colormaps, and font helpers |
| `svgflow/_palettes.py` | Shared type aliases, palettes, colormaps, flow themes, and arrowhead geometry | `PALETTES`, `COLORMAPS`, `FLOW_THEMES`, `ARROW_SHAPES` |
| `svgflow/canvas.py` | Core vector SVG canvas engine and shared math-aware text/legend measurement helpers | `Canvas`, `font_face_css` |
| `svgflow/plot.py` & `_plot_charts.py` | 2D plotting engine, two-level auto-range/margin replay, obstacle-aware legends, and statistical/scientific series | `Plot`, `PlotStyle` |
| `svgflow/figure.py` | Multi-panel `rows x cols` grid composition, cross-subplot axis harmonization, and shared legends | `Figure` |
| `svgflow/flow.py` & `_flow_layouts.py` | Analytical node shapes, two-pass Hanan-grid Dijkstra elbow router, and zero-coordinate layouts (`addRow`, `addGrid`, `addGroup`, `addDag`, `addSwimlanes`) | `Flow`, `FlowStyle` |
| `svgflow/vpsc.py` & `_flow_vpsc.py` | Exact 1D VPSC quadratic-programming solver, and the elbow router's continuous stages (joint port placement, opposing-face straightening, corridor nudging); `_flow_legacy_router.py` keeps the old heuristic router as comments | `solve_vpsc` (module-level) |
| `svgflow/_flow_milp.py` | Optional Hybrid Path-MILP + VPSC router (`Flow(solver="milp")`, `svgflow[optimize]`) jointly optimizing discrete ports, detour corridors, and 2D label anchors via `scipy.optimize.milp` (HiGHS) | `solve_all_elbows_milp`, `MilpSolverDiagnostics` |
| `svgflow/flow_validator.py` | Solver-agnostic geometric validator and aesthetic scoreboard using exact convex signed distance functions across all 6 node shapes | `validate_flow`, `extract_flow_geometry`, `summarize_scoreboard` |
| `svgflow/_scientific_plots.py` | Pure-NumPy numerical geometry & statistics | `auto_contour_levels`, `marching_squares_bands`, `marching_squares_lines`, `gaussian_kde_1d` |
| `svgflow/text_metrics.py` | Font registry, binary SFNT (`cmap`/`hmtx`) parser, WOFF1 packer, word wrapper | `FontSpec`, `register_font`, `resolve_font`, `text_width`, `wrap_text`, `pack_sfnt_to_woff` |
| `svgflow/_base14_metrics.py` | Built-in character advance tables for PDF Base-14 fonts (`Helvetica`, `Times`, `Courier`) | `BASE14_FACES`, `base14_width` |
| `svgflow/katex_bundle.py` | Offline KaTeX JS/CSS/WOFF2 bundler, inline Markdown + currency-safe math parser, exact KaTeX box measurer, scoped SVG `<foreignObject>` upgrader | `split_math_tokens`, `format_markdown_html_segments`, `measure_katex_tex_em`, `upgrade_svg_math_text` |
| `svgflow/tables.py` | Data normalization, math-aware column sizing, vector SVG & interactive HTML table renderers | `TableStyle`, `normalize_table`, `render_svg_table`, `render_html_table` |
| `svgflow/numbering.py` | Flat & section-scoped numbering, deferred `{ref:label}` cross-references, IEEE `{cite:key}` bibliography | `RefBook`, `RefEntry`, `BibEntry`, `SectionRecord` |
| `svgflow/dataframe_plots.py` | Faceted DataFrame/dict chart builder with dropdowns, grids, sliders, and stabilized plot boxes | `DataFramePlots`, `Panel`, `nice_axis`, `datetime_ticks` |
| `svgflow/_html_runtime.py` | Shared HTML/CSS/JS runtime, gzip payload packing, and client tooltip/KaTeX/PNG helpers | `build_html_page`, `pack_text`, `svg_field` |
| `svgflow/report_style.py` & `html_report.py` | Report theme presets, print/screen CSS/JS, and multi-tab single-file HTML report compiler | `ReportStyle`, `REPORT_THEMES`, `HtmlReport` |
| `svgflow/slide.py` & `presentation.py` | `Slide` (subclass of `Figure`) & Beamer-style single-file HTML / multi-page PDF `Presentation` | `SlideStyle`, `SLIDE_THEMES`, `Slide`, `Presentation` |
| `svgflow/playwright_export.py` | Optional headless-Chromium engine (`svgflow[playwright]`) for zero-JS standalone KaTeX SVGs, high-DPI PNGs, and vector PDFs | `render_standalone_katex_svg`, `export_canvas_playwright`, `export_report_playwright`, `export_presentation_playwright` |
| `svgflow/images.py` | Header-only raster dimension sniffer & pure-Python zlib PNG encoder for NumPy/PIL arrays | `image_pixel_size`, `encode_png`, `image_data_uri` |
| `svgflow/external_figures.py` | SVG file embedding, ID collision rewriting, and `pdflatex` + Inkscape/`dvisvgm` compilation | `ExecutablePaths`, `uniquify_svg_ids`, `tex2svg`, `import_svg_from_file` |
| `svgflow/inkscape_fonts.py` | Ephemeral Fontconfig (`fonts.conf`) generator so Inkscape CLI discovers registered `.ttf`/`.otf` files | `build_fontconfig`, `inkscape_font_env` |
| `svgflow/agent_skill.py` & `__main__.py` | `python -m svgflow` CLI (`install-skill`, `skill-path`, `sync-katex`) | `install_skill`, `main` |

---

## 2. Core Architectural Invariants

Understanding six cross-cutting invariants makes the rest of the codebase straightforward to read:

1. **`(height, width)` dimension order everywhere** (except `DataFramePlots`, which takes keyword-only `width=` and `height=`). Internally, SVG coordinates remain standard `(x, y)` with `(0, 0)` at the top-left (`x` right, `y` down).
2. **Append-only SVG element buffers + replay state machines**:
   - `Canvas` stores raw SVG strings in `self.defs: list[str]` and `self.contents: list[str]`.
   - Subclasses that support automatic layout (`Plot` and `Flow`) record high-level operation records (`_plot_ops` / `_setup_calls` on `Plot`; `_elbow_records` on `Flow`) so they can re-project coordinates or re-route edges in place when later calls change axis bounds, margins, or shared-port counts.
3. **Dynamic viewBox shifting instead of destructive coordinate rewriting**:
   - When an element drawn *after* data (e.g., an upward self-loop on a `Flow` or an extra-wide rotated tick label on a `Plot`) extends into negative coordinates (`x < 0` or `y < 0`), `_left_shift_x` / `_top_shift_y` wraps the body in `<g transform="translate(dx dy)">` and expands `self.width` / `self.height`, keeping all already-emitted coordinates valid.
4. **Scoped KaTeX `<foreignObject>` upgrade vs. pure vector SVG**:
   - `Plot`, `Flow`, `Figure`, and `Canvas.addTable` always emit **100% pure vector `<text>` SVG** in `self.contents`. Calling `.toSvg()`, `.save("fig.svg")`, `.export("fig.pdf")` (Inkscape default), or `deck.export("deck.pdf")` never emits HTML `<foreignObject>`.
   - When serializing HTML inside `HtmlReport` or `Presentation` (`math=True`), `upgrade_svg_math_text()` upgrades `<text>` nodes containing `$...$` / `\(...\)` into XHTML `<foreignObject>` KaTeX blocks at the exact measured coordinates.
   - When a standalone KaTeX-rendered `.svg`, `.png`, or `.pdf` is desired without TeX Live or Inkscape, passing `katex=True` to `.toSvg(katex=True)` / `.save("fig.svg", katex=True)` or `backend="playwright"` to `.export(...)` (requires optional `svgflow[playwright]`) pre-hydrates all KaTeX spans via headless Chromium and inlines the subsetted base64 WOFF2 math CSS into a zero-JS standalone output.
5. **Zero-CDN single-file HTML payloads**:
   - Both `HtmlReport` and `Presentation` pack all tab/slide SVG strings, deduplicated `<defs>`, metadata, embedded base64 `@font-face` WOFF fonts, and on-demand KaTeX JS/CSS/WOFF2 into a single offline `.html` file. When `compress=True` (default), large JSON strings are gzipped in Python (`zlib`/`gzip`, `mtime=0` for byte-reproducibility) and decompressed in the browser via the native `DecompressionStream("gzip")` Web API.
6. **SVG ID isolation**:
   - Whenever multiple `Canvas`/`Plot`/`Flow` panels are composed into a `Figure`, `Slide`, or multi-chart HTML page, `uniquify_svg_ids()` prefixes all `id="..."`, `url(#...)`, and `xlink:href="#..."` references per panel so clip paths, markers, and colorbar gradients never collide in the same DOM.

---

## 3. Subsystem Reference & Algorithms

### 3.1 Typography & Binary Font Metrics (`text_metrics.py`, `_base14_metrics.py`, `inkscape_fonts.py`)

Because Python has no browser DOM at layout time, `text_metrics.py` measures text directly from font binaries:

* **`FontSpec` & Registry (`register_font`, `resolve_font`, `_auto_register_faces`)**:
  Maps a logical font name (or auto-hashed `.ttf`/`.otf`/`.woff` file path or `{"regular": ..., "bold": ...}` dict) to both its CSS `font-family` and up to four face variants (`regular`, `bold`, `italic`, `bold_italic`).
* **Pure-Python OpenType/TrueType Parser (`_read_sfnt_tables`, `_parse_cmap`, `_build_file_measurer`)**:
  1. Unpacks the SFNT table directory (or unwraps WOFF1 zlib-compressed tables and TTC font collections).
  2. Reads `head` (`unitsPerEm`), `hhea` (`numberOfHMetrics`), and `hmtx` (per-glyph horizontal advance widths).
  3. Parses `cmap` Unicode-to-glyph subtables (**Format 12** segmented 32-bit coverage and **Format 4** BMP `startCount`/`endCount`/`idDelta`/`idRangeOffset` arrays).
  4. Returns an LRU-cached closure computing exact kerning-free advance width `sum(adv[gid]) / unitsPerEm * font_size`. Built-in fallback fonts use Adobe AFM advance tables in `_base14_metrics.py` (`base14_width`).
* **SFNT-to-WOFF1 Binary Packer (`pack_sfnt_to_woff`, `encode_font_face_css`)**:
  Compresses raw `.ttf`/`.otf` SFNT tables individually with `zlib.compress`, computes WOFF1 4-byte padded table directory checksums, and emits `data:font/woff;base64,...` `@font-face` CSS (~45–55% smaller than raw TTF embedding). Also parses the `fvar` table (`_parse_fvar_axes`) so variable fonts emit proper `font-weight: min max` descriptors.
* **greedy & Math-Aware Word Wrapping (`wrap_text` in `text_metrics.py`, `_wrap_text_math_aware` in `canvas.py`)**:
  Splits paragraphs into tokens while treating `{cite:a,b}` brackets (`_compact_cite_tokens`) and inline `$...$` math spans as **unbreakable atomic tokens** so line breaks never slice a TeX formula or citation in half.
* **Inkscape Font Discovery (`inkscape_fonts.py`)**:
  `inkscape_font_env()` writes a temporary XDG `fonts.conf` XML pointing at the parent directories of all registered font files (inheriting the OS base `/etc/fonts/fonts.conf` when present) and injects `FONTCONFIG_FILE` into subprocess environments during `Canvas.export()` / `Presentation.export()`.

---

### 3.2 Offline KaTeX Bundling, Exact TeX Box Metrics & Scoped Upgrade (`katex_bundle.py`)

`katex_bundle.py` powers zero-CDN math across prose, tables, KPI cards, equations, `Flow` diagrams, and `Plot` charts:

* **Currency-Safe Math Tokenizer (`split_math_tokens`, `_is_valid_inline_dollar_close`)**:
  Scans text in a single pass supporting `$$...$$`, `\[...\]`, `\(...\)`, `$...$`, and escaped `\$`. To avoid turning currency prose like `"Savings ($140K to $235K)"` into broken math:
  - An opening `$` followed by digits is rejected as inline math if the closing `$` is immediately followed by an alphanumeric character (`$235K`) or if the interior span contains plain multi-word currency prose without math operators/backslashes.
  - Inline `$...$` cannot cross `\n\n` paragraph breaks.
* **Vendored KaTeX Font Metric Extraction (`_katex_metrics_tables`, `_lookup_katex_glyph`)**:
  Decompresses `svgflow/vendor/katex/katex.min.js.gz` once (LRU-cached) and extracts all **18 KaTeX font metric dictionaries** (`Main-Regular`, `Math-Italic`, `AMS-Regular`, `Caligraphic-Regular`, `Size1-Regular`..`Size4-Regular`, etc.—storing `[depth, height, italic_correction, skew, width]` per codepoint) plus all **609 TeX macro -> `(font, group, char)` symbol definitions**.
* **Recursive TeX Formula Box Measurer (`measure_katex_tex_em`, `measure_mixed_line_metrics`)**:
  Parses TeX token streams recursively in em-units and multiplies by KaTeX's `.katex { font-size: 1.21em }` scale factor to predict exact `(width_px, ascent_px, descent_px)`:
  - **Atom spacing (`_inter_atom_space_em`)**: applies Knuth's TeX math-glue table in `textstyle`/`displaystyle` (`\medmuskip = 4/18 em` around `bin` atoms like `+`/`-`, `\thickmuskip = 5/18 em` around `rel` atoms like `=`, `\mid`, `\propto`, `\le`, `\thinmuskip = 3/18 em` after `op`/`punct`, and unary conversion of `bin` -> `ord` after `open`/`rel`/`bin`).
  - **2D constructs**: stacks `\frac` / `\dfrac` / `\tfrac` / `\binom` (`max(num_w, den_w) + 0.24em`, shifting numerator ascent and denominator descent at `0.70x` script scale), `\sqrt[idx]{body}` (`surd` width + vinculum clearance), simultaneous `^` and `_` scripts (`0.70x` scale anchored to base height/depth), `\mathcal`/`\mathbb`/`\mathbf`/`\mathrm` font switches, `\left`/`\right` scaled delimiters, and `\begin{matrix}` grids.
* **Scoped SVG `<text>` -> `<foreignObject>` Upgrader (`upgrade_svg_math_text`)**:
  Called *only* by `HtmlReport` and `Presentation` when embedding an SVG into HTML. Finds `<text>` elements containing math tokens, reconstructs multi-line `<tspan>` blocks, reads `transform="translate(x y) rotate(deg)"`, `text-anchor` (`start`/`middle`/`end`), `dominant-baseline` (`hanging`/`middle`/`auto`), `data-sf-rh` (legend row height), and `paint-order="stroke"` halos (`_halo_css_for_color` -> 8-direction CSS `text-shadow`), and replaces the `<text>` with a positioned `<foreignObject class="sf-fo-math">` containing `<span class="sf-math" data-sf-tex="...">` hydrated client-side by `katex.render()`.

---

### 3.3 Base Vector Primitives (`Canvas` in `canvas.py`, `_palettes.py`)

`Canvas` (`canvas.py`) is the base class for `Plot`, `Figure`, and `Flow`:

* **Bezier Spline Interpolation (`_fitBezierCurve`, `addCurve`)**:
  Solves the $C^2$-continuous natural (or periodic closed) cubic B-spline tridiagonal linear system (`1-4-1` matrix via NumPy) through user control points to compute cubic Bezier handles `(c1[i], c2[i])` for smooth curves.
* **Exact Arrowhead Trimming (`_deCasteljau`, `_trimBezier`, `_arrowMetrics`, `_emitStroke`)**:
  If a stroke ends directly at an arrowhead's tip `(x2, y2)`, thick stroke caps poke through the sharp tip of the triangle. `_trimBezier` subdivides line segments, quadratic Beziers, or cubic Beziers via **de Casteljau subdivision** to back the stroke endpoint off by `line_back` while orienting the `<use xlink:href="#arrow_...">` marker along the terminal tangent (`_tangentAngle`). Supports `"triangle"`, `"stealth"`, `"open"`, and `"circle"` heads.
* **Colormaps & Gradients (`_resolve_colormap`, `_sample_colormap`, `defineLinearGradient`, `defineRadialGradient`)**:
  Interpolates piecewise-linear RGB stops across 16 built-in palettes (`viridis`, `plasma`, `inferno`, `magma`, `cividis`, `coolwarm`, `rdbu`, etc.) or custom hex lists, and registers reusable `<linearGradient>` / `<radialGradient>` definitions in `self.defs`.

---

### 3.4 2D Plotting & Two-Level Auto-Layout Engine (`plot.py`, `_plot_charts.py`, `_scientific_plots.py`)

`Plot` (`plot.py` and `_plot_charts.py`) maps data coordinates `[self._x, self.x_] x [self._y, self.y_]` onto the canvas plot box `[O_x, width - m_x] x [m_y, O_y]` (remembering `m_y` is the top y-coordinate and `O_y` is the bottom y-coordinate in SVG).

#### A. The Two-Level Replay Architecture
Users can write clean declarative code (`p = Plot(360, 600); p.easyAxes(); p.addPlot(x, y); p.addAxisLabels(...); p.addLegend()`) without specifying `x_range`, `y_range`, `origin`, `margins`, or `bar_width` upfront because `Plot` runs two coordinated adjustment loops:

1. **Data-Range & Bar-Pitch Replay (`_beginPlotOp`, `_computeCurrentAutoRanges`, `_replayPlotOps`)**:
   - Every top-level `Plot` method passes its data `x_bounds=(lo, hi, exact)` and `y_bounds=(lo, hi, include_zero, exact)` (plus `auto_bar_xs` for `"auto"` bars) into `_beginPlotOp` and records `(name, args, kwargs, state)` in `self._plot_ops`.
   - `_computeCurrentAutoRanges()` aggregates all recorded bounds:
     - If any `exact=True` bound (such as `bar_pad=True` on bars/candlesticks/violins, heatmaps/contours, Gantt timelines, or explicit user `addTicksX`/`addTicksY`) brackets the full data span, the exact range is preserved without rounding.
     - Otherwise, linear axes snap via **`_resolveNiceAutoSpan`** (scoring `{1, 2, 2.5, 5} * 10^k` steps to produce `4..6` intervals while penalizing unused trailing span waste `3.6 * waste`), and log axes snap via **`_resolveNiceLogAutoSpan`** to clean `base^k` powers.
   - Whenever `_x, x_, _y, y_` or pooled grouped-bar spacing (`_poolMinDx`) changes—or when explicit `addTicksX`/`addTicksY` supersedes an earlier `easyAxes` tick pass (`_opsHaveCustomTicks`)—`_replayPlotOps()` clears `self.contents` and replays `self._plot_ops` cleanly under the new ranges.
2. **Margin & Canvas-Bounds Expansion (`_autoMargins`, `_requestOrExpandLayout`, `_ensureCanvasBounds`)**:
   - When `origin="auto"` / `margins="auto"` (default), `_autoMargins()` computes initial `(left, bottom, right, top)` margins from endpoint tick widths and `PlotStyle` font metrics.
   - As `addTicksX`, `addTicksY`, `addAxisLabels`, `addTitle`, and colorbars measure their actual rendered boxes (including KaTeX fractions via `_blockSize` and automatic overlap-free x-tick rotation `_resolveTickRotationX` testing `0°, -30°, -45°, -60°, -90°`), `_requestOrExpandLayout()` either shifts `O_x, O_y, m_x, m_y` (if no data series have been drawn yet, replaying `_setup_calls`) or expands/shifts the outer canvas bounds via `_ensureCanvasBounds()` so post-data annotations never clip.

#### B. Scientific & Financial Plot Algorithms (`_scientific_plots.py` & `Plot`)
* **Logarithmic Axes (`xscale="log"`, `yscale="log"`)**:
  `mapToCanvas` maps `alpha = (log(x) - log(_x)) / (log(x_) - log(_x))`. `_niceLogTicks` places major ticks at integer powers `base^k` (formatted with Unicode superscripts like `10⁻³` or plain numbers near `1`) plus unlabeled minor sub-grid notches at `2..base-1` multiples when decade density permits. `addErrorBars` clamps lower error whiskers safely above `0`, and `addHistogram` switches to geometric (`np.geomspace`) bins automatically.
* **2D Filled & Line Contours (`addContour`, `marching_squares_bands`, `marching_squares_lines`)**:
  - *Filled iso-bands (`filled=True`)*: For each threshold band `[lo, hi]` across grid cells `(ny-1) x (nx-1)`:
    1. **Horizontal run-length merging**: Contiguous cells in a row whose 4 corners all lie inside `[lo, hi]` are merged into a single `<polygon>` rectangle, shrinking SVG output size dramatically on smooth fields.
    2. **Saddle-free boundary clipping**: Boundary cells are split into a **4-triangle bilinear center fan** around `(xc, yc, 0.25*(z00+z10+z11+z01))`, and each 3D triangle is clipped against the two half-spaces `z >= lo` and `z <= hi` via **Sutherland-Hodgman polygon clipping** (`_clip_poly_halfspace`). Because adjacent cells share exact linear edge interpolants and saddle cells share the bilinear center vertex, bands are 100% watertight with zero topological ambiguity.
  - *Iso-lines (`filled=False`)*: `marching_squares_lines` extracts cell level-set segments, stitches shared endpoints into continuous polylines via spatial-bucket hashing (`_chain_segments`), and optionally places rotated `inline_labels=True` with halo masks along long contour arcs.
* **1D Gaussian KDE, Violins & Histograms (`gaussian_kde_1d`, `addViolinPlot`, `addHistogram`, `addEcdf`)**:
  - `gaussian_kde_1d` computes Scott (`n^(-1/5)`) or Silverman bandwidth scaled by `min(std, IQR / 1.349)` and evaluates the Gaussian kernel sum vectorized over an evaluation grid.
  - `addViolinPlot` normalizes peak density to half-width `0.5 * violin_width`, supports `"both"`, `"right"`, or `"left"` half-violins, overlays a miniature Tukey IQR box + median dot + mean diamond, and draws deterministic pseudo-random raincloud scatter points (`show_points=True`) on the opposite side.
* **Candlesticks (`addCandlestick`)**:
  Computes `bar_pad=True` exact x-bounds (preventing trailing empty x-axis space), draws high-low wicks centered on each x, and renders up/down (and optional `hollow_up=True`) OHLC bodies with auto-formatted OHLC tooltips.

#### C. Obstacle-Aware Legend Placement (`Plot.addLegend`, `_measure_legend_entries`)
* Every plotted line segment, scatter marker, bar, fill polygon, heatmap, contour, and text callout registers its canvas geometry in `self._legend_obstacles` (`("rect", ...)`, `("circle", ...)`, `("seg", ...)`).
* `_measure_legend_entries` measures each legend row individually using `measure_mixed_line_metrics` so tall multi-story KaTeX entries (`\sqrt{\frac{...}{...}}`) receive larger per-row heights (`row_heights[i]`) than single-line entries, and `_layout_legend_columns` packs multi-column layouts using exact column max-widths and row max-heights.
* When `anchor="auto"`, `addLegend` evaluates the 8 compass anchors (`NE`, `NW`, `SE`, `SW`, `N`, `S`, `E`, `W`) plus a coarse interior candidate grid, computing exact segment-box / circle-box / rect-box intersection penalties and preferring clean corners (`NE`, `NW`, `SE`, `SW`) on ties.
* When `anchor="right" | "bottom" | "top"`, `addLegend` places the legend outside the plot box and expands `self.width` or `self.height` automatically.

---

### 3.5 Multi-Panel Grids & Axis Harmonization (`Figure` in `figure.py`)

`Figure` (`figure.py`) composes `rows x cols` cells containing `Plot` (`subplot`), `Flow` (`subflow`), `Canvas` (`subcanvas` / `placeCanvas`), or vector tables:

* **Grid Partitioning (`_initGrid`, `_claimCellsWithCaption`)**:
  Distributes `(width - 2*pad_x - (cols-1)*wspace)` proportionally to `width_ratios` (and height to `height_ratios`, reserving header height for `Figure(..., title=...)` and per-panel top/bottom bands for `caption=...`).
* **Cross-Subplot Plot-Box Alignment (`_harmonizePlotMargins`)**:
  When `align_axes=True` (default), before rendering (or before `mapToFigure` queries coordinates), `Figure` inspects all child `Plot` instances:
  - Within each **column**, it computes `max(O_x)` and `max(m_x)` so left y-axes and right plot edges align vertically even if the top subplot has y-ticks `0..1` and the bottom subplot has `$0..$250,000`.
  - Within each **row**, it computes `max(m_y)` and `max(height - O_y)` so top and bottom plot borders align horizontally even if one subplot has a 2-line title or rotated x-ticks.
  - Each child `Plot` stores `_harmonized_min` and replays its ops once at the synchronized margins.
* **Shared Figure-Level Legend (`Figure.addLegend`)**:
  Collects and deduplicates `legend_items` across all child `Plot` subplots (remapping `data-sf-s` series IDs by label so clicking one legend item in HTML toggles that series across *every* subplot simultaneously!) and expands the `Figure` width (`anchor="right"`) or height (`anchor="bottom"` / `"top"`).

---

### 3.6 Routed Flow Diagrams (`flow.py`, `_flow_layouts.py`)

`Flow` (`flow.py` and `_flow_layouts.py`) combines analytical shape geometry, automatic row/column/grid/swimlane/Sugiyama-DAG sizing, and a two-pass obstacle-avoiding orthogonal edge router. (For an interactive visual walkthrough with Hanan-grid overlays and complexity benchmarks, run `python docs/examples/flow_routing_report.py`.)

#### A. Node Geometry & Balanced Auto-Wrapping
* **Balanced Text Wrapping (`_wrapNodeLabel`, `_nodeTextBox`)**:
  Rather than wrapping greedily at a wide threshold (which leaves `"Long first line / orphan"`), `_wrapNodeLabel` tests candidate widths downward from `auto_max_w` to find the **narrowest width that does not increase the line count**, equalizing line lengths and keeping auto-sized boxes compact.
* **Closed-Form Boundary Intersections (`_getIntersectionWithContainer`)**:
  Every node's `(x, y)` is its center. Given any ray angle `theta`, `Flow` computes exact perimeter intersections for all 6 shapes: `circle`, rounded `rectangle` (straight sides + 4 corner circle arcs of radius `rx`), `stadium` (pill with `rx = min(w, h)/2`), `diamond` (`L1` norm ball `|dx|/(w/2) + |dy|/(h/2) = 1`), `ellipse` (`r = a*b / hypot(b*cos, a*sin)`), and `parallelogram` (ray-segment intersection across the 4 polygon edges).
* **Zero-Coordinate Layouts (`addRow`, `addColumn`, `addGrid`)**:
  - `_unifyAutoShapes` unifies widths/heights across auto-sized `rectangle`/`stadium` nodes for visual rhythm without bloating `circle`, `diamond`, or `parallelogram` specialty nodes.
  - `_distributeExtents` places nodes across the available span via a **water-filling gap algorithm**: all inter-node gaps stay strictly equal unless a specific edge carries a wide `edge_labels[i]` whose measured text width requires pinning that gap wider.

#### B. Curved & Bidirectional Edges (`addEdge`, `addSelfEdge`)
* **Automatic Bidirectional Lens Separation (`_pair_edge_curvatures`)**:
  Because perpendicular chord normals (`Canvas._perpUnit`) are invariant under endpoint reversal, `Flow.addEdge` tracks active curvatures per unordered pair `{u, v}`. Adding a second edge between `{u, v}` with a colliding curvature automatically flips `-curvature` (or offsets parallel `curvature=0` pairs to `±36 px`) into a symmetric lens.
* **Collision-Aware Curved & Straight Labels**:
  Evaluates candidate Bezier/line `t`-parameters (`0.5, 0.30, 0.70, 0.22, 0.78`) and outward/inward normal sides against all node bounding boxes, static segments, and prior `_static_label_boxes`.

#### C. Two-Pass Orthogonal Elbow Router (`addElbowEdge`)
Every `addElbowEdge` call appends a record to `self._elbow_records` and runs a **two-pass global layout** so newly added edges automatically spread shared ports and re-place earlier labels if a new arrow crosses an old label spot:

1. **Port Pair Selection (`_chooseElbowPorts`)**:
   Starts from dominant-axis facing ports (`_autoPorts`). If the direct orthogonal route hits an intervening node, crosses prior trunks, overfills a face (`_faceOverflow`: more endpoints than the corner-safe wall can hold at 10.5 px spacing), or squeezes a backward feedback edge into a tight same-row gap, it evaluates candidate `(from_port, to_port)` pairs over `N/S/E/W` and picks the lowest-cost pair (`1e6 * hits_node + 800 * hits_prior + 180 * crossings + 55 * shared_faces + 45 * bends + 0.35 * path_len + 420 * face_overflow`).
2. **Topological Port Ordering (`_computePortSlots`, `_portPointWithSlot`)**:
   Groups all auto-routed endpoints sharing `(node_id, port)` and sorts them by the neighbor's transverse coordinate (`oy - hy` on `E/W`, `ox - hx` on `N/S`)—inverting to `1 / delta` for same-side U-turns (`from_port == to_port`) so **shorter feedback loops nest cleanly inside longer outer loops without crossing**. `_portPointWithSlot` supplies each slot's *preferred* (evenly spread) position; the final position comes from step 3.
3. **VPSC Port Placement & Straightening (`_flow_vpsc._solve_port_attachments`)**:
   Every endpoint's transverse coordinate is a variable in one VPSC quadratic program (`svgflow/vpsc.py`): bounded to the corner-safe wall (`_portWallRange`), kept `>= 10.5 px` from its neighbours on the same face, and pulled toward its preferred position by a spring of stiffness `1 / half_wall**2` (lone endpoints want their face center; spread slots on shared faces are 1000x softer). Edges between opposing faces (`E<->W`, `S<->N`) whose walls overlap share a single variable, so they come out as **exactly straight 2-point arrows**; if the coupled system is infeasible or a straight chord is blocked, the narrowest candidate is released and the problem re-solved. (`_flow_vpsc.straight_chord` is the closed-form single-edge version used by the port chooser.)
4. **Hanan-Grid Dijkstra Obstacle Routing (`_routeOrthogonal`, `_routeWithObstacles`)**:
   - First tries the closed-form Z-, L-, or U-polyline (`_routeOrthogonal`, using a clean midpoint turn whenever forward gap `>= 10 px`).
   - If blocked by any intervening node or collinear prior trunk (`_collinearOverlapLen`), constructs a dynamic **Hanan orthogonal grid** whose X and Y lines combine stub endpoints (extended past outer node AABBs via `_clear_stub_pt` so recessed diamond/ellipse ports never trap the search), padded obstacle bounding edges, midpoints of open gaps, and `±chan_step` parallel offsets around prior segments.
   - Runs **Dijkstra shortest-path search** over `(ix, iy, direction)` states (`direction in {horiz, vert}`) with Manhattan step cost, `+60` per 90° bend, and `+4500` penalty for collinear trunk overlap, then removes collinear intermediate vertices (`_simplifyPath`) and emits quadratic rounded corners (`_roundedPathData`).
5. **VPSC Corridor Nudging (`_flow_vpsc._nudge_corridors`)**:
   Interior (non-port) segments of every route become variables in one X and one Y VPSC problem: parallel segments whose extents overlap must be `>= max(10, 0.7 * chan_step)` apart, bounded by node clearance and by their neighbouring bends (so legs never flip). The previous heuristic router is preserved, commented out, in `svgflow/_flow_legacy_router.py`.
6. **Global Collision-Minimizing Label Placement (Pass 2 — `_selectBestElbowLabel`)**:
   After *all* elbow polylines are finalized, Pass 2 scores candidate segments, `t`-fractions, open inter-column gap pockets along tight inter-row corridors, 2-line balanced label wrapping (`_compactEdgeLabelForSpan`), outward loop side preferences, and lifted/dropped clearance slots against every node box, every routed segment across the entire diagram, and all earlier label boxes.

---

### 3.7 Vector SVG & Interactive HTML Tables (`tables.py`)

* **`normalize_table`**: Uniformly ingests pandas/polars DataFrames (via duck-typed `.columns` / `.to_dict` without importing pandas), `{col: values}` dicts, lists of row dicts, or 2D sequences into a `NormalizedTable` with per-column numeric detection, right-alignment defaults for numbers, missing-value substitution (`"—"`), and custom format strings/callables.
* **`_compute_column_widths`**: Measures header and cell widths (using `measure_mixed_line_metrics` when `$...$` math is present), computes both natural single-line width and minimum multi-line wrapped word width per column, and distributes or compresses horizontal space according to `fit_width="auto" | True | False`.
* **Dual Renderers**:
  - `render_svg_table`: Draws pure vector `<line>`, `<rect>`, and `<text>` rules (`"booktabs"`, `"horizontal"`, `"grid"`, `"outer"`, `"none"`) onto any `Canvas`, `Figure`, or `Slide` (auto-scaling down on slides when `auto_fit=True`).
  - `render_html_table`: Emits semantic `<table>` HTML for `HtmlReport` with sticky opaque `<thead>` scrolling (`max_height=...`), `data-sort-val` numeric sort attributes, live filter hooks (`15+` rows), and a zero-dead-space floating hover `Copy` / `CSV` pill.

---

### 3.8 Numbering, Cross-References & IEEE Citations (`numbering.py`)

`RefBook` is shared by `Figure`, `HtmlReport`, and `Presentation` so numbering and linking work identically everywhere:

* **Numbering modes (`"flat"`, `"section"`, `False`)**: Tracks hierarchical section counters (`1`, `1.1`, `1.2`, `2`) and allocates sequential or section-reset figure (`Figure 1.1`), table (`Table 1.1`), and equation (`(1.1)`) numbers.
* **Two-Phase Forward/Backward `{ref:label}` Resolution**:
  Authors can reference `{ref:fig:results}` in an Executive Summary *before* `addFigure(..., label="fig:results")` is called. `RefBook` leaves `{ref:...}` tokens intact during construction and resolves them at final `.toHtml()` / `.toSvg()` render time into clickable `<a href="#..." data-sf-tab="...">` links (in HTML reports) or `data-sf-goto-slide="..."` jump targets (in presentations).
* **Appearance-Ordered `{cite:key}` Citations**:
  `assign_citation_numbers()` scans the finished document in reading order so the first cited key becomes `[1]`, the second `[2]`, etc., generating hover preview tooltips (`BibEntry.tooltip_text`) and populating the `References` section, tab, or slide automatically.

---

### 3.9 Faceted Interactive Explorers (`DataFramePlots` in `dataframe_plots.py`)

`DataFramePlots` turns tabular data into interactive faceted charts controlled by dropdown menus, sliders, and multi-column grids:

* **Zero-Pandas Column Ingestion (`_table_columns`) & Axis Inference (`_xKind`)**:
  Classifies `x` into `"number"`, `"datetime"` (converting `datetime`/`date`/pandas `Timestamp`/ISO strings to epoch seconds and generating adaptive year/month/day/hour ticks via `datetime_ticks`), or `"category"`.
* **Wide & Tidy Long-Form Series (`_SeriesSpec`)**:
  Supports wide `y=["actual", "forecast"]` as well as tidy long-form `y="fill_rate", hue="policy", style="family"` (where each series can have distinct `x` points, e.g. Pareto frontiers). Assigns a global color/dash/marker map across the entire dataset upfront so `"Policy A"` keeps the exact same color even in facet panels where other policies are absent.
* **Two-Pass Plot-Box Stabilization (`panels`)**:
  When `sharey=False`, different dropdown/slider panels can have wildly different tick widths (`0.8` vs `250,000`). `DataFramePlots` renders panels and then **unifies `(O_x, O_y, m_x, m_y, width, height)` across the panel group** so axes never jump or resize when the user drags a parameter slider!

---

### 3.10 Single-File Interactive HTML Reports (`html_report.py`, `report_style.py`, `_html_runtime.py`)

`HtmlReport` compiles narrative prose, KPI cards, equations, sortable tables, static SVG/raster figures, and interactive `DataFramePlots` explorers into a single standalone `.html` file:

* **Tab & Block Model (`_ReportTab`)**:
  Each tab is either a `doc` tab (an ordered list of `section`, `text`, `kpis`, `equation`, `table`, `figure`, and inline `df_plots` blocks) or a dedicated top-level `DataFramePlots` explorer tab.
* **Responsive Shell & Figure Sizing**:
  - `max_width="auto"` inspects the widest figure/grid/table across all tabs to pick an optimal centered container width (`--sf-max-w`), keeping narrative paragraphs full-width inside the content column while sticky left-sidebar TOC navigation (`toc="auto"`) collapses cleanly on narrow viewports.
  - Figures render at crisp `1:1` native pixel dimensions by default (`calc(var(--sf-w) + 18px)`), or stretch across `100%` of the content box when `full_width=True` / `width="full"` (or `HtmlReport(..., figure_width="full")`) is set.
* **Payload Compression & Deduplication (`svg_field`, `pack_text`, `build_html_page`)**:
  - `svg_field` extracts repeated `<defs>` blocks across dozens of `DataFramePlots` facet SVGs into a shared `defsTable` dictionary so arrow/gradient definitions are stored only once.
  - `upgrade_svg_math_text` upgrades inline math inside embedded `Plot` and `Flow` SVGs to KaTeX `<foreignObject>` containers and records TeX expressions in `tex_sink` so KaTeX JS/CSS/WOFF2 is bundled **if and only if** math actually appears anywhere in the report.
  - `pack_text` gzip-compresses and base64-encodes the JSON payload into `<script id="sf-data" type="application/octet-stream">`.
* **Embedded Client Runtime (Vanilla JS in `html_report.py`)**:
  Decompresses `#sf-data` via `DecompressionStream("gzip")`, mounts tabs/dropdowns/sliders, runs `katex.render()` on `[data-sf-tex]`, wires `IntersectionObserver` scroll-spy for the sticky TOC, handles cross-tab `{ref:...}`/`{cite:...}` smooth-scrolling, drives hover tooltips (`[data-sf-tip]`) and interactive legend click-to-toggle / double-click-to-solo (`[data-sf-leg]` <-> `[data-sf-s]`), and implements **Download SVG / Download PNG / Copy PNG** (`embedFontsInSvg` hydrates KaTeX DOM nodes and inlines `@font-face` rules before `XMLSerializer` + offscreen `<canvas>` rasterization).

---

### 3.11 HTML & PDF Slide Presentations (`slide.py`, `presentation.py`)

* **`Slide` (subclass of `Figure`)**:
  Inherits `Figure`'s `rows x cols` grid, `subplot`, `subflow`, and `placeCanvas`, adding presentation typography (`SlideStyle` & 26 light/dark `SLIDE_THEMES`, mirrored in `HtmlReport`'s `ReportStyle` / `REPORT_THEMES`), header/footer chrome, and rich cell helpers:
  - **Iterative Text Auto-Fitting (`addBullets`, `addTextBox`)**: Wraps bullets/paragraphs at the theme's nominal font size and steps downward (`0.5 px` increments down to `13 px`) until total wrapped height fits inside the cell box without overflow.
  - **Sibling Card Harmonization (`_harmonizeTextCards`)**: Before `_renderParts` emits card text, scans `card=True` cells sharing the same grid row, aligning content top-y below the tallest wrapped card heading in that row and harmonizing body font sizes across sibling cards.
  - **Uniform Row Subplot Scaling (`_reflowSlideGrid`)**: Unlike a standalone `Figure` (which can grow taller than its initial height), a `Slide` has a fixed `1280x720` stage. If a subplot expanded slightly to fit rotated x-ticks, `_reflowSlideGrid` scales sibling subplots in that row by a uniform factor `s <= 1.0` so plot boxes stay aligned and fit above the slide footer.
* **`Presentation`**:
  - Manages sections, deferred Beamer-style `addTocSlide` (`_TocSlideSpec`, auto-choosing 1 centered column for `<= 7` entries or 2 balanced columns for `8+`, populated *after* all sections are known) and auto-appended `References` slides (`_BibSlideSpec`).
  - **HTML Stage & Detached Presenter Console**: Emits a single-file offline HTML viewer with keyboard/touch navigation, overview grid (`G`), click-to-zoom (`Z`), laser pointer (`L`), and a **Presenter Console (`P`)** opened in a second browser window synchronized over `BroadcastChannel` (displaying private speaker notes, elapsed/clock timers, and next-slide preview).
  - **Vector PDF Export (`toMultipageSvg`, `export`)**: Assembles Inkscape `<inkscape:page>` multi-page pure-vector SVG (`math` stays pure `<text>` or `pdflatex` paths) and invokes Inkscape 1.2+ to export a multi-page vector `.pdf`.

---

### 3.12 Raster Images, External Toolchains & CLI (`images.py`, `external_figures.py`, `agent_skill.py`, `__main__.py`)

* **`images.py`**:
  - `image_pixel_size`: Parses binary file headers (PNG `IHDR`, GIF `LSD`, BMP `DIB`, WebP `VP8 `/`VP8L`/`VP8X`, and JPEG `SOF0`..`SOF15` marker scanning) in ~60 lines of `struct.unpack` to read `(width, height)` without Pillow.
  - `encode_png`: Packs `(H, W)` / `(H, W, 3)` / `(H, W, 4)` NumPy arrays (or PIL images) into valid PNG bytes (`IHDR` + filter-0 scanlines compressed via `zlib.compress` + `IDAT` + `IEND` with `zlib.crc32` chunk CRCs) for `data:image/png;base64,...` embedding.
* **`external_figures.py`**:
  - `uniquify_svg_ids`: Two-pass regex rewriter that namespaces every `id="..."` and updates matching `#id` / `url(#id)` references when importing external SVGs or composing `Figure` panels.
  - `tex2svg`: Optional external TeX compiler (`pdflatex` -> `inkscape --export-plain-svg` / `dvisvgm` / `pdf2svg`), LRU-cached by TeX string so identical labels only invoke `pdflatex` once per process.
* **`agent_skill.py` & `__main__.py`**:
  - Exposes `python -m svgflow install-skill` (copies `svgflow/skill/SKILL.md` and `references/*.md` into Claude Code, Codex, Gemini, or Cursor skill directories) and `python -m svgflow sync-katex` (maintainer helper to refresh `svgflow/vendor/katex/`).

---

## 4. "Where Do I Look To Change X?" Cheat-Sheet

| Task / Symptom | File | Function / Method to Inspect |
| --- | --- | --- |
| Add a new color palette, colormap, or flow theme | `svgflow/_palettes.py` | `PALETTES`, `COLORMAPS`, `FLOW_THEMES` |
| Tweak automatic `Plot` axis range rounding (`x_range="auto"`) | `svgflow/plot.py` | `Plot._computeCurrentAutoRanges`, `Plot._resolveNiceAutoSpan`, `Plot._resolveNiceLogAutoSpan` |
| Fix clipped tick labels, titles, or axis labels on `Plot` | `svgflow/plot.py` | `Plot._autoMargins`, `Plot._requestOrExpandLayout`, `Plot._resolveTickRotationX`, `Plot.addAxisLabels` |
| Adjust automatic `Plot` legend placement or row sizing | `svgflow/plot.py` / `canvas.py` | `Plot.addLegend`, `_measure_legend_entries`, `_layout_legend_columns` |
| Change statistical/2D chart rendering (heatmap, violin, contour, box, Gantt) | `svgflow/_plot_charts.py` / `_scientific_plots.py` | `addHeatmap`, `addContour`, `addViolinPlot`, `marching_squares_bands`, `gaussian_kde_1d` |
| Debug subplot axis misalignment in a `Figure` grid | `svgflow/figure.py` | `Figure._harmonizePlotMargins`, `Figure._syncSubplotGrowth`, `Figure._renderParts` |
| Adjust `Flow` node box padding, wrapping, or shape geometry | `svgflow/flow.py` | `Flow._wrapNodeLabel`, `Flow._nodeTextBox`, `Flow.addNode`, `Flow._getIntersectionWithContainer` |
| Debug `Flow` orthogonal arrow bends, port slots, or obstacle detours | `svgflow/flow.py` | `Flow._chooseElbowPorts`, `Flow._computePortSlots`, `Flow._portPointWithSlot`, `Flow._computeElbowPoints`, `Flow._routeWithObstacles` |
| Fix `Flow` edge-label placement or wrapping | `svgflow/flow.py` | `Flow._selectBestElbowLabel`, `Flow._compactEdgeLabelForSpan`, `Flow.addEdge` |
| Modify `Flow` declarative layouts (`addRow`, `addGrid`, `addGroup`, `addDag`, `addSwimlanes`) | `svgflow/_flow_layouts.py` | `addRow`, `addGrid`, `addGroup`, `_assignDagRanks`, `_projectOrderedCenters`, `addDag`, `addSwimlanes` |
| Modify elbow port placement / corridor spacing | `svgflow/_flow_vpsc.py`, `svgflow/vpsc.py` | `route_all_elbows`, `_solve_port_attachments`, `straight_chord`, `_nudge_corridors`, `solve_vpsc` |
| Tune optional global MILP route & label optimization (`solver="milp"`) | `svgflow/_flow_milp.py` | `solve_all_elbows_milp`, `_generate_edge_candidates`, `_extract_maximal_label_cliques`, `_graft_vpsc_endpoints` |
| Validate `Flow` geometry or benchmark routing metrics | `svgflow/flow_validator.py` | `validate_flow`, `extract_flow_geometry`, `count_polyline_crossings`, `summarize_scoreboard` |
| Fix KaTeX width/height estimation, inline Markdown, or currency `$` detection | `svgflow/katex_bundle.py` | `split_math_tokens`, `format_markdown_html_segments`, `measure_katex_tex_em`, `upgrade_svg_math_text` |
| Change `DataFramePlots` grouping, sliders, or facet stabilization | `svgflow/dataframe_plots.py` | `DataFramePlots.panels`, `DataFramePlots._renderGroup`, `nice_axis`, `datetime_ticks` |
| Modify `HtmlReport` themes, CSS/print layout, sticky TOC, or JS tooltips | `svgflow/report_style.py` / `_html_runtime.py` / `html_report.py` | `_CSS`, `_JS`, `_SHARED_JS`, `HtmlReport.toHtml`, `HtmlReport.export` |
| Modify `Slide` text auto-fitting, card alignment, or Presenter Console | `svgflow/slide.py` / `presentation.py` | `Slide.addBullets`, `Slide._harmonizeTextCards`, `Slide._reflowSlideGrid`, `_DECK_JS` |
| Adjust standalone KaTeX SVG hydration or Playwright PNG/PDF export | `svgflow/playwright_export.py` | `render_standalone_katex_svg`, `export_canvas_playwright`, `export_report_playwright`, `export_presentation_playwright` |
| Change SVG or HTML table column width calculation or `booktabs` rules | `svgflow/tables.py` | `normalize_table`, `_compute_column_widths`, `render_svg_table`, `render_html_table` |
