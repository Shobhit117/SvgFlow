# Flow diagrams

[Documentation home](README.md) · [Flow / FlowStyle reference](api/flow.md)

`Flow` draws named nodes and connects their outlines with straight, quadratic
curved, self-loop, and obstacle-aware orthogonal edges. You can either let
`addRow`, `addColumn`, and `addGrid` lay out diagrams with zero coordinates
(and even omit `height` and `width` via `Flow()` for automatic tight canvas
sizing), or place nodes at custom coordinates while `Flow` automatically wraps
labels, avoids node obstacles on elbow routes, spreads shared ports, and
expands canvas bounds so loops and labels never clip.

## Build a workflow

<!-- render: core -->
```python
from svgflow import Flow, FlowStyle

style = FlowStyle(
    node_shape=("rectangle", 60, 125, 10), node_color="aliceblue",
    node_border="royalblue", edge_color="teal", arrow_style="stealth",
    text_size=16, edge_text_size=14,
)
f = Flow(height=300, width=760, style=style)
f.addNode("load", 85, 100, shape=("ellipse", 65, 32), label="Load")
f.addNode("check", 310, 100, label="Validate")
f.addNode("done", 660, 100, label="Publish", color="honeydew")
f.addNode("repair", 310, 235, label="Repair", color="lemonchiffon")
f.addEdge("load", "check", directed=True, label="input")
f.addEdge("check", "done", directed=True, label="valid")
f.addElbowEdge("check", "repair", from_port="S", to_port="N", label="invalid")
f.addElbowEdge("repair", "load", from_port="W", to_port="S", label="retry")
f.addSelfEdge("done", theta1=240, theta2=300, curvature=70,
               directed=True, label="refresh")
f.save("pipeline.svg")
```

![Rendered pipeline example](figures/flow-diagrams-pipeline.svg)

Create nodes before edges reference them. IDs identify nodes; labels are
display text and can repeat. Nodes stay where you put them. Later calls
paint above earlier calls, so keep intended crossings in mind. Edges meet
node outlines; they do not usually run under the node fill.

## Node shapes and center positions

Every node uses `(x, y)` as its **center**, including rectangular nodes.
Dimensions are canvas units:

| Shape tuple | Meaning |
| --- | --- |
| `("circle", r)` | Radius r |
| `("rectangle", h, w)` | Full height and width |
| `("rectangle", h, w, radius)` | Rounded rectangle |
| `("stadium", h, w)` | Pill shape (rounded rectangle with `radius = min(h, w) / 2`) |
| `("diamond", h, w)` | Rhombus / decision node of full height `h` and width `w` |
| `("ellipse", a, b)` | Horizontal radius a, vertical radius b |
| `("parallelogram", d1, d2, angle)` | Diagonal lengths and angle between diagonals in degrees |

<!-- render: core -->
```python
from svgflow import Flow

f = Flow(150, 860, background="white")
f.addNode("a", 55, 75, shape=("circle", 36), label="Circle", color="aliceblue")
f.addNode("b", 185, 75, shape=("rectangle", 68, 115, 10), label="Rect", color="honeydew")
f.addNode("c", 330, 75, shape=("stadium", 56, 115), label="Stadium", color="lavender")
f.addNode("d", 475, 75, shape=("diamond", 84, 125), label="Diamond", color="lemonchiffon")
f.addNode("e", 625, 75, shape=("ellipse", 62, 36), label="Ellipse", color="mistyrose")
f.addNode("p", 775, 75, shape=("parallelogram", 115, 90, 65), label="Skew", color="whitesmoke")
f.save("node-shapes.svg")
```

![Rendered node shapes example](figures/flow-diagrams-node-shapes.svg)

The old spelling `"paralellogram"` is accepted for compatibility; use
`"parallelogram"` in new code. Its arguments are diagonal lengths, **not**
width/height. Use nondegenerate diagonal/angle combinations; the implementation
does not comprehensively reject impossible geometry before doing square roots.

Duplicate node IDs raise `KeyError`; unsupported shape names raise `ValueError`.
There is no node-move/delete API. Mutating `flow.nodes` does not redraw the
already emitted node or its existing edges; regenerate the drawing instead.

## Labels and sizing

Node labels accept strings, newlines, or lists. Pass `'auto'` for any shape
dimension (e.g. `("rectangle", "auto", "auto")`, `("rectangle", "auto", "auto", 10)`,
`("circle", "auto")`, `("stadium", "auto", "auto")`, `("diamond", "auto", "auto")`,
`("ellipse", "auto", "auto")`) or omit the dimensions (e.g. `("rectangle",)` or
`shape="auto"`) to size the node automatically from the measured text metrics
plus a font-relative buffer on the top, bottom, left, and right. Use `wrap_text`
when you want a paragraph-sized label wrapped to a target width:

<!-- render: core -->
```python
from svgflow import Flow, FlowStyle, wrap_text

style = FlowStyle(node_shape=("rectangle", 90, 190, 12), text_size=15)
f = Flow(130, 240, style=style)
lines = wrap_text("Validate the incoming customer record", 15, max_width=160)
f.addNode("validate", 120, 65, label=lines, color="aliceblue")
f.save("wrapped-node.svg")
```

![Rendered wrapped node example](figures/flow-diagrams-wrapped-node.svg)

Keep the measuring font/size consistent with the canvas default and node text
size. Labels use `text_color`, `text_size`, and optional `text_style` (e.g.
italic). `latex=True` treats the label as a math expression, without dollar
delimiters, and requires [LaTeX tools](composition-and-export.md).
Node `opacity` affects the shape; the separately drawn label remains opaque.

## Straight and curved edges

<!-- render: core -->
```python
from svgflow import Flow

f = Flow(320, 700)
f.addNode("a", 120, 160, shape=("circle", 45), label="A", color="aliceblue")
f.addNode("b", 570, 160, shape=("rectangle", 80, 120, 18), label="B", color="honeydew")
f.addEdge("a", "b", directed=True, label="straight", color="gray")
f.addEdge("a", "b", curvature=160, directed=True,
           label="upper route", color="royalblue", arrow_style="triangle")
f.addEdge("b", "a", curvature=-160, directed=True,
           label="lower route", color="teal", dashed=True)
f.save("curved-edges.svg")
```

![Rendered curved edges example](figures/flow-diagrams-curved-edges.svg)

Positive curvature moves the quadratic control upward for a horizontal chord
and rightward for a vertical one. The control offset is measured from the
midpoint of node centers. Boundary attachment points are found in the
directions of that control; a new quadratic connects them through the control.
It is not an exact trim of the original center-to-center curve. Geometry
accounts for circle, ellipse, rectangle (including rounded corners), and
supported parallelogram outlines.

`addEdge()` defaults to `directed=False`. Explicitly pass `True` for a target
arrow, `"start"` for a source arrow, or `"both"` for both. Arrow styles and
scales work as in the [drawing guide](drawing.md). Missing node IDs raise
`KeyError`. Connecting a node to itself with `addEdge` also raises `KeyError`;
use `addSelfEdge`.

Edge labels are offset away from the line/curve with `style.label_gap` in
label-font multiples. Labels can be multiline and roughly follow the chord
angle. The code does not resolve collisions between labels, other edges, and
unrelated nodes. Use different curvature, positions, or a custom annotation.

## Self-loops

<!-- render: core -->
```python
from svgflow import Flow

f = Flow(195, 180)
f.addNode("state", 90, 125, shape=("circle", 50), label="Wait", color="aliceblue")
f.addSelfEdge("state", theta1=240, theta2=300, curvature=110,
               directed=True, label="retry", color="teal")
f.save("loop.svg")
```

![Rendered loop example](figures/flow-diagrams-loop.svg)

`theta1` is the outgoing attachment angle, `theta2` the returning one.
Angles are clockwise from +x: E=0, S=90, W=180, N=270. Defaults 60 and 120
put a loop below the node. Use 240 and 300 for a loop above.
`curvature=None` uses `style.self_loop_size` (100 by default). Its sign is
ignored; loops bulge outward. For typical non-opposite attachments, the apex
lies about `abs(curvature)/2` beyond the attachment chord. Leave canvas space
for both the loop and its label. Self-loops default to no arrow.

## Ports and automatic elbow routing

`getPort(node, "N"/"S"/"E"/"W")` returns a boundary point in canvas coordinates.
Port names are case-insensitive. Ports are intersections of cardinal rays
from the center; for a parallelogram they need not be side midpoints.

<!-- render: core -->
```python
from svgflow import Flow, FlowStyle

f = Flow(360, 700, style=FlowStyle(node_shape=("rectangle", 70, 130, 10)))
f.addNode("source", 130, 100, label="Source", color="aliceblue")
f.addNode("target", 540, 270, label="Target", color="honeydew")
route = f.addElbowEdge(
    "source", "target", from_port="E", to_port="N",
    stub=25, corner_radius=12, label="orthogonal route",
)
print(route)  # simplified centerline points, before rounding/arrow shortening
print(f.getPort("source", "E"))
f.save("elbow.svg")
```

![Rendered elbow example](figures/flow-diagrams-elbow.svg)

Without explicit ports, the dominant center displacement chooses facing
sides: predominantly horizontal pairs use E/W; predominantly vertical pairs
use S/N—unless intervening nodes block the direct path, in which case
`addElbowEdge` automatically switches ports (e.g. a bottom `S -> S` feedback
channel or top `N -> N` bypass) and routes around obstacle bounding boxes.
Multiple auto-routed elbow edges sharing the same cardinal face are spread
along that side automatically, and parallel trunks separate into distinct lanes.
`stub` controls the nominal straight departure/arrival space before bending.

### How elbow coordinates are chosen (VPSC)

Which faces an edge uses and which way it goes around obstacles are discrete choices
made by the port chooser and the grid router. All continuous coordinates are then solved
exactly with [`svgflow.vpsc`](flow-layout-optimization.md), a small quadratic-programming
solver:

- **Port attachments** are solved jointly: every endpoint stays on the corner-safe flat
  part of its face, neighbouring endpoints on a face stay at least 10.5 px apart, and
  edges between opposing faces snap into straight 2-point arrows whenever their walls overlap.
  The port chooser also avoids faces too short to hold another arrow at that spacing.
- **Corridor nudging** spaces parallel segments that share a corridor evenly, with hard
  clearance from nodes and without flipping any bend.

### Optional global MILP optimization (`solver="milp"`)

For dense or cyclic diagrams where sequential greedy port selection and post-hoc label
placement trade off poorly, install the optional optimization extra
(`pip install "svgflow[optimize]"`, which pulls in SciPy's bundled **HiGHS** solver) and
pass `solver="milp"` on `Flow(...)` (or `fig.subflow(..., solver="milp")`):

```python
from svgflow import Flow, FlowStyle

f = Flow(
    style=FlowStyle.theme("ocean"),
    solver="milp",       # "fast" (default NumPy+VPSC) or "milp" (HiGHS + VPSC)
    time_limit=5.0,      # optional solve time cap in seconds (None for unlimited)
    mip_rel_gap=0.01,    # relative MIP optimality tolerance
    fallback=True,       # fall back to solver="fast" if time_limit expires without an incumbent
)
f.addRow([("a", "Ingest"), ("b", "Validate?"), ("c", "Optimize"), ("d", "Publish")], connect=False)
f.addElbowEdge("a", "b", label="events")
f.addElbowEdge("b", "c", label="valid")
f.addElbowEdge("c", "d", label="orders")
f.addElbowEdge("a", "c", label="warm-start skip", dashed=True)
f.addElbowEdge("d", "a", label="nightly recalibration", dashed=True)
f.solve()                # optional explicit solve (toSvg / save / export also run it automatically)
print(f.solver_diagnostics)
```

`solver="milp"` generates an order-independent pool of diverse topological routes and
discrete 2D label anchor boxes per edge, solves one global sparse Mixed-Integer Linear
Program minimizing crossings, bends, length, and label overlaps (with zero Big-$M$
constraints), and refines continuous port and corridor coordinates with `svgflow.vpsc`.
See [flow-layout-optimization.md](flow-layout-optimization.md) for the full mathematical
formulation and [`svgflow.flow_validator`](flow-layout-optimization.md) for programmatic
geometric validation and aesthetic scoreboards.

`corner_radius=0` creates sharp corners. Positive radii round bends and are
limited by available adjacent segment lengths. `addElbowEdge()` defaults to
**directed=True**, unlike the other edge methods.

## Manual waypoints and label segments

<!-- render: core -->
```python
from svgflow import Flow, FlowStyle

f = Flow(360, 700, style=FlowStyle(node_shape=("rectangle", 70, 130, 10)))
f.addNode("source", 130, 100, label="Source")
f.addNode("target", 540, 270, label="Target")
route = f.addElbowEdge(
    "source", "target", from_port="E", to_port="N",
    waypoints=[(240, 100), (240, 195), (540, 195)],
    label="manual route", label_segment="longest", corner_radius=8,
)
f.save("waypoints.svg")
```

![Rendered waypoints example](figures/flow-diagrams-waypoints.svg)

A nonempty waypoint list overrides automatic routing. It is followed
**literally**: the library connects port -> waypoint -> ... -> port, without
inserting additional bends or stubs. Supply an axis-aligned route yourself.
If you omit ports, they are chosen to face the first and last waypoint.
`waypoints=[]` selects automatic routing.

Duplicate and collinear points are simplified. `label_segment="longest"`
chooses the longest simplified segment, or pass a zero-based segment index.
Indices refer to the **returned simplified route**, not the original waypoint
list. An invalid index can raise `IndexError` after the stroke is appended.
Horizontal segment labels appear above the segment; other segment labels
appear to its right. For a route needing arbitrary label placement, omit
`label` and use `addText` at a chosen canvas coordinate.

## FlowStyle defaults and overrides

| Fields | Defaults |
| --- | --- |
| `node_shape` | `"auto"` (rounded rectangle sized to label, or `("circle", 20)` when unlabeled) |
| `node_color`, `node_border`, `node_thickness` | `"#f8fafc"`, `"#1e293b"`, 2 |
| `text_size`, `text_color`, `text_style` | 16, `"#0f172a"`, `None` |
| `max_node_width` | `"auto"` (`max(185, 13 * text_size)` balanced word-wrapping; `None` disables) |
| `edge_color`, `edge_thickness` | `"#334155"`, 2 |
| `edge_text_size`, `edge_text_color` | `None` (`0.875 * text_size` default; color follows `text_color`) |
| `edge_halo`, `directed` | `True` (background stroke knockout on edge labels), `None` |
| `label_gap`, `outer_pad` | 0.4 label-font units, 12 canvas units |
| `arrow_style`, `arrow_size` | `None` (canvas default), 1 |
| `stub`, `corner_radius` | 20, 6 canvas units |
| `self_loop_size` | 100 canvas units |

<!-- render: core -->
```python
from svgflow import Flow, FlowStyle

base = FlowStyle.theme("ocean", text_size=14)
accent = base.copy(node_color="lemonchiffon", edge_color="darkorange")
f = Flow(110, 435, style=accent)
f.addNode("a", 65, 55, label="A", shape=("circle", 35))
f.addNode("b", 355, 55, label="B", shape=("rectangle", 60, 100), color="honeydew")
f.addEdge("a", "b", directed=True, thickness=3)
f.save("styled-flow.svg")
```

![Rendered styled flow example](figures/flow-diagrams-styled-flow.svg)

`FlowStyle.theme(name, **overrides)` builds a style from a named color preset
in `FLOW_THEMES` (call `FlowStyle.themes()` for the full list): `"default"`,
`"ocean"`, `"sky"`, `"forest"`, `"emerald"`, `"sage"`, `"teal"`, `"sunlight"`,
`"amber"`, `"sunset"`, `"slate"`, `"lavender"`, `"minimal"`, `"rose"`,
`"nord"`, `"earth"`, `"solarized"`, and dark presets `"midnight"`, `"carbon"`,
`"dracula"`, `"ember"`, `"evergreen"`, `"abyss"`, `"crimson"`,
`"solarized_dark"`.

Omitted/`None` style-controlled arguments use the style; per-call values
override it. Edge `text_style` is passed directly and does not inherit the
node `text_style` default. Styles govern future calls. Changing a style later
does not redraw existing elements. If you need to use the canvas arrow style,
leave `FlowStyle.arrow_style=None`; a non-None style takes priority.

## Hover tooltips (HTML reports and presentations)

Flow tooltips are **off by default** so nodes and edges stay static unless extra
detail is needed. Pass `tooltip="..."` (or `tooltip=(header, body)`) on
`addNode`, `addEdge`, `addSelfEdge`, or `addElbowEdge` to show overflow context
on hover when the diagram is embedded in an [`HtmlReport`](html-reports.md) or
[`Presentation`](presentations.md):

```python
from svgflow import Flow, FlowStyle

f = Flow(160, 480, style=FlowStyle.theme("ocean", node_shape=("rectangle", "auto", "auto", 8)))
f.addNode("pmf", 130, 80, label="Demand PMF",
          tooltip="Empirical discrete distribution\nWindow: trailing 90 days")
f.addNode("conv", 350, 80, label="Convolution",
          tooltip="FFT compound sum\nRuntime: < 2 ms / SKU")
f.addEdge("pmf", "conv", label="FFT", directed=True, tooltip="Zero-padded to power of 2")
```

When `tooltip` is a string, a non-LaTeX node or edge `label` is used
automatically as the bold tooltip header (pass `tooltip=(None, "...")` to omit
the header or `tooltip=("Custom Title", "...")` to override it). Tooltip
attributes have no visual effect on standalone `.svg`, `.png`, or `.pdf`
exports.

## Automatic row, column, and grid layout

To build horizontal pipelines, vertical stacks, or branching multi-layer DAGs
**without calculating `(x, y)` coordinates or box widths**, use `addRow`,
`addColumn`, and `addGrid`:

```python
from svgflow import Flow, FlowStyle

# 1. Single-row pipeline: auto-sized uniform boxes & equal edge-to-edge arrow gaps
pipe = Flow(140, 720, style=FlowStyle.theme("ocean"))
pipe.addRow([
    ("hist", "Order History", "365-day SKU log"),
    ("pmf", "Demand PMF", "Discrete empirical distribution"),
    ("conv", "FFT Convolution", "< 2 ms per SKU"),
    ("rop", "Reorder Point", "Exact p95 / p99 quantile"),
])

# 2. Branching 2D diamond DAG using None for empty grid cells
dag = Flow(280, 720, style=FlowStyle.theme("forest"))
dag.addGrid(
    [
        [None, "Fit Demand", None],
        ["Ingest ERP", None, "Publish Policy"],
        [None, "Fit Lead Time", None],
    ],
    connect=[
        ("Ingest ERP", "Fit Demand"),
        ("Ingest ERP", "Fit Lead Time"),
        ("Fit Demand", "Publish Policy"),
        ("Fit Lead Time", "Publish Policy"),
    ],
)
```

Each entry may be a label string (used as both ID and label, automatically
disambiguated as `Name_2` when repeated), an `(id, label)` or
`(id, label, tooltip)` tuple, or a `dict` of `addNode` keyword options. All
registered nodes remain in `flow.nodes`, so you can still add self-loops,
elbow feedback edges, or annotations afterward.

See [gallery.py](examples/gallery.py) for the complete illustrated workflow.
