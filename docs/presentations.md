# HTML presentations and slide decks

[Documentation home](README.md) · [API reference](api/presentation.md)

`Presentation` and `Slide` build single-file HTML slide decks using the same
self-contained inline-SVG engine as [`HtmlReport`](html-reports.md). Every
slide is one composite SVG (`Slide` subclasses [`Figure`](figures.md)), and the
output `.html` file embeds all slides, styles, fonts and navigation script with
zero external dependencies.

```python
import numpy as np
from svgflow import Presentation

deck = Presentation(
    "Quarterly Modeling Review",
    subtitle="Single-file SVG deck",
    theme="ocean",          # 14 built-in themes; see SlideStyle.themes()
    aspect="16:9",          # 720x1280 (also "4:3" -> 720x960, "16:10" -> 800x1280)
)

# 1. Centered title slide
deck.addTitleSlide(meta="Research Team · December 2026")

# 2. Combine bullets, a Flow diagram and a Plot in one Slide SVG
s = deck.addSlide("Pipeline & Results", rows=2, cols=2, width_ratios=[1, 1.3])

s.addBullets(
    [
        "Exact discrete convolution captures compound demand tails.",
        ("Key metrics:", ["41% lower p95 error", "Sub-2 ms runtime per SKU"]),
    ],
    row=0,
    col=0,
    rowspan=2,
    title="Summary",
    card=True,
)

flow = s.subflow(0, 1)
flow.addNode("in", 110, flow.height / 2, label="History")
flow.addNode("out", 380, flow.height / 2, label="Policy")
flow.addEdge("in", "out", directed=True)

ax = s.subplot(1, 1, x_range=(0, 10), y_range=(0, 100))
ax.easyAxes(directed=False, grid=True)
x = np.linspace(0, 10, 30)
ax.addPlot(x, 15 + 7.5 * x, thickness=2.5)
ax.addAxisLabels("Lead time (days)", "Safety stock")

deck.save("talk.html")
```

Each slide's SVG is gzip-compressed by default and decompressed in the browser
when the deck opens, starting with the slide being shown. Use
`deck.save("talk.html", compress=False)` for plain markup. See
[Compression](html-reports.md#compression).

## Composing a slide

Because `Slide` inherits from `Figure` (and `Canvas`), every slide has an
optional header (`title`, `subtitle`, accent rule) above a `rows × cols` grid:

| Method | Purpose |
| --- | --- |
| `s.addBullets(items, row=0, col=0, ...)` | Word-wrapped bullets (auto-shrinks font if needed so long lists never overflow; `auto_fit=False` to disable); supports inline `$...$` KaTeX math, `(text, [sub_items])` nested levels, and `card=True` |
| `s.addTextBox(text, row=0, col=0, ...)` | Wrapped paragraphs, callouts or centered metric cards (`align=`, `valign=`, `auto_fit=True`, `card=True`, inline/display KaTeX math) |
| `s.addEquation(tex, row=0, col=0, ...)` | Zero-dependency offline KaTeX display equations rendered directly in the browser (`align="center" \| "left" \| "right"`, `auto_fit=True`, optional `title=`, `caption=`, `label=`, `numbered=`, `card=True`) |
| `s.addLaTeXBox(tex, row=0, col=0, ...)` | Display one or more stacked LaTeX equations (`backend="latex"` compiles vector SVG via `pdflatex` + Inkscape for Inkscape PDF export; `backend="katex"` uses bundled KaTeX) |
| `s.addImageBox(source, row=0, col=0, ...)` | Embed a raster image (path, bytes, NumPy array, PIL image) as base64, fitted into the cell (`fit="contain"/"cover"/"stretch"`, optional `title=`, `caption=`, `label=`, `card=True`) |
| `s.addTable(data, row=0, col=0, ...)` | Draw a theme-aware vector SVG table from a DataFrame, dict or 2D list (`lines="horizontal"/"booktabs"/"grid"/"outer"/"none"`, `style=TableStyle(...)`, `caption=`, `label=`, `bold_rows=`) |
| `s.subplot(row=0, col=0, ...)` | Create a `Plot` sized to the grid cell(s) with its own local coordinates (optional `caption=`, `label=`) |
| `s.subflow(row=0, col=0, ...)` | Create a `Flow` diagram sized to the grid cell(s) with its own local `(0, 0) .. (flow.width, flow.height)` coordinates (optional `caption=`, `label=`) |
| `s.subcanvas(row=0, col=0, ...)` | Create a free-form `Canvas` sized to the grid cell(s) with its own local coordinates (optional `caption=`, `label=`) |
| `s.placeCanvas(canvas, row=0, col=0, ...)` | Uniformly scale and center an already-built `Plot`, `Flow`, `Figure` or `Canvas` (drawn in its own coordinate system) inside a cell (optional `caption=`, `label=`) |
| `s.addLegend(anchor="bottom" \| "right" \| "top", ...)` | Add one shared outside legend across all subplots on the slide while keeping the slide's outer `(height, width)` aspect ratio locked |
| `s.addNotes(notes, append=True)` | Attach private speaker notes (or pass `notes=...` to `addSlide` / `addTitleSlide`) shown only in the detached Presenter Console (`P`) |

`Figure` itself also supports `subflow`, `subcanvas` and `placeCanvas`, so
multi-panel standalone SVGs can mix plots and flow diagrams outside of
presentations as well.

To turn any existing figure into a slide in one call, pass `canvas=`:

```python
deck.addSlide("Architecture", canvas=my_existing_flow, caption="System topology", label="fig:arch")
```

Because each `Slide` is a `Canvas`, you can also save or export individual
slides directly (`s.save("slide2.svg")`, `s.export("slide2.pdf", export_type="pdf")`).

## Sections, automatic TOC, numbering & cross-references

`Presentation` provides LaTeX Beamer-style sectioning, automatic Table of
Contents slides, unified `Figure N` / `Table N` counters, and `{ref:label}`
cross-references:

```python
from svgflow import Presentation

deck = Presentation("Q4 Review", theme="ocean", numbering="flat")  # or numbering="section" / False
deck.addTitleSlide(meta="December 2026")
deck.addTocSlide("Outline")                         # populated automatically from all sections below

deck.addSection("Forecasting Pipeline", label="sec:pipe")
s1 = deck.addSlide("Overview", rows=1, cols=2)
s1.addBullets([
    "Pipeline shown in {ref:fig:flow}.",
    "Regional results follow in {ref:tbl:hubs} ({ref:sec:res}).",  # forward references work too
], row=0, col=0, card=True)
flow = s1.subflow(0, 1, caption="Compound demand pipeline", label="fig:flow")
flow.addNode("a", 90, 120, label="Demand")
flow.addNode("b", 270, 120, label="Policy")
flow.addEdge("a", "b", directed=True)

deck.addSection("Regional Results", divider=True, label="sec:res")  # optional divider slide
deck.addTocSlide("Outline", current_section=True)                   # highlight active section
s2 = deck.addSlide("Hub Summary")
s2.addTable(
    {"Hub": ["Central", "Coastal"], "Fill Rate": [0.981, 0.964]},
    caption="Service levels corresponding to {ref:fig:flow}.",
    label="tbl:hubs",
    lines="booktabs",
)
```

- **Numbering schemes**: `numbering="flat"` (default) numbers `Figure 1, 2, ...`
  (shared across plots, flow diagrams, canvases and raster images) and
  `Table 1, 2, ...` across the deck; `numbering="section"` uses section-prefixed
  `Figure 1.1`, `Table 2.1`; `numbering=False` disables automatic prefixes while
  keeping captions (`numbered=False` overrides individual items).
- **Interactive Outline & cross-references**: in the HTML viewer, clicking any
  row on a TOC slide or any `{ref:...}` reference pointing to another slide
  jumps directly to that slide. Both render as clean vector text in Inkscape PDF
  exports.
- **IEEE numbered citations & auto-appended References slides**: register
  plain-text references (with optional `url=`) via `deck.addReference(key, text, url=...)`
  or `deck.addReferences({...})` (or `Presentation(..., references={...})`), and
  cite them anywhere in bullets, text boxes, titles, or captions using
  `{cite:key}` or `{cite:key1, key2}`. Citations are numbered `[1], [2], ...` in
  IEEE order of first appearance, show a hover tooltip on the slide, jump to the
  References slide when clicked, and automatically append one or more paginated
  `References` slides at the end of the deck (with clickable `↗` links in both
  HTML and Inkscape PDF exports). Call `deck.addReferencesSlide("References")`
  to place the slide explicitly (e.g., before backup slides) or pass
  `auto_references=False` to disable auto-appending:

```python
deck.addReference(
    "croston1972",
    "Croston, J. D. (1972). Forecasting and stock control for intermittent demands. ORQ.",
    url="https://doi.org/10.2307/3007885",
)
s1.addBullets(["Intermittent demand estimator {cite:croston1972}."], row=0, col=0)
```

## Built-in themes

Pass `theme="..."` to `Presentation(...)` for the whole deck, or override
`theme="..."` on individual `addTitleSlide(...)` / `addSlide(...)` calls. Every
theme coordinates slide background, headers, cards, `PlotStyle` (palette,
axis/label ink, gridlines, legend box) and `FlowStyle`:

| Group | Preset names (`SlideStyle.themes()`) |
| --- | --- |
| Clean & vibrant light | `"default"`, `"slate"`, `"ocean"`, `"forest"`, `"lavender"`, `"rose"` |
| Editorial & researcher | `"warm"`, `"paper"`, `"nord"`, `"solarized"`, `"minimal"` |
| Dark mode | `"midnight"`, `"carbon"`, `"dracula"` |

For custom colors or typography, pass `style=SlideStyle(...)` or tweak any
preset with `SlideStyle.theme("nord", body_size=22, accent_color="#0f766e")`.

To bundle a custom `.ttf` / `.otf` / `.woff` font directly inside the single
`.html` deck (with zero external font URLs), pass `font=` to `Presentation` (or
`SlideStyle`, `addSlide`, `addBullets`, `addTextBox`, `addTable`):

```python
deck = Presentation("Quarterly Review", theme="ocean", font="fonts/Inter-Variable.ttf")
```

The font is measured directly from the file for bullet/textbox auto-fit, plot
margins, flow node sizing, and SVG table column widths, and is embedded once in
the HTML `<head>` as a lossless WOFF `@font-face` data URI (and exposed via
fontconfig during `deck.export("talk.pdf")`). See
[Text and fonts](text-and-fonts.md#register-or-pass-custom-ttfotfwoff-fonts).

## Viewer controls

Opening the saved `.html` file provides a distraction-free stage and compact
control bar:

- **Previous / Next**: `‹` / `›` buttons, `←` / `→` / `Space` / `PageUp` / `PageDown`, `Home` / `End`, `<number> + Enter` (e.g. `6` then `Enter` to jump straight to Slide 6), or touch swipe.
- **On-slide page numbers**: content slides show a subtle bottom-right `k / N` badge automatically (skipping title slides, so clean-stage screen shares and Inkscape PDF exports stay easy to reference; pass `slide_numbers=False` on `Presentation` or `show_slide_number=...` per slide to customize).
- **Direct jump menu**: dropdown listing `1 / N · Slide Title` for instant navigation, synced with the URL hash (`talk.html#slide=3`).
- **Slide overview grid**: click `⊞ Slides` or press `G` (`Esc` to close) to view thumbnails of all slides and click any slide to jump.
- **Expand & Pan/Zoom Lightbox**: click `⤢ Zoom` (press `Z`) or **double-click** any subplot on a slide to inspect it in a full-screen vector lightbox (scroll-wheel zoom up to `20x`, drag to pan, double-click or `0` to reset, `Esc` to close).
- **Copy / Download PNG & SVG, Fullscreen**: `⧉ PNG` copies a high-DPI PNG to the clipboard, `⤓ PNG` and `⤓ SVG` download the active slide, and `⛶` (or `F`) enters fullscreen where controls auto-hide when idle.
- **Interactive plot tooltips, crosshairs & legends**: hovering over any plot area snaps to the nearest data point (with a vertical comparison crosshair on multi-series curves) and shows exact values automatically; hovering a legend row highlights that series, clicking hides/shows it, and double-clicking (`Alt`-clicking) solos it. `Flow` nodes and edges also support opt-in hover details via `tooltip="..."`.
- **Live presenting & screen-share helpers** (press `?` anytime for the shortcut list):
  - **Private Presenter Console (`P`)**: pops open a separate synchronized browser window displaying the **Current Slide**, **Up Next** preview, **Speaker Notes** (with `A−` / `A+` sizing), and an **Elapsed Timer + Wall Clock** (`T` to pause/resume, `R` to reset). When sharing only the main browser tab/window in Zoom, Meet, or Teams (or presenting on a second display), the Presenter Console remains completely invisible to the audience.
  - **Clean-Stage mode (`H`)**: hides/shows the bottom HUD bar even in windowed mode so tab/window shares display pure slides with zero chrome.
  - **Laser Pointer (`L`)**: toggles a glowing red laser dot over the slide (hiding the OS cursor arrow) — or hold-drag directly on the Current Slide preview inside the **Presenter Console** to beam the laser dot onto the audience screen remotely without your mouse cursor ever entering the shared window.
- **Vector PDF export**: export the entire deck from Python via Inkscape (1.2+) with `deck.export("talk.pdf")` (or open `talk.html` in a browser and use `Ctrl+P` → *Save as PDF*). `deck.toMultipageSvg()` also returns the Inkscape multi-page SVG document directly. Speaker notes never appear in exported SVGs or PDFs.

See [`docs/examples/presentation_deck.py`](examples/presentation_deck.py) for a
complete five-slide example.
