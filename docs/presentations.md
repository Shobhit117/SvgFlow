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
| `s.addBullets(items, row=0, col=0, ...)` | Word-wrapped bullets; use `(text, [sub_items])` tuples for nested levels and `card=True` for a rounded card |
| `s.addTextBox(text, row=0, col=0, ...)` | Wrapped paragraphs, callouts or centered metric cards (`align=`, `valign=`, `card=True`) |
| `s.subplot(row=0, col=0, ...)` | Create a `Plot` sized to the grid cell(s) |
| `s.subflow(row=0, col=0, ...)` | Create a `Flow` diagram sized to the grid cell(s) |
| `s.subcanvas(row=0, col=0, ...)` | Create a free-form `Canvas` sized to the grid cell(s) |
| `s.placeCanvas(canvas, row=0, col=0, ...)` | Fit and center an already-built `Plot`, `Flow`, `Figure` or `Canvas` inside a cell |

`Figure` itself also supports `subflow`, `subcanvas` and `placeCanvas`, so
multi-panel standalone SVGs can mix plots and flow diagrams outside of
presentations as well.

To turn any existing figure into a slide in one call, pass `canvas=`:

```python
deck.addSlide("Architecture", canvas=my_existing_flow)
```

Because each `Slide` is a `Canvas`, you can also save or export individual
slides directly (`s.save("slide2.svg")`, `s.export("slide2.pdf", export_type="pdf")`).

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

## Viewer controls

Opening the saved `.html` file provides a distraction-free stage and compact
control bar:

- **Previous / Next**: `‹` / `›` buttons, `←` / `→` / `Space` / `PageUp` / `PageDown`, `Home` / `End`, or touch swipe.
- **Direct jump menu**: dropdown listing `1 / N · Slide Title` for instant navigation, synced with the URL hash (`talk.html#slide=3`).
- **Slide overview grid**: click `⊞ Slides` or press `G` (`Esc` to close) to view thumbnails of all slides and click any slide to jump.
- **Expand & Pan/Zoom Lightbox**: click `⤢ Zoom` (press `Z`) or **double-click** any subplot on a slide to inspect it in a full-screen vector lightbox (scroll-wheel zoom up to `20x`, drag to pan, double-click or `0` to reset, `Esc` to close).
- **Copy / Download PNG & SVG, Fullscreen**: `⧉ PNG` copies a high-DPI PNG to the clipboard, `⤓ PNG` and `⤓ SVG` download the active slide, and `⛶` (or `F`) enters fullscreen where controls auto-hide when idle.
- **Interactive plot tooltips, crosshairs & legends**: hovering over any plot area snaps to the nearest data point (with a vertical comparison crosshair on multi-series curves) and shows exact values automatically; hovering a legend row highlights that series, clicking hides/shows it, and double-clicking (`Alt`-clicking) solos it.
- **Vector PDF export**: export the entire deck from Python via Inkscape (1.2+) with `deck.export("talk.pdf")` (or open `talk.html` in a browser and use `Ctrl+P` → *Save as PDF*). `deck.toMultipageSvg()` also returns the Inkscape multi-page SVG document directly.

See [`docs/examples/presentation_deck.py`](examples/presentation_deck.py) for a
complete five-slide example.
