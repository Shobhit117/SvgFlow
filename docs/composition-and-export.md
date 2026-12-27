# SVG composition, LaTeX, and export

[Documentation home](README.md) · [Canvas reference](api/canvas.md) · [Helper reference](api/helpers.md)

## Import a reusable SVG

Import once under a unique ID, then place transformed copies:

<!-- render: core -->
```python
from svgflow import Canvas

# Create a self-contained asset first; it has a viewBox automatically.
icon = Canvas(80, 100)
icon.addRectangle(60, 80, 10, 10, color="royalblue", border="none", corner_radius=10)
icon.addLine(30, 40, 70, 40, color="white", thickness=3, directed=True)
icon.save("icon.svg")

c = Canvas(150, 500)
c.importSvgFromFile("icon.svg", fig_id="icon")
c.addSubFig("icon", 80, 75)
c.addSubFig("icon", 245, 75, scale=1.3, rot=-20)
c.addSubFig("icon", 420, 75, scale=0.9, flip=True)
c.save("composite.svg")
```

![Rendered icon example](figures/composition-and-export-icon.svg)

![Rendered composite example](figures/composition-and-export-composite.svg)

The default placement centers the imported viewBox rectangle on `(x, y)`.
`anchor="start"/"middle"/"end"` selects left/center/right, and
`baseline="hanging"/"middle"/"text-top"` selects top/center/bottom before
rotation. `rot` is clockwise degrees. `flip=True` mirrors horizontally in the
asset's local coordinates before rotation. Blank viewBox margins affect alignment;
trim the source SVG if you want alignment to the visible artwork.

The importer reads UTF-8 and requires a root `viewBox` with four whitespace
separated numbers and an explicit closing `</svg>` tag. It extracts inner
markup rather than deriving dimensions from `width`/`height`. For an existing
SVG lacking a viewBox, add an appropriate one in your SVG editor first.

Definitions are reused via `<use>`. Duplicate figure IDs raise `KeyError`;
placing an unknown ID raises `KeyError`. IDs and supported internal references
are prefixed during import to reduce collisions.

This is a lightweight markup importer, not a complete SVG normalization engine.
Keep imported SVGs self-contained: relative images/fonts are not copied or
rebased, root-only styles/attributes are not fully transferred, and arbitrary
CSS selector references are not rewritten. Prefer explicit presentation
attributes and internal definitions. Importing does not sanitize markup;
only inline SVG from sources you trust into web pages.

## Embed raster images

`Canvas.addImage()` (available on every `Plot`, `Figure`, `Flow` and `Slide`)
inlines a raster image as a base64 `data:` URI, so the SVG — and any HTML
report or presentation built from it — remains a single self-contained file:

```python
import numpy as np
from svgflow import Canvas

c = Canvas(300, 640)
c.addImage("photo.jpg", 20, 20, width=280)              # height follows the aspect ratio
c.addImage(open("logo.png", "rb").read(), 620, 20, height=60, anchor="end")
heat = np.random.rand(24, 32)                           # floats in 0..1, (H, W[, 3|4])
c.addImage(heat, 320, 100, 300, 180, fit="stretch", smooth=False)
c.save("with-images.svg")
```

- Sources: file path (PNG, JPEG, GIF, WebP, BMP, SVG), raw `bytes`, an existing
  `data:` URI, a NumPy array (encoded to PNG with the standard library) or a PIL
  image. Remote URLs are rejected on purpose.
- Size: omit both `width`/`height` to use the pixel size (1 px = 1 user unit);
  give one and the other follows the aspect ratio. With both, `fit="contain"`
  letterboxes, `"cover"` crops and `"stretch"` distorts.
- Placement: `anchor` (start/middle/end) and `baseline` (hanging = top, middle,
  text-top = bottom) pick which point of the box sits at `(x, y)`; `rotation`
  is clockwise degrees. `opacity` and `smooth=False` (hard pixel edges) are
  also available. The call returns the drawn `(width, height)`.
- Inside a `Plot`, convert data coordinates first with `plot.mapToCanvas(x, y)`;
  inside a `Figure` grid, use `fig.cellBox(row, col)` for a cell's box. On
  slides, `Slide.addImageBox(...)` does the cell fitting for you.

Inkscape PNG/PDF export (`export(...)`, `Presentation.export(...)`) keeps
embedded images: they become regular raster image objects in the PDF. Images
are stored at their original resolution, so downscale very large photos before
embedding to keep HTML and PDF files small (base64 adds roughly 33%, and
already-compressed JPEG/PNG data does not shrink further with report
compression).

## Lower-level import helpers

```python
from svgflow import import_svg_from_file

inner, view_box = import_svg_from_file("icon.svg", fig_num="example")
min_x, min_y, width, height = view_box
```

This returns the inner fragment and numeric viewBox, with internal IDs prefixed
using `figexample`. It does not register a drawable subfigure on a canvas.
Use `Canvas.importSvgFromFile()` for that. The implementation helper
`svgflow.external_figures.uniquify_svg_ids()` rewrites declared `id`, `href`,
`xlink:href`, and `url(#id)` references using regular expressions; it is not a
general XML/CSS parser. If calling it directly, pass a unique explicit prefix.

## Configure external commands

Core SVG generation uses no external program. Other operations require:

| Operation | External requirements |
| --- | --- |
| `save`, `toSvg`, SVG import, ordinary text | None |
| PNG/PDF `export` | Inkscape |
| `addLaTeX`, `tex2svg`, any `latex=True` label | pdflatex plus selected conversion backend |
| `backend="inkscape"` | Inkscape |
| `backend="dvisvgm"` | dvisvgm with PDF input support |
| `backend="pdf2svg"` | pdf2svg |

The TeX template uses the `standalone` document class with 5pt border and
`amsmath`/`amssymb` packages. Ensure your TeX installation includes them.
No `mutool` command is used by the current implementation.

By default, command names are resolved on the subprocess `PATH`. To use
explicit paths, create an immutable `ExecutablePaths` value:

```python
from svgflow import Canvas, ExecutablePaths

tools = ExecutablePaths(
    inkscape=r"C:\Program Files\Inkscape\bin\inkscape.exe",
    pdflatex=r"C:\texlive\2025\bin\windows\pdflatex.exe",
    dvisvgm=r"C:\texlive\2025\bin\windows\dvisvgm.exe",
    pdf2svg=r"C:\tools\pdf2svg.exe",
)
c = Canvas(300, 600, executables=tools)
```

Replace paths with your installation locations. Supply the executable itself,
without shell quotes, flags, or a containing directory. `Plot`, `Flow`, and
`Figure` take the same keyword; figure subplots inherit it. Only the programs
needed by an operation are invoked. Setting paths does not validate or install
them. To check command resolution independently:

```python
import shutil
print(shutil.which("inkscape"))
print(shutil.which("pdflatex"))
```

## Add math labels

<!-- render: latex -->
```python
from svgflow import Canvas

c = Canvas(400, 650)
c.addText("Gaussian integral", 325, 25, size=20)
c.addLaTeX(
    r"\int_{-\infty}^{\infty} e^{-a x^2}\,dx=\sqrt{\frac{\pi}{a}},\quad a>0",
    325, 80, scale=2.2, color="navy",
)
c.addText("A matrix and its eigenvalue equation", 325, 145, size=20)
c.addLaTeX(
    r"A=\begin{pmatrix}2&1\\1&2\end{pmatrix},\qquad"
    r"\det(A-\lambda I)=(2-\lambda)^2-1=0",
    325, 205, scale=2.1,
)
c.addText("A piecewise distribution function", 325, 275, size=20)
c.addLaTeX(
    r"F_X(x)=\begin{cases}0,&x<0,\\1-e^{-\lambda x},&x\geq0,\end{cases}"
    r"\qquad \mathbb{E}[X]=\frac{1}{\lambda}",
    325, 340, scale=2.1, color="teal",
)
c.save("equations.svg")
```

![Rendered equations example](figures/composition-and-export-equations.svg)

This pre-rendered illustration can be regenerated from this snippet; viewing it does not require TeX or Inkscape.

Use raw Python strings for backslashes and omit `$...$`; the library wraps
the expression in display-style math. `scale` multiplies converter dimensions,
not a font size; the flow/plot helpers use approximately `text_size/16` as a
convenience scale. `rot`, `anchor`, and `baseline` align the rendered bounding
rectangle as with a subfigure. Math alignment uses the converter's viewBox,
including the template border, rather than an optical equation baseline.

For plots and diagrams:

<!-- render: latex -->
```python
import numpy as np
from svgflow import Plot, PlotStyle

p = Plot(300, 520, x_range=(0, 5), y_range=(0, 1),
         style=PlotStyle.scaled(14).copy(label_size=24, title_size=24),
         extra_margins=(0, 0, 0, 8))
t = np.linspace(0, 5, 80)
p.easyAxes()
p.addPlot(t, 1 - np.exp(-t), color="teal", thickness=2)
p.addAxisLabels(r"t", r"P(X\leq t)", xlatex=True, ylatex=True)
p.addTitle(r"F_X(t)=1-e^{-t}", latex=True)
p.save("math-plot.svg")
```

![Rendered math plot example](figures/composition-and-export-math-plot.svg)

### An optimization flow with equation labels

Node labels can contain aligned equations, and edges can carry math labels.
Use a larger `text_size` for readable math, then size each node to fit its
expression. The multiline loss needs a taller box than the two single-line
updates. Node shapes do not grow with the math.

<!-- render: latex -->
```python
from svgflow import Flow, FlowStyle

# LaTeX scales with text_size / 16. Size each box for its own equation.
style = FlowStyle(node_shape=("rectangle", 64, 180, 10),
                  node_color="aliceblue", node_border="steelblue",
                  text_size=32, edge_text_size=26)
f = Flow(230, 840, style=style)
f.addNode("loss", 150, 90, shape=("rectangle", 120, 260, 12), label=(
    r"\begin{aligned}\mathcal{L}(\theta)&=\frac{1}{n}\sum_{i=1}^{n}"
    r"(y_i-\theta^\top x_i)^2\\&\quad+\lambda\lVert\theta\rVert_2^2\end{aligned}"
), latex=True)
f.addNode("gradient", 450, 90, label=r"g_k=\nabla_\theta\mathcal{L}(\theta_k)",
          latex=True)
f.addNode("update", 720, 90, shape=("rectangle", 64, 200, 10),
          label=r"\theta_{k+1}=\theta_k-\eta_k g_k", latex=True, color="honeydew")
f.addEdge("loss", "gradient", directed=True)
f.addEdge("gradient", "update", directed=True)
f.addElbowEdge("update", "loss", from_port="S", to_port="S",
               waypoints=[(720, 205), (150, 205)],
               label=r"k\leftarrow k+1", latex=True)
f.save("optimization-flow.svg")
```

![Rendered optimization flow example](figures/composition-and-export-optimization-flow.svg)

These convenience methods use the default Inkscape math backend. For a
different backend or explicitly colored plot math labels, call `addLaTeX`
at mapped coordinates yourself. Plain `addText()` does not parse TeX.

Each *distinct* math expression launches pdflatex and a converter in a fresh
temporary directory. Results are cached in memory for the process, so repeated
symbols (the same source, backend and tool paths) are compiled only once, but
large numbers of different labels can still be slow. Reuse
an exported self-contained math SVG as an imported subfigure when appropriate.
The API accepts math source, not arbitrary preamble or full document options.

Lower-level conversion is also exported:

```python
from svgflow import tex2svg

inner, width, height = tex2svg(r"\sum_{k=1}^{n} k", eq_num=42, backend="dvisvgm")
# inner excludes the outer svg tag; internal IDs use an eq42 prefix.
```

Choose unique equation numbers if manually composing multiple fragments.
Missing commands raise `FileNotFoundError`; nonzero subprocess exits become
`RuntimeError`. Unsupported backends raise `ValueError` after TeX compilation.
There is no subprocess timeout parameter; use valid, trusted math inputs and
verify your TeX toolchain with the opt-in example before larger jobs.

## Save SVG and export PNG/PDF

```python
from pathlib import Path
from svgflow import Canvas

out = Path("output")
out.mkdir(exist_ok=True)
c = Canvas(300, 600)
c.addRectangle(300, 600, 0, 0, color="white", border="none")
c.addText("Publication figure", 300, 150, size=26)
c.save(out / "figure.svg")
c.export(out / "figure.png", export_type="png", dpi=300)
c.export(out / "figure.pdf", export_type="pdf")
```

`save()` always writes SVG, regardless of filename suffix. `export()` always
uses the explicit `export_type`, which defaults to `"png"`; a `.pdf` suffix
alone does not switch formats. Supported types are png and pdf. DPI applies
only to PNG (default 200). It changes raster resolution rather than canvas
coordinates; PDF remains vector where the SVG content allows it.

`export()` writes a temporary SVG internally, so saving first is optional.
It includes subplots/imports/definitions and removes temporary source files
after conversion. Existing destination files can be overwritten; parent
directories must exist. Transparent canvas areas stay transparent in SVG and
normally PNG; explicitly draw a background when you need a white raster or
page. PDF transparency/background handling also depends on the output viewer.

### Optional Playwright export & standalone KaTeX SVGs

Installing the optional `playwright` extra enables headless-Chromium exports
that natively render `@font-face` fonts and offline `$...$` KaTeX math in
standalone `.svg`, high-DPI `.png`, and tight vector `.pdf` files without
requiring Inkscape or `pdflatex`:

```bash
pip install "svgflow[playwright]"
playwright install chromium
```

```python
from svgflow import Flow, FlowStyle

f = Flow(style=FlowStyle.theme("ocean"), background="white")
f.addRow([r"Prior $\pi(\theta)$", r"Posterior $p(\theta \mid \mathcal{D})$"])

# Self-contained zero-JavaScript standalone SVG with embedded KaTeX WOFF2 fonts:
f.save("bayes_flow.svg", katex=True)

# High-DPI PNG and tight single-page vector PDF with rendered KaTeX math:
f.export("bayes_flow.png", export_type="png", dpi=300, backend="playwright")
f.export("bayes_flow.pdf", export_type="pdf", backend="playwright")
```

Passing `katex=True` to `toSvg(katex=True)` or `save(..., katex=True)` (or
`export(..., export_type="svg", backend="playwright")`) pre-renders every
KaTeX span into static HTML + subsetted base64 WOFF2 CSS inside `<foreignObject>`,
so the resulting `.svg` requires zero JavaScript or network access when opened
directly in a browser or embedded via `<img src="...">`. When a figure contains
no math tokens, `toSvg(katex=True)` returns pure vector `<text>` SVG without
launching Chromium. Pass `backend="auto"` on `export()` to prefer Playwright
when installed and fall back to Inkscape otherwise.

## Fonts during export

Saved SVGs embed used file-backed fonts with `@font-face` when requested.
Inkscape font resolution instead uses fontconfig. SvgFlow locates its base
configuration, creates a temporary font directory with registered faces and
registry-name aliases, and passes a private environment to the Inkscape
subprocess. This does not install fonts or modify your global environment.

If the base configuration cannot be located, export emits a warning and uses
the inherited environment. Registered fonts may then be substituted. When
investigating this, inspect `FONTCONFIG_FILE`, `FONTCONFIG_PATH`, and whether
your configured Inkscape executable belongs to a complete installation.
If a registered face was not supplied for a requested weight/style, synthesis
or fallback may still differ across viewers. See [text and fonts](text-and-fonts.md).

Run the complete [optional integration examples](examples/optional_integrations.py)
with `export` or `latex --backend inkscape`; they write only under `docs/figures/`.
